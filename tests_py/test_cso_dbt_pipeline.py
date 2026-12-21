"""Checks that need more than SQL: stale data, a revised figure, an incremental run, and the README against the results.

Run `python scripts/build_all.py` and `python scripts/export_findings_and_charts.py` first. Each test works on a copy of
that database and takes its expected values from it, so they hold for any CSO release. The exception is marked
`saved_extract`: it compares the README with the CSO data saved in this repo. After a live refresh, leave it out with
`pytest -m "not saved_extract"` until the README is updated.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import build_all
import duckdb
import pytest

ROOT = Path(__file__).resolve().parent.parent
ARTIFACTS = ROOT / "artifacts"
DB_PATH = ROOT / "data" / "warehouse" / "cso_grocery.duckdb"


def _json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _copy_database(folder: Path) -> Path:
    assert DB_PATH.exists(), "Run python scripts/build_all.py first"
    return Path(shutil.copy2(DB_PATH, folder / "copy.duckdb"))


def _dbt(database: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[bytes]:
    command = [build_all._dbt_executable(), *args, "--profiles-dir", ".", "--target-path", str(database.parent / "target")]
    return subprocess.run(command, cwd=ROOT, env=dict(os.environ, CSO_DUCKDB_PATH=str(database)), check=check)


def _change(database: Path, sql: str, params: list[object] | None = None) -> None:
    con = duckdb.connect(str(database))
    try:
        assert con.execute(sql, params or []).fetchone()[0] > 0, "the change touched no rows"
    finally:
        con.close()


def _all(database: Path, sql: str, params: list[object] | None = None) -> list[tuple]:
    con = duckdb.connect(str(database), read_only=True)
    try:
        return con.execute(sql, params or []).fetchall()
    finally:
        con.close()


def test_saved_extracts_match_their_digests() -> None:
    for table, cube in _json(ARTIFACTS / "cso_ingest_manifest.json")["cubes"].items():
        saved = ROOT / "data" / "cso_extracts" / cube["file"]
        assert hashlib.sha256(saved.read_bytes()).hexdigest() == cube["gz_sha256"], table


def test_build_summary_repeats_what_dbt_reported() -> None:
    summary = _json(ARTIFACTS / "dbt_run_summary.json")
    tests = [k for k in _json(ROOT / "target" / "manifest.json")["nodes"] if k.startswith("test.cso_grocery_inflation.")]
    assert summary["data_tests_passed"] == summary["data_tests_total"] == len(tests)
    assert summary["models_count"] == len(list((ROOT / "models").rglob("*.sql")))
    freshness = {r["unique_id"].split(".")[-1]: r["status"] for r in _json(ROOT / "target" / "sources.json")["results"]}
    assert summary["freshness"]["dbt_status"] == freshness


def test_stale_data_stops_a_live_build_but_only_warns_for_the_saved_extracts(tmp_path: Path, monkeypatch) -> None:
    database = _copy_database(tmp_path)
    _change(database, "UPDATE raw_cso.raw_cso_cpi_food SET cso_published_updated_utc = '2020-01-01T11:00:00.000Z'")
    assert _dbt(database, "source", "freshness", check=False).returncode != 0
    dbt_result = _json(tmp_path / "target" / "sources.json")

    monkeypatch.setattr(build_all, "_run_cmd", lambda *args, **kwargs: None)
    monkeypatch.setattr(build_all, "_read_target", lambda name: dbt_result)
    saved = build_all.check_freshness("dbt", loaded_from="saved extract")
    assert saved["dbt_status"]["raw_cso_cpi_food"] == saved["worst_status"] == "error"
    with pytest.raises(RuntimeError, match="too old"):
        build_all.check_freshness("dbt", loaded_from="live")


def test_snapshot_keeps_both_versions_when_a_figure_is_changed(tmp_path: Path) -> None:
    """A made-up revision, because no real one has been captured yet: add 0.85 to the latest supermarket volume."""
    database = _copy_database(tmp_path)
    month, before = _all(
        database, "SELECT month_code, RSM08C04 FROM raw_cso.raw_cso_rsi_2021_base WHERE series_code = '4711' ORDER BY 1 DESC LIMIT 1"
    )[0]
    after = round(float(before) + 0.85, 2)
    _change(
        database,
        "UPDATE raw_cso.raw_cso_rsi_2021_base SET RSM08C04 = ? WHERE series_code = '4711' AND month_code = ?",
        [str(after), month],
    )
    _dbt(database, "build", "--select", "snp_cso__retail_sales_revisions+", "--exclude-resource-type", "test")

    versions = _all(
        database,
        """
        SELECT volume_index_sa, dbt_valid_to IS NULL FROM snapshots.snp_cso__retail_sales_revisions
        WHERE rsi_sector_month_key = ? ORDER BY dbt_valid_from
        """,
        [f"4711|{month}"],
    )
    assert versions == [(float(before), False), (after, True)]
    in_mart = _all(database, "SELECT volume_index_sa_2021base FROM mart_grocery_price_vs_volume WHERE rsi_sector_month_key = ?", [f"4711|{month}"])
    assert in_mart == [(after,)]


def test_incremental_run_redoes_the_latest_four_months_and_nothing_older(tmp_path: Path) -> None:
    database = _copy_database(tmp_path)
    count = "SELECT count(*), count(DISTINCT cpi_series_month_key) FROM fct_food_inflation_monthly"
    rows_before = _all(database, count)
    inside, outside = _all(
        database,
        """
        SELECT strftime(max(month_date) - INTERVAL 3 MONTH, '%Y%m'), strftime(max(month_date) - INTERVAL 4 MONTH, '%Y%m')
        FROM fct_food_inflation_monthly
        """,
    )[0]
    index = "SELECT cpi_index_dec2023_base FROM fct_food_inflation_monthly WHERE cpi_series_month_key = ?"
    inside_before, outside_before = (_all(database, index, [f"CP01|{month}"])[0][0] for month in (inside, outside))
    _change(
        database,
        """
        UPDATE raw_cso.raw_cso_cpi_food SET cpi_index_raw = CAST(CAST(cpi_index_raw AS DOUBLE) + 1.5 AS VARCHAR)
        WHERE series_code = 'CP01' AND month_code IN (?, ?)
        """,
        [inside, outside],
    )
    _dbt(database, "run", "--select", "fct_food_inflation_monthly")

    assert _all(database, count) == rows_before
    assert _all(database, index, [f"CP01|{inside}"])[0][0] == pytest.approx(inside_before + 1.5)
    assert _all(database, index, [f"CP01|{outside}"])[0][0] == outside_before


def test_a_correction_to_an_older_month_is_noticed_and_a_full_rebuild_puts_it_right(tmp_path: Path) -> None:
    database = _copy_database(tmp_path)
    _change(
        database,
        """
        UPDATE raw_cso.raw_cso_cpi_food SET cpi_index_raw = CAST(CAST(cpi_index_raw AS DOUBLE) + 5 AS VARCHAR)
        WHERE series_code = 'CP011223' AND month_code = '201906'
        """,
    )
    rebuild = ("run", "--select", "fct_food_inflation_monthly")
    compare = ("test", "--select", "assert_price_table_matches_cso_table")
    _dbt(database, *rebuild)
    assert _dbt(database, *compare, check=False).returncode == 1
    _dbt(database, *rebuild, "--full-refresh")
    assert _dbt(database, *compare, check=False).returncode == 0


@pytest.mark.parametrize("case", ["one food loses a month", "every food loses a month", "a new month arrives as an older one is withdrawn"])
def test_foods_with_a_gap_in_their_history_are_not_ranked(tmp_path: Path, case: str) -> None:
    database = _copy_database(tmp_path)
    lamb = "SELECT has_full_2019_history, rank_within_leaf_items, populated_months FROM mart_food_category_surge_ranking WHERE coicop_code = 'CP011223'"
    ranked = "SELECT count(rank_within_leaf_items) FROM mart_food_category_surge_ranking"
    months_before, ranked_before = _all(database, lamb)[0][2], _all(database, ranked)[0][0]
    latest, two_back, three_back, following = _all(
        database,
        """
        SELECT strftime(m, '%Y%m'), strftime(m - INTERVAL 2 MONTH, '%Y%m'), strftime(m - INTERVAL 3 MONTH, '%Y%m'), strftime(m + INTERVAL 1 MONTH, '%Y%m')
        FROM (SELECT max(month_date) AS m FROM fct_food_inflation_monthly)
        """,
    )[0]
    blank = "UPDATE raw_cso.raw_cso_cpi_food SET cpi_index_raw = '' WHERE month_code = ?"
    if case == "one food loses a month":
        _change(database, blank + " AND series_code = 'CP011223'", [two_back])
        expected_months, expected_ranked = months_before - 1, ranked_before - 1
    elif case == "every food loses a month":
        _change(database, blank, [two_back])
        expected_months, expected_ranked = months_before - 1, 0
    else:
        _change(database, blank + " AND series_code = 'CP011223'", [three_back])
        _change(
            database,
            "INSERT INTO raw_cso.raw_cso_cpi_food SELECT * REPLACE (? AS month_code) FROM raw_cso.raw_cso_cpi_food WHERE month_code = ?",
            [following, latest],
        )
        expected_months, expected_ranked = months_before, ranked_before - 1

    _dbt(database, "run", "--select", "int_cso__cpi_rebased", "fct_food_inflation_monthly", "mart_food_category_surge_ranking")
    assert _all(database, lamb) == [(False, None, expected_months)]
    assert _all(database, ranked) == [(expected_ranked,)]


@pytest.mark.saved_extract
def test_readme_figures_match_the_saved_extract() -> None:
    """Every figure in the README's answer, tables and checks. Applies only to the CSO data saved in this repo."""
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    lines = readme.splitlines()
    findings, summary = _json(ARTIFACTS / "inflation_volume_findings.json"), _json(ARTIFACTS / "dbt_run_summary.json")
    faults = _json(ARTIFACTS / "fault_test_results.json")

    def day(iso: str) -> str:
        return f"{int(iso[8:10])} {dt.date.fromisoformat(iso[:10]):%B %Y}"

    def row(start: str) -> str:
        return next(line for line in lines if line.startswith(start))

    all_items, food = findings["all_prices_and_food_prices"]
    timing = findings["supermarkets_and_food_prices"]
    top_five = findings["fastest_rising_foods"][:5]
    in_text = [
        f"Lamb, sheep and goat meat rose fastest, by {top_five[0]['cum_inflation_jan2019_to_latest_pct']:.1f}%",
        f"then sugar, by {top_five[1]['cum_inflation_jan2019_to_latest_pct']:.1f}%",
        f"Food and non-alcoholic drinks together rose {food['cum_inflation_jan2019_to_latest_pct']:.1f}%",
        f"{all_items['cum_inflation_jan2019_to_latest_pct']:.1f}%",
        f"food and drink prices rose {timing['food_price_change_december_2021_to_december_2023_pct']:.1f}%",
        f"slipped {-timing['volume_change_december_2021_to_december_2023_pct']:.1f}%",
        f"runs {summary['data_tests_total']} tests, and they caught all {faults['faults_planted']} mistakes",
        f"{summary['data_tests_total']} dbt tests",
        f"{summary['data_tests_custom_sql']} of them custom SQL",
        f"{faults['faults_caught']} of {faults['faults_planted']} planted faults caught",
        f"top five of {findings['series']['ranked_foods']} detailed food and non-alcoholic drink categories",
        day(summary["freshness"]["too_old_from"]),
        *(day(r["published"]) for r in findings["cso_releases"] if r["cso_table_id"] != "RSM05"),
    ]
    assert [text for text in in_text if text not in readme] == []
    # Most of the fall came before food prices took off, and no revision has been captured
    assert timing["volume_index_first_half_of_2021"] - timing["volume_index_december_2021"] > 3 * (
        timing["volume_index_december_2021"] - timing["volume_index_december_2023"]
    )
    assert findings["snapshot"]["revised_figures_captured"] == 0 and "None has been captured yet" in readme

    names = {
        "CP011223": "Lamb, sheep and goat meat",
        "CP01181": "Sugar",
        "CP01133": "Fish preparations",
        "CP011221": "Beef and veal",
        "CP01141": "Raw and whole milk",
    }
    for item in top_five:
        cells = [c.strip() for c in row(f"| {item['place']} |").strip("|").split("|")]
        assert cells[1:] == [names[item["coicop_code"]], f"{item['cum_inflation_jan2019_to_latest_pct']:.1f}%"]
    assert "fish preparations drop to 13th and the other four take the top four places" in readme
    assert [(i["coicop_label"], i["place_on_yearly_averages"]) for i in top_five][2] == ("Fish preparations", 13)
    assert sorted(i["place_on_yearly_averages"] for i in top_five) == [1, 2, 3, 4, 13]

    sectors = {r["nace_sector_code"]: r for r in findings["retail_vs_2019_and_2021"]}
    for start, code in (("| Supermarkets", "4711"), ("| Specialised", "X1360")):
        cells = [c.strip() for c in row(start).strip("|").split("|")]
        assert cells[1:] == [f"{sectors[code][f'volume_change_vs_{year}_pct']:+.0f}%" for year in (2019, 2021)]
    cells = [c.strip() for c in row("| *Food and non-alcoholic drink prices").strip("|").split("|")]
    assert cells[1:] == [f"*{sectors['4711'][f'food_price_change_vs_{year}_pct']:+.0f}%*" for year in (2019, 2021)]
    for code in ("4711", "X1360"):
        assert f"{abs(sectors[code]['series_gap_volume_2023_pct']):.1f}%" in readme


def test_no_email_addresses_or_local_paths_in_the_repo() -> None:
    patterns = (re.compile(r"[\w.%+-]+@[\w.-]+\.[a-z]{2,}", re.I), re.compile(r"[a-z]:\\Users\\", re.I))
    folders = (".github", "artifacts", "macros", "models", "scripts", "snapshots", "tests", "tests_py")
    files = [p for f in folders for p in (ROOT / f).rglob("*") if p.is_file() and p.suffix != ".pyc"]
    files += [p for p in ROOT.iterdir() if p.suffix in {".md", ".toml", ".yml"} and not p.name.startswith(".")]
    assert len(files) > 30
    found = [str(p.relative_to(ROOT)) for p in files if any(rx.search(p.read_text(encoding="utf-8")) for rx in patterns)]
    assert found == []
