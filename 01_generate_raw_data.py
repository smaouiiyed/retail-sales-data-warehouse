"""Step 1: create deliberately messy raw files, like exports from client systems.
Output (./raw): customers.csv, products.csv, sales_2024_q1.csv, sales_2024_q2.csv
Problems injected: mixed date formats, comma decimals, duplicates, missing IDs, negative quantities,
unknown products/customers, future dates, invalid dates, inconsistent spellings.
"""
import os
import numpy as np
import pandas as pd

rng = np.random.default_rng(7)
os.makedirs("raw", exist_ok=True)
N_C, N_P = 1500, 120

# ---------------- customers ----------------
variants = {
    "DE": ["DE", "Deutschland", "Germany", "germany "], "AT": ["AT", "Österreich", "Austria"],
    "CH": ["CH", "Schweiz", "Switzerland"], "FR": ["FR", "Frankreich", "France"],
    "NL": ["NL", "Niederlande", "Netherlands"],
}
codes = list(variants)
rows = []
for i in range(1, N_C + 1):
    code = rng.choice(codes, p=[.6, .1, .1, .1, .1])
    signup = pd.Timestamp("2022-01-01") + pd.Timedelta(days=int(rng.integers(0, 900)))
    fmt = rng.choice(["%Y-%m-%d", "%d.%m.%Y"])
    email = f"Customer{i}@Example.com" if rng.random() > 0.03 else None
    rows.append((f"C{i:05d}", f"Customer {i}", email, str(rng.choice(variants[code])),
                 signup.strftime(fmt), str(rng.choice(["Consumer", "Corporate", "Small Business"], p=[.6, .2, .2]))))
cust = pd.DataFrame(rows, columns=["Customer_ID", "Customer_Name", "Email", "Country", "Signup_Date", "Segment"])
# changed records: same customer appears twice, the later row is the current one
dups = cust.sample(15, random_state=1).copy()
dups["Segment"] = "Corporate"
cust = pd.concat([cust, dups], ignore_index=True)
cust.to_csv("raw/customers.csv", index=False)

# ---------------- products ----------------
cats = {"Electronics": (30, 400), "Furniture": (40, 600), "Office Supplies": (2, 60),
        "Clothing": (10, 120), "Sports": (10, 200)}
rows = []
for i in range(1, N_P + 1):
    cat = list(cats)[(i - 1) % len(cats)]
    price = round(rng.uniform(*cats[cat]), 2)
    rows.append((f"P{i:04d}", f"{cat} item {i}", cat, f"{price:.2f}".replace(".", ",")))
prod = pd.DataFrame(rows, columns=["Product_ID", "Product_Name", "Category", "List_Price"])
prod.to_csv("raw/products.csv", index=False)
prices = {r[0]: float(r[3].replace(",", ".")) for r in rows}


# ---------------- sales ----------------
def make_sales(start, end, n_orders, offset, path):
    days = (end - start).days
    out = []
    for k in range(n_orders):
        oid = f"O{offset + k:07d}"
        d = start + pd.Timedelta(days=int(rng.integers(0, days + 1)))
        cid = f"C{rng.integers(1, N_C + 1):05d}"
        ch = str(rng.choice(["Online", "Store", "Partner"], p=[.55, .35, .1]))
        for line in range(1, int(rng.integers(1, 5)) + 1):
            pid = f"P{rng.integers(1, N_P + 1):04d}"
            price = prices[pid] * rng.uniform(0.95, 1.05)
            out.append([oid, line, d, cid, pid, int(rng.integers(1, 6)), round(price, 2),
                        float(rng.choice([0, 0, 0, 5, 10, 15, 20])), ch])
    df = pd.DataFrame(out, columns=["Order_ID", "Line_No", "Order_Date", "Customer_ID", "Product_ID",
                                    "Quantity", "Unit_Price", "Discount_Pct", "Channel"])
    n = len(df)
    # messy formatting
    df["Order_Date"] = [d.strftime("%Y-%m-%d") if rng.random() < .7 else d.strftime("%d.%m.%Y") for d in df["Order_Date"]]
    df["Unit_Price"] = [f"{p:.2f}".replace(".", ",") if rng.random() < .4 else f"{p:.2f}" for p in df["Unit_Price"]]
    df["Channel"] = [rng.choice([c, c.lower(), c.upper(), c + " "]) for c in df["Channel"]]
    df.loc[df.sample(frac=.03, random_state=2).index, "Discount_Pct"] = np.nan
    # injected errors
    df.loc[df.sample(frac=.010, random_state=3).index, "Customer_ID"] = None
    df.loc[df.sample(frac=.005, random_state=4).index, "Quantity"] = -1
    df.loc[df.sample(frac=.003, random_state=5).index, "Quantity"] = 0
    df.loc[df.sample(frac=.010, random_state=6).index, "Product_ID"] = "P9999"
    df.loc[df.sample(frac=.005, random_state=7).index, "Customer_ID"] = "C99999"
    df.loc[df.sample(frac=.003, random_state=8).index, "Order_Date"] = "2030-01-15"
    df.loc[df.sample(frac=.003, random_state=9).index, "Order_Date"] = "31.02.2024"
    df = pd.concat([df, df.sample(frac=.02, random_state=10)], ignore_index=True)  # duplicate lines
    df = df.sample(frac=1, random_state=11).reset_index(drop=True)
    df.to_csv(path, index=False)
    print(f"{path}: {len(df)} rows")


make_sales(pd.Timestamp("2024-01-01"), pd.Timestamp("2024-03-31"), 6000, 1, "raw/sales_2024_q1.csv")
make_sales(pd.Timestamp("2024-04-01"), pd.Timestamp("2024-06-30"), 6500, 100001, "raw/sales_2024_q2.csv")
print(f"customers: {len(cust)} rows, products: {len(prod)} rows")
