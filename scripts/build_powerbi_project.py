r"""Build the Power BI project (PBIP) for the GST warehouse from code.

A PBIP is a folder of plain text files that Power BI Desktop opens like a .pbix:
  powerbi/GST-Warehouse.pbip             the file you double-click
  powerbi/GST-Warehouse.SemanticModel/   tables, Power Query, measures (TMDL)
  powerbi/GST-Warehouse.Report/          pages and charts (PBIR JSON)

By default the tables read the CSV files that `python -m warehouse.export` writes to
exports/. Column names are made UPPER CASE, the same as Snowflake returns them, so the
Snowflake source only changes the Power Query step, not the report:

  --source snowflake   each table reads its view from GSTNOWCAST.ANALYTICS in Snowflake.
                       The server comes from SNOWFLAKE_ACCOUNT in .env. Don't commit a
                       project built this way: it holds the account identifier. Rebuild
                       with the default (CSV) source before committing.

Run:  python scripts/build_powerbi_project.py [--exports PATH] [--theme PATH] [--source csv|snowflake]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import shutil
import uuid
from pathlib import Path

import pandas as pd

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "powerbi"
NAME = "GST-Warehouse"
DEFAULT_THEME = Path(r"E:\DevTools\PowerBI\bin\WebView2Resources\minerva\sharedresources\BaseThemes")

SCHEMA = "https://developer.microsoft.com/json-schemas/fabric"
VISUAL_V, PAGE_V, REPORT_V = "2.4.0", "2.0.0", "3.0.0"

VIEWS = [
    "v_national_monthly", "v_fiscal_year_totals", "v_state_growth", "v_state_latest",
    "v_forecast_vs_actual", "v_model_scoreboard", "v_backtest_tracker", "v_error_alerts",
    "v_forecast_ladder", "v_data_freshness",
]
DATETIME_COLS = {"CREATED_AT", "LAST_FORECAST_LOGGED_AT"}
DATE_COLS = {"MONTH_START", "TARGET_MONTH", "FORECAST_ASOF", "LATEST_NATIONAL_MONTH",
             "LATEST_STATE_MONTH", "FURTHEST_FORECAST_MONTH"}

# Measures: (table, name, DAX, format string). Names are what people see in the report.
MEASURES = [
    ("V_NATIONAL_MONTHLY", "Latest month", "MAX ( V_NATIONAL_MONTHLY[MONTH_START] )", "mmm yyyy"),
    ("V_NATIONAL_MONTHLY", "Latest gross GST (Rs cr)",
     "VAR latest = MAX ( V_NATIONAL_MONTHLY[MONTH_START] )\n"
     "RETURN CALCULATE ( SUM ( V_NATIONAL_MONTHLY[GROSS_GST_CR] ), V_NATIONAL_MONTHLY[MONTH_START] = latest )",
     "#,0"),
    ("V_NATIONAL_MONTHLY", "Latest YoY %",
     "VAR latest = MAX ( V_NATIONAL_MONTHLY[MONTH_START] )\n"
     "RETURN CALCULATE ( MAX ( V_NATIONAL_MONTHLY[YOY_PCT] ), V_NATIONAL_MONTHLY[MONTH_START] = latest )",
     "0.0"),
    ("V_NATIONAL_MONTHLY", "This FY so far (Rs cr)",
     "VAR latest = MAX ( V_NATIONAL_MONTHLY[MONTH_START] )\n"
     "VAR fy = CALCULATE ( MAX ( V_NATIONAL_MONTHLY[FISCAL_LABEL] ), V_NATIONAL_MONTHLY[MONTH_START] = latest )\n"
     "RETURN CALCULATE ( SUM ( V_NATIONAL_MONTHLY[GROSS_GST_CR] ), V_NATIONAL_MONTHLY[FISCAL_LABEL] = fy )",
     "#,0"),
    ("V_NATIONAL_MONTHLY", "Gross GST (Rs cr)", "SUM ( V_NATIONAL_MONTHLY[GROSS_GST_CR] )", "#,0"),
    ("V_NATIONAL_MONTHLY", "3-month average (Rs cr)", "SUM ( V_NATIONAL_MONTHLY[AVG_3M_CR] )", "#,0"),
    # Backtest: the model re-run on past months it had not seen.
    ("V_BACKTEST_TRACKER", "Backtest miss % (no COVID)",
     "CALCULATE ( AVERAGE ( V_BACKTEST_TRACKER[ABS_PCT_ERROR] ), V_BACKTEST_TRACKER[COVID_WINDOW] = FALSE () )",
     "0.00"),
    ("V_BACKTEST_TRACKER", "Band coverage % (no COVID)",
     "VAR tested = CALCULATETABLE ( V_BACKTEST_TRACKER, V_BACKTEST_TRACKER[COVID_WINDOW] = FALSE (), NOT ISBLANK ( V_BACKTEST_TRACKER[LO80] ) )\n"
     "RETURN DIVIDE ( COUNTROWS ( FILTER ( tested, V_BACKTEST_TRACKER[IN80] = TRUE () ) ), COUNTROWS ( tested ) ) * 100",
     "0.0"),
    ("V_BACKTEST_TRACKER", "Months tested (no COVID)",
     "CALCULATE ( COUNTROWS ( V_BACKTEST_TRACKER ), V_BACKTEST_TRACKER[COVID_WINDOW] = FALSE () )", "#,0"),
    ("V_BACKTEST_TRACKER", "National miss %",
     "CALCULATE ( [Backtest miss % (no COVID)], V_BACKTEST_TRACKER[COMPONENT] = \"total\" )", "0.00"),
    ("V_BACKTEST_TRACKER", "National band coverage %",
     "CALCULATE ( [Band coverage % (no COVID)], V_BACKTEST_TRACKER[COMPONENT] = \"total\" )", "0.0"),
    ("V_BACKTEST_TRACKER", "Actual (Rs cr)",
     "CALCULATE ( SUM ( V_BACKTEST_TRACKER[ACTUAL] ), V_BACKTEST_TRACKER[COMPONENT] = \"total\" )", "#,0"),
    ("V_BACKTEST_TRACKER", "Forecast (Rs cr)",
     "CALCULATE ( SUM ( V_BACKTEST_TRACKER[FORECAST] ), V_BACKTEST_TRACKER[COMPONENT] = \"total\" )", "#,0"),
    ("V_BACKTEST_TRACKER", "80% band low",
     "CALCULATE ( SUM ( V_BACKTEST_TRACKER[LO80] ), V_BACKTEST_TRACKER[COMPONENT] = \"total\" )", "#,0"),
    ("V_BACKTEST_TRACKER", "80% band high",
     "CALCULATE ( SUM ( V_BACKTEST_TRACKER[HI80] ), V_BACKTEST_TRACKER[COMPONENT] = \"total\" )", "#,0"),
    ("V_BACKTEST_TRACKER", "Rolling 12-month miss %",
     "CALCULATE ( AVERAGE ( V_BACKTEST_TRACKER[ROLLING_12M_MAPE] ), V_BACKTEST_TRACKER[COMPONENT] = \"total\" )",
     "0.00"),
    # Live forecasts: logged before the official number came out.
    ("V_FORECAST_VS_ACTUAL", "Forecasts scored", "COUNTROWS ( V_FORECAST_VS_ACTUAL )", "#,0"),
    ("V_FORECAST_VS_ACTUAL", "Live average miss %", "AVERAGE ( V_FORECAST_VS_ACTUAL[ABS_PCT_ERROR] )", "0.00"),
    ("V_FORECAST_VS_ACTUAL", "Live national miss %",
     "CALCULATE ( AVERAGE ( V_FORECAST_VS_ACTUAL[ABS_PCT_ERROR] ), V_FORECAST_VS_ACTUAL[COMPONENT] = \"gross\", "
     "V_FORECAST_VS_ACTUAL[ROLE] = \"main\" )", "0.00"),
    ("V_STATE_LATEST", "State YoY % (ranked)",
     "CALCULATE ( AVERAGE ( V_STATE_LATEST[YOY_PCT] ), V_STATE_LATEST[IN_RANKING] = TRUE () )", "0.0"),
    ("V_ERROR_ALERTS", "Alerts", "COUNTROWS ( V_ERROR_ALERTS )", "#,0"),
    ("V_ERROR_ALERTS", "High alerts",
     "CALCULATE ( COUNTROWS ( V_ERROR_ALERTS ), V_ERROR_ALERTS[SEVERITY] = \"high\" )", "#,0"),
]


def guid(seed: str) -> str:
    """Stable ids, so rebuilding the project doesn't change every file in git."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"gst-warehouse/{seed}"))


