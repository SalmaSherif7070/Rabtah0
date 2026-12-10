"""The agentic workflow.

Two small loops, each capped at ``settings.MAX_TRIALS`` tries:

    Loop 1 (schema retrieval): vector-search the graph once for likely tables,
        then keep asking "is this enough?". If not, widen by one foreign-key hop
        and ask again. It never searches again; when the hop budget is spent it
        gives up rather than guess.
    Loop 2 (SQL): generate -> validate -> execute. On failure, feed the SQL and
        the real error back and try once more.

Short-circuits:
    * ambiguous question            -> ask a clarifying question (no SQL)
    * catalog lacks the information -> explain politely (no hallucinated columns)
"""
from __future__ import annotations

import json
import logging
from typing import Optional

from typing import TYPE_CHECKING

from ..config import settings
from ..graph.schema_graph import SchemaGraph
from .chart_recommender import recommend_charts
from .embedding_provider import BaseEmbedder
from .llm_provider import BaseLLM, LLMError
from .sql_validator import validate_sql

if TYPE_CHECKING:
    from ..datasources.base import DataSource

logger = logging.getLogger("agent")

# Sentinel returned by the vector-selection path to request fallback to the
# summary-based selector (e.g. embeddings/index unavailable at query time).
_FALLBACK = object()


def _history_text(history: Optional[list[dict]]) -> str:
    """Render prior chat turns as a compact transcript for the agent's memory.

    ``history`` is a list of {"role": "user"|"assistant", "content": str}.
    """
    if not history:
        return ""
    lines = []
    for turn in history:
        role = "User" if turn.get("role") == "user" else "Assistant"
        content = (turn.get("content") or "").strip()
        if content:
            lines.append(f"{role}: {content}")
    if not lines:
        return ""
    return (
        "Conversation so far (for context; resolve follow-up references like "
        "'those', 'the same', 'now only the top 5' against it):\n"
        + "\n".join(lines)
        + "\n\n"
    )


# --------------------------------------------------------------------------- #
# Prompt builders
# --------------------------------------------------------------------------- #
def _catalog_text(summaries: list[dict]) -> str:
    lines = []
    for t in summaries:
        kw = ", ".join(t.get("keywords") or [])
        desc = t.get("description") or t.get("summary") or ""
        lines.append(f"- {t['name']}: {desc} [keywords: {kw}]")
    return "\n".join(lines)


_ANALYZE_SYSTEM = (
    "You are the planning component of an intelligent data-analyst agent. "
    "You are given a user question and a CATALOG of available tables (names, "
    "descriptions, keywords), not the full schema. Your job:\n"
    "1. Infer the analytical intent, entities, filters, aggregations, grouping, sorting.\n"
    "2. Select ONLY the catalog tables relevant to answering the question.\n"
    "3. Decide if the question is ambiguous and needs a clarifying question "
    "before any query is written. Mark ambiguous ONLY when the ranking metric or "
    "filter criterion itself is unclear (e.g. 'top employees': top by salary? by "
    "project count?). Do NOT mark ambiguous merely because a row count is "
    "unspecified (e.g. 'top-selling products based on total sales' is clear; the "
    "metric is total sales; a sensible default limit will be applied).\n"
    "   A request to COMPARE two different business domains (e.g. employee "
    "salaries vs product sales) is answerable at an aggregate level using separate "
    "aggregations; select the relevant tables from BOTH domains and do NOT mark "
    "it ambiguous.\n"
    "4. Judge whether the catalog plausibly contains the needed information.\n"
    "Never select tables that are not in the catalog. Respond ONLY with JSON."
)


def _analyze_user(question: str, summaries: list[dict], history: Optional[list[dict]] = None) -> str:
    return (
        f"{_history_text(history)}"
        f"Question: {question}\n\n"
        f"Catalog:\n{_catalog_text(summaries)}\n\n"
        "Return JSON with keys:\n"
        "{\n"
        '  "intent": str,\n'
        '  "entities": [str],\n'
        '  "filters": [str],\n'
        '  "aggregations": [str],\n'
        '  "group_by": [str],\n'
        '  "sort": [str],\n'
        '  "selected_tables": [str],\n'
        '  "is_ambiguous": bool,\n'
        '  "clarifying_question": str,\n'
        '  "likely_answerable": bool,\n'
        '  "notes": str\n'
        "}"
    )


