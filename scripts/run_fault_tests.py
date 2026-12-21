"""Break the project on purpose, one fault at a time, and check that dbt's tests catch every one.

Each fault goes into a throwaway copy under target/faults, never into the project itself. An untouched copy is built
too and has to pass, so a failure can only come from the fault. Results go to artifacts/fault_test_results.json.

Run it with: python scripts/run_fault_tests.py
"""
from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

import duckdb
from build_all import ARTIFACTS_DIR, ROOT, _dbt_executable
from ingest_cso_pxstat import ingest_cso_sources

FAULTS_DIR = ROOT / "target" / "faults"
PROJECT_PARTS = ("dbt_project.yml", "profiles.yml", "macros", "models", "seeds", "snapshots", "tests")
RETAIL_STAGING = "models/staging/stg_cso__rsi_base2021_monthly.sql"
OLDER_RETAIL_STAGING = "models/staging/stg_cso__rsi_base2015_monthly.sql"
RETAIL_JOIN = "models/intermediate/int_cso__retail_older_series_rescaled.sql"
RETAIL_UNIFIED = "models/intermediate/int_cso__retail_sales_unified.sql"
RETAIL_MART = "models/marts/mart_retail_vs_2019_and_2021.sql"
PRICE_VOLUME_MART = "models/marts/mart_grocery_price_vs_volume.sql"
PRICES_REBASED = "models/intermediate/int_cso__cpi_rebased.sql"
RANKING_MART = "models/marts/mart_food_category_surge_ranking.sql"


@dataclass(frozen=True)
class Fault:
    name: str
    what_was_broken: str
    file: str = ""
    edits: tuple[tuple[str, str], ...] = field(default=())
    raw_data_sql: str = ""


def _swap(*pairs: tuple[str, str]) -> tuple[tuple[str, str], ...]:
    """Edits that exchange two column names wherever they appear."""
    return tuple(step for a, b in pairs for step in ((f'"{a}"', '"@"'), (f'"{b}"', f'"{a}"'), ('"@"', f'"{b}"')))


def _mix_shop_types(table: str) -> str:
    return f"""
        UPDATE raw_cso.{table} SET series_code = CASE series_code WHEN '4711' THEN 'X1360' ELSE '4711' END
        WHERE series_code IN ('4711', 'X1360');"""


def _shift_dates(table: str, months: int) -> str:
    return f"""
        UPDATE raw_cso.{table} SET month_code = strftime(
            make_date(CAST(month_code[1:4] AS INTEGER), CAST(month_code[5:6] AS INTEGER), 1) + INTERVAL ({months}) MONTH, '%Y%m')"""


