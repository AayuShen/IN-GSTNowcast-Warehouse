# Tableau Public version

Tableau Public is free, but everything you publish is public, and it can't connect to Snowflake. It reads files, so it uses the CSV exports.

1. Install Tableau Public from public.tableau.com. If the installer offers a custom folder, choose `E:\DevTools\TableauPublic`. You need a free Tableau Public account to publish.
2. Make the files:
   ```powershell
   .venv\Scripts\python.exe -m warehouse.export --backend snowflake
   ```
   (or `--backend duckdb` for the local copy). They are written to `exports/`.
3. In Tableau, connect to `exports/v_backtest_tracker.csv` and `exports/v_state_growth.csv`.
4. Build two sheets: forecast against actual with the 80% band, and state growth on a map. Put them on one dashboard.
5. Publish it, and put the link in this README and on your portfolio.
