"""External SQLite file datasource.

config keys:
    path - path to an existing .sqlite/.db file
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

from ..agent.sql_executor import ExecutionResult, execute_sql
from ..ingestion.schema_models import Relationship
from .base import DataSource, IntrospectResult, build_schema


class SqliteDataSource(DataSource):
    dialect = "sqlite"

    def __init__(self, config: dict | None = None):
        super().__init__(config)
        self.path = Path(self.config.get("path", ""))

    def introspect(self) -> IntrospectResult:
        if not self.path.exists():
            raise ValueError(f"SQLite file not found: {self.path}")
        conn = sqlite3.connect(f"file:{self.path.as_posix()}?mode=ro", uri=True)
        try:
            table_names = [
                r[0]
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' "
                    "AND name NOT LIKE 'sqlite_%' ORDER BY name"
                ).fetchall()
            ]
            tables: dict[str, dict] = {}
            relationships: list[Relationship] = []
            for name in table_names:
                cols = []
                pk = None
                for cid, col_name, col_type, notnull, _dflt, pk_flag in conn.execute(
                    f'PRAGMA table_info("{name}")'
                ).fetchall():
                    cols.append(
                        {
                            "name": col_name,
                            "type": col_type,
                            "nullable": not notnull,
                            "pk": bool(pk_flag),
                        }
                    )
                    if pk_flag:
                        pk = col_name
                try:
                    row_count = conn.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]
                except sqlite3.Error:
                    row_count = 0
                tables[name] = {"columns": cols, "primary_key": pk, "row_count": row_count}

                # Declared foreign keys.
                for fk in conn.execute(f'PRAGMA foreign_key_list("{name}")').fetchall():
                    # (id, seq, table, from, to, on_update, on_delete, match)
                    relationships.append(
                        Relationship(
                            source_table=name,
                            source_column=fk[3],
                            target_table=fk[2],
                            target_column=fk[4],
                            overlap=1.0,
                            confidence="strong",
                        )
                    )
            schema = build_schema(tables, relationships)
            report = {
                "db_path": str(self.path),
                "tables": {n: t["row_count"] for n, t in tables.items()},
                "enforced_foreign_keys": len(relationships),
                "valid": True,
            }
            return IntrospectResult(schema=schema, report=report)
        finally:
            conn.close()

    def execute(self, sql: str, *, max_rows: int, timeout_seconds: float) -> ExecutionResult:
        return execute_sql(self.path, sql, max_rows=max_rows, timeout_seconds=timeout_seconds)
