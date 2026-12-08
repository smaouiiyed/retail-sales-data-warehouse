"""Retail Sales Data Warehouse - interactive application.

Runs the whole project from one web UI:
  * Pipeline:      generate raw data, (re)build the warehouse, upload and load new sales files
  * Dashboards:    Sales Overview, Customers & Channels, Data Quality (same pages as the Power BI report)
  * SQL Explorer:  run the analysis queries from sql/04_analysis_queries.sql or your own (read-only)
  * Data & Export: browse every table / view and download the Power BI CSV marts

Start it with:   streamlit run app.py
"""
import html
import io
import logging
import re
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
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

SALES_COLUMNS = ["order_id", "line_no", "order_date", "customer_id", "product_id",
                 "quantity", "unit_price", "discount_pct", "channel"]
VIEWS = ["vw_sales_mart", "vw_monthly_kpi", "vw_customer_summary", "vw_dq_summary"]
TABLES = ["fact_sales", "dim_customer", "dim_product", "dim_date", "etl_run_log", "dq_issue"]

# ---------------------------------------------------------------- brand
NAVY, TEAL, AMBER = "#0B3C49", "#1F7A8C", "#F4A259"
TINT, INK, MUTED, GRID = "#E9F2F3", "#1B262C", "#5B6B73", "#E3ECEE"
TEAL_RAMP = [[0, "#E9F2F3"], [0.5, "#5FA3B1"], [1, NAVY]]   # sequential: one hue, light -> dark

st.set_page_config(page_title="Retail Sales DWH", page_icon="📊", layout="wide",
                   initial_sidebar_state="expanded")

CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap');

