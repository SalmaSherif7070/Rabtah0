"""Charts modelled as callable *tools* for agentic selection.

Each chart type the frontend can render is described here as a tool: a name, the
situations it is good for, and a parameter contract (which columns become the
category axis and which become the numeric values). The agent is offered only
the tools that genuinely *fit* the shape of a result set and asked to "call"
exactly one of them - the same pattern as any other function/tool call.

This module is pure data + shape logic; it performs no LLM calls itself. The
orchestration (asking the model to choose a tool, validating the arguments and
falling back deterministically) lives in :mod:`chart_recommender`.

Note there is deliberately **no** vertical ``column`` tool: the frontend only
presents horizontal bars, so a categorical comparison is always a
``partitionedbar``.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from typing import Callable, Optional

_MAX_PIE_SLICES = 8  # above this a pie/donut is unreadable -> prefer bars
_PIEOFPIE_MIN = 6    # group the long tail into "Others" past this many categories

_DATE_NAME = re.compile(r"(date|time|year|month|day|quarter|week)", re.IGNORECASE)
_DATE_VALUE = re.compile(r"^\d{4}([-/]\d{1,2}([-/]\d{1,2})?)?")


# --------------------------------------------------------------------------- #
# Result-set shape
# --------------------------------------------------------------------------- #
def _is_number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _looks_like_date(name: str, values: list) -> bool:
    if _DATE_NAME.search(name or ""):
        return True
    seen = 0
    for v in values:
        if isinstance(v, (date, datetime)):
            return True
        if isinstance(v, str) and _DATE_VALUE.match(v.strip()):
            seen += 1
    return seen > 0 and seen == len(values)


@dataclass
class Shape:
    """Inferred per-column types + cardinality for one result set."""

    columns: list[dict]
    n_rows: int

    @property
    def numeric(self) -> list[dict]:
        return [c for c in self.columns if c["type"] == "number"]

    @property
    def dates(self) -> list[dict]:
        return [c for c in self.columns if c["type"] == "date"]

    @property
    def strings(self) -> list[dict]:
        return [c for c in self.columns if c["type"] == "string"]

    @property
    def category(self) -> Optional[dict]:
        """The best non-numeric column to use as a category axis, if any."""
        return (self.dates or self.strings or [None])[0]

    @property
    def category_names(self) -> list[str]:
        return [c["name"] for c in self.dates + self.strings]

    @property
    def numeric_names(self) -> list[str]:
        return [c["name"] for c in self.numeric]

    @property
    def cat_distinct(self) -> int:
        cat = self.category
        return cat["distinct"] if cat else 0

    def as_text(self) -> str:
        lines = [f"Row count: {self.n_rows}", "Columns:"]
        for p in self.columns:
            extra = "" if p["type"] == "number" else f", {p['distinct']} distinct"
            lines.append(
                f"  - {p['name']} (type: {p['type']}{extra}; sample: {p['sample']})"
            )
        return "\n".join(lines)


def profile(columns: list[str], rows: list[list]) -> Shape:
    """Infer a :class:`Shape` from result columns + rows."""
    out: list[dict] = []
    for idx, name in enumerate(columns):
        values = [r[idx] for r in rows if idx < len(r)]
        non_null = [v for v in values if v is not None]
        if non_null and all(_is_number(v) for v in non_null):
            ctype = "number"
        elif _looks_like_date(name, non_null):
            ctype = "date"
        else:
            ctype = "string"
        out.append(
            {
                "name": name,
                "index": idx,
                "type": ctype,
                "distinct": len({str(v) for v in non_null}),
                "sample": non_null[:3],
            }
        )
    return Shape(columns=out, n_rows=len(rows))


# --------------------------------------------------------------------------- #
# Chart tools
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class ChartTool:
    """One chart type the agent may choose.

    ``fits`` decides whether the tool is even offered for a given shape;
    ``pick_values`` returns the default numeric columns to plot (used both for
    the deterministic fallback and to repair an under-specified tool call).
    """

    name: str
    when_to_use: str
    needs_category: bool  # a category/label column is *required* for this chart
    max_values: int
    _fits: Callable[[Shape], bool]
    _pick: Callable[[Shape], list[dict]]
    min_values: int = 1
    accepts_category: bool = True  # uses a category when available (even if not required)

    def fits(self, shape: Shape) -> bool:
        return self._fits(shape)

    def pick_values(self, shape: Shape) -> list[dict]:
        return self._pick(shape)[: self.max_values]

    def schema(self, shape: Shape) -> dict:
        """OpenAI/Groq-style function schema, with enums bound to real columns."""
        props: dict = {
            "value_fields": {
                "type": "array",
                "items": {"type": "string", "enum": shape.numeric_names},
                "minItems": self.min_values,
                "maxItems": self.max_values,
                "description": f"{self.min_values}..{self.max_values} numeric column(s) to plot",
            }
        }
        required = ["value_fields"]
        if self.accepts_category:
            props["category_field"] = {
                "type": "string",
                "enum": shape.category_names,
                "description": "the non-numeric column used for the category axis / labels",
            }
            if self.needs_category:
                required.append("category_field")
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.when_to_use,
                "parameters": {"type": "object", "properties": props, "required": required},
            },
        }


# Registry order = deterministic preference when several tools fit (most specific
# first). The agent may still pick any fitting tool regardless of this order.
CHART_TOOLS: list[ChartTool] = [
    ChartTool(
        name="gauge",
        when_to_use="A single numeric value / KPI / percentage (one row, one number).",
        needs_category=False,
        accepts_category=False,  # a gauge has no category axis
        max_values=1,
        _fits=lambda s: s.n_rows == 1 and len(s.numeric) == 1,
        _pick=lambda s: s.numeric[:1],
    ),
    ChartTool(
        name="line",
        when_to_use="A numeric value over an ordered or time/date dimension.",
        needs_category=True,
        max_values=3,
        _fits=lambda s: bool(s.dates and s.numeric),
        _pick=lambda s: s.numeric[:3],
    ),
    ChartTool(
        name="radar",
        when_to_use="One category compared across THREE or more numeric metrics.",
        needs_category=True,
        max_values=6,
        min_values=2,
        _fits=lambda s: bool(s.category) and len(s.numeric) >= 3 and s.n_rows <= 12,
        _pick=lambda s: s.numeric[:6],
    ),
    ChartTool(
        name="pie",
        when_to_use="Parts of a whole: ONE numeric value across a FEW (<=8) categories.",
        needs_category=True,
        max_values=1,
        _fits=lambda s: bool(s.category)
        and len(s.numeric) == 1
        and s.cat_distinct <= _MAX_PIE_SLICES,
        _pick=lambda s: s.numeric[:1],
    ),
    ChartTool(
        name="donut",
        when_to_use="Like pie (a radial-gradient ring): parts of a whole across a FEW categories.",
        needs_category=True,
        max_values=1,
        _fits=lambda s: bool(s.category)
        and len(s.numeric) == 1
        and s.cat_distinct <= _MAX_PIE_SLICES,
        _pick=lambda s: s.numeric[:1],
    ),
    ChartTool(
        name="partitionedbar",
        when_to_use=(
            "Horizontal bars ranking categories by one numeric value. The general "
            "choice for a categorical comparison, including many or long-labelled "
            "categories."
        ),
        needs_category=False,  # degrades to a row index when no category exists
        max_values=1,
        _fits=lambda s: bool(s.numeric),
        _pick=lambda s: s.numeric[:1],
    ),
    # Listed after partitionedbar: a specialised alternative for many small
    # categories, not the deterministic default (bars are the safe default).
    ChartTool(
        name="pieofpie",
        when_to_use=(
            "Parts of a whole where several SMALL categories (>6 total) are grouped "
            "into an 'Others' slice and broken out into a second, linked pie."
        ),
        needs_category=True,
        max_values=1,
        _fits=lambda s: bool(s.category)
        and len(s.numeric) == 1
        and s.cat_distinct > _PIEOFPIE_MIN,
        _pick=lambda s: s.numeric[:1],
    ),
]

_BY_NAME = {t.name: t for t in CHART_TOOLS}

# Every type the frontend understands (plus the "no chart" sentinel).
CHART_TYPES = set(_BY_NAME) | {"none"}


def get_tool(name: str) -> Optional[ChartTool]:
    return _BY_NAME.get(str(name).strip().lower())


def fitting_tools(shape: Shape) -> list[ChartTool]:
    """The tools that genuinely suit this shape, in preference order."""
    return [t for t in CHART_TOOLS if t.fits(shape)]