def short_id(seed: str) -> str:
    return guid(seed).replace("-", "")[:20]


# ---------------------------------------------------------------- semantic model

def column_type(name: str, s: pd.Series) -> tuple[str, str]:
    """Return (TMDL dataType, Power Query type) for one column."""
    if name in DATETIME_COLS:
        return "dateTime", "type datetime"
    if name in DATE_COLS:
        return "dateTime", "type date"
    vals = set(s.dropna().astype(str).unique())
    if vals and vals <= {"True", "False"}:
        return "boolean", "type logical"
    if pd.api.types.is_numeric_dtype(s):
        nonnull = s.dropna()
        if pd.api.types.is_integer_dtype(s) or (len(nonnull) and (nonnull == nonnull.round()).all()
                                                and not name.endswith(("_CR", "_PCT", "_ERROR", "MAPE"))
                                                and name not in {"ACTUAL", "FORECAST", "POINT", "LO80", "HI80",
                                                                 "REVISION", "ERROR"}):
            return "int64", "Int64.Type"
        return "double", "type number"
    return "string", "type text"


def format_string(name: str, dtype: str) -> str | None:
    if name in DATE_COLS:
        return "dd mmm yyyy" if name == "FORECAST_ASOF" else "mmm yyyy"
    if name in DATETIME_COLS:
        return "dd mmm yyyy hh:nn"
    if dtype == "double":
        return "0.0" if name.endswith(("_PCT", "MAPE", "_ERROR")) and name != "ERROR" else "#,0"
    if dtype == "int64":
        return "0"
    return None


