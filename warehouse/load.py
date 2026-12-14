"""Build the warehouse: python -m warehouse.load --backend duckdb|snowflake

Steps: rebuild the landing tables from the GST project's files, build dimensions, facts and views,
then run the data checks. Safe to run again at any time (every run rebuilds from scratch).
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from . import extract
from .backends import Backend, make_backend
from .checks import format_results, hard_failures, run_checks
from .config import DEFAULT_DUCKDB_PATH, SQL_DIR, project_dir

# Landing tables, in the order they are filled.
LANDING_TABLES = [
    "calendar_month",
    "gst_national_monthly",
    "gst_state_monthly",
    "eway_bills_monthly",
    "forecast_log",
    "forecast_scores",
    "backtest_surprise",
    "events",
    "state_region",
]
MODEL_SCRIPTS = ["20_dimensions.sql", "30_facts.sql", "40_views.sql"]


def build(backend: Backend, project: Path, log=print) -> dict[str, int]:
    """Run the whole build on an open backend. Returns row counts for the landing tables."""
    log(f"Reading files from {project}")
    frames = extract.extract_all(project)

    log("Creating landing tables")
    backend.run_script((SQL_DIR / "10_landing.sql").read_text(encoding="utf-8"))
    counts: dict[str, int] = {}
    for table in LANDING_TABLES:
        df = frames[table]
        backend.insert_frame("landing", table, df)
        counts[table] = len(df)
        log(f"  landing.{table}: {len(df):,} rows")

    for script in MODEL_SCRIPTS:
        log(f"Running {script}")
        backend.run_script((SQL_DIR / script).read_text(encoding="utf-8"))
    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Load the GST project's outputs into a warehouse.")
    parser.add_argument("--backend", choices=["duckdb", "snowflake"], default="duckdb")
    parser.add_argument("--db", default=str(DEFAULT_DUCKDB_PATH), help="DuckDB file (duckdb backend only)")
    parser.add_argument("--project-dir", default=None, help="IN-GSTNowcast folder (default: GST_PROJECT_DIR)")
    args = parser.parse_args(argv)

    project = Path(args.project_dir) if args.project_dir else project_dir()
    if not (project / "data/clean/gst_national_monthly.csv").exists():
        print(f"Cannot find the GST project data under {project}. Set GST_PROJECT_DIR or use --project-dir.")
        return 2

    started = time.time()
    backend = make_backend(args.backend, args.db)
    try:
        build(backend, project)
        print("Running data checks")
        results = run_checks(backend)
        print(format_results(results))
        bad = hard_failures(results)
        fresh = backend.query("select * from analytics.v_data_freshness")
        print("Freshness:", fresh.iloc[0].to_dict())
    finally:
        backend.close()

    print(f"Done in {time.time() - started:.1f}s on {args.backend}.")
    if bad:
        print(f"{len(bad)} hard check(s) failed.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
