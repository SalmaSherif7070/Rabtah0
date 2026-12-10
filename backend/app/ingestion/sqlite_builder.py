"""Build a SQLite database from inspected CSV schemas + detected relationships.

Circular references (e.g. departments.manager_id -> employees.employee_id while
employees.department_id -> departments.department_id) are handled with the
standard SQLite pattern:

  1. disable foreign-key enforcement,
  2. create every table (FK constraints are declared in the DDL regardless of
     table creation order - SQLite resolves them lazily),
  3. bulk-load all rows,
  4. re-enable enforcement and run ``PRAGMA foreign_key_check`` to validate.

Only relationships whose child values are fully contained in the parent key
(overlap == 1.0) are materialised as real FK constraints, so enforcement never
fails on partially-overlapping inferred links. All detected relationships still
live in the schema graph.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd

from .schema_models import Relationship, TableSchema


def _quote(identifier: str) -> str:
    """Safely quote a SQL identifier (table/column name)."""
    return '"' + identifier.replace('"', '""') + '"'


def _column_ddl(table: TableSchema) -> list[str]:
    defs = []
    for col in table.columns:
        parts = [_quote(col.name), col.sqlite_type]
        if col.name == table.primary_key:
            parts.append("PRIMARY KEY")
        defs.append(" ".join(parts))
    return defs


def _fk_ddl(table_name: str, relationships: list[Relationship]) -> list[str]:
    """FK clauses for constraints safe to enforce (full value containment)."""
    clauses = []
    for r in relationships:
        if r.source_table != table_name or r.status == "rejected":
            continue
        if r.overlap < 1.0:
            continue  # avoid enforcement failures on partial overlaps
        clauses.append(
            f"FOREIGN KEY ({_quote(r.source_column)}) "
            f"REFERENCES {_quote(r.target_table)} ({_quote(r.target_column)})"
        )
    return clauses


def _create_table_sql(table: TableSchema, relationships: list[Relationship]) -> str:
    cols = _column_ddl(table)
    fks = _fk_ddl(table.name, relationships)
    body = ",\n  ".join(cols + fks)
    return f"CREATE TABLE {_quote(table.name)} (\n  {body}\n);"


def _prepare_rows(table: TableSchema, df: pd.DataFrame) -> list[tuple]:
    """Convert a dataframe to parameter tuples with proper NULL/int handling."""
    type_by_col = {c.name: c.sqlite_type for c in table.columns}
    rows = []
    for record in df.itertuples(index=False, name=None):
        row = []
        for col_name, value in zip(df.columns, record):
            if value is None or (isinstance(value, float) and np.isnan(value)) or pd.isna(value):
                row.append(None)
            elif type_by_col.get(col_name) == "INTEGER":
                row.append(int(value))
            elif type_by_col.get(col_name) == "REAL":
                row.append(float(value))
            else:
                row.append(str(value))
        rows.append(tuple(row))
    return rows


def build_database(
    db_path: str | Path,
    schemas: dict[str, tuple[TableSchema, pd.DataFrame]],
    relationships: list[Relationship],
) -> dict:
    """(Re)build the SQLite database. Returns a validation report."""
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()

    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute("PRAGMA foreign_keys = OFF;")

        # 1 + 2: create all tables (order-independent thanks to FK=OFF).
        for name, (schema, _) in schemas.items():
            conn.execute(_create_table_sql(schema, relationships))

        # 3: bulk-load rows with parameterized inserts.
        for name, (schema, df) in schemas.items():
            placeholders = ", ".join(["?"] * len(schema.columns))
            col_list = ", ".join(_quote(c.name) for c in schema.columns)
            sql = f"INSERT INTO {_quote(name)} ({col_list}) VALUES ({placeholders})"
            conn.executemany(sql, _prepare_rows(schema, df))

        conn.commit()

        # 4: re-enable enforcement and validate.
        conn.execute("PRAGMA foreign_keys = ON;")
        violations = conn.execute("PRAGMA foreign_key_check;").fetchall()

        report = {
            "db_path": str(db_path),
            "tables": {name: schema.row_count for name, (schema, _) in schemas.items()},
            "enforced_foreign_keys": sum(
                1 for r in relationships if r.status != "rejected" and r.overlap >= 1.0
            ),
            "foreign_key_violations": [
                {"table": v[0], "rowid": v[1], "parent": v[2], "fkid": v[3]}
                for v in violations
            ],
            "valid": len(violations) == 0,
        }
        return report
    finally:
        conn.close()


def connect_readonly(db_path: str | Path) -> sqlite3.Connection:
    """Open a connection with FK enforcement on, for query execution."""
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.row_factory = sqlite3.Row
    return conn
