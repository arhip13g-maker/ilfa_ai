"""Build a new DuckDB snapshot from the clinic's RAR archive."""

import argparse
import hashlib
import json
import re
import unicodedata
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory

import duckdb
import libarchive
import xlrd


SCHEMA = """
CREATE TABLE patients (
    patient_id VARCHAR PRIMARY KEY,
    surname VARCHAR NOT NULL,
    name VARCHAR NOT NULL,
    gender VARCHAR
);
CREATE TABLE visits (
    visit_id BIGINT PRIMARY KEY,
    patient_id VARCHAR NOT NULL REFERENCES patients(patient_id),
    visit_date DATE NOT NULL,
    gender VARCHAR,
    comment VARCHAR,
    author VARCHAR,
    warehouse VARCHAR,
    counterparty VARCHAR,
    source_file VARCHAR NOT NULL UNIQUE
);
CREATE TABLE services (
    visit_id BIGINT NOT NULL REFERENCES visits(visit_id),
    source_row INTEGER NOT NULL,
    service_name VARCHAR NOT NULL,
    service_category VARCHAR,
    doctor VARCHAR,
    quantity DECIMAL(18, 6) NOT NULL,
    price DECIMAL(18, 2) NOT NULL,
    amount DECIMAL(18, 2) NOT NULL,
    PRIMARY KEY (visit_id, source_row)
);
CREATE TABLE import_issues (
    source_file VARCHAR NOT NULL,
    source_row INTEGER,
    severity VARCHAR NOT NULL,
    code VARCHAR NOT NULL
);
CREATE VIEW patient_summary AS
WITH visit_totals AS (
    SELECT visit_id, SUM(amount) AS amount FROM services GROUP BY visit_id
)
SELECT p.patient_id, p.surname, p.name, p.gender,
       MIN(v.visit_date) AS first_visit_date,
       MAX(v.visit_date) AS last_visit_date,
       COUNT(*) AS visits_count,
       SUM(COALESCE(t.amount, 0)) AS total_revenue,
       CAST(ROUND(AVG(COALESCE(t.amount, 0)), 2) AS DECIMAL(38,2))
           AS average_visit_revenue
FROM patients p JOIN visits v USING (patient_id)
LEFT JOIN visit_totals t USING (visit_id)
GROUP BY p.patient_id, p.surname, p.name, p.gender;
"""


def clean(value):
    return " ".join(unicodedata.normalize("NFKC", str(value)).split())


def patient_id(surname, name):
    key = json.dumps([surname.casefold(), name.casefold()], ensure_ascii=False)
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def parse_date(cell, datemode):
    if cell.ctype == xlrd.XL_CELL_DATE:
        return xlrd.xldate_as_datetime(cell.value, datemode).date()
    return datetime.strptime(clean(cell.value), "%d.%m.%Y").date()


def decimal_value(value, scale):
    number = Decimal(clean(value).replace(" ", "").replace(",", "."))
    rounded = number.quantize(Decimal(1).scaleb(-scale))
    if not number.is_finite() or number != rounded or abs(number) >= 10 ** (18 - scale):
        raise ValueError("invalid_numeric_value")
    return rounded


