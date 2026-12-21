r"""Build the Tableau workbook for the GST warehouse from code.

Writes two files:
  tableau/GST-Warehouse.twb    the workbook as plain XML (kept in git, so changes show up in diffs)
  tableau/GST-Warehouse.twbx   the same workbook packed with its data, the file you open

The data comes from the CSV files that `python -m warehouse.export` writes to exports/.
Tableau Public can't connect to Snowflake and only opens workbooks whose data is an
extract, so each source is copied into a .hyper extract (Tableau's file format) with
the tableauhyperapi package, and packed into the .twbx.

Two dashboards:
  GST at a glance          monthly line, financial-year bars, fastest-growing states, backtest miss %
  Forecasts and states     a filled map of India coloured by growth, and the forecast against the
                           actual figure with the 80% range (the two charts the Power BI report lacks)

Run:  python scripts/build_tableau_workbook.py [--exports PATH]   (needs: pip install tableauhyperapi)
"""
from __future__ import annotations

import argparse
import zipfile
from datetime import datetime
from pathlib import Path

import pandas as pd
from xml.sax.saxutils import escape, quoteattr

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "tableau" / "GST-Warehouse.twb"
PACKED = OUT.with_suffix(".twbx")
BUILD = REPO / "build" / "tableau"  # extracts are written here, then packed

# Tableau's map knows Indian states by these names; the warehouse uses shorter ones.
MAP_NAMES = {
    "Dadra & Nagar Haveli and Daman & Diu": "Dadra and Nagar Haveli and Daman and Diu",
    "Jammu & Kashmir + Ladakh": "Jammu and Kashmir",  # the warehouse reports the two together
}
BAND_FROM = "2023-01-01"  # the forecast chart shows the last few years, so the lines stay readable


def _top_states(df: pd.DataFrame) -> pd.DataFrame:
    return df[(df.in_ranking.astype(str).str.lower() == "true") & (df.yoy_rank <= 12)]


def _state_map(df: pd.DataFrame) -> pd.DataFrame:
    df = df[df.in_ranking.astype(str).str.lower() == "true"].copy()
    df["map_name"] = df.state_name.map(lambda n: MAP_NAMES.get(n, n.replace(" & ", " and ")))
    df["country"] = "India"
    return df


def _national_backtest(df: pd.DataFrame) -> pd.DataFrame:
    return df[(df.component == "total") & (df.covid_window.astype(str).str.lower() == "false")]


def _forecast_band(df: pd.DataFrame) -> pd.DataFrame:
    """One row per month and line, so one line chart draws all four lines. The two edges of the 80% range
    share a colour (line = "80% range") and are kept apart by the edge column."""
    df = _national_backtest(df)
    df = df[df.month_start >= BAND_FROM]
    names = {"actual": ("Actual", "-"), "forecast": ("Forecast", "-"),
             "lo80": ("80% range", "low"), "hi80": ("80% range", "high")}
    long = df.melt(id_vars=["month_start"], value_vars=list(names), var_name="col", value_name="value_cr")
    long["line"] = long.col.map(lambda c: names[c][0])
    long["edge"] = long.col.map(lambda c: names[c][1])
    return long


# Datasources: key -> caption, csv file, columns {name: (tableau datatype, caption[, geographic role])},
# and a prepare step that filters or reshapes the CSV before it goes into the extract.
SOURCES = {
    "national": dict(caption="National monthly", file="v_national_monthly.csv", columns={
        "month_start": ("date", "Date"), "fiscal_label": ("string", "Financial year"),
        "gross_gst_cr": ("real", "Gross GST (Rs cr)"), "yoy_pct": ("real", "Growth on a year earlier (%)")}),
    "fy": dict(caption="Financial year totals", file="v_fiscal_year_totals.csv", columns={
        "fiscal_label": ("string", "Financial year"), "gross_gst_cr": ("real", "Gross GST (Rs cr)")}),
    "states": dict(caption="States, latest month", file="v_state_latest.csv", prepare=_top_states, columns={
        "state_name": ("string", "State"), "region": ("string", "Region"),
        "yoy_pct": ("real", "Growth on a year earlier (%)"), "yoy_rank": ("real", "Rank")}),
    "statemap": dict(caption="State map, latest month", file="v_state_latest.csv", prepare=_state_map, columns={
        "map_name": ("string", "State", "[State].[Name]"), "country": ("string", "Country", "[Country].[Name]"),
        "state_name": ("string", "State (warehouse name)"), "region": ("string", "Region"),
        "yoy_pct": ("real", "Growth on a year earlier (%)")}),
    "backtest": dict(caption="Backtest tracker, national", file="v_backtest_tracker.csv",
                     prepare=_national_backtest, columns={
        "month_start": ("date", "Date"), "abs_pct_error": ("real", "Miss (%)")}),
    "band": dict(caption="Forecast against actual, national", file="v_backtest_tracker.csv",
                 prepare=_forecast_band, columns={
        "month_start": ("date", "Date"), "line": ("string", "Line"), "edge": ("string", "Edge of range"),
        "value_cr": ("real", "Gross GST (Rs cr)")}),
}


