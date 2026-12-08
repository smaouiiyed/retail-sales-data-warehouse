"""Retail Sales Data Warehouse - interactive application.

Runs the whole project from one web UI:
  * Pipeline:      generate raw data, (re)build the warehouse, upload and load new sales files
  * Dashboards:    Sales Overview, Customers & Channels, Data Quality (same pages as the Power BI report)
  * SQL Explorer:  run the analysis queries from sql/04_analysis_queries.sql or your own (read-only)
  * Data & Export: browse every table / view and download the Power BI CSV marts

Start it with:   streamlit run app.py
"""
import io
import logging
import re
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from etl import pipeline  # noqa: E402
from etl.db import connect  # noqa: E402

RAW_DIR = ROOT / "raw"
DB_PATH = ROOT / "warehouse.db"
DB_URL = f"sqlite:///{DB_PATH}"
EXPORT_DIR = ROOT / "exports"
QUERY_FILE = ROOT / "sql" / "04_analysis_queries.sql"

MAIN_COLOR = "#2B6CB0"
SALES_COLUMNS = ["order_id", "line_no", "order_date", "customer_id", "product_id",
                 "quantity", "unit_price", "discount_pct", "channel"]
VIEWS = ["vw_sales_mart", "vw_monthly_kpi", "vw_customer_summary", "vw_dq_summary"]
TABLES = ["fact_sales", "dim_customer", "dim_product", "dim_date", "etl_run_log", "dq_issue"]

st.set_page_config(page_title="Retail Sales Data Warehouse", page_icon="📊", layout="wide")


# ====================================================================== data access
def warehouse_exists():
    return DB_PATH.exists() and DB_PATH.stat().st_size > 0


def db_version():
    """Changes whenever the database file changes, so cached reads are refreshed."""
    return DB_PATH.stat().st_mtime if warehouse_exists() else 0


def read_only_conn():
    return sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)


@st.cache_data(show_spinner=False)
def query(sql, version):
    with closing(read_only_conn()) as conn:
        return pd.read_sql_query(sql, conn)


def q(sql):
    return query(sql, db_version())


@st.cache_data(show_spinner=False)
def load_mart(version):
    df = query("SELECT * FROM vw_sales_mart", version)
    df["order_date"] = pd.to_datetime(df["order_date"])
    return df


def named_queries():
    blocks = re.split(r"-- name: (\w+)\n", QUERY_FILE.read_text(encoding="utf-8"))[1:]
    return {name: body.strip().rstrip(";") for name, body in zip(blocks[::2], blocks[1::2])}


class ListHandler(logging.Handler):
    """Collects pipeline log lines so they can be shown in the UI."""

    def __init__(self):
        super().__init__()
        self.lines = []
        self.setFormatter(logging.Formatter("%(asctime)s  %(message)s", "%H:%M:%S"))

    def emit(self, record):
        self.lines.append(self.format(record))


def with_etl_log(fn):
    handler = ListHandler()
    logger = logging.getLogger("etl")
    logger.setLevel(logging.INFO)
    logger.addHandler(handler)
    try:
        fn()
    finally:
        logger.removeHandler(handler)
    return handler.lines


def fmt_money(v):
    if abs(v) >= 1e6:
        return f"{v / 1e6:,.2f} M"
    if abs(v) >= 1e3:
        return f"{v / 1e3:,.1f} K"
    return f"{v:,.2f}"


@st.cache_resource(show_spinner="First start: building the warehouse from raw/*.csv ...")
def ensure_warehouse():
    """Build warehouse.db on first start (it is not in Git), once per server process."""
    if not warehouse_exists() and any(RAW_DIR.glob("sales_*.csv")):
        db = pipeline.run(DB_URL, raw_dir=str(RAW_DIR))
        db.close()
    return True


def need_warehouse():
    if not warehouse_exists():
        st.info("The warehouse has not been built yet. Go to **Pipeline** and click **Build warehouse**.")
        st.stop()


