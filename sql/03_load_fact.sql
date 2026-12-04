-- Executed as ONE transaction: makes the load idempotent (re-running a file replaces its orders, never duplicates them)
DELETE FROM fact_sales WHERE order_id IN (SELECT DISTINCT order_id FROM stg_sales);

INSERT INTO fact_sales (order_id, line_no, date_key, customer_key, product_key, channel,
                        quantity, unit_price, discount_pct, gross_amount, net_amount, run_id)
SELECT s.order_id, s.line_no, s.date_key, c.customer_key, p.product_key, s.channel,
       s.quantity, s.unit_price, s.discount_pct, s.gross_amount, s.net_amount, s.run_id
FROM stg_sales s
JOIN dim_customer c ON c.customer_id = s.customer_id
JOIN dim_product  p ON p.product_id  = s.product_id;
