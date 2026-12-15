"""PostgreSQL persistence for the generated demonstration dataset."""
from __future__ import annotations
import os
from typing import Any
import psycopg
from psycopg import sql
from .generator import Dataset

SCHEMA = "synthetic_demo"

def connection_parameters() -> dict[str, Any]:
    return {
        "host": os.getenv("PGHOST", "localhost"),
        "port": int(os.getenv("PGPORT", "5432")),
        "dbname": os.getenv("PGDATABASE", "kursach"),
        "user": os.getenv("PGUSER", "postgres"),
        "password": os.getenv("PGPASSWORD", ""),
        "connect_timeout": 5,
    }

def save_dataset(dataset: Dataset) -> None:
    if not os.getenv("PGPASSWORD"):
        raise ValueError("Задайте пароль PostgreSQL в переменной окружения PGPASSWORD")
    with psycopg.connect(**connection_parameters()) as conn:
        with conn.cursor() as cur:
            cur.execute(sql.SQL("CREATE SCHEMA IF NOT EXISTS {} ").format(sql.Identifier(SCHEMA)))
            cur.execute(sql.SQL("""CREATE TABLE IF NOT EXISTS {}.customers (
                customer_id INTEGER PRIMARY KEY, age SMALLINT NOT NULL CHECK (age BETWEEN 18 AND 100),
                city TEXT NOT NULL)""").format(sql.Identifier(SCHEMA)))
            cur.execute(sql.SQL("""CREATE TABLE IF NOT EXISTS {}.orders (
                order_id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL REFERENCES {}.customers(customer_id),
                status TEXT NOT NULL CHECK (status IN ('new', 'paid', 'cancelled')),
                amount NUMERIC(12, 2) NOT NULL CHECK (amount > 0))""").format(sql.Identifier(SCHEMA), sql.Identifier(SCHEMA)))
            cur.execute(sql.SQL("TRUNCATE TABLE {}.orders, {}.customers").format(sql.Identifier(SCHEMA), sql.Identifier(SCHEMA)))
            cur.executemany(sql.SQL("INSERT INTO {}.customers (customer_id, age, city) VALUES (%s, %s, %s)").format(sql.Identifier(SCHEMA)), [(r["customer_id"], r["age"], r["city"]) for r in dataset.customers])
            cur.executemany(sql.SQL("INSERT INTO {}.orders (order_id, customer_id, status, amount) VALUES (%s, %s, %s, %s)").format(sql.Identifier(SCHEMA)), [(r["order_id"], r["customer_id"], r["status"], r["amount"]) for r in dataset.orders])

def check_connection() -> str:
    with psycopg.connect(**connection_parameters()) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT current_database(), version()")
            name, version = cur.fetchone()
    return f"{name}: {version.split(',')[0]}"