def table_tmdl(view: str, df: pd.DataFrame, source: str = "csv") -> str:
    table = view.upper()
    cols = [c.upper() for c in df.columns]
    df.columns = cols
    types = {c: column_type(c, df[c]) for c in cols}
    lines = [f"table {table}", f"\tlineageTag: {guid(table)}", ""]
    for t, name, dax, fmt in MEASURES:
        if t != table:
            continue
        body = dax.split("\n")
        if len(body) == 1:
            lines.append(f"\tmeasure '{name}' = {dax}")
        else:
            lines.append(f"\tmeasure '{name}' =")
            lines += [f"\t\t\t{x}" for x in body]
        lines += [f"\t\tformatString: {fmt}", f"\t\tlineageTag: {guid(table + '/m/' + name)}", ""]
    for c in cols:
        dtype = types[c][0]
        lines.append(f"\tcolumn {c}")
        lines.append(f"\t\tdataType: {dtype}")
        fmt = format_string(c, dtype)
        if fmt:
            lines.append(f"\t\tformatString: {fmt}")
        lines.append(f"\t\tlineageTag: {guid(table + '/c/' + c)}")
        additive = dtype == "double" and c.endswith("_CR") or c == "EWAY_BILL_COUNT"
        lines.append(f"\t\tsummarizeBy: {'sum' if additive else 'none'}")
        lines.append(f"\t\tsourceColumn: {c}")
        lines.append("")
        lines.append("\t\tannotation SummarizationSetBy = Automatic")
        lines.append("")
    type_list = ", ".join(f'{{"{c}", {types[c][1]}}}' for c in cols)
    if source == "snowflake":
        m = [
            "let",
            '    Source = Snowflake.Databases(SnowflakeServer, SnowflakeWarehouse, [Role = SnowflakeRole]),',
            '    Database = Source{[Name = "GSTNOWCAST", Kind = "Database"]}[Data],',
            '    Schema = Database{[Name = "ANALYTICS", Kind = "Schema"]}[Data],',
            f'    View = Schema{{[Name = "{table}", Kind = "View"]}}[Data],',
            f'    Typed = Table.TransformColumnTypes(View, {{{type_list}}}, "en-US")',
            "in",
            "    Typed",
        ]
    else:
        m = csv_m(view, type_list)
    lines.append(f"\tpartition {table} = m")
    lines.append("\t\tmode: import")
    lines.append("\t\tsource =")
    lines += [f"\t\t\t\t{x}" for x in m]
    lines += ["", "\tannotation PBI_ResultType = Table", ""]
    return "\n".join(lines)


