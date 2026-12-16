from __future__ import annotations

import random
import re
from decimal import Decimal
from typing import Any

_ID_NAME = re.compile(r"(?i)(^id$|.+_id$)")
_INT_TEXT = re.compile(r"-?\d+\Z")
_NUMBER_TEXT = re.compile(r"-?\d+(?:[.,]\d+)?\Z")


def generate_like(
    columns: list[str],
    rows: list[dict[str, str | None]],
    count: int,
    seed: int = 42,
) -> list[dict[str, Any]]:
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
    if mode == "copy":
        return generate_copy(columns, rows, count, seed)
    if mode == "template":
        return generate_like(columns, rows, count, seed)
    if mode == "independent":
        return generate_independent(columns, rows, count, seed)
    raise ValueError("Режим CSV неизвестен")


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
