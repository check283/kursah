from __future__ import annotations

import csv
import io
import json

import altair as alt
import pandas as pd
import streamlit as st

from src.csv_import import read_plain_csv
from src.database import check_connection, connection_parameters, save_dataset
from src.engine import (
    Rows,
    constraint_report,
    generate,
    validate_dataset,
)
from src.csv_engine import generate_plain
from src.csv_metrics import plain_compare
from src.metrics import metrics
from src.spec import PROJECT_SCHEMA, Spec, load_spec

_CSV_MODES = {
    "Копирование строк": "copy",
    "Генерация по шаблону": "template",
    "Независимые колонки": "independent",
}
_SOURCE_LABEL = "Исходные данные"
_GENERATED_LABEL = "Сгенерированные данные"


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
    report = constraint_report(spec, tables)
    checks = st.columns(3)
    checks[0].metric("Нарушения ограничений", report["violations"])
    checks[1].metric("Повторы уникальных значений", report["uniqueness"])
    checks[2].metric("Ошибки внешних ключей", report["foreign_keys"])
    st.caption("Уникальность и внешние ключи проверяются по JSON-схеме. В режиме обычного CSV этих правил нет.")
    st.subheader("PostgreSQL")
    st.caption(f"Запись идёт только в схему {PROJECT_SCHEMA} и только в таблицы из JSON. Другие таблицы не очищаются.")
    defaults = connection_parameters()
    with st.form(f"pg-connection-{key}"):
        st.text_input("Сервер", value=defaults["host"], key=f"pg-host-{key}")
        st.number_input("Порт", min_value=1, max_value=65535, value=defaults["port"], key=f"pg-port-{key}")
        st.text_input("База данных", value=defaults["dbname"], key=f"pg-db-{key}")
        st.text_input("Пользователь", value=defaults["user"], key=f"pg-user-{key}")
        password = st.text_input("Пароль PostgreSQL", type="password", key=f"pg-password-{key}")
        check = st.form_submit_button("Проверить подключение")
    connection_key = f"pg-connection-settings-{key}"
    if check:
        settings = {
            "host": st.session_state[f"pg-host-{key}"],
            "port": st.session_state[f"pg-port-{key}"],
            "dbname": st.session_state[f"pg-db-{key}"],
            "user": st.session_state[f"pg-user-{key}"],
            "password": password or defaults["password"],
        }
        if not settings["password"]:
            st.error("Введите пароль PostgreSQL в поле выше.")
            st.session_state.pop(connection_key, None)
        else:
            try:
                message = check_connection(settings)
                st.session_state[connection_key] = settings
                st.success(message)
            except Exception as exc:
                st.session_state.pop(connection_key, None)
                st.error(f"Не удалось подключиться: {exc}")
    settings = st.session_state.get(connection_key)
    if settings:
        st.caption("Подключение проверено. Пароль хранится только в текущей сессии приложения.")
    if st.button("Сохранить в PostgreSQL", disabled=bool(errors) or settings is None, key=key):
        try:
            save_dataset(spec, tables, settings)
            names = ", ".join(table.name for table in spec.tables)
            st.success(f"Сохранены таблицы {names} в схему {PROJECT_SCHEMA}")
        except Exception as exc:
            st.error(f"Не удалось сохранить данные: {exc}")


def _format_match_share(share: float | None) -> str:
    if share is None:
        return "нет"
    value = f"{share * 100:.2f}".rstrip("0").rstrip(".")
    return value.replace(".", ",") + "%"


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
    sizes = st.columns(4)
    sizes[0].metric("Строк в исходном CSV", compared["rows"]["source"])
    sizes[1].metric("Сгенерировано строк", compared["rows"]["generated"])
    sizes[2].metric("Полные совпадения", _format_match_share(compared["exact_row_share"]))
    sizes[3].metric(
        "Совпадения без ID",
        _format_match_share(compared["exact_non_id_row_share"]),
        help="Программа пропускает столбцы id, *_id и целочисленные столбцы без повторов. "
        "Эта проверка не гарантирует анонимность данных.",
    )
    st.caption("Совпадения без ID — доля новых строк, которые уже были в CSV, если не учитывать идентификаторы.")
    rules = compared["rule_checks"]
    rule_columns = st.columns(4)
    rule_columns[0].metric("Числа вне диапазона CSV", rules["numeric_out_of_range"])
    rule_columns[1].metric("Новые категории", rules["unseen_categories"])
    rule_columns[2].metric("Повторы ID", rules["duplicate_ids"])
    rule_columns[3].metric("ID из исходного CSV", rules["reused_source_ids"])
    st.caption("Новые строки сравниваются с исходным CSV. Правила из JSON действуют при генерации по схеме.")
    _show_column_comparison(compared)
    _show_correlation(compared["correlations"])


