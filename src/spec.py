"""User schema for synthetic tables, columns and foreign keys."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,62}\Z")
PROJECT_SCHEMA = "synthetic_demo"
TYPES = ("integer", "number", "text")
DISTRIBUTIONS = ("sequence", "uniform", "choice")
MAX_TABLES = 12
MAX_COLUMNS = 32
MAX_ROWS = 100_000
MAX_CATEGORIES = 50
INT32_MIN = -2_147_483_648
INT32_MAX = 2_147_483_647

_TABLE_KEYS = {"name", "rows", "primary_key", "columns"}
_COLUMN_KEYS = {
    "name",
    "type",
    "required",
    "unique",
    "minimum",
    "maximum",
    "exclusive_minimum",
    "exclusive_maximum",
    "categories",
    "decimals",
    "distribution",
    "references",
}
_DISTRIBUTION_KEYS = {"kind", "start", "minimum", "maximum", "weights"}
_REFERENCE_KEYS = {"table", "column"}


@dataclass(frozen=True)
class Distribution:
    kind: str
    start: int | None = None
    minimum: int | float | None = None
    maximum: int | float | None = None
    weights: tuple[float, ...] | None = None


@dataclass(frozen=True)
class Reference:
    table: str
    column: str


@dataclass(frozen=True)
class Column:
    name: str
    type: str
    required: bool
    unique: bool
    minimum: int | float | None
    maximum: int | float | None
    exclusive_minimum: bool
    exclusive_maximum: bool
    categories: tuple[str, ...] | None
    decimals: int | None
    distribution: Distribution | None
    references: Reference | None


@dataclass(frozen=True)
class TableSpec:
    name: str
    rows: int
    primary_key: str
    columns: tuple[Column, ...]

    def column(self, name: str) -> Column:
        for item in self.columns:
            if item.name == name:
                return item
        raise KeyError(name)


@dataclass(frozen=True)
class Spec:
    tables: tuple[TableSpec, ...]
    source: dict[str, Any]

    def table(self, name: str) -> TableSpec:
        for item in self.tables:
            if item.name == name:
                return item
        raise KeyError(name)

    def parents_first(self) -> tuple[TableSpec, ...]:
        return tuple(self.table(name) for name in _topological_names(self.tables))

    def children_first(self) -> tuple[TableSpec, ...]:
        return tuple(reversed(self.parents_first()))


def load_spec(source: bytes | str | Path | Mapping[str, Any]) -> Spec:
    """Load a schema from JSON bytes, text, a path, or an already parsed object."""
    if isinstance(source, Mapping):
        raw = dict(source)
    else:
        if isinstance(source, Path):
            text = source.read_text(encoding="utf-8-sig")
        elif isinstance(source, bytes):
            text = source.decode("utf-8-sig")
        else:
            text = source
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Схема не является JSON: {exc.msg}") from exc
        if not isinstance(parsed, dict):
            raise ValueError("Схема должна быть JSON-объектом")
        raw = parsed
    tables = _parse_tables(raw)
    _check_references(tables)
    return Spec(tables=tuple(tables), source=raw)


def check_identifier(name: str, label: str) -> None:
    if not isinstance(name, str) or not _IDENT_RE.fullmatch(name):
        raise ValueError(f"{label}: имя «{name}» должно быть латинским идентификатором")
    if name.lower().startswith("pg_"):
        raise ValueError(f"{label}: имя «{name}» зарезервировано PostgreSQL")


def _parse_tables(raw: Mapping[str, Any]) -> list[TableSpec]:
    unknown = set(raw) - {"tables"}
    if unknown:
        names = ", ".join(sorted(unknown))
        raise ValueError(f"В схеме неизвестные поля: {names}")
    tables = raw.get("tables")
    if not isinstance(tables, list) or not tables:
        raise ValueError("В схеме нужен непустой список tables")
    if len(tables) > MAX_TABLES:
        raise ValueError(f"Таблиц больше {MAX_TABLES}")
    parsed: list[TableSpec] = []
    seen: set[str] = set()
    for index, item in enumerate(tables):
        table = _parse_table(item, f"tables[{index}]")
        if table.name in seen:
            raise ValueError(f"Имя таблицы повторяется: {table.name}")
        seen.add(table.name)
        parsed.append(table)
    return parsed


def _parse_table(raw: Any, path: str) -> TableSpec:
    if not isinstance(raw, dict):
        raise ValueError(f"{path}: таблица должна быть объектом")
    _reject_unknown(raw, _TABLE_KEYS, path)
    name = raw.get("name")
    check_identifier(str(name), f"{path}.name")
    rows = _require_int(raw.get("rows"), f"{path}.rows", 1, MAX_ROWS)
    primary = raw.get("primary_key")
    if isinstance(primary, list):
        raise ValueError(f"{path}.primary_key: составной ключ пока не поддерживается")
    check_identifier(str(primary), f"{path}.primary_key")
    columns_raw = raw.get("columns")
    if not isinstance(columns_raw, list) or not columns_raw:
        raise ValueError(f"{path}.columns: нужен непустой список колонок")
    if len(columns_raw) > MAX_COLUMNS:
        raise ValueError(f"{path}: колонок больше {MAX_COLUMNS}")
    columns: list[Column] = []
    seen: set[str] = set()
    for index, item in enumerate(columns_raw):
        column = _parse_column(item, f"{path}.columns[{index}]", rows)
        if column.name in seen:
            raise ValueError(f"{path}: колонка {column.name} повторяется")
        seen.add(column.name)
        columns.append(column)
    if str(primary) not in seen:
        raise ValueError(f"{path}: primary_key {primary} нет среди колонок")
    primary_column = next(column for column in columns if column.name == primary)
    if not primary_column.required or not primary_column.unique:
        raise ValueError(f"{path}: первичный ключ {primary} должен быть обязательным и уникальным")
    if primary_column.type != "integer":
        raise ValueError(f"{path}: первичный ключ {primary} должен быть integer")
    return TableSpec(str(name), rows, str(primary), tuple(columns))


def _parse_column(raw: Any, path: str, table_rows: int) -> Column:
    if not isinstance(raw, dict):
        raise ValueError(f"{path}: колонка должна быть объектом")
    _reject_unknown(raw, _COLUMN_KEYS, path)
    name = raw.get("name")
    check_identifier(str(name), f"{path}.name")
    column_type = raw.get("type")
    if column_type not in TYPES:
        allowed = ", ".join(TYPES)
        raise ValueError(f"{path}.type: нужен один из типов {allowed}")
    required = _bool_value(raw.get("required", True), f"{path}.required")
    unique = _bool_value(raw.get("unique", False), f"{path}.unique")
    exclusive_minimum = _bool_value(raw.get("exclusive_minimum", False), f"{path}.exclusive_minimum")
    exclusive_maximum = _bool_value(raw.get("exclusive_maximum", False), f"{path}.exclusive_maximum")
    categories = _categories(raw.get("categories"), path, column_type)
    decimals = _decimals(raw.get("decimals"), path, column_type)
    references = _reference(raw.get("references"), path)
    if references and not required:
        raise ValueError(f"{path}: внешний ключ должен быть обязательным")
    minimum = _bound(raw.get("minimum"), path, "minimum", column_type)
    maximum = _bound(raw.get("maximum"), path, "maximum", column_type)
    distribution = _distribution(raw.get("distribution"), path, column_type, categories)
    if categories and distribution is None:
        distribution = Distribution("choice")
    if references and distribution is not None:
        raise ValueError(f"{path}: у внешнего ключа не задают distribution")
    if required and distribution is None and references is None:
        raise ValueError(f"{path}: для обязательной колонки нужно distribution или references")
    if unique and distribution is not None and distribution.kind == "choice":
        if categories is not None and table_rows > len(categories):
            raise ValueError(f"{path}: уникальных категорий меньше, чем строк")
    if unique and distribution is not None and distribution.kind == "uniform" and column_type == "integer":
        span = int(distribution.maximum) - int(distribution.minimum) + 1
        if table_rows > span:
            raise ValueError(f"{path}: диапазон distribution меньше числа строк")
    column = Column(
        str(name),
        column_type,
        required,
        unique,
        minimum,
        maximum,
        exclusive_minimum,
        exclusive_maximum,
        categories,
        decimals,
        distribution,
        references,
    )
    _check_bounds(column, path, table_rows)
    return column


def _distribution(
    raw: Any,
    path: str,
    column_type: str,
    categories: tuple[str, ...] | None,
) -> Distribution | None:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError(f"{path}.distribution: нужен объект")
    _reject_unknown(raw, _DISTRIBUTION_KEYS, f"{path}.distribution")
    kind = raw.get("kind")
    if kind not in DISTRIBUTIONS:
        allowed = ", ".join(DISTRIBUTIONS)
        raise ValueError(f"{path}.distribution.kind: нужен один из видов {allowed}")
    if kind == "sequence":
        if column_type != "integer":
            raise ValueError(f"{path}.distribution: sequence допустим только для integer")
        start = _require_int(raw.get("start", 1), f"{path}.distribution.start", INT32_MIN, INT32_MAX)
        return Distribution("sequence", start=start)
    if kind == "uniform":
        if column_type not in {"integer", "number"}:
            raise ValueError(f"{path}.distribution: uniform допустим для integer и number")
        minimum = _bound(raw.get("minimum"), f"{path}.distribution", "minimum", column_type)
        maximum = _bound(raw.get("maximum"), f"{path}.distribution", "maximum", column_type)
        if minimum is None or maximum is None:
            raise ValueError(f"{path}.distribution: для uniform нужны minimum и maximum")
        if minimum > maximum:
            raise ValueError(f"{path}.distribution: minimum больше maximum")
        return Distribution("uniform", minimum=minimum, maximum=maximum)
    weights = _weights(raw.get("weights"), path, categories)
    if not categories:
        raise ValueError(f"{path}.distribution: для choice нужны categories")
    return Distribution("choice", weights=weights)


def _reference(raw: Any, path: str) -> Reference | None:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError(f"{path}.references: нужен объект")
    _reject_unknown(raw, _REFERENCE_KEYS, f"{path}.references")
    table = raw.get("table")
    column = raw.get("column")
    check_identifier(str(table), f"{path}.references.table")
    check_identifier(str(column), f"{path}.references.column")
    return Reference(str(table), str(column))


def _categories(raw: Any, path: str, column_type: str) -> tuple[str, ...] | None:
    if raw is None:
        return None
    if column_type != "text":
        raise ValueError(f"{path}.categories: категории задаются только для text")
    if not isinstance(raw, list) or not raw:
        raise ValueError(f"{path}.categories: нужен непустой список")
    if len(raw) > MAX_CATEGORIES:
        raise ValueError(f"{path}.categories: значений больше {MAX_CATEGORIES}")
    values: list[str] = []
    for item in raw:
        if not isinstance(item, str) or not item.strip():
            raise ValueError(f"{path}.categories: значения должны быть непустыми строками")
        values.append(item)
    if len(values) != len(set(values)):
        raise ValueError(f"{path}.categories: значения повторяются")
    return tuple(values)


def _weights(raw: Any, path: str, categories: tuple[str, ...] | None) -> tuple[float, ...] | None:
    if raw is None:
        return None
    if not isinstance(raw, list) or categories is None or len(raw) != len(categories):
        raise ValueError(f"{path}.distribution.weights: длина должна совпадать с categories")
    weights: list[float] = []
    for item in raw:
        if isinstance(item, bool) or not isinstance(item, (int, float)) or item <= 0:
            raise ValueError(f"{path}.distribution.weights: веса должны быть больше нуля")
        weights.append(float(item))
    return tuple(weights)


def _decimals(raw: Any, path: str, column_type: str) -> int | None:
    if raw is None:
        return 2 if column_type == "number" else None
    if column_type != "number":
        raise ValueError(f"{path}.decimals: поле допустимо только для number")
    return _require_int(raw, f"{path}.decimals", 0, 6)


def _bound(raw: Any, path: str, field: str, column_type: str) -> int | float | None:
    if raw is None:
        return None
    if column_type == "text":
        raise ValueError(f"{path}.{field}: диапазон допустим для integer и number")
    if column_type == "integer":
        return _require_int(raw, f"{path}.{field}", INT32_MIN, INT32_MAX)
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        raise ValueError(f"{path}.{field}: нужно число")
    return raw


def _check_bounds(column: Column, path: str, table_rows: int) -> None:
    if column.minimum is not None and column.maximum is not None and column.minimum > column.maximum:
        raise ValueError(f"{path}: minimum больше maximum")
    if column.distribution is None or column.references is not None:
        return
    if column.distribution.kind == "sequence":
        start = 1 if column.distribution.start is None else column.distribution.start
        last = start + table_rows - 1
        if last > INT32_MAX:
            raise ValueError(f"{path}: sequence не помещается в integer")
        _value_inside(column, start, path)
        _value_inside(column, last, path)
        return
    if column.distribution.kind == "uniform":
        _value_inside(column, column.distribution.minimum, path)
        _value_inside(column, column.distribution.maximum, path)


def _value_inside(column: Column, value: int | float | None, path: str) -> None:
    if value is None:
        return
    if column.minimum is not None:
        if column.exclusive_minimum and value <= column.minimum:
            raise ValueError(f"{path}: distribution выходит за минимум колонки")
        if not column.exclusive_minimum and value < column.minimum:
            raise ValueError(f"{path}: distribution выходит за минимум колонки")
    if column.maximum is not None:
        if column.exclusive_maximum and value >= column.maximum:
            raise ValueError(f"{path}: distribution выходит за максимум колонки")
        if not column.exclusive_maximum and value > column.maximum:
            raise ValueError(f"{path}: distribution выходит за максимум колонки")


def _check_references(tables: list[TableSpec]) -> None:
    by_name = {table.name: table for table in tables}
    for table in tables:
        for column in table.columns:
            if column.references is None:
                continue
            parent = by_name.get(column.references.table)
            if parent is None:
                raise ValueError(f"{table.name}.{column.name}: нет таблицы {column.references.table}")
            try:
                target = parent.column(column.references.column)
            except KeyError:
                raise ValueError(
                    f"{table.name}.{column.name}: нет колонки {column.references.table}.{column.references.column}"
                ) from None
            if target.type != column.type:
                raise ValueError(f"{table.name}.{column.name}: тип внешнего ключа не совпадает с целевой колонкой")
            if not target.unique:
                raise ValueError(f"{table.name}.{column.name}: целевая колонка должна быть уникальной")
            if column.unique and table.rows > parent.rows:
                raise ValueError(f"{table.name}.{column.name}: уникальных значений родителя меньше, чем строк")
    _topological_names(tables)


def _topological_names(tables: list[TableSpec] | tuple[TableSpec, ...]) -> list[str]:
    dependencies = {table.name: set() for table in tables}
    for table in tables:
        for column in table.columns:
            if column.references is not None:
                dependencies[table.name].add(column.references.table)
    pending = [table.name for table in tables]
    order: list[str] = []
    while pending:
        ready = [name for name in pending if not dependencies[name]]
        if not ready:
            raise ValueError("В связях таблиц есть цикл")
        nxt = ready[0]
        pending.remove(nxt)
        order.append(nxt)
        for name in pending:
            dependencies[name].discard(nxt)
    return order


def _reject_unknown(raw: Mapping[str, Any], allowed: set[str], path: str) -> None:
    unknown = set(raw) - allowed
    if unknown:
        names = ", ".join(sorted(unknown))
        raise ValueError(f"{path}: неизвестные поля {names}")


def _bool_value(value: Any, path: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"{path}: нужно true или false")
    return value


def _require_int(value: Any, path: str, low: int, high: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{path}: нужно целое число")
    if value < low or value > high:
        raise ValueError(f"{path}: число вне диапазона {low}..{high}")
    return value
