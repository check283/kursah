from __future__ import annotations

import statistics
from decimal import Decimal
from typing import Any

from .correlations import compare_correlations
from .csv_engine import _coerce_cell, _column_roles


def plain_metrics(table: str, columns: list[str], rows: list[dict[str, Any]]) -> dict[str, Any]:
    column_stats: dict[str, Any] = {}
    for column in columns:
        values = [row.get(column) for row in rows if row.get(column) is not None]
        if values and all(isinstance(value, (int, Decimal)) and not isinstance(value, bool) for value in values):
            numbers = [float(value) for value in values]
            column_stats[column] = {
                "mean": round(statistics.mean(numbers), 4),
                "median": round(statistics.median(numbers), 4),
                "stdev": round(statistics.stdev(numbers), 4) if len(numbers) > 1 else 0,
            }
        elif values and all(isinstance(value, str) for value in values):
            total = len(rows) or 1
            column_stats[column] = {
                "share": {
                    category: round(sum(row.get(column) == category for row in rows) / total, 4)
                    for category in sorted(set(values))
                }
            }
    return {"tables": {table: {"rows": len(rows), "columns": column_stats}}}


def plain_compare(
    table: str,
    columns: list[str],
    source: list[dict[str, Any]],
    generated: list[dict[str, Any]],
) -> dict[str, Any]:
    source_rows = _align_plain_rows(columns, source, source)
    generated_rows = _align_plain_rows(columns, source, generated)
    roles = _column_roles(columns, _text_rows(columns, source))
    column_stats: dict[str, Any] = {}
    for column in columns:
        if roles[column] == "id":
            continue
        if _numeric_plain_column(roles[column], source_rows, column):
            source_values = [
                float(row[column]) for row in source_rows
                if isinstance(row.get(column), (int, Decimal)) and not isinstance(row.get(column), bool)
            ]
            generated_values = [
                float(row[column]) for row in generated_rows
                if isinstance(row.get(column), (int, Decimal)) and not isinstance(row.get(column), bool)
            ]
            column_stats[column] = {
                "mean": {
                    "source": _plain_center(source_rows, column, statistics.mean),
                    "generated": _plain_center(generated_rows, column, statistics.mean),
                },
                "median": {
                    "source": _plain_center(source_rows, column, statistics.median),
                    "generated": _plain_center(generated_rows, column, statistics.median),
                },
                "stdev": {
                    "source": round(statistics.stdev(source_values), 4) if len(source_values) > 1 else None,
                    "generated": round(statistics.stdev(generated_values), 4) if len(generated_values) > 1 else None,
                },
                "histogram": _shared_histogram(source_values, generated_values),
            }
        else:
            categories = sorted(
                {row[column] for row in source_rows + generated_rows},
                key=lambda value: (value is not None, str(value)),
            )
            shares = {
                category: {
                    "source": _plain_share(source_rows, column, category),
                    "generated": _plain_share(generated_rows, column, category),
                }
                for category in categories
            }
            total_variation = round(
                sum(abs(pair["source"] - pair["generated"]) for pair in shares.values()) / 2,
                4,
            )
            column_stats[column] = {
                "share": shares,
                "total_variation": total_variation,
            }
    numeric_columns = [
        column for column in columns
        if roles[column] in {"integer", "number"}
    ]
    correlation_report = compare_correlations(source_rows, generated_rows, numeric_columns)
    id_columns = [column for column in columns if roles[column] == "id"]
    comparable_columns = [column for column in columns if column not in id_columns]
    violations = _plain_rule_checks(columns, source_rows, generated_rows, roles)
    return {
        "tables": {
            table: {
                "rows": {"source": len(source), "generated": len(generated)},
                "exact_row_share": _exact_row_share(columns, source_rows, generated_rows),
                "exact_non_id_row_share": (
                    _exact_row_share(comparable_columns, source_rows, generated_rows)
                    if comparable_columns else None
                ),
                "columns": column_stats,
                "correlations": correlation_report,
                "rule_checks": violations,
            }
        }
    }


