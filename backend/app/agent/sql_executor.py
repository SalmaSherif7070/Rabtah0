"""Execute validated SQL against SQLite safely.

Safety layers:
  * the connection is opened **read-only** (``mode=ro`` URI), so writes are
    impossible even if validation were bypassed,
  * ``EXPLAIN`` compiles the statement first - this surfaces unknown tables or
    columns without running anything,
  * a watchdog thread calls ``interrupt()`` to bound execution time,
  * results are capped at ``max_rows``.
"""
from __future__ import annotations

import sqlite3
import threading
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class ExecutionResult:
    ok: bool
    columns: list[str] = field(default_factory=list)
    rows: list[list] = field(default_factory=list)
    row_count: int = 0
    truncated: bool = False
    error: str = ""


def _open_readonly(db_path: str | Path) -> sqlite3.Connection:
    uri = f"file:{Path(db_path).as_posix()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def execute_sql(
    db_path: str | Path,
    sql: str,
    *,
    max_rows: int,
    timeout_seconds: float,
) -> ExecutionResult:
    try:
        conn = _open_readonly(db_path)
    except sqlite3.Error as exc:
        return ExecutionResult(False, error=f"Could not open database: {exc}")

    watchdog = threading.Timer(timeout_seconds, conn.interrupt)
    try:
        # Compile-only validation: unknown tables/columns raise here.
        try:
            conn.execute("EXPLAIN " + sql)
        except sqlite3.Error as exc:
            return ExecutionResult(False, error=f"Invalid query: {exc}")

        watchdog.start()
        cursor = conn.execute(sql)
        columns = [d[0] for d in cursor.description] if cursor.description else []
        fetched = cursor.fetchmany(max_rows + 1)
        truncated = len(fetched) > max_rows
        rows = [list(r) for r in fetched[:max_rows]]
        return ExecutionResult(
            ok=True,
            columns=columns,
            rows=rows,
            row_count=len(rows),
            truncated=truncated,
        )
    except sqlite3.OperationalError as exc:
        msg = str(exc)
        if "interrupted" in msg.lower():
            return ExecutionResult(False, error=f"Query exceeded time limit of {timeout_seconds}s.")
        return ExecutionResult(False, error=f"Execution error: {msg}")
    except sqlite3.Error as exc:
        return ExecutionResult(False, error=f"Execution error: {exc}")
    finally:
        watchdog.cancel()
        conn.close()
