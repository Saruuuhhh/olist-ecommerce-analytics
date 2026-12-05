"""Data-quality gate for the star schema. 'error' checks must be 0 or the build fails;
'warn' checks are known quirks of the Olist data, counted and reported."""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]


def checks(t: dict[str, pd.DataFrame], raw_orders: int | None = None) -> pd.DataFrame:
    fo, fi, dc, dp, ds, dd = (t[k] for k in ["fact_orders", "fact_order_items", "dim_customer",
                                              "dim_product", "dim_seller", "dim_date"])
    dates = set(pd.to_datetime(dd.date).dt.date)
    d = fo[fo.is_delivered == 1]
    pay_gap = (fo.payment_value - fo.products_value - fo.freight_value).abs()
    rows = [
        # keys
        ("pk_fact_orders", "error", "duplicate order_id", fo.order_id.duplicated().sum()),
        ("pk_fact_order_items", "error", "duplicate (order_id, order_item_id)", fi.duplicated(["order_id", "order_item_id"]).sum()),
        ("pk_dim_customer", "error", "duplicate customer_unique_id", dc.customer_unique_id.duplicated().sum()),
        ("pk_dim_product", "error", "duplicate product_id", dp.product_id.duplicated().sum()),
        ("fk_orders_customer", "error", "orders whose customer is not in dim_customer", (~fo.customer_unique_id.isin(dc.customer_unique_id)).sum()),
        ("fk_items_order", "error", "items whose order is not in fact_orders", (~fi.order_id.isin(fo.order_id)).sum()),
        ("fk_items_product", "error", "items whose product is not in dim_product", (~fi.product_id.isin(dp.product_id)).sum()),
        ("fk_items_seller", "error", "items whose seller is not in dim_seller", (~fi.seller_id.isin(ds.seller_id)).sum()),
        ("fk_orders_date", "error", "order dates missing from dim_date", (~pd.to_datetime(fo.purchase_date).dt.date.isin(dates)).sum()),
        # values
        ("negative_money", "error", "negative price / freight / payment", (fi.price < 0).sum() + (fi.freight_value < 0).sum() + (fo.payment_value < 0).sum()),
        ("review_out_of_range", "error", "review score outside 1-5", (~fo.review_score.dropna().between(1, 5)).sum()),
        ("delivery_metrics_on_undelivered", "error", "delivery days set on an undelivered order", fo.loc[fo.is_delivered == 0, "delivery_days"].notna().sum()),
        # known quirks of the source data
        ("delivered_without_date", "warn", "status 'delivered' but no delivery date (excluded from delivery KPIs)", ((fo.order_status == "delivered") & (fo.is_delivered == 0)).sum()),
        ("delivered_before_purchase", "warn", "delivery timestamp earlier than purchase", (d.delivery_days < 0).sum()),
        ("orders_without_items", "warn", "orders with no items (mostly unavailable / canceled)", (fo["items"] == 0).sum()),
        ("orders_without_payment", "warn", "orders with no payment record", fo.payment_value.isna().sum()),
        ("payment_mismatch", "warn", "payment differs from items + freight by > R$1 (vouchers, interest on instalments)", (pay_gap > 1).sum()),
        ("delivered_without_review", "warn", "delivered orders with no review", d.review_score.isna().sum()),
        ("unknown_category", "warn", "products with no category", (dp.category == "unknown").sum()),
        ("multi_seller_orders", "warn", "orders fulfilled by more than one seller", (fo.sellers > 1).sum()),
    ]
    if raw_orders is not None:
        rows.insert(0, ("row_count_orders", "error", "fact_orders rows != raw orders rows", abs(len(fo) - raw_orders)))
    return pd.DataFrame(rows, columns=["check", "severity", "description", "failures"]).astype({"failures": int})


if __name__ == "__main__":
    model = ROOT / "data" / "model"
    tables = {p.stem: pd.read_csv(p, low_memory=False) for p in model.glob("*.csv")}
    raw_rows = sum(1 for _ in open(ROOT / "data" / "raw" / "olist_orders_dataset.csv", encoding="utf-8")) - 1
    res = checks(tables, raw_rows)
    (ROOT / "results").mkdir(exist_ok=True)
    res.to_csv(ROOT / "results" / "data_quality.csv", index=False)
    print(res.to_string(index=False))
    failed = res[(res.severity == "error") & (res.failures > 0)]
    if len(failed):
        sys.exit(f"\nFAILED: {len(failed)} error check(s)")
    print("\nAll error checks passed.")
