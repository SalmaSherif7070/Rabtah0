"""Pick the most suitable chart(s) for a query result via agentic tool choice.

Each chart type the frontend can render is exposed as a *tool* (see
:mod:`chart_tools`). Given the *shape* of a result (column types, cardinality,
row count) we offer the agent only the tools that actually fit and ask it to
"call" exactly one - the most suitable chart. That choice becomes the primary
view; the remaining fitting tools are kept as alternatives so the UI can offer
several ways to look at the same data.

Every tool call is validated against the real columns. If the agent is
unavailable, errors, or returns something unusable, a deterministic fallback
based purely on the data shape is used instead. These functions never raise -
charting is a best-effort enhancement and must not break an otherwise-valid
answer.
"""
from __future__ import annotations

from typing import Optional, TypedDict

from .chart_tools import (
    CHART_TYPES,
    ChartTool,
    Shape,
    fitting_tools,
    get_tool,
    profile,
)
from .llm_provider import BaseLLM, LLMError

__all__ = ["CHART_TYPES", "ChartSpec", "recommend_chart", "recommend_charts"]


class ChartSpec(TypedDict):
    """What every ``recommend_*`` call returns - a plain dict, documented here.

    This is the complete contract the frontend consumes, so callers never have
    to guess the keys:

    - ``type``:           chart type, one of ``CHART_TYPES`` (``"none"`` => draw nothing).
    - ``category_field``: column name for the category axis/labels ("" if none).
    - ``value_fields``:   numeric column name(s) to plot.
    - ``title``:          optional chart title ("" if the agent gave none).
    - ``reason``:         short human-readable justification for the choice.
    """

    type: str
    category_field: str
    value_fields: list[str]
    title: str
    reason: str


def _none(reason: str) -> ChartSpec:
    return {"type": "none", "category_field": "", "value_fields": [], "title": "", "reason": reason}


def _spec(
    tool: ChartTool, category: str, value_fields: list[str], *, title: str = "", reason: str = ""
) -> ChartSpec:
    return {
        "type": tool.name,
        "category_field": category if tool.accepts_category else "",
        "value_fields": value_fields,
        "title": title,
        "reason": reason or tool.when_to_use,
    }


def _default_spec(tool: ChartTool, shape: Shape) -> ChartSpec:
    """The deterministic spec for a tool: its preferred columns for this shape."""
    cat = shape.category["name"] if shape.category else ""
    return _spec(tool, cat, [c["name"] for c in tool.pick_values(shape)])


# --------------------------------------------------------------------------- #
# Agentic tool call -> validated spec
# --------------------------------------------------------------------------- #
_SYSTEM = (
    "You choose the single most suitable chart to visualise a SQL query result. "
    "You are given the user's question and the SHAPE of the result (column names, "
    "inferred types, cardinality, row count) - not the full data. Call exactly one "
    "of the provided chart tools. category_field must be a non-numeric column; "
    "value_fields must be numeric columns. Use only columns that exist."
)


def _tool_user(question: str, shape: Shape) -> str:
    return f"Question: {question}\n\nResult shape:\n{shape.as_text()}"


def _spec_from_call(tool: ChartTool, args: dict, shape: Shape) -> Optional[ChartSpec]:
    """Turn a tool call's arguments into a validated spec, or None if unusable."""
    numeric_names = set(shape.numeric_names)
    value_fields = [v for v in (args.get("value_fields") or []) if v in numeric_names]
    if len(value_fields) < tool.min_values:
        # Repair an under-specified call from the tool's own defaults.
        value_fields = [c["name"] for c in tool.pick_values(shape)]
    if len(value_fields) < tool.min_values:
        return None
    value_fields = value_fields[: tool.max_values]

    category = str(args.get("category_field") or "").strip()
    if category and category not in shape.category_names:
        category = ""
    if tool.accepts_category and not category:
        # Fill from the best available label column (bars degrade to a row index).
        category = shape.category["name"] if shape.category else ""
    if tool.needs_category and not category:
        return None  # pie/donut/pieofpie/radar/line genuinely need a label column

    return _spec(
        tool,
        category,
        value_fields,
        title=str(args.get("title") or "").strip(),
        reason=str(args.get("reason") or "").strip(),
    )


def _agentic_choice(question: str, shape: Shape, tools: list[ChartTool], llm: BaseLLM) -> Optional[ChartSpec]:
    """Ask the agent to call one of ``tools``; return a validated spec or None."""
    schemas = [t.schema(shape) for t in tools]
    try:
        call = llm.choose_tool(_SYSTEM, _tool_user(question, shape), schemas, temperature=0.0, max_tokens=400)
    except LLMError:
        return None
    if not call:
        return None
    tool = get_tool(call.get("tool", ""))
    if tool is None or tool not in tools:
        return None
    args = call.get("arguments") or {}
    return _spec_from_call(tool, args if isinstance(args, dict) else {}, shape)


# --------------------------------------------------------------------------- #
# Deterministic fallback (shape only, no LLM)
# --------------------------------------------------------------------------- #
def _fallback(shape: Shape) -> ChartSpec:
    """The best single chart for this shape, by data-shape rules alone."""
    tools = fitting_tools(shape)
    if not tools:
        return _none("No numeric column to plot.")
    # fitting_tools is already in preference order (gauge > line > radar > pie > ...),
    # so the first fitting tool is the deterministic best.
    return _default_spec(tools[0], shape)


# --------------------------------------------------------------------------- #
# Public entry points
# --------------------------------------------------------------------------- #
def recommend_chart(
    question: str,
    columns: list[str],
    rows: list[list],
    llm: Optional[BaseLLM] = None,
) -> ChartSpec:
    """Return the single most suitable chart spec for a result. Never raises."""
    try:
        if not columns or not rows:
            return _none("Empty result.")
        shape = profile(columns, rows)
        tools = fitting_tools(shape)
        if not tools:
            return _none("No numeric column to plot.")
        if llm is not None:
            chosen = _agentic_choice(question, shape, tools, llm)
            if chosen is not None:
                return chosen
        return _fallback(shape)
    except Exception:  # pragma: no cover - charting must never break an answer
        return _none("Chart selection failed.")


def recommend_charts(
    question: str,
    columns: list[str],
    rows: list[list],
    llm: Optional[BaseLLM] = None,
    max_charts: int = 3,
) -> list[ChartSpec]:
    """Return 1..max_charts chart specs, the agent's choice first.

    The first spec is the most suitable chart (the agent's tool call, or the
    deterministic best if no LLM). The rest are the other charts that also fit
    the result shape, so the UI can offer alternative views. Never raises.
    """
    try:
        if not columns or not rows:
            return [_none("Empty result.")]
        shape = profile(columns, rows)
        tools = fitting_tools(shape)
        if not tools:
            return [_none("No numeric column to plot.")]

        primary = recommend_chart(question, columns, rows, llm)
        specs = [primary] if primary.get("type") != "none" else []
        # Every fitting tool as an alternative, in preference order.
        specs.extend(_default_spec(t, shape) for t in tools)

        # De-duplicate by chart type, keeping the agent's choice first.
        seen: set[str] = set()
        ordered: list[ChartSpec] = []
        for spec in specs:
            if spec["type"] in seen:
                continue
            seen.add(spec["type"])
            ordered.append(spec)
        return ordered[:max_charts] or [_none("No numeric column to plot.")]
    except Exception:  # pragma: no cover
        return [_none("Chart selection failed.")]
