"""Schema parsing tests. The shop file is only one example."""
from __future__ import annotations

import unittest
from pathlib import Path

from src.spec import load_spec

ROOT = Path(__file__).resolve().parents[1]
SHOP = ROOT / "examples" / "shop.json"

LIBRARY = {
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
            "rows": 3,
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
                    "distribution": {"kind": "uniform", "minimum": 10, "maximum": 50},
                },
            ],
        },
    ]
}


class SpecTests(unittest.TestCase):
    def test_shop_example_is_data_not_a_special_case(self) -> None:
        spec = load_spec(SHOP)
        self.assertEqual([table.name for table in spec.parents_first()], ["customers", "orders"])
        self.assertEqual(spec.table("orders").column("customer_id").references.table, "customers")

    def test_library_schema_loads(self) -> None:
        spec = load_spec(LIBRARY)
        self.assertEqual([table.name for table in spec.parents_first()], ["authors", "books"])

    def test_rejects_unsafe_table_name(self) -> None:
        raw = {"tables": [{**LIBRARY["tables"][0], "name": "authors;drop"}]}
        with self.assertRaises(ValueError):
            load_spec(raw)

    def test_rejects_unknown_foreign_key(self) -> None:
        raw = {
            "tables": [
                LIBRARY["tables"][0],
                {
                    **LIBRARY["tables"][1],
                    "columns": [
                        LIBRARY["tables"][1]["columns"][0],
                        {
                            "name": "author_id",
                            "type": "integer",
                            "required": True,
                            "references": {"table": "writers", "column": "author_id"},
                        },
                    ],
                },
            ]
        }
        with self.assertRaisesRegex(ValueError, "writers"):
            load_spec(raw)

    def test_rejects_cycle(self) -> None:
        left = {
            "name": "left_side",
            "rows": 1,
            "primary_key": "left_id",
            "columns": [
                {
                    "name": "left_id",
                    "type": "integer",
                    "required": True,
                    "unique": True,
                    "distribution": {"kind": "sequence", "start": 1},
                },
                {
                    "name": "right_id",
                    "type": "integer",
                    "required": True,
                    "references": {"table": "right_side", "column": "right_id"},
                },
            ],
        }
        right = {
            "name": "right_side",
            "rows": 1,
            "primary_key": "right_id",
            "columns": [
                {
                    "name": "right_id",
                    "type": "integer",
                    "required": True,
                    "unique": True,
                    "distribution": {"kind": "sequence", "start": 1},
                },
                {
                    "name": "left_id",
                    "type": "integer",
                    "required": True,
                    "references": {"table": "left_side", "column": "left_id"},
                },
            ],
        }
        with self.assertRaisesRegex(ValueError, "цикл"):
            load_spec({"tables": [left, right]})

    def test_rejects_bad_weights_and_composite_key(self) -> None:
        broken = {
            "tables": [
                {
                    **LIBRARY["tables"][0],
                    "columns": [
                        LIBRARY["tables"][0]["columns"][0],
                        {
                            "name": "name",
                            "type": "text",
                            "required": True,
                            "categories": ["Аня", "Бор"],
                            "distribution": {"kind": "choice", "weights": [1]},
                        },
                    ],
                }
            ]
        }
        with self.assertRaisesRegex(ValueError, "weights"):
            load_spec(broken)
        with self.assertRaisesRegex(ValueError, "составной"):
            load_spec({"tables": [{**LIBRARY["tables"][0], "primary_key": ["author_id", "name"]}]})

    def test_rejects_distribution_outside_column_bounds(self) -> None:
        raw = {
            "tables": [
                {
                    "name": "people",
                    "rows": 2,
                    "primary_key": "person_id",
                    "columns": [
                        {
                            "name": "person_id",
                            "type": "integer",
                            "required": True,
                            "unique": True,
                            "distribution": {"kind": "sequence", "start": 1},
                        },
                        {
                            "name": "age",
                            "type": "integer",
                            "required": True,
                            "minimum": 18,
                            "maximum": 30,
                            "distribution": {"kind": "uniform", "minimum": 10, "maximum": 20},
                        },
                    ],
                }
            ]
        }
        with self.assertRaisesRegex(ValueError, "минимум"):
            load_spec(raw)


if __name__ == "__main__":
    unittest.main()