# ====================================================================== pages
def page_pipeline():
    st.title("ETL Pipeline")
    st.caption("raw/*.csv → clean & validate → stg_sales → fact_sales + dimensions → views → dashboards")

    # ---- status
    if warehouse_exists():
        counts = q("""SELECT (SELECT COUNT(*) FROM fact_sales)   AS fact_rows,
                             (SELECT COUNT(*) FROM dim_customer) AS customers,
                             (SELECT COUNT(*) FROM dim_product)  AS products,
                             (SELECT COUNT(*) FROM dq_issue)     AS rejected,
                             (SELECT COUNT(*) FROM etl_run_log)  AS runs""").iloc[0]
        c = st.columns(5)
        c[0].metric("Fact rows", f"{counts.fact_rows:,}")
        c[1].metric("Customers", f"{counts.customers:,}")
        c[2].metric("Products", f"{counts.products:,}")
        c[3].metric("Rejected rows", f"{counts.rejected:,}")
        c[4].metric("ETL runs", f"{counts.runs:,}")
    else:
        st.warning("No warehouse yet. Build it below.")

    st.divider()
    left, right = st.columns(2)

    # ---- step 1: raw data
    with left:
        st.subheader("1. Raw source files")
        raw_files = sorted(RAW_DIR.glob("*.csv")) if RAW_DIR.exists() else []
        if raw_files:
            st.dataframe(pd.DataFrame({
                "file": [f.name for f in raw_files],
                "size (KB)": [round(f.stat().st_size / 1024, 1) for f in raw_files],
            }), hide_index=True, width="stretch")
        else:
            st.info("No raw files yet.")
        if st.button("Regenerate synthetic raw data", help="Runs 01_generate_raw_data.py"):
            with st.spinner("Generating messy CSV files..."):
                res = subprocess.run([sys.executable, "01_generate_raw_data.py"], cwd=ROOT,
                                     capture_output=True, text=True)
            (st.success if res.returncode == 0 else st.error)("Done" if res.returncode == 0 else "Failed")
            st.code(res.stdout + res.stderr or "(no output)")

    # ---- step 2: build warehouse
    with right:
        st.subheader("2. Build the warehouse")
        st.write("Drops `warehouse.db` and loads dimensions plus every `raw/sales_*.csv` file.")
        if st.button("Build warehouse", type="primary"):
            def rebuild():
                if DB_PATH.exists():
                    DB_PATH.unlink()
                db = pipeline.run(DB_URL, raw_dir=str(RAW_DIR))
                db.close()

            with st.spinner("Running ETL..."):
                try:
                    lines = with_etl_log(rebuild)
                    st.cache_data.clear()
                    st.success("Warehouse built.")
                    st.code("\n".join(lines))
                except Exception as exc:  # noqa
                    st.error(f"ETL failed: {exc}")

        if warehouse_exists() and st.button("Export Power BI CSVs to exports/"):
            EXPORT_DIR.mkdir(exist_ok=True)
            for v in VIEWS:
                q(f"SELECT * FROM {v}").to_csv(EXPORT_DIR / f"{v}.csv", index=False)
            st.success(f"Exported {len(VIEWS)} files to {EXPORT_DIR}")

    # ---- step 3: upload a new file
    st.divider()
    st.subheader("3. Load a new sales file")
    st.write("Upload a CSV with the columns: `" + "`, `".join(SALES_COLUMNS) + "` (any case). "
             "It is cleaned with the same rules and loaded incrementally. Re-loading a file replaces "
             "its orders instead of duplicating them.")
    upload = st.file_uploader("Sales CSV", type="csv")
    if upload is not None:
        need_warehouse()
        raw = pd.read_csv(io.BytesIO(upload.getvalue()), dtype=str)
        cols = {c.strip().lower().replace(" ", "_") for c in raw.columns}
        missing = [c for c in SALES_COLUMNS if c not in cols]
        st.dataframe(raw.head(10), width="stretch")
        if missing:
            st.error(f"Missing columns: {', '.join(missing)}")
        else:
            name = re.sub(r"[^A-Za-z0-9_.-]", "_", upload.name)
            if not name.lower().startswith("sales_"):
                name = "sales_" + name
            save_to_raw = st.checkbox(f"Also keep it as raw/{name} (included in future rebuilds)", value=True)
            if st.button(f"Load {len(raw):,} rows"):
                target = RAW_DIR / name if save_to_raw else ROOT / f".upload_{name}"
                target.write_bytes(upload.getvalue())

                def load():
                    db = connect(DB_URL)
                    try:
                        pipeline.load_sales(db, str(target))
                    finally:
                        db.close()

                try:
                    lines = with_etl_log(load)
                    st.cache_data.clear()
                    st.success("Loaded.")
                    st.code("\n".join(lines))
                except Exception as exc:  # noqa
                    st.error(f"Load failed: {exc}")
                finally:
                    if not save_to_raw:
                        target.unlink(missing_ok=True)

    # ---- run log
    if warehouse_exists():
        st.divider()
        st.subheader("ETL run log")
        st.dataframe(q("SELECT * FROM etl_run_log ORDER BY run_id DESC"), hide_index=True,
                     width="stretch")


