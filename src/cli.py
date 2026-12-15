"""Command-line generation from a JSON schema."""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

from .engine import generate, metrics
from .spec import load_spec


def write_csv(path: Path, fieldnames: list[str], rows: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description="Генерация синтетических данных по JSON-схеме")
    parser.add_argument("--schema", type=Path, default=Path("examples/shop.json"))
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--output", type=Path, default=Path("output"))
    args = parser.parse_args()
    spec = load_spec(args.schema)
    data = generate(spec, args.seed)
    args.output.mkdir(parents=True, exist_ok=True)
    for table in spec.tables:
        fields = [column.name for column in table.columns]
        write_csv(args.output / f"{table.name}.csv", fields, data[table.name])
    print(json.dumps(metrics(spec, data), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
