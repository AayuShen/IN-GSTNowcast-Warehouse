# The Snowflake run, in screenshots

These come from the first load into a Snowflake trial account on 21 Dec 2026 (Standard edition, AWS Mumbai, X-Small warehouse). The trial ends around 20 Jan 2027, so these screenshots are the record that it ran. The queries behind them are in `sql/snowflake/10_proof_queries.sql`.

Everything was run as `GST_LOADER`, a role that can only touch this project's database.

## 1. The warehouse
`GST_WH` is X-Small and switches itself off after 1 minute idle. The bars show the two loads. The warehouse sat switched off the rest of the time, so the trial credits barely moved.

![GST_WH warehouse page with activity over the last hour](img/snowflake-2-warehouse.jpg)

## 2. How the data got in
The Python loader (`python -m warehouse.load --backend snowflake`) sends each landing table as one bulk load. Each row below is one of those loads.

![Query history showing nine bulk loads, one per landing table](img/snowflake-8-load-history.jpg)

## 3. Every table and its row count
9 landing tables (the project's files, as they are) and 9 analytics tables (the star schema built from them). The counts match the local DuckDB build.

![All 18 tables with row counts](img/snowflake-3-tables.png)

## 4. The 13 data checks, run inside Snowflake
Each number is how many rows break the rule. All 13 are 0.

![All 13 data checks returning 0](img/snowflake-4-checks.png)

## 5. The views answer real questions
The views and a backtest query in the database tree:

![Database tree with the 10 views, and a backtest accuracy query](img/snowflake-1-query.jpg)

Monthly gross GST since April 2021, drawn by Snowsight's own chart from `v_national_monthly`:

![Bar chart of monthly gross GST](img/snowflake-5-national-chart.jpg)

Fastest-growing states in November 2026 (`v_state_latest`):

![Top 10 states by year-on-year growth](img/snowflake-6-states.jpg)

How each forecasting model did once the real number came out (`v_model_scoreboard`):

![Model scoreboard](img/snowflake-7-models.jpg)

## 6. Power BI reading from Snowflake
The Power BI report was rebuilt to read from Snowflake (`build_powerbi_project.py --source snowflake`) and refreshed. It signed in with the same key pair and role. The report shows the same numbers as the CSV version:

![Power BI report refreshed from Snowflake](img/powerbi-snowflake-1-report.jpg)

Snowflake's own query history shows the refresh: one read per view, by `GST_LOADER` on `GST_WH`. `V_DATA_FRESHNESS` shows 0 rows produced. Snowflake counts 0 for every read of that one-row view, including plain `select *` queries that did return its row.

![Snowflake query history showing Power BI reading all 10 views](img/powerbi-snowflake-2-query-history.jpg)

## 7. Features only Snowflake has

Everything above runs the same SQL as DuckDB. These three use features DuckDB doesn't have. They were set up on 21 Dec 2026.

### A spending cap (resource monitor)
`sql/snowflake/20_admin_extras.sql`, run once as the admin. The monitor `GST_MONTHLY_CAP` allows 10 credits a month. It sends an email at 75%, the warehouse stops taking new work at 100%, and it stops at once at 110%. An X-Small warehouse uses 1 credit an hour, and a monthly load takes a few minutes, so the cap only matters if something runs away.

![The project warehouse and its resource monitor](img/snowflake-9-spending-cap.png)

### Data checks on a schedule (Task)
The Task `GST_MONTHLY_CHECKS` runs the 13 data checks inside Snowflake at 09:00 IST on the 3rd of each month. It keeps the results in `ANALYTICS.CHECK_HISTORY`. The checks come from `sql/90_checks.sql`, the same file the Python load uses, so the two can't drift apart. The task as plain SQL is in `sql/snowflake/30_check_task.sql`.

```powershell
.venv\Scripts\python.exe -m warehouse.snowflake_features task
```

That creates the task, turns its schedule on, and runs it once. The first run succeeded at 11:45 IST:

![The task, its monthly schedule and its first run](img/snowflake-10-task.png)

What it stored: all 13 checks, 0 rows breaking any rule.

![The check results the task stored](img/snowflake-11-check-history.png)

### Zero-copy clone and Time Travel
```powershell
.venv\Scripts\python.exe -m warehouse.snowflake_features time-travel
```

1. It clones the `ANALYTICS` schema into `ANALYTICS_DEV`. A clone shares the original's storage, so it's instant and costs nothing until it's changed.
2. In the clone, it deletes every month from April 2025 (20 rows), the kind of mistake a bad load makes.
3. It reads the table as it was just before the delete, with `before(statement => <the delete's query id>)`, and puts the 20 rows back.
4. It drops a table and brings it back with `undrop`.

The real `ANALYTICS` schema is never touched; step 11 checks it still has 113 rows. On this Standard edition trial, Time Travel keeps 1 day of history. Each step is kept in `ANALYTICS_DEV.RESTORE_LOG`:

![Clone, delete, restore with Time Travel, drop and undrop](img/snowflake-12-time-travel.png)

The clone stays as a dev copy. To remove it: `drop schema gstnowcast.analytics_dev;`
