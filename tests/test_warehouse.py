from __future__ import annotations

import pandas as pd
import pytest

from warehouse import extract
from warehouse.backends import DuckDBBackend, snowflake_connect_args, split_statements
from warehouse.checks import hard_failures, parse_checks, run_checks
from warehouse.config import SQL_DIR
from warehouse.export import VIEWS, export_views
from warehouse.load import LANDING_TABLES, build


@pytest.fixture()
def built(fake_project):
    backend = DuckDBBackend(None)  # in memory
    build(backend, fake_project, log=lambda *_: None)
    yield backend
    backend.close()


def q(backend, sql):
    return backend.query(sql)


# ---------- plumbing ----------

def test_split_statements_ignores_comments_and_blank_pieces():
    sql = "-- hello; not a statement\nselect 1;\n\n  select 2 ; -- tail\n"
    assert split_statements(sql) == ["select 1", "select 2"]


def test_sql_files_have_no_semicolons_or_dashes_inside_strings():
    # The statement splitter is simple on purpose; this guards the assumption it makes.
    for path in SQL_DIR.glob("*.sql"):
        text = path.read_text(encoding="utf-8")
        for line in text.splitlines():
            code = line.split("--", 1)[0]
            assert code.count("'") % 2 == 0, f"odd number of quotes in {path.name}: {line}"
            for quoted in code.split("'")[1::2]:
                assert ";" not in quoted and "--" not in quoted, f"{path.name}: {line}"


def test_extract_returns_every_landing_table(fake_project):
    frames = extract.extract_all(fake_project)
    assert set(frames) == set(LANDING_TABLES)
    assert len(frames["gst_national_monthly"]) == 24
    assert len(frames["forecast_log"]) == 6  # 4 national + 1 state + 1 central
    assert set(frames["forecast_log"]["scope"]) == {"national", "state", "central"}


def test_calendar_has_no_gaps(fake_project):
    cal = pd.to_datetime(extract.extract_all(fake_project)["calendar_month"]["month_start"])
    assert cal.is_monotonic_increasing
    assert (cal.diff().dropna().dt.days >= 28).all()
    assert cal.dt.day.eq(1).all()


def test_snowflake_args_prefer_key_pair_then_browser_then_password():
    base = {"SNOWFLAKE_ACCOUNT": "org-acct", "SNOWFLAKE_USER": "me"}
    key = snowflake_connect_args({**base, "SNOWFLAKE_PRIVATE_KEY_FILE": "k.p8", "SNOWFLAKE_PASSWORD": "x"})
    assert key["private_key_file"] == "k.p8" and "password" not in key
    web = snowflake_connect_args({**base, "SNOWFLAKE_AUTHENTICATOR": "externalbrowser", "SNOWFLAKE_PASSWORD": "x"})
    assert web["authenticator"] == "externalbrowser" and "password" not in web
    pw = snowflake_connect_args({**base, "SNOWFLAKE_PASSWORD": "x"})
    assert pw["password"] == "x"
    assert pw["warehouse"] == "GST_WH" and pw["database"] == "GSTNOWCAST"


def test_snowflake_args_complain_clearly_when_incomplete():
    with pytest.raises(RuntimeError, match="SNOWFLAKE_ACCOUNT"):
        snowflake_connect_args({})
    with pytest.raises(RuntimeError, match="sign-in"):
        snowflake_connect_args({"SNOWFLAKE_ACCOUNT": "a", "SNOWFLAKE_USER": "u"})


# ---------- dimensions ----------

def test_fiscal_year_runs_april_to_march(built):
    d = q(built, "select * from analytics.dim_month where month_start in (date '2024-04-01', date '2025-03-01', date '2025-04-01')")
    d = d.set_index(d["month_start"].dt.strftime("%Y-%m"))
    assert d.loc["2024-04", "fiscal_label"] == "FY 2024-25"
    assert (d.loc["2024-04", "fiscal_month_no"], d.loc["2024-04", "fiscal_quarter"]) == (1, 1)
    assert (d.loc["2025-03", "fiscal_month_no"], d.loc["2025-03", "fiscal_quarter"]) == (12, 4)
    assert d.loc["2025-04", "fiscal_label"] == "FY 2025-26"
    assert d.loc["2025-04", "month_label"] == "Apr 2025"


