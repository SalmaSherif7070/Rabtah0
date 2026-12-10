"""Tests for the deterministic chart-shape fallback.

These exercise the shape-based selection with no LLM, so they're fully
deterministic and network-free.
"""
from __future__ import annotations

from backend.app.agent.chart_recommender import CHART_TYPES, recommend_chart


def test_single_scalar_is_gauge():
    spec = recommend_chart("total sales", ["total"], [[12345]])
    assert spec["type"] == "gauge"
    assert spec["value_fields"] == ["total"]
    assert spec["category_field"] == ""


def test_few_categories_one_metric_is_pie():
    spec = recommend_chart(
        "budget per dept", ["dept", "budget"], [["A", 10], ["B", 20], ["C", 30]]
    )
    assert spec["type"] == "pie"
    assert spec["category_field"] == "dept"
    assert spec["value_fields"] == ["budget"]


def test_many_categories_one_metric_is_bar():
    # There is no vertical 'column' chart; many categories => horizontal bars.
    rows = [[str(i), i] for i in range(20)]
    spec = recommend_chart("values", ["name", "v"], rows)
    assert spec["type"] == "partitionedbar"
    assert spec["category_field"] == "name"
    assert spec["type"] in CHART_TYPES


def test_date_dimension_is_line():
    spec = recommend_chart(
        "sales over time", ["order_date", "sales"], [["2024-01", 5], ["2024-02", 9]]
    )
    assert spec["type"] == "line"
    assert spec["category_field"] == "order_date"


def test_many_metrics_per_category_is_radar():
    spec = recommend_chart(
        "metrics", ["dept", "a", "b", "c", "d"], [["X", 1, 2, 3, 4], ["Y", 4, 3, 2, 1]]
    )
    assert spec["type"] == "radar"
    assert len(spec["value_fields"]) >= 3


def test_no_numeric_column_is_none():
    spec = recommend_chart("names", ["name"], [["a"], ["b"]])
    assert spec["type"] == "none"
    assert spec["value_fields"] == []


def test_empty_result_is_none():
    assert recommend_chart("q", [], [])["type"] == "none"
    assert recommend_chart("q", ["x"], [])["type"] == "none"


def test_spec_type_always_valid():
    spec = recommend_chart("q", ["dept", "v"], [["A", 1], ["B", 2]])
    assert spec["type"] in CHART_TYPES


def test_no_column_tool():
    # The vertical 'column' type was removed in favour of horizontal bars.
    assert "column" not in CHART_TYPES
    assert {"partitionedbar", "pieofpie"} <= CHART_TYPES
