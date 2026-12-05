-- Reporting layer: Power BI connects to these views, not to the raw tables.

-- One wide, denormalised table = easiest source for Power BI
CREATE VIEW IF NOT EXISTS vw_sales_mart AS
SELECT f.order_id, f.line_no,
       d.full_date AS order_date, d.year, d.quarter, d.month, d.month_name, d.weekday_name, d.is_weekend,
       c.customer_id, c.customer_name, c.country_code, c.segment,
       p.product_id, p.product_name, p.category,
       f.channel, f.quantity, f.unit_price, f.discount_pct, f.gross_amount, f.net_amount
FROM fact_sales f
JOIN dim_date d     ON d.date_key = f.date_key
JOIN dim_customer c ON c.customer_key = f.customer_key
JOIN dim_product p  ON p.product_key = f.product_key;

CREATE VIEW IF NOT EXISTS vw_monthly_kpi AS
SELECT d.year, d.month, d.year * 100 + d.month AS year_month,
       COUNT(DISTINCT f.order_id)    AS orders,
       COUNT(DISTINCT f.customer_key) AS active_customers,
       ROUND(SUM(f.net_amount), 2)   AS net_revenue,
       ROUND(SUM(f.net_amount) / COUNT(DISTINCT f.order_id), 2) AS avg_order_value
FROM fact_sales f JOIN dim_date d ON d.date_key = f.date_key
GROUP BY d.year, d.month;

CREATE VIEW IF NOT EXISTS vw_customer_summary AS
SELECT c.customer_id, c.country_code, c.segment,
       COUNT(DISTINCT f.order_id) AS orders,
       ROUND(SUM(f.net_amount), 2) AS lifetime_revenue,
       MIN(d.full_date) AS first_order, MAX(d.full_date) AS last_order
FROM dim_customer c
LEFT JOIN fact_sales f ON f.customer_key = c.customer_key
LEFT JOIN dim_date d   ON d.date_key = f.date_key
GROUP BY c.customer_id, c.country_code, c.segment;

-- Data-quality overview per load
CREATE VIEW IF NOT EXISTS vw_dq_summary AS
SELECT r.run_id, r.source_file, r.rows_read, r.rows_loaded, r.rows_rejected, r.status,
       i.rule, COUNT(i.issue_id) AS issues
FROM etl_run_log r LEFT JOIN dq_issue i ON i.run_id = r.run_id
GROUP BY r.run_id, r.source_file, r.rows_read, r.rows_loaded, r.rows_rejected, r.status, i.rule;
