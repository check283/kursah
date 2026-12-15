"""Generate, validate and measure rows described by a user schema."""
from __future__ import annotations

import random
import re
import statistics
from decimal import Decimal
from typing import Any

from .spec import INT32_MAX, INT32_MIN, Column, Spec, TableSpec

Rows = dict[str, list[dict[str, Any]]]
_ERROR_LIMIT = 50
_ID_NAME = re.compile(r"(?i)(^id$|.+_id$)")
_INT_TEXT = re.compile(r"-?\d+\Z")
_NUMBER_TEXT = re.compile(r"-?\d+(?:[.,]\d+)?\Z")


def generate(spec: Spec, seed: int = 42) -> Rows:
    """Build a deterministic dataset that follows the schema, including foreign keys."""
    if isinstance(seed, bool) or not isinstance(seed, int) or seed < 0:
        raise ValueError("Начальное значение генератора должно быть целым числом от 0")
    rng = random.Random(seed)
    tables: Rows = {}
    for table in spec.parents_first():
        tables[table.name] = _generate_table(table, tables, rng)
    errors = validate_dataset(spec, tables)
    if errors:
        raise ValueError("Сгенерированы данные с нарушениями: " + "; ".join(errors))
    return tables


def validate_dataset(spec: Spec, tables: Rows, line_numbers: dict[str, list[int]] | None = None) -> list[str]:
    """Check types, required values, ranges, categories, uniqueness and foreign keys."""
    errors: list[str] = []
    for table in spec.tables:
        rows = tables.get(table.name)
        if rows is None:
            _add(errors, f"{table.name}: нет данных")
            continue
        lines = None if line_numbers is None else line_numbers.get(table.name)
        errors.extend(validate_table(table, rows, lines))
    if len(errors) < _ERROR_LIMIT and all(name in tables for name in (table.name for table in spec.tables)):
        errors.extend(validate_links(spec, tables, line_numbers))
    return errors[: _ERROR_LIMIT + 1]


def validate_table(table: TableSpec, rows: list[dict[str, Any]], line_numbers: list[int] | None = None) -> list[str]:
    errors: list[str] = []
    seen: dict[str, dict[Any, list[int]]] = {column.name: {} for column in table.columns if column.unique}
    for index, row in enumerate(rows):
        line = index + 1 if line_numbers is None else line_numbers[index]
        for column in table.columns:
            value = row.get(column.name)
            message = value_error(column, value)
            if message:
                _add(errors, f"{table.name}, строка {line}: {message}")
                continue
            if column.unique and value is not None:
                seen[column.name].setdefault(value, []).append(line)
    for column_name, places in seen.items():
        for value, lines in places.items():
            if len(lines) < 2:
                continue
            shown = ", ".join(str(line) for line in lines[:8])
            _add(errors, f"{table.name}: {column_name} {value} повторяется в строках {shown}")
    return errors


def validate_links(spec: Spec, tables: Rows, line_numbers: dict[str, list[int]] | None = None) -> list[str]:
    errors: list[str] = []
    known_values: dict[tuple[str, str], set[Any]] = {}
    for table in spec.tables:
        lines = None if line_numbers is None else line_numbers[table.name]
        for index, row in enumerate(tables[table.name]):
            line = index + 1 if lines is None else lines[index]
            for column in table.columns:
                if column.references is None:
                    continue
                value = row.get(column.name)
                if value is None:
                    continue
                key = (column.references.table, column.references.column)
                if key not in known_values:
                    known_values[key] = {
                        parent[column.references.column] for parent in tables[column.references.table]
                    }
                if value not in known_values[key]:
                    target = f"{column.references.table}.{column.references.column}"
                    _add(errors, f"{table.name}, строка {line}: {column.name} {value} отсутствует в {target}")
    return errors


