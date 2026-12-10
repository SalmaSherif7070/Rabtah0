"""Neo4j-backed schema graph (datasource-scoped).

Every node carries a ``ds`` property (the datasource id) so multiple datasources
can live in one Neo4j instance without colliding. All reads filter on ``ds``.

Node labels
    (:Table  {ds, name, description, summary, keywords, synonyms, row_count,
              primary_key, embedding})
    (:Column {ds, id, table, name, sqlite_type, nullable,
              is_primary_key, is_foreign_key, description, semantic_meaning,
              synonyms, embedding})

Relationships
    (:Table)-[:HAS_COLUMN]->(:Column)
    (:Table)-[:FOREIGN_KEY {source_column, target_column, cardinality,
                            confidence, status, overlap, join_condition}]->(:Table)
            # direction: child (foreign key holder) -> parent (primary key holder)

The graph is the agent's navigation layer. When an embedder is supplied at build
time, each Table/Column node carries an ``embedding`` vector and native Neo4j
vector indexes are created, enabling :func:`vector_search` to retrieve
semantically relevant candidates. :func:`retrieve_subschema` then traverses
FOREIGN_KEY edges (treated as undirected) to assemble a minimal join-ready schema
context, and :func:`fk_neighbors` expands a candidate set by one hop (used by the
agent's refine loop).
"""
from __future__ import annotations

import logging

from ..config import settings
from ..ingestion.schema_models import DatabaseSchema
from .neo4j_client import get_driver

logger = logging.getLogger("graph")

DEFAULT_DATASOURCE = "default"

TABLE_VECTOR_INDEX = "table_embeddings"
COLUMN_VECTOR_INDEX = "column_embeddings"


def _table_embed_text(t) -> str:
    aliases = ", ".join(list(t.synonyms or []) + list(t.keywords or []))
    return f"{t.name}. {t.description or t.summary or ''} {aliases}".strip()


def _column_embed_text(table_name: str, c) -> str:
    meaning = c.description or c.semantic_meaning or ""
    aliases = ", ".join(c.synonyms or [])
    return f"{table_name}.{c.name}. {meaning} {aliases}".strip()


def _column_id(ds: str, table: str, column: str) -> str:
    return f"{ds}:{table}.{column}"


