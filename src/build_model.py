"""Raw Olist CSVs -> star schema for Power BI (data/model/*.csv).

    fact_order_items  grain: one row per item in an order          -> revenue by product / category / seller
    fact_orders       grain: one row per order (every status)       -> delivery, reviews, payments, cancellations
    dim_customer      grain: one row per real person (customer_unique_id)
    dim_product, dim_seller, dim_date

Olist gives every ORDER a new customer_id. The person behind it is customer_unique_id,
so all customer-level metrics (repeat purchases, recency, spend) are keyed on that.
All money is in Brazilian reais (BRL).
"""
from __future__ import annotations

import os
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
RAW = Path(os.environ.get("OLIST_RAW", ROOT / "data" / "raw"))
OUT = ROOT / "data" / "model"

# delivery date vs the date promised at checkout (negative = early)
DELAY_BINS = [-10_000, -15, -8, -1, 0, 3, 7, 14, 10_000]
DELAY_LABELS = ["15+ days early", "8-14 early", "1-7 early", "on the day", "1-3 late", "4-7 late", "8-14 late", "15+ late"]

# two categories are missing from Olist's own translation table
EXTRA_TRANSLATIONS = {
    "pc_gamer": "pc_gamer",
    "portateis_cozinha_e_preparadores_de_alimentos": "portable_kitchen_food_preparers",
}


def read(name: str, **kw) -> pd.DataFrame:
    return pd.read_csv(RAW / f"{name}.csv", **kw)


def load_raw() -> dict[str, pd.DataFrame]:
    ts = ["order_purchase_timestamp", "order_approved_at", "order_delivered_carrier_date",
          "order_delivered_customer_date", "order_estimated_delivery_date"]
    return {
        "orders": read("olist_orders_dataset", parse_dates=ts),
        "items": read("olist_order_items_dataset", parse_dates=["shipping_limit_date"]),
        "payments": read("olist_order_payments_dataset"),
        "reviews": read("olist_order_reviews_dataset", parse_dates=["review_creation_date", "review_answer_timestamp"]),
        "customers": read("olist_customers_dataset", dtype={"customer_zip_code_prefix": str}),
        "products": read("olist_products_dataset"),
        "sellers": read("olist_sellers_dataset", dtype={"seller_zip_code_prefix": str}),
        "translation": read("product_category_name_translation"),
    }


def dim_product(products: pd.DataFrame, translation: pd.DataFrame) -> pd.DataFrame:
    names = dict(zip(translation.product_category_name, translation.product_category_name_english))
    names.update(EXTRA_TRANSLATIONS)
    cat = products.product_category_name.map(names).fillna("unknown")
    return pd.DataFrame({
        "product_id": products.product_id,
        "category": cat.str.replace("_", " ").str.strip(),
        "weight_g": products.product_weight_g,
        "photos": products.product_photos_qty,
    })


def dim_seller(sellers: pd.DataFrame) -> pd.DataFrame:
    return sellers.rename(columns={"seller_zip_code_prefix": "seller_zip", "seller_city": "seller_city",
                                   "seller_state": "seller_state"})


def latest_review(reviews: pd.DataFrame) -> pd.DataFrame:
    """547 orders have more than one review: keep the most recently created one."""
    r = reviews.sort_values(["order_id", "review_creation_date", "review_answer_timestamp"])
    return r.drop_duplicates("order_id", keep="last")[["order_id", "review_score", "review_creation_date"]]


def payments_per_order(payments: pd.DataFrame) -> pd.DataFrame:
    p = payments[payments.payment_type != "not_defined"]
    main = (p.sort_values(["order_id", "payment_value"], ascending=[True, False])
             .drop_duplicates("order_id")[["order_id", "payment_type"]]
             .rename(columns={"payment_type": "main_payment_type"}))
    agg = payments.groupby("order_id").agg(payment_value=("payment_value", "sum"),
                                           installments=("payment_installments", "max"),
                                           payment_methods=("payment_type", "nunique")).reset_index()
    return agg.merge(main, on="order_id", how="left")