def value_error(column: Column, value: Any) -> str | None:
    if value is None:
        if column.required:
            return f"поле {column.name} не заполнено"
        return None
    if column.type == "integer":
        if isinstance(value, bool) or not isinstance(value, int):
            return f"поле {column.name} должно быть целым числом"
        if value < INT32_MIN or value > INT32_MAX:
            return f"поле {column.name} не помещается в integer"
    elif column.type == "number":
        if isinstance(value, bool) or not isinstance(value, Decimal):
            return f"поле {column.name} должно быть числом"
        exponent = value.as_tuple().exponent
        scale = column.decimals if column.decimals is not None else 2
        if isinstance(exponent, int) and exponent < -scale:
            return f"у {column.name} больше {scale} знаков после запятой"
    elif column.type == "text":
        if not isinstance(value, str):
            return f"поле {column.name} должно быть текстом"
    else:
        return f"поле {column.name} имеет неизвестный тип"
    if column.categories is not None and value not in column.categories:
        allowed = ", ".join(column.categories)
        return f"{column.name} «{value}» недопустим. Допустимы {allowed}"
    too_low = column.minimum is not None and (
        value <= column.minimum if column.exclusive_minimum else value < column.minimum
    )
    too_high = column.maximum is not None and (
        value >= column.maximum if column.exclusive_maximum else value > column.maximum
    )
    if too_low or too_high:
        if too_low and column.exclusive_minimum and column.maximum is None:
            return f"{column.name} должно быть больше {column.minimum}, сейчас {value}"
        if too_high and column.exclusive_maximum and column.minimum is None:
            return f"{column.name} должно быть меньше {column.maximum}, сейчас {value}"
        return f"{column.name} вне диапазона {column.minimum}..{column.maximum}, сейчас {value}"
    return None


def metrics(spec: Spec, tables: Rows) -> dict[str, Any]:
    """Summarise each table without assuming column names from a particular domain."""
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


def constraint_report(spec: Spec, tables: Rows) -> dict[str, Any]:
    """Count schema violations. Foreign keys exist only when the JSON declares them."""
    messages = validate_dataset(spec, tables)
    present = all(table.name in tables for table in spec.tables)
    link_messages = validate_links(spec, tables) if present else []
    unique_messages = [message for message in messages if "повторяется" in message]
    return {
        "violations": len(messages),
        "uniqueness": len(unique_messages),
        "foreign_keys": len(link_messages),
        "messages": messages,
    }


def _generate_table(table: TableSpec, ready: Rows, rng: random.Random) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    used = {column.name: set() for column in table.columns if column.unique}
    for index in range(table.rows):
        row: dict[str, Any] = {}
        for column in table.columns:
            row[column.name] = _generate_value(column, index, ready, used[column.name] if column.unique else None, rng)
        rows.append(row)
    return rows


def _generate_value(
    column: Column,
    index: int,
    ready: Rows,
    used: set[Any] | None,
    rng: random.Random,
) -> Any:
    if column.references is not None:
        pool = [row[column.references.column] for row in ready[column.references.table]]
        if used is None:
            return rng.choice(pool)
        available = [value for value in pool if value not in used]
        if not available:
            raise ValueError(f"{column.name}: закончились уникальные значения внешнего ключа")
        value = rng.choice(available)
        used.add(value)
        return value
    if column.distribution is None:
        return None
    kind = column.distribution.kind
    if kind == "sequence":
        start = column.distribution.start
        value = (1 if start is None else start) + index
    elif kind == "uniform":
        value = _uniform(column, rng)
    elif kind == "choice":
        categories = list(column.categories or ())
        weights = column.distribution.weights
        if used is not None:
            categories = [item for item in categories if item not in used]
            if weights is not None:
                kept = [column.categories.index(item) for item in categories] if column.categories else []
                weights = tuple(weights[pos] for pos in kept)
            if not categories:
                raise ValueError(f"{column.name}: закончились уникальные категории")
        value = rng.choices(categories, weights=weights, k=1)[0]
    else:
        raise ValueError(f"{column.name}: неизвестное distribution")
    if used is not None:
        if value in used:
            raise ValueError(f"{column.name}: генератор повторил уникальное значение")
        used.add(value)
    return value


def _uniform(column: Column, rng: random.Random) -> int | Decimal:
    distribution = column.distribution
    assert distribution is not None and distribution.minimum is not None and distribution.maximum is not None
    if column.type == "integer":
        return rng.randint(int(distribution.minimum), int(distribution.maximum))
    scale = column.decimals if column.decimals is not None else 2
    quantum = Decimal(10) ** -scale
    low = Decimal(str(distribution.minimum)).quantize(quantum)
    high = Decimal(str(distribution.maximum)).quantize(quantum)
    steps = int((high - low) / quantum)
    return low + rng.randint(0, steps) * quantum