def csv_m(view: str, type_list: str) -> list[str]:
    return [
        "let",
        f'    Source = Csv.Document(File.Contents(ExportFolder & "\\{view}.csv"), '
        '[Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),',
        "    Headers = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),",
        "    Upper = Table.TransformColumnNames(Headers, Text.Upper),",
        "    Blanks = Table.TransformColumns(Upper, List.Transform(Table.ColumnNames(Upper), "
        'each {_, each if _ = "" then null else _})),',
        f'    Typed = Table.TransformColumnTypes(Blanks, {{{type_list}}}, "en-US")',
        "in",
        "    Typed",
    ]


def snowflake_settings() -> dict[str, str]:
    """Server, warehouse and role for the Snowflake source, from .env (git-ignored)."""
    sys.path.insert(0, str(REPO))
    from warehouse.config import load_env

    load_env()
    account = os.environ.get("SNOWFLAKE_ACCOUNT")
    if not account:
        raise SystemExit("SNOWFLAKE_ACCOUNT is not set. Fill in .env first (see docs/snowflake-setup.md).")
    return {
        "SnowflakeServer": f"{account.lower()}.snowflakecomputing.com",
        "SnowflakeWarehouse": os.environ.get("SNOWFLAKE_WAREHOUSE", "GST_WH").upper(),
        "SnowflakeRole": os.environ.get("SNOWFLAKE_ROLE", "GST_LOADER").upper(),
    }


def write_semantic_model(exports: Path, source: str = "csv") -> None:
    root = OUT / f"{NAME}.SemanticModel"
    d = root / "definition"
    (d / "tables").mkdir(parents=True, exist_ok=True)
    write_json(root / "definition.pbism", {
        "$schema": f"{SCHEMA}/item/semanticModel/definitionProperties/1.0.0/schema.json",
        "version": "4.2", "settings": {}})
    (d / "database.tmdl").write_text("database\n\tcompatibilityLevel: 1600\n\n", encoding="utf-8")
    tables = [v.upper() for v in VIEWS]
    params = ["SnowflakeServer", "SnowflakeWarehouse", "SnowflakeRole"] if source == "snowflake" else ["ExportFolder"]
    model = [
        "model Model", "\tculture: en-US", "\tdefaultPowerBIDataSourceVersion: powerBI_V3",
        "\tsourceQueryCulture: en-US", "\tdataAccessOptions", "\t\tlegacyRedirects", "\t\treturnErrorValuesAsNull", "",
        "annotation __PBI_TimeIntelligenceEnabled = 0", "",
        "annotation PBI_QueryOrder = " + json.dumps(params + tables, separators=(",", ":")), "",
    ]
    model += [f"ref table {t}" for t in tables]
    model += ["", "ref cultureInfo en-US", ""]
    (d / "model.tmdl").write_text("\n".join(model), encoding="utf-8")
    if source == "snowflake":
        values = snowflake_settings()
    else:
        values = {"ExportFolder": str(exports).replace("/", "\\")}
    (d / "expressions.tmdl").write_text("".join(
        f'expression {k} = "{v}" meta [IsParameterQuery=true, Type="Text", IsParameterQueryRequired=true]\n'
        f"\tlineageTag: {guid(k)}\n\n\tannotation PBI_ResultType = Text\n\n" for k, v in values.items()),
        encoding="utf-8")
    (d / "cultures").mkdir(exist_ok=True)
    (d / "cultures" / "en-US.tmdl").write_text("cultureInfo en-US\n\n", encoding="utf-8")
    for old in (d / "tables").glob("*.tmdl"):
        old.unlink()
    for v in VIEWS:
        df = pd.read_csv(exports / f"{v}.csv")
        (d / "tables" / f"{v.upper()}.tmdl").write_text(table_tmdl(v, df, source), encoding="utf-8")


# ---------------------------------------------------------------- report helpers

def col(table, column, name=None):
    f = {"Column": {"Expression": {"SourceRef": {"Entity": table}}, "Property": column}}
    p = {"field": f, "queryRef": f"{table}.{column}", "nativeQueryRef": column}
    if name:
        p["displayName"] = name
    return p


def agg(table, column, name=None, fn=0):
    f = {"Aggregation": {"Expression": {"Column": {"Expression": {"SourceRef": {"Entity": table}},
                                                   "Property": column}}, "Function": fn}}
    fname = {0: "Sum", 1: "Avg", 3: "Min", 4: "Max"}[fn]
    p = {"field": f, "queryRef": f"{fname}({table}.{column})", "nativeQueryRef": f"{fname} of {column}"}
    if name:
        p["displayName"] = name
    return p


