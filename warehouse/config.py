"""Settings read from environment variables (and a local .env file, which git ignores)."""
from __future__ import annotations

import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SQL_DIR = REPO_ROOT / "sql"
SEEDS_DIR = REPO_ROOT / "seeds"
DEFAULT_DUCKDB_PATH = REPO_ROOT / "warehouse.duckdb"
EXPORT_DIR = REPO_ROOT / "exports"


def load_env() -> None:
    """Read .env if python-dotenv is installed. Real environment variables win over the file."""
    try:
        from dotenv import load_dotenv
    except ImportError:  # the file is optional
        return
    load_dotenv(REPO_ROOT / ".env", override=False)


def project_dir() -> Path:
    """Folder of the IN-GSTNowcast project that produces the data."""
    load_env()
    return Path(os.environ.get("GST_PROJECT_DIR", "E:/Projects/IN-GSTNowcast"))
