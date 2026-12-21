"""Save the findings from the finished tables, then draw the architecture diagram and the results chart from them."""
from __future__ import annotations

import datetime as dt
import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import duckdb
import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "warehouse" / "cso_grocery.duckdb"
ARTIFACTS = ROOT / "artifacts"
IMG_DIR = ROOT / "docs" / "img"
INK, SOFT, PAPER = "#1F2933", "#52606D", "#FFFFFF"

TABLES = (
    "raw_cso.raw_cso_cpi_food",
    "raw_cso.raw_cso_rsi_2021_base",
    "raw_cso.raw_cso_rsi_2015_base",
    "snapshots.snp_cso__retail_sales_revisions",
    "main.fct_food_inflation_monthly",
    "main.mart_food_category_surge_ranking",
    "main.mart_grocery_price_vs_volume",
    "main.mart_retail_vs_2019_and_2021",
)


def _rows(con: duckdb.DuckDBPyConnection, sql: str) -> list[dict[str, Any]]:
    result = con.execute(sql)
    names = [d[0] for d in result.description]

    def plain(value: Any) -> Any:
        if isinstance(value, (dt.date, dt.datetime)):
            return value.isoformat()
        return float(value) if isinstance(value, Decimal) else value

    return [{k: plain(v) for k, v in zip(names, row, strict=True)} for row in result.fetchall()]


def export_findings() -> dict[str, Any]:
    con = duckdb.connect(str(DB_PATH), read_only=True)
    try:
        findings = {
            "generated_at_utc": dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "cso_releases": _rows(
                con,
                """
                SELECT cso_table_id, strftime(max(cso_published_updated_utc), '%Y-%m-%d') AS published,
                       min(month_code) AS first_month, max(month_code) AS last_month
                FROM (
                    SELECT cso_table_id, cso_published_updated_utc, month_code FROM main.stg_cso__cpi_food_monthly
                    UNION ALL SELECT cso_table_id, cso_published_updated_utc, month_code FROM main.stg_cso__rsi_base2021_monthly
                    UNION ALL SELECT cso_table_id, cso_published_updated_utc, month_code FROM main.stg_cso__rsi_base2015_monthly
                )
                GROUP BY cso_table_id ORDER BY cso_table_id
                """,
            ),
            "row_counts": {t: con.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in TABLES},
            "series": _rows(
                con,
                """
                SELECT count(*) FILTER (WHERE coicop_code <> 'CP00') AS food_and_drink_series,
                       count(rank_within_leaf_items) AS ranked_foods,
                       count(rank_within_4d_classes) AS ranked_classes
                FROM main.mart_food_category_surge_ranking
                """,
            )[0],
            "all_prices_and_food_prices": _rows(
                con,
                """
                SELECT coicop_code, coicop_label, cum_inflation_jan2019_to_latest_pct, shock_2022_2023_cum_pct,
                       peak_yoy_pct, peak_yoy_month_code, latest_yoy_pct
                FROM main.mart_food_category_surge_ranking
                WHERE coicop_code IN ('CP00', 'CP01') ORDER BY coicop_code
                """,
            ),
            "fastest_rising_foods": _rows(
                con,
                """
                SELECT rank_within_leaf_items AS place, rank_within_leaf_items_on_yearly_avg AS place_on_yearly_averages,
                       coicop_code, coicop_label, cum_inflation_jan2019_to_latest_pct,
                       change_2019_avg_to_latest_year_avg_pct, shock_2022_2023_cum_pct, latest_yoy_pct
                FROM main.mart_food_category_surge_ranking
                WHERE rank_within_leaf_items <= 15 ORDER BY rank_within_leaf_items
                """,
            ),
            "retail_vs_2019_and_2021": _rows(con, "SELECT * FROM main.mart_retail_vs_2019_and_2021"),
            # The timing of the fall, for supermarkets: before, during and after food prices took off
            "supermarkets_and_food_prices": _rows(
                con,
                """
                WITH s AS (SELECT * FROM main.mart_grocery_price_vs_volume WHERE nace_sector_code = '4711')
                SELECT round(avg(volume_index_sa_2021base) FILTER (WHERE month_code BETWEEN '202101' AND '202106'), 1)
                           AS volume_index_first_half_of_2021,
                       max(volume_index_sa_2021base) FILTER (WHERE month_code = '202112') AS volume_index_december_2021,
                       max(volume_index_sa_2021base) FILTER (WHERE month_code = '202312') AS volume_index_december_2023,
                       round((max(volume_index_sa_2021base) FILTER (WHERE month_code = '202312')
                           / max(volume_index_sa_2021base) FILTER (WHERE month_code = '202112') - 1) * 100, 2)
                           AS volume_change_december_2021_to_december_2023_pct,
                       round((max(food_cpi_dec2023_base) FILTER (WHERE month_code = '202312')
                           / max(food_cpi_dec2023_base) FILTER (WHERE month_code = '202112') - 1) * 100, 2)
                           AS food_price_change_december_2021_to_december_2023_pct,
                       max(food_cpi_yoy_pct) FILTER (WHERE month_code = '202112') AS food_inflation_december_2021_pct
                FROM s
                """,
            )[0],
            "supermarkets_by_year": _rows(
                con,
                """
                WITH y AS (
                    SELECT year(month_date) AS year, avg(volume_index_sa_2021base) AS volume, avg(food_cpi_dec2023_base) AS price
                    FROM main.mart_grocery_price_vs_volume WHERE nace_sector_code = '4711'
                    GROUP BY 1 HAVING count(*) = 12
                )
                SELECT year, round((volume / lag(volume) OVER (ORDER BY year) - 1) * 100, 2) AS volume_change_on_year_before_pct,
                       round((price / lag(price) OVER (ORDER BY year) - 1) * 100, 2) AS food_price_change_on_year_before_pct
                FROM y ORDER BY year
                """,
            ),
            "snapshot": _rows(
                con,
                """
                SELECT count(*) AS rows, count(dbt_valid_to) AS revised_figures_captured,
                       count(DISTINCT cso_published_updated_utc) AS cso_releases_loaded
                FROM snapshots.snp_cso__retail_sales_revisions
                """,
            )[0],
        }
    finally:
        con.close()
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    (ARTIFACTS / "inflation_volume_findings.json").write_text(json.dumps(findings, indent=2) + "\n", encoding="utf-8")
    return findings