def measure(table, name, label=None):
    f = {"Measure": {"Expression": {"SourceRef": {"Entity": table}}, "Property": name}}
    p = {"field": f, "queryRef": f"{table}.{name}", "nativeQueryRef": name}
    if label:
        p["displayName"] = label
    return p


def lit(value):
    if isinstance(value, bool):
        v = "true" if value else "false"
    elif isinstance(value, (int, float)):
        v = f"{value}D"
    else:
        v = "'" + str(value).replace("'", "''") + "'"
    return {"expr": {"Literal": {"Value": v}}}


def title(text):
    return {"title": [{"properties": {"show": lit(True), "text": lit(text)}}]}


class Page:
    def __init__(self, name, display):
        self.name, self.display, self.visuals = name, display, []

    def add(self, vid, x, y, w, h, visual, container=None):
        body = {"$schema": f"{SCHEMA}/item/report/definition/visualContainer/{VISUAL_V}/schema.json",
                "name": short_id(self.name + "/" + vid),
                "position": {"x": x, "y": y, "z": len(self.visuals) * 1000, "height": h, "width": w,
                             "tabOrder": len(self.visuals) * 1000},
                "visual": visual}
        self.visuals.append(body)

    def text(self, vid, x, y, w, h, paragraphs):
        paras = []
        for text, size, bold in paragraphs:
            style = {"fontSize": f"{size}pt"}
            if bold:
                style["fontWeight"] = "bold"
            paras.append({"textRuns": [{"value": text, "textStyle": style}]})
        self.add(vid, x, y, w, h, {"visualType": "textbox",
                                   "objects": {"general": [{"properties": {"paragraphs": paras}}]},
                                   "drillFilterOtherVisuals": True})

    def chart(self, vid, x, y, w, h, vtype, roles, heading=None, sort=None, objects=None):
        visual = {"visualType": vtype, "query": {"queryState": {r: {"projections": p} for r, p in roles.items()}},
                  "drillFilterOtherVisuals": True}
        if sort:
            field, direction = sort
            visual["query"]["sortDefinition"] = {"sort": [{"field": field["field"], "direction": direction}],
                                                 "isDefaultSort": True}
        objects = dict(objects or {})
        if vtype in ("lineChart", "clusteredBarChart", "clusteredColumnChart"):
            objects.setdefault("valueAxis", [{"properties": {"showAxisTitle": lit(False)}}])
            objects.setdefault("categoryAxis", [{"properties": {"showAxisTitle": lit(False)}}])
        if vtype == "clusteredBarChart":
            objects.setdefault("labels", [{"properties": {"show": lit(True)}}])
        if vtype == "tableEx":
            objects.setdefault("total", [{"properties": {"totals": lit(False)}}])
            objects.setdefault("values", [{"properties": {"fontSize": lit(11)}}])
            objects.setdefault("columnHeaders", [{"properties": {"fontSize": lit(11)}}])
            # Spread the columns across the whole visual instead of bunching them on the left.
            projs = roles["Values"]
            weight = {"STATE_NAME": 2.6, "MODEL": 1.9, "YOY_RANK": 0.6, "RANK_IN_COMPONENT": 0.6}
            ws = [weight.get(p["nativeQueryRef"].split(" of ")[-1], 1.0) for p in projs]
            unit = (w - 40) / sum(ws)
            objects.setdefault("columnWidth", [{"properties": {"value": lit(round(unit * k))},
                                                "selector": {"metadata": p["queryRef"]}}
                                               for p, k in zip(projs, ws)])
        if vtype == "slicer":
            objects.setdefault("header", [{"properties": {"show": lit(False)}}])
        if objects:
            visual["objects"] = objects
        if heading:
            visual["visualContainerObjects"] = title(heading)
        self.add(vid, x, y, w, h, visual)

    def card(self, vid, x, y, w, h, proj, heading):
        self.chart(vid, x, y, w, h, "card", {"Values": [proj]}, heading=heading,
                   objects={"labels": [{"properties": {"fontSize": lit(24), "labelDisplayUnits": lit(1)}}],
                            "categoryLabels": [{"properties": {"show": lit(False)}}]})

    def slicer(self, vid, x, y, w, h, proj, heading):
        self.chart(vid, x, y, w, h, "slicer", {"Values": [proj]}, heading=heading,
                   objects={"data": [{"properties": {"mode": lit("Dropdown")}}]})


