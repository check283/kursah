"""Command-line generation of the demo CSV dataset."""
from __future__ import annotations
import argparse
import csv
from pathlib import Path
from .generator import generate, metrics

def write_csv(path: Path, rows: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)

def main() -> None:
    parser = argparse.ArgumentParser(description="Генерация учебных синтетических данных")
    parser.add_argument("--rows", type=int, default=500)
    parser.add_argument("--mode", choices=("copy", "perturb", "validated"), default="validated")
    parser.add_argument("--output", type=Path, default=Path("output"))
    args = parser.parse_args()
    data = generate(args.rows, args.mode)
    args.output.mkdir(parents=True, exist_ok=True)
    write_csv(args.output / "customers.csv", data.customers)
    write_csv(args.output / "orders.csv", data.orders)
    print(metrics(data))

if __name__ == "__main__":
    main()
