"""Streamlit interface for the synthetic data generator."""
import csv
import io
import streamlit as st
from src.database import check_connection, save_dataset
from src.generator import generate, metrics, validate

st.set_page_config(page_title="Генератор синтетических данных", page_icon="🧪", layout="wide")
st.title("Генератор синтетических данных для PostgreSQL")
st.caption("Учебный проект: заданные статистические свойства и ограничения СУБД")
with st.sidebar:
    st.header("Параметры генерации")
    rows = st.number_input("Количество заказов", min_value=10, max_value=100000, value=500, step=10)
    mode_labels = {"Копирование образцов": "copy", "Образцы с изменениями": "perturb", "Изменения и проверка правил": "validated"}
    mode_label = st.selectbox("Режим", list(mode_labels))
    seed = st.number_input("Начальное значение генератора", min_value=0, value=42, step=1)
    run = st.button("Сгенерировать", type="primary", use_container_width=True)
if "dataset" not in st.session_state or run:
    try:
        st.session_state.dataset = generate(int(rows), mode_labels[mode_label], int(seed))
    except ValueError as exc:
        st.error(str(exc))
dataset = st.session_state.get("dataset")
if dataset:
    errors = validate(dataset)
    if errors:
        st.warning(f"Обнаружено нарушений: {len(errors)}")
    else:
        st.success("Все проверки ограничений пройдены")
    summary = metrics(dataset)
    a, b, c, d = st.columns(4)
    a.metric("Клиентов", summary["customers"])
    b.metric("Заказов", summary["orders"])
    c.metric("Средний возраст", summary["age_mean"])
    d.metric("Средняя сумма", summary["amount_mean"])
    left, right = st.columns(2)
    with left:
        st.subheader("Клиенты")
        st.dataframe(dataset.customers[:100], use_container_width=True)
    with right:
        st.subheader("Заказы")
        st.dataframe(dataset.orders[:100], use_container_width=True)
    st.subheader("Статистики")
    st.json(summary)
    for table_name, records in (("customers", dataset.customers), ("orders", dataset.orders)):
        buffer = io.StringIO()
        writer = csv.DictWriter(buffer, fieldnames=list(records[0]))
        writer.writeheader()
        writer.writerows(records)
        st.download_button(f"Скачать {table_name}.csv", buffer.getvalue().encode("utf-8-sig"), f"{table_name}.csv", "text/csv")
    st.subheader("PostgreSQL")
    if st.button("Проверить подключение"):
        try:
            st.success(check_connection())
        except Exception as exc:
            st.error(f"Не удалось подключиться: {exc}")
    if st.button("Сохранить данные в PostgreSQL", disabled=bool(errors)):
        try:
            save_dataset(dataset)
            st.success("Данные сохранены в схему synthetic_demo базы kursach")
        except Exception as exc:
            st.error(f"Не удалось сохранить данные: {exc}")