def filters(df, key):
    """One row of slicers at the top of the page (month, country, channel, segment)."""
    months = df.drop_duplicates("month").sort_values("month")["month_name"].tolist()
    c = st.columns(4)
    sel = {
        "month_name": c[0].multiselect("Month", months, key=f"{key}_m"),
        "country_code": c[1].multiselect("Country", sorted(df.country_code.unique()), key=f"{key}_c"),
        "channel": c[2].multiselect("Channel", sorted(df.channel.unique()), key=f"{key}_ch"),
        "segment": c[3].multiselect("Segment", sorted(df.segment.unique()), key=f"{key}_s"),
    }
    for col, values in sel.items():
        if values:
            df = df[df[col].isin(values)]
    return df


def page_overview():
    st.title("Sales Overview")
    need_warehouse()
    df = filters(load_mart(db_version()), "ov")
    if df.empty:
        st.warning("No data for this selection.")
        return

    revenue, gross = df.net_amount.sum(), df.gross_amount.sum()
    orders = df.order_id.nunique()
    c = st.columns(4)
    c[0].metric("Net revenue", fmt_money(revenue))
    c[1].metric("Orders", f"{orders:,}")
    c[2].metric("Avg order value", f"{revenue / orders:,.2f}")
    c[3].metric("Avg discount", f"{(gross - revenue) / gross:.1%}")

    left, right = st.columns(2)
    monthly = (df.groupby(["month", "month_name"], as_index=False).net_amount.sum().sort_values("month"))
    fig = px.line(monthly, x="month_name", y="net_amount", markers=True,
                  labels={"month_name": "", "net_amount": "Net revenue"}, title="Net revenue by month")
    fig.update_traces(line_color=MAIN_COLOR)
    left.plotly_chart(fig)

    cat = df.groupby("category", as_index=False).net_amount.sum().sort_values("net_amount")
    top = cat.iloc[-1]
    fig = px.bar(cat, x="net_amount", y="category", orientation="h",
                 labels={"category": "", "net_amount": "Net revenue"},
                 title=f"{top.category} drives {top.net_amount / cat.net_amount.sum():.0%} of revenue")
    fig.update_traces(marker_color=MAIN_COLOR)
    right.plotly_chart(fig)

    left, right = st.columns(2)
    wd_order = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    wd = df.groupby("weekday_name").order_id.nunique().reindex(wd_order).reset_index(name="orders")
    fig = px.bar(wd, x="weekday_name", y="orders", title="Orders by weekday",
                 labels={"weekday_name": "", "orders": "Orders"})
    fig.update_traces(marker_color=MAIN_COLOR)
    left.plotly_chart(fig)

    ch = df.groupby("channel", as_index=False).net_amount.sum()
    fig = px.pie(ch, names="channel", values="net_amount", hole=.5, title="Revenue share by channel",
                 color_discrete_sequence=[MAIN_COLOR, "#63B3ED", "#BEE3F8"])
    right.plotly_chart(fig)


