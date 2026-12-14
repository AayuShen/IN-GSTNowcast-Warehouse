# Power BI report

## Install
Use the **Power BI Desktop installer from the Microsoft Download Center**, not the Microsoft Store version, so you can choose where it goes. Install it to `E:\DevTools\PowerBI`. It's free and Windows only.

## Connect
1. **Get data → Snowflake.** Server: `<account identifier>.snowflakecomputing.com`. Warehouse: `GST_WH`.
2. Sign in, then pick the views in `GSTNOWCAST → ANALYTICS`. Start with: `V_NATIONAL_MONTHLY`, `V_BACKTEST_TRACKER`, `V_FORECAST_VS_ACTUAL`, `V_MODEL_SCOREBOARD`, `V_STATE_GROWTH`, `V_ERROR_ALERTS`, `V_DATA_FRESHNESS`.
3. Choose **Import** (simpler, and it doesn't keep the warehouse running).

No Snowflake account yet? Use **Get data → Text/CSV** on the files in `exports/` (run `python -m warehouse.export` first). The report looks the same, but you can't then say it's connected to Snowflake.

## Measures
Paste the measures from `powerbi/measures.dax`.

## Pages
1. **Overview:** cards for Latest month, Gross GST, Latest YoY %, plus a line chart of `GROSS_GST_CR` by month with `AVG_3M_CR`.
2. **Forecast track record:** a line chart of actual against forecast from `V_BACKTEST_TRACKER` (component = total), with a shaded band from `LO80` to `HI80`. Add cards for Backtest average miss % and Band coverage %.
3. **Model scoreboard:** a table from `V_MODEL_SCOREBOARD`, sorted by `MEAN_ABS_PCT_ERROR`.
4. **States:** a filled map or bar chart from `V_STATE_GROWTH`, with a month slicer and a region slicer. Rank by `YOY_RANK`.
5. **Alerts:** a table from `V_ERROR_ALERTS`, filtered to severity = high, newest first.

Save the file as `powerbi/GST-Warehouse.pbix` and add screenshots to `docs/img/`.
