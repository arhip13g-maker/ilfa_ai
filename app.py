import os
from pathlib import Path

import duckdb
import plotly.graph_objects as go
from dash import Dash, Input, Output, dash_table, dcc, html


ROOT = Path(__file__).resolve().parent
DATABASE = Path(os.getenv("ILFA_DATABASE", ROOT / "data/ilfa.duckdb"))
ACCENT = "#6846df"
INK = "#241941"
MONTHS = "янв фев мар апр май июн июл авг сен окт ноя дек".split()


def query(sql, params=()):
    with duckdb.connect(str(DATABASE), read_only=True) as connection:
        return connection.execute(sql, params).fetchall()


FIRST, LAST = query("SELECT MIN(visit_date), MAX(visit_date) FROM visits")[0]
SEGMENTS = ("Лояльные и ценные", "Один визит", "Давно не возвращались", "Риск оттока",
            "Регулярные", "Другие повторные")


def number(value):
    return f"{value:,.0f}".replace(",", " ")


def currency(value):
    return number(value) + " ₽"


def date(value):
    return value.strftime("%d.%m.%Y")


def pill(label, value):
    return html.Div([html.Div(label, className="metric-label"), html.Div(value, className="metric-value")],
                    className="metric")


def panel(title, body, subtitle=None, section_id=None):
    content = [html.H2(title)]
    if subtitle:
        content.append(html.P(subtitle, className="muted"))
    content.append(body)
    return html.Section(content, className="panel", **({"id": section_id} if section_id else {}))


def graph(chart_id):
    return dcc.Graph(id=chart_id, config={"displayModeBar": False}, className="chart")


def table(table_id, columns, page_size=8):
    return dash_table.DataTable(
        id=table_id, columns=[{"name": name, "id": key} for name, key in columns],
        page_size=page_size, page_current=0, sort_action="native",
        style_table={"overflowX": "auto"},
        style_cell={"textAlign": "left", "padding": "12px", "fontFamily": "inherit",
                    "fontSize": 14, "whiteSpace": "normal", "height": "auto",
                    "minWidth": "105px", "border": "0", "borderBottom": "1px solid #eeeaf6",
                    "color": INK},
        style_header={"fontWeight": "600", "backgroundColor": "#f5f2fc"},
        style_data_conditional=[{"if": {"state": "active"}, "backgroundColor": "#eee7ff",
                                 "border": "1px solid #b6a3f1"}],
    )


def field(label, component):
    return html.Label([html.Span(label), component], className="field")


