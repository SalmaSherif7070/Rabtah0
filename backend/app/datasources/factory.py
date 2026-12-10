"""Build a DataSource from a stored config."""
from __future__ import annotations

from .base import DataSource

# kind -> (module attribute) lazily imported so optional driver deps (trino,
# clickhouse-connect, psycopg2, pymysql) are only required when actually used.
SUPPORTED_KINDS = ("csv", "sqlite", "postgres", "mysql", "trino", "clickhouse")


def make_datasource(kind: str, config: dict | None = None) -> DataSource:
    kind = (kind or "").strip().lower()
    config = config or {}

    if kind == "csv":
        from .csv_source import CsvDataSource

        return CsvDataSource(config)
    if kind == "sqlite":
        from .sqlite_source import SqliteDataSource

        return SqliteDataSource(config)
    if kind == "postgres":
        from .postgres_source import PostgresDataSource

        return PostgresDataSource(config)
    if kind == "mysql":
        from .mysql_source import MySqlDataSource

        return MySqlDataSource(config)
    if kind == "trino":
        from .trino_source import TrinoDataSource

        return TrinoDataSource(config)
    if kind == "clickhouse":
        from .clickhouse_source import ClickHouseDataSource

        return ClickHouseDataSource(config)

    raise ValueError(
        f"Unknown datasource kind '{kind}'. Supported: {', '.join(SUPPORTED_KINDS)}"
    )
