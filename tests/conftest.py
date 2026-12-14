"""A tiny fake IN-GSTNowcast project, written to a temp folder, with numbers chosen so the tests can
check exact answers by hand."""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

MONTHS = pd.period_range("2024-04", "2026-03", freq="M")  # 24 months = FY 2024-25 and FY 2025-26


def _national() -> pd.DataFrame:
    rows = []
    for i, m in enumerate(MONTHS):
        gross = 100000.0 + 1000.0 * i
        rows.append(
            dict(
                month=str(m), gross_gst_cr=gross, cgst_cr=gross * 0.2, sgst_cr=gross * 0.25, igst_cr=gross * 0.55,
                cess_cr=500.0, refunds_cr=None, net_cr=None, domestic_gross_cr=gross * 0.8,
                imports_igst_cr=gross * 0.2, release_date=(m + 1).to_timestamp().date().isoformat(), source="fixture",
            )
        )
    return pd.DataFrame(rows)


def _states() -> pd.DataFrame:
    rows = []
    for i, m in enumerate(MONTHS):
        for unit, name, is_state, base, step in [
            ("KL", "Kerala", True, 1000.0, 10.0),
            ("TN", "Tamil Nadu", True, 2000.0, 40.0),
            ("OT", "Other Territory", False, 50.0, 1.0),
        ]:
            gross = base + step * i
            rows.append(
                dict(
                    month=str(m), unit=unit, name=name, is_state=is_state, raw_codes="x", gross_cr=gross,
                    cgst_cr=gross * 0.3, sgst_cr=gross * 0.3, igst_cr=gross * 0.4, cess_cr=1.0,
                    release_date=(m + 1).to_timestamp().date().isoformat(), source="fixture",
                )
            )
    return pd.DataFrame(rows)


def _forecast(created, asof, target, horizon, point, model="ensemble", role="main", **extra) -> dict:
    rec = dict(
        created_at=created, forecast_asof=asof, target_month=target, horizon=horizon,
        series="gross GST excl. cess", model=model, model_version="t", point=point,
        lo80=point * 0.95, hi80=point * 1.05, lo95=point * 0.9, hi95=point * 1.1, implied_yoy_pct=10.0,
        members={"ets": point}, role=role,
    )
    rec.update(extra)
    return rec


def _score(model, role, component, point, actual, unit=None, in80=True) -> dict:
    error = point - actual
    return dict(
        scored_at="2026-04-02T05:00:00+00:00", target_month="2026-03", log_file="log.jsonl",
        forecast_created_at="2026-03-25T10:00:00+00:00", forecast_asof="2026-03-25",
        logged_before_release=True, horizon="nowcast", role=role, model=model, model_version="t",
        state_model=None, component=component, unit=unit, point=point, lo80=point * 0.95, hi80=point * 1.05,
        lo95=point * 0.9, hi95=point * 1.1, actual_source="fixture", actual=actual, error=error,
        abs_error=abs(error), pct_error=100.0 * error / actual, in80=in80, in95=True, surprise=False,
    )


@pytest.fixture()
def fake_project(tmp_path: Path) -> Path:
    root = tmp_path / "IN-GSTNowcast"
    (root / "data/clean").mkdir(parents=True)
    (root / "data/derived").mkdir(parents=True)
    (root / "data/events").mkdir(parents=True)
    (root / "forecasts").mkdir(parents=True)

    _national().to_csv(root / "data/clean/gst_national_monthly.csv", index=False)
    _states().to_csv(root / "data/clean/state_gst_monthly.csv", index=False)
    pd.DataFrame(
        dict(month=[str(m) for m in MONTHS], count=[1_000_000 + 1000 * i for i in range(len(MONTHS))],
             value_cr=[500000.0 + i for i in range(len(MONTHS))], release_date="2026-01-10", source="fixture")
    ).to_csv(root / "data/clean/eway_bills_monthly.csv", index=False)

    log = [
        _forecast("2026-03-25T10:00:00+00:00", "2026-03-25", "2026-04", "1-month-ahead", 125000.0),
        _forecast("2026-04-10T10:00:00+00:00", "2026-04-10", "2026-04", "nowcast", 126000.0),
        _forecast("2026-03-25T10:00:00+00:00", "2026-03-25", "2026-03", "nowcast", 124000.0),
        _forecast("2026-03-25T10:00:00+00:00", "2026-03-25", "2026-03", "nowcast", 100000.0,
                  model="weak_model", role="challenger"),
    ]
    (root / "forecasts/log.jsonl").write_text("\n".join(json.dumps(r) for r in log) + "\n", encoding="utf-8")
    state = [dict(_forecast("2026-03-25T11:00:00+00:00", "2026-03-25", "2026-03", "nowcast", 1230.0,
                            model="state_ets"), unit="KL", name="Kerala", is_state=True)]
    (root / "forecasts/state_log.jsonl").write_text("\n".join(json.dumps(r) for r in state) + "\n", encoding="utf-8")
    central = [dict(_forecast("2026-04-04T10:00:00+00:00", "2026-04-04", "2026-03", "next-release", 230000.0,
                              model="central_gross_t12"), tax="gross_tax")]
    (root / "forecasts/central_log.jsonl").write_text(json.dumps(central[0]) + "\n", encoding="utf-8")
    (root / "forecasts/sgst_log.jsonl").write_text("", encoding="utf-8")

    scores = [
        _score("ensemble", "main", "gross", 124000.0, 123000.0),
        _score("weak_model", "challenger", "gross", 100000.0, 123000.0, in80=False),
        _score("state_ets", "main", "state", 1230.0, 1230.0, unit="KL"),
    ]
    (root / "forecasts/scores.jsonl").write_text("\n".join(json.dumps(r) for r in scores) + "\n", encoding="utf-8")

    surprise = pd.DataFrame(
        [
            dict(series="total", unit=None, month=f"2026-0{k}", actual=120000.0 + 1000 * k, forecast=121000.0 + 1000 * k,
                 lo80=110000.0, hi80=130000.0, error=-1000.0, error_pct=-0.8, z=-0.1, n_models=6,
                 every_model_surprised=None, covid_window=False, source="backtest", p=0.9, flag_raw=False,
                 flag_bh=False, big_state=None, events=None)
            for k in (1, 2, 3)
        ]
        + [
            dict(series="total", unit=None, month="2026-03", actual=100000.0, forecast=120000.0, lo80=110000.0,
                 hi80=130000.0, error=-20000.0, error_pct=-20.0, z=-3.0, n_models=6, every_model_surprised=None,
                 covid_window=False, source="backtest", p=0.01, flag_raw=True, flag_bh=True, big_state=None, events=None)
        ]
    )
    # Months must be unique per series in real data, so give the extra row its own month.
    surprise.loc[3, "month"] = "2026-04"
    surprise.to_csv(root / "data/derived/surprise.csv", index=False)

    pd.DataFrame(
        [dict(date="2025-09-22", scope="national", type="GST 2.0", applies_to="all", window_months=2,
              description="Rate change", source_url="https://example.org")]
    ).to_csv(root / "data/events/events.csv", index=False)
    return root
