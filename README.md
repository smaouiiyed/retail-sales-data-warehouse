# Retail Data Warehouse with ETL Pipeline and Tableau Marts

An end-to-end mini data-warehouse project: messy client CSV exports are cleaned with Python (pandas, SQLAlchemy),
loaded into a star schema, checked with data-quality rules, analysed with SQL and prepared as data sources for Tableau dashboards.

> All data is synthetic. The raw files are deliberately messy (mixed date formats, decimal commas, duplicates, missing and
> unknown IDs, negative quantities, future dates) to imitate real client exports.

## What this project demonstrates
| Task | Where |
|---|---|
| Tableau dashboards | `exports/` data sources + the dashboard guide below |
| SQL queries | `sql/04_analysis_queries.sql` (CTEs, window functions, ranking, reconciliation) |
| ETL pipelines in Python (pandas, SQLAlchemy) | `etl/` (`transform.py`, `db.py`, `pipeline.py`) |
| Data warehouse | `sql/01_schema.sql` (star schema), `sql/02_views.sql` (reporting layer) |
| Data questions of all kinds | Data-quality log (`dq_issue`, `vw_dq_summary`) and the ad-hoc section below |

## Architecture
```
raw/*.csv  ->  etl/transform.py (clean, validate)  ->  stg_sales  ->  fact_sales  ->  views (vw_*)  ->  Tableau
                       |                                                ^
                       +-> dq_issue (rejected rows + rule)     dim_customer, dim_product, dim_date
                                 etl_run_log (one row per file load: read / loaded / rejected / status)
```

**Star schema** (grain of the fact table = one order line)
- `fact_sales`: quantity, unit_price, discount_pct, gross_amount, net_amount, foreign keys to the dimensions
- `dim_customer`, `dim_product`, `dim_date` (surrogate keys, business keys kept as unique columns)

**Design decisions worth explaining in an interview**
- **Idempotent loads:** re-running a file replaces its orders instead of duplicating them (tested in `tests/`).
- **Rejects are kept, not dropped:** every rejected row goes to `dq_issue` with the rule it violated and the raw row as JSON.
- **Reconciliation:** `rows_read = rows_loaded + rows_rejected` is checked per file (`warehouse_reconciliation` query).
- **Pure transformation functions:** `transform.py` has no database access, so it is easy to unit-test.
- **Dimensions use SCD type 1** (overwrite). Keeping history (SCD type 2) would be a natural next step.
- **Dashboards read from views,** not from raw tables, so business logic lives in one place.

## How to run
```bash
pip install pandas numpy sqlalchemy          # sqlalchemy optional: the code falls back to sqlite3
python 01_generate_raw_data.py               # creates the messy files in raw/
python -m etl.pipeline                       # builds warehouse.db (dimensions + all sales files)
python run_analysis.py                       # prints analysis results, writes Tableau CSVs to exports/
python -m unittest discover -s tests -v      # 10 tests
```
To use another database, change only the URL, for example
`python -m etl.pipeline --db postgresql+psycopg2://user:pw@host/dbname` (the SQL files use SQLite syntax for
`AUTOINCREMENT`; on PostgreSQL / SQL Server replace it with `SERIAL` / `IDENTITY`).

## Results from the generated data
- 31,959 sales rows read, 30,127 loaded, 1,832 rejected (5.7 %), 0 unexplained rows.
- Main rejection reasons per file: duplicate lines (~2.0 %), missing customer ID (~1.0 %), unknown product (~1.0 %),
  invalid quantity (~0.8 %), unknown customer (~0.5 %), invalid or future dates (~0.3 % each).
- Net revenue Jan-Jun 2024: about 13.3 M. Furniture contributes 48.5 % of revenue, Electronics 23.2 %.
- Average discount is about 7 % in every category, so discounting does not explain the category differences.
- Orders are spread almost evenly across weekdays (Friday and Saturday slightly ahead).

## Ad-hoc requests (examples of how I would answer project teams)
| Question from a project team | Answer |
|---|---|
| "Why do the order counts differ from the client's export?" | Compare `rows_read` and `rows_rejected` per file in `etl_run_log`, then look at the rules in `dq_issue`. |
| "Who are our top customers per country?" | `top3_customers_per_country` query (ROW_NUMBER over a partition). |
| "Which channel and segment combination has the highest order value?" | `channel_and_segment_matrix` query (Store x Small Business is highest). |
| "Can I get this in Tableau?" | Connect to `exports/vw_sales_mart.csv` or the `vw_sales_mart` view. |

## Tableau dashboard guide
You build this part yourself in Tableau Public (free) or Tableau Desktop. Take screenshots and add them to the repository.

**Data source:** `exports/vw_sales_mart.csv` (one wide table, one row per order line). Add `vw_monthly_kpi.csv` for a second sheet.

**Calculated fields**
```
// Average order value
SUM([net_amount]) / COUNTD([order_id])

// Discount %
(SUM([gross_amount]) - SUM([net_amount])) / SUM([gross_amount])

// First order date per customer (LOD)
{ FIXED [customer_id] : MIN([order_date]) }

// New vs returning customer in the current row (LOD)
IF [order_date] = { FIXED [customer_id] : MIN([order_date]) } THEN "New" ELSE "Returning" END

// Revenue share of the category (table calc)
SUM([net_amount]) / TOTAL(SUM([net_amount]))
```

**Dashboard 1: Sales overview**
- KPI tiles: net revenue, orders, average order value, discount %
- Line chart: net revenue by month (compare with the previous period)
- Bar chart: revenue by category (sorted), coloured by one colour only
- Filters: month, country, channel, segment (apply to all sheets)

**Dashboard 2: Customers and channels**
- Heat map: channel x segment, coloured by average order value
- Map or bar chart: revenue by country
- Table: top 10 customers with lifetime revenue

**Dashboard 3: Data quality (for the client or project team)**
- Bar chart of rejected rows by rule, from `exports/vw_dq_summary.csv`
- Text: how many rows were loaded vs rejected per file

**Design tips:** use one or two colours, put the most important number top left, give each sheet a title that states the finding
("Furniture drives almost half of revenue"), and keep filters in one place.

## Limitations (honest notes)
- The data is synthetic, so findings reflect how I generated it. For example the repeat-customer rate is 100 %
  because every simulated customer orders about 8 times in six months, which is unrealistic.
- Everything was executed with the sqlite3 fallback. The SQLAlchemy code path has the same interface but was not run
  when the project was generated, because SQLAlchemy could not be installed there. Run it once on your machine before relying on it.
- No Tableau workbook is included. The dashboards must be built in Tableau.
- Possible extensions: SCD type 2 for customers, incremental loads based on file or date watermarks, a scheduler (cron / Airflow),
  PostgreSQL as target, and a dbt-style test layer.
