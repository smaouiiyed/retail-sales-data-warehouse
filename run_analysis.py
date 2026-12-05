"""Runs the analysis queries, prints results and exports Power BI-ready CSV marts to ./exports."""
import os, re, sys
from etl.db import connect

url = sys.argv[1] if len(sys.argv) > 1 else "sqlite:///warehouse.db"
db = connect(url)
os.makedirs("exports", exist_ok=True)

blocks = re.split(r"-- name: (\w+)\n", open("sql/04_analysis_queries.sql", encoding="utf-8").read())[1:]
for name, body in zip(blocks[::2], blocks[1::2]):
    df = db.read(body.strip().rstrip(";"))
    print(f"\n=== {name} ===\n{df.head(15).to_string(index=False)}")

# Power BI data sources (connect Power BI to these CSVs, or directly to the views in the database)
for view in ["vw_sales_mart", "vw_monthly_kpi", "vw_customer_summary", "vw_dq_summary"]:
    db.read(f"SELECT * FROM {view}").to_csv(f"exports/{view}.csv", index=False)
print("\nExported:", sorted(os.listdir("exports")))