app = Dash(__name__, title="Ильфа · Аналитика клиники", update_title=None)
app.layout = html.Div([
    html.Aside([
        html.Div([html.Span("И", className="brand-mark"), html.Div([
            html.Strong("Ильфа"), html.Small("Аналитика клиники")
        ])], className="brand"),
        html.Nav([
            html.A([html.Span("◫", **{"aria-hidden": "true"}), "Обзор"], href="#overview"),
            html.A([html.Span("◉", **{"aria-hidden": "true"}), "Пациенты и сегменты"], href="#patients"),
            html.A([html.Span("▤", **{"aria-hidden": "true"}), "Услуги"], href="#services"),
            html.A([html.Span("◎", **{"aria-hidden": "true"}), "Качество данных"], href="#quality"),
        ], **{"aria-label": "Разделы приложения"}),
        html.Div([html.Span("●", className="status"), "Архив подключён"], className="sidebar-note"),
    ], className="sidebar"),
    html.Main([
        html.Header([
            html.Div([html.Div("СТОМАТОЛОГИЧЕСКАЯ СЕТЬ", className="eyebrow"),
                      html.H1("Обзор клиники"),
                      html.P("Визиты, пациенты и стоимость услуг за выбранный период.", className="muted")]),
            field("Период обзора", dcc.DatePickerRange(
                id="period", start_date=FIRST, end_date=LAST, min_date_allowed=FIRST,
                max_date_allowed=LAST, display_format="DD.MM.YYYY", minimum_nights=0)),
        ], id="overview", className="hero"),
        html.Div(id="metrics", className="metrics"),
        html.Div([
            panel("Динамика стоимости услуг", graph("trend"), "Сумма по месяцам · ₽"),
            panel("Повторные визиты", graph("visits-chart"), "Пациенты по числу визитов за выбранный период"),
        ], className="charts-grid"),
        panel("Пациенты и сегменты", html.Div([
            html.Div([
                field("Поиск пациента", dcc.Input(id="search", placeholder="Имя или ID", type="search",
                                                   debounce=True)),
                field("Сегмент", dcc.Dropdown(id="segment", options=list(SEGMENTS), placeholder="Все сегменты")),
                field("Давность, дней", dcc.Input(id="days", type="number", min=1, max=3650,
                                                  step=1, value=90, debounce=True)),
                field("Порог ценности, ₽", dcc.Input(id="value", type="number", min=0,
                                                      step=1000, value=50000, debounce=True)),
            ], className="filters"),
            graph("segment-chart"),
            html.P(id="patient-count", className="muted"),
            table("patient-table", [("Пациент", "patient"), ("Последний визит", "last"),
                                    ("Визиты", "visits"), ("Сумма услуг, ₽", "total"),
                                    ("Сегмент", "segment")]),
            html.Div(id="patient-detail", className="detail", tabIndex=0),
        ]), f"Весь архив. Давность считается на {date(LAST)}. Выберите сегмент на графике "
              "или нажмите на строку таблицы, чтобы открыть карточку.",
              "patients"),
        panel("Популярные услуги", html.Div([
            field("Ранжирование", dcc.Dropdown(id="ranking", options=[
                {"label": "По сумме услуг", "value": "amount"}, {"label": "По количеству", "value": "quantity"}
            ], value="amount", clearable=False)),
            table("service-table", [("Наименование", "service"), ("Количество", "quantity"),
                                    ("Сумма услуг, ₽", "amount")], 10),
        ], className="services"), "Десять позиций за период, выбранный в обзоре.", "services"),
        panel("Качество данных", html.Div([
            html.Div(id="quality-metrics", className="metrics quality"),
            html.Div(id="import-issues", className="issue-summary"),
        ]),
              "Полный архив карточек визитов.", "quality"),
    ], className="workspace"),
])


def figure():
    chart = go.Figure()
    chart.update_layout(
        template="plotly_white", height=295, margin={"t": 12, "r": 16, "b": 36, "l": 52},
        font={"family": "system-ui, sans-serif", "color": "#514769", "size": 12},
        plot_bgcolor="white", paper_bgcolor="white", showlegend=False,
        hoverlabel={"font": {"family": "system-ui, sans-serif"}},
        yaxis={"gridcolor": "#eeeaf6", "zeroline": False},
    )
    return chart