def source_frame(key: str, exports: Path) -> pd.DataFrame:
    src = SOURCES[key]
    df = pd.read_csv(exports / src["file"])
    if src.get("prepare"):
        df = src["prepare"](df)
    return df[list(src["columns"])]


def a(value) -> str:
    return quoteattr(str(value))


def ds_name(key: str) -> str:
    return f"federated.gst_{key}"


def role_of(dtype: str) -> tuple[str, str]:
    if dtype in ("real", "integer"):
        return "measure", "quantitative"
    return ("dimension", "ordinal") if dtype == "date" else ("dimension", "nominal")


STAMP = datetime.now().strftime("%m/%d/%Y %I:%M:%S %p")


def extract_path(key: str) -> str:
    return f"Data/Extracts/gst_{key}.hyper"


def write_extract(key: str, exports: Path) -> Path:
    """Copy the columns a source uses from its CSV into a .hyper file (schema Extract, table Extract)."""
    from tableauhyperapi import (Connection, CreateMode, HyperProcess, Inserter, SqlType, TableDefinition,
                                 TableName, Telemetry)

    cols = {c: spec[0] for c, spec in SOURCES[key]["columns"].items()}
    df = source_frame(key, exports)
    sql = {"date": SqlType.date(), "real": SqlType.double(), "string": SqlType.text(), "bool": SqlType.bool(),
           "boolean": SqlType.bool(), "integer": SqlType.big_int()}
    table = TableDefinition(TableName("Extract", "Extract"),
                            [TableDefinition.Column(c, sql[t]) for c, t in cols.items()])
    rows = []
    for rec in df.itertuples(index=False):
        row = []
        for c, t in cols.items():
            v = getattr(rec, c)
            if pd.isna(v):
                row.append(None)
            elif t == "date":
                row.append(pd.Timestamp(v).date())
            elif t == "boolean":
                row.append(str(v).strip().lower() == "true")
            elif t == "real":
                row.append(float(v))
            else:
                row.append(str(v))
        rows.append(row)
    path = BUILD / extract_path(key)
    path.parent.mkdir(parents=True, exist_ok=True)
    with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={"log_dir": str(BUILD)}) as hyper:
        with Connection(hyper.endpoint, path, CreateMode.CREATE_AND_REPLACE) as con:
            con.catalog.create_schema("Extract")
            con.catalog.create_table(table)
            with Inserter(con, table) as ins:
                ins.add_rows(rows)
                ins.execute()
    return path


def column_xml(key: str, column: str) -> str:
    dtype, label, *geo = SOURCES[key]["columns"][column]
    role, typ = role_of(dtype)
    sem = f" semantic-role={a(geo[0])}" if geo else ""
    return (f"<column caption={a(label)} datatype={a(dtype)} name={a('[' + column + ']')} role={a(role)}"
            f"{sem} type={a(typ)} />")


def datasource_xml(key: str, exports: Path) -> str:
    caption, filename, spec = SOURCES[key]["caption"], SOURCES[key]["file"], SOURCES[key]["columns"]
    conn = f"textscan.gst_{key}"
    folder = str(exports).replace("\\", "/")
    out = [f"    <datasource caption={a(caption)} inline='true' name={a(ds_name(key))} version='18.1'>",
           "      <connection class='federated'>",
           "        <named-connections>",
           f"          <named-connection caption={a(filename)} name={a(conn)}>",
           f"            <connection class='textscan' directory={a(folder)} filename={a(filename)} password='' server='' />",
           "          </named-connection>",
           "        </named-connections>",
           f"        <relation connection={a(conn)} name={a(filename)} table={a('[' + filename.replace('.', '#') + ']')} type='table'>",
           "          <columns character-set='UTF-8' header='yes' locale='en_US' separator=','>"]
    # Tableau reads the full header itself; listing the columns we use is enough for it to map types.
    out.append("          </columns>")
    out.append("        </relation>")
    out.append("      </connection>")
    out.append("      <aliases enabled='yes' />")
    for c in spec:
        out.append("      " + column_xml(key, c))
    out += [
        "      <extract count='-1' enabled='true' units='records'>",
        f"        <connection class='hyper' dbname={a(extract_path(key))} default-settings='hyper' schema='Extract' "
        f"tablename='Extract' update-time={a(STAMP)}>",
        "          <relation name='Extract' table='[Extract].[Extract]' type='table' />",
        "        </connection>",
        "      </extract>",
    ]
    out.append("    </datasource>")
    return "\n".join(out)


