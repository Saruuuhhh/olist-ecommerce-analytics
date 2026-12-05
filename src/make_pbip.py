"""Writes the Power BI project (powerbi/Olist.pbip): a TMDL semantic model over data/model/*.csv
(star schema, relationships, DAX measures) and a 3-page report. Everything is plain text, so the
model and every measure can be reviewed in git. Open powerbi/Olist.pbip in Power BI Desktop and Refresh.
"""
from __future__ import annotations

import json
import shutil
import uuid
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
MODEL_CSV = ROOT / "data" / "model"
PBI = ROOT / "powerbi"
SM = PBI / "Olist.SemanticModel"
RP = PBI / "Olist.Report"
NS = uuid.UUID("6f1c2a52-6b0e-4c55-9a43-0b1e0a0c0de1")


def tag(*parts: str) -> str:
    """Stable lineage tags so regenerating does not create noisy diffs."""
    return str(uuid.uuid5(NS, "/".join(parts)))


# ───────────────────────── semantic model ─────────────────────────

DATE_COLS = {"purchase_date", "estimated_date", "first_order", "last_order", "date"}
DATETIME_COLS = {"purchase_ts", "delivered_ts"}
KEYS = {"fact_orders": "order_id", "dim_customer": "customer_unique_id", "dim_product": "product_id",
        "dim_seller": "seller_id", "dim_date": "date"}
HIDDEN = {"delay_band_order", "recency_band_order", "weekday_no", "month", "product_id", "seller_id", "customer_unique_id",
          "order_item_id", "purchase_date"}
SORT_BY = {("fact_orders", "delay_band"): "delay_band_order", ("dim_date", "month_name"): "month",
           ("dim_date", "weekday"): "weekday_no",
           ("dim_customer", "recency_band"): "recency_band_order"}

# measures: (table, name, format, folder, DAX)
MEASURES = [
    ("fact_order_items", "Revenue", 'R$ #,0', "Sales",
     "CALCULATE ( SUM ( fact_order_items[price] ), fact_orders[is_delivered] = 1 )"),
    ("fact_order_items", "Items Sold", "#,0", "Sales",
     "CALCULATE ( COUNTROWS ( fact_order_items ), fact_orders[is_delivered] = 1 )"),
    ("fact_order_items", "Avg Review (product view)", "0.00", "Reviews",
     "-- reviews live on orders; let product / seller / category filters reach them\n"
     "CALCULATE (\n    AVERAGE ( fact_orders[review_score] ),\n"
     "    CROSSFILTER ( fact_order_items[order_id], fact_orders[order_id], BOTH )\n)"),
    ("fact_orders", "Delivered Orders", "#,0", "Sales",
     "CALCULATE ( COUNTROWS ( fact_orders ), fact_orders[is_delivered] = 1 )"),
    ("fact_orders", "All Orders", "#,0", "Sales", "COUNTROWS ( fact_orders )"),
    ("fact_orders", "Avg Order Value", 'R$ #,0.00', "Sales", "DIVIDE ( [Revenue], [Delivered Orders] )"),
    ("fact_orders", "Revenue MoM %", "+0.0%;-0.0%;0.0%", "Sales",
     "VAR cur = [Revenue]\n"
     "VAR prev = CALCULATE ( [Revenue], DATEADD ( dim_date[date], -1, MONTH ) )\n"
     "RETURN IF ( NOT ISBLANK ( prev ), DIVIDE ( cur - prev, prev ) )"),
    ("fact_orders", "Cancellation Rate", "0.0%", "Sales",
     'DIVIDE ( CALCULATE ( COUNTROWS ( fact_orders ), fact_orders[order_status] = "canceled" ), [All Orders] )'),
    ("fact_orders", "Customers", "#,0", "Customers",
     "-- people (customer_unique_id), not Olist's per-order customer_id\n"
     "CALCULATE ( DISTINCTCOUNT ( fact_orders[customer_unique_id] ), fact_orders[is_delivered] = 1 )"),
    ("fact_orders", "Repeat Customer %", "0.0%", "Customers",
     "VAR buyers =\n    CALCULATETABLE ( VALUES ( fact_orders[customer_unique_id] ), fact_orders[is_delivered] = 1 )\n"
     "VAR repeaters =\n    FILTER ( buyers, CALCULATE ( COUNTROWS ( fact_orders ), fact_orders[is_delivered] = 1 ) > 1 )\n"
     "RETURN DIVIDE ( COUNTROWS ( repeaters ), COUNTROWS ( buyers ) )"),
    ("fact_orders", "Delivered With Date", "#,0", "Delivery",
     "CALCULATE ( COUNTROWS ( fact_orders ), NOT ISBLANK ( fact_orders[is_late] ) )"),
    ("fact_orders", "Late Orders", "#,0", "Delivery",
     "CALCULATE ( COUNTROWS ( fact_orders ), fact_orders[is_late] = 1 )"),
    ("fact_orders", "Late Rate", "0.0%", "Delivery", "DIVIDE ( [Late Orders], [Delivered With Date] )"),
    ("fact_orders", "On-Time Rate", "0.0%", "Delivery",
     "IF ( [Delivered With Date] > 0, 1 - [Late Rate] )"),
    ("fact_orders", "Avg Delivery Days", "0.0", "Delivery", "AVERAGE ( fact_orders[delivery_days] )"),
    ("fact_orders", "Avg Review", "0.00", "Reviews",
     "-- delivered orders only, to match the delivery analysis\n"
     "CALCULATE ( AVERAGE ( fact_orders[review_score] ), fact_orders[is_delivered] = 1 )"),
    ("fact_orders", "Negative Review %", "0.0%", "Reviews",
     "-- share of reviewed, delivered orders with 1-2 stars (orders without a review are excluded)\n"
     "CALCULATE (\n    DIVIDE (\n        CALCULATE ( COUNT ( fact_orders[review_score] ), fact_orders[review_score] <= 2 ),\n"
     "        COUNT ( fact_orders[review_score] )\n    ),\n    fact_orders[is_delivered] = 1\n)"),
]

