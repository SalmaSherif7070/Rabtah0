"""MySQL / MariaDB datasource.

config keys: host, port (3306), database, user, password
"""
from __future__ import annotations

from urllib.parse import quote_plus

from sqlalchemy import text

from .sql_alchemy_source import SqlAlchemyDataSource


class MySqlDataSource(SqlAlchemyDataSource):
    dialect = "mysql"

    def _url(self) -> str:
        c = self.config
        user = quote_plus(str(c.get("user", "")))
        pw = quote_plus(str(c.get("password", "")))
        host = c.get("host", "localhost")
        port = c.get("port", 3306)
        db = c.get("database", "")
        return f"mysql+pymysql://{user}:{pw}@{host}:{port}/{db}"

    def _apply_timeout(self, conn, timeout_seconds: float) -> None:
        # MySQL 5.7+/8: server-side SELECT timeout in milliseconds (session scope).
        ms = max(1, int(timeout_seconds * 1000))
        try:
            conn.execute(text(f"SET SESSION MAX_EXECUTION_TIME = {ms}"))
        except Exception:
            pass  # older MySQL / MariaDB lack this knob