# ---------------------------------------------------------------- report pages

def build_pages() -> list[Page]:
    N, B, S, A = "V_NATIONAL_MONTHLY", "V_BACKTEST_TRACKER", "V_STATE_LATEST", "V_ERROR_ALERTS"
    pages = []

    p = Page("overview", "Overview")
    p.text("title", 20, 5, 1240, 75, [("India GST collections", 22, True),
                                       ("Monthly gross GST in Rs crore, from the IN-GSTNowcast warehouse.", 11, False)])
    p.card("c1", 20, 90, 300, 110, measure(N, "Latest month"), "Latest month")
    p.card("c2", 333, 90, 300, 110, measure(N, "Latest gross GST (Rs cr)"), "Gross GST that month (Rs cr)")
    p.card("c3", 646, 90, 300, 110, measure(N, "Latest YoY %"), "Change from a year earlier (%)")
    p.card("c4", 960, 90, 300, 110, measure(N, "This FY so far (Rs cr)"), "This financial year so far (Rs cr)")
    p.chart("line", 20, 215, 800, 485, "lineChart",
            {"Category": [col(N, "MONTH_START", "Month")],
             "Y": [measure(N, "Gross GST (Rs cr)"), measure(N, "3-month average (Rs cr)")]},
            heading="Gross GST each month, with a 3-month average")
    p.chart("fy", 835, 215, 425, 485, "clusteredBarChart",
            {"Category": [col("V_FISCAL_YEAR_TOTALS", "FISCAL_LABEL", "Financial year")],
             "Y": [agg("V_FISCAL_YEAR_TOTALS", "GROSS_GST_CR", "Gross GST (Rs cr)")]},
            heading="Total by financial year (April to March)",
            sort=(col("V_FISCAL_YEAR_TOTALS", "FISCAL_LABEL"), "Descending"))
    pages.append(p)

    p = Page("track_record", "Forecast track record")
    p.text("title", 20, 5, 1240, 75, [("How accurate is the forecast?", 22, True),
                                       ("Backtest: the model re-run on each past month without seeing it. "
                                        "COVID months are left out of the averages.", 11, False)])
    p.card("c1", 20, 90, 300, 110, measure(B, "National miss %"), "Average miss, national total (%)")
    p.card("c2", 333, 90, 300, 110, measure(B, "National band coverage %"),
           "Months inside the 80% band (%)")
    p.card("c3", 646, 90, 300, 110, measure("V_FORECAST_VS_ACTUAL", "Forecasts scored"),
           "Live forecasts scored so far")
    p.card("c4", 960, 90, 300, 110, measure("V_FORECAST_VS_ACTUAL", "Live national miss %"),
           "Live national forecast, average miss (%)")
    p.chart("line", 20, 215, 820, 485, "lineChart",
            {"Category": [col(B, "MONTH_START", "Month")],
             "Y": [measure(B, "Actual (Rs cr)"), measure(B, "Forecast (Rs cr)"),
                   measure(B, "80% band low"), measure(B, "80% band high")]},
            heading="National total: actual against forecast, with the 80% band")
    p.chart("comp", 855, 215, 405, 230, "tableEx",
            {"Values": [col(B, "COMPONENT", "Part"), measure(B, "Backtest miss % (no COVID)", "Average miss %"),
                        measure(B, "Band coverage % (no COVID)", "In 80% band %"),
                        measure(B, "Months tested (no COVID)", "Months")]},
            heading="Backtest by part")
    p.chart("roll", 855, 460, 405, 240, "lineChart",
            {"Category": [col(B, "MONTH_START", "Month")], "Y": [measure(B, "Rolling 12-month miss %")]},
            heading="National miss %, 12-month rolling average")
    pages.append(p)

    p = Page("models", "Model scoreboard")
    M = "V_MODEL_SCOREBOARD"
    p.text("title", 20, 5, 1240, 75, [("Which model did best on live forecasts?", 22, True),
                                       ("Live = logged before the official number came out. "
                                        "Lower miss is better; band coverage should be near 80%.", 11, False)])
    p.chart("score", 20, 90, 1240, 330, "tableEx",
            {"Values": [col(M, "COMPONENT", "What is forecast"), col(M, "MODEL", "Model"), col(M, "ROLE", "Role"),
                        col(M, "FORECASTS_SCORED", "Forecasts"), col(M, "MEAN_ABS_PCT_ERROR", "Average miss %"),
                        col(M, "BIAS_PCT", "Bias %"), col(M, "COVERAGE_80_PCT", "In 80% band %"),
                        col(M, "WORST_ABS_PCT_ERROR", "Worst miss %"), col(M, "RANK_IN_COMPONENT", "Rank")]},
            heading="Model scoreboard", sort=(col(M, "COMPONENT"), "Ascending"))
    F = "V_FORECAST_VS_ACTUAL"
    p.chart("fva", 20, 435, 1240, 265, "tableEx",
            {"Values": [col(F, "TARGET_MONTH", "Month"), col(F, "COMPONENT", "What is forecast"),
                        col(F, "MODEL", "Model"), col(F, "FORECAST_ASOF", "Forecast made"),
                        col(F, "FORECAST", "Forecast (Rs cr)"), col(F, "ACTUAL", "Actual (Rs cr)"),
                        col(F, "PCT_ERROR", "Miss %"), col(F, "IN80", "Inside 80% band")]},
            heading="Every live forecast with its result", sort=(col(F, "COMPONENT"), "Ascending"))
    pages.append(p)

    p = Page("states", "States")
    p.text("title", 20, 5, 1240, 75, [("Which states grew fastest?", 22, True),
                                       ("Latest month against the same month last year. States collecting under "
                                        "Rs 100 crore a year earlier are not ranked, because tiny bases give huge %.",
                                        11, False)])
    p.slicer("region", 20, 90, 300, 80, col(S, "REGION", "Region"), "Region")
    p.card("month", 335, 90, 300, 80, agg(S, "MONTH_START", "Month", fn=4), "Month shown")
    p.chart("bar", 20, 185, 620, 515, "clusteredBarChart",
            {"Category": [col(S, "STATE_NAME", "State")], "Y": [measure(S, "State YoY % (ranked)", "Growth %")]},
            heading="Growth from a year earlier (%)", sort=(measure(S, "State YoY % (ranked)"), "Descending"))
    p.chart("table", 655, 90, 605, 610, "tableEx",
            {"Values": [col(S, "YOY_RANK", "Rank"), col(S, "STATE_NAME", "State"), col(S, "REGION", "Region"),
                        agg(S, "GROSS_CR", "Gross (Rs cr)"), agg(S, "GROSS_PREV_YEAR_CR", "A year earlier (Rs cr)"),
                        agg(S, "YOY_PCT", "Growth %"), agg(S, "SHARE_OF_TOTAL_PCT", "Share of India %")]},
            heading="All states and territories", sort=(col(S, "YOY_RANK"), "Ascending"))
    pages.append(p)

    p = Page("alerts", "Alerts")
    p.text("title", 20, 5, 1240, 75, [("Where did the forecast miss?", 22, True),
                                       ("An alert means the actual number fell outside the forecast's 80% band. "
                                        "High = the miss was also bigger than the limit for that series.", 11, False)])
    p.card("c1", 20, 90, 250, 100, measure(A, "Alerts"), "Alerts")
    p.card("c2", 285, 90, 250, 100, measure(A, "High alerts"), "High alerts")
    p.slicer("src", 550, 90, 340, 100, col(A, "SOURCE", "Source"), "Live or backtest")
    p.slicer("sev", 905, 90, 355, 100, col(A, "SEVERITY", "Severity"), "Severity")
    p.chart("table", 20, 205, 1240, 495, "tableEx",
            {"Values": [col(A, "MONTH_START", "Month"), col(A, "SOURCE", "Source"),
                        col(A, "COMPONENT", "What is forecast"), col(A, "UNIT_CODE", "State code"),
                        col(A, "MODEL", "Model"), col(A, "PCT_ERROR", "Miss %"), col(A, "LIMIT_PCT", "Limit %"),
                        col(A, "SEVERITY", "Severity")]},
            heading="Alerts, newest first", sort=(col(A, "MONTH_START"), "Descending"))
    pages.append(p)
    return pages


