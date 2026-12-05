"""Business questions answered from the star schema -> results/*.csv + results/summary.json.
Revenue = item prices (excl. freight) of delivered orders, in BRL."""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
M, R = ROOT / "data" / "model", ROOT / "results"



def load():
    fo = pd.read_csv(M / "fact_orders.csv", parse_dates=["purchase_ts"])
    fi = pd.read_csv(M / "fact_order_items.csv")
    return fo, fi, pd.read_csv(M / "dim_customer.csv"), pd.read_csv(M / "dim_product.csv"), pd.read_csv(M / "dim_seller.csv")


def negative(s: pd.Series) -> float:
    s = s.dropna()
    return float((s <= 2).mean()) if len(s) else float("nan")


def review_by_delay(d: pd.DataFrame) -> pd.DataFrame:
    out = (d.groupby(["delay_band_order", "delay_band"])
            .agg(orders=("order_id", "count"), avg_review=("review_score", "mean"),
                 negative_share=("review_score", negative))
            .reset_index().drop(columns="delay_band_order"))
    return out.rename(columns={"delay_band": "delivery_vs_estimate"}).round(3)


def monthly(d: pd.DataFrame) -> pd.DataFrame:
    m = d.groupby(d.purchase_ts.dt.to_period("M")).agg(orders=("order_id", "count"), revenue=("products_value", "sum"),
                                                       late_rate=("is_late", "mean"), avg_review=("review_score", "mean"))
    m.index = m.index.astype(str)
    return m.reset_index(names="month").round(3)


def categories(d: pd.DataFrame, fi: pd.DataFrame, dp: pd.DataFrame) -> pd.DataFrame:
    items = fi[fi.order_id.isin(d.order_id)].merge(dp[["product_id", "category"]], on="product_id")
    items = items.merge(d[["order_id", "review_score", "is_late"]], on="order_id")
    c = items.groupby("category").agg(revenue=("price", "sum"), items=("order_item_id", "count"),
                                      orders=("order_id", "nunique"), avg_review=("review_score", "mean"),
                                      late_rate=("is_late", "mean")).sort_values("revenue", ascending=False)
    c["revenue_share"] = c.revenue / c.revenue.sum()
    return c.reset_index().round(3)


def states(d: pd.DataFrame, dc: pd.DataFrame) -> pd.DataFrame:
    x = d.merge(dc[["customer_unique_id", "customer_state"]], on="customer_unique_id")
    s = x.groupby("customer_state").agg(orders=("order_id", "count"), revenue=("products_value", "sum"),
                                        avg_delivery_days=("delivery_days", "mean"), late_rate=("is_late", "mean"),
                                        avg_review=("review_score", "mean")).sort_values("orders", ascending=False)
    return s.reset_index().round(3)


def segmentation_check(dc: pd.DataFrame) -> pd.DataFrame:
    """The original prep scored RFM on customer_id, which Olist re-issues for every order,
    so every 'customer' had exactly one order. Compare that with the real repeat behaviour."""
    real = dc[dc.delivered_orders > 0]
    rows = [("customer key used", "customer_id (one per order)", "customer_unique_id (one per person)"),
            ("customers", "96,478", f"{len(real):,}"),
            ("customers with 1 order", "96,478 (100%)", f"{(real.delivered_orders == 1).sum():,} ({(real.delivered_orders == 1).mean():.1%})"),
            ("customers with 2+ orders", "0", f"{(real.delivered_orders > 1).sum():,} ({(real.delivered_orders > 1).mean():.1%})"),
            ("max orders by one customer", "1", str(real.delivered_orders.max())),
            ("'Champions' + 'Loyal' labels", "66,162 (69%)", "not meaningful: frequency is 1 for 97% of people")]
    return pd.DataFrame(rows, columns=["", "original prep", "rebuilt model"])


def main() -> dict:
    fo, fi, dc, dp, _ = load()
    d = fo[fo.is_delivered == 1]
    R.mkdir(exist_ok=True)
    tables = {"review_by_delivery_delay": review_by_delay(d), "monthly": monthly(d),
              "categories": categories(d, fi, dp), "states": states(d, dc), "segmentation_check": segmentation_check(dc)}
    for name, t in tables.items():
        t.to_csv(R / f"{name}.csv", index=False)

    buyers = dc[dc.delivered_orders > 0]
    repeat_ids = buyers.loc[buyers.delivered_orders > 1, "customer_unique_id"]
    late, ontime = d[d.is_late == 1], d[d.is_late == 0]
    peak = tables["monthly"].query("orders > 1000").sort_values("late_rate").iloc[-1]
    summary = {
        "orders_all_statuses": int(len(fo)),
        "delivered_orders": int(len(d)),
        "revenue_brl": round(float(d.products_value.sum()), 2),
        "avg_order_value_brl": round(float(d.products_value.mean()), 2),
        "customers": int(len(buyers)),
        "repeat_customer_share": round(float((buyers.delivered_orders > 1).mean()), 4),
        "repeat_customer_revenue_share": round(float(d[d.customer_unique_id.isin(repeat_ids)].products_value.sum() / d.products_value.sum()), 4),
        "on_time_rate": round(float(1 - d.is_late.mean()), 4),
        "median_delivery_days": round(float(d.delivery_days.median()), 1),
        "avg_review_on_time": round(float(ontime.review_score.mean()), 2),
        "avg_review_late": round(float(late.review_score.mean()), 2),
        "negative_review_share_on_time": round(negative(ontime.review_score), 3),
        "negative_review_share_late": round(negative(late.review_score), 3),
        "worst_month_late_rate": {"month": peak.month, "late_rate": float(peak.late_rate)},
        "cancellation_rate": round(float((fo.order_status == "canceled").mean()), 4),
    }
    (R / "summary.json").write_text(json.dumps(summary, indent=2))
    return summary


if __name__ == "__main__":
    print(json.dumps(main(), indent=2))
    print(pd.read_csv(R / "review_by_delivery_delay.csv").to_string(index=False))
    print(pd.read_csv(R / "categories.csv").head(10).to_string(index=False))
    print(pd.read_csv(R / "states.csv").head(12).to_string(index=False))
