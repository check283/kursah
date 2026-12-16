from __future__ import annotations

import os
from typing import Any

import psycopg
from psycopg import sql

from .engine import Rows
from .spec import PROJECT_SCHEMA, Column, Spec, TableSpec

_COLUMN_LOOKUP = """
SELECT column_name, data_type
FROM information_schema.columns
WHERE table_schema = %s AND table_name = %s
ORDER BY ordinal_position
"""


def connection_parameters(settings: dict[str, Any] | None = None) -> dict[str, Any]:
    if settings is not None:
        return {
            "host": str(settings["host"]).strip(),
            "port": int(settings["port"]),
            "dbname": str(settings["dbname"]).strip(),
            "user": str(settings["user"]).strip(),
            "password": str(settings.get("password", "")),
            "connect_timeout": 5,
        }
    return {
        "host": os.getenv("PGHOST", "localhost"),
        "port": int(os.getenv("PGPORT", "5432")),
        "dbname": os.getenv("PGDATABASE", "kursach"),
        "user": os.getenv("PGUSER", "postgres"),
        "password": os.getenv("PGPASSWORD", ""),
        "connect_timeout": 5,
    }


def save_dataset(
    spec: Spec,
    tables: Rows,
    settings: dict[str, Any] | None = None,
) -> None:
    parameters = connection_parameters(settings)
    if not parameters["password"]:
        raise ValueError("Введите пароль PostgreSQL в настройках подключения")
    _require_complete(spec, tables)
    with psycopg.connect(**parameters) as conn:
        with conn.cursor() as cur:
            apply_save(cur, spec, tables)


def apply_save(cur: Any, spec: Spec, tables: Rows) -> None:
    _require_complete(spec, tables)
    cur.execute(sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(sql.Identifier(PROJECT_SCHEMA)))
    found_by_table = {table.name: _existing_columns(cur, table.name) for table in spec.tables}
    for table in spec.tables:
        found = found_by_table[table.name]
        if not found:
            continue
        expected = [(column.name, _pg_name(column)) for column in table.columns]
        if found != expected:
            raise ValueError(
                f"В схеме {PROJECT_SCHEMA} таблица {table.name} уже есть с другими колонками. Она не изменялась."
            )
    for table in spec.parents_first():
        if not found_by_table[table.name]:
            cur.execute(create_table_statement(table))
    existing_tables = [table for table in spec.children_first() if found_by_table[table.name]]
    if existing_tables:
        cur.execute(
            sql.SQL("TRUNCATE TABLE {}").format(
                sql.SQL(", ").join(
                    sql.SQL("{}.{}").format(sql.Identifier(PROJECT_SCHEMA), sql.Identifier(table.name))
                    for table in existing_tables
                )
            )
        )
    for table in spec.parents_first():
        cur.executemany(insert_statement(table), _parameters(table, tables[table.name]))


def create_table_statement(table: TableSpec) -> sql.Composable:
    parts: list[sql.Composable] = []
    for column in table.columns:
        piece: list[sql.Composable] = [sql.Identifier(column.name), _pg_type(column)]
        if column.required:
            piece.append(sql.SQL("NOT NULL"))
        parts.append(sql.SQL(" ").join(piece))
    parts.append(sql.SQL("PRIMARY KEY ({})").format(sql.Identifier(table.primary_key)))
    for column in table.columns:
        if column.unique and column.name != table.primary_key:
            parts.append(sql.SQL("UNIQUE ({})").format(sql.Identifier(column.name)))
        if column.references is not None:
            parts.append(
                sql.SQL("FOREIGN KEY ({}) REFERENCES {}.{} ({})").format(
                    sql.Identifier(column.name),
                    sql.Identifier(PROJECT_SCHEMA),
                    sql.Identifier(column.references.table),
                    sql.Identifier(column.references.column),
                )
            )
        check = _check_expression(column)
        if check is not None:
            parts.append(sql.SQL("CHECK ({})").format(check))
    return sql.SQL("CREATE TABLE IF NOT EXISTS {}.{} ({})").format(
        sql.Identifier(PROJECT_SCHEMA),
        sql.Identifier(table.name),
        sql.SQL(", ").join(parts),
    )


def insert_statement(table: TableSpec) -> sql.Composable:
    return sql.SQL("INSERT INTO {}.{} ({}) VALUES ({})").format(
        sql.Identifier(PROJECT_SCHEMA),
        sql.Identifier(table.name),
        sql.SQL(", ").join(sql.Identifier(column.name) for column in table.columns),
        sql.SQL(", ").join(sql.Placeholder() for _ in table.columns),
    )


def check_connection(settings: dict[str, Any] | None = None) -> str:
    with psycopg.connect(**connection_parameters(settings)) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT current_database(), version()")
            name, version = cur.fetchone()
    return f"{name}: {version.split(',')[0]}"


def _existing_columns(cur: Any, table_name: str) -> list[tuple[str, str]]:
    cur.execute(_COLUMN_LOOKUP, (PROJECT_SCHEMA, table_name))
    return [(name, data_type) for name, data_type in cur.fetchall()]


def _parameters(table: TableSpec, rows: list[dict[str, Any]]) -> list[tuple[Any, ...]]:
    return [tuple(row[column.name] for column in table.columns) for row in rows]


def _require_complete(spec: Spec, tables: Rows) -> None:
    missing = [table.name for table in spec.tables if table.name not in tables]
    if missing:
        raise ValueError("Нет данных для таблиц: " + ", ".join(missing))


def _pg_name(column: Column) -> str:
    if column.type == "integer":
        return "integer"
    if column.type == "number":
        return "numeric"
    return "text"


def _pg_type(column: Column) -> sql.Composable:
    if column.type == "integer":
        return sql.SQL("INTEGER")
    if column.type == "number":
        scale = column.decimals if column.decimals is not None else 2
        return sql.SQL("NUMERIC(12, {})").format(sql.Literal(scale))
    return sql.SQL("TEXT")


def _check_expression(column: Column) -> sql.Composable | None:
    checks: list[sql.Composable] = []
    if column.minimum is not None:
        operator = sql.SQL(">") if column.exclusive_minimum else sql.SQL(">=")
        checks.append(
            sql.SQL("{} {} {}").format(sql.Identifier(column.name), operator, sql.Literal(column.minimum))
        )
    if column.maximum is not None:
        operator = sql.SQL("<") if column.exclusive_maximum else sql.SQL("<=")
        checks.append(
            sql.SQL("{} {} {}").format(sql.Identifier(column.name), operator, sql.Literal(column.maximum))
        )
    if column.categories:
        checks.append(
            sql.SQL("{} IN ({})").format(
                sql.Identifier(column.name),
                sql.SQL(", ").join(sql.Literal(value) for value in column.categories),
            )
        )
    if not checks:
        return None
    return sql.SQL(" AND ").join(checks)
