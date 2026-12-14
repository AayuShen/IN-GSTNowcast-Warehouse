# Power BI report

The report is saved as a **Power BI Project** (`powerbi/GST-Warehouse.pbip`), not a single `.pbix` file. A project is a folder of plain text files, so git can show what changed in each chart or measure.

| Path | What it holds |
|---|---|
| `powerbi/GST-Warehouse.pbip` | The file you open in Power BI Desktop |
| `powerbi/GST-Warehouse.SemanticModel/` | The data model: 10 tables (one per warehouse view), the Power Query steps, and 22 measures |
| `powerbi/GST-Warehouse.Report/` | The 5 report pages and their charts |
| `powerbi/measures.dax` | A readable copy of the measures |
| `scripts/build_powerbi_project.py` | Writes all of the above |

The project is written by code, not built by clicking around. To change a chart or a measure, edit the script and run it again. This keeps the report repeatable, and every change shows up in git.

## Open it

1. Install Power BI Desktop from the **Microsoft Download Center**, not the Microsoft Store, so you can choose where it goes. Mine is in `E:\DevTools\PowerBI`.
2. Run the export so the CSV files exist:
   ```powershell
   .venv\Scripts\python.exe -m warehouse.export
   ```
3. Open `powerbi\GST-Warehouse.pbip` in Power BI Desktop.
4. Click **Refresh now** on the yellow bar. The data isn't stored in git, so the first open needs one refresh.

The tables read from the folder set in the `ExportFolder` parameter (`E:\Projects\IN-GSTNowcast-Warehouse\exports`). If you clone the repo somewhere else, change it in **Transform data → Manage parameters**, or run the build script, which writes the right path:

```powershell
.venv\Scripts\python.exe scripts\build_powerbi_project.py
```

## Pages

| Page | What it answers |
|---|---|
| Overview | How much GST was collected, and how fast is it growing? |
| Forecast track record | How far off is the forecast, and does the 80% band hold? |
| Model scoreboard | Which model did best on live forecasts? |
| States | Which states grew fastest in the latest month? |
| Alerts | Where did the forecast fall outside its band? |

![Overview](img/powerbi-1-overview.jpg)
![Forecast track record](img/powerbi-2-track-record.jpg)
![Model scoreboard](img/powerbi-3-models.jpg)
![States](img/powerbi-4-states.jpg)
![Alerts](img/powerbi-5-alerts.jpg)

## Switching the source to Snowflake

Column names are upper case in every table, the same as Snowflake returns them, so only the Power Query source step changes:

1. Load the warehouse into Snowflake first ([snowflake-setup.md](snowflake-setup.md)).
2. In **Transform data**, for each table, replace the first steps (from `Source` down to `Blanks`) with **Get data → Snowflake**. Use server `<account identifier>.snowflakecomputing.com`, warehouse `GST_WH`, then pick the view of the same name in `GSTNOWCAST → ANALYTICS`.
3. Choose **Import**, so the report doesn't keep the warehouse running.

The measures and charts don't change. Until this is done, the report reads the CSV exports. Don't describe it as connected to Snowflake before then.
