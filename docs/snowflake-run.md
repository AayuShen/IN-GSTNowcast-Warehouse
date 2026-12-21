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
