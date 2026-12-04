-- name: data_quality_by_rule
SELECT source_file, rule, issues, ROUND(100.0 * issues / rows_read, 2) AS pct_of_rows
FROM vw_dq_summary
WHERE rule IS NOT NULL
ORDER BY source_file, issues DESC;

-- name: monthly_revenue_with_growth_and_ytd
-- MoM growth and cumulative revenue (window functions)
SELECT year_month, orders, net_revenue,
       ROUND(100.0 * (net_revenue - LAG(net_revenue) OVER (ORDER BY year_month))
             / LAG(net_revenue) OVER (ORDER BY year_month), 1) AS mom_growth_pct,
       ROUND(SUM(net_revenue) OVER (PARTITION BY year ORDER BY month), 2) AS ytd_revenue
FROM vw_monthly_kpi
ORDER BY year_month;

-- name: category_performance
SELECT category,
       ROUND(SUM(net_amount), 2) AS net_revenue,
       ROUND(100.0 * SUM(net_amount) / SUM(SUM(net_amount)) OVER (), 1) AS revenue_share_pct,
       ROUND(100.0 * (SUM(gross_amount) - SUM(net_amount)) / SUM(gross_amount), 1) AS avg_discount_pct
FROM vw_sales_mart
GROUP BY category
ORDER BY net_revenue DESC;

-- name: top3_customers_per_country
WITH cust AS (
    SELECT country_code, customer_id, ROUND(SUM(net_amount), 2) AS revenue
    FROM vw_sales_mart GROUP BY country_code, customer_id
),
ranked AS (
    SELECT *, ROW_NUMBER() OVER (PARTITION BY country_code ORDER BY revenue DESC) AS rn FROM cust
)
SELECT country_code, customer_id, revenue, rn AS rank FROM ranked WHERE rn <= 3 ORDER BY country_code, rn;

-- name: channel_and_segment_matrix
SELECT channel, segment,
       COUNT(DISTINCT order_id) AS orders,
       ROUND(SUM(net_amount) / COUNT(DISTINCT order_id), 2) AS avg_order_value
FROM vw_sales_mart
GROUP BY channel, segment
ORDER BY channel, segment;

-- name: repeat_customer_rate
WITH per_customer AS (
    SELECT customer_id, COUNT(DISTINCT order_id) AS orders FROM vw_sales_mart GROUP BY customer_id
)
SELECT COUNT(*) AS customers,
       SUM(CASE WHEN orders > 1 THEN 1 ELSE 0 END) AS repeat_customers,
       ROUND(100.0 * SUM(CASE WHEN orders > 1 THEN 1 ELSE 0 END) / COUNT(*), 1) AS repeat_rate_pct,
       ROUND(AVG(orders), 2) AS avg_orders_per_customer
FROM per_customer;

-- name: weekday_pattern
SELECT weekday_name, COUNT(DISTINCT order_id) AS orders, ROUND(SUM(net_amount), 2) AS net_revenue
FROM vw_sales_mart
GROUP BY weekday_name
ORDER BY orders DESC;

-- name: warehouse_reconciliation
-- Check: every cleaned source row is either in the fact table or in the reject log
SELECT r.source_file, r.rows_read, r.rows_loaded, r.rows_rejected,
       r.rows_read - r.rows_loaded - r.rows_rejected AS unexplained_rows
FROM etl_run_log r WHERE r.source_file LIKE 'sales_%'
ORDER BY r.run_id;
