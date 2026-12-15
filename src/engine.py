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

    ``exact_row_share`` is the share of generated rows that repeat a source row
    exactly. Numeric columns report mean and median. Text columns report the
    share of each category. Both sides use the column roles of the source.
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
            column_stats[column] = {
                "mean": {
                    "source": _plain_center(source_rows, column, statistics.mean),
                    "generated": _plain_center(generated_rows, column, statistics.mean),
                },
                "median": {
                    "source": _plain_center(source_rows, column, statistics.median),
                    "generated": _plain_center(generated_rows, column, statistics.median),
                },
            }
        else:
            categories = sorted(
                {
                    row[column]
                    for row in source_rows + generated_rows
                    if isinstance(row.get(column), str)
                }
            )
            column_stats[column] = {
                "share": {
                    category: {
                        "source": _plain_share(source_rows, column, category),
                        "generated": _plain_share(generated_rows, column, category),
                    }
                    for category in categories
                }
            }
    return {
        "tables": {
            table: {
                "rows": {"source": len(source), "generated": len(generated)},
                "exact_row_share": _exact_row_share(columns, source_rows, generated_rows),
                "columns": column_stats,
            }
        }
    }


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
