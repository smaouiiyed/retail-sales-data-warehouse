-- Star schema for the retail data warehouse (SQLite syntax; AUTOINCREMENT -> IDENTITY / SERIAL on SQL Server / PostgreSQL)

-- ---------- operational tables ----------
CREATE TABLE IF NOT EXISTS etl_run_log (
    run_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    source_file   TEXT NOT NULL,
    started_at    TEXT,
    finished_at   TEXT,
    rows_read     INTEGER,
    rows_loaded   INTEGER,
    rows_rejected INTEGER,
    status        TEXT,
    message       TEXT
);

CREATE TABLE IF NOT EXISTS dq_issue (
    issue_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id      INTEGER NOT NULL,
    source_row  INTEGER,
    rule        TEXT NOT NULL,
    raw_payload TEXT
);

-- ---------- staging ----------
CREATE TABLE IF NOT EXISTS stg_sales (
    order_id TEXT, line_no INTEGER, date_key INTEGER, customer_id TEXT, product_id TEXT,
    channel TEXT, quantity INTEGER, unit_price REAL, discount_pct REAL,
    gross_amount REAL, net_amount REAL, run_id INTEGER
);

-- ---------- dimensions ----------
CREATE TABLE IF NOT EXISTS dim_date (
    date_key     INTEGER PRIMARY KEY,   -- yyyymmdd
    full_date    TEXT NOT NULL,
    year         INTEGER, quarter INTEGER, month INTEGER, month_name TEXT,
    week         INTEGER, weekday INTEGER, weekday_name TEXT, is_weekend INTEGER
);

CREATE TABLE IF NOT EXISTS dim_customer (
    customer_key INTEGER PRIMARY KEY AUTOINCREMENT,   -- surrogate key
    customer_id  TEXT NOT NULL UNIQUE,                -- business key
    customer_name TEXT, email TEXT, country_code TEXT, segment TEXT, signup_date TEXT
);

CREATE TABLE IF NOT EXISTS dim_product (
    product_key  INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id   TEXT NOT NULL UNIQUE,
    product_name TEXT, category TEXT, list_price REAL
);

-- ---------- fact (grain: one order line) ----------
CREATE TABLE IF NOT EXISTS fact_sales (
    order_id     TEXT NOT NULL,
    line_no      INTEGER NOT NULL,
    date_key     INTEGER NOT NULL REFERENCES dim_date(date_key),
    customer_key INTEGER NOT NULL REFERENCES dim_customer(customer_key),
    product_key  INTEGER NOT NULL REFERENCES dim_product(product_key),
    channel      TEXT,
    quantity     INTEGER,
    unit_price   REAL,
    discount_pct REAL,
    gross_amount REAL,
    net_amount   REAL,
    run_id       INTEGER,
    PRIMARY KEY (order_id, line_no)
);

CREATE INDEX IF NOT EXISTS ix_fact_date     ON fact_sales(date_key);
CREATE INDEX IF NOT EXISTS ix_fact_customer ON fact_sales(customer_key);
CREATE INDEX IF NOT EXISTS ix_fact_product  ON fact_sales(product_key);
