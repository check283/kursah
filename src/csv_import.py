"""Load CSV files described by a user schema."""
from __future__ import annotations

import csv
import io
import re
from decimal import Decimal
from pathlib import Path
from typing import Any

from .engine import Rows, validate_dataset, validate_table
from .spec import INT32_MAX, INT32_MIN, Column, Spec, TableSpec

_INT_RE = re.compile(r"-?\d+\Z")
_NUMBER_RE = re.compile(r"-?\d+(?:\.\d+)?\Z")


def table_name_from_filename(filename: str) -> str:
    """Use the file stem as the table name, whatever the user called the file."""
    stem = Path(filename).stem.strip()
    if not stem or stem in {".", ".."}:
        raise ValueError(f"{filename}: из имени файла не получается имя таблицы")
    return stem


def read_plain_csv(filename: str, raw: bytes) -> tuple[str, list[str], list[dict[str, str | None]], list[str]]:
    """Read one CSV that is not tied to a JSON schema."""
    try:
        label = table_name_from_filename(filename)
    except ValueError as exc:
        return filename, [], [], [str(exc)]
    text, error = _decode(raw, label)
    if error or text is None:
        return label, [], [], [error or f"{label}: файл пустой"]
    header_line = text.splitlines()[0]
    delimiter = ";" if header_line.count(";") > header_line.count(",") else ","
    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    if not reader.fieldnames:
        return label, [], [], [f"{label}: нет строки заголовка"]
    fields = [name.strip() if name else "" for name in reader.fieldnames]
    if any(not name for name in fields):
        return label, [], [], [f"{label}: в заголовке есть пустое имя колонки"]
    reader.fieldnames = fields
    duplicates = sorted({name for name in fields if fields.count(name) > 1})
    if duplicates:
        return label, fields, [], [f"{label}: в заголовке повторяется колонка {', '.join(duplicates)}"]
    rows: list[dict[str, str | None]] = []
    for raw_row in reader:
        values = [value for key, value in raw_row.items() if key is not None]
        if all(value is None or not str(value).strip() for value in values):
            continue
        rows.append({field: _plain_cell(raw_row.get(field)) for field in fields})
    if not rows:
        return label, fields, [], [f"{label}: нет строк с данными"]
    return label, fields, rows, []


def read_tables(spec: Spec, files: dict[str, bytes]) -> tuple[Rows | None, list[str]]:
    """Parse one CSV per table and accept the dataset only when the schema checks pass."""
    tables: Rows = {}
    line_numbers: dict[str, list[int]] = {}
    errors: list[str] = []
    for table in spec.tables:
        raw = files.get(table.name)
        if raw is None:
            errors.append(f"{table.name}: файл не передан")
            continue
        rows, lines, table_errors = _read_table(table, raw)
        errors.extend(table_errors)
        if rows is not None and not table_errors:
            tables[table.name] = rows
            line_numbers[table.name] = lines
    if len(tables) == len(spec.tables):
        errors.extend(validate_dataset(spec, tables, line_numbers))
    else:
        for table in spec.tables:
            if table.name in tables:
                errors.extend(validate_table(table, tables[table.name], line_numbers[table.name]))
    if errors:
        return None, errors
    return tables, []


def _read_table(table: TableSpec, raw: bytes) -> tuple[list[dict[str, Any]] | None, list[int], list[str]]:
    text, error = _decode(raw, table.name)
    if error or text is None:
        return None, [], [error or f"{table.name}: файл пустой"]
    header_line = text.splitlines()[0]
    delimiter = ";" if header_line.count(";") > header_line.count(",") else ","
    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    if not reader.fieldnames:
        return None, [], [f"{table.name}: нет строки заголовка"]
    fields = [name.strip() if name else "" for name in reader.fieldnames]
    if any(not name for name in fields):
        return None, [], [f"{table.name}: в заголовке есть пустое имя колонки"]
    reader.fieldnames = fields
    duplicates = sorted({name for name in fields if fields.count(name) > 1})
    if duplicates:
        return None, [], [f"{table.name}: в заголовке повторяется колонка {', '.join(duplicates)}"]
    required = [column.name for column in table.columns if column.required]
    missing = [name for name in required if name not in fields]
    if missing:
        return None, [], [f"{table.name}: нет обязательных колонок: {', '.join(missing)}"]
    rows: list[dict[str, Any]] = []
    lines: list[int] = []
    errors: list[str] = []
    for line_no, raw_row in enumerate(reader, start=2):
        values = [value for key, value in raw_row.items() if key is not None]
        if all(value is None or not str(value).strip() for value in values):
            continue
        parsed, row_errors = _parse_row(table, raw_row, line_no)
        errors.extend(row_errors)
        if not row_errors:
            rows.append(parsed)
            lines.append(line_no)
    if not errors and not rows:
        errors.append(f"{table.name}: нет строк с данными")
    if errors:
        return None, [], errors
    return rows, lines, []


def _parse_row(table: TableSpec, raw_row: dict[str, str | None], line_no: int) -> tuple[dict[str, Any], list[str]]:
    row: dict[str, Any] = {}
    errors: list[str] = []
    for column in table.columns:
        value, error = _parse_cell(column, raw_row.get(column.name))
        if error:
            errors.append(f"{table.name}, строка {line_no}: {error}")
        row[column.name] = value
    return row, errors


def _parse_cell(column: Column, raw: str | None) -> tuple[Any, str | None]:
    text = "" if raw is None else str(raw).strip()
    if not text:
        if column.required:
            return None, f"поле {column.name} не заполнено"
        return None, None
    if column.type == "integer":
        if not _INT_RE.fullmatch(text):
            return None, f"поле {column.name} должно быть целым числом, сейчас «{text}»"
        number = int(text)
        if number < INT32_MIN or number > INT32_MAX:
            return None, f"поле {column.name} не помещается в integer"
        return number, None
    if column.type == "number":
        normalized = text.replace("\u00a0", "").replace(" ", "")
        if "," in normalized and "." not in normalized:
            normalized = normalized.replace(",", ".")
        if not _NUMBER_RE.fullmatch(normalized):
            return None, f"поле {column.name} должно быть числом, сейчас «{text}»"
        return Decimal(normalized), None
    return text, None


def _plain_cell(raw: str | None) -> str | None:
    if raw is None:
        return None
    text = str(raw).strip()
    return text or None


def _decode(raw: bytes, label: str) -> tuple[str | None, str | None]:
    if not raw or not raw.strip():
        return None, f"{label}: файл пустой"
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = raw.decode("cp1251")
        except UnicodeDecodeError:
            return None, f"{label}: файл не читается как текст UTF-8"
    if not text.strip():
        return None, f"{label}: файл пустой"
    return text, None
