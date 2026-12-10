"""Trino datasource.

config keys: host, port (8080), user, catalog, schema, password (optional),
             http_scheme (http|https)

Trino does not expose foreign-key metadata, so introspection yields tables and
columns only; the agent treats them as independent groups (no invented joins).
"""
from __future__ import annotations

from ..agent.sql_executor import ExecutionResult
from ..ingestion.schema_models import Relationship
from .base import DataSource, IntrospectResult, build_schema


class TrinoDataSource(DataSource):
    dialect = "trino"

    def _connect(self):
        import trino

        c = self.config
        auth = None
        if c.get("password"):
            auth = trino.auth.BasicAuthentication(c.get("user", ""), c["password"])
        return trino.dbapi.connect(
            host=c.get("host", "localhost"),
            port=int(c.get("port", 8080)),
            user=c.get("user", "trino"),
            catalog=c.get("catalog"),
            schema=c.get("schema"),
            http_scheme=c.get("http_scheme", "https" if auth else "http"),
            auth=auth,
        )

    def introspect(self) -> IntrospectResult:
        conn = self._connect()
        schema_name = self.config.get("schema")
        try:
            cur = conn.cursor()
            cur.execute(
                "SELECT table_name, column_name, data_type, is_nullable "
                "FROM information_schema.columns "
                "WHERE table_schema = ? ORDER BY table_name, ordinal_position",
                (schema_name,),
            )
            tables: dict[str, dict] = {}
            for table_name, col_name, data_type, is_nullable in cur.fetchall():
                t = tables.setdefault(
                    table_name, {"columns": [], "primary_key": None, "row_count": 0}
                )
                t["columns"].append(
                    {
                        "name": col_name,
                        "type": data_type,
                        "nullable": str(is_nullable).upper() in ("YES", "TRUE", "1"),
                        "pk": False,
                    }
                )
            schema = build_schema(tables, relationships=[])
            report = {
                "db_path": f"trino://{self.config.get('host')}/{self.config.get('catalog')}",
                "tables": {n: 0 for n in tables},
                "enforced_foreign_keys": 0,
                "valid": True,
            }
            return IntrospectResult(schema=schema, report=report)
        finally:
            conn.close()

    def execute(self, sql: str, *, max_rows: int, timeout_seconds: float) -> ExecutionResult:
        conn = self._connect()
        try:
            cur = conn.cursor()
            cur.execute(sql)
            columns = [d[0] for d in cur.description] if cur.description else []
            fetched = cur.fetchmany(max_rows + 1)
            truncated = len(fetched) > max_rows
            rows = [list(r) for r in fetched[:max_rows]]
            return ExecutionResult(
                ok=True, columns=columns, rows=rows, row_count=len(rows), truncated=truncated
            )
        except Exception as exc:
            return ExecutionResult(False, error=f"Execution error: {exc}")
        finally:
            conn.close()
