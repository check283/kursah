"""Streamlit interface: plain CSV first, optional JSON schema for relations."""
from __future__ import annotations

import csv
import io
import json

import streamlit as st

from src.csv_import import read_plain_csv, read_tables
from src.database import check_connection, save_dataset
from src.engine import Rows, generate, generate_like, metrics, plain_compare, validate_dataset
from src.spec import PROJECT_SCHEMA, Spec, load_spec


def _schema_token(spec: Spec) -> str:
    return json.dumps(spec.source, ensure_ascii=False, sort_keys=True)


def _csv_bytes(columns: list[str], rows: list[dict]) -> bytes:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=columns)
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue().encode("utf-8-sig")


def _show_dataset(spec: Spec, tables: Rows, title: str, key: str) -> None:
    st.subheader(title)
    errors = validate_dataset(spec, tables)
    if errors:
        st.warning(f"Обнаружено нарушений: {len(errors)}")
        for message in errors:
            st.text(message)
    else:
        st.success("Все проверки ограничений пройдены")
    summary = metrics(spec, tables)
    counts = st.columns(min(4, len(spec.tables)))
    for column, table in zip(counts, spec.tables):
        column.metric(table.name, summary["tables"][table.name]["rows"])
    for table in spec.tables:
        rows = tables[table.name]
        st.markdown(f"**{table.name}**")
        st.caption(f"Показаны первые 100 из {len(rows)}" if len(rows) > 100 else f"Строк: {len(rows)}")
        st.dataframe(rows[:100], width="stretch")
        st.download_button(
            f"Скачать {table.name}.csv",
            _csv_bytes([item.name for item in table.columns], rows),
            f"{table.name}.csv",
            "text/csv",
            key=f"download-{key}-{table.name}",
        )
    st.subheader("Статистики")
    st.json(summary)
    st.subheader("PostgreSQL")
    st.caption(f"Запись идёт только в схему {PROJECT_SCHEMA} и только в таблицы из JSON. Другие таблицы не очищаются.")
    if st.button("Проверить подключение", key=f"ping-{key}"):
        try:
            st.success(check_connection())
        except Exception as exc:
            st.error(f"Не удалось подключиться: {exc}")
    if st.button("Сохранить в PostgreSQL", disabled=bool(errors), key=key):
        try:
            save_dataset(spec, tables)
            names = ", ".join(table.name for table in spec.tables)
            st.success(f"Сохранены таблицы {names} в схему {PROJECT_SCHEMA}")
        except Exception as exc:
            st.error(f"Не удалось сохранить данные: {exc}")


def _show_plain(
    name: str,
    columns: list[str],
    rows: list[dict],
    key: str,
    source: list[dict],
) -> None:
    st.markdown(f"**{name}**")
    st.caption(f"Показаны первые 100 из {len(rows)}" if len(rows) > 100 else f"Строк: {len(rows)}")
    st.dataframe(rows[:100], width="stretch")
    st.download_button(
        f"Скачать {name}.csv",
        _csv_bytes(columns, rows),
        f"{name}.csv",
        "text/csv",
        key=f"download-plain-{key}-{name}",
    )
    compared = plain_compare(name, columns, source, rows)["tables"][name]
    sizes = st.columns(3)
    sizes[0].metric("Строк в источнике", compared["rows"]["source"])
    sizes[1].metric("Строк в результате", compared["rows"]["generated"])
    sizes[2].metric("Доля точных строк", compared["exact_row_share"])
    numeric_rows = []
    share_rows = []
    for column, stats in compared["columns"].items():
        if "mean" in stats:
            numeric_rows.append(
                {
                    "колонка": column,
                    "среднее, источник": stats["mean"]["source"],
                    "среднее, результат": stats["mean"]["generated"],
                    "медиана, источник": stats["median"]["source"],
                    "медиана, результат": stats["median"]["generated"],
                }
            )
        shares = stats.get("share") or {}
        for category, pair in shares.items():
            share_rows.append(
                {
                    "колонка": column,
                    "значение": category,
                    "доля, источник": pair["source"],
                    "доля, результат": pair["generated"],
                }
            )
    if numeric_rows:
        st.dataframe(numeric_rows, width="stretch", hide_index=True)
    if share_rows:
        st.dataframe(share_rows, width="stretch", hide_index=True)