def test_dim_state_has_region_and_unassigned_fallback(built):
    d = q(built, "select unit_code, region, is_state from analytics.dim_state order by unit_code").set_index("unit_code")
    assert d.loc["KL", "region"] == "South" and bool(d.loc["KL", "is_state"]) is True
    assert d.loc["OT", "region"] == "Centre and other" and bool(d.loc["OT", "is_state"]) is False


# ---------- views ----------

def test_yoy_and_trailing_twelve_months(built):
    v = q(built, "select * from analytics.v_national_monthly").set_index("month_start")
    first_year = v.loc["2024-04-01", "yoy_pct"]
    assert pd.isna(first_year)  # nothing to compare with
    assert v.loc["2025-04-01", "yoy_pct"] == pytest.approx(12.0)  # 112000 vs 100000
    assert pd.isna(v.loc["2025-02-01", "trailing_12m_cr"])  # only 11 months so far
    assert v.loc["2025-03-01", "trailing_12m_cr"] == pytest.approx(1_266_000.0)
    assert v.loc["2024-06-01", "avg_3m_cr"] == pytest.approx(101000.0)  # (100000+101000+102000)/3


def test_fiscal_year_totals(built):
    t = q(built, "select * from analytics.v_fiscal_year_totals").set_index("fiscal_label")
    assert t.loc["FY 2024-25", "months_with_data"] == 12
    assert t.loc["FY 2024-25", "gross_gst_cr"] == pytest.approx(1_266_000.0)


def test_state_growth_ranks_only_real_states(built):
    g = q(built, "select * from analytics.v_state_growth where month_start = date '2025-04-01'").set_index("unit_code")
    assert g.loc["TN", "yoy_pct"] == pytest.approx(24.0)
    assert g.loc["KL", "yoy_pct"] == pytest.approx(12.0)
    assert (g.loc["TN", "yoy_rank"], g.loc["KL", "yoy_rank"]) == (1, 2)
    assert pd.isna(g.loc["OT", "yoy_rank"])  # not a state
    assert g["share_of_total_pct"].sum() == pytest.approx(100.0)


def test_state_latest_only_has_newest_month(built):
    latest = q(built, "select distinct month_start from analytics.v_state_latest")
    assert latest["month_start"].dt.strftime("%Y-%m").tolist() == ["2026-03"]


def test_forecast_vs_actual_and_error_sign(built):
    v = q(built, "select * from analytics.v_forecast_vs_actual where component = 'gross' and model = 'ensemble'").iloc[0]
    assert v["error"] == pytest.approx(1000.0)  # point minus actual
    assert v["pct_error"] == pytest.approx(100.0 * 1000 / 123000)
    assert bool(v["in80"]) is True


def test_scoreboard_ranks_better_model_first(built):
    s = q(built, "select * from analytics.v_model_scoreboard where component = 'gross'").set_index("model")
    assert s.loc["ensemble", "rank_in_component"] == 1 and s.loc["weak_model", "rank_in_component"] == 2
    assert s.loc["weak_model", "coverage_80_pct"] == pytest.approx(0.0)
    assert s.loc["ensemble", "coverage_80_pct"] == pytest.approx(100.0)
    assert s.loc["weak_model", "bias_pct"] < 0  # leans low


def test_alerts_catch_big_misses_and_band_misses(built):
    a = q(built, "select * from analytics.v_error_alerts")
    live = a[a["source"] == "live"]
    assert set(live["model"]) == {"weak_model"}  # only the forecast whose band missed the actual
    assert live.iloc[0]["severity"] == "high"  # and it missed by far more than the 3% limit
    back = a[a["source"] == "backtest"]
    assert len(back) == 1 and back.iloc[0]["month_start"] == pd.Timestamp("2026-04-01")  # the -20% month


def test_forecast_ladder_shows_revision(built):
    v = q(built, """select * from analytics.v_forecast_ladder
                    where scope = 'national' and target_month = date '2026-04-01' order by created_at""")
    assert len(v) == 2
    assert pd.isna(v.loc[0, "revision"])
    assert v.loc[1, "revision"] == pytest.approx(1000.0)
    assert v.loc[1, "revision_pct"] == pytest.approx(100.0 * (126000 / 125000 - 1))


