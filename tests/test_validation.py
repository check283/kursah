"""CSV validation against a caller-supplied schema."""
from __future__ import annotations

import unittest

from src.csv_import import read_tables
from src.spec import load_spec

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
                        "categories": ["Аня", "Бор"],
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
                        "maximum": 2000,
                        "distribution": {"kind": "uniform", "minimum": 10, "maximum": 20},
                    },
                ],
            },
        ]
    }
)

PRICES = load_spec(
    {
        "tables": [
            {
                "name": "items",
                "rows": 1,
                "primary_key": "item_id",
                "columns": [
                    {
                        "name": "item_id",
                        "type": "integer",
                        "required": True,
                        "unique": True,
                        "distribution": {"kind": "sequence", "start": 1},
                    },
                    {
                        "name": "price",
                        "type": "number",
                        "required": True,
                        "minimum": 0,
                        "exclusive_minimum": True,
                        "decimals": 2,
                        "distribution": {"kind": "uniform", "minimum": 1, "maximum": 5},
                    },
                ],
            }
        ]
    }
)


def _files(authors: str, books: str) -> dict[str, bytes]:
    return {"authors": authors.encode("utf-8"), "books": books.encode("utf-8")}


class CsvValidationTests(unittest.TestCase):
    def test_semicolon_file_and_foreign_keys(self) -> None:
        tables, errors = read_tables(
            SPEC,
            _files(
                "author_id;name\n1;Аня\n2;Бор\n",
                "book_id,author_id,pages\n10,1,12\n11,2,18\n",
            ),
        )
        self.assertEqual(errors, [])
        self.assertIsNotNone(tables)
        assert tables is not None
        self.assertEqual(tables["books"][1]["author_id"], 2)

    def test_reports_missing_column_bad_value_duplicate_and_unknown_parent(self) -> None:
        _, missing = read_tables(SPEC, _files("author_id\n1\n", "book_id,author_id,pages\n1,1,10\n"))
        self.assertTrue(any("нет обязательных колонок" in message for message in missing))
        _, bad = read_tables(
            SPEC,
            _files(
                "author_id,name\n1,Аня\n1,Бор\n",
                "book_id,author_id,pages\n1,9,0\n",
            ),
        )
        text = "\n".join(bad)
        self.assertIn("повторяется", text)
        self.assertIn("pages", text)
        self.assertIn("отсутствует", text)

    def test_decimal_comma_and_non_positive_number(self) -> None:
        tables, errors = read_tables(PRICES, {"items": "item_id;price\n1;10,50\n".encode("utf-8")})
        self.assertEqual(errors, [])
        assert tables is not None
        self.assertEqual(str(tables["items"][0]["price"]), "10.50")
        _, rejected = read_tables(PRICES, {"items": "item_id,price\n1,0\n".encode("utf-8")})
        self.assertTrue(any("больше 0" in message for message in rejected))


if __name__ == "__main__":
    unittest.main()
