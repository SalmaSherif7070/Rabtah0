"""Dataclasses describing an inferred database schema.

These structures are the single source of truth shared by the ingestion layer,
the schema graph, the metadata layer and the agent.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class ColumnSchema:
    name: str
    sqlite_type: str                 # INTEGER | REAL | TEXT
    nullable: bool
    is_primary_key: bool = False
    is_foreign_key: bool = False
    distinct_count: int = 0
    null_count: int = 0
    total_count: int = 0
    unique: bool = False
    sample_values: list = field(default_factory=list)
    # Semantic metadata (filled by the metadata layer; may be deterministic or LLM)
    description: str = ""
    semantic_meaning: str = ""
    synonyms: list = field(default_factory=list)  # business aliases for retrieval

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "sqlite_type": self.sqlite_type,
            "nullable": self.nullable,
            "is_primary_key": self.is_primary_key,
            "is_foreign_key": self.is_foreign_key,
            "distinct_count": self.distinct_count,
            "null_count": self.null_count,
            "total_count": self.total_count,
            "unique": self.unique,
            "sample_values": self.sample_values,
            "description": self.description,
            "semantic_meaning": self.semantic_meaning,
            "synonyms": self.synonyms,
        }


@dataclass
class Relationship:
    source_table: str                # child (holds the foreign key)
    source_column: str
    target_table: str                # parent (holds the primary key)
    target_column: str
    relationship_type: str = "foreign_key"
    cardinality: str = "many-to-one"  # many-to-one | one-to-one
    overlap: float = 0.0              # fraction of child values found in parent
    confidence: str = "strong"        # strong | ambiguous
    status: str = "inferred"          # inferred | confirmed | rejected

    @property
    def join_condition(self) -> str:
        return (
            f"{self.source_table}.{self.source_column} = "
            f"{self.target_table}.{self.target_column}"
        )

    def to_dict(self) -> dict:
        d = {
            "source_table": self.source_table,
            "source_column": self.source_column,
            "target_table": self.target_table,
            "target_column": self.target_column,
            "relationship_type": self.relationship_type,
            "cardinality": self.cardinality,
            "overlap": round(self.overlap, 3),
            "confidence": self.confidence,
            "status": self.status,
            "join_condition": self.join_condition,
        }
        return d


@dataclass
class TableSchema:
    name: str
    columns: list[ColumnSchema]
    primary_key: Optional[str]
    row_count: int
    # Semantic metadata
    description: str = ""
    summary: str = ""
    keywords: list[str] = field(default_factory=list)
    synonyms: list[str] = field(default_factory=list)  # business aliases for retrieval

    def column(self, name: str) -> Optional[ColumnSchema]:
        for c in self.columns:
            if c.name == name:
                return c
        return None

    @property
    def column_names(self) -> list[str]:
        return [c.name for c in self.columns]

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "primary_key": self.primary_key,
            "row_count": self.row_count,
            "description": self.description,
            "summary": self.summary,
            "keywords": self.keywords,
            "synonyms": self.synonyms,
            "columns": [c.to_dict() for c in self.columns],
        }


@dataclass
class DatabaseSchema:
    tables: dict[str, TableSchema] = field(default_factory=dict)
    relationships: list[Relationship] = field(default_factory=list)

    def active_relationships(self) -> list[Relationship]:
        """Relationships that are safe to use for joins (not rejected)."""
        return [r for r in self.relationships if r.status != "rejected"]

    def to_dict(self) -> dict:
        return {
            "tables": {name: t.to_dict() for name, t in self.tables.items()},
            "relationships": [r.to_dict() for r in self.relationships],
        }
