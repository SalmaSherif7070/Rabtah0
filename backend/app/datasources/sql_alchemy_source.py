"""Shared SQLAlchemy-backed connector for Postgres and MySQL.

Introspection uses SQLAlchemy's reflection (`inspect()`), which reads declared
primary keys and foreign keys from the engine's catalog. Execution runs inside a
read-only transaction.
"""
from __future__ import annotations

from ..agent.sql_executor import ExecutionResult
from ..ingestion.schema_models import Relationship
from .base import DataSource, IntrospectResult, build_schema


class SqlAlchemyDataSource(DataSource):
    """Base for engines reachable via a SQLAlchemy URL."""

    #: Statement run at the start of the transaction to enforce read-only, or None.
    read_only_stmt: str | None = None

    def _url(self) -> str:
        raise NotImplementedError

    def _engine(self):
        from sqlalchemy import create_engine

        return create_engine(self._url(), pool_pre_ping=True, future=True)

    def introspect(self) -> IntrospectResult:
        from sqlalchemy import inspect as sa_inspect
        from sqlalchemy import text

        engine = self._engine()
        try:
            insp = sa_inspect(engine)
            schema_name = self.config.get("schema") or None
            table_names = insp.get_table_names(schema=schema_name)
            tables: dict[str, dict] = {}
            relationships: list[Relationship] = []

            with engine.connect() as conn:
                for name in table_names:
                    pk_cols = insp.get_pk_constraint(name, schema=schema_name).get(
                        "constrained_columns"
                    ) or []
                    pk = pk_cols[0] if pk_cols else None
                    cols = []
                    for c in insp.get_columns(name, schema=schema_name):
                        cols.append(
                            {
                                "name": c["name"],
                                "type": str(c.get("type", "")),
                                "nullable": bool(c.get("nullable", True)),
                                "pk": c["name"] in pk_cols,
                            }
                        )
                    try:
                        row_count = conn.execute(
                            text(f'SELECT COUNT(*) FROM "{name}"')
                        ).scalar()
                    except Exception:
                        row_count = 0
                    tables[name] = {
                        "columns": cols,
                        "primary_key": pk,
                        "row_count": int(row_count or 0),
                    }

                    for fk in insp.get_foreign_keys(name, schema=schema_name):
                        src = fk.get("constrained_columns") or []
                        tgt = fk.get("referred_columns") or []
                        ref_table = fk.get("referred_table")
                        for s_col, t_col in zip(src, tgt):
                            relationships.append(
                                Relationship(
                                    source_table=name,
                                    source_column=s_col,
                                    target_table=ref_table,
                                    target_column=t_col,
                                    overlap=1.0,
                                    confidence="strong",
                                )
                            )

            schema = build_schema(tables, relationships)
            report = {
                "db_path": self._safe_url(),
                "tables": {n: t["row_count"] for n, t in tables.items()},
                "enforced_foreign_keys": len(relationships),
                "valid": True,
            }
            return IntrospectResult(schema=schema, report=report)
        finally:
            engine.dispose()

    def execute(self, sql: str, *, max_rows: int, timeout_seconds: float) -> ExecutionResult:
        from sqlalchemy import text
        from sqlalchemy.exc import SQLAlchemyError

        engine = self._engine()
        try:
            with engine.connect() as conn:
                trans = conn.begin()
                try:
                    if self.read_only_stmt:
                        conn.execute(text(self.read_only_stmt))
                    self._apply_timeout(conn, timeout_seconds)
                    result = conn.execute(text(sql))
                    columns = list(result.keys())
                    fetched = result.fetchmany(max_rows + 1)
                    truncated = len(fetched) > max_rows
                    rows = [list(r) for r in fetched[:max_rows]]
                    return ExecutionResult(
                        ok=True,
                        columns=columns,
                        rows=rows,
                        row_count=len(rows),
                        truncated=truncated,
                    )
                finally:
                    # Read-only: roll back to release any locks cleanly.
                    trans.rollback()
        except SQLAlchemyError as exc:
            return ExecutionResult(False, error=f"Execution error: {exc}")
        finally:
            engine.dispose()

    # Hooks -------------------------------------------------------------- #
    def _apply_timeout(self, conn, timeout_seconds: float) -> None:
        """Engine-specific statement timeout (best-effort). Override per engine."""

    def _safe_url(self) -> str:
        host = self.config.get("host", "")
        db = self.config.get("database", "")
        return f"{self.dialect}://{host}/{db}"
