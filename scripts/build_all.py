"""Build everything from a clean clone: load the CSO tables, check freshness, run dbt build and tests, write the dbt docs."""
from __future__ import annotations

import argparse
import datetime as dt
import importlib.metadata
import json
import shutil
import subprocess
import sys
from pathlib import Path

import duckdb
from ingest_cso_pxstat import ingest_cso_sources

ROOT = Path(__file__).resolve().parent.parent
ARTIFACTS_DIR = ROOT / "artifacts"
FRESHNESS_ORDER = ("pass", "warn", "error", "runtime error")


def _dbt_executable() -> str:
    venv_dbt = ROOT / ".venv" / ("Scripts" if sys.platform == "win32" else "bin") / (
        "dbt.exe" if sys.platform == "win32" else "dbt"
    )
    if venv_dbt.exists():
        return str(venv_dbt)
    found = shutil.which("dbt")
    if found:
        return found
    raise FileNotFoundError("Could not locate `dbt` executable on PATH or in .venv")


def _run_cmd(cmd: list[str], *, check: bool = True) -> subprocess.CompletedProcess[bytes]:
    print("RUN:", " ".join(cmd), flush=True)
    return subprocess.run(cmd, cwd=str(ROOT), check=check)


def _read_target(name: str) -> dict[str, object]:
    return json.loads((ROOT / "target" / name).read_text(encoding="utf-8"))


def summarise_freshness(sources: dict[str, object], *, loaded_from: str) -> dict[str, object]:
    """Report dbt's freshness result as it is, and decide whether stale data should stop this build.

    Data fetched live has to be fresh. The saved extracts only get older, which says nothing about the code, so for
    them stale data is reported as a warning and the build carries on.
    """
    results = sources["results"]
    statuses = {r["unique_id"].split(".")[-1]: r["status"] for r in results}
    # dbt gives no thresholds for a source whose check crashed, and no limit date can be worked out for it
    dated = [r for r in results if r.get("max_loaded_at")]
    limits = [
        dt.datetime.fromisoformat(r["max_loaded_at"].replace("Z", "+00:00"))
        + dt.timedelta(**{f"{r['criteria']['error_after']['period']}s": r["criteria"]["error_after"]["count"]})
        for r in dated
    ]
    worst = max(statuses.values(), key=FRESHNESS_ORDER.index)
    return {
        "measured_from": "the time the CSO published each table",
        "dbt_status": statuses,
        "worst_status": worst,
        "data_loaded_from": loaded_from,
        "stale_data_stops_this_build": loaded_from == "live",
        "too_old_from": min(limits).date().isoformat() if limits else None,
    }


def check_freshness(dbt_bin: str, *, loaded_from: str) -> dict[str, object]:
    _run_cmd([dbt_bin, "source", "freshness", "--profiles-dir", "."], check=False)
    freshness = summarise_freshness(_read_target("sources.json"), loaded_from=loaded_from)
    if freshness["worst_status"] in ("error", "runtime error"):
        message = f"dbt's freshness check says the data is too old: {freshness['dbt_status']}"
        if freshness["stale_data_stops_this_build"]:
            raise RuntimeError(message)
        print(f"WARNING: {message}. This build uses the saved extracts, so it carries on.", flush=True)
    return freshness


def build_all(*, ingest_mode: str = "auto", full_refresh: bool = False) -> dict[str, object]:
    manifest = ingest_cso_sources(mode=ingest_mode)
    dbt_bin = _dbt_executable()
    freshness = check_freshness(dbt_bin, loaded_from=str(manifest["loaded_from"]))

    build_cmd = [dbt_bin, "build", "--profiles-dir", "."]
    if full_refresh:
        build_cmd.append("--full-refresh")
    _run_cmd(build_cmd)

    # The first build of an empty database creates the incremental table. Run it again so the incremental path is used too
    _run_cmd([dbt_bin, "run", "--profiles-dir", ".", "--select", "fct_food_inflation_monthly"])
    _run_cmd([dbt_bin, "test", "--profiles-dir", "."])
    test_results = _read_target("run_results.json")["results"]  # `dbt docs generate` overwrites this file
    _run_cmd([dbt_bin, "docs", "generate", "--static", "--profiles-dir", "."])

    dbt_manifest = _read_target("manifest.json")
    nodes = [n for n in dbt_manifest["nodes"].values() if n["package_name"] == "cso_grocery_inflation"]
    models = [n for n in nodes if n["resource_type"] == "model"]
    tests = [n for n in nodes if n["resource_type"] == "test"]
    tests_passed = sum(1 for r in test_results if r["status"] == "pass")
    static_docs = ROOT / "target" / "static_index.html"

    summary = {
        "completed_at_utc": dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "dbt_version": dbt_manifest["metadata"]["dbt_version"],
        "dbt_duckdb_version": importlib.metadata.version("dbt-duckdb"),
        "duckdb_version": duckdb.__version__,
        "freshness": freshness,
        "models_count": len(models),
        "models_by_materialization": {
            mat: sum(1 for m in models if m["config"]["materialized"] == mat) for mat in ("view", "table", "incremental")
        },
        "snapshots_count": sum(1 for n in nodes if n["resource_type"] == "snapshot"),
        "data_tests_total": len(tests),
        "data_tests_generic": sum(1 for t in tests if t.get("test_metadata")),
        "data_tests_custom_sql": sum(1 for t in tests if not t.get("test_metadata")),
        "data_tests_passed": tests_passed,
        "all_tests_passed": tests_passed == len(test_results) == len(tests),
        "static_docs_generated": static_docs.exists(),
    }
    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    (ARTIFACTS_DIR / "dbt_run_summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print("BUILD SUMMARY:", json.dumps(summary, indent=2))

    if manifest["loaded_from"] == "live":
        import export_findings_and_charts

        export_findings_and_charts.main()

    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the whole project: CSO tables, dbt models, tests and docs.")
    parser.add_argument(
        "--mode",
        choices=("auto", "live", "cache"),
        default="auto",
        help="live fetches from the CSO; cache uses the saved extracts; auto prefers the saved extracts",
    )
    parser.add_argument(
        "--full-refresh",
        action="store_true",
        help="Rebuild the incremental table from scratch, for example after a change to its SQL.",
    )
    args = parser.parse_args(argv)
    build_all(ingest_mode=args.mode, full_refresh=args.full_refresh)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