html, body, [class*="css"], .stApp, .stMarkdown, button, input, textarea, select {
  font-family: 'Inter', system-ui, -apple-system, 'Segoe UI', Arial, sans-serif;
}
.stApp { background: #F3F7F8; }
[data-testid="stHeader"] { background: transparent; }
[data-testid="stMainBlockContainer"] { padding-top: 2.2rem; padding-bottom: 3rem; max-width: 1400px; }

/* ---------- sidebar ---------- */
[data-testid="stSidebar"] { background: linear-gradient(180deg, #0B3C49 0%, #0E4757 60%, #12505F 100%); }
[data-testid="stSidebar"] * { color: #E6F0F2; }
.brand { display:flex; align-items:center; gap:.8rem; margin:.2rem 0 1.6rem 0; }
.brand-logo { width:44px; height:44px; border-radius:12px; background:#F4A259; display:flex;
  align-items:center; justify-content:center; font-weight:800; color:#0B3C49 !important; font-size:1rem;
  box-shadow: 0 6px 18px rgba(244,162,89,.35); }
.brand-name { font-weight:700; font-size:1.05rem; line-height:1.2; color:#FFFFFF !important; }
.brand-tag { font-size:.75rem; opacity:.7; letter-spacing:.04em; }
.nav-label { font-size:.7rem; letter-spacing:.12em; text-transform:uppercase; opacity:.55; margin:0 0 .4rem .2rem; }

[data-testid="stSidebar"] [data-testid="stRadio"] [role="radiogroup"] { gap: .25rem; }
[data-testid="stSidebar"] [data-testid="stRadio"] label {
  width:100%; padding:.62rem .85rem; border-radius:10px; margin:0; cursor:pointer;
  transition: background .15s ease; }
[data-testid="stSidebar"] [data-testid="stRadio"] label:hover { background: rgba(255,255,255,.08); }
[data-testid="stSidebar"] [data-testid="stRadio"] label > div:first-child { display:none; }
[data-testid="stSidebar"] [data-testid="stRadio"] label:has(input:checked) {
  background: rgba(244,162,89,.16); box-shadow: inset 0 0 0 1px rgba(244,162,89,.45); }
[data-testid="stSidebar"] [data-testid="stRadio"] label:has(input:checked) p { color:#F4A259 !important; font-weight:600; }
[data-testid="stSidebar"] [data-testid="stRadio"] p { font-size:.95rem; }

.side-status { margin-top:1.6rem; padding:.9rem 1rem; border-radius:12px; background: rgba(255,255,255,.06);
  border: 1px solid rgba(255,255,255,.08); font-size:.82rem; }
.side-status b { color:#FFFFFF !important; }
.dot { display:inline-block; width:8px; height:8px; border-radius:50%; margin-right:.45rem; vertical-align:middle; }
.side-foot { margin-top:1.2rem; font-size:.72rem; opacity:.55; line-height:1.5; }

/* ---------- hero banner ---------- */
.hero { position:relative; overflow:hidden; border-radius:20px; padding:1.9rem 2.2rem; margin-bottom:1.4rem;
  background: linear-gradient(120deg, #0B3C49 0%, #145F70 55%, #1F7A8C 100%);
  box-shadow: 0 14px 34px rgba(11,60,73,.22); display:flex; align-items:center; justify-content:space-between; }
.hero-kicker { display:inline-flex; align-items:center; gap:.5rem; font-size:.75rem; font-weight:700;
  letter-spacing:.14em; text-transform:uppercase; color:#F4A259; }
.hero-step { background:#F4A259; color:#0B3C49; border-radius:999px; padding:.12rem .6rem; letter-spacing:.04em; }
.hero-title { font-size:2.1rem; font-weight:800; color:#FFFFFF; margin:.35rem 0 .3rem 0; line-height:1.15; }
.hero-sub { color: rgba(230,240,242,.85); font-size:1rem; max-width: 720px; }
.hero-art { flex-shrink:0; opacity:.95; }
@media (max-width: 900px) { .hero-art { display:none; } }

/* ---------- KPI cards ---------- */
.kpi-grid { display:grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap:1rem; margin: .2rem 0 1.3rem 0; }
.kpi { background:#FFFFFF; border-radius:16px; padding:1.1rem 1.2rem; box-shadow: 0 2px 10px rgba(11,60,73,.06);
  border:1px solid #E6EEF0; transition: transform .15s ease, box-shadow .15s ease; }
.kpi:hover { transform: translateY(-2px); box-shadow: 0 10px 24px rgba(11,60,73,.10); }
.kpi-top { display:flex; align-items:center; gap:.6rem; }
.kpi-icon { width:34px; height:34px; border-radius:10px; display:flex; align-items:center; justify-content:center;
  font-family:'Material Symbols Rounded'; font-size:20px; background:#E9F2F3; color:#1F7A8C; }
.kpi-icon.warn { background:#FDEFE2; color:#B8651B; }
.kpi-icon.good { background:#E3F4EC; color:#1E7A4F; }
.kpi-label { font-size:.78rem; font-weight:600; letter-spacing:.06em; text-transform:uppercase; color:#5B6B73; }
.kpi-value { font-size:1.9rem; font-weight:800; color:#0B3C49; margin:.55rem 0 .1rem 0; letter-spacing:-.01em; }
.kpi-sub { font-size:.82rem; color:#5B6B73; }

/* ---------- cards (bordered containers) ---------- */
[class*="st-key-card"] { background:#FFFFFF; border:1px solid #E6EEF0 !important; border-radius:16px;
  box-shadow: 0 2px 10px rgba(11,60,73,.06); padding:1.1rem 1.2rem; }
.card-title { font-size:1.05rem; font-weight:700; color:#1B262C; margin-bottom:.1rem; }
.card-sub { font-size:.84rem; color:#5B6B73; margin-bottom:.4rem; }
.step-head { display:flex; align-items:center; gap:.7rem; margin-bottom:.5rem; }
.step-num { width:34px; height:34px; border-radius:50%; background:#F4A259; color:#0B3C49; font-weight:800;
  display:flex; align-items:center; justify-content:center; flex-shrink:0; }

/* ---------- badges ---------- */
.badge { display:inline-flex; align-items:center; gap:.4rem; padding:.35rem .75rem; border-radius:999px;
  font-size:.82rem; font-weight:600; }
.badge .ms { font-family:'Material Symbols Rounded'; font-size:18px; }
.badge.good { background:#E3F4EC; color:#1E7A4F; }
.badge.bad { background:#FBE6E6; color:#A23535; }

/* ---------- widgets ---------- */
.stButton > button, .stDownloadButton > button { border-radius:10px; font-weight:600; padding:.5rem 1.1rem;
  transition: transform .1s ease, box-shadow .15s ease; }
.stButton > button:hover, .stDownloadButton > button:hover { transform: translateY(-1px);
  box-shadow: 0 6px 16px rgba(31,122,140,.18); }
.stButton > button[kind="primary"] { background:#F4A259; border-color:#F4A259; color:#0B3C49; }
.stButton > button[kind="primary"]:hover { background:#F09443; border-color:#F09443; color:#0B3C49; }
[data-testid="stDataFrame"] { border-radius:12px; overflow:hidden; }
[data-testid="stFileUploaderDropzone"] { background:#F3F7F8; border:1.5px dashed #9CC3CC; border-radius:12px; }
[data-testid="stExpander"] details { background:#FFFFFF; border-radius:12px; border:1px solid #E6EEF0; }
code { color:#0B3C49; background:#E9F2F3; }
.app-foot { text-align:center; color:#8A989E; font-size:.78rem; margin-top:2.5rem; }
</style>
"""
st.markdown(CSS, unsafe_allow_html=True)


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


@st.cache_resource(show_spinner="First start: building the warehouse from raw/*.csv ...")
def ensure_warehouse():
    """Build warehouse.db on first start (it is not in Git), once per server process."""
    if not warehouse_exists() and any(RAW_DIR.glob("sales_*.csv")):
        db = pipeline.run(DB_URL, raw_dir=str(RAW_DIR))
        db.close()
    return True


def fmt_money(v):
    if abs(v) >= 1e6:
        return f"{v / 1e6:,.2f} M"
    if abs(v) >= 1e3:
        return f"{v / 1e3:,.1f} K"
    return f"{v:,.2f}"


def need_warehouse():
    if not warehouse_exists():
        st.info("The warehouse has not been built yet. Go to **Pipeline** and click **Build warehouse**.")
        st.stop()


# ====================================================================== UI components
HERO_ART = """<svg class="hero-art" width="230" height="140" viewBox="0 0 230 140" fill="none">
<line x1="115" y1="70" x2="115" y2="18" stroke="#F4A259" stroke-width="2" stroke-opacity=".7"/>
<line x1="115" y1="70" x2="40" y2="112" stroke="#F4A259" stroke-width="2" stroke-opacity=".7"/>
<line x1="115" y1="70" x2="190" y2="112" stroke="#F4A259" stroke-width="2" stroke-opacity=".7"/>
<rect x="80" y="4" width="70" height="26" rx="8" fill="#FFFFFF" fill-opacity=".14" stroke="#FFFFFF" stroke-opacity=".35"/>
<rect x="4" y="100" width="72" height="26" rx="8" fill="#FFFFFF" fill-opacity=".14" stroke="#FFFFFF" stroke-opacity=".35"/>
<rect x="154" y="100" width="72" height="26" rx="8" fill="#FFFFFF" fill-opacity=".14" stroke="#FFFFFF" stroke-opacity=".35"/>
<circle cx="115" cy="70" r="26" fill="#F4A259"/>
<circle cx="115" cy="70" r="34" stroke="#F4A259" stroke-opacity=".35" stroke-width="2"/>
<text x="115" y="74" text-anchor="middle" font-family="Inter,Arial" font-size="10" font-weight="700" fill="#0B3C49">FACT</text>
<text x="115" y="21" text-anchor="middle" font-family="Inter,Arial" font-size="9" fill="#FFFFFF">date</text>
<text x="40" y="117" text-anchor="middle" font-family="Inter,Arial" font-size="9" fill="#FFFFFF">customer</text>
<text x="190" y="117" text-anchor="middle" font-family="Inter,Arial" font-size="9" fill="#FFFFFF">product</text>
</svg>"""


def html_block(markup):
    st.markdown(markup, unsafe_allow_html=True)


def hero(kicker, title, subtitle, step=None):
    step_html = f'<span class="hero-step">{step}</span>' if step else ""
    html_block(f'<div class="hero"><div><div class="hero-kicker">{step_html}{kicker}</div>'
               f'<div class="hero-title">{title}</div><div class="hero-sub">{subtitle}</div></div>'
               f'{HERO_ART}</div>')


def kpis(items):
    """items: (icon, label, value, sub, tone) - tone '', 'warn' or 'good'."""
    cards = "".join(
        f'<div class="kpi"><div class="kpi-top"><span class="kpi-icon {tone}">{icon}</span>'
        f'<span class="kpi-label">{label}</span></div><div class="kpi-value">{value}</div>'
        f'<div class="kpi-sub">{sub}</div></div>'
        for icon, label, value, sub, tone in items)
    html_block(f'<div class="kpi-grid">{cards}</div>')


_card_n = [0]


def card(height=None):
    """White rounded card (a bordered container with a key the CSS can target)."""
    _card_n[0] += 1
    return st.container(border=True, height=height or "content", key=f"card{_card_n[0]}")


def card_header(title, sub=""):
    sub_html = f'<div class="card-sub">{sub}</div>' if sub else ""
    html_block(f'<div class="card-title">{title}</div>{sub_html}')


def badge(ok, text):
    icon, cls = ("check_circle", "good") if ok else ("error", "bad")
    html_block(f'<span class="badge {cls}"><span class="ms">{icon}</span>{text}</span>')


def style_fig(fig, height=340):
    fig.update_layout(
        height=height, margin=dict(l=8, r=16, t=10, b=8),
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="Inter, Arial, sans-serif", size=13, color=MUTED),
        hoverlabel=dict(bgcolor="#FFFFFF", bordercolor=NAVY, font=dict(color=INK, size=13)),
        showlegend=False, barcornerradius=4,
    )
    fig.update_xaxes(showgrid=False, linecolor=GRID, ticks="", title=None)
    fig.update_yaxes(gridcolor=GRID, zeroline=False, linecolor="rgba(0,0,0,0)", title=None)
    return fig


def chart(fig, height=340):
    st.plotly_chart(style_fig(fig, height), config={"displayModeBar": False})


# ====================================================================== pages
def page_pipeline():
    hero("Control center", "ETL Pipeline",
         "raw CSV → clean & validate → staging → star schema → views → dashboards. "
         "Run every step of the warehouse from here.")

    if warehouse_exists():
        c = q("""SELECT (SELECT COUNT(*) FROM fact_sales)   AS fact_rows,
                        (SELECT COUNT(*) FROM dim_customer) AS customers,
                        (SELECT COUNT(*) FROM dim_product)  AS products,
                        (SELECT COUNT(*) FROM dq_issue)     AS rejected,
                        (SELECT COUNT(*) FROM etl_run_log)  AS runs""").iloc[0]
        kpis([("table_rows", "Fact rows", f"{c.fact_rows:,}", "order lines in fact_sales", ""),
              ("group", "Customers", f"{c.customers:,}", "in dim_customer", ""),
              ("inventory_2", "Products", f"{c.products:,}", "in dim_product", ""),
              ("block", "Rejected rows", f"{c.rejected:,}", "kept in dq_issue", "warn"),
              ("history", "ETL runs", f"{c.runs:,}", "logged in etl_run_log", "")])
    else:
        st.warning("No warehouse yet. Build it below.")

    col1, col2, col3 = st.columns(3, gap="medium")

    with col1, card(height=420):
        html_block('<div class="step-head"><div class="step-num">1</div>'
                   '<div class="card-title">Raw source files</div></div>')
        raw_files = sorted(RAW_DIR.glob("*.csv")) if RAW_DIR.exists() else []
        if raw_files:
            st.dataframe(pd.DataFrame({
                "file": [f.name for f in raw_files],
                "KB": [round(f.stat().st_size / 1024, 1) for f in raw_files],
            }), hide_index=True, width="stretch")
        else:
            st.info("No raw files yet.")
        if st.button("Regenerate synthetic data", icon=":material/autorenew:",
                     help="Runs 01_generate_raw_data.py"):
            with st.spinner("Generating messy CSV files..."):
                res = subprocess.run([sys.executable, "01_generate_raw_data.py"], cwd=ROOT,
                                     capture_output=True, text=True)
            (st.success if res.returncode == 0 else st.error)("Done" if res.returncode == 0 else "Failed")
            st.code(res.stdout + res.stderr or "(no output)")

    with col2, card(height=420):
        html_block('<div class="step-head"><div class="step-num">2</div>'
                   '<div class="card-title">Build the warehouse</div></div>')
        card_header("", "Drops <code>warehouse.db</code> and loads the dimensions plus every "
                        "<code>raw/sales_*.csv</code> file.")
        if st.button("Build warehouse", type="primary", icon=":material/play_arrow:"):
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

        if warehouse_exists() and st.button("Export Power BI CSVs", icon=":material/download:"):
            EXPORT_DIR.mkdir(exist_ok=True)
            for v in VIEWS:
                q(f"SELECT * FROM {v}").to_csv(EXPORT_DIR / f"{v}.csv", index=False)
            st.success(f"Exported {len(VIEWS)} files to exports/")

    with col3, card(height=420):
        html_block('<div class="step-head"><div class="step-num">3</div>'
                   '<div class="card-title">Load a new sales file</div></div>')
        card_header("", "Cleaned with the same rules and loaded incrementally. "
                        "Re-loading a file replaces its orders, never duplicates them.")
        upload = st.file_uploader("Sales CSV", type="csv", label_visibility="collapsed")
        if upload is not None:
            need_warehouse()
            raw = pd.read_csv(io.BytesIO(upload.getvalue()), dtype=str)
            cols = {c.strip().lower().replace(" ", "_") for c in raw.columns}
            missing = [c for c in SALES_COLUMNS if c not in cols]
            if missing:
                st.error(f"Missing columns: {', '.join(missing)}")
            else:
                name = re.sub(r"[^A-Za-z0-9_.-]", "_", upload.name)
                if not name.lower().startswith("sales_"):
                    name = "sales_" + name
                save_to_raw = st.checkbox(f"Keep as raw/{name}", value=True,
                                          help="Included in future rebuilds")
                if st.button(f"Load {len(raw):,} rows", type="primary", icon=":material/upload:"):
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
        st.caption("Columns: " + ", ".join(SALES_COLUMNS))

    if upload is not None:
        with card():
            card_header("Preview of the uploaded file", "first 10 rows")
            st.dataframe(raw.head(10), width="stretch", hide_index=True)

    if warehouse_exists():
        with card():
            card_header("ETL run log", "one row per file load, newest first")
            st.dataframe(q("SELECT * FROM etl_run_log ORDER BY run_id DESC"), hide_index=True,
                         width="stretch")


def filters(df, key):
    """One row of slicers at the top of the page (month, country, channel, segment)."""
    months = df.drop_duplicates("month").sort_values("month")["month_name"].tolist()
    with card():
        c = st.columns(4)
        sel = {
            "month_name": c[0].multiselect("Month", months, key=f"{key}_m", placeholder="All months"),
            "country_code": c[1].multiselect("Country", sorted(df.country_code.unique()), key=f"{key}_c",
                                             placeholder="All countries"),
            "channel": c[2].multiselect("Channel", sorted(df.channel.unique()), key=f"{key}_ch",
                                        placeholder="All channels"),
            "segment": c[3].multiselect("Segment", sorted(df.segment.unique()), key=f"{key}_s",
                                        placeholder="All segments"),
        }
    for col, values in sel.items():
        if values:
            df = df[df[col].isin(values)]
    return df


def hbar(data, cat, val, fmt, hover_fmt, highlight_top=False):
    data = data.sort_values(val)
    colors = [TEAL] * len(data)
    if highlight_top and len(data):
        colors[-1] = AMBER
    fig = go.Figure(go.Bar(
        x=data[val], y=data[cat], orientation="h", marker_color=colors,
        text=[fmt(v) for v in data[val]], textposition="outside", cliponaxis=False,
        textfont=dict(color=INK, size=13),
        hovertemplate="<b>%{y}</b><br>" + hover_fmt + "<extra></extra>"))
    top = float(data[val].max()) if len(data) else 1.0
    fig.update_xaxes(visible=False, range=[0, top * 1.25])
    fig.update_yaxes(showgrid=False)
    return fig


def page_overview():
    hero("Dashboard", "Sales Overview", "Revenue, orders and discounts across the first half of 2024.")
    need_warehouse()
    full = load_mart(db_version())
    df = filters(full, "ov")
    if df.empty:
        st.warning("No data for this selection.")
        return

    revenue, gross = df.net_amount.sum(), df.gross_amount.sum()
    orders = df.order_id.nunique()
    share = revenue / full.net_amount.sum()
    kpis([("payments", "Net revenue", fmt_money(revenue), f"{share:.0%} of all revenue", ""),
          ("receipt_long", "Orders", f"{orders:,}", f"{len(df):,} order lines", ""),
          ("shopping_cart", "Avg order value", f"{revenue / orders:,.2f}", "net revenue ÷ orders", ""),
          ("sell", "Avg discount", f"{(gross - revenue) / gross:.1%}", "gross vs. net amount", "")])

    left, right = st.columns([3, 2], gap="medium")
    with left, card():
        monthly = df.groupby(["month", "month_name"], as_index=False).net_amount.sum().sort_values("month")
        last = monthly.iloc[-1]
        card_header("Net revenue by month", f"{last.month_name}: {fmt_money(last.net_amount)}")
        fig = go.Figure(go.Scatter(
            x=monthly.month_name, y=monthly.net_amount, mode="lines+markers",
            line=dict(color=TEAL, width=2.5, shape="spline", smoothing=0.6),
            marker=dict(size=9, color=TEAL, line=dict(color="#FFFFFF", width=2)),
            fill="tozeroy", fillcolor="rgba(31,122,140,0.10)",
            hovertemplate="<b>%{x}</b><br>Net revenue: %{y:,.0f}<extra></extra>"))
        fig.update_layout(hovermode="x unified")
        fig.update_yaxes(tickformat="~s")
        fig.update_xaxes(range=[-0.25, len(monthly) - 0.75])
        chart(fig)

    with right, card():
        cat = df.groupby("category", as_index=False).net_amount.sum()
        top = cat.sort_values("net_amount").iloc[-1]
        card_header(f"{top.category} drives {top.net_amount / cat.net_amount.sum():.0%} of revenue",
                    "net revenue by category")
        chart(hbar(cat, "category", "net_amount", fmt_money, "Net revenue: %{x:,.0f}", highlight_top=True))

    left, right = st.columns(2, gap="medium")
    with left, card():
        card_header("Orders by weekday", "distinct orders per day of the week")
        wd_order = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
        wd = df.groupby("weekday_name").order_id.nunique().reindex(wd_order).fillna(0).reset_index(name="orders")
        fig = go.Figure(go.Bar(x=[d[:3] for d in wd.weekday_name], y=wd.orders, marker_color=TEAL,
                               customdata=wd.weekday_name,
                               hovertemplate="<b>%{customdata}</b><br>Orders: %{y:,}<extra></extra>"))
        fig.update_layout(bargap=0.35)
        chart(fig, 300)

    with right, card():
        ch = df.groupby("channel", as_index=False).net_amount.sum()
        ch["share"] = ch.net_amount / ch.net_amount.sum()
        card_header("Revenue share by channel", "share of net revenue")
        chart(hbar(ch, "channel", "share", lambda v: f"{v:.1%}", "Share: %{x:.1%}"), 300)


def page_customers():
    hero("Dashboard", "Customers & Channels", "Who buys, where, and through which channel.")
    need_warehouse()
    df = filters(load_mart(db_version()), "cu")
    if df.empty:
        st.warning("No data for this selection.")
        return

    per_cust = df.groupby("customer_id").order_id.nunique()
    kpis([("group", "Active customers", f"{df.customer_id.nunique():,}", "with at least one order", ""),
          ("repeat", "Orders per customer", f"{per_cust.mean():.2f}", "average, Jan – Jun", ""),
          ("favorite", "Repeat customers", f"{(per_cust > 1).mean():.1%}", "ordered more than once", ""),
          ("public", "Countries", f"{df.country_code.nunique()}", "markets in this selection", "")])

    left, right = st.columns([3, 2], gap="medium")
    with left, card():
        g = df.groupby(["channel", "segment"])
        aov = (g.net_amount.sum() / g.order_id.nunique()).unstack()
        best = aov.stack().idxmax()
        card_header("Average order value: channel × segment",
                    f"highest: {best[0]} × {best[1]} ({aov.loc[best]:,.0f})")
        fig = go.Figure(go.Heatmap(
            z=aov.values, x=list(aov.columns), y=list(aov.index), colorscale=TEAL_RAMP,
            texttemplate="%{z:,.0f}", textfont=dict(size=14), xgap=3, ygap=3, showscale=False,
            hovertemplate="<b>%{y} × %{x}</b><br>Avg order value: %{z:,.2f}<extra></extra>"))
        fig.update_yaxes(showgrid=False, autorange="reversed")
        chart(fig, 320)

    with right, card():
        country = df.groupby("country_code", as_index=False).net_amount.sum()
        card_header("Net revenue by country", "all channels and segments in the selection")
        chart(hbar(country, "country_code", "net_amount", fmt_money, "Net revenue: %{x:,.0f}"), 320)

    with card():
        card_header("Top 10 customers", "by net revenue")
        top = (df.groupby(["customer_id", "customer_name", "country_code", "segment"], as_index=False)
                 .agg(orders=("order_id", "nunique"), net_revenue=("net_amount", "sum"))
                 .nlargest(10, "net_revenue"))
        st.dataframe(top, hide_index=True, width="stretch", column_config={
            "customer_id": "ID", "customer_name": "Customer", "country_code": "Country",
            "segment": "Segment", "orders": st.column_config.NumberColumn("Orders"),
            "net_revenue": st.column_config.ProgressColumn(
                "Net revenue", format="%.2f", min_value=0, max_value=float(top.net_revenue.max()))})

    with card():
        card_header("Customer lookup", "see every order line of one customer")
        cid = st.selectbox("Customer", sorted(df.customer_id.unique()), index=None,
                           placeholder="Pick a customer ID", label_visibility="collapsed")
        if cid:
            orders = df[df.customer_id == cid].sort_values("order_date", ascending=False)
            st.dataframe(orders[["order_date", "order_id", "line_no", "product_name", "category", "channel",
                                 "quantity", "unit_price", "discount_pct", "net_amount"]],
                         hide_index=True, width="stretch",
                         column_config={"order_date": st.column_config.DateColumn("Date")})


def page_quality():
    hero("Trust", "Data Quality", "Every row read is either loaded or rejected with a reason. Here is the proof.")
    need_warehouse()
    runs = q("SELECT * FROM etl_run_log WHERE source_file LIKE 'sales_%' ORDER BY run_id")
    if runs.empty:
        st.info("No sales files loaded yet.")
        return
    with card():
        files = st.multiselect("Source file", runs.source_file.unique().tolist(), placeholder="All files")
    if files:
        runs = runs[runs.source_file.isin(files)]
    ids = ",".join(str(i) for i in runs.run_id)

    read, loaded, rejected = runs.rows_read.sum(), runs.rows_loaded.sum(), runs.rows_rejected.sum()
    kpis([("download", "Rows read", f"{read:,}", f"{len(runs)} file loads", ""),
          ("check_circle", "Rows loaded", f"{loaded:,}", "into fact_sales", "good"),
          ("block", "Rows rejected", f"{rejected:,}", "kept in dq_issue", "warn"),
          ("percent", "Rejection rate", f"{rejected / read:.1%}" if read else "-", "rejected ÷ read", "warn")])

    left, right = st.columns([3, 2], gap="medium")
    rules = q(f"SELECT rule, COUNT(*) AS n FROM dq_issue WHERE run_id IN ({ids}) GROUP BY rule")
    with left, card():
        top = rules.sort_values("n").iloc[-1] if len(rules) else None
        card_header("Rejected rows by rule",
                    f"most common: {top.rule} ({top.n:,} rows)" if top is not None else "no rejects")
        chart(hbar(rules, "rule", "n", lambda v: f"{v:,}", "Rows: %{x:,}", highlight_top=True), 360)

    with right, card():
        card_header("Reconciliation by file", "rows read = rows loaded + rows rejected")
        rec = runs[["source_file", "rows_read", "rows_loaded", "rows_rejected"]].copy()
        rec["gap"] = rec.rows_read - rec.rows_loaded - rec.rows_rejected
        st.dataframe(rec, hide_index=True, width="stretch", column_config={
            "source_file": "File", "rows_read": "Read", "rows_loaded": "Loaded",
            "rows_rejected": "Rejected", "gap": "Gap"})
        if (rec.gap != 0).any():
            badge(False, "Some rows are neither loaded nor rejected")
        else:
            badge(True, "Every row is accounted for")

    with card():
        card_header("Rejected rows", "the original row is kept as JSON, with the rule it broke")
        c1, c2 = st.columns([1, 3])
        rule = c1.selectbox("Rule", ["(all)"] + rules.sort_values("n", ascending=False).rule.tolist())
        where = f"i.run_id IN ({ids})" + ("" if rule == "(all)" else f" AND i.rule = '{rule}'")
        issues = q(f"""SELECT r.source_file, i.source_row, i.rule, i.raw_payload
                       FROM dq_issue i JOIN etl_run_log r ON r.run_id = i.run_id
                       WHERE {where} ORDER BY r.run_id, i.source_row""")
        c2.markdown(f"<div style='padding-top:2.1rem;color:{MUTED}'>{len(issues):,} rows</div>",
                    unsafe_allow_html=True)
        st.dataframe(issues, hide_index=True, width="stretch", column_config={
            "source_file": "File", "source_row": "Row", "rule": "Rule", "raw_payload": "Original row"})
        st.download_button("Download rejected rows", issues.to_csv(index=False), "rejected_rows.csv",
                           icon=":material/download:")


def page_sql():
    hero("Analysis", "SQL Explorer",
         "Run the 8 analysis queries, or write your own. The database is opened read-only.")
    need_warehouse()
    queries = named_queries()
    with card():
        choice = st.selectbox("Analysis query", ["(write my own)"] + list(queries),
                              format_func=lambda n: n.replace("_", " ").capitalize() if n[0] != "(" else n)
        default = "SELECT * FROM vw_monthly_kpi" if choice == "(write my own)" else queries[choice]
        sql = st.text_area("SQL", default, height=220, key=f"sql_{choice}")
        run = st.button("Run query", type="primary", icon=":material/play_arrow:")
    if run or choice != "(write my own)":
        with card():
            try:
                with closing(read_only_conn()) as conn:
                    res = pd.read_sql_query(sql, conn)
                card_header("Result", f"{len(res):,} rows")
                st.dataframe(res, hide_index=True, width="stretch")
                st.download_button("Download result", res.to_csv(index=False), "query_result.csv",
                                   icon=":material/download:")
            except Exception as exc:  # noqa
                st.error(str(exc))

    with st.expander("Schema: tables and views"):
        schema = q("SELECT type, name, sql FROM sqlite_master WHERE type IN ('table','view') "
                   "AND name NOT LIKE 'sqlite_%' ORDER BY type, name")
        for _, r in schema.iterrows():
            st.markdown(f"**{r['name']}** ({r['type']})")
            st.code(r["sql"], language="sql")


def page_data():
    hero("Data", "Data & Export", "Browse every table and view of the warehouse and download it as CSV.")
    need_warehouse()
    with card():
        c1, c2 = st.columns([2, 3])
        name = c1.selectbox("Table or view", VIEWS + TABLES)
        limit = c2.slider("Rows to show", 100, 5000, 500, step=100)
    total = q(f"SELECT COUNT(*) AS n FROM {name}").n[0]
    df = q(f"SELECT * FROM {name} LIMIT {limit}")
    with card():
        card_header(name, f"showing {len(df):,} of {total:,} rows")
        st.dataframe(df, hide_index=True, width="stretch")
        st.download_button(f"Download full {name}.csv", q(f"SELECT * FROM {name}").to_csv(index=False),
                           f"{name}.csv", icon=":material/download:")


# ====================================================================== navigation
PAGES = {
    ":material/account_tree: Pipeline": page_pipeline,
    ":material/insights: Sales Overview": page_overview,
    ":material/groups: Customers & Channels": page_customers,
    ":material/verified: Data Quality": page_quality,
    ":material/terminal: SQL Explorer": page_sql,
    ":material/table_view: Data & Export": page_data,
}

ensure_warehouse()

with st.sidebar:
    html_block('<div class="brand"><div class="brand-logo">DW</div><div>'
               '<div class="brand-name">Retail Sales DWH</div>'
               '<div class="brand-tag">ETL · Star schema · BI</div></div></div>'
               '<div class="nav-label">Navigate</div>')
    page = st.radio("Go to", list(PAGES), label_visibility="collapsed")
    if warehouse_exists():
        n = q("SELECT COUNT(*) AS n FROM fact_sales").n[0]
        html_block(f'<div class="side-status"><span class="dot" style="background:#3DD68C"></span>'
                   f'<b>Warehouse ready</b><br><span style="opacity:.75">{n:,} fact rows · '
                   f'{DB_PATH.stat().st_size / 1e6:.1f} MB</span></div>')
    else:
        html_block('<div class="side-status"><span class="dot" style="background:#F4A259"></span>'
                   '<b>No warehouse yet</b></div>')
    html_block('<div class="side-foot">All data is synthetic.<br>'
               'Python · pandas · SQL · Streamlit</div>')

PAGES[page]()
html_block(f'<div class="app-foot">Retail Sales Data Warehouse · {html.escape(DB_PATH.name)}</div>')
