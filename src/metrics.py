from __future__ import annotations

import statistics
from decimal import Decimal
from typing import Any

from .engine import Rows, validate_dataset
from .spec import Spec


def metrics(spec: Spec, tables: Rows) -> dict[str, Any]:
    summary: dict[str, Any] = {"tables": {}, "validation_errors": len(validate_dataset(spec, tables))}
    for table in spec.tables:
        rows = tables.get(table.name, [])
        columns: dict[str, Any] = {}
        for column in table.columns:
            values = [row.get(column.name) for row in rows if row.get(column.name) is not None]
            if column.type in {"integer", "number"} and values:
                numbers = [float(value) for value in values]
                columns[column.name] = {
                    "mean": round(statistics.mean(numbers), 4),
                    "median": round(statistics.median(numbers), 4),
                    "stdev": round(statistics.stdev(numbers), 4) if len(numbers) > 1 else 0,
                }
            elif column.type == "text" and column.categories:
                total = len(rows) or 1
                columns[column.name] = {
                    "share": {
                        category: round(sum(row.get(column.name) == category for row in rows) / total, 4)
                        for category in column.categories
                    }
                }
        summary["tables"][table.name] = {"rows": len(rows), "columns": columns}
    return summary