FAULTS = (
    Fault(
        "value_and_volume_swapped",
        "Sales value and sales volume swapped, but not the CSO's own yearly changes",
        file=RETAIL_STAGING,
        edits=_swap(("RSM08C03", "RSM08C04")),
    ),
    Fault(
        "value_and_volume_swapped_everywhere",
        "Sales value and sales volume swapped in every column, so they still agree with each other",
        file=RETAIL_STAGING,
        edits=_swap(("RSM08C01", "RSM08C02"), ("RSM08C03", "RSM08C04"), ("RSM08C05", "RSM08C07"), ("RSM08C06", "RSM08C08")),
    ),
    Fault(
        "supermarket_figure_times_ten",
        "Latest supermarket volume multiplied by ten",
        raw_data_sql="""
            UPDATE raw_cso.raw_cso_rsi_2021_base SET RSM08C04 = CAST(CAST(RSM08C04 AS DOUBLE) * 10 AS VARCHAR)
            WHERE series_code = '4711' AND month_code = (SELECT max(month_code) FROM raw_cso.raw_cso_rsi_2021_base)""",
    ),
    Fault(
        "older_supermarket_figures_times_ten",
        "Supermarket value and volume for June 2019 both multiplied by ten in the older series",
        raw_data_sql="""
            UPDATE raw_cso.raw_cso_rsi_2015_base
            SET RSM05C03 = CAST(CAST(RSM05C03 AS DOUBLE) * 10 AS VARCHAR), RSM05C04 = CAST(CAST(RSM05C04 AS DOUBLE) * 10 AS VARCHAR)
            WHERE series_code = '4711' AND month_code = '201906'""",
    ),
    Fault(
        "join_removed",
        "2019 and 2020 left on the older series' own scale, not joined to the current one",
        file=RETAIL_JOIN,
        edits=(
            (" * c.value_unadj / p.value_unadj", ""),
            (" * c.volume_unadj / p.volume_unadj", ""),
            (" * c.value_sa / p.value_sa", ""),
            (" * c.volume_sa / p.volume_sa", ""),
        ),
    ),
    Fault(
        "years_2019_and_2020_dropped",
        "2019 and 2020 left out of the retail series altogether",
        file=RETAIL_UNIFIED,
        edits=(("    select * from older_series_2018_to_2020\n    union all\n", ""),),
    ),
    Fault(
        "shop_types_mixed_up",
        "Supermarkets labelled as specialised food shops, and the reverse",
        raw_data_sql="""
            UPDATE raw_cso.raw_cso_rsi_2021_base
            SET series_code = CASE series_code WHEN '4711' THEN 'X1360' ELSE '4711' END
            WHERE series_code IN ('4711', 'X1360')""",
    ),
    Fault(
        "seasonal_adjustment_ignored",
        "Unadjusted retail figures used in place of the seasonally adjusted ones",
        file=RETAIL_STAGING,
        edits=(
            ('try_cast(nullif(trim("RSM08C03"), \'\') as double) as value_index_sa', 'try_cast(nullif(trim("RSM08C01"), \'\') as double) as value_index_sa'),
            ('try_cast(nullif(trim("RSM08C04"), \'\') as double) as volume_index_sa', 'try_cast(nullif(trim("RSM08C02"), \'\') as double) as volume_index_sa'),
        ),
    ),
    Fault(
        "retail_dates_a_month_late",
        "Every current retail figure dated one month late",
        raw_data_sql=_shift_dates("raw_cso_rsi_2021_base", 1),
    ),
    Fault(
        "retail_month_missing",
        "One month of supermarket figures missing",
        raw_data_sql="DELETE FROM raw_cso.raw_cso_rsi_2021_base WHERE series_code = '4711' AND month_code = '202506'",
    ),
    Fault(
        "headline_uses_wrong_year",
        "The comparison with 2019 made against 2020 instead",
        file=RETAIL_MART,
        edits=(("'volume_index_sa_2021base', 'year(month_date) = 2019'", "'volume_index_sa_2021base', 'year(month_date) = 2020'"),),
    ),
    Fault(
        "all_items_used_as_food_prices",
        "Prices of all items set against retail sales in place of food prices",
        file=PRICE_VOLUME_MART,
        edits=(("where coicop_code = 'CP01'", "where coicop_code = 'CP00'"),),
    ),
    Fault(
        "food_price_times_ten",
        "One food price index multiplied by ten",
        raw_data_sql="""
            UPDATE raw_cso.raw_cso_cpi_food SET cpi_index_raw = CAST(CAST(cpi_index_raw AS DOUBLE) * 10 AS VARCHAR)
            WHERE series_code = 'CP011221' AND month_code = '202406'""",
    ),
    Fault(
        "wrong_start_month",
        "Price rises measured from January 2020 but labelled January 2019",
        file=PRICES_REBASED,
        edits=(("max(case when month_date = date '2019-01-01' then", "max(case when month_date = date '2020-01-01' then"),),
    ),
    Fault(
        "foods_ranked_against_their_own_parts",
        "Broad food groups ranked alongside the foods inside them",
        file=PRICES_REBASED,
        edits=(("        not exists (\n", "        true or not exists (\n"),),
    ),
    Fault(
        "ranking_upside_down",
        "Foods ranked from the smallest price rise to the biggest",
        file=RANKING_MART,
        edits=(
            (
                "partition by (is_leaf_food_item and has_full_2019_history)\n            order by cum_inflation_jan2019_to_latest_pct desc",
                "partition by (is_leaf_food_item and has_full_2019_history)\n            order by cum_inflation_jan2019_to_latest_pct asc",
            ),
        ),
    ),
    Fault(
        "sugar_missing",
        "Every sugar price missing from the download",
        raw_data_sql="DELETE FROM raw_cso.raw_cso_cpi_food WHERE series_code = 'CP01181'",
    ),
    Fault(
        "specialised_shops_missing",
        "Specialised food shops missing from both retail tables",
        raw_data_sql="""
            DELETE FROM raw_cso.raw_cso_rsi_2015_base WHERE series_code = 'X1360';
            DELETE FROM raw_cso.raw_cso_rsi_2021_base WHERE series_code = 'X1360'""",
    ),
    Fault(
        "only_longest_codes_ranked",
        "Only the foods with the longest codes ranked, which leaves out sugar, fish and milk",
        file=PRICES_REBASED,
        edits=((") and c1.coicop_code <> 'CP00' as is_leaf_food_item", ") and length(c1.coicop_code) = 8 as is_leaf_food_item"),),
    ),
    Fault(
        "price_change_from_wrong_year",
        "The price change shown beside sales measured from 2020 but labelled 2019",
        file=RETAIL_MART,
        edits=(("'food_cpi_dec2023_base', 'year(month_date) = 2019'", "'food_cpi_dec2023_base', 'year(month_date) = 2020'"),),
    ),
    Fault(
        "yearly_ranking_from_wrong_year",
        "The ranking on yearly averages measured from 2020 instead of 2019",
        file=RANKING_MART,
        edits=(("'f.cpi_index_dec2023_base', 'year(f.month_date) = 2019'", "'f.cpi_index_dec2023_base', 'year(f.month_date) = 2020'"),),
    ),
    Fault(
        "older_month_half_too_high",
        "Supermarket value and volume for June 2019 both 50% too high in the older series",
        raw_data_sql="""
            UPDATE raw_cso.raw_cso_rsi_2015_base
            SET RSM05C03 = CAST(CAST(RSM05C03 AS DOUBLE) * 1.5 AS VARCHAR), RSM05C04 = CAST(CAST(RSM05C04 AS DOUBLE) * 1.5 AS VARCHAR)
            WHERE series_code = '4711' AND month_code = '201906'""",
    ),
    Fault(
        "shop_types_mixed_up_in_both_tables",
        "Supermarkets and specialised food shops swapped in both retail tables, so the two still agree",
        raw_data_sql=_mix_shop_types("raw_cso_rsi_2015_base") + _mix_shop_types("raw_cso_rsi_2021_base"),
    ),
    Fault(
        "value_and_volume_swapped_in_older_series",
        "Sales value and sales volume swapped in the older series",
        file=OLDER_RETAIL_STAGING,
        edits=_swap(("RSM05C03", "RSM05C04"), ("RSM05C01", "RSM05C02")),
    ),
    Fault(
        "one_month_ten_percent_too_high",
        "Supermarket volume for May 2026 10% too high",
        raw_data_sql="""
            UPDATE raw_cso.raw_cso_rsi_2021_base SET RSM08C04 = CAST(CAST(RSM08C04 AS DOUBLE) * 1.1 AS VARCHAR)
            WHERE series_code = '4711' AND month_code = '202605'""",
    ),
    Fault(
        "food_names_mixed_up",
        "The names of lamb and beef swapped",
        raw_data_sql="""
            UPDATE raw_cso.raw_cso_cpi_food SET series_label = CASE series_code
                WHEN 'CP011223' THEN 'Meat of bovine animals, fresh, chilled or frozen'
                ELSE 'Meat of goats, lambs and sheep, fresh, chilled or frozen' END
            WHERE series_code IN ('CP011223', 'CP011221')""",
    ),
    Fault(
        "older_dates_a_month_late",
        "Every figure in the older retail series dated one month late",
        raw_data_sql=_shift_dates("raw_cso_rsi_2015_base", 1),
    ),
    Fault(
        "prices_a_month_late",
        "Every price dated one month late",
        raw_data_sql=_shift_dates("raw_cso_cpi_food", 1),
    ),
    Fault(
        "prices_a_month_early",
        "Every price dated one month early",
        raw_data_sql=_shift_dates("raw_cso_cpi_food", -1),
    ),
    Fault(
        "one_food_price_blank",
        "The price of lamb blank for one month",
        raw_data_sql="UPDATE raw_cso.raw_cso_cpi_food SET cpi_index_raw = '' WHERE series_code = 'CP011223' AND month_code = '202206'",
    ),
    Fault(
        "a_month_of_food_prices_blank",
        "Every food price blank for one month",
        raw_data_sql="UPDATE raw_cso.raw_cso_cpi_food SET cpi_index_raw = '' WHERE series_code <> 'CP00' AND month_code = '202206'",
    ),
    Fault(
        "unknown_food_added",
        "A food that isn't on the list of expected ones added to the price table",
        raw_data_sql="""
            INSERT INTO raw_cso.raw_cso_cpi_food
            SELECT * REPLACE ('CP01999' AS series_code, 'Something new' AS series_label) FROM raw_cso.raw_cso_cpi_food
            WHERE series_code = 'CP011223'""",
    ),
    Fault(
        "published_yearly_changes_blank",
        "The CSO's own yearly price changes all blank, so there's nothing to check ours against",
        raw_data_sql="UPDATE raw_cso.raw_cso_cpi_food SET cpi_yoy_raw = ''",
    ),
)
UNTOUCHED = Fault("untouched_copy", "Nothing")