RELATIONSHIPS = [  # many side -> one side
    ("fact_orders", "customer_unique_id", "dim_customer", "customer_unique_id"),
    ("fact_orders", "purchase_date", "dim_date", "date"),
    ("fact_order_items", "order_id", "fact_orders", "order_id"),
    ("fact_order_items", "product_id", "dim_product", "product_id"),
    ("fact_order_items", "seller_id", "dim_seller", "seller_id"),
]


def column_types(df: pd.DataFrame) -> dict[str, tuple[str, str]]:
    """-> {column: (TMDL dataType, Power Query type)}"""
    out = {}
    for c in df.columns:
        if c in DATE_COLS:
            out[c] = ("dateTime", "type date")
        elif c in DATETIME_COLS:
            out[c] = ("dateTime", "type datetime")
        elif pd.api.types.is_integer_dtype(df[c]) or (pd.api.types.is_float_dtype(df[c]) and df[c].dropna().mod(1).eq(0).all()
                                                       and c not in {"price", "freight_value", "products_value", "payment_value", "spend", "delivery_days"}):
            out[c] = ("int64", "Int64.Type")
        elif pd.api.types.is_float_dtype(df[c]):
            out[c] = ("double", "type number")
        else:
            out[c] = ("string", "type text")
    return out


def indent(text: str, n: int) -> str:
    return "\n".join("\t" * n + line for line in text.splitlines())


def table_tmdl(name: str, df: pd.DataFrame) -> str:
    types = column_types(df)
    lines = [f"table {name}", f"\tlineageTag: {tag(name)}"]
    if name == "dim_date":
        lines.append("\tdataCategory: Time")
    lines.append("")
    for t, mname, fmt, folder, dax in MEASURES:
        if t != name:
            continue
        if "\n" in dax:
            lines.append(f"\tmeasure '{mname}' =")
            lines.append(indent(dax, 3))
        else:
            lines.append(f"\tmeasure '{mname}' = {dax}")
        lines += [f"\t\tformatString: {fmt}", f"\t\tdisplayFolder: {folder}", f"\t\tlineageTag: {tag(name, mname)}", ""]
    for c, (dt, _) in types.items():
        lines.append(f"\tcolumn {c}")
        lines.append(f"\t\tdataType: {dt}")
        if c in DATE_COLS:
            lines.append("\t\tformatString: yyyy-mm-dd")
        elif c in DATETIME_COLS:
            lines.append("\t\tformatString: General Date")
        if KEYS.get(name) == c and name == "dim_date":
            lines.append("\t\tisKey")
        if c in HIDDEN or (name.startswith("fact") and c.endswith("_id")):
            lines.append("\t\tisHidden")
        lines.append(f"\t\tlineageTag: {tag(name, c)}")
        lines.append("\t\tsummarizeBy: none")
        lines.append(f"\t\tsourceColumn: {c}")
        if (name, c) in SORT_BY:
            lines.append(f"\t\tsortByColumn: {SORT_BY[(name, c)]}")
        lines.append("")
    mtypes = ", ".join(f'{{"{c}", {pq}}}' for c, (_, pq) in types.items())
    m = (f'let\n    Source = Csv.Document(File.Contents(DataFolder & "{name}.csv"), '
         f'[Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),\n'
         f'    Promoted = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),\n'
         f'    Typed = Table.TransformColumnTypes(Promoted, {{{mtypes}}}, "en-US")\nin\n    Typed')
    lines += [f"\tpartition {name} = m", "\t\tmode: import", "\t\tsource =", indent(m, 4), ""]
    return "\n".join(lines) + "\n"