def _schema_context_text(subschema: dict, components: list[list[str]]) -> str:
    reached = set(subschema.get("reached", []))
    parts = []
    for t in subschema.get("tables", []):
        cols = []
        for c in t["columns"]:
            flags = []
            if c["is_primary_key"]:
                flags.append("PK")
            if c["is_foreign_key"]:
                flags.append("FK")
            flag_s = f", {'/'.join(flags)}" if flags else ""
            null_s = ", nullable" if c["nullable"] else ""
            desc = f" - {c['description']}" if c.get("description") else ""
            cols.append(f"    {c['name']} ({c['sqlite_type']}{flag_s}{null_s}){desc}")
        parts.append(f"TABLE {t['name']}: {t.get('description','')}\n" + "\n".join(cols))

    rels = subschema.get("relationships", [])
    if rels:
        rel_lines = [
            f"  {r['join_condition']}  ({r['cardinality']}, {r['confidence']})"
            for r in rels
        ]
        parts.append("FOREIGN-KEY JOIN PATHS:\n" + "\n".join(rel_lines))
    else:
        parts.append("FOREIGN-KEY JOIN PATHS: (none among these tables)")

    # Warn about independent components among the reached tables.
    reached_components = [sorted(set(c) & reached) for c in components]
    reached_components = [c for c in reached_components if len(c) >= 1]
    if len(reached_components) > 1:
        groups = "; ".join("[" + ", ".join(c) + "]" for c in reached_components)
        parts.append(
            "INDEPENDENT TABLE GROUPS (no relationships exist between groups; "
            f"do NOT join across them): {groups}"
        )
    return "\n\n".join(parts)


_DIALECT_LABEL = {
    "sqlite": "SQLite",
    "postgresql": "PostgreSQL",
    "mysql": "MySQL",
    "trino": "Trino",
    "clickhouse": "ClickHouse",
}


def _sqlgen_system(dialect: str = "sqlite") -> str:
    label = _DIALECT_LABEL.get(dialect, "SQL")
    return (
        f"You are an expert {label} analyst. Using ONLY the provided schema context "
        f"(tables, columns and foreign-key join paths), write ONE read-only {label} "
        "SELECT query that answers the question.\n"
        "Rules:\n"
        "- Use only the listed tables and columns; never invent columns or tables.\n"
        "- Join only via the provided foreign-key join paths; never invent relationships.\n"
        "- Tables in different INDEPENDENT GROUPS are unrelated: if the question asks "
        "to compare them, use separate aggregations or subqueries (e.g. via UNION ALL "
        "or scalar subqueries), NOT a join.\n"
        "- Use clear table aliases and handle NULLs sensibly.\n"
        f"- Valid {label} syntax only. No INSERT/UPDATE/DELETE/DDL/PRAGMA.\n"
        "If the schema does NOT contain the information required, set answerable=false "
        "and explain what is missing. Respond ONLY with JSON."
    )


def _sqlgen_user(
    question: str,
    schema_text: str,
    repair: Optional[dict] = None,
    history: Optional[list[dict]] = None,
) -> str:
    base = (
        f"{_history_text(history)}"
        f"Question: {question}\n\n"
        f"Schema context:\n{schema_text}\n\n"
    )
    if repair:
        base += (
            "Your previous query failed. Fix it.\n"
            f"Previous SQL:\n{repair['sql']}\n"
            f"Error:\n{repair['error']}\n\n"
        )
    base += (
        "Return JSON with keys:\n"
        '{ "answerable": bool, "sql": str, "explanation": str, "reason": str }\n'
        "If answerable is false, leave sql empty and put the explanation in reason."
    )
    return base


_NL_SYSTEM = (
    "You are a helpful data analyst. Given the user's question, the SQL used and "
    "the query results, write a concise, friendly answer in plain text (no JSON, "
    "no markdown tables). Base every statement strictly on the result rows; never "
    "invent numbers. If there are no rows, say that clearly. Mention the key "
    "figures. Keep it to a few sentences. Write in plain prose and do NOT use em "
    "dashes; use commas, periods or parentheses instead."
)


def _nl_user(question: str, sql: str, columns: list[str], rows: list[list], truncated: bool) -> str:
    preview = rows[:50]
    return (
        f"Question: {question}\n\n"
        f"SQL used:\n{sql}\n\n"
        f"Columns: {columns}\n"
        f"Rows (up to 50 shown): {json.dumps(preview, default=str)}\n"
        f"Total rows returned: {len(rows)}{' (truncated)' if truncated else ''}\n\n"
        "Write the answer now."
    )