def fact_orders(raw: dict) -> pd.DataFrame:
    o = raw["orders"].merge(raw["customers"][["customer_id", "customer_unique_id"]], on="customer_id", how="left")
    items = raw["items"].groupby("order_id").agg(items=("order_item_id", "count"),
                                                 products_value=("price", "sum"),
                                                 freight_value=("freight_value", "sum"),
                                                 sellers=("seller_id", "nunique")).reset_index()
    f = (o.merge(items, on="order_id", how="left")
          .merge(payments_per_order(raw["payments"]), on="order_id", how="left")
          .merge(latest_review(raw["reviews"])[["order_id", "review_score"]], on="order_id", how="left"))

    delivered = (f.order_status == "delivered") & f.order_delivered_customer_date.notna()
    hours = (f.order_delivered_customer_date - f.order_purchase_timestamp).dt.total_seconds() / 3600
    # the estimate is a calendar date; late = delivered on a later calendar day than promised
    late_days = (f.order_delivered_customer_date.dt.normalize() - f.order_estimated_delivery_date.dt.normalize()).dt.days

    out = pd.DataFrame({
        "order_id": f.order_id,
        "customer_unique_id": f.customer_unique_id,
        "order_status": f.order_status,
        "purchase_ts": f.order_purchase_timestamp,
        "purchase_date": f.order_purchase_timestamp.dt.date,
        "delivered_ts": f.order_delivered_customer_date,
        "estimated_date": f.order_estimated_delivery_date.dt.date,
        "items": f["items"].fillna(0).astype(int),
        "sellers": f.sellers.fillna(0).astype(int),
        "products_value": f.products_value.fillna(0).round(2),
        "freight_value": f.freight_value.fillna(0).round(2),
        "payment_value": f.payment_value.round(2),
        "main_payment_type": f.main_payment_type,
        "installments": f.installments,
        "is_delivered": delivered.astype(int),
        # delivery metrics only exist for delivered orders: NULL otherwise (never 0)
        "delivery_days": np.where(delivered, (hours / 24).round(2), np.nan),
        "days_vs_estimate": np.where(delivered, late_days, np.nan),
        "is_late": np.where(delivered, (late_days > 0).astype(float), np.nan),
        "review_score": f.review_score,
    })
    band = pd.cut(out.days_vs_estimate, DELAY_BINS, labels=DELAY_LABELS)
    out["delay_band"] = band.astype(str).where(band.notna())
    out["delay_band_order"] = band.cat.codes.where(band.notna()).astype("Int64") + 1
    return out


def fact_order_items(raw: dict) -> pd.DataFrame:
    it = raw["items"].merge(raw["orders"][["order_id", "order_purchase_timestamp", "order_status"]], on="order_id")
    return pd.DataFrame({
        "order_id": it.order_id,
        "order_item_id": it.order_item_id,
        "product_id": it.product_id,
        "seller_id": it.seller_id,
        "purchase_date": it.order_purchase_timestamp.dt.date,
        "order_status": it.order_status,
        "price": it.price,
        "freight_value": it.freight_value,
    })


def dim_customer(raw: dict, orders: pd.DataFrame) -> pd.DataFrame:
    """One row per person. Location = the address on their most recent order."""
    c = raw["customers"].merge(raw["orders"][["customer_id", "order_purchase_timestamp"]], on="customer_id")
    loc = (c.sort_values("order_purchase_timestamp")
            .drop_duplicates("customer_unique_id", keep="last")
            [["customer_unique_id", "customer_city", "customer_state"]])

    d = orders[orders.is_delivered == 1]
    snapshot = orders.purchase_ts.max().normalize() + pd.Timedelta(days=1)
    stats = d.groupby("customer_unique_id").agg(first_order=("purchase_ts", "min"),
                                                last_order=("purchase_ts", "max"),
                                                delivered_orders=("order_id", "nunique"),
                                                spend=("products_value", "sum")).reset_index()
    stats["recency_days"] = (snapshot - stats.last_order).dt.days
    stats["customer_type"] = np.where(stats.delivered_orders > 1, "Repeat", "One-time")
    recency = pd.cut(stats.recency_days, [0, 90, 180, 365, 10_000],
                     labels=["0-90 days", "91-180 days", "181-365 days", "365+ days"])
    stats["recency_band"] = recency.astype(str)
    stats["recency_band_order"] = recency.cat.codes + 1
    stats["spend_band"] = pd.cut(stats.spend.rank(pct=True), [0, .25, .5, .75, 1], labels=["Q1 low", "Q2", "Q3", "Q4 high"]).astype(str)
    stats["first_order"] = stats.first_order.dt.date
    stats["last_order"] = stats.last_order.dt.date
    out = loc.merge(stats, on="customer_unique_id", how="left")
    out["delivered_orders"] = out.delivered_orders.fillna(0).astype(int)
    out["customer_type"] = out.customer_type.fillna("No delivered order")
    return out


def dim_date(orders: pd.DataFrame) -> pd.DataFrame:
    days = pd.date_range(orders.purchase_ts.min().normalize(), orders.purchase_ts.max().normalize(), freq="D")
    return pd.DataFrame({
        "date": days.date,
        "year": days.year,
        "quarter": "Q" + days.quarter.astype(str),
        "month": days.month,
        "month_name": days.strftime("%b"),
        "year_month": days.strftime("%Y-%m"),
        "weekday": days.strftime("%a"),
        "weekday_no": days.day_of_week + 1,
    })


def build() -> dict[str, pd.DataFrame]:
    raw = load_raw()
    orders = fact_orders(raw)
    return {
        "fact_orders": orders,
        "fact_order_items": fact_order_items(raw),
        "dim_customer": dim_customer(raw, orders),
        "dim_product": dim_product(raw["products"], raw["translation"]),
        "dim_seller": dim_seller(raw["sellers"]),
        "dim_date": dim_date(orders),
    }


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    tables = build()
    for name, df in tables.items():
        df.to_csv(OUT / f"{name}.csv", index=False, encoding="utf-8")
        print(f"{name:18} {len(df):>8,} rows  {df.shape[1]:>2} cols")
