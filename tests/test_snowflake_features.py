"""The Snowflake task is built from sql/90_checks.sql; these tests need no Snowflake account."""
from __future__ import annotations

from warehouse.backends import split_statements
from warehouse.checks import parse_checks
from warehouse.config import SQL_DIR
from warehouse.snowflake_features import TASK_SQL_FILE, check_task_sql, checks_union_sql


def test_task_runs_every_check_once():
    names = [name for name, *_ in parse_checks((SQL_DIR / "90_checks.sql").read_text(encoding="utf-8"))]
    union = checks_union_sql()
    assert union.count(" as data_check,") == len(names) == 13
    for name in names:
        assert f"'{name}' as data_check" in union


def test_task_script_splits_into_whole_statements():
    statements = split_statements(check_task_sql())
    assert any(s.startswith("create or replace task") and "insert into analytics.check_history" in s
               for s in statements)
    assert statements[-1].startswith("alter task") and statements[-1].endswith("resume")


def test_committed_task_sql_is_up_to_date():
    # If this fails, run: python -m warehouse.snowflake_features write-sql
    assert TASK_SQL_FILE.read_text(encoding="utf-8") == check_task_sql()