def generate_like(
    columns: list[str],
    rows: list[dict[str, str | None]],
    count: int,
    seed: int = 42,
) -> list[dict[str, Any]]:
    """Build new rows from uploaded examples without a JSON schema.

    A template row keeps categories and unknown text. Numbers move inside the
    observed minimum and maximum. Identifier columns receive new unique values.
    """
    if isinstance(seed, bool) or not isinstance(seed, int) or seed < 0:
        raise ValueError("Начальное значение генератора должно быть целым числом от 0")
    if isinstance(count, bool) or not isinstance(count, int) or count < 1 or count > 100_000:
        raise ValueError("Количество строк должно быть от 1 до 100000")
    if not rows:
        raise ValueError("В таблице нет строк для шаблона")
    roles = _column_roles(columns, rows)
    typed = [{column: _coerce_cell(row.get(column), roles[column]) for column in columns} for row in rows]
    rng = random.Random(seed)
    planned = {
        column: _plan_identifiers([row[column] for row in typed], count)
        for column in columns
        if roles[column] == "id"
    }
    ranges = {column: _observed_range(typed, column) for column in columns if roles[column] in {"integer", "number"}}
    generated: list[dict[str, Any]] = []
    for index in range(count):
        template = rng.choice(typed)
        record: dict[str, Any] = {}
        for column in columns:
            role = roles[column]
            if role == "id":
                record[column] = planned[column][index]
            elif role in {"integer", "number"}:
                record[column] = _nudge_number(template[column], ranges[column], role, rng)
            else:
                record[column] = template[column]
        generated.append(record)
    return generated


def generate_copy(
    columns: list[str],
    rows: list[dict[str, str | None]],
    count: int,
    seed: int = 42,
) -> list[dict[str, Any]]:
    """Bootstrap complete source rows and assign fresh values to identifier columns."""
    if isinstance(seed, bool) or not isinstance(seed, int) or seed < 0:
        raise ValueError("Начальное значение генератора должно быть целым числом от 0")
    if isinstance(count, bool) or not isinstance(count, int) or count < 1 or count > 100_000:
        raise ValueError("Количество строк должно быть от 1 до 100000")
    if not rows:
        raise ValueError("В таблице нет строк для шаблона")

    roles = _column_roles(columns, rows)
    typed = [{column: _coerce_cell(row.get(column), roles[column]) for column in columns} for row in rows]
    identifiers = {
        column: _plan_identifiers([row[column] for row in typed], count)
        for column in columns
        if roles[column] == "id"
    }
    rng = random.Random(seed)
    return [
        {
            column: identifiers[column][index] if roles[column] == "id" else template[column]
            for column in columns
        }
        for index in range(count)
        for template in (rng.choice(typed),)
    ]


def generate_independent(
    columns: list[str],
    rows: list[dict[str, str | None]],
    count: int,
    seed: int = 42,
) -> list[dict[str, Any]]:
    """Draw each non-identifier column from its own observed values.

    Columns are chosen independently, so a relationship between them is not a
    rule of this mode. Declared ranges, required fields and foreign keys need a
    JSON schema and are not invented from an arbitrary CSV.
    """
    if isinstance(seed, bool) or not isinstance(seed, int) or seed < 0:
        raise ValueError("Начальное значение генератора должно быть целым числом от 0")
    if isinstance(count, bool) or not isinstance(count, int) or count < 1 or count > 100_000:
        raise ValueError("Количество строк должно быть от 1 до 100000")
    if not rows:
        raise ValueError("В таблице нет строк для шаблона")
    roles = _column_roles(columns, rows)
    typed = [{column: _coerce_cell(row.get(column), roles[column]) for column in columns} for row in rows]
    planned = {
        column: _plan_identifiers([row[column] for row in typed], count)
        for column in columns
        if roles[column] == "id"
    }
    rng = random.Random(seed)
    generated: list[dict[str, Any]] = []
    for index in range(count):
        record: dict[str, Any] = {}
        for column in columns:
            if roles[column] == "id":
                record[column] = planned[column][index]
            else:
                record[column] = rng.choice(typed)[column]
        generated.append(record)
    return generated


def generate_plain(
    columns: list[str],
    rows: list[dict[str, str | None]],
    count: int,
    seed: int,
    mode: str,
) -> list[dict[str, Any]]:
    """Run one CSV experiment mode: copy, template, or independent columns."""
    if mode == "copy":
        return generate_copy(columns, rows, count, seed)
    if mode == "template":
        return generate_like(columns, rows, count, seed)
    if mode == "independent":
        return generate_independent(columns, rows, count, seed)
    raise ValueError("Режим CSV неизвестен")


