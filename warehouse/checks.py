"""Run the data checks in sql/90_checks.sql and report which pass."""
from __future__ import annotations

import re
from dataclasses import dataclass

from .backends import Backend
from .config import SQL_DIR

_CHECK_RE = re.compile(
    r"--\s*check:\s*(?P<name>\w+)\s+(?P<level>hard|soft):\s*(?P<what>[^\n]*)\n(?P<sql>.*?);",
    re.DOTALL,
)


@dataclass
class CheckResult:
    name: str
    level: str
    what: str
    violations: int

    @property
    def passed(self) -> bool:
        return self.violations == 0


def parse_checks(text: str) -> list[tuple[str, str, str, str]]:
    """(name, level, description, sql) for each block in the checks file."""
    return [(m["name"], m["level"], m["what"].strip(), m["sql"].strip()) for m in _CHECK_RE.finditer(text)]


def run_checks(backend: Backend) -> list[CheckResult]:
    text = (SQL_DIR / "90_checks.sql").read_text(encoding="utf-8")
    results = []
    for name, level, what, sql in parse_checks(text):
        value = backend.query(sql).iloc[0, 0]
        results.append(CheckResult(name, level, what, int(value)))
    return results


def hard_failures(results: list[CheckResult]) -> list[CheckResult]:
    return [r for r in results if r.level == "hard" and not r.passed]


def format_results(results: list[CheckResult]) -> str:
    lines = []
    for r in results:
        mark = "ok  " if r.passed else ("FAIL" if r.level == "hard" else "warn")
        lines.append(f"  [{mark}] {r.name}: {r.violations} rows break the rule ({r.what})")
    return "\n".join(lines)
