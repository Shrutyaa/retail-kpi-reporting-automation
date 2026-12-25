"""Automated monthly retail KPI reporting pack.

Pipeline steps:
1. Generate deterministic synthetic orders (see generate_data.py).
2. Load them into a local SQLite database.
3. Run SQL KPI queries for monthly, category and region performance,
   including month-on-month change with a window function.
4. Run data quality checks and reconcile SQL totals against pandas.
5. Write the reporting pack: KPI summary CSV files and results.json.

All data is synthetic. KPI definitions:
- Net revenue: units * unit_price * (1 - discount_rate), excluding returns.
- Gross profit: net revenue minus unit cost on non-returned orders.
- Gross margin percent: gross profit / net revenue * 100.
- Average order value: net revenue / non-returned orders.
- Returns rate percent: returned orders / all orders * 100.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pandas as pd

try:
    from .generate_data import generate_orders
except ImportError:  # Running as a plain script: python src/pipeline.py
    from generate_data import generate_orders

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT_DIR = PROJECT_ROOT / "outputs"

NET_REVENUE_SQL = (
    "CASE WHEN returned = 1 THEN 0 "
    "ELSE units * unit_price * (1 - discount_rate) END"
)
GROSS_PROFIT_SQL = (
    f"({NET_REVENUE_SQL}) - "
    "CASE WHEN returned = 1 THEN 0 ELSE units * unit_cost END"
)

MONTHLY_KPI_SQL = f"""
WITH monthly AS (
    SELECT
        strftime('%Y-%m', order_date) AS month,
        COUNT(*) AS orders,
        SUM(1 - returned) AS completed_orders,
        SUM(returned) AS returned_orders,
        ROUND(SUM({NET_REVENUE_SQL}), 2) AS net_revenue_gbp,
        ROUND(SUM({GROSS_PROFIT_SQL}), 2) AS gross_profit_gbp
    FROM orders
    GROUP BY month
)
SELECT
    month,
    orders,
    completed_orders,
    returned_orders,
    net_revenue_gbp,
    gross_profit_gbp,
    ROUND(100.0 * gross_profit_gbp / net_revenue_gbp, 2) AS gross_margin_pct,
    ROUND(net_revenue_gbp / completed_orders, 2) AS average_order_value_gbp,
    ROUND(100.0 * returned_orders / orders, 2) AS returns_rate_pct,
    ROUND(100.0 * (net_revenue_gbp - LAG(net_revenue_gbp) OVER (ORDER BY month))
          / LAG(net_revenue_gbp) OVER (ORDER BY month), 2)
        AS revenue_mom_change_pct
FROM monthly
ORDER BY month;
"""

SEGMENT_KPI_SQL = """
SELECT
    {segment} AS segment,
    COUNT(*) AS orders,
    ROUND(SUM({net_revenue}), 2) AS net_revenue_gbp,
    ROUND(100.0 * SUM({gross_profit}) / SUM({net_revenue}), 2)
        AS gross_margin_pct,
    ROUND(SUM({net_revenue}) / SUM(1 - returned), 2)
        AS average_order_value_gbp,
    ROUND(100.0 * SUM(returned) / COUNT(*), 2) AS returns_rate_pct
FROM orders
GROUP BY {segment}
ORDER BY net_revenue_gbp DESC;
"""


def load_to_sqlite(orders: pd.DataFrame, db_path: Path) -> sqlite3.Connection:
    """Load orders into SQLite, replacing any previous table."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    orders.to_sql("orders", conn, if_exists="replace", index=False)
    conn.commit()
    return conn


def monthly_kpis(conn: sqlite3.Connection) -> pd.DataFrame:
    return pd.read_sql_query(MONTHLY_KPI_SQL, conn)


def segment_kpis(conn: sqlite3.Connection, segment: str) -> pd.DataFrame:
    if segment not in ("category", "region", "channel"):
        raise ValueError(f"Unsupported segment: {segment}")
    sql = SEGMENT_KPI_SQL.format(
        segment=segment, net_revenue=NET_REVENUE_SQL,
        gross_profit=GROSS_PROFIT_SQL)
    return pd.read_sql_query(sql, conn)


