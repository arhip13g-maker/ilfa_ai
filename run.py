"""Import the provided data and start the local dashboard."""

import os
from argparse import ArgumentParser
from pathlib import Path

from import_visits import build


def main():
    parser = ArgumentParser(description="Импорт карточек визитов и запуск дашборда «Ильфа»")
    parser.add_argument("source", type=Path, help="папка с распакованными .xls или архив")
    parser.add_argument("--db", type=Path, default=Path("data/ilfa.duckdb"),
                        help="путь к базе для импорта (по умолчанию data/ilfa.duckdb)")
    parser.add_argument("--port", type=int, default=3000)
    args = parser.parse_args()
    if args.db.exists():
        parser.error(f"База уже существует: {args.db}. Для повторного запуска укажите её "
                     "в ILFA_DATABASE и выполните python app.py. Для нового импорта задайте другой --db.")
    print(f"Импорт из {args.source}…", flush=True)
    try:
        build(args.source, args.db)
    except (FileNotFoundError, FileExistsError, ValueError) as error:
        parser.error(str(error))
    os.environ["ILFA_DATABASE"] = str(args.db.resolve())

    from app import app

    app.run(host="127.0.0.1", port=args.port, debug=False)


if __name__ == "__main__":
    main()