# --------------------------------------------------------------------------- #
# Vector-retrieval prompts (semantic selection + agentic refine loop)
# --------------------------------------------------------------------------- #
_ANALYZE_SEARCH_SYSTEM = (
    "You are the planning component of an intelligent data-analyst agent. You are "
    "given a user question (and prior conversation) but NOT the database schema. "
    "Your job:\n"
    "1. Infer the analytical intent, entities, filters, aggregations, grouping, sorting.\n"
    "2. Produce concise 'search_terms': the business nouns, metrics, attributes and "
    "synonyms used to find relevant tables/columns via semantic search.\n"
    "3. Decide if the question is ambiguous and needs a clarifying question before any "
    "query is written. Mark ambiguous ONLY when the ranking metric or filter criterion "
    "itself is unclear (e.g. 'top employees': top by salary? by project count?). Do NOT "
    "mark ambiguous merely because a row count is unspecified (a sensible default limit "
    "is applied). A request to COMPARE two business domains is answerable; not ambiguous.\n"
    "Respond ONLY with JSON."
)


def _analyze_search_user(question: str, history: Optional[list[dict]] = None) -> str:
    return (
        f"{_history_text(history)}"
        f"Question: {question}\n\n"
        "Return JSON with keys:\n"
        "{\n"
        '  "intent": str,\n'
        '  "entities": [str],\n'
        '  "filters": [str],\n'
        '  "aggregations": [str],\n'
        '  "group_by": [str],\n'
        '  "sort": [str],\n'
        '  "search_terms": str,\n'
        '  "is_ambiguous": bool,\n'
        '  "clarifying_question": str\n'
        "}"
    )


_SUFFICIENCY_SYSTEM = (
    "You are the schema-selection component of a data-analyst agent. You are given a "
    "user question and a set of CANDIDATE tables/columns retrieved by semantic search, "
    "together with their foreign-key join paths. Decide whether these candidates contain "
    "everything needed to write ONE SQL query that answers the question.\n"
    "- If sufficient: set sufficient=true and list in 'selected_tables' ONLY the tables "
    "actually needed (a subset of the shown tables).\n"
    "- If NOT sufficient: set sufficient=false and list in 'missing' the specific business "
    "concepts/attributes still needed, so they can be searched for (e.g. a linking entity, "
    "a date, a category). Still return your best-effort 'selected_tables' so far.\n"
    "Remember a join between two entities often needs a linking/junction table that may not "
    "match the question's wording. Never invent tables or columns that are not shown. "
    "Respond ONLY with JSON."
)


def _sufficiency_user(
    question: str, schema_text: str, matched_cols: list[str], candidates: list[str]
) -> str:
    return (
        f"Question: {question}\n\n"
        f"Candidate tables: {', '.join(candidates) if candidates else '(none)'}\n"
        f"Columns that semantically matched the question: "
        f"{', '.join(matched_cols) if matched_cols else '(none)'}\n\n"
        f"Candidate schema (tables, columns, foreign-key join paths):\n{schema_text}\n\n"
        "Return JSON with keys:\n"
        '{ "sufficient": bool, "selected_tables": [str], "missing": [str], "reason": str }'
    )