st.set_page_config(page_title="Генератор синтетических данных", page_icon="🧪", layout="wide")
st.title("Генератор синтетических данных")
st.caption("Загрузите один или несколько CSV. Имя таблицы берётся из имени файла.")

with st.sidebar:
    st.header("Генерация")
    seed = st.number_input("Начальное значение генератора", min_value=0, value=42, step=1)
    row_count = st.number_input("Количество строк", min_value=1, max_value=100_000, value=100, step=1)

several = st.checkbox("Несколько CSV")
if several:
    uploads = st.file_uploader("CSV-файлы", type=["csv"], accept_multiple_files=True, key="csv-many") or []
else:
    one = st.file_uploader("CSV-файл", type=["csv"], key="csv-one")
    uploads = [one] if one is not None else []
parsed: list[tuple[str, list[str], list[dict]]] = []
seen_names: set[str] = set()
plain_errors: list[str] = []
if not uploads:
    st.info("Загрузите CSV, чтобы получить новые строки по образцу файла.")
else:
    for item in uploads:
        name, columns, rows, errors = read_plain_csv(item.name, item.getvalue())
        plain_errors.extend(errors)
        if errors:
            continue
        if name in seen_names:
            plain_errors.append(f"{name}: имя таблицы повторяется")
            continue
        seen_names.add(name)
        parsed.append((name, columns, rows))
    if plain_errors:
        st.error("CSV не разобран. Генерация недоступна.")
        for message in plain_errors:
            st.text(message)
    else:
        for name, columns, rows in parsed:
            st.markdown(f"**{name}**")
            st.caption("Колонки: " + ", ".join(columns))
            st.dataframe(rows[:20], width="stretch")
        if st.button("Сгенерировать по CSV", type="primary"):
            try:
                st.session_state.plain_generated = [
                    (name, columns, generate_like(columns, rows, int(row_count), int(seed)))
                    for name, columns, rows in parsed
                ]
                st.session_state.plain_token = tuple(item.name for item in uploads)
            except ValueError as exc:
                st.session_state.plain_generated = None
                st.error(str(exc))
        generated_plain = st.session_state.get("plain_generated")
        if generated_plain and st.session_state.get("plain_token") == tuple(item.name for item in uploads):
            st.subheader("Сгенерированные строки")
            sources = {name: rows for name, _columns, rows in parsed}
            for name, columns, rows in generated_plain:
                _show_plain(name, columns, rows, "result", sources[name])

with st.expander("Дополнительные настройки: связи и правила"):
    st.caption("Необязательная JSON-схема нужна для связанных таблиц и записи в PostgreSQL. Обычные CSV в базу не пишутся.")
    schema_file = st.file_uploader("JSON-схема", type=["json"])
    if schema_file is None:
        st.caption("Схема не загружена.")
    else:
        try:
            spec = load_spec(schema_file.getvalue())
        except ValueError as exc:
            st.error(str(exc))
        else:
            token = _schema_token(spec)
            st.caption("Таблицы: " + ", ".join(table.name for table in spec.tables))
            if st.button("Сгенерировать по схеме", key="generate_schema"):
                try:
                    st.session_state.generated = generate(spec, int(seed))
                    st.session_state.generated_token = token
                except ValueError as exc:
                    st.session_state.generated = None
                    st.error(str(exc))
            generated = st.session_state.get("generated")
            if generated is not None and st.session_state.get("generated_token") == token:
                _show_dataset(spec, generated, "Данные по схеме", "save_generated")
            schema_uploads = {
                table.name: st.file_uploader(f"{table.name}.csv", type=["csv"], key=f"schema-csv-{table.name}")
                for table in spec.tables
            }
            if any(item is None for item in schema_uploads.values()):
                st.caption("Чтобы проверить CSV по схеме, загрузите файл для каждой её таблицы.")
            else:
                files = {name: item.getvalue() for name, item in schema_uploads.items() if item is not None}
                uploaded, upload_errors = read_tables(spec, files)
                if upload_errors or uploaded is None:
                    st.error("Проверка по схеме не пройдена. Сохранение в PostgreSQL недоступно.")
                    for message in upload_errors:
                        st.text(message)
                    st.button("Сохранить загруженные данные в PostgreSQL", disabled=True, key="save_uploaded")
                else:
                    _show_dataset(spec, uploaded, "Загруженные данные по схеме", "save_uploaded")
