"""Tests for safe SQL execution against SQLite."""
from __future__ import annotations

import pytest

from backend.app.agent.sql_executor import execute_sql
from backend.app.ingestion.sqlite_builder import build_database


@pytest.fixture(scope="module")
def db(tmp_path_factory, inspected, relationships):
    path = tmp_path_factory.mktemp("exec") / "kb.db"
    build_database(path, inspected, relationships)
    return str(path)


def test_executes_select(db):
    r = execute_sql(db, "SELECT employee_name FROM employees LIMIT 3", max_rows=100, timeout_seconds=5)
    assert r.ok is True
    assert r.columns == ["employee_name"]
    assert r.row_count == 3


def test_unknown_column_errors(db):
    r = execute_sql(db, "SELECT nope FROM employees", max_rows=100, timeout_seconds=5)
    assert r.ok is False
    assert "Invalid query" in r.error


def test_row_cap_and_truncation(db):
    r = execute_sql(db, "SELECT * FROM employees", max_rows=5, timeout_seconds=5)
    assert r.row_count == 5
    assert r.truncated is True


def test_readonly_blocks_writes(db):
    # Even if a write slipped past validation, the read-only connection blocks it.
    r = execute_sql(db, "DELETE FROM employees", max_rows=5, timeout_seconds=5)
    assert r.ok is False
