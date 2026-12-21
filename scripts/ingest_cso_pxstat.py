"""Load three CSO open data tables (CPM24, RSM08, RSM05) into the DuckDB schema raw_cso, from the API or the saved extracts."""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import gzip
import hashlib
import itertools
import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import duckdb
import requests

ROOT = Path(__file__).resolve().parent.parent
EXTRACTS_DIR = ROOT / "data" / "cso_extracts"
DEFAULT_DB_PATH = ROOT / "data" / "warehouse" / "cso_grocery.duckdb"
DEFAULT_MANIFEST = ROOT / "artifacts" / "cso_ingest_manifest.json"

PXSTAT_BASE = "https://ws.cso.ie/public/api.restful/PxStat.Data.Cube_API.ReadDataset"
DATASET_LICENCE = "Creative Commons Attribution 4.0 International (CC BY 4.0), CSO Ireland"

CPI_TABLE = "CPM24"  # Consumer Price Index: https://data.cso.ie/table/CPM24
RETAIL_TABLE = "RSM08"  # Retail Sales Index, 2021 = 100: https://data.cso.ie/table/RSM08
OLDER_RETAIL_TABLE = "RSM05"  # Retail Sales Index, 2015 = 100, archived: https://data.cso.ie/table/RSM05

# NACE Rev. 2 grocery & retail comparison sectors tracked across RSM08 and RSM05
TRACKED_NACE_SECTORS: tuple[str, ...] = (
    "4711",   # Non-specialised stores with food, beverages or tobacco predominating (Supermarkets & Convenience)
    "X1340",  # Retail sale of food (4711, 4721 to 4729 combined)
    "X1360",  # Food, beverages and tobacco in specialised stores (4721 to 4729)
    "X1330",  # All retail businesses, excluding motor trades, automotive fuel and bars
    "V3970",  # All retail businesses
)


def _fetch_pxstat_json(table_id: str) -> dict[str, Any]:
    url = f"{PXSTAT_BASE}/{table_id}/JSON-stat/2.0/en"
    if shutil.which("curl.exe"):
        raw = subprocess.check_output(
            ["curl.exe", "-sSL", "--fail", "--retry", "3", "--ssl-no-revoke", url],
            text=True,
            encoding="utf-8",
        )
        return json.loads(raw)
    resp = requests.get(url, timeout=90)
    resp.raise_for_status()
    return resp.json()


def _ordered_dim_codes(dim_obj: dict[str, Any]) -> list[tuple[str, str]]:
    cat = dim_obj["category"]
    idx = cat["index"]
    labels = cat["label"]
    if isinstance(idx, list):
        codes = [str(c) for c in idx]
    else:
        codes = [str(k) for k, _ in sorted(idx.items(), key=lambda kv: int(kv[1]))]
    return [(c, str(labels.get(c, c))) for c in codes]


def _unpack_jsonstat_wide_by_stat(
    cube: dict[str, Any],
    *,
    table_id: str,
    min_ym: str = "201801",
    code_filter_fn=None,
) -> list[dict[str, Any]]:
    """Unpack a 3-dimensional JSON-stat 2.0 cube (STATISTIC, TLIST(M1), CATEGORY_DIM) into 1 row per (month, category)."""
    dim_ids = list(cube["id"])
    sizes = [int(x) for x in cube["size"]]
    if len(dim_ids) != 3:
        raise ValueError(f"Expected 3 dimensions in {table_id}, got {dim_ids}")

    dim_items = [_ordered_dim_codes(cube["dimension"][d]) for d in dim_ids]
    values = cube["value"]
    get_val = (lambda flat_i: values.get(str(flat_i))) if isinstance(values, dict) else (lambda flat_i: values[flat_i])

    stat_pos = dim_ids.index("STATISTIC")
    time_pos = next(i for i, d in enumerate(dim_ids) if "TLIST" in d)
    cat_pos = next(i for i in range(3) if i not in (stat_pos, time_pos))

    grouped: dict[tuple[str, str], dict[str, Any]] = {}
    strides = [sizes[1] * sizes[2], sizes[2], 1]

    for idxs in itertools.product(range(sizes[0]), range(sizes[1]), range(sizes[2])):
        ym_code, ym_label = dim_items[time_pos][idxs[time_pos]]
        if ym_code < min_ym:
            continue
        cat_code, cat_label = dim_items[cat_pos][idxs[cat_pos]]
        if code_filter_fn is not None and not code_filter_fn(cat_code):
            continue

        stat_code, _ = dim_items[stat_pos][idxs[stat_pos]]
        flat_idx = idxs[0] * strides[0] + idxs[1] * strides[1] + idxs[2] * strides[2]
        val = get_val(flat_idx)

        key = (ym_code, cat_code)
        rec = grouped.get(key)
        if rec is None:
            rec = {
                "cso_table_id": table_id,
                "cso_published_updated_utc": str(cube.get("updated", "")),
                "month_code": ym_code,
                "month_label": ym_label,
                "series_code": cat_code,
                "series_label": cat_label,
            }
            grouped[key] = rec
        rec[stat_code] = "" if val is None else str(val)

    return [grouped[k] for k in sorted(grouped)]