def _show_distribution(shares: pd.DataFrame, x_title: str) -> None:
    data = shares.rename_axis("Значение").reset_index().melt(
        id_vars="Значение", var_name="Набор", value_name="Доля"
    )
    order = [_SOURCE_LABEL, _GENERATED_LABEL]
    chart = (
        alt.Chart(data)
        .mark_bar()
        .encode(
            x=alt.X(
                "Значение:N",
                title=x_title,
                sort=None,
                axis=alt.Axis(labelAngle=-35 if len(shares) > 5 else 0, labelOverlap=False, labelLimit=145),
            ),
            xOffset=alt.XOffset("Набор:N", sort=order),
            y=alt.Y(
                "Доля:Q",
                title="Доля записей",
                stack=None,
                scale=alt.Scale(domainMin=0),
                axis=alt.Axis(
                    tickCount=5,
                    format="~f",
                    labelExpr="datum.value % 1 === 0 ? format(datum.value, '.1f') : datum.label",
                ),
            ),
            color=alt.Color(
                "Набор:N",
                sort=order,
                scale=alt.Scale(domain=order, range=["#4093df", "#e98a32"]),
                legend=alt.Legend(title=None, orient="top", labelLimit=260),
            ),
            tooltip=[
                alt.Tooltip("Значение:N", title=x_title),
                "Набор:N",
                alt.Tooltip("Доля:Q", format=".4~f"),
            ],
        )
        .properties(height=390 if len(shares) > 5 else 320)
    )
    st.altair_chart(chart, width="stretch")


def _show_column_comparison(compared: dict) -> None:
    numeric_rows = []
    for column, stats in compared["columns"].items():
        if "mean" not in stats:
            continue
        numeric_rows.append(
            {
                "колонка": column,
                "Среднее в CSV": stats["mean"]["source"],
                "Среднее после генерации": stats["mean"]["generated"],
                "Медиана в CSV": stats["median"]["source"],
                "Медиана после генерации": stats["median"]["generated"],
                "Разброс в CSV": stats["stdev"]["source"],
                "Разброс после генерации": stats["stdev"]["generated"],
            }
        )
        histogram = stats.get("histogram")
        if histogram:
            st.markdown(f"**{column}**")
            counts = pd.DataFrame(
                {_SOURCE_LABEL: histogram["source"], _GENERATED_LABEL: histogram["generated"]},
                index=histogram["labels"],
            )
            totals = counts.sum()
            st.caption(
                f"Доли среди заполненных строк. В исходном CSV — {totals[_SOURCE_LABEL]} "
                f"из {compared['rows']['source']}, после генерации — {totals[_GENERATED_LABEL]} "
                f"из {compared['rows']['generated']}."
            )
            _show_distribution(counts.div(totals), "Диапазон значений")
    if numeric_rows:
        st.dataframe(numeric_rows, width="stretch", hide_index=True)
    for column, stats in compared["columns"].items():
        shares = stats.get("share") or {}
        if not shares:
            continue
        ranked = sorted(shares, key=lambda item: max(shares[item]["source"], shares[item]["generated"]), reverse=True)
        shown = ranked[:12]
        frame = pd.DataFrame(
            {
                _SOURCE_LABEL: [shares[item]["source"] for item in shown],
                _GENERATED_LABEL: [shares[item]["generated"] for item in shown],
            },
            index=[("пусто" if item is None else str(item)) for item in shown],
        )
        st.markdown(f"**{column}**")
        if stats.get("total_variation") is not None:
            st.caption(f"Суммарное отклонение долей: {stats['total_variation']}")
        _show_distribution(frame, "Категория")
        if len(ranked) > len(shown):
            st.caption(f"На графике 12 значений из {len(ranked)}.")