def draw_architecture(findings: dict[str, Any]) -> None:
    rows = findings["row_counts"]
    fig, ax = plt.subplots(figsize=(13.2, 5.6), dpi=150)
    ax.set_xlim(0, 132)
    ax.set_ylim(0, 56)
    ax.axis("off")

    def box(x: float, y: float, w: float, h: float, title: str, body: str, colour: str) -> None:
        ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.2,rounding_size=1.2", fc=PAPER, ec=colour, lw=1.8))
        ax.text(x + w / 2, y + h - 3.2, title, ha="center", va="center", fontsize=11.5, fontweight="bold", color=colour)
        ax.text(x + w / 2, y + (h - 5) / 2, body, ha="center", va="center", fontsize=9.6, color=INK, linespacing=1.45)

    def arrow(*points: tuple[float, float]) -> None:
        for (x1, y1), (x2, y2) in zip(points[:-2], points[1:-1], strict=True):
            ax.plot([x1, x2], [y1, y2], color=SOFT, lw=1.6, solid_capstyle="round")
        ax.add_patch(FancyArrowPatch(points[-2], points[-1], arrowstyle="-|>", mutation_scale=14, lw=1.6, color=SOFT, shrinkA=0, shrinkB=0))

    box(1, 20, 25, 18, "CSO open data", "CPM24: prices\nRSM08: retail sales\nRSM05: older retail sales", "#7B8794")
    box(32, 20, 19, 18, "Cleaned", "Text turned into\ndates and numbers", "#9C5B1E")
    box(57, 32, 21, 15, "Prices by month", f"{rows['main.fct_food_inflation_monthly']:,} rows. Each run\nredoes four months", "#52606D")
    box(57, 11, 21, 15, "Snapshot", "Keeps the old figure\nif the CSO revises it", "#B03A2E")
    box(85, 11, 20, 15, "Sales by month", "From 2019, next to\nprices", "#52606D")
    box(112, 32, 19, 15, "Answer 1", "Which foods\nrose fastest", "#B7791F")
    box(112, 11, 19, 15, "Answer 2", "Sales against\n2019 and 2021", "#B7791F")

    arrow((26.4, 29), (31.6, 29))
    arrow((51.4, 33), (54, 33), (54, 39.5), (56.6, 39.5))
    arrow((51.4, 25), (54, 25), (54, 18.5), (56.6, 18.5))
    arrow((78.4, 18.5), (84.6, 18.5))
    arrow((105.4, 18.5), (111.6, 18.5))
    arrow((78.4, 39.5), (111.6, 39.5))
    arrow((95, 39.5), (95, 26.4))
    arrow((41.5, 19.6), (41.5, 5), (95, 5), (95, 10.6))
    ax.text(67.5, 6.6, "older retail sales, for 2019 and 2020", ha="center", va="center", fontsize=9.6, color=SOFT)
    ax.text(1, 53, "One command builds every step. GitHub Actions rebuilds and tests it on every push.", fontsize=10.5, color=SOFT, va="center")
    ax.plot([1, 131], [50.6, 50.6], color="#CBD2D9", lw=1.2)
    fig.savefig(IMG_DIR / "architecture.png", facecolor=PAPER, bbox_inches="tight", pad_inches=0.15)
    plt.close(fig)


