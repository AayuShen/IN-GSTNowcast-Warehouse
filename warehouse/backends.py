"""Two ways to run the same SQL: DuckDB (a local file, needs no account) and Snowflake (cloud)."""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Protocol

import pandas as pd

from .config import DEFAULT_DUCKDB_PATH, load_env


def split_statements(sql: str) -> list[str]:
    """Split a SQL script into single statements.

    Drops '--' comments, then splits on ';'. The scripts in this repo never put ';' or '--' inside
    a string, so this simple approach is enough (and is checked by tests).
    """
    no_comments = re.sub(r"--[^\n]*", "", sql)
    return [s.strip() for s in no_comments.split(";") if s.strip()]


class Backend(Protocol):
    name: str

    def run_script(self, sql: str) -> None: ...
    def insert_frame(self, schema: str, table: str, df: pd.DataFrame) -> None: ...
    def query(self, sql: str) -> pd.DataFrame: ...
    def close(self) -> None: ...


class DuckDBBackend:
    name = "duckdb"

    def __init__(self, path: str | Path | None = DEFAULT_DUCKDB_PATH):
        import duckdb

        self.con = duckdb.connect(str(path) if path else ":memory:")

    def run_script(self, sql: str) -> None:
        for stmt in split_statements(sql):
            self.con.execute(stmt)

    def insert_frame(self, schema: str, table: str, df: pd.DataFrame) -> None:
        cols = ", ".join(df.columns)
        self.con.register("_frame", df)
        try:
            self.con.execute(f"insert into {schema}.{table} ({cols}) select {cols} from _frame")
        finally:
            self.con.unregister("_frame")

    def query(self, sql: str) -> pd.DataFrame:
        return self.con.execute(sql).fetchdf()

    def close(self) -> None:
        self.con.close()


def snowflake_connect_args(env: dict[str, str] | None = None) -> dict:
    """Build the arguments for snowflake.connector.connect from environment variables.

    Kept separate from the connection so it can be tested without an account.
    Sign-in order: key pair, then browser, then password.
    """
    env = dict(os.environ) if env is None else env
    missing = [k for k in ("SNOWFLAKE_ACCOUNT", "SNOWFLAKE_USER") if not env.get(k)]
    if missing:
        raise RuntimeError(
            "Missing " + ", ".join(missing) + ". Copy .env.example to .env and fill it in "
            "(see docs/snowflake-setup.md)."
        )
    args: dict = {
        "account": env["SNOWFLAKE_ACCOUNT"],
        "user": env["SNOWFLAKE_USER"],
        "warehouse": env.get("SNOWFLAKE_WAREHOUSE") or "GST_WH",
        "database": env.get("SNOWFLAKE_DATABASE") or "GSTNOWCAST",
    }
    if env.get("SNOWFLAKE_ROLE"):
        args["role"] = env["SNOWFLAKE_ROLE"]

    key_file = env.get("SNOWFLAKE_PRIVATE_KEY_FILE")
    if key_file:
        args["private_key_file"] = key_file
        if env.get("SNOWFLAKE_PRIVATE_KEY_PASSPHRASE"):
            args["private_key_file_pwd"] = env["SNOWFLAKE_PRIVATE_KEY_PASSPHRASE"]
    elif env.get("SNOWFLAKE_AUTHENTICATOR"):
        args["authenticator"] = env["SNOWFLAKE_AUTHENTICATOR"]
    elif env.get("SNOWFLAKE_PASSWORD"):
        args["password"] = env["SNOWFLAKE_PASSWORD"]
    else:
        raise RuntimeError(
            "No Snowflake sign-in method set. Set SNOWFLAKE_PRIVATE_KEY_FILE, or "
            "SNOWFLAKE_AUTHENTICATOR=externalbrowser, or SNOWFLAKE_PASSWORD."
        )
    return args


class SnowflakeBackend:
    name = "snowflake"

    def __init__(self) -> None:
        load_env()
        import snowflake.connector  # imported here so DuckDB users do not need the package

        self.args = snowflake_connect_args()
        self.con = snowflake.connector.connect(**self.args)

    def run_script(self, sql: str) -> None:
        cur = self.con.cursor()
        try:
            for stmt in split_statements(sql):
                cur.execute(stmt)
        finally:
            cur.close()

    def insert_frame(self, schema: str, table: str, df: pd.DataFrame) -> None:
        from snowflake.connector.pandas_tools import write_pandas

        upper = df.copy()
        upper.columns = [c.upper() for c in upper.columns]
        ok, _chunks, nrows, _ = write_pandas(
            self.con,
            upper,
            table.upper(),
            schema=schema.upper(),
            database=self.args["database"].upper(),
            quote_identifiers=False,
            auto_create_table=False,
            # Without this, pandas timestamps (nanoseconds) are read as microseconds and land
            # thousands of years in the future (year 269661 on the first real load).
            use_logical_type=True,
        )
        if not ok or nrows != len(df):
            raise RuntimeError(f"Snowflake load into {schema}.{table} wrote {nrows} of {len(df)} rows")

    def query(self, sql: str) -> pd.DataFrame:
        cur = self.con.cursor()
        try:
            cur.execute(sql)
            df = cur.fetch_pandas_all()
        finally:
            cur.close()
        df.columns = [c.lower() for c in df.columns]
        return df

    def close(self) -> None:
        self.con.close()


def make_backend(kind: str, duckdb_path: str | Path | None = DEFAULT_DUCKDB_PATH) -> Backend:
    if kind == "duckdb":
        return DuckDBBackend(duckdb_path)
    if kind == "snowflake":
        return SnowflakeBackend()
    raise ValueError(f"Unknown backend {kind!r}; use 'duckdb' or 'snowflake'")