def _show_correlation(report: dict) -> None:
    st.subheader("Корреляции")
    errors = report["mean_absolute_error"]
    mae = st.columns(2)
    mae[0].metric("Средняя абсолютная разница Пирсона", "нет" if errors["pearson"] is None else errors["pearson"])
    mae[1].metric("Средняя абсолютная разница Спирмена", "нет" if errors["spearman"] is None else errors["spearman"])
    if errors["pearson"] is not None or errors["spearman"] is not None:
        st.caption("Чем ближе разница к нулю, тем лучше сохранились связи между числовыми столбцами.")
    else:
        st.caption(
            "Недостаточно данных для сравнения. В каждом наборе нужны хотя бы три строки, "
            "где оба числовых столбца заполнены и значения в каждом меняются."
        )
    if report["skipped"]:
        skipped = ", ".join(f"{item['column']} ({item['reason']})" for item in report["skipped"])
        st.caption("Пропущены: " + skipped)
    if report["numeric_columns_omitted"]:
        st.caption(f"Сверх первых 20 числовых колонок не сравнивались: {report['numeric_columns_omitted']}.")
    if not report["pairs"]:
        return
    st.dataframe(
        [
            {
                "колонки": " и ".join(pair["columns"]),
                "Пирсон в CSV": pair["source_pearson"],
                "Пирсон после генерации": pair["generated_pearson"],
                "разница Пирсона": pair["pearson_abs_error"],
                "Спирмен в CSV": pair["source_spearman"],
                "Спирмен после генерации": pair["generated_spearman"],
                "разница Спирмена": pair["spearman_abs_error"],
            }
            for pair in report["pairs"]
        ],
        width="stretch",
        hide_index=True,
    )
    heat_rows = []
    for pair in report["pairs"]:
        left, right = pair["columns"]
        for side, value_key in ((_SOURCE_LABEL, "source_pearson"), (_GENERATED_LABEL, "generated_pearson")):
            value = pair[value_key]
            if value is None:
                continue
            heat_rows.append({"x": left, "y": right, "набор": side, "Пирсон": value})
            heat_rows.append({"x": right, "y": left, "набор": side, "Пирсон": value})
    if not heat_rows:
        return
    chart = (
        alt.Chart(pd.DataFrame(heat_rows))
        .mark_rect()
        .encode(
            x=alt.X("x:N", title=None),
            y=alt.Y("y:N", title=None),
            color=alt.Color("Пирсон:Q", scale=alt.Scale(domain=[-1, 1], scheme="blueorange")),
            tooltip=["набор", "x", "y", "Пирсон"],
        )
        .properties(height=220)
        .facet(column=alt.Column("набор:N", title=None))
    )
    st.altair_chart(chart, width="stretch")


st.set_page_config(page_title="Генератор синтетических данных", page_icon="🧪", layout="wide")
st.title("Генератор синтетических данных")
st.caption("Загрузите один или несколько CSV. Имя таблицы берётся из имени файла.")

with st.sidebar:
    st.header("Генерация")
    seed = st.number_input("Начальное значение генератора", min_value=0, value=42, step=1)
    row_count = st.number_input("Количество строк", min_value=1, max_value=100_000, value=100, step=1)
    mode_label = st.radio("Режим CSV", list(_CSV_MODES), index=1)
    mode = _CSV_MODES[mode_label]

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
        st.caption(
            "Копирование берёт не-идентификаторы из одной случайной строки файла и ставит новые идентификаторы. "
            "Шаблон сохраняет категории этой строки и сдвигает числа внутри наблюдаемого минимума и максимума. "
            "Независимые колонки выбирают каждое поле отдельно, поэтому связь между полями для этого режима не задана. "
            "Внешние ключи и границы из JSON здесь не задаются."
        )
        if st.button("Сгенерировать по CSV", type="primary"):
            try:
                st.session_state.plain_generated = [
                    (name, columns, generate_plain(columns, rows, int(row_count), int(seed), mode))
                    for name, columns, rows in parsed
                ]
                st.session_state.plain_token = (mode, tuple(item.name for item in uploads))
            except ValueError as exc:
                st.session_state.plain_generated = None
                st.error(str(exc))
        generated_plain = st.session_state.get("plain_generated")
        if generated_plain and st.session_state.get("plain_token") == (mode, tuple(item.name for item in uploads)):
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
            generated = None
            if st.session_state.get("generated_token") == token:
                generated = st.session_state.get("generated")
            if generated is not None:
                _show_dataset(spec, generated, "Данные по схеме", "save_generated")
