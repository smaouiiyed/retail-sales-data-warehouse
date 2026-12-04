"""Unit tests for the transformation layer. Run:  python -m unittest discover -s tests -v   (pytest also works)"""
import os
import sys
import tempfile
import unittest

import pandas as pd

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, ROOT)
from etl import transform as T  # noqa: E402


class TestParsing(unittest.TestCase):
    def test_parse_dates_mixed_formats(self):
        s = pd.Series(["2024-03-05", "05.03.2024", "31.02.2024", "garbage", None])
        out = T.parse_dates(s)
        self.assertEqual(out[0], pd.Timestamp("2024-03-05"))
        self.assertEqual(out[1], pd.Timestamp("2024-03-05"))
        self.assertTrue(out[2:].isna().all())

    def test_parse_decimal_comma_and_dot(self):
        out = T.parse_decimal(pd.Series(["12,99", "12.99", " 7 ", "abc"]))
        self.assertEqual(list(out[:3]), [12.99, 12.99, 7.0])
        self.assertTrue(pd.isna(out[3]))

    def test_clean_country(self):
        out = T.clean_country(pd.Series(["Deutschland", "germany ", "AT", "Atlantis"]))
        self.assertEqual(list(out), ["DE", "DE", "AT", "UNKNOWN"])


def make_sales(**overrides):
    row = {"Order_ID": "O1", "Line_No": "1", "Order_Date": "2024-02-01", "Customer_ID": "C1",
           "Product_ID": "P1", "Quantity": "2", "Unit_Price": "10,00", "Discount_Pct": "10", "Channel": " online"}
    row.update(overrides)
    return row


class TestCleanSales(unittest.TestCase):
    products, customers = {"P1"}, {"C1"}
    today = pd.Timestamp("2024-12-31")

    def run_rows(self, rows):
        return T.clean_sales(pd.DataFrame(rows), self.products, self.customers, today=self.today)

    def test_valid_row_and_amounts(self):
        ok, rej = self.run_rows([make_sales()])
        self.assertEqual(len(rej), 0)
        r = ok.iloc[0]
        self.assertEqual(r.gross_amount, 20.0)
        self.assertEqual(r.net_amount, 18.0)          # 10 % discount
        self.assertEqual(r.channel, "Online")         # trimmed + title-cased
        self.assertEqual(r.date_key, 20240201)

    def test_each_rule_rejects(self):
        cases = {
            "missing_customer_id": make_sales(Customer_ID=""),
            "unknown_customer": make_sales(Customer_ID="C99999"),
            "invalid_date": make_sales(Order_Date="31.02.2024"),
            "future_date": make_sales(Order_Date="2030-01-15"),
            "invalid_quantity": make_sales(Quantity="-1"),
            "unknown_product": make_sales(Product_ID="P9999"),
        }
        for rule, row in cases.items():
            with self.subTest(rule=rule):
                ok, rej = self.run_rows([row])
                self.assertEqual(len(ok), 0)
                self.assertEqual(list(rej.rule), [rule])

    def test_duplicate_line_is_rejected_once(self):
        ok, rej = self.run_rows([make_sales(), make_sales()])
        self.assertEqual(len(ok), 1)
        self.assertEqual(list(rej.rule), ["duplicate_line"])

    def test_missing_discount_defaults_to_zero(self):
        ok, _ = self.run_rows([make_sales(Discount_Pct=None)])
        self.assertEqual(ok.iloc[0].net_amount, ok.iloc[0].gross_amount)


class TestDimensions(unittest.TestCase):
    def test_customers_keep_last_version(self):
        raw = pd.DataFrame({"Customer_ID": ["C1", "C1"], "Customer_Name": ["A", "A"],
                            "Email": ["X@Y.com", "x@y.com"], "Country": ["Germany", "Germany"],
                            "Signup_Date": ["2023-01-01", "2023-01-01"], "Segment": ["Consumer", "Corporate"]})
        out = T.clean_customers(raw)
        self.assertEqual(len(out), 1)
        self.assertEqual(out.iloc[0].segment, "Corporate")
        self.assertEqual(out.iloc[0].email, "x@y.com")

    def test_dim_date(self):
        d = T.build_dim_date("2024-01-01", "2024-01-07")
        self.assertEqual(len(d), 7)
        self.assertEqual(d.iloc[0].date_key, 20240101)
        self.assertEqual(int(d.is_weekend.sum()), 2)


class TestPipelineIdempotent(unittest.TestCase):
    def test_second_run_does_not_duplicate_facts(self):
        from etl.pipeline import run
        raw_dir = os.path.join(ROOT, "raw")
        sales = os.path.join(raw_dir, "sales_2024_q1.csv")
        if not os.path.exists(sales):
            self.skipTest("run 01_generate_raw_data.py first")
        with tempfile.TemporaryDirectory() as tmp:
            url = f"sqlite:///{tmp}/t.db"
            db1 = run(url, [sales], raw_dir)
            n1 = db1.scalar("SELECT COUNT(*) FROM fact_sales")
            db1.close()
            db2 = run(url, [sales], raw_dir)
            n2 = db2.scalar("SELECT COUNT(*) FROM fact_sales")
            db2.close()  # release the file so Windows can delete the temp folder
            self.assertEqual(n1, n2)
            self.assertGreater(n1, 0)


if __name__ == "__main__":
    unittest.main()