@app.callback(
    Output("metrics", "children"), Output("trend", "figure"), Output("visits-chart", "figure"),
    Output("service-table", "data"), Input("period", "start_date"), Input("period", "end_date"),
    Input("ranking", "value"),
)
def overview(start, end, ranking):
    params = (start or FIRST, end or LAST)
    patients, visits, total = query("""
        WITH selected AS (SELECT * FROM visits WHERE visit_date BETWEEN ? AND ?),
        totals AS (SELECT COALESCE(SUM(amount), 0) AS amount FROM services JOIN selected USING (visit_id))
        SELECT COUNT(DISTINCT patient_id), COUNT(*), MAX(amount)
        FROM selected CROSS JOIN totals
    """, params)[0]
    total = total or 0
    metrics = [pill("Пациенты", number(patients)), pill("Визиты", number(visits)),
               pill("Сумма услуг", currency(total)), pill("Средний чек", currency(total / visits if visits else 0))]
    months = query("""
        WITH amounts AS (SELECT visit_id, SUM(amount) AS amount FROM services GROUP BY visit_id)
        SELECT date_trunc('month', visit_date), COALESCE(SUM(amount), 0)
        FROM visits LEFT JOIN amounts USING (visit_id) WHERE visit_date BETWEEN ? AND ?
        GROUP BY 1 ORDER BY 1
    """, params)
    line = figure()
    line.add_scatter(
        x=[f"{MONTHS[month.month-1]} {month:%y}" for month, _ in months],
        y=[float(amount) for _, amount in months], mode="lines+markers", fill="tozeroy",
        line={"color": ACCENT, "width": 3, "shape": "spline"}, marker={"size": 7},
        fillcolor="rgba(104,70,223,.12)", hovertemplate="%{x}<br>%{y:,.0f} ₽<extra></extra>",
    )
    counts = dict(query("""
        SELECT LEAST(n, 5), COUNT(*) FROM (
            SELECT COUNT(*) AS n FROM visits WHERE visit_date BETWEEN ? AND ? GROUP BY patient_id
        ) GROUP BY 1
    """, params))
    bars = figure()
    bars.add_bar(x=["1", "2", "3", "4", "5+"], y=[counts.get(n, 0) for n in range(1, 6)],
                 marker_color=["#6846df", "#8b6eeb", "#9f86ef", "#b29cf4", "#c4b4f7"],
                 hovertemplate="%{x} визитов<br>%{y} пациентов<extra></extra>")
    bars.update_xaxes(type="category")
    for chart in (line, bars):
        chart.update_yaxes(rangemode="tozero")
    ordering = "quantity" if ranking == "quantity" else "amount"
    services = query(f"""
        SELECT service_name, SUM(quantity) AS quantity, SUM(amount) AS amount
        FROM services JOIN visits USING (visit_id) WHERE visit_date BETWEEN ? AND ?
        GROUP BY service_name ORDER BY {ordering} DESC, service_name LIMIT 10
    """, params)
    return metrics, line, bars, [
        {"service": label, "quantity": float(quantity), "amount": float(amount)}
        for label, quantity, amount in services
    ]


@app.callback(
    Output("patient-table", "data"), Output("patient-table", "page_current"),
    Output("patient-table", "active_cell"), Output("patient-count", "children"),
    Output("segment-chart", "figure"),
    Input("search", "value"), Input("segment", "value"), Input("days", "value"), Input("value", "value"),
)
def patients(search, segment, days, value):
    days = max(1, int(days or 90))
    rows = query("""
        WITH gaps AS (
            SELECT patient_id, date_diff('day',
                lag(visit_date) OVER (PARTITION BY patient_id ORDER BY visit_date, visit_id),
                visit_date) AS gap
            FROM visits
        ), typical AS (SELECT patient_id, median(gap) AS gap FROM gaps GROUP BY patient_id),
        profiles AS (
            SELECT *, date_diff('day', last_visit_date, ?::DATE) AS recency
            FROM patient_summary JOIN typical USING (patient_id)
        )
        SELECT patient_id, surname || ' ' || name, last_visit_date, visits_count, total_revenue,
               CASE
                   WHEN visits_count = 1 AND recency > 180 THEN 'Давно не возвращались'
                   WHEN visits_count = 1 THEN 'Один визит'
                   WHEN recency > ? THEN 'Риск оттока'
                   WHEN visits_count >= 3 AND total_revenue >= ? THEN 'Лояльные и ценные'
                   WHEN visits_count >= 3 AND gap <= 45 THEN 'Регулярные'
                   ELSE 'Другие повторные'
               END AS segment
        FROM profiles ORDER BY last_visit_date DESC, patient_id
    """, (LAST, days, 50000 if value is None else max(value, 0)))
    term = (search or "").strip().casefold()
    segment_counts = dict.fromkeys(SEGMENTS, 0)
    for _, _, _, _, _, label in rows:
        segment_counts[label] += 1
    chart = figure()
    chart.add_bar(
        x=list(segment_counts.values()), y=list(segment_counts), orientation="h",
        marker_color=[ACCENT if not segment or label == segment else "#d7cbfa" for label in SEGMENTS],
        hovertemplate="%{y}<br>%{x} пациентов<extra></extra>",
    )
    chart.update_layout(height=245, margin={"t": 8, "r": 16, "b": 32, "l": 12})
    chart.update_yaxes(autorange="reversed", automargin=True)
    chart.update_xaxes(gridcolor="#eeeaf6", rangemode="tozero")
    records = [
        {"id": identifier, "patient": name, "last": last.isoformat(), "visits": visits,
         "total": float(total), "segment": label}
        for identifier, name, last, visits, total, label in rows
        if (not segment or label == segment) and (term in name.casefold() or term in identifier)
    ]
    return records, 0, None, f"Найдено пациентов: {number(len(records))}", chart


