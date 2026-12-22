# IN-GSTNowcast Warehouse

A SQL data warehouse for [IN-GSTNowcast](https://github.com/AayuShen/IN-GSTNowcast) (that repo is private for now), my project that forecasts India's monthly GST collections before the official numbers come out.

The forecasting project writes CSV files and append-only logs. This repo loads them into a warehouse with clean layers, runs data checks, and serves views that Power BI and Tableau read. The same SQL runs on **Snowflake** (cloud) and on **DuckDB** (a local file, used for development and tests).

```mermaid
flowchart LR
    A[IN-GSTNowcast<br/>CSV files and forecast logs] -->|python -m warehouse.load| B[landing<br/>raw tables]
    B --> C[analytics<br/>dimensions and facts]
    C --> D[analytics views]
    D --> E[Power BI]
    D -->|CSV export| F[Tableau Public]
    C --> G[data checks<br/>stop the load if broken]
```

## What's in it

| Layer | Tables | What it holds |
|---|---|---|
| landing | 9 tables | The project's files as they are, with types fixed |
| dimensions | `dim_month`, `dim_state`, `dim_model`, `alert_threshold` | Calendar with the Indian financial year (April to March), states with regions, every model logged |
| facts | `fact_gst_national`, `fact_gst_state`, `fact_forecast`, `fact_forecast_score`, `fact_backtest_error` | Official numbers, every forecast ever logged, live scores, and the backtest since 2021 |
| views | 10 views | YoY growth, rolling totals, state rankings, model scoreboard, alerts, forecast revisions, data freshness |

On the real data today: 113 months of national GST, 4,172 state-months, 851 logged forecasts, 149 scored live forecasts and 2,840 backtest rows.

## Data checks

`sql/90_checks.sql` holds 13 rules. A hard rule that fails stops the load. Examples:

- CGST + SGST + IGST adds up to the gross figure, nationally and for every state.
- No month or state-month appears twice.
- Every scored forecast was logged **before** the official number came out. This is the project's main promise, so the warehouse checks it again.
- Forecast bands are in order (95% band outside the 80% band, point inside both).

The tests show that each rule catches the problem it is meant to catch.

## What the warehouse shows

From the local build (DuckDB, 14 Dec 2026):

- **Backtest, 2021 to Nov 2026, COVID months left out:** the national forecast was off by 3.0% on average. The actual fell inside the 80% band in 88% of months. The aim is about 80%, so the band is a little wide.
- **Live scores, Nov 2026:** the main national forecast was off by 0.7%. The state SGST-after-settlement forecasts missed their 80% band far more often than the 1 in 5 expected: the main model for 15 of 34 states, the challenger for 17 of 34. It's only one month, but the bands may be too narrow, and that's worth a look in the main project.
- **States:** only states with at least Rs 100 crore a month are ranked by growth. Lakshadweep collects a few crore a month and showed +535%, which says nothing useful.

## Snowflake run

Loaded into a Snowflake trial account (AWS Mumbai, X-Small warehouse) on 21 Dec 2026, signed in with a key pair and run as a project-only role (`GST_LOADER`). The load took under a minute, and all 13 checks passed.

To confirm Snowflake and DuckDB give the same answers, I compared all 10 views from both. Row counts and the totals of every number column match.

The first load turned up one real bug: Snowflake's pandas loader read timestamps in the wrong unit, so forecast log times showed the year 269661. The fix is one setting in `warehouse/backends.py`, and a new check (`timestamps_in_range`) now stops any load where this happens.

![Snowflake: the warehouse views and a backtest query](docs/img/snowflake-1-query.jpg)

It also uses three features that only Snowflake has:

- **A spending cap:** a resource monitor stops the warehouse at 10 credits a month.
- **Checks on a schedule:** a Task runs the 13 data checks inside Snowflake each month and keeps the results.
- **Clone and Time Travel:** a zero-copy clone of the reporting schema, a deliberate mistake in it (20 rows deleted, a table dropped), and both undone with Time Travel.

More screenshots from the run (the warehouse, the load history, every table, all 13 checks, the views and the three features) are in [docs/snowflake-run.md](docs/snowflake-run.md#7-features-only-snowflake-has).

## Power BI report

Five pages: overview, forecast track record, model scoreboard, states and alerts. It's saved as a Power BI Project (plain text files) and written by `scripts/build_powerbi_project.py`. See [docs/powerbi.md](docs/powerbi.md).

It reads the CSV exports by default, so it works with no cloud account. The same report can read straight from Snowflake (`--source snowflake`); that was done on 21 Dec 2026, and Snowflake's query history shows Power BI reading all 10 views ([screenshots](docs/snowflake-run.md#6-power-bi-reading-from-snowflake)).

![Forecast track record page](docs/img/powerbi-2-track-record.jpg)

## Tableau dashboard

Two dashboards. **Forecasts and states** has the two charts the Power BI report doesn't: a map of India coloured by each state's growth, and the forecast against the actual figure with its 80% range. **GST at a glance** has the monthly total, the financial-year totals, the fastest-growing states and the backtest miss. Tableau Public can't connect to Snowflake, so it reads the CSV exports. `scripts/build_tableau_workbook.py` writes the workbook and packs it with its data. See [docs/tableau.md](docs/tableau.md).

![Tableau: map of state growth, and forecast against actual](docs/img/tableau-3-forecasts-and-states.jpg)

## Run it

Windows PowerShell, from this folder. Python is at `E:\DevTools\Python\Runtimes\pythoncore-3.14-64`.

```powershell
E:\DevTools\Python\Runtimes\pythoncore-3.14-64\python.exe -m venv .venv
```
```powershell
.venv\Scripts\python.exe -m pip install -r requirements.txt
```
```powershell
.venv\Scripts\python.exe -m pytest -q
```
```powershell
.venv\Scripts\python.exe -m warehouse.load
```
```powershell
.venv\Scripts\python.exe -m warehouse.export
```

The load reads from `E:\Projects\IN-GSTNowcast` by default. Set `GST_PROJECT_DIR` in `.env` to change it.

- Snowflake: [docs/snowflake-setup.md](docs/snowflake-setup.md)
- Power BI: [docs/powerbi.md](docs/powerbi.md)
- Tableau Public: [docs/tableau.md](docs/tableau.md)
- After each monthly GST run: `.\scripts\refresh.ps1` (add `-Snowflake` to update the cloud copy too)

## Status

- [x] Warehouse layers, views and checks, tested on DuckDB with the real data
- [x] First load into Snowflake (21 Dec 2026, all checks pass, results match DuckDB)
- [x] Snowflake-only features: spending cap, scheduled checks Task, clone and Time Travel (21 Dec 2026)
- [x] Power BI report (reads the CSV exports by default; also run against Snowflake on 21 Dec 2026)
- [x] Tableau Public dashboards, with a state map and a forecast chart (built 21 Dec 2026 from the CSV exports; published to Tableau Public on 22 Dec 2026)

## Folder map

```
sql/10_landing.sql       landing tables
sql/20_dimensions.sql    dimensions
sql/30_facts.sql         facts
sql/40_views.sql         views for reports
sql/90_checks.sql        data checks
sql/snowflake/           Snowflake-only SQL: setup, spending cap, the checks Task, and the screenshot queries
warehouse/               Python: extract, backends (DuckDB, Snowflake), load, checks, export, Snowflake-only features
seeds/state_region.csv   my own grouping of states into regions (not an official one)
tests/                   pytest: a small fake project with hand-checked answers, plus the real data
powerbi/                 Power BI project: data model, 5 report pages, measures.dax
tableau/                 Tableau workbook: GST-Warehouse.twb (XML) and GST-Warehouse.twbx (packed with data)
scripts/                 refresh after the monthly run; make a Snowflake key pair; build the Power BI and Tableau files
```
