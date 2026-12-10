"""Tests for charts-as-tools: the agent's tool call drives the primary chart,
while the remaining fitting tools are kept as alternatives.

A tiny fake LLM records the tool schemas it is offered and returns a scripted
tool call, so the agentic path is exercised with no network.
"""
from __future__ import annotations

from backend.app.agent.chart_recommender import recommend_chart, recommend_charts
from backend.app.agent.chart_tools import fitting_tools, profile
from backend.app.agent.llm_provider import BaseLLM


class FakeLLM(BaseLLM):
    """Returns a scripted tool call and remembers what it was offered."""

    model = "fake"

    def __init__(self, tool: str, arguments: dict):
        self._tool = tool
        self._args = arguments
        self.offered: list[str] = []

    def chat(self, *a, **k):  # pragma: no cover - unused by choose_tool here
        return "{}"

    def choose_tool(self, system, user, tools, *, temperature=0.0, max_tokens=400):
        self.offered = [t["function"]["name"] for t in tools]
        if self._tool is None:
            return None
        return {"tool": self._tool, "arguments": self._args}


def test_only_fitting_tools_are_offered():
    # Few categories, one metric: pie/donut fit, pieofpie/radar/line do not.
    llm = FakeLLM("donut", {"category_field": "dept", "value_fields": ["budget"]})
    recommend_chart("budget", ["dept", "budget"], [["A", 1], ["B", 2], ["C", 3]], llm)
    assert "pie" in llm.offered and "donut" in llm.offered
    assert "pieofpie" not in llm.offered
    assert "radar" not in llm.offered
    assert "line" not in llm.offered
    assert "column" not in llm.offered  # column is not a tool at all


def test_agent_choice_becomes_primary():
    llm = FakeLLM("donut", {"category_field": "dept", "value_fields": ["budget"]})
    spec = recommend_chart("budget", ["dept", "budget"], [["A", 1], ["B", 2]], llm)
    # Deterministic choice would be 'pie'; the agent overrides it with 'donut'.
    assert spec["type"] == "donut"
    assert spec["category_field"] == "dept"
    assert spec["value_fields"] == ["budget"]


def test_charts_list_keeps_alternatives_with_choice_first():
    llm = FakeLLM("donut", {"category_field": "dept", "value_fields": ["budget"]})
    charts = recommend_charts(
        "budget", ["dept", "budget"], [["A", 1], ["B", 2], ["C", 3]], llm, max_charts=3
    )
    assert charts[0]["type"] == "donut"  # agent's choice first
    assert len(charts) > 1  # alternatives kept
    types = [c["type"] for c in charts]
    assert len(types) == len(set(types))  # de-duplicated


def test_invalid_tool_call_falls_back_to_shape():
    # Agent picks a tool that does not fit / bad columns -> deterministic fallback.
    llm = FakeLLM("gauge", {"value_fields": ["nope"]})
    spec = recommend_chart("budget", ["dept", "budget"], [["A", 1], ["B", 2]], llm)
    assert spec["type"] == "pie"  # falls back to the shape-based best


def test_bad_columns_are_repaired_from_defaults():
    # Agent names a nonexistent value column for an otherwise-valid pie tool.
    llm = FakeLLM("pie", {"category_field": "dept", "value_fields": ["ghost"]})
    spec = recommend_chart("budget", ["dept", "budget"], [["A", 1], ["B", 2]], llm)
    assert spec["type"] == "pie"
    assert spec["value_fields"] == ["budget"]  # repaired from the tool default


def test_no_llm_uses_deterministic_fallback():
    spec = recommend_chart("budget", ["dept", "budget"], [["A", 1], ["B", 2]])
    assert spec["type"] == "pie"


def test_fitting_tools_preference_order():
    shape = profile(["order_date", "sales"], [["2024-01", 5], ["2024-02", 9]])
    names = [t.name for t in fitting_tools(shape)]
    assert names[0] == "line"  # time dimension wins
