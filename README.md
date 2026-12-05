# Olist E-commerce Analytics: Star Schema + Power BI

An analytics build on the [Olist Brazilian e-commerce dataset](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce): 99,441 orders from 2016 to 2018 across 9 relational tables. Python turns the raw CSVs into a **star schema** and runs a **data-quality gate** on it. A **Power BI project (PBIP)** sits on top, and its model, relationships and DAX measures are all plain text, so they can be reviewed in git.

**Main finding:** Olist delivers early most of the time, but when an order arrives after the promised date, reviews collapse. **62% of late orders get 1–2 stars, compared with 9% of on-time orders.**

![Reviews vs delivery delay](figures/reviews_vs_delivery_delay.png)

## Results (delivered orders, revenue in BRL excl. freight)

| | |
|---|---:|
| Delivered orders | 96,470 |
| Revenue | R$ 13.2 M |
| Average order value | R$ 137.04 |
| Customers (real people) | 93,350 |
| **Customers who ordered more than once** | **3.0%** (5.5% of revenue) |
| Delivered on or before the promised date | 93.2% |
| Average review: on time vs late | **4.29★ vs 2.27★** |
| Worst month for late deliveries | March 2018: 19% late |

- **Late delivery is the main driver of bad reviews.** Orders 1–3 days late already get 32% negative reviews. At 4–7 days late it is 68%, and beyond a week about 80%.
- **Late deliveries cluster in peak periods.** Volume doubled within a year. The late rate jumped to 12% after Black Friday 2017 and to 14–19% in February–March 2018.
- **Slow is not the same as late.** Remote northern states (AM, AP, RR) wait 26–29 days but are rarely late, because the promised date is padded for them. Rio de Janeiro is the real problem: a large market with 15-day deliveries and a 12% late rate. The same holds in AL and MA (17–21% late).
- **Retention is the gap.** 97% of customers bought once. A loyalty programme built on frequency-based segments would have almost no repeat buyers to work with.

| Monthly volume vs late rate | By customer state |
|---|---|
| ![](figures/monthly_orders_late_rate.png) | ![](figures/states_delivery.png) |

![Top categories](figures/top_categories.png)

## Power BI report

Three pages share Year, State and Category slicers: **Sales overview**, **Delivery & reviews**, and **Customers**.

| | |
|---|---|
| ![](figures/powerbi_sales_overview.png) | ![](figures/powerbi_delivery_reviews.png) |
| ![](figures/powerbi_customers.png) | |

## Data model

```
                 dim_date ──┐
                            ▼
dim_customer ──────▶ fact_orders ◀────── fact_order_items ──▶ dim_product
(one row per person)  (one row per order,  (one row per item)   ──▶ dim_seller
                       every status)
```

| Table | Grain | Notes |
|---|---|---|
| `fact_orders` | order (99,441) | status, delivery time, days vs promise, late flag, latest review, payments |
| `fact_order_items` | order item (112,650) | price and freight; links to product and seller |
| `dim_customer` | person (96,096) | keyed on `customer_unique_id`; recency band, one-time vs repeat |
| `dim_product` / `dim_seller` / `dim_date` | | English categories (including the 2 missing from Olist's translation table) |

DAX measures, in [`fact_orders.tmdl`](powerbi/Olist.SemanticModel/definition/tables/fact_orders.tmdl):
- Revenue, Delivered Orders, AOV, Revenue MoM %, Cancellation Rate;
- Customers, Repeat Customer %;
- Late Rate, On-Time Rate, Avg Delivery Days;
- Avg Review, Negative Review %.

Delivery measures are blank for undelivered orders, never 0. Reviews reach product and category through a scoped `CROSSFILTER`.

**Data-quality gate** ([`results/data_quality.csv`](results/data_quality.csv)):
- **13 error checks**, which must be 0: row counts, primary keys, every foreign key, negative money, review range, and delivery metrics on undelivered orders.
- **8 warning checks** that count known quirks of the source data:
  - 8 orders marked "delivered" with no delivery date;
  - 1,022 orders where payment ≠ items + freight (vouchers, instalment interest);
  - 646 delivered orders without a review;
  - 1,278 multi-seller orders.

## What I fixed compared with my first version

My first pass at this dataset was a single flat CSV feeding a one-page report. Rebuilding it properly turned up real errors:

| First version | Problem | Now |
|---|---|---|
| RFM segments on `customer_id` | Olist issues a **new customer_id for every order**, so every "customer" had exactly 1 order. The 15,270 "Champions" and 50,892 "Loyal" customers came only from rank tie-breaking. | customers keyed on `customer_unique_id`. Only 3.0% are repeat buyers, so frequency-based RFM is not meaningful here. |
| Unique customers = 96,478 | counted orders, not people | 93,350 |
| Undelivered orders got `is_late = 0`; missing reviews filled with `0` | inflated the on-time rate and dragged the review average towards 0 | NULL, excluded from those measures |
| Revenue shown in `$` | the data is in Brazilian reais | BRL throughout |
| Late = more than 0 whole days, rounded from timestamps | an order delivered at 6 pm on the promised day could count as on time or late depending on purchase time | compared on calendar dates |
| Report titled "UAE Retail Sales Intelligence" | it is Brazilian marketplace data | named for what it is |
| One flat table, 1 of 4 report pages built | | star schema, 17 measures, 3 pages, tests |

[`results/segmentation_check.csv`](results/segmentation_check.csv) puts the two customer definitions side by side.

## Run it

```bash
pip install -r requirements.txt
# download the Kaggle dataset and unzip the 9 CSVs into data/raw/
python src/build_model.py      # star schema -> data/model/*.csv
python src/quality.py          # fails if any error check > 0
python src/analysis.py && python src/charts.py
pytest -q                      # 4 tests
python src/make_pbip.py        # regenerate the Power BI project
```

To open the report, open `powerbi/Olist.pbip` in Power BI Desktop. Set the **DataFolder** parameter (Transform data → Manage parameters) to your `data/model\` folder, then click **Refresh**.

## Stack
Python · pandas · Power BI (PBIP / TMDL, DAX, Power Query) · star-schema modelling · data-quality testing · matplotlib · pytest

---
*Data: Olist, "Brazilian E-Commerce Public Dataset by Olist" (Kaggle, CC BY-NC-SA 4.0). Raw and model CSVs are not committed.*