def _plant(fault: Fault, copy: Path, database: Path) -> None:
    if fault.file:
        target = copy / fault.file
        text = target.read_text(encoding="utf-8")
        for find, replace in fault.edits:
            if find not in text:
                raise RuntimeError(f"{fault.name}: nothing to change, {find!r} isn't in {fault.file}")
            text = text.replace(find, replace)
        target.write_text(text, encoding="utf-8", newline="\n")
    if fault.raw_data_sql:
        con = duckdb.connect(str(database))
        try:
            rows_changed = con.execute(fault.raw_data_sql).fetchone()
        finally:
            con.close()
        if not rows_changed or not rows_changed[0]:
            raise RuntimeError(f"{fault.name}: the fault changed no rows")


def _build(fault: Fault, raw_database: Path) -> dict[str, object]:
    copy = FAULTS_DIR / fault.name
    for part in PROJECT_PARTS:
        source = ROOT / part
        if source.is_dir():
            shutil.copytree(source, copy / part)
        else:
            copy.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, copy / part)
    database = copy / "cso.duckdb"
    shutil.copy2(raw_database, database)
    _plant(fault, copy, database)

    env = dict(os.environ, CSO_DUCKDB_PATH=str(database), DBT_SEND_ANONYMOUS_USAGE_STATS="false")
    run = subprocess.run(
        [_dbt_executable(), "build", "--profiles-dir", "."], cwd=copy, env=env, capture_output=True, text=True, encoding="utf-8", check=False
    )
    results_file = copy / "target" / "run_results.json"
    if not results_file.exists():
        raise RuntimeError(f"{fault.name}: dbt didn't run.\n{run.stdout[-2000:]}\n{run.stderr[-2000:]}")
    results = json.loads(results_file.read_text(encoding="utf-8"))["results"]
    failed_tests = sorted(r["unique_id"].split(".")[2] for r in results if r["status"] == "fail")
    broken_models = sorted(r["unique_id"].split(".")[2] for r in results if r["status"] == "error")
    return {"exit_code": run.returncode, "failed_tests": failed_tests, "broken_models": broken_models, "results": len(results)}