def page_customers():
    st.title("Customers & Channels")
    need_warehouse()
    df = filters(load_mart(db_version()), "cu")
    if df.empty:
        st.warning("No data for this selection.")
        return

    c = st.columns(3)
    c[0].metric("Active customers", f"{df.customer_id.nunique():,}")
    per_cust = df.groupby("customer_id").order_id.nunique()
    c[1].metric("Avg orders per customer", f"{per_cust.mean():.2f}")
    c[2].metric("Repeat customers", f"{(per_cust > 1).mean():.1%}")

    left, right = st.columns(2)
    g = df.groupby(["channel", "segment"])
    aov = (g.net_amount.sum() / g.order_id.nunique()).unstack().round(2)
    fig = px.imshow(aov, text_auto=",.0f", color_continuous_scale="Blues", aspect="auto",
                    title="Avg order value: channel × segment", labels={"color": "AOV"})
    left.plotly_chart(fig)

    country = df.groupby("country_code", as_index=False).net_amount.sum().sort_values("net_amount")
    fig = px.bar(country, x="net_amount", y="country_code", orientation="h", title="Net revenue by country",
                 labels={"country_code": "", "net_amount": "Net revenue"})
    fig.update_traces(marker_color=MAIN_COLOR)
    right.plotly_chart(fig)

    st.subheader("Top 10 customers by net revenue")
    top = (df.groupby(["customer_id", "customer_name", "country_code", "segment"], as_index=False)
             .agg(orders=("order_id", "nunique"), net_revenue=("net_amount", "sum"))
             .nlargest(10, "net_revenue"))
    top["net_revenue"] = top.net_revenue.round(2)
    st.dataframe(top, hide_index=True, width="stretch")

    st.subheader("Customer lookup")
    cid = st.selectbox("Customer", sorted(df.customer_id.unique()), index=None, placeholder="Pick a customer")
    if cid:
        orders = df[df.customer_id == cid].sort_values("order_date", ascending=False)
        st.dataframe(orders[["order_date", "order_id", "line_no", "product_name", "category", "channel",
                             "quantity", "unit_price", "discount_pct", "net_amount"]],
                     hide_index=True, width="stretch")


def page_quality():
    st.title("Data Quality")
    need_warehouse()
    runs = q("SELECT * FROM etl_run_log WHERE source_file LIKE 'sales_%' ORDER BY run_id")
    if runs.empty:
        st.info("No sales files loaded yet.")
        return
    files = st.multiselect("Source file", runs.source_file.unique().tolist())
    if files:
        runs = runs[runs.source_file.isin(files)]
    ids = ",".join(str(i) for i in runs.run_id)

    read, loaded, rejected = runs.rows_read.sum(), runs.rows_loaded.sum(), runs.rows_rejected.sum()
    c = st.columns(4)
    c[0].metric("Rows read", f"{read:,}")
    c[1].metric("Rows loaded", f"{loaded:,}")
    c[2].metric("Rows rejected", f"{rejected:,}")
    c[3].metric("Rejection rate", f"{rejected / read:.1%}" if read else "-")

    left, right = st.columns([3, 2])
    rules = q(f"SELECT rule, COUNT(*) AS rows FROM dq_issue WHERE run_id IN ({ids}) "
              "GROUP BY rule ORDER BY rows")
    fig = px.bar(rules, x="rows", y="rule", orientation="h", title="Rejected rows by rule",
                 labels={"rule": "", "rows": "Rows"})
    fig.update_traces(marker_color=MAIN_COLOR)
    left.plotly_chart(fig)

    right.subheader("Reconciliation by file")
    rec = runs[["source_file", "rows_read", "rows_loaded", "rows_rejected", "status"]].copy()
    rec["unexplained"] = rec.rows_read - rec.rows_loaded - rec.rows_rejected
    right.dataframe(rec, hide_index=True, width="stretch")
    if (rec.unexplained != 0).any():
        right.error("Some rows are neither loaded nor rejected.")
    else:
        right.success("Every row read is either loaded or rejected.")

    st.subheader("Rejected rows")
    rule = st.selectbox("Rule", ["(all)"] + rules.rule.tolist()[::-1])
    where = f"i.run_id IN ({ids})" + ("" if rule == "(all)" else f" AND i.rule = '{rule}'")
    issues = q(f"""SELECT r.source_file, i.source_row, i.rule, i.raw_payload
                   FROM dq_issue i JOIN etl_run_log r ON r.run_id = i.run_id
                   WHERE {where} ORDER BY r.run_id, i.source_row""")
    st.caption(f"{len(issues):,} rows")
    st.dataframe(issues, hide_index=True, width="stretch")
    st.download_button("Download rejected rows (CSV)", issues.to_csv(index=False), "rejected_rows.csv")


