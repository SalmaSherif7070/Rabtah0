"""End-to-end agent tests (skipped unless both Neo4j and Groq are available).

These exercise the full pipeline against real Groq responses, so they assert on
structural behaviour (status, chosen tables, SQL safety) rather than exact
natural-language wording.
"""
from __future__ import annotations

import pytest

from backend.app.service import KnowledgeBaseService

from .conftest import requires_llm, requires_neo4j


@pytest.fixture(scope="module")
def service(csv_dir):
    svc = KnowledgeBaseService()
    svc.ingest(csv_dir, use_llm=False)  # deterministic metadata to keep it fast
    return svc


@requires_neo4j
@requires_llm
def test_single_table_query(service):
    r = service.ask("Show me all employees earning more than 20000.")
    assert r["status"] == "answered"
    assert "employees" in r["sql"].lower()
    assert r["rows"], "expected some rows"


@requires_neo4j
@requires_llm
def test_aggregation_query(service):
    r = service.ask("What is the total budget allocated to each department?")
    assert r["status"] == "answered"
    # Model-driven selection may answer this validly with or without an explicit
    # GROUP BY (the departments table carries a per-department budget), so assert
    # the real invariant: one budget figure per department (8 departments).
    assert "departments" in r["sql"].lower()
    assert len(r["rows"]) == 8


@requires_neo4j
@requires_llm
def test_independent_domain_excludes_hr(service):
    r = service.ask("What are the top-selling products based on total sales?")
    assert r["status"] == "answered"
    sql = r["sql"].lower()
    assert "products" in sql
    # Must not touch the unrelated HR domain.
    assert "employees" not in sql and "departments" not in sql


@requires_neo4j
@requires_llm
def test_missing_information_not_hallucinated(service):
    r = service.ask("Show me the performance rating of every employee.")
    assert r["status"] == "unanswerable"
    assert not r["sql"]


@requires_neo4j
@requires_llm
def test_ambiguous_asks_for_clarification(service):
    r = service.ask("Show me the top employees.")
    assert r["status"] == "needs_clarification"
    assert not r["sql"]
