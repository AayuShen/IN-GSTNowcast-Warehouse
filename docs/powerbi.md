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

## Reading from Snowflake instead

Column names are upper case in every table, the same as Snowflake returns them, so only the Power Query source step changes. The build script can write that version:

```powershell
.venv\Scripts\python.exe scripts\build_powerbi_project.py --source snowflake
```

Each table then reads its view from `GSTNOWCAST.ANALYTICS` with `Snowflake.Databases(...)`, using the server, warehouse and role from `.env`. The measures and charts don't change, and the tables are still imported, so the warehouse only runs during a refresh.

1. Load the warehouse into Snowflake first ([snowflake-setup.md](snowflake-setup.md)).
2. Build with `--source snowflake`, open the project, and click **Refresh now**.
3. In the sign-in box, choose **KeyPair**. Enter your Snowflake user name, paste the private key text (the whole `.p8` file, including its BEGIN and END lines), and its passphrase. Copy them from the files with `Set-Clipboard`, so they never sit in a chat or a document.

**Don't commit a project built this way.** It holds your account identifier. Close Power BI without saving, rebuild with the default source, and check `git status` before committing.

This was done on 21 Dec 2026 against the trial account. Screenshots are in [snowflake-run.md](snowflake-run.md#6-power-bi-reading-from-snowflake).
