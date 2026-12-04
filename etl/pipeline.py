"""ETL pipeline: raw CSV -> cleaned data -> staging -> star schema.

Usage (from project root):
    python -m etl.pipeline                       # loads dimensions + all raw/sales_*.csv
    python -m etl.pipeline --db sqlite:///warehouse.db --files raw/sales_2024_q1.csv
"""
import argparse
import glob
import logging
import os
from datetime import datetime

import pandas as pd

from etl import transform as T
from etl.db import connect

SQL_DIR = os.path.join(os.path.dirname(__file__), "..", "sql")
log = logging.getLogger("etl")


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


# ------------------------------------------------------------------ helpers
def init_warehouse(db):
    db.run_script(os.path.join(SQL_DIR, "01_schema.sql"))
    db.run_script(os.path.join(SQL_DIR, "02_views.sql"))
    if db.scalar("SELECT COUNT(*) FROM dim_date") == 0:
        db.write(T.build_dim_date(), "dim_date")
        log.info("dim_date populated")


def start_run(db, source_file):
    db.execute("INSERT INTO etl_run_log (source_file, started_at, status) VALUES (:f, :t, 'RUNNING')",
               {"f": os.path.basename(source_file), "t": now()})
    return db.scalar("SELECT MAX(run_id) FROM etl_run_log")


def finish_run(db, run_id, rows_read, rows_loaded, rows_rejected, status, message=""):
    db.execute("""UPDATE etl_run_log SET finished_at=:t, rows_read=:rr, rows_loaded=:rl,
                  rows_rejected=:rj, status=:s, message=:m WHERE run_id=:id""",
               {"t": now(), "rr": rows_read, "rl": rows_loaded, "rj": rows_rejected,
                "s": status, "m": message, "id": run_id})


def upsert_dim(db, df, table, key, cols):
    """Insert new business keys, update changed attributes of existing ones (SCD type 1)."""
    existing = set(db.read(f"SELECT {key} FROM {table}")[key])
    new = df[~df[key].isin(existing)]
    upd = df[df[key].isin(existing)]
    if len(new):
        db.write(new[[key] + cols], table)
    sets = ", ".join(f"{c} = :{c}" for c in cols)
    db.executemany(f"UPDATE {table} SET {sets} WHERE {key} = :{key}", upd.to_dict("records"))
    return len(new), len(upd)


# ------------------------------------------------------------------ jobs
def load_dimension(db, path, cleaner, table, key, cols):
    run_id = start_run(db, path)
    try:
        raw = pd.read_csv(path, dtype=str)
        df = cleaner(raw)
        n_new, n_upd = upsert_dim(db, df, table, key, cols)
        finish_run(db, run_id, len(raw), n_new + n_upd, len(raw) - len(df), "SUCCESS",
                   f"{n_new} inserted, {n_upd} updated")
        log.info("%s: %d new, %d updated", table, n_new, n_upd)
    except Exception as exc:  # noqa
        finish_run(db, run_id, 0, 0, 0, "FAILED", str(exc))
        raise


def load_sales(db, path):
    run_id = start_run(db, path)
    try:
        raw = pd.read_csv(path, dtype=str)
        products = set(db.read("SELECT product_id FROM dim_product")["product_id"])
        customers = set(db.read("SELECT customer_id FROM dim_customer")["customer_id"])

        clean, rejects = T.clean_sales(raw, products, customers)
        clean["run_id"] = run_id
        rejects["run_id"] = run_id

        db.execute("DELETE FROM stg_sales")
        db.write(clean, "stg_sales")
        if len(rejects):
            db.write(rejects[["run_id", "source_row", "rule", "raw_payload"]], "dq_issue")

        db.run_script(os.path.join(SQL_DIR, "03_load_fact.sql"))  # one transaction

        loaded = db.scalar("SELECT COUNT(*) FROM fact_sales WHERE run_id = :r", {"r": run_id})
        # reconciliation: everything staged must have reached the fact table
        status = "SUCCESS" if loaded == len(clean) else "WARNING"
        finish_run(db, run_id, len(raw), loaded, len(rejects), status,
                   f"staged={len(clean)}, loaded={loaded}")
        log.info("%s: read=%d loaded=%d rejected=%d [%s]", os.path.basename(path), len(raw),
                 loaded, len(rejects), status)
    except Exception as exc:  # noqa
        finish_run(db, run_id, 0, 0, 0, "FAILED", str(exc))
        raise


def run(db_url="sqlite:///warehouse.db", sales_files=None, raw_dir="raw"):
    db = connect(db_url)
    log.info("database backend: %s", db.backend)
    init_warehouse(db)
    load_dimension(db, f"{raw_dir}/customers.csv", T.clean_customers, "dim_customer", "customer_id",
                   ["customer_name", "email", "country_code", "segment", "signup_date"])
    load_dimension(db, f"{raw_dir}/products.csv", T.clean_products, "dim_product", "product_id",
                   ["product_name", "category", "list_price"])
    for f in sales_files or sorted(glob.glob(f"{raw_dir}/sales_*.csv")):
        load_sales(db, f)
    return db


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="sqlite:///warehouse.db")
    ap.add_argument("--files", nargs="*", help="sales files (default: raw/sales_*.csv)")
    args = ap.parse_args()
    run(args.db, args.files)
