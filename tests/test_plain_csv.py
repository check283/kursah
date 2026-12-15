"""Plain CSV import and template generation, without a JSON schema."""
from __future__ import annotations

import unittest
from decimal import Decimal

from src.csv_import import read_plain_csv, table_name_from_filename
from src.engine import generate_like, plain_compare, plain_metrics


class PlainCsvTests(unittest.TestCase):
    def test_one_csv_uses_filename_and_keeps_values_in_observed_bounds(self) -> None:
        raw = "id,label,score\n1,альфа,10\n2,бета,40\n3,альфа,10\n".encode("utf-8")
        name, columns, rows, errors = read_plain_csv("shift-log.csv", raw)
        self.assertEqual(errors, [])
        self.assertEqual(name, "shift-log")
        self.assertEqual(columns, ["id", "label", "score"])
        self.assertEqual(len(rows), 3)
        generated = generate_like(columns, rows, count=5, seed=1)
        self.assertEqual(len(generated), 5)
        identifiers = [row["id"] for row in generated]
        self.assertEqual(len(identifiers), len(set(identifiers)))
        self.assertTrue(set(identifiers).isdisjoint({1, 2, 3}))
        self.assertTrue(all(row["label"] in {"альфа", "бета"} for row in generated))
        self.assertTrue(all(10 <= row["score"] <= 40 for row in generated))
        summary = plain_metrics(name, columns, generated)
        self.assertEqual(summary["tables"][name]["rows"], 5)
        self.assertIn("label", summary["tables"][name]["columns"])

    def test_arbitrary_filename_and_columns(self) -> None:
        self.assertEqual(table_name_from_filename("отчёт.csv"), "отчёт")
        raw = "заметка;сумма\nальфа;1,5\nбета;3,5\nальфа;1,5\n".encode("utf-8")
        name, columns, rows, errors = read_plain_csv("отчёт.csv", raw)
        self.assertEqual(errors, [])
        self.assertEqual(name, "отчёт")
        self.assertEqual(columns, ["заметка", "сумма"])
        generated = generate_like(columns, rows, count=4, seed=2)
        self.assertEqual(len(generated), 4)
        self.assertTrue(all(row["заметка"] in {"альфа", "бета"} for row in generated))
        self.assertTrue(all(Decimal("1.5") <= row["сумма"] <= Decimal("3.5") for row in generated))

    def test_two_csvs_stay_separate_tables(self) -> None:
        first_name, first_columns, first_rows, first_errors = read_plain_csv(
            "visits.csv",
            "id,place\n1,Казань\n2,Москва\n".encode("utf-8"),
        )
        second_name, second_columns, second_rows, second_errors = read_plain_csv(
            "payments.csv",
            "payment_id,amount\n10,5\n11,9\n10,5\n".encode("utf-8"),
        )
        self.assertEqual(first_errors, [])
        self.assertEqual(second_errors, [])
        self.assertEqual(first_name, "visits")
        self.assertEqual(second_name, "payments")
        self.assertNotEqual(first_columns, second_columns)
        visits = generate_like(first_columns, first_rows, count=3, seed=1)
        payments = generate_like(second_columns, second_rows, count=3, seed=1)
        self.assertTrue(set(row["id"] for row in visits).isdisjoint({1, 2}))
        self.assertTrue(all(row["place"] in {"Казань", "Москва"} for row in visits))
        self.assertTrue(set(row["payment_id"] for row in payments).isdisjoint({10, 11}))
        self.assertTrue(all(5 <= row["amount"] <= 9 for row in payments))

    def test_compare_source_and_generated_rows(self) -> None:
        columns = ["city", "n", "сумма"]
        source = [
            {"city": "Казань", "n": "1", "сумма": "1,5"},
            {"city": "Москва", "n": "2", "сумма": "3,5"},
            {"city": "Казань", "n": "1", "сумма": "1,5"},
        ]
        generated = [
            {"city": "Казань", "n": 1, "сумма": Decimal("1.5")},
            {"city": "Тула", "n": 9, "сумма": Decimal("9")},
            {"city": "Казань", "n": 1, "сумма": Decimal("1.5")},
        ]
        summary = plain_compare("visits", columns, source, generated)["tables"]["visits"]
        self.assertEqual(summary["rows"], {"source": 3, "generated": 3})
        self.assertEqual(summary["exact_row_share"], round(2 / 3, 4))
        self.assertEqual(summary["columns"]["n"]["mean"], {"source": round(4 / 3, 4), "generated": round(11 / 3, 4)})
        self.assertEqual(summary["columns"]["n"]["median"], {"source": 1, "generated": 1})
        self.assertEqual(
            summary["columns"]["сумма"]["mean"],
            {"source": round((1.5 + 3.5 + 1.5) / 3, 4), "generated": 4.0},
        )
        self.assertEqual(
            summary["columns"]["сумма"]["median"],
            {"source": 1.5, "generated": 1.5},
        )
        self.assertEqual(
            summary["columns"]["city"]["share"]["Казань"],
            {"source": round(2 / 3, 4), "generated": round(2 / 3, 4)},
        )
        self.assertEqual(summary["columns"]["city"]["share"]["Москва"]["source"], round(1 / 3, 4))
        self.assertEqual(summary["columns"]["city"]["share"]["Москва"]["generated"], 0.0)
        self.assertEqual(summary["columns"]["city"]["share"]["Тула"], {"source": 0.0, "generated": round(1 / 3, 4)})

    def test_generate_like_compare_keeps_constant_rows_and_drops_changed_ids(self) -> None:
        same_name, same_columns, same_rows, same_errors = read_plain_csv(
            "stops.csv",
            "city,qty\nКазань,5\nМосква,5\n".encode("utf-8"),
        )
        self.assertEqual(same_errors, [])
        same_generated = generate_like(same_columns, same_rows, count=4, seed=1)
        same = plain_compare(same_name, same_columns, same_rows, same_generated)["tables"][same_name]
        self.assertEqual(same["rows"], {"source": 2, "generated": 4})
        self.assertEqual(same["exact_row_share"], 1.0)
        self.assertEqual(same["columns"]["qty"]["mean"], {"source": 5.0, "generated": 5.0})
        self.assertEqual(same["columns"]["qty"]["median"], {"source": 5.0, "generated": 5.0})
        self.assertEqual(same["columns"]["city"]["share"]["Казань"]["source"], 0.5)
        self.assertEqual(same["columns"]["city"]["share"]["Москва"]["source"], 0.5)

        changed_name, changed_columns, changed_rows, changed_errors = read_plain_csv(
            "stops.csv",
            "id,city\n1,Казань\n2,Москва\n".encode("utf-8"),
        )
        self.assertEqual(changed_errors, [])
        changed_generated = generate_like(changed_columns, changed_rows, count=3, seed=1)
        changed = plain_compare(changed_name, changed_columns, changed_rows, changed_generated)["tables"][changed_name]
        self.assertEqual(changed["exact_row_share"], 0.0)
        self.assertNotIn("id", changed["columns"])
        self.assertEqual(changed["columns"]["city"]["share"]["Казань"]["source"], 0.5)


if __name__ == "__main__":
    unittest.main()