# --------------------------------------------------------------------------- #
# Agent
# --------------------------------------------------------------------------- #
class Agent:
    def __init__(
        self,
        graph: SchemaGraph,
        llm: BaseLLM,
        datasource: "DataSource",
        embedder: Optional[BaseEmbedder] = None,
    ):
        self.graph = graph
        self.llm = llm
        self.datasource = datasource
        self.embedder = embedder

    def answer(
        self,
        question: str,
        max_depth: int = 2,
        history: Optional[list[dict]] = None,
    ) -> dict:
        trace: dict = {"question": question}
        result = {
            "question": question,
            "status": "error",
            "answer": "",
            "sql": "",
            "columns": [],
            "rows": [],
            "truncated": False,
            "chart": None,
            "charts": [],
            "trace": trace,
        }

        # --- Step 1: analyze + select tables (vector-first, with fallback) ---
        summaries = self.graph.table_summaries()
        if not summaries:
            result["status"] = "unanswerable"
            result["answer"] = "No data has been ingested yet. Please upload CSV files first."
            return result

        selected = self._select_tables(question, summaries, history, result)
        if selected is None:
            # A short-circuit result (clarification / unanswerable / error) was
            # already written into ``result`` by the selection step.
            return result
        trace["selected_tables"] = selected

        # --- Step 2: graph traversal -> minimal schema -----------------------
        subschema = self.graph.retrieve_subschema(selected, max_depth=max_depth)
        components = self.graph.connected_components()
        trace["retrieved"] = {
            "reached": subschema["reached"],
            "relationships": subschema["relationships"],
        }
        schema_text = _schema_context_text(subschema, components)

        # --- Step 3-5: generate -> validate -> execute (with repair) ---------
        attempts = []
        repair = None
        exec_result = None
        final_sql = ""
        for attempt in range(settings.MAX_TRIALS):
            try:
                gen = self.llm.chat_json(
                    _sqlgen_system(self.datasource.dialect),
                    _sqlgen_user(question, schema_text, repair, history),
                    temperature=0.0,
                )
            except LLMError as exc:
                result["answer"] = f"SQL generation failed: {exc}"
                trace["attempts"] = attempts
                return result

            if not gen.get("answerable", True):
                result["status"] = "unanswerable"
                result["answer"] = gen.get("reason") or (
                    "The requested information is not available in the dataset."
                )
                trace["attempts"] = attempts
                return result

            raw_sql = (gen.get("sql") or "").strip()
            validation = validate_sql(raw_sql, settings.MAX_RESULT_ROWS)
            if not validation.ok:
                attempts.append({"sql": raw_sql, "error": validation.error, "stage": "validation"})
                repair = {"sql": raw_sql, "error": validation.error}
                continue

            exec_result = self.datasource.execute(
                validation.sql,
                max_rows=settings.MAX_RESULT_ROWS,
                timeout_seconds=settings.QUERY_TIMEOUT_SECONDS,
            )
            final_sql = validation.sql
            if exec_result.ok:
                attempts.append({"sql": final_sql, "error": "", "stage": "executed"})
                break
            attempts.append({"sql": final_sql, "error": exec_result.error, "stage": "execution"})
            repair = {"sql": final_sql, "error": exec_result.error}

        trace["attempts"] = attempts

        if not exec_result or not exec_result.ok:
            result["status"] = "error"
            result["sql"] = final_sql
            result["answer"] = (
                "I could not produce a working query for this question after "
                f"{len(attempts)} attempt(s). Last error: "
                f"{exec_result.error if exec_result else 'validation failed'}."
            )
            return result

        # --- Step 6: natural-language answer ---------------------------------
        result["sql"] = final_sql
        result["columns"] = exec_result.columns
        result["rows"] = exec_result.rows
        result["truncated"] = exec_result.truncated

        # Pick one or more charts for the result shape (best-effort; never raises).
        charts = recommend_charts(
            question, exec_result.columns, exec_result.rows, self.llm
        )
        result["charts"] = charts
        result["chart"] = charts[0] if charts else None

        try:
            nl = self.llm.chat(
                _NL_SYSTEM,
                _nl_user(question, final_sql, exec_result.columns, exec_result.rows, exec_result.truncated),
                temperature=0.3,
                max_tokens=500,
            )
        except LLMError as exc:
            nl = f"(Could not generate natural-language summary: {exc})"

        result["status"] = "answered"
        result["answer"] = nl
        logger.info("Answered question=%r sql=%r rows=%d", question, final_sql, exec_result.row_count)
        return result

    # ----------------------------------------------------------------------- #
    # Step 1 helpers: table selection
    # ----------------------------------------------------------------------- #
    def _select_tables(
        self, question: str, summaries: list[dict], history, result: dict
    ) -> Optional[list[str]]:
        """Pick the tables to answer ``question``.

        Returns the selected table names, or ``None`` when a short-circuit result
        (clarification / unanswerable / error) was written into ``result``.
        Uses semantic vector retrieval when an embedder + index are available,
        otherwise falls back to the summary-based selector.
        """
        if self.embedder is not None:
            selected = self._select_via_vectors(question, summaries, history, result)
            if selected is not _FALLBACK:
                return selected  # list -> proceed, None -> short-circuit
            logger.info("Vector retrieval unavailable; using summary-based selection.")
        return self._select_via_summaries(question, summaries, history, result)

    def _select_via_summaries(
        self, question: str, summaries: list[dict], history, result: dict
    ) -> Optional[list[str]]:
        """Original selector: the LLM reads every table summary and picks tables."""
        trace = result["trace"]
        try:
            analysis = self.llm.chat_json(
                _ANALYZE_SYSTEM, _analyze_user(question, summaries, history), temperature=0.1
            )
        except LLMError as exc:
            result["answer"] = f"Planning step failed: {exc}"
            return None
        trace["analysis"] = analysis

        if analysis.get("is_ambiguous"):
            result["status"] = "needs_clarification"
            result["answer"] = analysis.get("clarifying_question") or (
                "Your question is ambiguous. Could you clarify what you mean?"
            )
            result["clarification"] = result["answer"]
            return None

        valid_names = {s["name"] for s in summaries}
        selected = [t for t in analysis.get("selected_tables", []) if t in valid_names]
        if not selected or not analysis.get("likely_answerable", True):
            result["status"] = "unanswerable"
            result["answer"] = (
                analysis.get("notes")
                or "The available datasets do not appear to contain the information "
                "needed to answer this question."
            )
            return None
        return selected

    @staticmethod
    def _rollup(hits: dict, valid_names: set[str]) -> set[str]:
        """Collapse vector hits (tables + column hits) to a set of table names."""
        out: set[str] = set()
        for t in hits.get("tables", []):
            if t.get("name") in valid_names:
                out.add(t["name"])
        for c in hits.get("columns", []):
            if c.get("table") in valid_names:
                out.add(c["table"])
        return out

    def _select_via_vectors(
        self, question: str, summaries: list[dict], history, result: dict
    ):
        """Loop 1: find the tables needed to answer ``question``.

        Vector-search the graph once, then keep checking "is this enough?". If
        not, widen by one foreign-key hop and check again (no new search), up to
        ``settings.MAX_TRIALS`` checks.

        Returns the selected table names, ``None`` (a short-circuit was written
        into ``result``), or the ``_FALLBACK`` sentinel to use summary selection.
        """
        trace = result["trace"]
        valid_names = {s["name"] for s in summaries}

        # 1. Turn the question into search terms. The LLM hasn't seen the schema.
        try:
            analysis = self.llm.chat_json(
                _ANALYZE_SEARCH_SYSTEM, _analyze_search_user(question, history), temperature=0.1
            )
        except LLMError as exc:
            result["answer"] = f"Planning step failed: {exc}"
            return None
        trace["analysis"] = analysis

        if analysis.get("is_ambiguous"):
            result["status"] = "needs_clarification"
            result["answer"] = analysis.get("clarifying_question") or (
                "Your question is ambiguous. Could you clarify what you mean?"
            )
            result["clarification"] = result["answer"]
            return None

        terms = analysis.get("search_terms") or ""
        if isinstance(terms, list):
            terms = " ".join(str(s) for s in terms)
        query_text = f"{question} {terms}".strip()

        # 2. Vector-search the graph once for the most relevant tables/columns.
        try:
            qvec = self.embedder.embed_one(query_text)
        except Exception as exc:  # pragma: no cover - runtime dependent
            logger.warning("Query embedding failed (%s); falling back.", exc)
            return _FALLBACK
        hits = self.graph.vector_search(qvec, settings.VECTOR_TOP_K)
        if not hits["tables"] and not hits["columns"]:
            return _FALLBACK  # no index / no embeddings -> summary fallback

        candidates = self._rollup(hits, valid_names)
        matched_cols = [f"{c['table']}.{c['name']}" for c in hits["columns"]]
        components = self.graph.connected_components()

        # 3. Check sufficiency; if short, widen one FK hop and retry. No new search.
        suff: dict = {}
        sufficiency_log: list[dict] = []
        for trial in range(settings.MAX_TRIALS):
            subschema = self.graph.retrieve_subschema(sorted(candidates), max_depth=1)
            schema_text = _schema_context_text(subschema, components)
            try:
                suff = self.llm.chat_json(
                    _SUFFICIENCY_SYSTEM,
                    _sufficiency_user(question, schema_text, matched_cols, sorted(candidates)),
                    temperature=0.0,
                )
            except LLMError as exc:
                result["answer"] = f"Selection step failed: {exc}"
                return None
            sufficiency_log.append(suff)

            if suff.get("sufficient") or trial == settings.MAX_TRIALS - 1:
                break

            # Not enough yet: widen by one foreign-key hop (graph traversal only).
            neighbors = self.graph.fk_neighbors(sorted(candidates))
            candidates.update(n for n in neighbors if n in valid_names)

        trace["sufficiency"] = sufficiency_log
        trace["refine_rounds"] = max(0, len(sufficiency_log) - 1)

        # 4. Finalize: prefer the LLM's picks, else everything we gathered.
        selected = [t for t in (suff.get("selected_tables") or []) if t in valid_names]
        if not selected:
            selected = sorted(candidates)
        if not selected:
            result["status"] = "unanswerable"
            result["answer"] = suff.get("reason") or (
                "The available datasets do not appear to contain the information "
                "needed to answer this question."
            )
            return None
        return selected
