"""DataSource interface + shared helpers for connectors.

A connector turns some backend (CSV files, SQLite, Postgres, MySQL, Trino,
ClickHouse) into:

  * a :class:`DatabaseSchema` (tables, columns, relationships) for the graph, and
  * read-only query execution returning an :class:`ExecutionResult`.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from ..agent.sql_executor import ExecutionResult
from ..ingestion.schema_models import ColumnSchema, DatabaseSchema, Relationship, TableSchema


@dataclass
class IntrospectResult:
    schema: DatabaseSchema
    report: dict = field(default_factory=dict)


class DataSource(ABC):
    """Base class for all datasource connectors."""

    #: SQL dialect name, used to steer SQL generation and messaging.
    dialect: str = "sql"

    def __init__(self, config: dict | None = None):
        self.config = config or {}

    @abstractmethod
    def introspect(self) -> IntrospectResult:
        """Inspect the backend and return its schema + a build/connect report."""

    @abstractmethod
    def execute(self, sql: str, *, max_rows: int, timeout_seconds: float) -> ExecutionResult:
        """Run a validated read-only SELECT and return rows (capped at max_rows)."""

    def test_connection(self) -> dict:
        """Best-effort connectivity check. Returns {"ok": bool, "detail": str}."""
        try:
            self.introspect()
            return {"ok": True, "detail": "Connected."}
        except Exception as exc:  # pragma: no cover - surfaced to the UI
            return {"ok": False, "detail": str(exc)}


# --------------------------------------------------------------------------- #
# Shared helpers for connectors that introspect live engines
# --------------------------------------------------------------------------- #
_NUMERIC_HINTS = ("int", "serial", "numeric", "decimal", "real", "double", "float", "money")
_INTEGER_HINTS = ("int", "serial")


def normalize_type(raw_type: str) -> str:
    """Map an arbitrary engine type name onto INTEGER / REAL / TEXT buckets.

    The agent only needs a coarse category to reason about aggregations and
    joins; the exact engine type is irrelevant to prompt construction.
    """
    t = (raw_type or "").lower()
    if any(h in t for h in _INTEGER_HINTS) and "point" not in t:
        return "INTEGER"
    if any(h in t for h in _NUMERIC_HINTS):
        return "REAL"
    if t in ("bool", "boolean"):
        return "INTEGER"
    return "TEXT"


def build_schema(
    tables: dict[str, dict],
    relationships: list[Relationship],
) -> DatabaseSchema:
    """Assemble a :class:`DatabaseSchema` from lightweight dicts.

    ``tables`` maps table name -> {
        "columns": [{"name", "type", "nullable", "pk"}],
        "primary_key": str | None,
        "row_count": int,
    }.
    """
    table_schemas: dict[str, TableSchema] = {}
    fk_cols = {(r.source_table, r.source_column) for r in relationships}
    for name, info in tables.items():
        cols = []
        for c in info["columns"]:
            cols.append(
                ColumnSchema(
                    name=c["name"],
                    sqlite_type=normalize_type(c.get("type", "")),
                    nullable=bool(c.get("nullable", True)),
                    is_primary_key=bool(c.get("pk")),
                    is_foreign_key=(name, c["name"]) in fk_cols,
                    sample_values=c.get("sample_values", []),
                )
            )
        table_schemas[name] = TableSchema(
            name=name,
            columns=cols,
            primary_key=info.get("primary_key"),
            row_count=int(info.get("row_count", 0) or 0),
        )
    return DatabaseSchema(tables=table_schemas, relationships=relationships)
