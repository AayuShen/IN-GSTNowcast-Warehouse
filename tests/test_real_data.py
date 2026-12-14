"""Runs the whole build on the real IN-GSTNowcast files, if they are on this computer. Skipped otherwise."""
from __future__ import annotations

import pandas as pd
import pytest

from warehouse.backends import DuckDBBackend
from warehouse.checks import format_results, hard_failures, run_checks
from warehouse.config import project_dir
from warehouse.load import build

PROJECT = project_dir()
pytestmark = pytest.mark.skipif(
    not (PROJECT / "data/clean/gst_national_monthly.csv").exists(),
    reason="IN-GSTNowcast project not found (set GST_PROJECT_DIR)",
)


@pytest.fixture(scope="module")
def real():
    backend = DuckDBBackend(None)
    counts = build(backend, PROJECT, log=lambda *_: None)
    yield backend, counts
    backend.close()


def test_real_data_passes_every_hard_check(real):
    backend, _ = real
    results = run_checks(backend)
    assert not hard_failures(results), "\n" + format_results(results)


def test_row_counts_match_the_source_files(real):
    backend, counts = real
    national = pd.read_csv(PROJECT / "data/clean/gst_national_monthly.csv")
    assert counts["gst_national_monthly"] == len(national)
    n = backend.query("select count(*) as n, sum(gross_gst_cr) as total from analytics.fact_gst_national").iloc[0]
    assert n["n"] == len(national)
    assert n["total"] == pytest.approx(national["gross_gst_cr"].sum())


def test_every_scored_forecast_was_logged_before_release(real):
    backend, _ = real
    n = backend.query("select count(*) from analytics.fact_forecast_score where logged_before_release").iloc[0, 0]
    total = backend.query("select count(*) from analytics.fact_forecast_score").iloc[0, 0]
    assert n == total > 0
