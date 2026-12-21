# Setting up Snowflake

You do these steps yourself. They need your own account, and only you should see the sign-in details.

## 1. Make a trial account
1. Go to signup.snowflake.com and start a free trial. At the time of writing it lasts 30 days and comes with free credits. Check the current terms on the page.
2. Pick **Standard** edition and any cloud. A region close to India (for example AWS Mumbai) is fine.
3. Note your **account identifier** (looks like `orgname-accountname`) and your **user name**.

## 2. Create the warehouse and database
1. Sign in to Snowsight (the web app) and open a new SQL worksheet.
2. Paste the contents of `sql/snowflake/00_setup.sql` and run it all.
   Un-comment the last line (`grant role gst_loader to user ...`) and put your user name in it, so the loader can use the project role.
3. It makes a tiny compute warehouse (`GST_WH`) that switches itself off after 60 seconds idle, so it uses very few credits.

## 3. Let the loader sign in
New Snowflake accounts ask for MFA on password sign-ins, which scripts can't answer. A key pair avoids that:

```powershell
.venv\Scripts\python.exe scripts\make_snowflake_key.py
```

It saves the private key in `%USERPROFILE%\.snowflake\` (outside this repo) and prints one `alter user ...` line. Run that line in Snowsight with your user name.

Then copy `.env.example` to `.env` and fill in `SNOWFLAKE_ACCOUNT`, `SNOWFLAKE_USER`, `SNOWFLAKE_ROLE=GST_LOADER`, `SNOWFLAKE_PRIVATE_KEY_FILE` and `SNOWFLAKE_PRIVATE_KEY_PASSPHRASE`. `.env` is ignored by git. Don't paste these values anywhere else.

## 4. Load
```powershell
.venv\Scripts\python.exe -m pip install -r requirements-snowflake.txt
```
```powershell
.venv\Scripts\python.exe -m warehouse.load --backend snowflake
```

The output should match the local DuckDB run: the same row counts and every check `ok`. The first real run (21 Dec 2026) did, after one fix for timestamps, and every view matched DuckDB.

## 5. When the trial ends
The SQL and Python stay in this repo, so the work isn't lost. The screenshots from the first run are in [snowflake-run.md](snowflake-run.md), with the queries behind them in `sql/snowflake/10_proof_queries.sql`. The local DuckDB build keeps working with no account.
