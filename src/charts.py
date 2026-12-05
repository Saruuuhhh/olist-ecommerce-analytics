"""Figures for the README from results/*.csv."""
from pathlib import Path

import matplotlib.pyplot as plt
import matplotlib.ticker as mt
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
R, F = ROOT / "results", ROOT / "figures"
F.mkdir(exist_ok=True)
plt.rcParams.update({"axes.spines.top": False, "axes.spines.right": False, "font.size": 11})
BLUE, RED, GREY = "#2a7de1", "#d64545", "#b0b7c3"


def save(fig, name):
    fig.tight_layout()
    fig.savefig(F / name, dpi=150)
    plt.close(fig)
    print("saved figures/" + name)


# 1. late delivery -> bad reviews
d = pd.read_csv(R / "review_by_delivery_delay.csv")
colors = [RED if "late" in b else BLUE for b in d.delivery_vs_estimate]
fig, ax = plt.subplots(figsize=(10, 5.2))
bars = ax.bar(d.delivery_vs_estimate, d.negative_share, color=colors)
for b, share, n in zip(bars, d.negative_share, d.orders):
    ax.text(b.get_x() + b.get_width() / 2, share + .015, f"{share:.0%}", ha="center", fontweight="bold")
    ax.text(b.get_x() + b.get_width() / 2, -.075, f"{n:,} orders", ha="center", fontsize=8.5, color="#555")
ax.yaxis.set_major_formatter(mt.PercentFormatter(1))
ax.set_ylim(-.1, .95)
ax.axhline(0, color="#333", lw=.8)
ax.set(ylabel="share of reviews that are 1-2 stars", xlabel="",
       title="Delivered after the promised date -> customers stop forgiving (96,470 delivered orders)")
ax.tick_params(axis="x", length=0, pad=18)
save(fig, "reviews_vs_delivery_delay.png")

# 2. monthly orders and late rate
m = pd.read_csv(R / "monthly.csv").query("orders > 100")
fig, ax = plt.subplots(figsize=(11, 4.8))
ax.bar(m.month, m.orders, color=GREY, label="delivered orders")
ax.set_ylabel("delivered orders")
ax2 = ax.twinx()
ax2.plot(m.month, m.late_rate, color=RED, marker="o", lw=2, label="late rate")
ax2.yaxis.set_major_formatter(mt.PercentFormatter(1, decimals=0))
ax2.set_ylim(0, .25)
ax2.spines["top"].set_visible(False)
ax2.set_ylabel("orders delivered late", color=RED)
for mon, note in [("2017-11", "Black Friday"), ("2018-03", "Mar 2018")]:
    r = m[m.month == mon].iloc[0]
    ax2.annotate(f"{note}\n{r.late_rate:.0%} late", (mon, r.late_rate), textcoords="offset points",
                 xytext=(0, 10), ha="center", fontsize=9, color=RED)
ax.set_xticks(range(len(m)), [x if x.endswith(("-01", "-07")) else "" for x in m.month])
ax.set_title("Volume doubled in a year; delivery reliability broke at the peaks")
save(fig, "monthly_orders_late_rate.png")

# 3. top categories: revenue vs review
c = pd.read_csv(R / "categories.csv").head(12).iloc[::-1]
fig, ax = plt.subplots(figsize=(10, 5.6))
ax.barh(c.category, c.revenue / 1e6, color=BLUE)
for y, (rev, rv, share) in enumerate(zip(c.revenue / 1e6, c.avg_review, c.revenue_share)):
    ax.text(rev + .02, y, f"{share:.1%} of revenue · {rv:.2f}★", va="center", fontsize=9,
            color=RED if rv < 4 else "#333")
ax.set_xlim(0, 1.75)
ax.set(xlabel="revenue, million BRL (delivered orders, excl. freight)",
       title="Top 12 categories: bed/bath, computers and furniture sell well but review below 4★")
save(fig, "top_categories.png")

# 4. states: delivery time vs late rate
s = pd.read_csv(R / "states.csv")
fig, ax = plt.subplots(figsize=(9, 6))
ax.scatter(s.avg_delivery_days, s.late_rate, s=s.orders / 60 + 15, color=BLUE, alpha=.55, edgecolor="white")
for _, r in s.iterrows():
    if r.orders > 1500 or r.late_rate > .15 or r.avg_delivery_days > 25:
        ax.annotate(r.customer_state, (r.avg_delivery_days, r.late_rate), xytext=(5, 3), textcoords="offset points", fontsize=9)
ax.yaxis.set_major_locator(mt.MultipleLocator(.05))
ax.yaxis.set_major_formatter(mt.PercentFormatter(1, decimals=0))
ax.set_ylim(0, .24)
ax.set(xlabel="average days from purchase to delivery", ylabel="orders delivered after the promised date",
       title="By customer state (bubble = orders): slow is not the same as late")
save(fig, "states_delivery.png")
