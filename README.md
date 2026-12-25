# Retail KPI Reporting Automation

An automated monthly retail KPI reporting pack built by Shruti Sanjay Patil,
Data Analyst and Data Engineer. One command turns raw order lines into a
checked, ready to share KPI summary covering revenue, gross margin, orders,
average order value, returns rate, category and region performance, and
month-on-month change. It mirrors the Power BI and reporting automation work
in her background, with the reporting logic held in tested SQL and Python
instead of manual spreadsheet steps.

## Synthetic data note

All data in this project is synthetic. Orders are generated locally with a
fixed random seed (42) in `src/generate_data.py`, with seasonal demand,
category price and margin profiles, regional mix and category level return
rates designed to behave like a plausible UK retailer. No real retailer,
customer or transaction data is used anywhere, and every number below comes
from that synthetic dataset.

## Problem

Monthly retail reporting is often rebuilt by hand: extract orders, clean
them in a spreadsheet, calculate KPIs, check totals, then copy figures into
a pack. That is slow, hard to audit and easy to break when a definition
changes. This project automates the full path with fixed KPI definitions,
data quality checks and a reconciliation step, so the same pack can be
rerun every month and trusted.

## Method

1. **Generate**: `src/generate_data.py` creates 12 months of synthetic order
   lines for 2025 across five categories (Electronics, Home and Kitchen,
   Clothing, Beauty, Sports and Outdoors), six UK regions and two channels
   (Online and Store), with units, unit price, unit cost, discount rate and
   a returned flag on every row.
2. **Load**: `src/pipeline.py` loads the orders into a local SQLite
   database (`outputs/retail_kpi.db`).
3. **Query**: SQL calculates the monthly KPI table, using a `LAG` window
   function for month-on-month revenue change, plus category and region
   KPI tables with the same definitions.
4. **Check**: nine data quality checks run before anything is written,
   covering missing values, unique order IDs, positive units and prices,
   discount range, binary returns flag, valid dates, twelve months present,
   and two reconciliations: SQL revenue against an independent pandas
   calculation, and monthly order counts against the source row count.
   The pipeline stops with an error if any check fails.
5. **Publish**: the pack is written to `outputs/` as CSV files for BI tools
   such as Power BI, plus `results.json` with the headline metrics.

### KPI definitions

- Net revenue: `units * unit_price * (1 - discount_rate)`, excluding
  returned orders.
- Gross profit: net revenue minus unit cost on non-returned orders.
- Gross margin percent: gross profit divided by net revenue, times 100.
- Average order value: net revenue divided by non-returned orders.
- Returns rate percent: returned orders divided by all orders, times 100.
- Month-on-month change: revenue change against the previous month, in
  percent, calculated with the SQL `LAG` window function.

## How to run

Requires Python 3.12 with pandas and numpy (see `requirements.txt`).
SQLite is part of the Python standard library.

```bash
pip install -r requirements.txt
python3 -m src.pipeline
python3 -m unittest discover -s tests -v
```

Outputs written to `outputs/`:

- `kpi_summary.csv`: one row per month with orders, completed and returned
  orders, net revenue, gross profit, gross margin percent, average order
  value, returns rate percent and month-on-month revenue change.
- `category_kpi.csv` and `region_kpi.csv`: the same KPI set by category
  and by region.
- `results.json`: headline metrics and the data quality check results.
- `retail_kpi.db`: the SQLite database holding the synthetic orders table.

## Verified results (synthetic data, seed 42)

These figures are taken directly from `outputs/results.json` and the CSV
files produced by the run above. Rerunning the pipeline reproduces them
exactly.

| Metric | Value |
| --- | --- |
| Period | 2025-01 to 2025-12 |
| Total orders | 30,600 |
| Completed orders | 28,748 |
| Returned orders | 1,852 |
| Total net revenue | 2,836,121.16 GBP |
| Total gross profit | 916,880.61 GBP |
| Gross margin | 32.33% |
| Average order value | 98.65 GBP |
| Returns rate | 6.05% |
| Peak month | 2025-12, with 304,376.39 GBP net revenue |
| Latest month month-on-month revenue change | +8.73% in 2025-12 |
| Top category | Electronics, with 1,223,305.34 GBP net revenue |
| Top region | London, with 768,180.55 GBP net revenue |
| Data quality checks passed | 9 of 9 |

What the pack shows on this synthetic data:

- Revenue builds through the year and peaks in December 2025 at
  304,376.39 GBP, up 8.73% on November, which fits the seasonal demand
  built into the generator.
- Gross margin is highest early in the year (33.43% in January 2025) and
  dips to 28.48% in November and 28.63% in December, when discounting is
  heavier. The pack makes that margin cost of peak trading visible instead
  of hiding it behind the revenue headline.
- Electronics drives revenue (1,223,305.34 GBP) but at the lowest category
  margin, while Clothing has the highest returns rate at 10.98%, well above
  the overall 6.05%. Both are exactly the kind of category level signals a
  monthly pack should surface for trading and returns decisions.
- London is the largest region at 768,180.55 GBP, ahead of the South East
  at 585,690.58 GBP, with regional margins tightly grouped, so regional
  differences here are volume driven rather than margin driven.

## Tests

Seven unit tests in `tests/test_pipeline.py`, all passing:

- Generation is deterministic for a fixed seed.
- Generated data has twelve months, unique IDs, no missing values and
  valid ranges.
- Monthly KPI maths matches a small hand-checked fixture, including
  revenue, profit, margin, average order value and returns rate.
- Month-on-month change matches the fixture (a 20.00% rise) and is empty
  for the first month.
- Category and region segment KPIs match the fixture, and unsupported
  segments are rejected.
- Data quality checks pass on clean data and catch a bad discount rate and
  a duplicate order ID.
- The full pipeline writes the complete reporting pack, and the CSV totals
  reconcile to `results.json`.

## Skills demonstrated

- SQL: aggregation, conditional revenue and profit logic, `strftime` month
  bucketing, and the `LAG` window function for month-on-month change.
- Python: pandas and numpy for synthetic data generation and independent
  reconciliation, sqlite3 for the reporting database.
- Reporting automation: one-command monthly pack with fixed KPI
  definitions, CSV outputs ready for Power BI, and a JSON headline summary.
- Data quality: named checks with pass flags, reconciliation between SQL
  and pandas, and fail-fast behaviour before publishing.
- Testing: hand-checked KPI fixtures and end-to-end output tests with
  unittest.

## Project structure

```text
retail-kpi-reporting-automation/
  README.md
  requirements.txt
  src/
    generate_data.py   Synthetic order generation, fixed seed
    pipeline.py        SQLite load, SQL KPIs, checks, outputs
  tests/
    test_pipeline.py   Seven unit tests
  outputs/
    kpi_summary.csv
    category_kpi.csv
    region_kpi.csv
    results.json
    retail_kpi.db
```

## Limitations and next steps

- The data is synthetic, so the figures demonstrate the reporting method,
  not any real trading performance.
- A production version would read orders from a warehouse or ERP extract
  instead of the generator, schedule the run monthly, and load the CSV
  outputs into a Power BI dashboard with the same KPI definitions.
- Natural extensions: channel level KPIs (the channel field is already in
  the data), year-on-year comparison once a second year exists, and
  alerting when returns rate or margin moves beyond a set threshold.
