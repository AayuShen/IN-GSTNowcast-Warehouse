"""Read the IN-GSTNowcast project's files and shape them into the landing tables.

Only reads. Nothing in the GST project is changed. Each function returns a pandas DataFrame whose
columns match the matching table in sql/10_landing.sql, in the same order.
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from .config import SEEDS_DIR


def _month_to_date(series: pd.Series) -> pd.Series:
    """'2026-11' -> date(2026, 11, 1)."""
    return pd.to_datetime(series.astype(str) + "-01", format="%Y-%m-%d").dt.date


def _to_date(series: pd.Series) -> pd.Series:
    out = pd.to_datetime(series, errors="coerce").dt.date
    return out.where(pd.notna(out), None)


def _to_utc_naive(series: pd.Series) -> pd.Series:
    """Timestamps with a time zone -> UTC without one (what both databases store)."""
    ts = pd.to_datetime(series, utc=True, errors="coerce")
    return ts.dt.tz_convert("UTC").dt.tz_localize(None)


def _read_jsonl(path: Path) -> list[dict]:
    rows: list[dict] = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def gst_national(project: Path) -> pd.DataFrame:
    df = pd.read_csv(project / "data/clean/gst_national_monthly.csv")
    out = pd.DataFrame(
        {
            "month_start": _month_to_date(df["month"]),
            "gross_gst_cr": df["gross_gst_cr"],
            "cgst_cr": df["cgst_cr"],
            "sgst_cr": df["sgst_cr"],
            "igst_cr": df["igst_cr"],
            "cess_cr": df["cess_cr"],
            "refunds_cr": df["refunds_cr"],
            "net_cr": df["net_cr"],
            "domestic_gross_cr": df["domestic_gross_cr"],
            "imports_igst_cr": df["imports_igst_cr"],
            "release_date": _to_date(df["release_date"]),
            "source": df["source"],
        }
    )
    return out


def gst_state(project: Path) -> pd.DataFrame:
    df = pd.read_csv(project / "data/clean/state_gst_monthly.csv", keep_default_na=False, na_values=[""])
    return pd.DataFrame(
        {
            "month_start": _month_to_date(df["month"]),
            "unit_code": df["unit"],
            "state_name": df["name"],
            "is_state": df["is_state"].astype(str).str.lower().eq("true"),
            "gross_cr": df["gross_cr"],
            "cgst_cr": df["cgst_cr"],
            "sgst_cr": df["sgst_cr"],
            "igst_cr": df["igst_cr"],
            "cess_cr": df["cess_cr"],
            "release_date": _to_date(df["release_date"]),
        }
    )


def eway_bills(project: Path) -> pd.DataFrame:
    df = pd.read_csv(project / "data/clean/eway_bills_monthly.csv")
    return pd.DataFrame(
        {
            "month_start": _month_to_date(df["month"]),
            "bill_count": df["count"].astype("Int64"),
            "value_cr": df["value_cr"],
        }
    )


_FORECAST_LOGS = [
    # (file, scope)
    ("log.jsonl", "national"),
    ("state_log.jsonl", "state"),
    ("sgst_log.jsonl", "sgst"),
    ("central_log.jsonl", "central"),
]

FORECAST_COLUMNS = [
    "scope", "log_file", "created_at", "forecast_asof", "target_month", "horizon", "unit_code",
    "series", "model", "role", "model_version", "point", "lo80", "hi80", "lo95", "hi95",
    "implied_yoy_pct", "members_json",
]


def forecast_log(project: Path) -> pd.DataFrame:
    """All four append-only forecast logs, stacked into one table with a 'scope' column."""
    rows: list[dict] = []
    for fname, scope in _FORECAST_LOGS:
        path = project / "forecasts" / fname
        if not path.exists():
            continue
        for rec in _read_jsonl(path):
            members = rec.get("members")
            rows.append(
                {
                    "scope": scope,
                    "log_file": fname,
                    "created_at": rec.get("created_at"),
                    "forecast_asof": rec.get("forecast_asof"),
                    "target_month": rec.get("target_month"),
                    "horizon": rec.get("horizon"),
                    "unit_code": rec.get("unit"),
                    "series": rec.get("series"),
                    "model": rec.get("model"),
                    "role": rec.get("role"),
                    "model_version": rec.get("model_version"),
                    "point": rec.get("point"),
                    "lo80": rec.get("lo80"),
                    "hi80": rec.get("hi80"),
                    "lo95": rec.get("lo95"),
                    "hi95": rec.get("hi95"),
                    "implied_yoy_pct": rec.get("implied_yoy_pct"),
                    "members_json": json.dumps(members, sort_keys=True) if members else None,
                }
            )
    df = pd.DataFrame(rows, columns=FORECAST_COLUMNS)
    df["created_at"] = _to_utc_naive(df["created_at"])
    df["forecast_asof"] = _to_date(df["forecast_asof"])
    df["target_month"] = _month_to_date(df["target_month"])
    for col in ["point", "lo80", "hi80", "lo95", "hi95", "implied_yoy_pct"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    return df


def forecast_scores(project: Path) -> pd.DataFrame:
    path = project / "forecasts" / "scores.jsonl"
    df = pd.DataFrame(_read_jsonl(path))
    return pd.DataFrame(
        {
            "scored_at": _to_utc_naive(df["scored_at"]),
            "target_month": _month_to_date(df["target_month"]),
            "log_file": df["log_file"],
            "forecast_created_at": _to_utc_naive(df["forecast_created_at"]),
            "forecast_asof": _to_date(df["forecast_asof"]),
            "logged_before_release": df["logged_before_release"].astype(bool),
            "horizon": df["horizon"],
            "role": df["role"],
            "model": df["model"],
            "model_version": df["model_version"],
            "component": df["component"],
            "unit_code": df["unit"],
            "point": df["point"],
            "lo80": df["lo80"],
            "hi80": df["hi80"],
            "lo95": df["lo95"],
            "hi95": df["hi95"],
            "actual": df["actual"],
            "error": df["error"],
            "abs_error": df["abs_error"],
            "pct_error": df["pct_error"],
            "in80": df["in80"].astype(bool),
            "in95": df["in95"].astype(bool),
            "actual_source": df["actual_source"],
        }
    )


def backtest_surprise(project: Path) -> pd.DataFrame:
    df = pd.read_csv(project / "data/derived/surprise.csv", keep_default_na=False, na_values=[""])
    return pd.DataFrame(
        {
            "series": df["series"],
            "unit_code": df["unit"],
            "month_start": _month_to_date(df["month"]),
            "actual": df["actual"],
            "forecast": df["forecast"],
            "lo80": df["lo80"],
            "hi80": df["hi80"],
            "z_score": df["z"],
            "n_models": df["n_models"],
            "covid_window": df["covid_window"].astype(str).str.lower().eq("true"),
            "flag_bh": df["flag_bh"].astype(str).str.lower().eq("true"),
            "events": df["events"],
        }
    )


def events(project: Path) -> pd.DataFrame:
    df = pd.read_csv(project / "data/events/events.csv")
    return pd.DataFrame(
        {
            "event_date": _to_date(df["date"]),
            "scope": df["scope"],
            "event_type": df["type"],
            "applies_to": df["applies_to"],
            "window_months": df["window_months"].astype("Int64"),
            "description": df["description"],
            "source_url": df["source_url"],
        }
    )


def state_region() -> pd.DataFrame:
    return pd.read_csv(SEEDS_DIR / "state_region.csv")


def calendar_month(frames: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Every month from the first GST month to the furthest forecast month, none missing."""
    candidates = pd.concat(
        [
            pd.to_datetime(frames["gst_national_monthly"]["month_start"]),
            pd.to_datetime(frames["forecast_log"]["target_month"]),
            pd.to_datetime(frames["backtest_surprise"]["month_start"]),
        ]
    ).dropna()
    months = pd.date_range(candidates.min(), candidates.max(), freq="MS")
    return pd.DataFrame({"month_start": months.date})


def extract_all(project: Path) -> dict[str, pd.DataFrame]:
    """Table name -> DataFrame, for every landing table."""
    frames = {
        "gst_national_monthly": gst_national(project),
        "gst_state_monthly": gst_state(project),
        "eway_bills_monthly": eway_bills(project),
        "forecast_log": forecast_log(project),
        "forecast_scores": forecast_scores(project),
        "backtest_surprise": backtest_surprise(project),
        "events": events(project),
        "state_region": state_region(),
    }
    frames["calendar_month"] = calendar_month(frames)
    return frames
