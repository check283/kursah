from __future__ import annotations

import random
from decimal import Decimal
from typing import Any

from .spec import INT32_MAX, INT32_MIN, Column, Spec, TableSpec

Rows = dict[str, list[dict[str, Any]]]
_ERROR_LIMIT = 50


def generate(spec: Spec, seed: int = 42) -> Rows:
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


def constraint_report(spec: Spec, tables: Rows) -> dict[str, Any]:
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


def _add(errors: list[str], message: str) -> None:
    if len(errors) < _ERROR_LIMIT:
        errors.append(message)
    elif len(errors) == _ERROR_LIMIT:
        errors.append("И ещё ошибки. Исправьте показанные и проверьте данные снова.")
