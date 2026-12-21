"""The Tableau workbook builder: the XML must parse, and every column a sheet uses must exist in the export."""
from __future__ import annotations

import importlib.util
import xml.etree.ElementTree as ET

import pandas as pd
import pytest

from warehouse.backends import DuckDBBackend
from warehouse.config import REPO_ROOT
from warehouse.export import export_views
from warehouse.load import build

spec = importlib.util.spec_from_file_location("build_tableau_workbook", REPO_ROOT / "scripts/build_tableau_workbook.py")
tw = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tw)


@pytest.fixture()
def exports(fake_project, tmp_path):
    backend = DuckDBBackend(None)
    build(backend, fake_project, log=lambda *_: None)
    export_views(backend, tmp_path / "exports")
    backend.close()
    return tmp_path / "exports"


def test_workbook_parses_and_every_sheet_is_on_a_dashboard(exports):
    root = ET.fromstring(tw.build(exports).encode("utf-8"))
    sheets = {w.get("name") for w in root.iter("worksheet")}
    assert len(sheets) == 6
    dashboards = {d.get("name"): {z.get("name") for z in d.iter("zone") if z.get("name")} for d in root.iter("dashboard")}
    assert set(dashboards) == {"GST at a glance", "Forecasts and states"}
    assert set().union(*dashboards.values()) == sheets
    # Tableau Public only opens extracts, so every source must point at one.
    for ds in root.find("datasources"):
        assert ds.find("extract/connection").get("class") == "hyper"


def test_every_source_can_be_prepared_from_the_export(exports):
    for key in tw.SOURCES:
        df = tw.source_frame(key, exports)  # raises if a column is missing
        assert list(df.columns) == list(tw.SOURCES[key]["columns"])


def test_forecast_band_has_four_lines_per_month(exports):
    band = tw.source_frame("band", exports)
    per_month = band.groupby("month_start").size()
    assert (per_month == 4).all()
    assert set(band.line) <= {"Actual", "Forecast", "80% range"}


def test_state_map_names_have_no_ampersands(exports):
    names = tw.source_frame("statemap", exports).map_name
    assert not names.str.contains("&").any()