def draw_prices_and_volumes(findings: dict[str, Any]) -> None:
    con = duckdb.connect(str(DB_PATH), read_only=True)
    try:
        months = _rows(
            con,
            """
            SELECT month_date, index_basis = 'CHAIN_LINKED_RSM05_2015_BASE' AS is_older_series,
                   food_cpi_dec2023_base * 100 / avg(food_cpi_dec2023_base) FILTER (WHERE year(month_date) = 2019) OVER () AS price,
                   volume_index_sa_2021base * 100 / avg(volume_index_sa_2021base) FILTER (WHERE year(month_date) = 2019) OVER () AS volume
            FROM main.mart_grocery_price_vs_volume WHERE nace_sector_code = '4711' ORDER BY month_date
            """,
        )
    finally:
        con.close()
    supermarkets = next(r for r in findings["retail_vs_2019_and_2021"] if r["nace_sector_code"] == "4711")
    dates = [dt.date.fromisoformat(m["month_date"]) for m in months]
    price, volume = [m["price"] for m in months], [m["volume"] for m in months]
    first_new = next(i for i, m in enumerate(months) if not m["is_older_series"])
    red, blue = "#B03A2E", "#1F618D"

    fig, ax = plt.subplots(figsize=(13.2, 5.2), dpi=150)
    ax.axhline(100, color="#CBD2D9", lw=1.2)
    ax.plot(dates, price, color=red, lw=2.4)
    ax.plot(dates[: first_new + 1], volume[: first_new + 1], color=blue, lw=2.0, linestyle=(0, (3, 2)))
    ax.plot(dates[first_new:], volume[first_new:], color=blue, lw=2.4)
    for series, label, change, colour in (
        (price, "Food and\nnon-alcoholic\ndrink prices", supermarkets["food_price_change_vs_2019_pct"], red),
        (volume, "Supermarket\nvolume", supermarkets["volume_change_vs_2019_pct"], blue),
    ):
        ax.annotate(
            f"{label}\n{change:+.0f}%", (dates[-1], series[-1]), xytext=(9, 0), textcoords="offset points",
            va="center", fontsize=11, fontweight="bold", color=colour, linespacing=1.35,
        )
    ax.set_title("Prices of food and non-alcoholic drinks, and supermarket volume (2019 = 100)", fontsize=12.5, fontweight="bold", color=INK, loc="left", pad=10)
    ax.set_xlim(dates[0], dates[-1] + dt.timedelta(days=330))
    ax.set_ylim(93, 130)
    ax.set_xticks([dt.date(year, 1, 1) for year in range(dates[0].year, dates[-1].year + 1)])
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y"))
    ax.tick_params(length=0, labelsize=10, labelcolor=INK)
    for side in ("top", "right", "left", "bottom"):
        ax.spines[side].set_visible(False)
    fig.text(
        0.012, 0.015,
        "Percentages compare the average of the latest 12 months with 2019. Dashed: from the older CSO series. Sources: CSO tables CPM24, RSM08 and RSM05.",
        fontsize=9.5, color=SOFT,
    )
    fig.tight_layout(rect=(0, 0.045, 1, 1))
    fig.savefig(IMG_DIR / "food_inflation_vs_volume.png", facecolor=PAPER)
    plt.close(fig)


def main() -> int:
    findings = export_findings()
    IMG_DIR.mkdir(parents=True, exist_ok=True)
    draw_architecture(findings)
    draw_prices_and_volumes(findings)
    print("Saved inflation_volume_findings.json and drew architecture.png and food_inflation_vs_volume.png")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
