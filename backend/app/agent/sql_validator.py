"""Static validation of LLM-generated SQL before execution.

Guarantees enforced here (defence-in-depth; the executor adds a compile check
and the DB connection is used read-only):

  * exactly one statement (no stacked queries),
  * the statement is a read-only SELECT / WITH...SELECT,
  * no DML/DDL/PRAGMA/ATTACH or other state-changing keywords,
  * a LIMIT is present (injected if the model omitted one).
"""
from __future__ import annotations

import re
from dataclasses import dataclass

# State-changing / dangerous keywords that must never appear.
_FORBIDDEN = re.compile(
    r"\b(insert|update|delete|drop|alter|create|replace|truncate|attach|detach|"
    r"pragma|vacuum|reindex|grant|revoke|merge|upsert)\b",
    re.IGNORECASE,
)
_COMMENT = re.compile(r"(--[^\n]*)|(/\*.*?\*/)", re.DOTALL)
_LIMIT_TAIL = re.compile(r"\blimit\b\s+\d+(\s*,\s*\d+)?(\s+offset\s+\d+)?\s*$", re.IGNORECASE)


@dataclass
class ValidationResult:
    ok: bool
    sql: str                 # possibly rewritten (LIMIT injected)
    error: str = ""


def _strip_comments(sql: str) -> str:
    return _COMMENT.sub(" ", sql)


def validate_sql(sql: str, max_rows: int) -> ValidationResult:
    if not sql or not sql.strip():
        return ValidationResult(False, sql, "Empty SQL.")

    cleaned = _strip_comments(sql).strip()

    # Normalise a single trailing semicolon; reject anything that stacks statements.
    cleaned = cleaned.rstrip()
    if cleaned.endswith(";"):
        cleaned = cleaned[:-1].rstrip()
    if ";" in cleaned:
        return ValidationResult(False, sql, "Multiple SQL statements are not allowed.")

    lowered = cleaned.lower()
    if not (lowered.startswith("select") or lowered.startswith("with")):
        return ValidationResult(
            False, sql, "Only read-only SELECT queries are permitted."
        )

    if _FORBIDDEN.search(cleaned):
        bad = _FORBIDDEN.search(cleaned).group(0)
        return ValidationResult(
            False, sql, f"Disallowed keyword in query: '{bad}'."
        )

    # Ensure a row cap. Only append if there is no top-level trailing LIMIT.
    if not _LIMIT_TAIL.search(cleaned):
        cleaned = f"{cleaned}\nLIMIT {max_rows}"

    return ValidationResult(True, cleaned)
