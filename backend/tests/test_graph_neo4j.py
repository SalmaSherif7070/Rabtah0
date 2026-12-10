"""Integration tests for the Neo4j schema graph (skipped if Neo4j is down)."""
from __future__ import annotations

import pytest

from backend.app.graph.schema_graph import SchemaGraph
from backend.app.ingestion.schema_models import DatabaseSchema
from backend.app.metadata.semantic import generate_metadata

from .conftest import HashEmbedder, requires_neo4j


def _schema(inspected, relationships) -> DatabaseSchema:
    schema = DatabaseSchema(
        tables={name: s for name, (s, _) in inspected.items()},
        relationships=relationships,
    )
    generate_metadata(schema, llm=None, use_llm=False)  # deterministic only
    return schema


@pytest.fixture(scope="module")
def built_graph(inspected, relationships):
    graph = SchemaGraph()
    graph.build(_schema(inspected, relationships))
    return graph


@pytest.fixture(scope="module")
def vector_graph(inspected, relationships):
    """Graph built with a stub embedder on a separate datasource id."""
    graph = SchemaGraph(datasource_id="test_vec")
    report = graph.build(_schema(inspected, relationships), embedder=HashEmbedder())
    assert report["embedded"] is True
    return graph


@requires_neo4j
def test_graph_built(built_graph):
    names = built_graph.table_names()
    assert len(names) == 13


@requires_neo4j
def test_two_connected_components(built_graph):
    comps = built_graph.connected_components()
    assert len(comps) == 2
    sizes = sorted(len(c) for c in comps)
    # HR domain (4) and the enriched e-commerce domain (9).
    assert sizes == [4, 9]


@requires_neo4j
def test_traversal_stays_in_domain(built_graph):
    sub = built_graph.retrieve_subschema(["employees"], max_depth=2)
    reached = set(sub["reached"])
    # Should reach HR tables, never e-commerce ones.
    assert "departments" in reached
    assert "customers" not in reached
    assert "orders" not in reached


@requires_neo4j
def test_traversal_finds_join_path(built_graph):
    sub = built_graph.retrieve_subschema(["employee_projects"], max_depth=1)
    reached = set(sub["reached"])
    assert {"employees", "projects"} <= reached
    assert len(sub["relationships"]) >= 2


@requires_neo4j
def test_table_summaries_are_lightweight(built_graph):
    summaries = built_graph.table_summaries()
    # Summaries carry descriptions/keywords but not full column statistics.
    assert all("description" in s and "keywords" in s for s in summaries)


@requires_neo4j
def test_fk_neighbors_expands_one_hop(vector_graph):
    # The junction table bridges employees and projects.
    assert set(vector_graph.fk_neighbors(["employee_projects"])) == {
        "employees",
        "projects",
    }
    # Inputs themselves are excluded from the neighbor set.
    assert "employee_projects" not in vector_graph.fk_neighbors(["employee_projects"])


@requires_neo4j
def test_vector_search_is_ds_scoped(vector_graph):
    qvec = HashEmbedder().embed_one("employee salary and department budget")
    hits = vector_graph.vector_search(qvec, k=5)
    valid = set(vector_graph.table_names())
    assert hits["tables"], "expected at least one table hit"
    # All hits belong to this datasource's schema and are capped at k.
    assert all(h["name"] in valid for h in hits["tables"])
    assert len(hits["tables"]) <= 5
    assert all(c["table"] in valid for c in hits["columns"])


@requires_neo4j
def test_vector_search_empty_without_embeddings(built_graph):
    # built_graph was created without an embedder -> no vectors -> empty result.
    qvec = HashEmbedder().embed_one("anything")
    hits = built_graph.vector_search(qvec, k=5)
    assert hits == {"tables": [], "columns": []}
