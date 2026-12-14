"""Write the analytics views to CSV files, for tools that cannot connect to the warehouse.

Tableau Public, for example, reads files but cannot connect to Snowflake.
    python -m warehouse.export --backend duckdb
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .backends import make_backend
from .config import DEFAULT_DUCKDB_PATH, EXPORT_DIR

VIEWS = [
    "v_national_monthly",
    "v_fiscal_year_totals",
    "v_state_growth",
    "v_state_latest",
    "v_forecast_vs_actual",
    "v_model_scoreboard",
    "v_backtest_tracker",
    "v_error_alerts",
    "v_forecast_ladder",
    "v_data_freshness",
]


def export_views(backend, out_dir: Path) -> dict[str, int]:
    out_dir.mkdir(parents=True, exist_ok=True)
    counts = {}
    for view in VIEWS:
        df = backend.query(f"select * from analytics.{view}")
        df.to_csv(out_dir / f"{view}.csv", index=False)
        counts[view] = len(df)
    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export analytics views to CSV.")
    parser.add_argument("--backend", choices=["duckdb", "snowflake"], default="duckdb")
    parser.add_argument("--db", default=str(DEFAULT_DUCKDB_PATH))
    parser.add_argument("--out", default=str(EXPORT_DIR))
    args = parser.parse_args(argv)
    backend = make_backend(args.backend, args.db)
    try:
        counts = export_views(backend, Path(args.out))
    finally:
        backend.close()
    for view, n in counts.items():
        print(f"  {view}.csv: {n:,} rows")
    return 0


if __name__ == "__main__":
    sys.exit(main())