def parse_visit(data, source):
    workbook = xlrd.open_workbook(file_contents=data)
    sheet = workbook.sheet_by_index(0)
    headers = ("наименование", "врач", "количество", "цена", "сумма")
    fields = {}
    service_header = None
    for row in range(sheet.nrows):
        cells = sheet.row(row)
        if tuple(clean(cell.value).casefold() for cell in cells[:5]) == headers:
            service_header = row
            break
        if len(cells) >= 2:
            fields[clean(cells[0].value).casefold()] = cells[1]
    if service_header is None:
        raise ValueError("missing_services_header")

    visit_id = decimal_value(fields[clean("№").casefold()].value, 0)
    filename_id = re.fullmatch(r"Визит\s*№\s*(\d+)\.xls", PurePosixPath(source).name, re.I)
    if visit_id <= 0 or (filename_id and int(filename_id[1]) != visit_id):
        raise ValueError("invalid_visit_id")
    visit_id = int(visit_id)
    visit_date = parse_date(fields["дата визита"], workbook.datemode)
    surname, name = (clean(fields[key].value) for key in ("фамилия", "имя"))
    if not surname or not name:
        raise ValueError("missing_patient_name")
    identifier = patient_id(surname, name)

    def optional(key):
        return clean(fields[key].value) or None if key in fields else None

    gender = optional("пол")
    if gender:
        gender = {"жен": "Жен", "муж": "Муж"}.get(gender.casefold(), gender)
    comment = fields["комментарий"].value if "комментарий" in fields else ""
    visit = (
        visit_id, identifier, visit_date, gender, str(comment) if comment != "" else None,
        optional("автор"), optional("склад"), optional("контрагент"), source,
    )

    services, issues = [], []
    for row in range(service_header + 1, sheet.nrows):
        values = sheet.row_values(row)[:5]
        if not any(clean(value) for value in values):
            continue
        label, doctor, quantity, price, amount = values
        if not clean(label):
            if decimal_value(price, 2) == decimal_value(amount, 2) == 0:
                issues.append((source, row + 1, "warning", "unnamed_zero_amount_line"))
                continue
            raise ValueError("missing_service_name")
        services.append((
            visit_id, row + 1, clean(label), None, clean(doctor) or None,
            decimal_value(quantity, 6), decimal_value(price, 2), decimal_value(amount, 2),
        ))
    return (identifier, surname, name, gender), visit, services, issues


def read_archive(archive):
    candidates = {}
    issues = []
    files = 0
    with libarchive.file_reader(str(archive)) as entries:
        for entry in entries:
            source = entry.pathname
            if not entry.isfile or not source.casefold().endswith(".xls"):
                continue
            files += 1
            data = b"".join(entry.get_blocks())
            try:
                record = parse_visit(data, source)
            except (ValueError, KeyError, IndexError, InvalidOperation, xlrd.XLRDError) as error:
                issues.append((source, None, "error", type(error).__name__))
                continue
            candidates.setdefault(record[1][0], []).append(record)

    patients, visits, services = {}, [], []
    for _, records in sorted(candidates.items()):
        first = records[0]
        if any(record[0] != first[0] or record[1][:-1] != first[1][:-1] or record[2] != first[2]
               for record in records[1:]):
            issues.extend((record[1][-1], None, "error", "conflicting_visit_id") for record in records)
            continue
        records.sort(key=lambda record: record[1][-1])
        (patient, visit, lines, line_issues), *duplicates = records
        issues.extend((record[1][-1], None, "warning", "duplicate_visit") for record in duplicates)
        issues.extend(line_issues)
        identifier, surname, name, gender = patient
        profile = patients.setdefault(identifier, (surname, name, set()))
        if (profile[0].casefold(), profile[1].casefold()) != (surname.casefold(), name.casefold()):
            raise RuntimeError("patient_id collision")
        if gender:
            profile[2].add(gender)
        visits.append(visit)
        services.extend(lines)

    profiles = [
        (identifier, surname, name, next(iter(genders)) if len(genders) == 1 else None)
        for identifier, (surname, name, genders) in sorted(patients.items())
    ]
    return files, profiles, visits, services, issues


def build(archive, destination):
    files, patients, visits, services, issues = read_archive(archive)
    if not visits:
        raise ValueError("No valid visits in archive")
    with TemporaryDirectory(dir=destination.parent) as temporary:
        staging = Path(temporary) / destination.name
        with duckdb.connect(str(staging)) as db:
            db.execute("BEGIN")
            db.execute(SCHEMA)
            for table, rows, columns in (
                ("patients", patients, 4), ("visits", visits, 9),
                ("services", services, 8), ("import_issues", issues, 4),
            ):
                if rows:
                    placeholders = ", ".join(["?"] * columns)
                    db.executemany(f"INSERT INTO {table} VALUES ({placeholders})", rows)
            db.execute("COMMIT")
        # Publish only a finished database, and refuse to replace an existing one.
        destination.hardlink_to(staging)
    print(f".xls files: {files}, patients: {len(patients)}, "
          f"visits: {len(visits)}, service lines: {len(services)}, issues: {len(issues)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("database", type=Path)
    args = parser.parse_args()
    if args.database.exists():
        parser.error("destination database already exists")
    build(args.archive, args.database)