class Sheet:
    def __init__(self, name: str, key: str, mark: str):
        self.name, self.key, self.mark = name, key, mark
        self.instances: dict[str, tuple[str, str, str]] = {}  # instance name -> (column, derivation, type)
        self.rows = self.cols = ""
        self.color = ""
        self.encodings: list[tuple[str, str]] = []  # extra (encoding, field) pairs, e.g. lod, geometry
        self.y_range: tuple[float, float] | None = None  # fixed value axis, instead of starting at zero
        self.filters: list[str] = []
        self.sort = ""

    def ref(self, column: str, derivation: str) -> str:
        prefix, suffix, typ = {
            "Sum": ("sum", "qk", "quantitative"), "Avg": ("avg", "qk", "quantitative"),
            "None": ("none", "nk", "nominal"), "Month-Trunc": ("tmn", "qk", "quantitative"),
        }[derivation]
        inst = f"[{prefix}:{column}:{suffix}]"
        self.instances[inst] = (column, derivation, typ)
        return f"[{ds_name(self.key)}].{inst}"

    def member_filter(self, column: str, member: str) -> None:
        col = self.ref(column, "None")
        self.filters.append(
            f"        <filter class='categorical' column={a(col)}>\n"
            f"          <groupfilter function='member' level={a('[none:' + column + ':nk]')} member={a(member)} "
            "user:ui-domain='database' user:ui-enumeration='inclusive' user:ui-marker='enumerate' />\n"
            "        </filter>")

    def style_xml(self) -> str:
        if not self.y_range:
            return "        <style />"
        lo, hi = self.y_range
        return ("        <style>\n          <style-rule element='axis'>\n"
                f"            <encoding attr='space' class='0' field={a(self.rows)} field-type='quantitative' "
                f"max='{hi:g}' min='{lo:g}' range-type='fixed' scope='rows' type='space' />\n"
                "          </style-rule>\n        </style>")

    def xml(self) -> str:
        ds = ds_name(self.key)
        caption = SOURCES[self.key]["caption"]
        deps = []
        for c in sorted({v[0] for v in self.instances.values()}):
            deps.append("            " + column_xml(self.key, c))
        for inst, (c, der, typ) in self.instances.items():
            deps.append(f"            <column-instance column={a('[' + c + ']')} derivation={a(der)} name={a(inst)} "
                        f"pivot='key' type={a(typ)} />")
        pairs = ([("color", self.color)] if self.color else []) + self.encodings
        enc = ""
        if pairs:
            enc = ("\n            <encodings>\n"
                   + "\n".join(f"              <{e} column={a(f)} />" for e, f in pairs)
                   + "\n            </encodings>")
        maps = ("          <mapsources>\n            <mapsource name='Tableau' />\n          </mapsources>"
                if self.mark == "Multipolygon" else None)
        return "\n".join([
            f"    <worksheet name={a(self.name)}>",
            "      <table>",
            "        <view>",
            f"          <datasources>\n            <datasource caption={a(caption)} name={a(ds)} />\n          </datasources>",
            *([maps] if maps else []),
            f"          <datasource-dependencies datasource={a(ds)}>",
            *deps,
            "          </datasource-dependencies>",
            *self.filters,
            *([self.sort] if self.sort else []),
            "          <aggregation value='true' />",
            "        </view>",
            self.style_xml(),
            "        <panes>",
            "          <pane selection-relaxation-option='selection-relaxation-allow'>",
            "            <view>\n              <breakdown value='auto' />\n            </view>",
            f"            <mark class={a(self.mark)} />{enc}",
            "          </pane>",
            "        </panes>",
            f"        <rows>{self.rows}</rows>",
            f"        <cols>{self.cols}</cols>",
            "      </table>",
            "    </worksheet>",
        ])