def test_lead_months_is_whole_months_between_made_and_target(built):
    f = q(built, "select horizon, lead_months from analytics.fact_forecast where scope = 'national' and model = 'ensemble'")
    assert dict(zip(f["horizon"], f["lead_months"])) == {"1-month-ahead": 1, "nowcast": 0}


def test_backtest_tracker_has_rolling_mape(built):
    t = q(built, "select * from analytics.v_backtest_tracker where component = 'total' order by month_start")
    assert t["rolling_12m_mape"].notna().all()
    assert t["abs_pct_error"].iloc[-1] > 10  # the -20% month


def test_freshness_view(built):
    f = q(built, "select * from analytics.v_data_freshness").iloc[0]
    assert f["latest_national_month"] == pd.Timestamp("2026-03-01")
    assert f["live_forecasts_scored"] == 3


# ---------- checks ----------

def test_parse_checks_reads_every_block():
    text = (SQL_DIR / "90_checks.sql").read_text(encoding="utf-8")
    checks = parse_checks(text)
    assert len(checks) >= 10
    assert all(level in ("hard", "soft") for _, level, _, _ in checks)
    assert len({name for name, *_ in checks}) == len(checks)  # names are unique


def test_clean_fake_data_passes_all_checks(built):
    results = run_checks(built)
    assert [r.name for r in hard_failures(results)] == []


def test_checks_catch_a_duplicate_month(built):
    built.run_script("insert into analytics.fact_gst_national select * from analytics.fact_gst_national limit 1")
    failed = {r.name for r in hard_failures(run_checks(built))}
    assert "national_month_unique" in failed


def test_checks_catch_numbers_that_do_not_add_up(built):
    built.run_script("update analytics.fact_gst_national set cgst_cr = cgst_cr + 500 where month_start = date '2025-01-01'")
    failed = {r.name for r in hard_failures(run_checks(built))}
    assert "national_parts_add_up" in failed


def test_checks_catch_a_forecast_logged_after_release(built):
    built.run_script("update analytics.fact_forecast_score set logged_before_release = false where model = 'ensemble'")
    failed = {r.name for r in hard_failures(run_checks(built))}
    assert "scores_logged_before_release" in failed


def test_checks_catch_a_forecast_for_the_past(built):
    built.run_script("update analytics.fact_forecast set lead_months = -3 where horizon = 'nowcast' and model = 'ensemble'")
    failed = {r.name for r in hard_failures(run_checks(built))}
    assert "forecasts_look_ahead" in failed


def test_checks_catch_a_timestamp_in_the_wrong_unit(built):
    # What the first Snowflake load did: nanoseconds read as microseconds, so the year became 269661.
    built.run_script("update landing.forecast_log set created_at = timestamp '9999-01-01 00:00:00' "
                     "where created_at = (select min(created_at) from landing.forecast_log)")
    failed = {r.name for r in hard_failures(run_checks(built))}
    assert "timestamps_in_range" in failed


# ---------- export ----------

def test_export_writes_one_csv_per_view(built, tmp_path):
    counts = export_views(built, tmp_path / "out")
    assert set(counts) == set(VIEWS)
    for view in VIEWS:
        assert (tmp_path / "out" / f"{view}.csv").exists()
    assert counts["v_national_monthly"] == 24


def test_tiny_states_are_shown_but_not_ranked(fake_project):
    # Make Kerala tiny: under Rs 100 crore a month. Its growth is still shown, but it gets no rank.
    import pandas as pd2
    path = fake_project / "data/clean/state_gst_monthly.csv"
    df = pd2.read_csv(path)
    kl = df["unit"] == "KL"
    for col in ["gross_cr", "cgst_cr", "sgst_cr", "igst_cr"]:
        df.loc[kl, col] = df.loc[kl, col] / 100
    df.to_csv(path, index=False)
    backend = DuckDBBackend(None)
    try:
        build(backend, fake_project, log=lambda *_: None)
        g = backend.query("select * from analytics.v_state_growth where month_start = date '2025-04-01'").set_index("unit_code")
    finally:
        backend.close()
    assert g.loc["KL", "yoy_pct"] == pytest.approx(12.0)
    assert pd.isna(g.loc["KL", "yoy_rank"]) and g.loc["TN", "yoy_rank"] == 1
