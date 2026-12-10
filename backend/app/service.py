"""High-level orchestration service.

Manages one or more **datasources**, each with its own connector, schema and
(datasource-scoped) Neo4j graph:

    connector.introspect() -> schema -> build datasource-scoped graph
    -> generate semantic metadata -> answer questions against that datasource.

The CSV demo/upload flow uses a reserved ``default`` datasource so the original
single-dataset behaviour is preserved.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from .agent.embedding_provider import BaseEmbedder, make_embedder
from .agent.llm_provider import BaseLLM, LLMError, make_llm
from .agent.workflow import Agent
from .config import settings
from .datasources.base import DataSource
from .datasources.factory import make_datasource
from .graph.schema_graph import DEFAULT_DATASOURCE, SchemaGraph
from .ingestion.schema_models import DatabaseSchema

logger = logging.getLogger("service")


@dataclass
class DatasourceState:
    datasource: DataSource
    graph: SchemaGraph
    dialect: str
    schema: Optional[DatabaseSchema] = None
    build_report: dict = field(default_factory=dict)
    metadata_report: dict = field(default_factory=dict)
    graph_report: dict = field(default_factory=dict)
    ready: bool = False


class KnowledgeBaseService:
    def __init__(self):
        self._sources: dict[str, DatasourceState] = {}
        self._llm: Optional[BaseLLM] = None
        self._embedder: Optional[BaseEmbedder] = None
        self._embedder_loaded = False

    # ------------------------------------------------------------------ #
    def _get_llm(self) -> Optional[BaseLLM]:
        if self._llm is not None:
            return self._llm
        if not settings.has_llm():
            return None
        try:
            self._llm = make_llm()
        except LLMError:
            self._llm = None
        return self._llm

    def _get_embedder(self) -> Optional[BaseEmbedder]:
        """Cached embedder; ``None`` when disabled or the optional dep is missing.

        The model load can be slow, so we memoize the first result (including the
        ``None`` "unavailable" outcome) via ``_embedder_loaded``.
        """
        if self._embedder_loaded:
            return self._embedder
        self._embedder = make_embedder()
        self._embedder_loaded = True
        return self._embedder

    def _metadata_cache_for(self, ds_id: str) -> Path:
        if ds_id == DEFAULT_DATASOURCE:
            return settings.METADATA_CACHE
        return settings.DATASOURCE_DIR / f"metadata_{ds_id}.json"

    # ------------------------------------------------------------------ #
    # Generic datasource ingestion
    # ------------------------------------------------------------------ #
    def ingest_source(
        self,
        datasource_id: str,
        kind: str,
        config: Optional[dict] = None,
        *,
        use_llm: bool = True,
    ) -> dict:
        """Introspect a datasource, build its scoped graph + metadata."""
        settings.ensure_dirs()
        ds_id = str(datasource_id)
        datasource = make_datasource(kind, config or {})

        introspected = datasource.introspect()
        schema = introspected.schema

        from .metadata.semantic import generate_metadata

        metadata_report = generate_metadata(
            schema,
            llm=self._get_llm() if use_llm else None,
            cache_path=self._metadata_cache_for(ds_id),
            use_llm=use_llm,
        )

        graph = SchemaGraph(datasource_id=ds_id)
        # Embeddings are local + free, so build them regardless of use_llm (which
        # only gates paid LLM metadata). Cached synonyms still enrich the vectors.
        graph_report = graph.build(schema, embedder=self._get_embedder())

        state = DatasourceState(
            datasource=datasource,
            graph=graph,
            dialect=datasource.dialect,
            schema=schema,
            build_report=introspected.report,
            metadata_report=metadata_report,
            graph_report=graph_report,
            ready=True,
        )
        self._sources[ds_id] = state
        logger.info(
            "Ingested datasource %s (%s): %d tables, %d relationships",
            ds_id,
            kind,
            len(schema.tables),
            len(schema.relationships),
        )
        return self.status(ds_id)

    # ------------------------------------------------------------------ #
    # Legacy CSV convenience (default datasource)
    # ------------------------------------------------------------------ #
    def ingest(self, csv_dir: Optional[str | Path] = None, *, use_llm: bool = True) -> dict:
        """Run the CSV pipeline into the reserved ``default`` datasource."""
        config = {
            "csv_dir": str(csv_dir) if csv_dir else str(settings.DATA_DIR),
            "db_path": str(settings.DB_PATH),
        }
        return self.ingest_source(DEFAULT_DATASOURCE, "csv", config, use_llm=use_llm)

    def save_uploads(self, files: list[tuple[str, bytes]], *, replace: bool = True) -> Path:
        """Persist uploaded (filename, content) CSVs into the data directory."""
        settings.ensure_dirs()
        target = settings.DATA_DIR
        if replace and target.exists():
            for old in target.glob("*.csv"):
                old.unlink()
        for filename, content in files:
            name = Path(filename).name
            if not name.lower().endswith(".csv"):
                continue
            (target / name).write_bytes(content)
        return target

    # ------------------------------------------------------------------ #
    def _state(self, datasource_id: str = DEFAULT_DATASOURCE) -> Optional[DatasourceState]:
        return self._sources.get(str(datasource_id))

    @property
    def ready(self) -> bool:
        st = self._state()
        return bool(st and st.ready)

    def status(self, datasource_id: str = DEFAULT_DATASOURCE) -> dict:
        st = self._state(datasource_id)
        if not st or not st.ready:
            return {
                "ready": False,
                "llm_enabled": settings.has_llm(),
                "provider": settings.LLM_PROVIDER,
                "model": settings.active_model(),
                "embeddings_enabled": self._get_embedder() is not None,
                "embedding_model": settings.EMBEDDING_MODEL if settings.has_embeddings() else None,
                "dialect": None,
                "database": {},
                "metadata": {},
                "graph": {},
                "components": [],
            }
        return {
            "ready": st.ready,
            "llm_enabled": settings.has_llm(),
            "provider": settings.LLM_PROVIDER,
            "model": settings.active_model(),
            "embeddings_enabled": self._get_embedder() is not None,
            "embedding_model": settings.EMBEDDING_MODEL if settings.has_embeddings() else None,
            "dialect": st.dialect,
            "database": st.build_report,
            "metadata": st.metadata_report,
            "graph": st.graph_report,
            "components": st.graph.connected_components(),
        }

    def tables(self, datasource_id: str = DEFAULT_DATASOURCE) -> list[dict]:
        st = self._state(datasource_id)
        if not st or not st.schema:
            return []
        return [t.to_dict() for t in st.schema.tables.values()]

    def relationships(self, datasource_id: str = DEFAULT_DATASOURCE) -> list[dict]:
        st = self._state(datasource_id)
        if not st or not st.schema:
            return []
        return [r.to_dict() for r in st.schema.relationships]

    def graph_overview(self, datasource_id: str = DEFAULT_DATASOURCE) -> dict:
        st = self._state(datasource_id)
        if not st or not st.ready:
            return {"tables": [], "relationships": [], "components": []}
        full = st.graph.full_schema_context()
        return {
            "tables": full["tables"],
            "relationships": full["relationships"],
            "components": st.graph.connected_components(),
        }

    # ------------------------------------------------------------------ #
    def ask(
        self,
        question: str,
        max_depth: int = 2,
        *,
        datasource_id: str = DEFAULT_DATASOURCE,
        history: Optional[list[dict]] = None,
    ) -> dict:
        base_result = {
            "question": question,
            "status": "unanswerable",
            "answer": "",
            "sql": "",
            "columns": [],
            "rows": [],
            "truncated": False,
            "chart": None,
            "trace": {},
        }
        st = self._state(datasource_id)
        if not st or not st.ready:
            base_result["answer"] = "No data ingested yet for this datasource."
            return base_result
        llm = self._get_llm()
        if llm is None:
            base_result["status"] = "error"
            base_result["answer"] = (
                f"LLM is not configured for provider '{settings.LLM_PROVIDER}'."
            )
            return base_result
        agent = Agent(st.graph, llm, st.datasource, embedder=self._get_embedder())
        return agent.answer(question, max_depth=max_depth, history=history)


# Module-level singleton used by the API.
service = KnowledgeBaseService()