def page_sql():
    st.title("SQL Explorer")
    need_warehouse()
    st.caption("The database is opened read-only, so queries here cannot change data.")
    queries = named_queries()
    choice = st.selectbox("Analysis query (sql/04_analysis_queries.sql)", ["(write my own)"] + list(queries))
    default = "SELECT * FROM vw_monthly_kpi" if choice == "(write my own)" else queries[choice]
    sql = st.text_area("SQL", default, height=220, key=f"sql_{choice}")
    if st.button("Run", type="primary") or choice != "(write my own)":
        try:
            with closing(read_only_conn()) as conn:
                res = pd.read_sql_query(sql, conn)
            st.caption(f"{len(res):,} rows")
            st.dataframe(res, hide_index=True, width="stretch")
            st.download_button("Download result (CSV)", res.to_csv(index=False), "query_result.csv")
        except Exception as exc:  # noqa
            st.error(str(exc))

    with st.expander("Schema"):
        schema = q("SELECT type, name, sql FROM sqlite_master WHERE type IN ('table','view') "
                   "AND name NOT LIKE 'sqlite_%' ORDER BY type, name")
        for _, r in schema.iterrows():
            st.markdown(f"**{r['name']}** ({r['type']})")
            st.code(r["sql"], language="sql")


def page_data():
    st.title("Data & Export")
    need_warehouse()
    name = st.selectbox("Table or view", VIEWS + TABLES)
    total = q(f"SELECT COUNT(*) AS n FROM {name}").n[0]
    limit = st.slider("Rows to show", 100, 5000, 500, step=100)
    df = q(f"SELECT * FROM {name} LIMIT {limit}")
    st.caption(f"Showing {len(df):,} of {total:,} rows")
    st.dataframe(df, hide_index=True, width="stretch")
    st.download_button(f"Download full {name}.csv", q(f"SELECT * FROM {name}").to_csv(index=False),
                       f"{name}.csv")


# ====================================================================== navigation
PAGES = {
    "Pipeline": page_pipeline,
    "Sales Overview": page_overview,
    "Customers & Channels": page_customers,
    "Data Quality": page_quality,
    "SQL Explorer": page_sql,
    "Data & Export": page_data,
}

ensure_warehouse()

with st.sidebar:
    st.header("📊 Retail Sales DWH")
    page = st.radio("Go to", list(PAGES), label_visibility="collapsed")
    st.divider()
    if warehouse_exists():
        st.caption(f"Database: `{DB_PATH.name}` ({DB_PATH.stat().st_size / 1e6:.1f} MB)")
    st.caption("All data is synthetic.")

PAGES[page]()