def write_report(theme_dir: Path, first_page: str | None = None) -> None:
    root = OUT / f"{NAME}.Report"
    d = root / "definition"
    if d.exists():
        shutil.rmtree(d)
    (d / "pages").mkdir(parents=True)
    write_json(root / "definition.pbir", {
        "$schema": f"{SCHEMA}/item/report/definitionProperties/2.0.0/schema.json",
        "version": "4.0", "datasetReference": {"byPath": {"path": f"../{NAME}.SemanticModel"}}})
    theme = sorted(theme_dir.glob("CY*.json"))[-1]
    res = root / "StaticResources" / "SharedResources" / "BaseThemes"
    res.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(theme, res / theme.name)
    write_json(d / "version.json", {"$schema": f"{SCHEMA}/item/report/definition/versionMetadata/1.0.0/schema.json",
                                    "version": "2.0.0"})
    write_json(d / "report.json", {
        "$schema": f"{SCHEMA}/item/report/definition/report/{REPORT_V}/schema.json",
        "themeCollection": {"baseTheme": {"name": theme.stem, "type": "SharedResources",
                                          "reportVersionAtImport": {"visual": VISUAL_V, "report": REPORT_V,
                                                                    "page": PAGE_V}}},
        "resourcePackages": [{"name": "SharedResources", "type": "SharedResources",
                              "items": [{"name": theme.stem, "path": f"BaseThemes/{theme.name}",
                                         "type": "BaseTheme"}]}],
        "settings": {"useStylableVisualContainerHeader": True, "defaultDrillFilterOtherVisuals": True,
                     "allowChangeFilterTypes": True, "useEnhancedTooltips": True},
    })
    pages = build_pages()
    write_json(d / "pages" / "pages.json", {
        "$schema": f"{SCHEMA}/item/report/definition/pagesMetadata/1.0.0/schema.json",
        "pageOrder": [p.name for p in pages], "activePageName": first_page or pages[0].name})
    for p in pages:
        pd_ = d / "pages" / p.name
        write_json(pd_ / "page.json", {"$schema": f"{SCHEMA}/item/report/definition/page/{PAGE_V}/schema.json",
                                       "name": p.name, "displayName": p.display, "displayOption": "FitToPage",
                                       "height": 720, "width": 1280})
        for v in p.visuals:
            write_json(pd_ / "visuals" / v["name"] / "visual.json", v)


