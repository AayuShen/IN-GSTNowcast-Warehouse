"""Snowflake-only features, on top of the portable warehouse.

  task         A scheduled Task that runs the 13 data checks inside Snowflake each month and keeps the
               results in ANALYTICS.CHECK_HISTORY. It runs once straight away too.
  time-travel  Makes a zero-copy clone of the ANALYTICS schema (ANALYTICS_DEV), makes a "mistake" in the
               clone (deletes rows, drops a table), and undoes both with Time Travel. Each step is kept
               in ANALYTICS_DEV.RESTORE_LOG. The real ANALYTICS schema is never touched.
  write-sql    Writes sql/snowflake/30_check_task.sql, the task as plain SQL, for reading.

The checks come from sql/90_checks.sql, so the task and the Python load always run the same rules.
The task needs the EXECUTE TASK grant from sql/snowflake/20_admin_extras.sql.

Run:  python -m warehouse.snowflake_features task | time-travel | write-sql
"""
from __future__ import annotations

import argparse
import re
import time

import pandas as pd

from .checks import parse_checks
from .config import SQL_DIR

TASK = "analytics.gst_monthly_checks"
# 09:00 IST on the 3rd of each month: GST figures come out on the 1st, and the load runs after that.
SCHEDULE = "USING CRON 0 9 3 * * Asia/Kolkata"
TASK_SQL_FILE = SQL_DIR / "snowflake" / "30_check_task.sql"


def _one_line(sql: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"--[^\n]*", "", sql)).strip()


def checks_union_sql() -> str:
    """All checks as one select: one row per check with its name, level and how many rows break it."""
    text = (SQL_DIR / "90_checks.sql").read_text(encoding="utf-8")
    parts = [f"select '{name}' as data_check, '{level}' as kind, ({_one_line(sql)}) as rows_breaking_rule"
             for name, level, _what, sql in parse_checks(text)]
    return "\n    union all ".join(parts)


def check_task_sql() -> str:
    return f"""-- Written by `python -m warehouse.snowflake_features write-sql`. Edit sql/90_checks.sql, not this file.
-- Snowflake only. A Task that runs the data checks inside Snowflake each month and keeps the results.
-- Needs: grant execute task on account to role gst_loader (sql/snowflake/20_admin_extras.sql).

use role gst_loader;
use database gstnowcast;

create table if not exists analytics.check_history (
    checked_at timestamp_ltz,
    data_check varchar,
    kind varchar,
    rows_breaking_rule number
);

create or replace task {TASK}
    warehouse = gst_wh
    schedule = '{SCHEDULE}'
    comment = 'Runs the data checks from sql/90_checks.sql and keeps the results in analytics.check_history'
as
insert into analytics.check_history
select current_timestamp(), data_check, kind, rows_breaking_rule from (
    {checks_union_sql()}
);

-- A new task starts suspended; this turns the schedule on.
alter task {TASK} resume;
"""


def _connect():
    from .backends import SnowflakeBackend

    return SnowflakeBackend()


def run_task() -> None:
    sf = _connect()
    try:
        sf.run_script(check_task_sql())
        started = sf.query("select current_timestamp() as t").iloc[0, 0]
        sf.run_script(f"execute task {TASK}")
        print(f"Created and resumed {TASK} ({SCHEDULE}); running it once now ...")
        for _ in range(40):
            time.sleep(5)
            hist = sf.query(
                "select state, error_message from table(gstnowcast.information_schema.task_history("
                f"task_name => 'GST_MONTHLY_CHECKS', scheduled_time_range_start => to_timestamp_ltz('{started}')))"
                " order by scheduled_time desc limit 1")
            if not hist.empty and hist.state[0] in ("SUCCEEDED", "FAILED", "CANCELLED"):
                err = hist.error_message[0]
                print(f"Task run: {hist.state[0]}" + ("" if pd.isna(err) else f" ({err})"))
                break
        else:
            print("The task run has not finished after 200 seconds; check TASK_HISTORY in Snowsight.")
        latest = sf.query("select data_check, kind, rows_breaking_rule from analytics.check_history "
                          "qualify checked_at = max(checked_at) over () order by data_check")
        print(latest.to_string(index=False))
    finally:
        sf.close()


def run_time_travel() -> None:
    sf = _connect()
    cur = sf.con.cursor()
    log: list[tuple[int, str, str, int | None]] = []

    def step(label: str, sql: str) -> int | None:
        """Run one statement and log it. The result is a row count; statements like CREATE log none."""
        cur.execute(sql)
        row = cur.fetchone()
        value = int(row[0]) if row and isinstance(row[0], (int, float)) else None
        log.append((len(log) + 1, label, _one_line(sql), value))
        print(f"{len(log):>2}. {label}: {'done' if value is None else value}")
        return value

    try:
        cur.execute("use database gstnowcast")
        step("Clone the ANALYTICS schema (zero-copy: no data is copied)",
             "create or replace schema analytics_dev clone analytics")
        before = step("Rows in the clone's national table", "select count(*) from analytics_dev.fact_gst_national")
        cur.execute("delete from analytics_dev.fact_gst_national where month_start >= '2025-04-01'")
        deleted, delete_id = cur.rowcount, cur.sfqid
        log.append((len(log) + 1, "Mistake: delete every month from April 2025 in the clone",
                    "delete from analytics_dev.fact_gst_national where month_start >= '2025-04-01'", deleted))
        print(f"{len(log):>2}. deleted {deleted} rows (query {delete_id})")
        step("Rows left after the delete", "select count(*) from analytics_dev.fact_gst_national")
        step("Time Travel: rows just before the delete",
             f"select count(*) from analytics_dev.fact_gst_national before(statement => '{delete_id}')")
        step("Put the deleted rows back from the old version",
             "insert into analytics_dev.fact_gst_national select * from analytics_dev.fact_gst_national "
             f"before(statement => '{delete_id}') where month_start >= '2025-04-01'")
        after = step("Rows after the restore", "select count(*) from analytics_dev.fact_gst_national")
        step("Mistake: drop the state table in the clone", "drop table analytics_dev.dim_state")
        step("Undrop it (Time Travel keeps dropped tables)", "undrop table analytics_dev.dim_state")
        step("Rows in the undropped state table", "select count(*) from analytics_dev.dim_state")
        real = step("The real ANALYTICS table was never touched", "select count(*) from analytics.fact_gst_national")
        if not (before == after == real):
            raise RuntimeError(f"Restore did not match: before {before}, after {after}, real {real}")

        cur.execute("create or replace table analytics_dev.restore_log "
                    "(step_no number, step varchar, sql_run varchar, result number, logged_at timestamp_ltz)")
        cur.executemany("insert into analytics_dev.restore_log (step_no, step, sql_run, result, logged_at) "
                        "values (%s, %s, %s, %s, current_timestamp())", log)
        print("Kept the steps in ANALYTICS_DEV.RESTORE_LOG. The clone stays as a dev copy; "
              "drop it with: drop schema gstnowcast.analytics_dev")
    finally:
        cur.close()
        sf.close()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("action", choices=["task", "time-travel", "write-sql"])
    args = ap.parse_args()
    if args.action == "write-sql":
        TASK_SQL_FILE.write_text(check_task_sql(), encoding="utf-8")
        print(f"Wrote {TASK_SQL_FILE}")
    elif args.action == "task":
        run_task()
    else:
        run_time_travel()


if __name__ == "__main__":
    main()
