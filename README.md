# Retail Data Warehouse with ETL Pipeline and Power BI Dashboard

An end-to-end mini data-warehouse project: messy client CSV exports are cleaned with Python (pandas, SQLAlchemy),
loaded into a star schema, checked with data-quality rules, analysed with SQL and reported in a Power BI dashboard.

> All data is synthetic. The raw files are deliberately messy (mixed date formats, decimal commas, duplicates, missing and
> unknown IDs, negative quantities, future dates) to imitate real client exports.

## What this project demonstrates
| Task | Where |
|---|---|
| Power BI dashboard (DAX, data model, 3 report pages) | `dashboard/RetailSales.pbip` |
| SQL queries | `sql/04_analysis_queries.sql` (CTEs, window functions, ranking, reconciliation) |
| ETL pipelines in Python (pandas, SQLAlchemy) | `etl/` (`transform.py`, `db.py`, `pipeline.py`) |
| Data warehouse | `sql/01_schema.sql` (star schema), `sql/02_views.sql` (reporting layer) |
| Data questions of all kinds | Data-quality log (`dq_issue`, `vw_dq_summary`) and the ad-hoc section below |

## Architecture
```
raw/*.csv  ->  etl/transform.py (clean, validate)  ->  stg_sales  ->  fact_sales  ->  views (vw_*)  ->  exports/*.csv  ->  Power BI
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
- **The dashboard reads from views,** not from raw tables, so business logic lives in one place.

## Run it as an application
```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
streamlit run app.py                         # opens http://localhost:8501
```
The app (`app.py`) runs the whole project from one web UI:
- **Pipeline:** regenerate the raw data, rebuild the warehouse, upload a new sales CSV and load it incrementally, see the ETL run log
- **Sales Overview / Customers & Channels / Data Quality:** the Power BI pages rebuilt with interactive filters
- **SQL Explorer:** run the queries in `sql/04_analysis_queries.sql` or your own (the database is opened read-only)
- **Data & Export:** browse every table and view, download CSVs, export the Power BI marts

## How to run (command line)
```bash
pip install pandas numpy sqlalchemy          # sqlalchemy optional: the code falls back to sqlite3
python 01_generate_raw_data.py               # creates the messy files in raw/
python -m etl.pipeline                       # builds warehouse.db (dimensions + all sales files)
python run_analysis.py                       # prints analysis results, writes Power BI CSVs to exports/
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
| "Can I see this in Power BI?" | Open `dashboard/RetailSales.pbip`, or connect to `exports/vw_sales_mart.csv`. |

## Power BI dashboard
The report is saved as a **Power BI Project** (`.pbip`): the data model is stored as TMDL text files and the report as
PBIR JSON files, so every measure and visual can be reviewed in Git.

```
dashboard/
├── RetailSales.pbip                  <- open this file in Power BI Desktop
├── RetailSales.SemanticModel/        <- data model: tables, Power Query, DAX measures (TMDL)
└── RetailSales.Report/               <- report pages and visuals (PBIR)
```

**How to open it**
1. Run the pipeline and `run_analysis.py` so that `exports/` contains the CSV files.
2. Open `dashboard/RetailSales.pbip` in Power BI Desktop.
3. Go to **Transform data → Edit parameters** and set `DataFolder` to the full path of your `exports\` folder
   (ending with `\`).
4. Click **Home → Refresh**.

**Data model**
- `vw_sales_mart`: one wide table, one row per order line (from the `vw_sales_mart` view).
- `vw_dq_summary`: one row per load and data-quality rule (from the `vw_dq_summary` view).
- The CSV files are read with the `en-US` culture, so decimals load correctly on machines with other regional settings
  (for example French, where the decimal separator is a comma).

**DAX measures**
```dax
Net Revenue      = SUM(vw_sales_mart[net_amount])
Orders           = DISTINCTCOUNT(vw_sales_mart[order_id])
Avg Order Value  = DIVIDE([Net Revenue], [Orders])
Discount %       = DIVIDE(SUM(vw_sales_mart[gross_amount]) - [Net Revenue], SUM(vw_sales_mart[gross_amount]))
Active Customers = DISTINCTCOUNT(vw_sales_mart[customer_id])

Top 10 Customer Revenue =
    IF(
        ISINSCOPE(vw_sales_mart[customer_name])
            && RANKX(ALLSELECTED(vw_sales_mart[customer_name]), [Net Revenue]) <= 10,
        [Net Revenue]
    )

// Calculated column: is this order line from the customer's first order date?
Customer Type =
    VAR firstOrder = CALCULATE(MIN(vw_sales_mart[order_date]), ALLEXCEPT(vw_sales_mart, vw_sales_mart[customer_id]))
    RETURN IF(vw_sales_mart[order_date] = firstOrder, "New", "Returning")

// Data quality (one value per load, so totals are not multiplied by the number of rules)
Rows Read      = SUMX(VALUES(vw_dq_summary[run_id]), CALCULATE(MAX(vw_dq_summary[rows_read])))
Rows Rejected  = SUMX(VALUES(vw_dq_summary[run_id]), CALCULATE(MAX(vw_dq_summary[rows_rejected])))
Rejection Rate = DIVIDE([Rows Rejected], [Rows Read])
```

**Page 1: Sales Overview**
- KPI cards: net revenue, orders, average order value, average discount
- Line chart: net revenue by month
- Bar chart: net revenue by category ("Furniture drives almost half of revenue")
- Slicers: month, country, channel, segment

**Page 2: Customers & Channels**
- Matrix: average order value by channel x segment (use background colour formatting as a heat map)
- Table: top 10 customers by net revenue
- Bar chart: net revenue by country

**Page 3: Data Quality**
- KPI cards: rows read, loaded, rejected and rejection rate
- Bar chart: rejected rows by rule
- Table: reconciliation by source file

**Design choices:** one main colour, the most important number top left, titles that state the finding, and all filters
in one row at the top of the page.

## Limitations (honest notes)
- The data is synthetic, so findings reflect how I generated it. For example the repeat-customer rate is 100 %
  because every simulated customer orders about 8 times in six months, which is unrealistic.
- Everything was executed with the sqlite3 fallback. The SQLAlchemy code path has the same interface but was not run
  when the project was generated, because SQLAlchemy could not be installed there. Run it once on your machine before relying on it.
- The Power BI report reads the exported CSV files. Connecting it directly to the database (for example PostgreSQL)
  would remove the export step.
- Possible extensions: SCD type 2 for customers, incremental loads based on file or date watermarks, a scheduler (cron / Airflow),
  PostgreSQL as target, a dbt-style test layer, and publishing the report to the Power BI Service with scheduled refresh.
