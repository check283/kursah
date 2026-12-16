from __future__ import annotations

import unittest

from psycopg import sql

from src.database import apply_save, connection_parameters, create_table_statement
from src.engine import generate
from src.spec import PROJECT_SCHEMA, load_spec

SPEC = load_spec(
    {
        "tables": [
            {
                "name": "authors",
                "rows": 2,
                "primary_key": "author_id",
                "columns": [
                    {
                        "name": "author_id",
                        "type": "integer",
                        "required": True,
                        "unique": True,
                        "distribution": {"kind": "sequence", "start": 1},
                    },
                    {
                        "name": "name",
                        "type": "text",
                        "required": True,
                        "categories": ["O'Brien'); DROP TABLE notes; --", "Бор"],
                        "distribution": {"kind": "choice"},
                    },
                ],
            },
            {
                "name": "books",
                "rows": 2,
                "primary_key": "book_id",
                "columns": [
                    {
                        "name": "book_id",
                        "type": "integer",
                        "required": True,
                        "unique": True,
                        "distribution": {"kind": "sequence", "start": 1},
                    },
                    {
                        "name": "author_id",
                        "type": "integer",
                        "required": True,
                        "references": {"table": "authors", "column": "author_id"},
                    },
                    {
                        "name": "pages",
                        "type": "integer",
                        "required": True,
                        "minimum": 1,
                        "maximum": 100,
                        "distribution": {"kind": "uniform", "minimum": 10, "maximum": 20},
                    },
                ],
            },
        ]
    }
)


def walk(query):
    if isinstance(query, sql.Composed):
        for part in query:
            yield from walk(part)
        return
    if isinstance(query, sql.SQL):
        yield ("sql", query._obj)
    elif isinstance(query, sql.Identifier):
        yield ("ident", query._obj)
    elif isinstance(query, sql.Literal):
        yield ("literal", query._obj)
    elif isinstance(query, sql.Placeholder):
        yield ("placeholder", "%s")
    elif isinstance(query, str):
        yield ("sql", query)
    else:
        raise AssertionError(type(query))


class Cursor:
    def __init__(self, existing: dict[str, list[tuple[str, str]]]) -> None:
        self.existing = existing
        self.ops: list[tuple[str, object]] = []
        self.lookups: list[tuple] = []
        self._params = None

    def execute(self, query, params=None) -> None:
        self.ops.append(("execute", query))
        self._params = params
        if params is not None:
            self.lookups.append(tuple(params))

    def executemany(self, query, params) -> None:
        self.ops.append(("executemany", query, list(params)))

    def fetchall(self):
        if not self._params:
            return []
        return self.existing.get(self._params[1], [])


def _sql_text(query) -> str:
    return "".join(part[1] for part in walk(query) if part[0] == "sql")


def _truncate_targets(cursor: Cursor) -> list[str]:
    names: list[str] = []
    for op in cursor.ops:
        if op[0] != "execute" or "TRUNCATE" not in _sql_text(op[1]):
            continue
        names.extend(part[1][0] for part in walk(op[1]) if part[0] == "ident" and part[1] != (PROJECT_SCHEMA,))
    return names


class DatabaseTests(unittest.TestCase):
    def test_connection_parameters_accept_ui_settings(self) -> None:
        settings = {
            "host": " localhost ",
            "port": 5433,
            "dbname": "kursach_demo",
            "user": "postgres",
            "password": "test-only",
        }
        self.assertEqual(
            connection_parameters(settings),
            {
                "host": "localhost",
                "port": 5433,
                "dbname": "kursach_demo",
                "user": "postgres",
                "password": "test-only",
                "connect_timeout": 5,
            },
        )

    def test_create_quotes_identifiers_and_literals(self) -> None:
        statement = create_table_statement(SPEC.table("authors"))
        parts = list(walk(statement))
        sql_blob = "".join(part[1] for part in parts if part[0] == "sql")
        literals = [part[1] for part in parts if part[0] == "literal"]
        idents = [part[1] for part in parts if part[0] == "ident"]
        self.assertIn("CREATE TABLE IF NOT EXISTS", sql_blob)
        self.assertNotIn("DROP TABLE", sql_blob)
        self.assertIn("O'Brien'); DROP TABLE notes; --", literals)
        self.assertIn((PROJECT_SCHEMA,), idents)
        self.assertIn(("authors",), idents)
        self.assertNotIn(("notes",), idents)
        self.assertNotIn(("public",), idents)

    def test_inserts_use_placeholders(self) -> None:
        statement = create_table_statement(SPEC.table("books"))
        self.assertIn(("authors",), [part[1] for part in walk(statement) if part[0] == "ident"])
        data = generate(SPEC, seed=1)
        cursor = Cursor({})
        apply_save(cursor, SPEC, data)
        inserts = [op for op in cursor.ops if op[0] == "executemany"]
        self.assertEqual(len(inserts), 2)
        for op in inserts:
            placeholders = [part[1] for part in walk(op[1]) if part[0] == "placeholder"]
            self.assertGreaterEqual(len(placeholders), 2)
            self.assertTrue(all(isinstance(row, tuple) for row in op[2]))
        self.assertEqual(_truncate_targets(cursor), [])
        self.assertEqual([params[1] for params in cursor.lookups], ["authors", "books"])

    def test_truncate_only_matching_tables_children_first(self) -> None:
        data = generate(SPEC, seed=1)
        existing = {
            "authors": [("author_id", "integer"), ("name", "text")],
            "books": [("book_id", "integer"), ("author_id", "integer"), ("pages", "integer")],
            "notes": [("note_id", "integer")],
        }
        cursor = Cursor(existing)
        apply_save(cursor, SPEC, data)
        self.assertEqual(_truncate_targets(cursor), ["books", "authors"])
        truncate_operations = [
            op for op in cursor.ops if op[0] == "execute" and "TRUNCATE" in _sql_text(op[1])
        ]
        self.assertEqual(len(truncate_operations), 1)
        self.assertNotIn("CASCADE", _sql_text(truncate_operations[0][1]))
        self.assertNotIn("notes", _truncate_targets(cursor))

    def test_mismatch_stops_before_truncate(self) -> None:
        data = generate(SPEC, seed=1)
        cursor = Cursor(
            {
                "authors": [("author_id", "integer"), ("name", "text")],
                "books": [("book_id", "integer"), ("title", "text")],
            }
        )
        with self.assertRaisesRegex(ValueError, "не изменялась"):
            apply_save(cursor, SPEC, data)
        self.assertEqual(_truncate_targets(cursor), [])
        self.assertFalse(any(op[0] == "executemany" for op in cursor.ops))


if __name__ == "__main__":
    unittest.main()