@app.callback(Output("segment", "value"), Input("segment-chart", "clickData"), prevent_initial_call=True)
def select_segment(click):
    if click and click.get("points"):
        label = click["points"][0].get("y")
        if label in SEGMENTS:
            return label
    return None


@app.callback(Output("patient-detail", "children"), Input("patient-table", "active_cell"))
def patient_detail(cell):
    identifier = cell.get("row_id") if cell else None
    if not identifier:
        return html.P("Выберите пациента в таблице.", className="muted")
    profile = query("""
        SELECT surname, name, gender, first_visit_date, last_visit_date, visits_count, total_revenue
        FROM patient_summary WHERE patient_id = ?
    """, (identifier,))
    if not profile:
        return html.P("Карточка пациента не найдена.")
    surname, name, gender, first, last, count, total = profile[0]
    rows = query("""
        SELECT v.visit_id, v.visit_date, s.service_name, s.doctor, s.quantity, s.amount
        FROM visits v LEFT JOIN services s USING (visit_id)
        WHERE v.patient_id = ? ORDER BY v.visit_date DESC, v.visit_id DESC, s.source_row
    """, (identifier,))
    history = {}
    for visit_id, visit_date, service, doctor, quantity, amount in rows:
        items = history.setdefault((visit_id, visit_date), [])
        if service:
            items.append(html.Li(f"{service} · {quantity.normalize():f} · {currency(amount)}" +
                                 (f" · {doctor}" if doctor else "")))
    return [html.H3(f"{surname} {name}"), html.P(
        f"{gender or 'Пол не указан'} · {date(first)} — {date(last)} · Визитов: {count} · {currency(total)}",
        className="muted"), html.H4("История визитов"),
        *[html.Details([html.Summary(f"{date(visit_date)} · визит № {visit_id}"),
                        html.Ul(items) if items else html.P("В карточке нет строк услуг.")])
          for (visit_id, visit_date), items in history.items()]]


@app.callback(Output("quality-metrics", "children"), Output("import-issues", "children"),
              Input("period", "start_date"))
def quality(_):
    missing_gender, missing_comments, no_services = query("""
        SELECT COUNT(*) FILTER (WHERE gender IS NULL), COUNT(*) FILTER (WHERE comment IS NULL),
               COUNT(*) FILTER (WHERE NOT EXISTS (SELECT 1 FROM services s WHERE s.visit_id = v.visit_id))
        FROM visits v
    """)[0]
    issues = query("SELECT severity, code, COUNT(*) FROM import_issues GROUP BY 1, 2 ORDER BY 1, 2")
    warning_count = sum(count for severity, _, count in issues if severity == "warning")
    error_count = sum(count for severity, _, count in issues if severity == "error")
    metrics = [pill("Без строк услуг", number(no_services)), pill("Без указания пола", number(missing_gender)),
               pill("Ошибки импорта", number(error_count)), pill("Предупреждения", number(warning_count))]
    issue_titles = {"unnamed_zero_amount_line": "Строка без услуги с нулевой суммой",
                    "duplicate_visit": "Повторная карточка", "conflicting_visit_id": "Конфликт номера визита",
                    "unreadable_file": "Файл не удалось прочитать"}
    summary = [html.Li(f"Визиты без комментария · {number(missing_comments)}")]
    summary.extend(html.Li(f"{issue_titles.get(code, code)} · {number(count)}") for _, code, count in issues)
    return metrics, html.Details([html.Summary("Подробности проверки"), html.Ul(summary)])


if __name__ == "__main__":
    from argparse import ArgumentParser

    parser = ArgumentParser()
    parser.add_argument("--host", default=os.getenv("HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.getenv("PORT", "3000")))
    parser.add_argument("--strictPort", action="store_true", help="Keep the requested port")
    options = parser.parse_args()
    app.run(host=options.host, port=options.port, debug=False)