def write_semantic_model(tables: dict[str, pd.DataFrame]) -> None:
    d = SM / "definition"
    (d / "tables").mkdir(parents=True, exist_ok=True)
    (SM / "definition.pbism").write_text(json.dumps({"version": "4.0", "settings": {}}, indent=2))
    (d / "database.tmdl").write_text("database\n\tcompatibilityLevel: 1567\n\n")
    refs = "\n".join(f"ref table {t}" for t in tables)
    (d / "model.tmdl").write_text(
        "model Model\n\tculture: en-US\n\tdefaultPowerBIDataSourceVersion: powerBI_V3\n"
        "\tsourceQueryCulture: en-US\n\tdataAccessOptions\n\t\tlegacyRedirects\n\t\treturnErrorValuesAsNull\n\n"
        f"ref expression DataFolder\n\n{refs}\n\n")
    folder = str(MODEL_CSV).rstrip("\\/") + "\\"
    (d / "expressions.tmdl").write_text(
        f'/// Folder holding the star-schema CSVs written by src/build_model.py (keep the trailing backslash)\n'
        f'expression DataFolder = "{folder}" meta [IsParameterQuery = true, Type = "Text", IsParameterQueryRequired = true]\n'
        f"\tlineageTag: {tag('DataFolder')}\n\n")
    rel = []
    for ft, fc, tt, tc in RELATIONSHIPS:
        rel += [f"relationship {tag('rel', ft, fc)}", f"\tfromColumn: {ft}.{fc}", f"\ttoColumn: {tt}.{tc}", ""]
    (d / "relationships.tmdl").write_text("\n".join(rel) + "\n")
    for name, df in tables.items():
        (d / "tables" / f"{name}.tmdl").write_text(table_tmdl(name, df))


# ───────────────────────── report ─────────────────────────

def field(table: str, prop: str, measure: bool):
    kind = "Measure" if measure else "Column"
    return {kind: {"Expression": {"SourceRef": {"Source": table}}, "Property": prop}}


def visual(vtype: str, x, y, w, h, roles: dict[str, list[tuple[str, str, bool]]], title: str | None = None,
           objects: dict | None = None, z: int = 0, sort: tuple[str, str, bool, int] | None = None,
           years: list[int] | None = None) -> dict:
    """roles: {role: [(table, column_or_measure, is_measure)]}"""
    froms, selects, proj = {}, [], {}
    for role, fields in roles.items():
        proj[role] = []
        for t, p, is_m in fields:
            froms[t] = {"Name": t, "Entity": t, "Type": 0}
            ref = f"{t}.{p}"
            if ref not in {s["Name"] for s in selects}:
                selects.append({**field(t, p, is_m), "Name": ref, "NativeReferenceName": p})
            proj[role].append({"queryRef": ref, **({"active": True} if vtype == "slicer" else {})})
    query = {"Version": 2, "From": list(froms.values()), "Select": selects}
    if sort:
        t, p, is_m, direction = sort
        query["OrderBy"] = [{"Direction": direction, "Expression": field(t, p, is_m)}]
    sv = {"visualType": vtype, "projections": proj, "prototypeQuery": query, "drillFilterOtherVisuals": True}
    objs = dict(objects or {})
    vc_objects = {}
    if title:
        vc_objects["title"] = [{"properties": {"show": lit(True), "text": lit(title)}}]
    if objs:
        sv["objects"] = objs
    if vc_objects:
        sv["vcObjects"] = vc_objects
    name = tag("visual", vtype, str(x), str(y))[:20].replace("-", "")
    cfg = {"name": name, "layouts": [{"id": 0, "position": {"x": x, "y": y, "z": z, "width": w, "height": h}}],
           "singleVisual": sv}
    filters = [year_filter(years)] if years else []
    return {"x": x, "y": y, "z": z, "width": w, "height": h, "config": json.dumps(cfg), "filters": json.dumps(filters)}