def main() -> int:
    shutil.rmtree(FAULTS_DIR, ignore_errors=True)
    FAULTS_DIR.mkdir(parents=True)
    raw_database = FAULTS_DIR / "raw.duckdb"
    ingest_cso_sources(db_path=raw_database, mode="cache")

    print(f"Building an untouched copy and {len(FAULTS)} broken ones. This takes a few minutes.", flush=True)
    with ThreadPoolExecutor(max_workers=min(4, os.cpu_count() or 1)) as pool:
        outcomes = dict(zip((UNTOUCHED, *FAULTS), pool.map(lambda f: _build(f, raw_database), (UNTOUCHED, *FAULTS)), strict=True))

    untouched_passed = outcomes[UNTOUCHED]["exit_code"] == 0
    print(f"{'PASS' if untouched_passed else 'FAIL'}  untouched copy: {outcomes[UNTOUCHED]['results']} dbt steps")
    report = []
    for fault in FAULTS:
        outcome = outcomes[fault]
        # A fault only counts as caught if a test failed. A model that crashed proves nothing about the tests.
        caught = outcome["exit_code"] != 0 and bool(outcome["failed_tests"]) and not outcome["broken_models"]
        report.append(
            {"name": fault.name, "what_was_broken": fault.what_was_broken, "caught": caught, "caught_by": outcome["failed_tests"]}
        )
        print(f"{'CAUGHT' if caught else 'MISSED'}  {fault.what_was_broken}: {', '.join(outcome['failed_tests']) or 'no test failed'}")

    caught_total = sum(1 for r in report if r["caught"])
    summary = {
        "completed_at_utc": dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "untouched_copy_passed": untouched_passed,
        "faults_planted": len(FAULTS),
        "faults_caught": caught_total,
        "faults": report,
    }
    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    (ARTIFACTS_DIR / "fault_test_results.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(f"{caught_total} of {len(FAULTS)} faults caught")
    if untouched_passed and caught_total == len(FAULTS):
        shutil.rmtree(FAULTS_DIR, ignore_errors=True)
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
