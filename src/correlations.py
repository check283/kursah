from __future__ import annotations

import statistics
from decimal import Decimal
from typing import Any

def compare_correlations(
    source: list[dict[str, Any]],
    generated: list[dict[str, Any]],
    columns: list[str],
    row_limit: int = 10_000,
) -> dict[str, Any]:
    skipped: list[dict[str, str]] = []
    selected: list[str] = []
    for column in columns[:20]:
        source_numbers = _column_numbers(source, column, row_limit)
        generated_numbers = _column_numbers(generated, column, row_limit)
        source_status = _variation_status(source_numbers)
        generated_status = _variation_status(generated_numbers)
        if source_status != "ok" and generated_status != "ok":
            if source_status == "constant" or generated_status == "constant":
                reason = "нет разброса"
            else:
                reason = "меньше 3 числовых значений"
            skipped.append({"column": column, "reason": reason})
            continue
        selected.append(column)
    pairs: list[dict[str, Any]] = []
    pearson_errors: list[float] = []
    spearman_errors: list[float] = []
    for index, left in enumerate(selected):
        for right in selected[index + 1:]:
            source_values = _numeric_pairs(source, left, right, row_limit)
            generated_values = _numeric_pairs(generated, left, right, row_limit)
            source_pearson = _correlation([x for x, _ in source_values], [y for _, y in source_values])
            generated_pearson = _correlation([x for x, _ in generated_values], [y for _, y in generated_values])
            source_spearman = _correlation(
                _average_ranks([x for x, _ in source_values]),
                _average_ranks([y for _, y in source_values]),
            )
            generated_spearman = _correlation(
                _average_ranks([x for x, _ in generated_values]),
                _average_ranks([y for _, y in generated_values]),
            )
            pearson_error = _absolute_difference(source_pearson, generated_pearson)
            spearman_error = _absolute_difference(source_spearman, generated_spearman)
            if pearson_error is not None:
                pearson_errors.append(pearson_error)
            if spearman_error is not None:
                spearman_errors.append(spearman_error)
            pairs.append({
                "columns": [left, right],
                "source_pearson": source_pearson,
                "generated_pearson": generated_pearson,
                "pearson_abs_error": pearson_error,
                "source_spearman": source_spearman,
                "generated_spearman": generated_spearman,
                "spearman_abs_error": spearman_error,
            })
    return {
        "numeric_columns_used": selected,
        "numeric_columns_omitted": max(0, len(columns) - 20),
        "skipped": skipped,
        "pairs": pairs,
        "mean_absolute_error": {
            "pearson": round(statistics.mean(pearson_errors), 4) if pearson_errors else None,
            "spearman": round(statistics.mean(spearman_errors), 4) if spearman_errors else None,
        },
    }


def _column_numbers(rows: list[dict[str, Any]], column: str, limit: int) -> list[float]:
    if len(rows) > limit:
        step = len(rows) / limit
        chosen = (rows[int(index * step)] for index in range(limit))
    else:
        chosen = rows
    numbers: list[float] = []
    for row in chosen:
        value = row.get(column)
        if isinstance(value, (int, float, Decimal)) and not isinstance(value, bool):
            numbers.append(float(value))
    return numbers


def _variation_status(values: list[float]) -> str:
    if len(values) < 3:
        return "small"
    if _correlation(values, values) is None:
        return "constant"
    return "ok"


def _numeric_pairs(
    rows: list[dict[str, Any]], left: str, right: str, limit: int
) -> list[tuple[float, float]]:
    if len(rows) > limit:
        step = len(rows) / limit
        indices = (int(index * step) for index in range(limit))
        selected = (rows[index] for index in indices)
    else:
        selected = iter(rows)
    pairs = []
    for row in selected:
        x, y = row.get(left), row.get(right)
        if (
            isinstance(x, (int, float, Decimal)) and not isinstance(x, bool)
            and isinstance(y, (int, float, Decimal)) and not isinstance(y, bool)
        ):
            pairs.append((float(x), float(y)))
    return pairs


def _correlation(left: list[float], right: list[float]) -> float | None:
    if len(left) != len(right) or len(left) < 3:
        return None
    left_mean = statistics.mean(left)
    right_mean = statistics.mean(right)
    left_centered = [value - left_mean for value in left]
    right_centered = [value - right_mean for value in right]
    left_sum = sum(value * value for value in left_centered)
    right_sum = sum(value * value for value in right_centered)
    if left_sum == 0 or right_sum == 0:
        return None
    covariance = sum(x * y for x, y in zip(left_centered, right_centered))
    return round(max(-1.0, min(1.0, covariance / (left_sum * right_sum) ** 0.5)), 4)


def _average_ranks(values: list[float]) -> list[float]:
    ordered = sorted(enumerate(values), key=lambda item: item[1])
    ranks = [0.0] * len(values)
    start = 0
    while start < len(ordered):
        end = start + 1
        while end < len(ordered) and ordered[end][1] == ordered[start][1]:
            end += 1
        rank = ((start + 1) + end) / 2
        for position in range(start, end):
            ranks[ordered[position][0]] = rank
        start = end
    return ranks


def _absolute_difference(left: float | None, right: float | None) -> float | None:
    if left is None or right is None:
        return None
    return round(abs(left - right), 4)