def year_filter(years: list[int]) -> dict:
    col = {"Column": {"Expression": {"SourceRef": {"Source": "d"}}, "Property": "year"}}
    return {"name": tag("filter", *map(str, years))[:20].replace("-", ""),
            "expression": {"Column": {"Expression": {"SourceRef": {"Entity": "dim_date"}}, "Property": "year"}},
            "filter": {"Version": 2, "From": [{"Name": "d", "Entity": "dim_date", "Type": 0}],
                       "Where": [{"Condition": {"In": {"Expressions": [col],
                                                       "Values": [[{"Literal": {"Value": f"{y}L"}}] for y in years]}}}]},
            "type": "Categorical", "howCreated": 1}


def lit(v):
    if isinstance(v, bool):
        return {"expr": {"Literal": {"Value": "true" if v else "false"}}}
    if isinstance(v, (int, float)):
        return {"expr": {"Literal": {"Value": f"{v}D"}}}
    return {"expr": {"Literal": {"Value": "'" + str(v).replace("'", "''") + "'"}}}


def textbox(text: str, x, y, w, h, size: int = 20, sub: str | None = None) -> dict:
    paras = [{"textRuns": [{"value": text, "textStyle": {"fontWeight": "bold", "fontSize": f"{size}pt"}}]}]
    if sub:
        paras.append({"textRuns": [{"value": sub, "textStyle": {"fontSize": "10pt", "color": "#605E5C"}}]})
    cfg = {"name": tag("text", text)[:20].replace("-", ""),
           "layouts": [{"id": 0, "position": {"x": x, "y": y, "z": 0, "width": w, "height": h}}],
           "singleVisual": {"visualType": "textbox", "drillFilterOtherVisuals": True,
                            "objects": {"general": [{"properties": {"paragraphs": paras}}]}}}
    return {"x": x, "y": y, "z": 0, "width": w, "height": h, "config": json.dumps(cfg), "filters": "[]"}


M = lambda t, n: (t, n, True)   # noqa: E731
C = lambda t, n: (t, n, False)  # noqa: E731
FO, FI = "fact_orders", "fact_order_items"
DROPDOWN = {"data": [{"properties": {"mode": lit("Dropdown")}}]}


def card(measure: tuple, x, y, w=195, h=95):
    return visual("card", x, y, w, h, {"Values": [measure]}, title=measure[1])


def slicers(y=20):
    return [visual("slicer", 820, y, 140, 55, {"Values": [C("dim_date", "year")]}, objects=DROPDOWN, title="Year"),
            visual("slicer", 970, y, 140, 55, {"Values": [C("dim_customer", "customer_state")]}, objects=DROPDOWN, title="Customer state"),
            visual("slicer", 1120, y, 140, 55, {"Values": [C("dim_product", "category")]}, objects=DROPDOWN, title="Category")]