class SchemaGraph:
    """All reads/writes of the schema graph go through this class.

    Each instance is scoped to one ``datasource_id``.
    """

    def __init__(self, datasource_id: str | None = None, database: str | None = None):
        self.ds = str(datasource_id or DEFAULT_DATASOURCE)
        self.database = database  # None -> default Neo4j database

    # --------------------------------------------------------------------- #
    # Build
    # --------------------------------------------------------------------- #
    def build(self, schema: DatabaseSchema, embedder=None) -> dict:
        """Wipe and rebuild this datasource's subgraph from a DatabaseSchema.

        When ``embedder`` is provided, every Table/Column node is embedded (name +
        description + synonyms) and native vector indexes are (re)created so
        :func:`vector_search` can retrieve semantically relevant candidates.
        """
        tables_payload = []
        columns_payload = []
        for t in schema.tables.values():
            tables_payload.append(
                {
                    "name": t.name,
                    "description": t.description,
                    "summary": t.summary,
                    "keywords": t.keywords,
                    "synonyms": list(t.synonyms or []),
                    "row_count": t.row_count,
                    "primary_key": t.primary_key,
                    "embedding": None,
                }
            )
            for c in t.columns:
                columns_payload.append(
                    {
                        "id": _column_id(self.ds, t.name, c.name),
                        "table": t.name,
                        "name": c.name,
                        "sqlite_type": c.sqlite_type,
                        "nullable": c.nullable,
                        "is_primary_key": c.is_primary_key,
                        "is_foreign_key": c.is_foreign_key,
                        "description": c.description,
                        "semantic_meaning": c.semantic_meaning,
                        "synonyms": list(c.synonyms or []),
                        "embedding": None,
                    }
                )

        # Embed node texts in two batches (one encode call each) when enabled.
        embedded = False
        if embedder is not None:
            try:
                tables = list(schema.tables.values())
                t_vecs = embedder.embed([_table_embed_text(t) for t in tables])
                for payload, vec in zip(tables_payload, t_vecs):
                    payload["embedding"] = vec
                col_texts, col_refs = [], []
                for t in tables:
                    for c in t.columns:
                        col_texts.append(_column_embed_text(t.name, c))
                        col_refs.append(_column_id(self.ds, t.name, c.name))
                c_vecs = embedder.embed(col_texts)
                by_id = dict(zip(col_refs, c_vecs))
                for payload in columns_payload:
                    payload["embedding"] = by_id.get(payload["id"])
                embedded = True
            except Exception as exc:  # pragma: no cover - degrade gracefully
                logger.warning("Embedding during build failed (%s); building without vectors.", exc)

        rels_payload = [
            {
                "source_table": r.source_table,
                "source_column": r.source_column,
                "target_table": r.target_table,
                "target_column": r.target_column,
                "cardinality": r.cardinality,
                "confidence": r.confidence,
                "status": r.status,
                "overlap": r.overlap,
                "join_condition": r.join_condition,
            }
            for r in schema.active_relationships()
        ]

        driver = get_driver()
        with driver.session(database=self.database) as session:
            # Only remove THIS datasource's nodes, leaving others intact.
            session.run("MATCH (n {ds: $ds}) DETACH DELETE n", ds=self.ds)
            # Drop legacy single-column constraints (pre-multi-datasource) that
            # would reject identically-named tables across datasources.
            session.run("DROP CONSTRAINT table_name IF EXISTS")
            session.run("DROP CONSTRAINT column_id IF EXISTS")
            # Composite uniqueness keyed by (ds, name) / (ds, id).
            session.run(
                "CREATE CONSTRAINT table_ds_name IF NOT EXISTS "
                "FOR (t:Table) REQUIRE (t.ds, t.name) IS UNIQUE"
            )
            session.run(
                "CREATE CONSTRAINT column_ds_id IF NOT EXISTS "
                "FOR (c:Column) REQUIRE (c.ds, c.id) IS UNIQUE"
            )
            # A null `embedding` key leaves the property unset (Neo4j drops nulls).
            session.run(
                """
                UNWIND $tables AS t
                CREATE (:Table {
                    ds: $ds,
                    name: t.name, description: t.description, summary: t.summary,
                    keywords: t.keywords, synonyms: t.synonyms, row_count: t.row_count,
                    primary_key: t.primary_key, embedding: t.embedding
                })
                """,
                tables=tables_payload,
                ds=self.ds,
            )
            session.run(
                """
                UNWIND $columns AS c
                MATCH (t:Table {ds: $ds, name: c.table})
                CREATE (col:Column {
                    ds: $ds,
                    id: c.id, table: c.table, name: c.name,
                    sqlite_type: c.sqlite_type, nullable: c.nullable,
                    is_primary_key: c.is_primary_key, is_foreign_key: c.is_foreign_key,
                    description: c.description, semantic_meaning: c.semantic_meaning,
                    synonyms: c.synonyms, embedding: c.embedding
                })
                CREATE (t)-[:HAS_COLUMN]->(col)
                """,
                columns=columns_payload,
                ds=self.ds,
            )
            if embedded:
                self._ensure_vector_indexes(session, embedder)
            session.run(
                """
                UNWIND $rels AS r
                MATCH (child:Table {ds: $ds, name: r.source_table})
                MATCH (parent:Table {ds: $ds, name: r.target_table})
                CREATE (child)-[:FOREIGN_KEY {
                    source_column: r.source_column, target_column: r.target_column,
                    cardinality: r.cardinality, confidence: r.confidence,
                    status: r.status, overlap: r.overlap,
                    join_condition: r.join_condition
                }]->(parent)
                """,
                rels=rels_payload,
                ds=self.ds,
            )

        return {
            "tables": len(tables_payload),
            "columns": len(columns_payload),
            "relationships": len(rels_payload),
            "embedded": embedded,
        }

    def _ensure_vector_indexes(self, session, embedder) -> None:
        """Create native vector indexes for Table/Column embeddings (idempotent).

        Indexes are global (not datasource-scoped); :func:`vector_search`
        over-fetches and filters by ``ds``.
        """
        dim = int(getattr(embedder, "dim", 0) or settings.EMBEDDING_DIM)
        sim = settings.EMBEDDING_SIMILARITY or "cosine"
        for index_name, label in (
            (TABLE_VECTOR_INDEX, "Table"),
            (COLUMN_VECTOR_INDEX, "Column"),
        ):
            session.run(
                f"CREATE VECTOR INDEX {index_name} IF NOT EXISTS "
                f"FOR (n:{label}) ON (n.embedding) "
                "OPTIONS {indexConfig: {"
                "`vector.dimensions`: $dim, `vector.similarity_function`: $sim}}",
                dim=dim,
                sim=sim,
            )
        # Block until indexes are populated so the first query after ingest works.
        try:
            session.run("CALL db.awaitIndexes(60)")
        except Exception as exc:  # pragma: no cover - best effort
            logger.debug("db.awaitIndexes failed/unsupported (%s).", exc)

    # --------------------------------------------------------------------- #
    # Light reads for semantic selection
    # --------------------------------------------------------------------- #
    def table_summaries(self) -> list[dict]:
        """Lightweight per-table info for semantic table selection.

        Deliberately excludes full column statistics - only names/descriptions
        so the LLM context stays small.
        """
        driver = get_driver()
        with driver.session(database=self.database) as session:
            rows = session.run(
                """
                MATCH (t:Table {ds: $ds})
                OPTIONAL MATCH (t)-[:HAS_COLUMN]->(c:Column)
                WITH t, collect(c.name) AS cols
                RETURN t.name AS name, t.description AS description,
                       t.summary AS summary, t.keywords AS keywords,
                       t.row_count AS row_count, cols AS columns
                ORDER BY name
                """,
                ds=self.ds,
            ).data()
        return rows

    def table_names(self) -> list[str]:
        driver = get_driver()
        with driver.session(database=self.database) as session:
            return [
                r["name"]
                for r in session.run(
                    "MATCH (t:Table {ds: $ds}) RETURN t.name AS name ORDER BY name",
                    ds=self.ds,
                ).data()
            ]

    # --------------------------------------------------------------------- #
    # Vector retrieval (semantic candidate selection)
    # --------------------------------------------------------------------- #
    def vector_search(self, query_embedding: list[float], k: int) -> dict:
        """Semantic top-k over Table and Column embeddings, scoped to this ds.

        Vector indexes are global, so we over-fetch ``k * VECTOR_OVERFETCH`` and
        filter by ``ds`` before taking the top-k of each kind. Returns
        ``{"tables": [{name, score}], "columns": [{table, name, score}]}``.
        Returns empty lists if the indexes/embeddings are absent (the caller
        then falls back to summary-based selection).
        """
        if not query_embedding or k <= 0:
            return {"tables": [], "columns": []}
        fetch = max(k * max(settings.VECTOR_OVERFETCH, 1), k)
        driver = get_driver()
        try:
            with driver.session(database=self.database) as session:
                tables = session.run(
                    f"""
                    CALL db.index.vector.queryNodes('{TABLE_VECTOR_INDEX}', $fetch, $qvec)
                    YIELD node, score
                    WHERE node.ds = $ds
                    RETURN node.name AS name, score
                    ORDER BY score DESC
                    LIMIT $k
                    """,
                    fetch=fetch,
                    qvec=query_embedding,
                    ds=self.ds,
                    k=k,
                ).data()
                columns = session.run(
                    f"""
                    CALL db.index.vector.queryNodes('{COLUMN_VECTOR_INDEX}', $fetch, $qvec)
                    YIELD node, score
                    WHERE node.ds = $ds
                    RETURN node.table AS table, node.name AS name, score
                    ORDER BY score DESC
                    LIMIT $k
                    """,
                    fetch=fetch,
                    qvec=query_embedding,
                    ds=self.ds,
                    k=k,
                ).data()
            return {"tables": tables, "columns": columns}
        except Exception as exc:  # pragma: no cover - index may not exist
            logger.debug("vector_search unavailable (%s); returning empty.", exc)
            return {"tables": [], "columns": []}

    def fk_neighbors(self, tables: list[str]) -> list[str]:
        """Table names one FOREIGN_KEY hop (undirected) from ``tables`` - the
        graph-expand step of the agent's refine loop. Excludes the inputs.
        """
        seeds = [t for t in tables if t]
        if not seeds:
            return []
        driver = get_driver()
        with driver.session(database=self.database) as session:
            rows = session.run(
                """
                MATCH (t:Table {ds: $ds})-[:FOREIGN_KEY]-(n:Table {ds: $ds})
                WHERE t.name IN $seeds AND NOT n.name IN $seeds
                RETURN DISTINCT n.name AS name ORDER BY name
                """,
                seeds=seeds,
                ds=self.ds,
            ).data()
        return [r["name"] for r in rows]

    # --------------------------------------------------------------------- #
    # Connected components (business domains)
    # --------------------------------------------------------------------- #
    def connected_components(self) -> list[list[str]]:
        """Group tables into connected components over FOREIGN_KEY edges
        (treated as undirected). Uses union-find over edges fetched from Neo4j.
        """
        driver = get_driver()
        with driver.session(database=self.database) as session:
            nodes = [
                r["name"]
                for r in session.run(
                    "MATCH (t:Table {ds: $ds}) RETURN t.name AS name", ds=self.ds
                ).data()
            ]
            edges = session.run(
                """
                MATCH (a:Table {ds: $ds})-[:FOREIGN_KEY]->(b:Table {ds: $ds})
                RETURN a.name AS a, b.name AS b
                """,
                ds=self.ds,
            ).data()

        parent = {n: n for n in nodes}

        def find(x):
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        def union(x, y):
            parent[find(x)] = find(y)

        for e in edges:
            if e["a"] in parent and e["b"] in parent:
                union(e["a"], e["b"])

        groups: dict[str, list[str]] = {}
        for n in nodes:
            groups.setdefault(find(n), []).append(n)
        return [sorted(g) for g in sorted(groups.values(), key=lambda g: min(g))]

    # --------------------------------------------------------------------- #
    # Traversal -> minimal schema context
    # --------------------------------------------------------------------- #
    def retrieve_subschema(self, start_tables: list[str], max_depth: int = 2) -> dict:
        """Starting from ``start_tables``, traverse FOREIGN_KEY edges up to
        ``max_depth`` hops and return a minimal join-ready schema context.
        """
        start_tables = [t for t in start_tables if t]
        if not start_tables:
            return {"tables": [], "relationships": [], "reached": []}
        depth = max(0, min(int(max_depth), 5))  # bound + validate (inlined into Cypher)

        driver = get_driver()
        with driver.session(database=self.database) as session:
            reached = [
                r["name"]
                for r in session.run(
                    f"""
                    MATCH (s:Table {{ds: $ds}}) WHERE s.name IN $starts
                    MATCH p = (s)-[:FOREIGN_KEY*0..{depth}]-(reached:Table {{ds: $ds}})
                    RETURN DISTINCT reached.name AS name
                    """,
                    starts=start_tables,
                    ds=self.ds,
                ).data()
            ]
            reached = sorted(set(reached) | set(start_tables))

            tables = session.run(
                """
                MATCH (t:Table {ds: $ds}) WHERE t.name IN $reached
                MATCH (t)-[:HAS_COLUMN]->(c:Column)
                WITH t, c ORDER BY c.is_primary_key DESC, c.name
                RETURN t.name AS name, t.description AS description,
                       t.summary AS summary, t.primary_key AS primary_key,
                       collect({
                           name: c.name, sqlite_type: c.sqlite_type,
                           nullable: c.nullable, is_primary_key: c.is_primary_key,
                           is_foreign_key: c.is_foreign_key,
                           description: c.description
                       }) AS columns
                ORDER BY name
                """,
                reached=reached,
                ds=self.ds,
            ).data()

            relationships = session.run(
                """
                MATCH (a:Table {ds: $ds})-[r:FOREIGN_KEY]->(b:Table {ds: $ds})
                WHERE a.name IN $reached AND b.name IN $reached
                RETURN a.name AS source_table, r.source_column AS source_column,
                       b.name AS target_table, r.target_column AS target_column,
                       r.cardinality AS cardinality, r.confidence AS confidence,
                       r.join_condition AS join_condition
                ORDER BY source_table, target_table
                """,
                reached=reached,
                ds=self.ds,
            ).data()

        return {"tables": tables, "relationships": relationships, "reached": reached}

    def full_schema_context(self) -> dict:
        """Entire schema (used for validation / debugging)."""
        return self.retrieve_subschema(self.table_names(), max_depth=5)
