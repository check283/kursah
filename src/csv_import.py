from __future__ import annotations

import csv
import io
from pathlib import Path


def table_name_from_filename(filename: str) -> str:
    stem = Path(filename).stem.strip()
    if not stem or stem in {".", ".."}:
        raise ValueError(f"{filename}: из имени файла не получается имя таблицы")
    return stem


def read_plain_csv(filename: str, raw: bytes) -> tuple[str, list[str], list[dict[str, str | None]], list[str]]:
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
