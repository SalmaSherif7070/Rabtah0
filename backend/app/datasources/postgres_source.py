"""PostgreSQL datasource.

config keys: host, port (5432), database, user, password, schema (optional)
"""
from __future__ import annotations

from urllib.parse import quote_plus

from sqlalchemy import text

from .sql_alchemy_source import SqlAlchemyDataSource


class PostgresDataSource(SqlAlchemyDataSource):
    dialect = "postgresql"
    read_only_stmt = "SET TRANSACTION READ ONLY"

    def _url(self) -> str:
        c = self.config
        user = quote_plus(str(c.get("user", "")))
        pw = quote_plus(str(c.get("password", "")))
        host = c.get("host", "localhost")
        port = c.get("port", 5432)
        db = c.get("database", "")
        return f"postgresql+psycopg2://{user}:{pw}@{host}:{port}/{db}"

    def _apply_timeout(self, conn, timeout_seconds: float) -> None:
        ms = max(1, int(timeout_seconds * 1000))
        conn.execute(text(f"SET LOCAL statement_timeout = {ms}"))
