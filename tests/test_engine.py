"""Generation and validation for more than one domain schema."""
from __future__ import annotations

import unittest
from pathlib import Path

from src.engine import constraint_report, generate, metrics, validate_dataset
from src.spec import load_spec

ROOT = Path(__file__).resolve().parents[1]
SHOP = load_spec(ROOT / "examples" / "shop.json")
LIBRARY = load_spec(
    {
        "tables": [
            {
                "name": "authors",
                "rows": 4,
                "primary_key": "author_id",
                "columns": [
                    {
                        "name": "author_id",
                        "type": "integer",
                        "required": True,
                        "unique": True,
                        "distribution": {"kind": "sequence", "start": 5},
                    },
                    {
                        "name": "name",
                        "type": "text",
                        "required": True,
                        "categories": ["Аня", "Бор", "Вера", "Глеб"],
                        "distribution": {"kind": "choice"},
                    },
                ],
            },
            {
                "name": "books",
                "rows": 6,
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
                        "distribution": {"kind": "uniform", "minimum": 10, "maximum": 80},
                    },
                ],
            },
        ]
    }
)


class EngineTests(unittest.TestCase):
    def test_generation_is_deterministic_and_keeps_foreign_keys(self) -> None:
        first = generate(LIBRARY, seed=3)
        second = generate(LIBRARY, seed=3)
        self.assertEqual(first, second)
        self.assertNotEqual(first, generate(LIBRARY, seed=4))
        authors = {row["author_id"] for row in first["authors"]}
        self.assertEqual(authors, {5, 6, 7, 8})
        for row in first["books"]:
            self.assertIn(row["author_id"], authors)
            self.assertGreaterEqual(row["pages"], 10)
            self.assertLessEqual(row["pages"], 80)
        self.assertEqual(validate_dataset(LIBRARY, first), [])

    def test_shop_example_obeys_its_own_rules(self) -> None:
        data = generate(SHOP, seed=1)
        customers = {row["customer_id"] for row in data["customers"]}
        self.assertEqual(len(customers), len(data["customers"]))
        for row in data["customers"]:
            self.assertGreaterEqual(row["age"], 18)
            self.assertLessEqual(row["age"], 100)
        for row in data["orders"]:
            self.assertIn(row["customer_id"], customers)
            self.assertIn(row["status"], {"new", "paid", "cancelled"})
            self.assertGreater(row["amount"], 0)
        summary = metrics(SHOP, data)
        self.assertEqual(set(summary["tables"]), {"customers", "orders"})
        self.assertEqual(summary["validation_errors"], 0)

    def test_validation_reports_range_category_duplicate_and_missing_parent(self) -> None:
        data = generate(LIBRARY, seed=1)
        data["books"][0]["pages"] = 0
        data["books"][1]["author_id"] = 999
        data["authors"][1]["author_id"] = data["authors"][0]["author_id"]
        data["authors"][0]["name"] = "Чужой"
        errors = validate_dataset(LIBRARY, data)
        text = "\n".join(errors)
        self.assertIn("pages", text)
        self.assertIn("отсутствует", text)
        self.assertIn("повторяется", text)
        self.assertIn("недопустим", text)

    def test_foreign_key_matches_referenced_unique_column(self) -> None:
        spec = load_spec(
            {
                "tables": [
                    {
                        "name": "products",
                        "rows": 2,
                        "primary_key": "product_id",
                        "columns": [
                            {
                                "name": "product_id",
                                "type": "integer",
                                "required": True,
                                "unique": True,
                                "distribution": {"kind": "sequence", "start": 1},
                            },
                            {
                                "name": "sku",
                                "type": "integer",
                                "required": True,
                                "unique": True,
                                "distribution": {"kind": "sequence", "start": 100},
                            },
                        ],
                    },
                    {
                        "name": "stocks",
                        "rows": 2,
                        "primary_key": "stock_id",
                        "columns": [
                            {
                                "name": "stock_id",
                                "type": "integer",
                                "required": True,
                                "unique": True,
                                "distribution": {"kind": "sequence", "start": 1},
                            },
                            {
                                "name": "sku",
                                "type": "integer",
                                "required": True,
                                "references": {"table": "products", "column": "sku"},
                            },
                        ],
                    },
                ]
            }
        )
        data = generate(spec, seed=1)
        self.assertEqual({row["sku"] for row in data["products"]}, {100, 101})
        self.assertTrue(all(row["sku"] in {100, 101} for row in data["stocks"]))
        self.assertEqual(validate_dataset(spec, data), [])
        data["stocks"][0]["sku"] = data["products"][0]["product_id"]
        self.assertTrue(any("отсутствует" in message for message in validate_dataset(spec, data)))

    def test_sequence_start_zero_stays_inside_bounds(self) -> None:
        spec = load_spec(
            {
                "tables": [
                    {
                        "name": "counters",
                        "rows": 3,
                        "primary_key": "counter_id",
                        "columns": [
                            {
                                "name": "counter_id",
                                "type": "integer",
                                "required": True,
                                "unique": True,
                                "minimum": 0,
                                "maximum": 2,
                                "distribution": {"kind": "sequence", "start": 0},
                            }
                        ],
                    }
                ]
            }
        )
        data = generate(spec, seed=1)
        self.assertEqual([row["counter_id"] for row in data["counters"]], [0, 1, 2])

    def test_metrics_follow_the_schema_names(self) -> None:
        summary = metrics(LIBRARY, generate(LIBRARY, seed=2))
        self.assertIn("authors", summary["tables"])
        self.assertIn("books", summary["tables"])
        self.assertNotIn("customers", summary["tables"])

    def test_constraint_report_counts_unique_values_and_foreign_keys(self) -> None:
        data = generate(LIBRARY, seed=1)
        clean = constraint_report(LIBRARY, data)
        self.assertEqual(clean["violations"], 0)
        self.assertEqual(clean["uniqueness"], 0)
        self.assertEqual(clean["foreign_keys"], 0)
        data["books"][0]["author_id"] = 999
        broken_link = constraint_report(LIBRARY, data)
        self.assertGreaterEqual(broken_link["foreign_keys"], 1)
        self.assertGreaterEqual(broken_link["violations"], 1)
        data = generate(LIBRARY, seed=1)
        data["authors"][1]["author_id"] = data["authors"][0]["author_id"]
        broken_unique = constraint_report(LIBRARY, data)
        self.assertGreaterEqual(broken_unique["uniqueness"], 1)


if __name__ == "__main__":
    unittest.main()
