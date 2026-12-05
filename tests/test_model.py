import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from build_model import dim_customer, dim_product, fact_orders, latest_review  # noqa: E402

T = pd.Timestamp


def raw():
    orders = pd.DataFrame({
        "order_id": ["o1", "o2", "o3"],
        "customer_id": ["c1", "c2", "c3"],             # Olist: new customer_id per order
        "order_status": ["delivered", "delivered", "canceled"],
        "order_purchase_timestamp": [T("2018-01-01 10:00"), T("2018-03-01 09:00"), T("2018-03-05")],
        "order_approved_at": pd.NaT, "order_delivered_carrier_date": pd.NaT,
        "order_delivered_customer_date": [T("2018-01-08 18:00"), T("2018-03-20 12:00"), pd.NaT],
        "order_estimated_delivery_date": [T("2018-01-20"), T("2018-03-15"), T("2018-03-25")],
    })
    customers = pd.DataFrame({"customer_id": ["c1", "c2", "c3"], "customer_unique_id": ["alice", "alice", "bob"],
                              "customer_zip_code_prefix": "0", "customer_city": ["x", "y", "z"], "customer_state": ["SP", "RJ", "MG"]})
    items = pd.DataFrame({"order_id": ["o1", "o2", "o2"], "order_item_id": [1, 1, 2], "product_id": "p", "seller_id": "s",
                          "shipping_limit_date": pd.NaT, "price": [100.0, 50.0, 25.0], "freight_value": [10.0, 5.0, 5.0]})
    payments = pd.DataFrame({"order_id": ["o1", "o2"], "payment_sequential": 1, "payment_type": "credit_card",
                             "payment_installments": 1, "payment_value": [110.0, 85.0]})
    reviews = pd.DataFrame({"review_id": ["r1", "r2", "r3"], "order_id": ["o1", "o2", "o2"], "review_score": [5, 4, 1],
                            "review_creation_date": [T("2018-01-09"), T("2018-03-16"), T("2018-03-21")],
                            "review_answer_timestamp": [T("2018-01-10"), T("2018-03-17"), T("2018-03-22")]})
    return {"orders": orders, "customers": customers, "items": items, "payments": payments, "reviews": reviews}


def test_customer_is_the_person_not_the_order():
    r = raw()
    fo = fact_orders(r)
    dc = dim_customer(r, fo).set_index("customer_unique_id")
    assert len(dc) == 2
    assert dc.loc["alice", "delivered_orders"] == 2 and dc.loc["alice", "customer_type"] == "Repeat"
    assert dc.loc["alice", "customer_state"] == "RJ"            # address of the latest order
    assert dc.loc["bob", "customer_type"] == "No delivered order"


def test_late_flag_and_delivery_metrics():
    fo = fact_orders(raw()).set_index("order_id")
    assert fo.loc["o1", "is_late"] == 0 and fo.loc["o1", "delay_band"] == "8-14 early"
    assert fo.loc["o2", "is_late"] == 1 and fo.loc["o2", "days_vs_estimate"] == 5 and fo.loc["o2", "delay_band"] == "4-7 late"
    assert pd.isna(fo.loc["o3", "is_late"]) and pd.isna(fo.loc["o3", "delivery_days"])  # never 0 for undelivered
    assert fo.loc["o2", "products_value"] == 75 and fo.loc["o2", "items"] == 2


def test_latest_review_wins():
    lr = latest_review(raw()["reviews"]).set_index("order_id")
    assert lr.loc["o2", "review_score"] == 1


def test_categories_translated_with_fallbacks():
    products = pd.DataFrame({"product_id": ["a", "b", "c"], "product_category_name": ["beleza_saude", "pc_gamer", None],
                             "product_weight_g": 1, "product_photos_qty": 1})
    tr = pd.DataFrame({"product_category_name": ["beleza_saude"], "product_category_name_english": ["health_beauty"]})
    assert dim_product(products, tr).category.tolist() == ["health beauty", "pc gamer", "unknown"]