def build_sheets() -> dict[str, Sheet]:
    s1 = Sheet("Gross GST each month", "national", "Line")
    s1.cols = s1.ref("month_start", "Month-Trunc")
    s1.rows = s1.ref("gross_gst_cr", "Sum")

    s2 = Sheet("Total by financial year", "fy", "Bar")
    s2.rows = s2.ref("fiscal_label", "None")
    s2.cols = s2.ref("gross_gst_cr", "Sum")

    s3 = Sheet("Fastest-growing states", "states", "Bar")
    s3.rows = s3.ref("state_name", "None")
    s3.cols = s3.ref("yoy_pct", "Sum")  # one row per state, so the sum is the state's own figure
    s3.color = s3.ref("region", "None")
    s3.sort = f"          <sort class='computed' column={a(s3.rows)} direction='DESC' using={a(s3.cols)} />"

    s4 = Sheet("Backtest miss % by month", "backtest", "Bar")
    s4.cols = s4.ref("month_start", "Month-Trunc")
    s4.rows = s4.ref("abs_pct_error", "Sum")  # one row per month for the national total

    # Filled map: Tableau places each state from its name (the State geographic role) and draws its shape.
    s5 = Sheet("Growth by state", "statemap", "Multipolygon")
    ds = f"[{ds_name('statemap')}]"
    s5.rows = f"{ds}.[Latitude (generated)]"
    s5.cols = f"{ds}.[Longitude (generated)]"
    s5.color = s5.ref("yoy_pct", "Sum")
    s5.encodings = [("lod", s5.ref("country", "None")), ("lod", s5.ref("map_name", "None")),
                    ("geometry", f"{ds}.[Geometry (generated)]")]

    s6 = Sheet("Forecast against actual", "band", "Line")
    s6.cols = s6.ref("month_start", "Month-Trunc")
    s6.rows = s6.ref("value_cr", "Sum")
    s6.color = s6.ref("line", "None")
    s6.encodings = [("lod", s6.ref("edge", "None"))]
    s6.y_range = (100000, 260000)  # Rs crore; every month since 2023 falls inside this
    return {s.name: s for s in (s1, s2, s3, s4, s5, s6)}


def text_zone(zone_id: int, h: int, title: str, lines: list[str]) -> list[str]:
    out = [f"          <zone h='{h}' id='{zone_id}' type-v2='text' w='100000' x='0' y='0'>",
           "            <formatted-text>",
           f"              <run bold='true' fontsize='18'>{escape(title)}</run>"]
    for line in lines:
        # Tableau starts a new line at a run holding "\u00c6" plus a line feed (its own marker).
        out += ["              <run>\u00c6&#10;</run>", f"              <run fontsize='10'>{escape(line)}</run>"]
    return out + ["            </formatted-text>", "          </zone>"]


def dashboard_xml(name: str, title: str, lines: list[str], zones: list[tuple]) -> str:
    """zones: (sheet name, x, y, w, h) on a 100000 x 100000 grid, or (sheet name, x, y, w, h, legend field)."""
    out = text_zone(2, 12000, title, lines)
    for i, (sheet, x, y, w, h, *legend) in enumerate(zones, start=3):
        if legend:
            out.append(f"          <zone h='{h}' id='{i}' name={a(sheet)} pane-specification-id='0' "
                       f"param={a(legend[0])} type-v2='color' w='{w}' x='{x}' y='{y}' />")
        else:
            out.append(f"          <zone h='{h}' id='{i}' name={a(sheet)} w='{w}' x='{x}' y='{y}' />")
    return "\n".join([
        f"    <dashboard name={a(name)}>",
        "      <style />",
        "      <size maxheight='900' maxwidth='1400' minheight='900' minwidth='1400' sizing-mode='fixed' />",
        "      <zones>",
        "        <zone h='100000' id='1' type-v2='layout-basic' w='100000' x='0' y='0'>",
        *out,
        "        </zone>",
        "      </zones>",
        "    </dashboard>",
    ])


