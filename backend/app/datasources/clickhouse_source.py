"""ClickHouse datasource.

config keys: host, port (8123), database, user, password, secure (bool)

ClickHouse has no foreign-key metadata, so introspection yields tables and
columns only.
"""
from __future__ import annotations

from ..agent.sql_executor import ExecutionResult
from .base import DataSource, IntrospectResult, build_schema


class ClickHouseDataSource(DataSource):
    dialect = "clickhouse"

    def _client(self):
        import clickhouse_connect

        c = self.config
        return clickhouse_connect.get_client(
            host=c.get("host", "localhost"),
            port=int(c.get("port", 8123)),
            username=c.get("user", "default"),
            password=c.get("password", ""),
            database=c.get("database", "default"),
            secure=bool(c.get("secure", False)),
        )

    def introspect(self) -> IntrospectResult:
        client = self._client()
        database = self.config.get("database", "default")
        try:
            res = client.query(
                "SELECT table, name, type FROM system.columns "
                "WHERE database = {db:String} ORDER BY table, position",
                parameters={"db": database},
            )
            tables: dict[str, dict] = {}
            for table_name, col_name, col_type in res.result_rows:
                t = tables.setdefault(
                    table_name, {"columns": [], "primary_key": None, "row_count": 0}
                )
                t["columns"].append(
                    {
                        "name": col_name,
                        "type": col_type,
                        "nullable": "Nullable" in str(col_type),
                        "pk": False,
                    }
                )
            schema = build_schema(tables, relationships=[])
            report = {
                "db_path": f"clickhouse://{self.config.get('host')}/{database}",
                "tables": {n: 0 for n in tables},
                "enforced_foreign_keys": 0,
                "valid": True,
            }
            return IntrospectResult(schema=schema, report=report)
        finally:
            client.close()

    def execute(self, sql: str, *, max_rows: int, timeout_seconds: float) -> ExecutionResult:
        client = self._client()
        try:
            res = client.query(sql, settings={"max_execution_time": int(timeout_seconds)})
            columns = list(res.column_names)
            all_rows = res.result_rows
            truncated = len(all_rows) > max_rows
            rows = [list(r) for r in all_rows[:max_rows]]
            return ExecutionResult(
                ok=True, columns=columns, rows=rows, row_count=len(rows), truncated=truncated
            )
        except Exception as exc:
            return ExecutionResult(False, error=f"Execution error: {exc}")
        finally:
            client.close()