def data_quality_checks(orders: pd.DataFrame,
                        monthly: pd.DataFrame) -> list[dict]:
    """Return a list of named checks with pass flags and details."""
    checks = []

    def add(name: str, passed: bool, detail: str) -> None:
        checks.append({"check": name, "passed": bool(passed), "detail": detail})

    add("no_missing_values", orders.isna().sum().sum() == 0,
        f"{int(orders.isna().sum().sum())} missing cells")
    add("unique_order_ids", orders["order_id"].is_unique,
        f"{orders['order_id'].nunique()} unique ids for {len(orders)} rows")
    add("positive_units_and_prices",
        bool((orders["units"] > 0).all() and (orders["unit_price"] > 0).all()
             and (orders["unit_cost"] > 0).all()),
        "units, unit_price and unit_cost all above zero")
    add("discount_rate_in_range",
        bool(orders["discount_rate"].between(0, 1).all()),
        f"discount_rate range {orders['discount_rate'].min():.4f} to "
        f"{orders['discount_rate'].max():.4f}")
    add("returned_flag_is_binary",
        set(orders["returned"].unique()) <= {0, 1},
        f"returned values {sorted(orders['returned'].unique().tolist())}")
    parsed_dates = pd.to_datetime(orders["order_date"], errors="coerce")
    add("valid_order_dates", bool(parsed_dates.notna().all()),
        f"{int(parsed_dates.isna().sum())} unparseable dates")
    add("twelve_months_present", len(monthly) == 12,
        f"{len(monthly)} monthly rows in KPI summary")

    # Reconciliation: SQL monthly revenue must match an independent
    # pandas calculation on the same synthetic data.
    pandas_revenue = float(
        (orders.loc[orders["returned"] == 0, "units"]
         * orders.loc[orders["returned"] == 0, "unit_price"]
         * (1 - orders.loc[orders["returned"] == 0, "discount_rate"])).sum())
    sql_revenue = float(monthly["net_revenue_gbp"].sum())
    add("sql_reconciles_to_pandas",
        abs(pandas_revenue - sql_revenue) < 1.00,
        f"SQL total {sql_revenue:,.2f} GBP vs pandas total "
        f"{pandas_revenue:,.2f} GBP (monthly rounding only)")
    add("monthly_orders_reconcile",
        int(monthly["orders"].sum()) == len(orders),
        f"monthly orders sum to {int(monthly['orders'].sum())} "
        f"for {len(orders)} source rows")
    return checks


def run_pipeline(output_dir: Path = DEFAULT_OUTPUT_DIR) -> dict:
    """Run the full reporting pack and return the headline results."""
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    orders = generate_orders()
    conn = load_to_sqlite(orders, output_dir / "retail_kpi.db")
    try:
        monthly = monthly_kpis(conn)
        by_category = segment_kpis(conn, "category")
        by_region = segment_kpis(conn, "region")
    finally:
        conn.close()

    checks = data_quality_checks(orders, monthly)
    failed = [c for c in checks if not c["passed"]]
    if failed:
        raise RuntimeError(f"Data quality checks failed: {failed}")

    monthly.to_csv(output_dir / "kpi_summary.csv", index=False)
    by_category.to_csv(output_dir / "category_kpi.csv", index=False)
    by_region.to_csv(output_dir / "region_kpi.csv", index=False)

    total_revenue = float(monthly["net_revenue_gbp"].sum())
    total_profit = float(monthly["gross_profit_gbp"].sum())
    total_orders = int(monthly["orders"].sum())
    completed_orders = int(monthly["completed_orders"].sum())
    returned_orders = int(monthly["returned_orders"].sum())
    peak = monthly.loc[monthly["net_revenue_gbp"].idxmax()]
    latest = monthly.iloc[-1]
    top_category = by_category.iloc[0]
    top_region = by_region.iloc[0]

    results = {
        "data_note": "Synthetic data only, generated locally with a fixed "
                     "seed. No real retailer, customer or transaction data.",
        "period": f"{monthly['month'].iloc[0]} to {monthly['month'].iloc[-1]}",
        "total_orders": total_orders,
        "completed_orders": completed_orders,
        "returned_orders": returned_orders,
        "total_net_revenue_gbp": round(total_revenue, 2),
        "total_gross_profit_gbp": round(total_profit, 2),
        "gross_margin_pct": round(100.0 * total_profit / total_revenue, 2),
        "average_order_value_gbp": round(total_revenue / completed_orders, 2),
        "returns_rate_pct": round(100.0 * returned_orders / total_orders, 2),
        "peak_month": str(peak["month"]),
        "peak_month_net_revenue_gbp": float(peak["net_revenue_gbp"]),
        "latest_month": str(latest["month"]),
        "latest_month_net_revenue_gbp": float(latest["net_revenue_gbp"]),
        "latest_month_revenue_mom_change_pct":
            float(latest["revenue_mom_change_pct"]),
        "top_category": str(top_category["segment"]),
        "top_category_net_revenue_gbp": float(top_category["net_revenue_gbp"]),
        "top_region": str(top_region["segment"]),
        "top_region_net_revenue_gbp": float(top_region["net_revenue_gbp"]),
        "data_quality_checks_passed": sum(c["passed"] for c in checks),
        "data_quality_checks_total": len(checks),
        "data_quality_checks": checks,
    }
    with open(output_dir / "results.json", "w", encoding="utf-8") as fh:
        json.dump(results, fh, indent=2)
    return results


if __name__ == "__main__":
    headline = run_pipeline()
    print("Retail KPI reporting pack complete (synthetic data).")
    for key in ("period", "total_orders", "total_net_revenue_gbp",
                "gross_margin_pct", "average_order_value_gbp",
                "returns_rate_pct", "peak_month", "top_category",
                "top_region", "data_quality_checks_passed",
                "data_quality_checks_total"):
        print(f"{key}: {headline[key]}")
