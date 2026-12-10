"""Tests for the agent's vector-first table selection + agentic refine loop.

These stub the LLM and the embedder, so they run without Groq. The ones that
exercise vector_search / fk_neighbors need a real Neo4j (skipped otherwise); the
ambiguity and embedder-off fallback paths need neither.
"""
from __future__ import annotations

import pytest

from backend.app.agent.workflow import Agent
from backend.app.graph.schema_graph import SchemaGraph
from backend.app.ingestion.schema_models import DatabaseSchema
from backend.app.metadata.semantic import generate_metadata

from .conftest import HashEmbedder, requires_neo4j


class StubLLM:
    """Returns canned JSON: ``analyze`` for planning prompts, and a scripted
    sequence for the schema-selection (sufficiency) prompts."""

    model = "stub"

    def __init__(self, analyze: dict, sufficiency: list[dict] | None = None):
        self.analyze = analyze
        self.sufficiency = list(sufficiency or [])
        self.suff_calls = 0

    def chat_json(self, system: str, user: str, **kw) -> dict:
        if "schema-selection" in system:
            idx = min(self.suff_calls, len(self.sufficiency) - 1)
            self.suff_calls += 1
            return self.sufficiency[idx]
        return self.analyze

    def chat(self, system: str, user: str, **kw) -> str:  # pragma: no cover - unused here
        return "stub answer"


def _schema(inspected, relationships) -> DatabaseSchema:
    schema = DatabaseSchema(
        tables={name: s for name, (s, _) in inspected.items()},
        relationships=relationships,
    )
    generate_metadata(schema, llm=None, use_llm=False)
    return schema


@pytest.fixture(scope="module")
def vec_graph(inspected, relationships):
    graph = SchemaGraph(datasource_id="test_vecsel")
    graph.build(_schema(inspected, relationships), embedder=HashEmbedder())
    return graph


@pytest.fixture(scope="module")
def plain_graph(inspected, relationships):
    graph = SchemaGraph(datasource_id="test_plain")
    graph.build(_schema(inspected, relationships))  # no embedder -> no vectors
    return graph


def _base() -> dict:
    return {"status": "error", "answer": "", "trace": {}}


# --------------------------------------------------------------------------- #
# No Neo4j needed
# --------------------------------------------------------------------------- #
def test_ambiguous_short_circuits_before_retrieval():
    llm = StubLLM({"is_ambiguous": True, "clarifying_question": "By salary or by count?"})
    agent = Agent(graph=None, llm=llm, datasource=None, embedder=HashEmbedder())
    result = _base()
    selected = agent._select_tables("top employees", [{"name": "employees"}], None, result)
    assert selected is None
    assert result["status"] == "needs_clarification"
    assert "salary" in result["answer"].lower()


def test_fallback_to_summaries_when_no_embedder():
    analyze = {"is_ambiguous": False, "selected_tables": ["employees"], "likely_answerable": True}
    agent = Agent(graph=None, llm=StubLLM(analyze), datasource=None, embedder=None)
    result = _base()
    selected = agent._select_tables("show employees", [{"name": "employees"}], None, result)
    assert selected == ["employees"]


# --------------------------------------------------------------------------- #
# Require Neo4j (real vector_search / fk_neighbors / traversal)
# --------------------------------------------------------------------------- #
@requires_neo4j
def test_refine_loop_pulls_in_junction_table(vec_graph):
    analyze = {"is_ambiguous": False, "search_terms": "employees projects assignments"}
    sufficiency = [
        # Round 0: the bridge is missing.
        {"sufficient": False, "missing": ["which employees are assigned to which projects"],
         "selected_tables": ["employees", "projects"]},
        # Round 1: after graph-expand brought in the junction table.
        {"sufficient": True,
         "selected_tables": ["employees", "projects", "employee_projects"]},
    ]
    agent = Agent(vec_graph, StubLLM(analyze, sufficiency), datasource=None, embedder=HashEmbedder())
    result = _base()
    selected = agent._select_tables(
        "who works on which projects", vec_graph.table_summaries(), None, result
    )
    assert selected is not None
    assert "employee_projects" in selected
    assert len(result["trace"]["sufficiency"]) == 2
    assert result["trace"]["refine_rounds"] == 1


@requires_neo4j
def test_runtime_fallback_when_index_empty(plain_graph):
    # Embedder present, but the graph has no vectors -> vector_search empty ->
    # fall back to summary selection (same StubLLM serves both analyze prompts).
    analyze = {
        "is_ambiguous": False,
        "search_terms": "employees",
        "selected_tables": ["employees"],
        "likely_answerable": True,
    }
    agent = Agent(plain_graph, StubLLM(analyze), datasource=None, embedder=HashEmbedder())
    result = _base()
    selected = agent._select_tables(
        "show employees", plain_graph.table_summaries(), None, result
    )
    assert selected == ["employees"]
