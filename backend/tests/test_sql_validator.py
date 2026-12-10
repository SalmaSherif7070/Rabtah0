"""Tests for the static SQL validator."""
from __future__ import annotations

import pytest

from backend.app.agent.sql_validator import validate_sql

MAX = 100


@pytest.mark.parametrize(
    "sql",
    [
        "DROP TABLE employees",
        "DELETE FROM employees",
        "UPDATE employees SET salary = 0",
        "INSERT INTO employees VALUES (1)",
        "SELECT 1; DROP TABLE employees",
        "PRAGMA foreign_keys = OFF",
        "ATTACH DATABASE 'x' AS y",
        "CREATE TABLE x (a int)",
    ],
)
def test_rejects_dangerous(sql):
    result = validate_sql(sql, MAX)
    assert result.ok is False


def test_rejects_non_select():
    assert validate_sql("EXPLAIN SELECT 1", MAX).ok is False


def test_allows_select_and_injects_limit():
    r = validate_sql("SELECT * FROM employees", MAX)
    assert r.ok is True
    assert "LIMIT 100" in r.sql.upper()


def test_keeps_existing_limit():
    r = validate_sql("SELECT * FROM employees LIMIT 5", MAX)
    assert r.ok is True
    assert r.sql.strip().upper().endswith("LIMIT 5")


def test_allows_cte():
    r = validate_sql(
        "WITH t AS (SELECT * FROM employees) SELECT * FROM t", MAX
    )
    assert r.ok is True


def test_strips_trailing_semicolon():
    r = validate_sql("SELECT 1 LIMIT 1;", MAX)
    assert r.ok is True
    assert ";" not in r.sql


def test_rejects_multi_statement():
    assert validate_sql("SELECT 1; SELECT 2", MAX).ok is False