def _plain_rule_checks(
    columns: list[str],
    source: list[dict[str, Any]],
    generated: list[dict[str, Any]],
    roles: dict[str, str],
) -> dict[str, int]:
    numeric_out_of_range = 0
    unseen_categories = 0
    for column in columns:
        if roles[column] in {"integer", "number"}:
            values = [row[column] for row in source if row[column] is not None]
            if values:
                low, high = min(values), max(values)
                numeric_out_of_range += sum(
                    row[column] is not None and not low <= row[column] <= high
                    for row in generated
                )
        elif roles[column] != "id":
            known = {row[column] for row in source}
            unseen_categories += sum(row[column] not in known for row in generated)
    id_duplicates = 0
    reused_ids = 0
    for column in (name for name in columns if roles[name] == "id"):
        values = [row[column] for row in generated if row[column] is not None]
        id_duplicates += len(values) - len(set(values))
        source_values = {row[column] for row in source if row[column] is not None}
        reused_ids += sum(value in source_values for value in values)
    return {
        "numeric_out_of_range": numeric_out_of_range,
        "unseen_categories": unseen_categories,
        "duplicate_ids": id_duplicates,
        "reused_source_ids": reused_ids,
    }


def _histogram_number(value: float) -> str:
    number = Decimal(str(value or 0)).normalize()
    return f"{number:,f}".replace(",", " ").replace(".", ",")


def _shared_histogram(source_values: list[float], generated_values: list[float], bins: int = 8) -> dict[str, Any] | None:
    values = source_values + generated_values
    if not values:
        return None
    low = min(values)
    high = max(values)
    if low == high:
        return {
            "labels": [_histogram_number(low)],
            "source": [len(source_values)],
            "generated": [len(generated_values)],
        }
    bin_count = min(bins, len(values))
    width = (high - low) / bin_count

    def counts(series: list[float]) -> list[int]:
        result = [0] * bin_count
        for value in series:
            index = int((value - low) / width)
            if index >= bin_count:
                index = bin_count - 1
            result[max(0, index)] += 1
        return result

    precision = max(2, 2 - Decimal(str(width)).adjusted())
    edges = [low + index * width for index in range(bin_count)] + [high]
    bounds = [_histogram_number(round(edge, precision)) for edge in edges]
    labels = [f"{bounds[i]} – {bounds[i + 1]}" for i in range(bin_count)]
    return {"labels": labels, "source": counts(source_values), "generated": counts(generated_values)}


def _text_cell(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, float):
        return format(Decimal(str(value)), "f")
    text = str(value).strip()
    return text or None


def _text_rows(columns: list[str], rows: list[dict[str, Any]]) -> list[dict[str, str | None]]:
    return [{column: _text_cell(row.get(column)) for column in columns} for row in rows]


def _align_plain_rows(
    columns: list[str],
    role_rows: list[dict[str, Any]],
    rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    roles = _column_roles(columns, _text_rows(columns, role_rows))
    aligned: list[dict[str, Any]] = []
    for row in rows:
        text = {column: _text_cell(row.get(column)) for column in columns}
        aligned.append({column: _coerce_cell(text[column], roles[column]) for column in columns})
    return aligned


def _numeric_plain_column(role: str, rows: list[dict[str, Any]], column: str) -> bool:
    if role in {"integer", "number"}:
        return True
    return False


def _plain_center(rows: list[dict[str, Any]], column: str, center: Any) -> float | None:
    numbers = [
        float(row[column])
        for row in rows
        if isinstance(row.get(column), (int, Decimal)) and not isinstance(row.get(column), bool)
    ]
    if not numbers:
        return None
    return round(center(numbers), 4)


def _plain_share(rows: list[dict[str, Any]], column: str, category: str) -> float:
    if not rows:
        return 0.0
    return round(sum(row.get(column) == category for row in rows) / len(rows), 4)


def _exact_row_share(
    columns: list[str],
    source: list[dict[str, Any]],
    generated: list[dict[str, Any]],
) -> float:
    if not generated:
        return 0.0
    known = {_plain_row_key(columns, row) for row in source}
    hits = sum(_plain_row_key(columns, row) in known for row in generated)
    return round(hits / len(generated), 4)


def _plain_row_key(columns: list[str], row: dict[str, Any]) -> tuple[Any, ...]:
    return tuple(_value_key(row.get(column)) for column in columns)


def _value_key(value: Any) -> tuple[Any, ...]:
    if value is None:
        return ("empty",)
    if isinstance(value, bool):
        return ("text", str(value))
    if isinstance(value, (int, Decimal)):
        number = value if isinstance(value, Decimal) else Decimal(value)
        return ("number", format(number.normalize(), "f"))
    return ("text", str(value))