def pages() -> list[dict]:
    overview = [
        textbox("Olist marketplace: sales overview", 20, 10, 780, 70,
                sub="Delivered orders, Sep 2016 - Aug 2018 · revenue = item prices in BRL, excl. freight"),
        *slicers(),
        *[card(m, 20 + i * 207, 95) for i, m in enumerate(
            [M(FI, "Revenue"), M(FO, "Delivered Orders"), M(FO, "Avg Order Value"), M(FO, "Customers"),
             M(FO, "On-Time Rate"), M(FO, "Avg Review")])],
        visual("lineClusteredColumnComboChart", 20, 205, 760, 500,
               {"Category": [C("dim_date", "year_month")], "Y": [M(FI, "Revenue")], "Y2": [M(FO, "Late Rate")]},
               title="Monthly revenue and share of orders delivered late (2017-2018)",
               sort=("dim_date", "year_month", False, 1), years=[2017, 2018]),
        visual("clusteredBarChart", 795, 205, 465, 500,
               {"Category": [C("dim_product", "category")], "Y": [M(FI, "Revenue")]},
               title="Revenue by category", sort=("fact_order_items", "Revenue", True, 2)),
    ]
    delivery = [
        textbox("Delivery promise vs reviews", 20, 10, 780, 70,
                sub="Late = delivered on a later day than the date promised at checkout"),
        *slicers(),
        *[card(m, 20 + i * 207, 95) for i, m in enumerate(
            [M(FO, "Late Rate"), M(FO, "Avg Delivery Days"), M(FO, "Avg Review"), M(FO, "Negative Review %"),
             M(FO, "Late Orders"), M(FO, "Cancellation Rate")])],
        visual("clusteredColumnChart", 20, 205, 620, 500,
               {"Category": [C(FO, "delay_band")], "Y": [M(FO, "Negative Review %")]},
               title="Share of 1-2 star reviews by delivery vs promised date",
               sort=(FO, "delay_band", False, 1)),
        visual("tableEx", 655, 205, 605, 500,
               {"Values": [C("dim_customer", "customer_state"), M(FO, "Delivered Orders"), M(FO, "Avg Delivery Days"),
                           M(FO, "Late Rate"), M(FO, "Avg Review")]},
               title="By customer state", sort=(FO, "Delivered Orders", True, 2)),
    ]
    customers = [
        textbox("Customers: who comes back?", 20, 10, 780, 70,
                sub="A customer is a person (customer_unique_id); Olist issues a new customer_id for every order"),
        *slicers(),
        *[card(m, 20 + i * 207, 95) for i, m in enumerate(
            [M(FO, "Customers"), M(FO, "Repeat Customer %"), M(FI, "Revenue"), M(FO, "Avg Order Value")])],
        visual("donutChart", 20, 205, 400, 500,
               {"Category": [C("dim_customer", "customer_type")], "Y": [M(FO, "Customers")]},
               title="One-time vs repeat customers"),
        visual("clusteredBarChart", 435, 205, 400, 500,
               {"Category": [C("dim_customer", "recency_band")], "Y": [M(FO, "Customers")]},
               title="Customers by days since last order", sort=("dim_customer", "recency_band", False, 1)),
        visual("clusteredBarChart", 850, 205, 410, 500,
               {"Category": [C("dim_customer", "customer_state")], "Y": [M(FI, "Revenue")]},
               title="Revenue by customer state", sort=("fact_order_items", "Revenue", True, 2)),
    ]
    out = []
    for i, (name, vcs) in enumerate([("Sales overview", overview), ("Delivery & reviews", delivery), ("Customers", customers)]):
        for z, v in enumerate(vcs):
            v["z"] = z
        out.append({"name": tag("page", name)[:20].replace("-", ""), "displayName": name, "ordinal": i,
                    "displayOption": 1, "width": 1280, "height": 720, "filters": "[]", "config": "{}",
                    "visualContainers": vcs})
    return out


def write_report(theme_src: Path | None) -> None:
    RP.mkdir(parents=True, exist_ok=True)
    (RP / "definition.pbir").write_text(json.dumps(
        {"version": "1.0", "datasetReference": {"byPath": {"path": "../Olist.SemanticModel"}}}, indent=2))
    config = {"version": "5.73", "activeSectionIndex": 0, "defaultDrillFilterOtherVisuals": True,
              "settings": {"useNewFilterPaneExperience": True, "allowChangeFilterTypes": True,
                           "useStylableVisualContainerHeader": True, "useEnhancedTooltips": True}}
    report = {"config": json.dumps(config), "layoutOptimization": 0, "sections": pages()}
    if theme_src and theme_src.exists():
        dst = RP / "StaticResources" / "SharedResources" / "BaseThemes"
        dst.mkdir(parents=True, exist_ok=True)
        shutil.copy(theme_src, dst / theme_src.name)
        config["themeCollection"] = {"baseTheme": {"name": theme_src.stem, "type": 2,
                                                   "version": {"visual": "2.9.0", "report": "3.3.0", "page": "2.3.1"}}}
        report["config"] = json.dumps(config)
        report["resourcePackages"] = [{"resourcePackage": {"name": "SharedResources", "type": 2, "disabled": False,
                                                           "items": [{"type": 202, "path": f"BaseThemes/{theme_src.name}", "name": theme_src.stem}]}}]
    (RP / "report.json").write_text(json.dumps(report, indent=2))


def main(theme: Path | None = None) -> None:
    tables = {p.stem: pd.read_csv(p, low_memory=False) for p in sorted(MODEL_CSV.glob("*.csv"))}
    for p in (SM, RP):
        shutil.rmtree(p, ignore_errors=True)
    write_semantic_model(tables)
    write_report(theme)
    (PBI / "Olist.pbip").write_text(json.dumps(
        {"version": "1.0", "artifacts": [{"report": {"path": "Olist.Report"}}], "settings": {"enableAutoRecovery": True}}, indent=2))
    (PBI / ".gitignore").write_text("**/.pbi/localSettings.json\n**/.pbi/cache.abf\n")
    print("wrote", PBI.relative_to(ROOT))


if __name__ == "__main__":
    import sys
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else None)