def write_measures_dax() -> None:
    """A readable copy of the measures, for reviewing or pasting into another report."""
    out = ["// Measures in the GST-Warehouse Power BI model. Written by scripts/build_powerbi_project.py:",
           "// edit MEASURES there, not this file. Names are UPPER CASE, as Snowflake returns them.", ""]
    table = None
    for t, name, dax, _fmt in MEASURES:
        if t != table:
            out += [f"// ---- {t}", ""]
            table = t
        body = dax.split("\n")
        out.append(f"[{name}] =" if len(body) > 1 else f"[{name}] = {dax}")
        if len(body) > 1:
            out += ["    " + line for line in body]
        out.append("")
    (OUT / "measures.dax").write_text("\n".join(out), encoding="utf-8")


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--exports", type=Path, default=REPO / "exports")
    ap.add_argument("--theme", type=Path, default=DEFAULT_THEME, help="folder with Power BI's CY*.json base themes")
    ap.add_argument("--page", help="page to open on (overview, track_record, models, states, alerts)")
    ap.add_argument("--source", choices=["csv", "snowflake"], default="csv",
                    help="where the tables read from (default csv; don't commit a snowflake build)")
    args = ap.parse_args()
    missing = [v for v in VIEWS if not (args.exports / f"{v}.csv").exists()]
    if missing:
        raise SystemExit(f"Missing exports {missing}. Run: python -m warehouse.export")
    write_semantic_model(args.exports.resolve(), args.source)
    write_measures_dax()
    write_report(args.theme, args.page)
    write_json(OUT / f"{NAME}.pbip", {
        "$schema": f"{SCHEMA}/pbip/pbipProperties/1.0.0/schema.json", "version": "1.0",
        "artifacts": [{"report": {"path": f"{NAME}.Report"}}], "settings": {"enableAutoRecovery": True}})
    print(f"Wrote {OUT / (NAME + '.pbip')}")


if __name__ == "__main__":
    main()
