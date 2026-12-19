from __future__ import annotations

import unittest
from decimal import Decimal

from src.csv_import import read_plain_csv, table_name_from_filename
from src.csv_engine import generate_copy, generate_independent, generate_like, generate_plain
from src.csv_metrics import _shared_histogram, plain_compare, plain_metrics


class PlainCsvTests(unittest.TestCase):
    def test_histogram_uses_readable_salary_ranges(self) -> None:
        histogram = _shared_histogram([133000.0, 250000.0] * 4, [185000.0])
        self.assertEqual(histogram["labels"][0], "133 000 – 147 625")
        self.assertEqual(histogram["labels"][-1], "235 375 – 250 000")
        self.assertEqual(histogram["source"], [4, 0, 0, 0, 0, 0, 0, 4])
        self.assertEqual(histogram["generated"], [0, 0, 0, 1, 0, 0, 0, 0])

    def test_histogram_formats_constant_and_small_values(self) -> None:
        constant = _shared_histogram([185000.0], [185000.0])
        self.assertEqual(constant["labels"], ["185 000"])
        small = _shared_histogram([-0.000001], [0.000001])
        self.assertEqual(small["labels"], ["-0,000001 – 0", "0 – 0,000001"])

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
        self.assertEqual(summary["exact_non_id_row_share"], summary["exact_row_share"])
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
        self.assertEqual(changed["exact_non_id_row_share"], 1.0)
        self.assertNotIn("id", changed["columns"])
        self.assertEqual(changed["columns"]["city"]["share"]["Казань"]["source"], 0.5)

    def test_copy_keeps_non_id_pairs_and_replaces_ids(self) -> None:
        _name, columns, rows, errors = read_plain_csv(
            "pairs.csv",
            "id,x,y\n1,10,10\n2,20,20\n3,30,30\n1,10,10\n".encode("utf-8"),
        )
        self.assertEqual(errors, [])
        generated = generate_plain(columns, rows, count=5, seed=1, mode="copy")
        self.assertEqual(generated, generate_copy(columns, rows, count=5, seed=1))
        summary = plain_compare("pairs", columns, rows, generated)["tables"]["pairs"]
        self.assertEqual(summary["exact_row_share"], 0.0)
        self.assertEqual(summary["exact_non_id_row_share"], 1.0)
        self.assertTrue(set(row["id"] for row in generated).isdisjoint({1}))
        self.assertTrue(all((row["x"], row["y"]) in {(10, 10), (20, 20), (30, 30)} for row in generated))
        self.assertEqual(summary["rule_checks"]["numeric_out_of_range"], 0)
        self.assertEqual(summary["rule_checks"]["reused_source_ids"], 0)

    def test_independent_columns_can_break_a_row_pattern(self) -> None:
        columns = ["x", "y"]
        rows = [
            {"x": "1", "y": "1"},
            {"x": "1", "y": "1"},
            {"x": "2", "y": "2"},
            {"x": "2", "y": "2"},
            {"x": "3", "y": "3"},
            {"x": "3", "y": "3"},
        ]
        generated = generate_independent(columns, rows, count=8, seed=1)
        self.assertTrue(any(row["x"] != row["y"] for row in generated))
        self.assertTrue(all(row["x"] in {1, 2, 3} and row["y"] in {1, 2, 3} for row in generated))
        summary = plain_compare("grid", columns, rows, generated)["tables"]["grid"]
        self.assertEqual(
            summary["rule_checks"],
            {
                "numeric_out_of_range": 0,
                "unseen_categories": 0,
                "duplicate_ids": 0,
                "reused_source_ids": 0,
            },
        )
        with self.assertRaises(ValueError):
            generate_plain(columns, rows, count=1, seed=1, mode="other")

    def test_correlations_skip_constants_and_tiny_samples(self) -> None:
        columns = ["x", "y", "z"]
        source = [
            {"x": "1.5", "y": "3.0", "z": "5"},
            {"x": "2.5", "y": "5.0", "z": "5"},
            {"x": "3.5", "y": "7.0", "z": "5"},
            {"x": "4.5", "y": "9.0", "z": "5"},
        ]
        same = [
            {"x": Decimal("1.5"), "y": Decimal("3"), "z": Decimal("5")},
            {"x": Decimal("2.5"), "y": Decimal("5"), "z": Decimal("5")},
            {"x": Decimal("3.5"), "y": Decimal("7"), "z": Decimal("5")},
            {"x": Decimal("4.5"), "y": Decimal("9"), "z": Decimal("5")},
        ]
        matched = plain_compare("line", columns, source, same)["tables"]["line"]
        pair = matched["correlations"]["pairs"][0]
        self.assertEqual(pair["columns"], ["x", "y"])
        self.assertEqual(pair["source_pearson"], 1.0)
        self.assertEqual(pair["generated_pearson"], 1.0)
        self.assertEqual(matched["correlations"]["mean_absolute_error"]["pearson"], 0.0)
        self.assertEqual(matched["correlations"]["mean_absolute_error"]["spearman"], 0.0)
        self.assertEqual(matched["correlations"]["skipped"], [{"column": "z", "reason": "нет разброса"}])
        self.assertEqual(sum(matched["columns"]["x"]["histogram"]["source"]), 4)
        self.assertIsNotNone(matched["columns"]["x"]["stdev"]["source"])

        reversed_rows = [
            {"x": Decimal("1.5"), "y": Decimal("8"), "z": Decimal("5")},
            {"x": Decimal("2.5"), "y": Decimal("6"), "z": Decimal("5")},
            {"x": Decimal("3.5"), "y": Decimal("4"), "z": Decimal("5")},
            {"x": Decimal("4.5"), "y": Decimal("2"), "z": Decimal("5")},
        ]
        opposite = plain_compare("line", columns, source, reversed_rows)["tables"]["line"]["correlations"]
        self.assertEqual(opposite["pairs"][0]["source_pearson"], 1.0)
        self.assertEqual(opposite["pairs"][0]["generated_pearson"], -1.0)
        self.assertEqual(opposite["mean_absolute_error"]["pearson"], 2.0)

        tiny = plain_compare(
            "line",
            ["x", "y"],
            [{"x": "1.5", "y": "3.0"}, {"x": "2.5", "y": "5.0"}],
            [{"x": Decimal("1.5"), "y": Decimal("3")}, {"x": Decimal("2.5"), "y": Decimal("5")}],
        )["tables"]["line"]["correlations"]
        self.assertEqual(tiny["pairs"], [])
        self.assertIsNone(tiny["mean_absolute_error"]["pearson"])
        self.assertEqual(
            tiny["skipped"],
            [
                {"column": "x", "reason": "меньше 3 числовых значений"},
                {"column": "y", "reason": "меньше 3 числовых значений"},
            ],
        )


if __name__ == "__main__":
    unittest.main()
