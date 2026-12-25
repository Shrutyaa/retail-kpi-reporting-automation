"""Tests for the retail KPI reporting pipeline (synthetic data only)."""

import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from src.generate_data import generate_orders  # noqa: E402
from src.pipeline import (  # noqa: E402
    data_quality_checks,
    load_to_sqlite,
    monthly_kpis,
    run_pipeline,
    segment_kpis,
)


def small_fixture() -> pd.DataFrame:
    """Four hand-checked orders across two months, one of them returned."""
    return pd.DataFrame([
        # Jan: 2 x 50.00, no discount, cost 30.00 each. Revenue 100, profit 40.
        {"order_id": "ORD-000001", "order_date": "2025-01-05",
         "region": "London", "category": "Clothing", "channel": "Online",
         "customer_id": "CUST-00001", "units": 2, "unit_price": 50.00,
         "unit_cost": 30.00, "discount_rate": 0.0, "returned": 0},
        # Jan: 1 x 100.00 with 10% discount, cost 60.00. Revenue 90, profit 30.
        {"order_id": "ORD-000002", "order_date": "2025-01-20",
         "region": "North", "category": "Electronics", "channel": "Store",
         "customer_id": "CUST-00002", "units": 1, "unit_price": 100.00,
         "unit_cost": 60.00, "discount_rate": 0.10, "returned": 0},
        # Jan: returned, so it adds an order and a return but no revenue.
        {"order_id": "ORD-000003", "order_date": "2025-01-25",
         "region": "London", "category": "Clothing", "channel": "Online",
         "customer_id": "CUST-00003", "units": 1, "unit_price": 40.00,
         "unit_cost": 20.00, "discount_rate": 0.0, "returned": 1},
        # Feb: 1 x 228.00, no discount, cost 114.00. Revenue 228, profit 114.
        # February revenue is exactly 20% above January revenue of 190.
        {"order_id": "ORD-000004", "order_date": "2025-02-10",
         "region": "London", "category": "Electronics", "channel": "Online",
         "customer_id": "CUST-00001", "units": 1, "unit_price": 228.00,
         "unit_cost": 114.00, "discount_rate": 0.0, "returned": 0},
    ])


class TestGenerateData(unittest.TestCase):
    def test_generation_is_deterministic(self):
        first = generate_orders()
        second = generate_orders()
        pd.testing.assert_frame_equal(first, second)

    def test_generated_data_shape_and_quality(self):
        orders = generate_orders()
        self.assertEqual(orders["order_date"].str[:7].nunique(), 12)
        self.assertTrue(orders["order_id"].is_unique)
        self.assertEqual(int(orders.isna().sum().sum()), 0)
        self.assertTrue(orders["discount_rate"].between(0, 1).all())
        self.assertTrue(set(orders["returned"].unique()) <= {0, 1})


class TestKpiMath(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.conn = load_to_sqlite(
            small_fixture(), Path(self.tmp.name) / "test.db")

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def test_monthly_kpi_math(self):
        monthly = monthly_kpis(self.conn)
        jan = monthly.iloc[0]
        self.assertEqual(jan["month"], "2025-01")
        self.assertEqual(jan["orders"], 3)
        self.assertEqual(jan["completed_orders"], 2)
        self.assertEqual(jan["returned_orders"], 1)
        self.assertAlmostEqual(jan["net_revenue_gbp"], 190.00)
        self.assertAlmostEqual(jan["gross_profit_gbp"], 70.00)
        self.assertAlmostEqual(jan["gross_margin_pct"], 36.84)
        self.assertAlmostEqual(jan["average_order_value_gbp"], 95.00)
        self.assertAlmostEqual(jan["returns_rate_pct"], 33.33)

    def test_month_on_month_change(self):
        monthly = monthly_kpis(self.conn)
        self.assertTrue(pd.isna(monthly.iloc[0]["revenue_mom_change_pct"]))
        self.assertAlmostEqual(
            monthly.iloc[1]["revenue_mom_change_pct"], 20.00)

    def test_segment_kpis(self):
        by_category = segment_kpis(self.conn, "category")
        electronics = by_category[
            by_category["segment"] == "Electronics"].iloc[0]
        self.assertAlmostEqual(electronics["net_revenue_gbp"], 318.00)
        by_region = segment_kpis(self.conn, "region")
        london = by_region[by_region["segment"] == "London"].iloc[0]
        self.assertAlmostEqual(london["net_revenue_gbp"], 328.00)
        with self.assertRaises(ValueError):
            segment_kpis(self.conn, "customer_id")


class TestDataQualityAndOutputs(unittest.TestCase):
    def test_quality_checks_catch_bad_data(self):
        orders = generate_orders()
        conn = sqlite3.connect(":memory:")
        orders.to_sql("orders", conn, index=False)
        monthly = monthly_kpis(conn)
        conn.close()
        checks = data_quality_checks(orders, monthly)
        self.assertTrue(all(c["passed"] for c in checks))

        broken = orders.copy()
        broken.loc[0, "discount_rate"] = 1.50
        broken.loc[1, "order_id"] = broken.loc[0, "order_id"]
        broken_checks = {c["check"]: c["passed"]
                         for c in data_quality_checks(broken, monthly)}
        self.assertFalse(broken_checks["discount_rate_in_range"])
        self.assertFalse(broken_checks["unique_order_ids"])

    def test_pipeline_writes_reporting_pack(self):
        with tempfile.TemporaryDirectory() as tmp:
            output_dir = Path(tmp) / "outputs"
            results = run_pipeline(output_dir)
            for filename in ("kpi_summary.csv", "category_kpi.csv",
                             "region_kpi.csv", "results.json",
                             "retail_kpi.db"):
                self.assertTrue((output_dir / filename).exists(), filename)
            saved = json.loads(
                (output_dir / "results.json").read_text(encoding="utf-8"))
            self.assertEqual(saved["total_orders"], results["total_orders"])
            self.assertEqual(saved["data_quality_checks_passed"],
                             saved["data_quality_checks_total"])
            summary = pd.read_csv(output_dir / "kpi_summary.csv")
            self.assertEqual(len(summary), 12)
            self.assertAlmostEqual(
                float(summary["net_revenue_gbp"].sum()),
                saved["total_net_revenue_gbp"], places=2)


if __name__ == "__main__":
    unittest.main()