def plain_metrics(table: str, columns: list[str], rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Summarise one uploaded or generated table without a schema."""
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
    """Compare an uploaded CSV with the rows generated from it.

    Exact matches are reported both with and without identifier columns. Numeric
    summaries include spread; categorical summaries include total variation.
    Pairwise Pearson and Spearman correlations are compared where possible.
    """
    source_rows = _align_plain_rows(columns, source, source)
    generated_rows = _align_plain_rows(columns, source, generated)
    roles = _column_roles(columns, _text_rows(columns, source))
    column_stats: dict[str, Any] = {}
    for column in columns:
        # Identifiers can look numeric, but their mean or category shares are
        # not useful quality metrics and can expose many unique values.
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
    correlation_report = _compare_correlations(source_rows, generated_rows, numeric_columns)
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


def _shared_histogram(source_values: list[float], generated_values: list[float], bins: int = 8) -> dict[str, Any] | None:
    values = source_values + generated_values
    if not values:
        return None
    low = min(values)
    high = max(values)
    if low == high:
        return {
            "labels": [f"{low:.4g}"],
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

    labels = [f"{low + index * width:.4g}-{low + (index + 1) * width:.4g}" for index in range(bin_count)]
    return {"labels": labels, "source": counts(source_values), "generated": counts(generated_values)}


def _compare_correlations(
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
    # Two points make Pearson ±1 whenever both sides vary, so pairs shorter than 3 are omitted.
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


def _column_roles(columns: list[str], rows: list[dict[str, str | None]]) -> dict[str, str]:
    roles: dict[str, str] = {}
    for column in columns:
        values = [row.get(column) for row in rows]
        present = [value for value in values if value not in (None, "")]
        if _ID_NAME.fullmatch(column.strip()) or _unique_integers(values, len(rows)):
            roles[column] = "id"
        elif present and all(_INT_TEXT.fullmatch(value) for value in present):
            roles[column] = "integer"
        elif present and all(_NUMBER_TEXT.fullmatch(value.replace(" ", "").replace("\u00a0", "")) for value in present):
            roles[column] = "number"
        else:
            roles[column] = "category"
    return roles


def _unique_integers(values: list[str | None], row_count: int) -> bool:
    if row_count < 2 or any(value in (None, "") for value in values):
        return False
    if not all(isinstance(value, str) and _INT_TEXT.fullmatch(value) for value in values):
        return False
    numbers = [int(value) for value in values if value is not None]
    return len(set(numbers)) == row_count


def _coerce_cell(value: str | None, role: str) -> Any:
    if value in (None, ""):
        return None
    if role == "integer" or (role == "id" and _INT_TEXT.fullmatch(value)):
        return int(value)
    if role == "number":
        normalized = value.replace("\u00a0", "").replace(" ", "")
        if "," in normalized and "." not in normalized:
            normalized = normalized.replace(",", ".")
        return Decimal(normalized)
    return value


def _observed_range(rows: list[dict[str, Any]], column: str) -> tuple[Any, Any, int]:
    values = [row[column] for row in rows if row[column] is not None]
    scale = 0
    for value in values:
        if isinstance(value, Decimal):
            exponent = value.as_tuple().exponent
            if isinstance(exponent, int):
                scale = max(scale, -exponent)
    return min(values), max(values), scale


def _nudge_number(value: Any, bounds: tuple[Any, Any, int], role: str, rng: random.Random) -> Any:
    if value is None:
        return None
    low, high, scale = bounds
    if low == high:
        return value
    if role == "integer":
        step = max(1, (int(high) - int(low)) // 5)
        updated = int(value) + rng.randint(-step, step)
        return min(int(high), max(int(low), updated))
    delta = (high - low) * Decimal(str(round(rng.uniform(-0.15, 0.15), 6)))
    updated = value + delta
    if updated < low:
        updated = low
    if updated > high:
        updated = high
    return updated.quantize(Decimal(10) ** -scale)


def _plan_identifiers(values: list[Any], count: int) -> list[Any]:
    present = [value for value in values if value is not None]
    if present and all(isinstance(value, int) and not isinstance(value, bool) for value in present):
        used = set(present)
        nxt = max(used) + 1
        planned: list[Any] = []
        for _ in range(count):
            while nxt in used:
                nxt += 1
            planned.append(nxt)
            used.add(nxt)
            nxt += 1
        return planned
    used_text = {str(value) for value in present}
    planned = []
    serial = 1
    for _ in range(count):
        candidate = f"id-{serial}"
        while candidate in used_text:
            serial += 1
            candidate = f"id-{serial}"
        planned.append(candidate)
        used_text.add(candidate)
        serial += 1
    return planned


def _add(errors: list[str], message: str) -> None:
    if len(errors) < _ERROR_LIMIT:
        errors.append(message)
    elif len(errors) == _ERROR_LIMIT:
        errors.append("И ещё ошибки. Исправьте показанные и проверьте данные снова.")
