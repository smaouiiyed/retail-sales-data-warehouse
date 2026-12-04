"""Pure pandas transformations (no database access, so they are easy to unit-test)."""
import json
import numpy as np
import pandas as pd

COUNTRY_MAP = {
    "de": "DE", "deutschland": "DE", "germany": "DE",
    "at": "AT", "österreich": "AT", "austria": "AT",
    "ch": "CH", "schweiz": "CH", "switzerland": "CH",
    "fr": "FR", "frankreich": "FR", "france": "FR",
    "nl": "NL", "niederlande": "NL", "netherlands": "NL",
}


def normalize_columns(df):
    df = df.copy()
    df.columns = [c.strip().lower().replace(" ", "_") for c in df.columns]
    return df


def parse_dates(s):
    """Accepts ISO (2024-03-05) and German (05.03.2024) dates; anything else becomes NaT."""
    s = s.astype("string").str.strip()
    iso = pd.to_datetime(s, format="%Y-%m-%d", errors="coerce")
    de = pd.to_datetime(s, format="%d.%m.%Y", errors="coerce")
    return iso.fillna(de)


def parse_decimal(s):
    """'12,99' and '12.99' -> 12.99"""
    s = s.astype("string").str.strip().str.replace(",", ".", regex=False)
    return pd.to_numeric(s, errors="coerce")


def clean_country(s):
    key = s.astype("string").str.strip().str.lower()
    return key.map(COUNTRY_MAP).fillna("UNKNOWN")


def _blank_to_na(s):
    s = s.astype("string").str.strip()
    return s.mask(s == "", pd.NA)


# ------------------------------------------------------------------ dimensions
def clean_customers(raw):
    df = normalize_columns(raw)
    df["customer_id"] = _blank_to_na(df["customer_id"])
    df = df.dropna(subset=["customer_id"])
    df["customer_name"] = _blank_to_na(df["customer_name"])
    df["email"] = _blank_to_na(df["email"]).str.lower()
    df["country_code"] = clean_country(df["country"])
    df["segment"] = _blank_to_na(df["segment"])
    df["signup_date"] = parse_dates(df["signup_date"]).dt.strftime("%Y-%m-%d")
    df = df.drop_duplicates(subset="customer_id", keep="last")  # last record = current version
    return df[["customer_id", "customer_name", "email", "country_code", "segment", "signup_date"]]


def clean_products(raw):
    df = normalize_columns(raw)
    df["product_id"] = _blank_to_na(df["product_id"])
    df = df.dropna(subset=["product_id"])
    df["list_price"] = parse_decimal(df["list_price"])
    df = df.drop_duplicates(subset="product_id", keep="last")
    return df[["product_id", "product_name", "category", "list_price"]]


def build_dim_date(start="2022-01-01", end="2026-12-31"):
    d = pd.DataFrame({"full": pd.date_range(start, end, freq="D")})
    out = pd.DataFrame({
        "date_key": d.full.dt.strftime("%Y%m%d").astype(int),
        "full_date": d.full.dt.strftime("%Y-%m-%d"),
        "year": d.full.dt.year, "quarter": d.full.dt.quarter, "month": d.full.dt.month,
        "month_name": d.full.dt.strftime("%B"), "week": d.full.dt.isocalendar().week.astype(int),
        "weekday": d.full.dt.day_of_week + 1, "weekday_name": d.full.dt.strftime("%A"),
        "is_weekend": (d.full.dt.day_of_week >= 5).astype(int),
    })
    return out


# ------------------------------------------------------------------ sales
def clean_sales(raw, valid_products, valid_customers, today=None):
    """Returns (clean_df, rejects_df). Each rejected row gets exactly ONE rule (the first it violates)."""
    today = today or pd.Timestamp.today().normalize()
    df = normalize_columns(raw)
    df["_row"] = np.arange(len(df)) + 2  # line number in the source file (header = line 1)

    for c in ["order_id", "customer_id", "product_id"]:
        df[c] = _blank_to_na(df[c])
    df["channel"] = df["channel"].astype("string").str.strip().str.title()
    df["order_date"] = parse_dates(df["order_date"])
    df["unit_price"] = parse_decimal(df["unit_price"])
    df["quantity"] = pd.to_numeric(df["quantity"], errors="coerce")
    df["discount_pct"] = pd.to_numeric(df["discount_pct"], errors="coerce").fillna(0)
    df["line_no"] = pd.to_numeric(df["line_no"], errors="coerce")

    rules = [  # order matters: first match wins
        ("duplicate_line", df.duplicated(subset=["order_id", "line_no"], keep="first")),
        ("missing_customer_id", df["customer_id"].isna()),
        ("unknown_customer", ~df["customer_id"].isin(valid_customers)),
        ("invalid_date", df["order_date"].isna()),
        ("future_date", df["order_date"] > today),
        ("invalid_quantity", df["quantity"].isna() | (df["quantity"] <= 0)),
        ("invalid_price", df["unit_price"].isna() | (df["unit_price"] < 0)),
        ("unknown_product", ~df["product_id"].isin(valid_products)),
    ]
    reason = pd.Series([None] * len(df), index=df.index, dtype="object")
    for name, mask in rules:
        reason[reason.isna() & mask.fillna(False).astype(bool)] = name

    rej_idx = reason[reason.notna()].index
    rejects = pd.DataFrame({
        "source_row": df.loc[rej_idx, "_row"].values,
        "rule": reason.loc[rej_idx].values,
        "raw_payload": [json.dumps(raw.loc[i].astype(str).to_dict(), ensure_ascii=False) for i in rej_idx],
    })

    ok = df[reason.isna()].copy()
    ok["quantity"] = ok["quantity"].astype(int)
    ok["line_no"] = ok["line_no"].astype(int)
    ok["gross_amount"] = (ok["quantity"] * ok["unit_price"]).round(2)
    ok["net_amount"] = (ok["gross_amount"] * (1 - ok["discount_pct"] / 100)).round(2)
    ok["date_key"] = ok["order_date"].dt.strftime("%Y%m%d").astype(int)
    cols = ["order_id", "line_no", "date_key", "customer_id", "product_id", "channel", "quantity",
            "unit_price", "discount_pct", "gross_amount", "net_amount"]
    return ok[cols].astype(object).reset_index(drop=True).infer_objects(), rejects