def build_dashboards(sh: dict[str, Sheet]) -> dict[str, str]:
    top, half = 12000, 44000
    glance = dashboard_xml(
        "GST at a glance", "India GST at a glance",
        ["Gross GST in Rs crore, from the IN-GSTNowcast warehouse. States: the 12 fastest-growing on a year "
         "earlier, in the latest month.",
         "Backtest miss: how far the model was off on past months it had not seen (national total, COVID months "
         "left out)."],
        [("Gross GST each month", 0, top, 60000, half), ("Total by financial year", 60000, top, 40000, half),
         ("Fastest-growing states", 0, top + half, 40000, half),
         ("Backtest miss % by month", 50000, top + half, 50000, half),
         ("Fastest-growing states", 40000, top + half, 10000, half, sh["Fastest-growing states"].color)])
    forecasts = dashboard_xml(
        "Forecasts and states", "Where GST is growing, and how close the forecasts came",
        ["Map: each state's growth on a year earlier in the latest month (Ladakh is counted with Jammu and "
         "Kashmir).",
         "Right: the model's forecast for each month against what came in, with its 80% range (national total, "
         "from 2023)."],
        [("Growth by state", 0, top, 45000, 100000 - top),
         ("Growth by state", 37000, top, 8000, 30000, sh["Growth by state"].color),
         ("Forecast against actual", 45000, top, 43000, 100000 - top),
         ("Forecast against actual", 88000, top, 12000, 40000, sh["Forecast against actual"].color)])
    return {"GST at a glance": glance, "Forecasts and states": forecasts}


CARDS = """      <cards>
        <edge name='left'>
          <strip size='160'>
            <card type='pages' />
            <card type='filters' />
            <card type='marks' />
          </strip>
        </edge>
        <edge name='top'>
          <strip size='2147483647'>
            <card type='columns' />
          </strip>
          <strip size='2147483647'>
            <card type='rows' />
          </strip>
          <strip size='31'>
            <card type='title' />
          </strip>
        </edge>
      </cards>"""


def windows_xml(sheets: dict[str, Sheet], dashboards: dict[str, str], open_on: str) -> str:
    out = ["  <windows source-height='30'>"]
    for name in sheets:
        out.append(f"    <window class='worksheet' name={a(name)}>\n{CARDS}\n    </window>")
    members = {"GST at a glance": ["Gross GST each month", "Total by financial year", "Fastest-growing states",
                                   "Backtest miss % by month"],
               "Forecasts and states": ["Growth by state", "Forecast against actual"]}
    for name in dashboards:
        views = "\n".join(f"        <viewpoint name={a(v)} />" for v in members[name])
        big = " maximized='true'" if name == open_on else ""
        out.append(f"    <window class='dashboard'{big} name={a(name)}>\n"
                   f"      <viewpoints>\n{views}\n      </viewpoints>\n      <active id='-1' />\n    </window>")
    out.append("  </windows>")
    return "\n".join(out)


def build(exports: Path, open_on: str = "Forecasts and states") -> str:
    sheets = build_sheets()
    dashboards = build_dashboards(sheets)
    return "\n".join([
        "<?xml version='1.0' encoding='utf-8' ?>",
        "<!-- Written by scripts/build_tableau_workbook.py. Edit the script, not this file. -->",
        "<workbook original-version='18.1' source-build='2024.1.0 (20241.24.0312.0830)' source-platform='win' "
        "version='18.1' xmlns:user='http://www.tableausoftware.com/xml/user'>",
        "  <preferences>\n    <preference name='ui.encoding.shelf.height' value='24' />\n"
        "    <preference name='ui.shelf.height' value='26' />\n  </preferences>",
        "  <datasources>",
        *[datasource_xml(k, exports) for k in SOURCES],
        "  </datasources>",
        "  <worksheets>",
        *[s.xml() for s in sheets.values()],
        "  </worksheets>",
        "  <dashboards>",
        *dashboards.values(),
        "  </dashboards>",
        windows_xml(sheets, dashboards, open_on),
        "</workbook>",
        "",
    ])


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--exports", type=Path, default=REPO / "exports")
    ap.add_argument("--open-on", default="Forecasts and states", choices=["Forecasts and states", "GST at a glance"],
                    help="the dashboard Tableau shows first")
    args = ap.parse_args()
    exports = args.exports.resolve()
    missing = sorted({src["file"] for src in SOURCES.values() if not (exports / src["file"]).exists()})
    if missing:
        raise SystemExit(f"Missing exports {missing}. Run: python -m warehouse.export")
    OUT.parent.mkdir(exist_ok=True)
    twb = build(exports, args.open_on)
    OUT.write_text(twb.replace(f"update-time={a(STAMP)}", "update-time=''"), encoding="utf-8")  # stable in git
    extracts = {key: write_extract(key, exports) for key in SOURCES}
    with zipfile.ZipFile(PACKED, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(OUT.name, twb)
        for key, path in extracts.items():
            z.write(path, extract_path(key))
    print(f"Wrote {OUT}")
    print(f"Wrote {PACKED} ({PACKED.stat().st_size / 1024:.0f} KB)")


if __name__ == "__main__":
    main()
