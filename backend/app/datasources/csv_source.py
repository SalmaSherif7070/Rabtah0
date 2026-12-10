"""CSV datasource - wraps the original ingestion pipeline unchanged.

config keys:
    csv_dir   - directory of *.csv files (defaults to settings.DATA_DIR)
    db_path   - where to build the SQLite file (defaults to settings.DB_PATH)
"""
from __future__ import annotations

from pathlib import Path

from ..agent.sql_executor import ExecutionResult, execute_sql
from ..config import settings
from ..ingestion.relationship_detector import detect_relationships
from ..ingestion.schema_inspector import inspect_csv_dir
from ..ingestion.schema_models import DatabaseSchema
from ..ingestion.sqlite_builder import build_database
from .base import DataSource, IntrospectResult


class CsvDataSource(DataSource):
    dialect = "sqlite"

    def __init__(self, config: dict | None = None):
        super().__init__(config)
        self.csv_dir = Path(self.config.get("csv_dir") or settings.DATA_DIR)
        self.db_path = Path(self.config.get("db_path") or settings.DB_PATH)

    def introspect(self) -> IntrospectResult:
        inspected = inspect_csv_dir(self.csv_dir)
        if not inspected:
            raise ValueError(f"No CSV files found in {self.csv_dir}")
        relationships = detect_relationships(inspected)
        schema = DatabaseSchema(
            tables={name: s for name, (s, _) in inspected.items()},
            relationships=relationships,
        )
        report = build_database(self.db_path, inspected, relationships)
        # Expose raw (schema, dataframe) map so the metadata layer can run.
        self._inspected = inspected
        return IntrospectResult(schema=schema, report=report)

    def execute(self, sql: str, *, max_rows: int, timeout_seconds: float) -> ExecutionResult:
        return execute_sql(
            self.db_path, sql, max_rows=max_rows, timeout_seconds=timeout_seconds
        )