def _write_gz_csv(path: Path, fieldnames: list[str], rows: list[dict[str, Any]]) -> dict[str, Any]:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with gzip.open(tmp, "wt", encoding="utf-8", newline="", compresslevel=6) as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    tmp.replace(path)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return {
        "file": path.name,
        "rows": len(rows),
        "gz_bytes": path.stat().st_size,
        "gz_sha256": digest,
        "columns": fieldnames,
    }


def _read_gz_csv(path: Path) -> list[dict[str, Any]]:
    with gzip.open(path, "rt", encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def ingest_cso_sources(
    *,
    db_path: Path = DEFAULT_DB_PATH,
    extracts_dir: Path = EXTRACTS_DIR,
    manifest_path: Path = DEFAULT_MANIFEST,
    mode: str = "auto",
) -> dict[str, Any]:
    """
    Fill the raw tables `raw_cso_cpi_food` (CPM24), `raw_cso_rsi_2021_base` (RSM08) and `raw_cso_rsi_2015_base` (RSM05).

    Modes:
      - 'live': fetch the tables from the CSO's API and replace the saved extracts in data/cso_extracts
      - 'cache': load the saved extracts, after checking their SHA-256 digests. No network calls
      - 'auto': use the saved extracts if they are there, otherwise fetch live
    """
    cpi_gz = extracts_dir / "raw_cso_cpi_food.csv.gz"
    rsm08_gz = extracts_dir / "raw_cso_rsi_2021_base.csv.gz"
    rsm05_gz = extracts_dir / "raw_cso_rsi_2015_base.csv.gz"

    cpi_cols = [
        "cso_table_id",
        "cso_published_updated_utc",
        "month_code",
        "month_label",
        "series_code",
        "series_label",
        "cpi_index_raw",
        "cpi_mom_raw",
        "cpi_yoy_raw",
    ]
    rsm08_cols = [
        "cso_table_id",
        "cso_published_updated_utc",
        "month_code",
        "month_label",
        "series_code",
        "series_label",
        "RSM08C01",
        "RSM08C02",
        "RSM08C03",
        "RSM08C04",
        "RSM08C05",
        "RSM08C06",
        "RSM08C07",
        "RSM08C08",
    ]
    rsm05_cols = [
        "cso_table_id",
        "cso_published_updated_utc",
        "month_code",
        "month_label",
        "series_code",
        "series_label",
        "RSM05C01",
        "RSM05C02",
        "RSM05C03",
        "RSM05C04",
    ]

    cache_ready = cpi_gz.exists() and rsm08_gz.exists() and rsm05_gz.exists() and manifest_path.exists()
    use_live = mode == "live" or (mode == "auto" and not cache_ready)

    if use_live:
        cpi_cube = _fetch_pxstat_json(CPI_TABLE)
        raw_cpi_rows = _unpack_jsonstat_wide_by_stat(
            cpi_cube,
            table_id=CPI_TABLE,
            min_ym="201801",
            code_filter_fn=lambda c: c == "CP00" or c.startswith("CP01"),
        )
        cpi_rows = [
            {
                "cso_table_id": r["cso_table_id"],
                "cso_published_updated_utc": r["cso_published_updated_utc"],
                "month_code": r["month_code"],
                "month_label": r["month_label"],
                "series_code": r["series_code"],
                "series_label": r["series_label"],
                "cpi_index_raw": r.get(f"{CPI_TABLE}C01", ""),
                "cpi_mom_raw": r.get(f"{CPI_TABLE}C02", ""),
                "cpi_yoy_raw": r.get(f"{CPI_TABLE}C03", ""),
            }
            for r in raw_cpi_rows
        ]
        rsm08_cube = _fetch_pxstat_json(RETAIL_TABLE)
        rsm08_rows = _unpack_jsonstat_wide_by_stat(
            rsm08_cube,
            table_id=RETAIL_TABLE,
            min_ym="202101",
            code_filter_fn=lambda c: c in TRACKED_NACE_SECTORS,
        )
        rsm05_cube = _fetch_pxstat_json(OLDER_RETAIL_TABLE)
        rsm05_rows = _unpack_jsonstat_wide_by_stat(
            rsm05_cube,
            table_id=OLDER_RETAIL_TABLE,
            min_ym="201801",
            code_filter_fn=lambda c: c in TRACKED_NACE_SECTORS,
        )

        m_cpi = _write_gz_csv(cpi_gz, cpi_cols, cpi_rows)
        m_rsm08 = _write_gz_csv(rsm08_gz, rsm08_cols, rsm08_rows)
        m_rsm05 = _write_gz_csv(rsm05_gz, rsm05_cols, rsm05_rows)

        manifest = {
            "generated_at_utc": dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "source_portal": "https://data.cso.ie/",
            "pxstat_api_base": PXSTAT_BASE,
            "licence": DATASET_LICENCE,
            "cubes": {
                CPI_TABLE: {
                    "link": f"https://data.cso.ie/table/{CPI_TABLE}",
                    "title": str(cpi_cube.get("label", "")),
                    "cso_updated_utc": str(cpi_cube.get("updated", "")),
                    "min_month": cpi_rows[0]["month_code"],
                    "max_month": cpi_rows[-1]["month_code"],
                    **m_cpi,
                },
                RETAIL_TABLE: {
                    "link": f"https://data.cso.ie/table/{RETAIL_TABLE}",
                    "title": str(rsm08_cube.get("label", "")),
                    "cso_updated_utc": str(rsm08_cube.get("updated", "")),
                    "min_month": rsm08_rows[0]["month_code"],
                    "max_month": rsm08_rows[-1]["month_code"],
                    **m_rsm08,
                },
                OLDER_RETAIL_TABLE: {
                    "link": f"https://data.cso.ie/table/{OLDER_RETAIL_TABLE}",
                    "title": str(rsm05_cube.get("label", "")),
                    "cso_updated_utc": str(rsm05_cube.get("updated", "")),
                    "min_month": rsm05_rows[0]["month_code"],
                    "max_month": rsm05_rows[-1]["month_code"],
                    **m_rsm05,
                },
            },
        }
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    else:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        for cube_key, gz_file in ((CPI_TABLE, cpi_gz), (RETAIL_TABLE, rsm08_gz), (OLDER_RETAIL_TABLE, rsm05_gz)):
            actual_sha = hashlib.sha256(gz_file.read_bytes()).hexdigest()
            expected_sha = manifest["cubes"][cube_key]["gz_sha256"]
            if actual_sha != expected_sha:
                raise RuntimeError(f"SHA-256 mismatch on {gz_file.name}: expected {expected_sha}, got {actual_sha}")

    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(db_path))
    try:
        con.execute("CREATE SCHEMA IF NOT EXISTS raw_cso")
        for tbl_name, gz_file in (
            ("raw_cso_cpi_food", cpi_gz),
            ("raw_cso_rsi_2021_base", rsm08_gz),
            ("raw_cso_rsi_2015_base", rsm05_gz),
        ):
            posix_p = gz_file.resolve().as_posix()
            con.execute(
                f"""
                CREATE OR REPLACE TABLE raw_cso.{tbl_name} AS
                SELECT
                    *,
                    CURRENT_TIMESTAMP AS _ingested_at_utc
                FROM read_csv('{posix_p}', header = true, all_varchar = true)
                """
            )
    finally:
        con.close()

    return {**manifest, "loaded_from": "live" if use_live else "saved extract"}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Load the CSO tables into the DuckDB schema raw_cso.")
    parser.add_argument(
        "--mode",
        choices=("auto", "live", "cache"),
        default="auto",
        help="live fetches from the CSO; cache checks and loads the saved extracts; auto prefers the saved extracts",
    )
    parser.add_argument("--db-path", type=Path, default=DEFAULT_DB_PATH)
    args = parser.parse_args(argv)
    m = ingest_cso_sources(db_path=args.db_path, mode=args.mode)
    print(f"Loaded CSO tables into {args.db_path.name} from the {m['loaded_from']}:")
    for table, c in m["cubes"].items():
        print(f"  {table}: {c['rows']:,} rows, {c['min_month']} to {c['max_month']}, published {c['cso_updated_utc'][:10]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
