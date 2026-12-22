# Tableau Public dashboards

Two dashboards, in one workbook.

## Forecasts and states

The two charts the Power BI report doesn't have:

- **Growth by state:** a map of India, each state coloured by its growth on a year earlier in the latest month. Tableau places the states from their names; no map file is needed. The warehouse reports Jammu and Kashmir and Ladakh together, so the figure shows on Jammu and Kashmir.
- **Forecast against actual:** for each month since 2023, what the model forecast before the figure came out, what actually came in, and the model's 80% range (the two outer lines). When the actual line leaves the range, the model was surprised.

![Map of state growth, and forecast against actual](img/tableau-3-forecasts-and-states.jpg)

## GST at a glance

- **Gross GST each month:** the national total, in Rs crore, since July 2017.
- **Total by financial year:** April to March. The latest year is still in progress, so its bar is shorter.
- **Fastest-growing states:** the 12 states that grew most on a year earlier in the latest month, coloured by region.
- **Backtest miss % by month:** how far the model was off on past months it had not seen. National total. The COVID months are left out, which is the gap in 2021.

![GST at a glance](img/tableau-1-dashboard.jpg)

The workbook open in Tableau Public 2026.3 on 21 Dec 2026: [screenshot](img/tableau-2-app-window.jpg).

## Where the data comes from

Tableau Public can't connect to Snowflake or to a database, and it only opens workbooks whose data is stored as an extract (Tableau's own `.hyper` file). So:

1. `python -m warehouse.export` writes the views to CSV files in `exports/`.
2. `scripts/build_tableau_workbook.py` copies the columns each chart needs into a `.hyper` extract, using Tableau's `tableauhyperapi` package.
3. It writes the workbook and packs it with the extracts into `tableau/GST-Warehouse.twbx`.

The workbook is written from code, like the Power BI report. Two files come out:

| File | What it is |
|---|---|
| `tableau/GST-Warehouse.twb` | the workbook as plain XML, so changes show up in git diffs |
| `tableau/GST-Warehouse.twbx` | the same workbook packed with its data (about 19 KB). Open this one. |

## Rebuild it

From the repo folder, after a refresh:

```powershell
.venv\Scripts\python.exe -m pip install -r requirements-tableau.txt
```
```powershell
.venv\Scripts\python.exe -m warehouse.export
```
```powershell
.venv\Scripts\python.exe scripts\build_tableau_workbook.py
```
```powershell
& "$env:TABLEAU_PUBLIC_HOME\bin\tabpublic.exe" tableau\GST-Warehouse.twbx
```

Tableau Public is installed at `E:\DevTools\TableauPublic`. `TABLEAU_PUBLIC_HOME` points there, and its `bin` folder is on the user PATH.

To change a chart, edit `build_sheets()` in the script, not the `.twb` file. `tests/test_tableau_workbook.py` checks that the XML parses, that every sheet is on a dashboard, that every data source can be built from the CSV export, and that the state names suit Tableau's map.

The workbook opens on **Forecasts and states**. To open on the other one, add `--open-on "GST at a glance"`.

## Build one chart yourself

The charts above are written by code. To learn Tableau itself, build this one by hand in about 15 minutes. It covers the things interviews ask about: a calculated field, a table calculation and sorting.

**The chart:** each region's share of GST in the latest month.

1. Open Tableau Public. Under **Connect**, choose **Text file** and pick `exports\v_state_latest.csv`.
2. At the bottom, click **Sheet 1**.
3. Drag **region** to **Columns** and **gross_cr** to **Rows**. You get a bar per region (Tableau adds up the states in each one).
4. Make a calculated field: **Analysis > Create Calculated Field**. Name it `Share of total`, and type `SUM([gross_cr]) / TOTAL(SUM([gross_cr]))`. `TOTAL` is a table calculation: it adds up every bar in the view.
5. Drag **Share of total** onto **Rows**, in place of `SUM(gross_cr)`. Right-click it, choose **Format**, and set the numbers to **Percentage**.
6. Drag **Share of total** onto **Label** in the Marks card, so each bar shows its percentage.
7. Sort: click the sort button on the toolbar (largest first).
8. Drag **gross_cr** onto **Tooltip**, so hovering over a bar also shows its total in Rs crore. Check that the shares add up to 100%.

When you can explain each step, you can honestly say you've built Tableau charts by hand.

## Publishing

Tableau Public saves only to the public Tableau Public website. Anyone can see what you publish there, and it needs a free Tableau Public account. The data here is public GST data, so it's safe to publish. To publish it: open the `.twbx` file, choose **File > Save to Tableau Public**, and sign in. This workbook was published on 22 Dec 2026 as "GST-Warehouse". The link is not in this repo on purpose: a Tableau Public address includes the account's sign-up username, which can't be changed. Share it from a portfolio or resume instead.
