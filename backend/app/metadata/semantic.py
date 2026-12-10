"""Semantic metadata generation for tables and columns.

Two tiers:
  * **Deterministic** - always available, derived from names/types/keys/stats.
  * **LLM (Groq)** - richer natural-language descriptions, used when an API key
    is configured. Results are cached to disk keyed by a schema *signature*, so
    we never spend tokens regenerating unchanged metadata.

The agent uses this metadata (table descriptions + keywords) to locate relevant
tables even when the user's wording differs from the actual column names.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Optional

from ..agent.llm_provider import BaseLLM, LLMError
from ..ingestion.schema_models import DatabaseSchema, TableSchema

_STOPWORDS = {"id", "the", "a", "of", "and", "to", "date"}


# --------------------------------------------------------------------------- #
# Deterministic metadata
# --------------------------------------------------------------------------- #
def _humanize(name: str) -> str:
    return re.sub(r"[_\s]+", " ", name).strip()


def _keywords_for_table(table: TableSchema) -> list[str]:
    words: set[str] = set()
    for token in re.split(r"[_\s]+", table.name):
        if token and token.lower() not in _STOPWORDS:
            words.add(token.lower())
    for col in table.columns:
        for token in re.split(r"[_\s]+", col.name):
            t = token.lower()
            if t and t not in _STOPWORDS and not t.isdigit():
                words.add(t)
    return sorted(words)


def _synonyms_for_name(name: str) -> list[str]:
    """Cheap deterministic aliases: the humanized phrase plus its tokens."""
    humanized = _humanize(name).lower()
    tokens = [t for t in re.split(r"[_\s]+", name.lower()) if t and t not in _STOPWORDS]
    out = []
    for cand in [humanized, *tokens]:
        if cand and cand not in out:
            out.append(cand)
    return out


def _deterministic_table(table: TableSchema) -> None:
    pk = table.primary_key or "none"
    fks = [c.name for c in table.columns if c.is_foreign_key]
    fk_part = f" Foreign keys: {', '.join(fks)}." if fks else ""
    table.description = (
        f"The '{table.name}' table contains {table.row_count} records. "
        f"Primary key: {pk}.{fk_part} "
        f"Columns: {', '.join(table.column_names)}."
    )
    table.summary = f"{_humanize(table.name)} data ({table.row_count} rows)."
    table.keywords = _keywords_for_table(table)
    table.synonyms = _synonyms_for_name(table.name)
    for col in table.columns:
        role = []
        if col.is_primary_key:
            role.append("primary key")
        if col.is_foreign_key:
            role.append("foreign key")
        role_part = f" ({', '.join(role)})" if role else ""
        col.description = (
            f"'{col.name}'{role_part}: {col.sqlite_type} column in {table.name}"
            f"{' (nullable)' if col.nullable else ''}."
        )
        col.semantic_meaning = _humanize(col.name)
        col.synonyms = _synonyms_for_name(col.name)


# --------------------------------------------------------------------------- #
# Signature / cache
# --------------------------------------------------------------------------- #
def _table_signature(table: TableSchema) -> str:
    parts = [table.name]
    for c in table.columns:
        parts.append(f"{c.name}:{c.sqlite_type}:{int(c.is_primary_key)}:{int(c.is_foreign_key)}")
    raw = "|".join(parts)
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def _load_cache(path: Path) -> dict:
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return {}
    return {}


def _save_cache(path: Path, cache: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cache, indent=2), encoding="utf-8")


# --------------------------------------------------------------------------- #
# LLM metadata
# --------------------------------------------------------------------------- #
_SYSTEM = (
    "You are a meticulous data documentation expert. Given one database table's "
    "structure, produce concise, accurate semantic metadata. Never invent columns "
    "or meanings that are not supported by the provided names, types and samples. "
    "Respond ONLY with a JSON object."
)


def _llm_prompt(table: TableSchema, related: list[str]) -> str:
    cols = []
    for c in table.columns:
        flags = []
        if c.is_primary_key:
            flags.append("PK")
        if c.is_foreign_key:
            flags.append("FK")
        samples = ", ".join(str(v) for v in c.sample_values[:3])
        cols.append(
            f"- {c.name} ({c.sqlite_type}{'/' + ','.join(flags) if flags else ''}"
            f"{', nullable' if c.nullable else ''}) e.g. [{samples}]"
        )
    rel_part = f"\nRelated tables via foreign keys: {', '.join(related)}." if related else ""
    return (
        f"Table name: {table.name}\n"
        f"Row count: {table.row_count}\n"
        f"Columns:\n" + "\n".join(cols) + rel_part + "\n\n"
        "Return JSON with exactly these keys:\n"
        '{\n'
        '  "description": "1-2 sentence description of the table\'s purpose",\n'
        '  "summary": "a short (<=10 word) semantic summary",\n'
        '  "keywords": ["business", "terms", "a", "user", "might", "use"],\n'
        '  "synonyms": ["alternative names a user might call this table/entity"],\n'
        '  "columns": {"column_name": "one-sentence meaning", ...},\n'
        '  "column_synonyms": {"column_name": ["business aliases for this column"], ...}\n'
        "}"
    )


def generate_metadata(
    schema: DatabaseSchema,
    *,
    llm: Optional[BaseLLM] = None,
    cache_path: Optional[str | Path] = None,
    use_llm: bool = True,
) -> dict:
    """Populate semantic metadata on ``schema`` (in place).

    Returns a small report describing how each table's metadata was produced.
    """
    cache_path = Path(cache_path) if cache_path else None
    cache = _load_cache(cache_path) if cache_path else {}
    report: dict[str, str] = {}

    # Precompute related tables per table (for LLM context).
    related_map: dict[str, set[str]] = {name: set() for name in schema.tables}
    for r in schema.active_relationships():
        related_map.setdefault(r.source_table, set()).add(r.target_table)
        related_map.setdefault(r.target_table, set()).add(r.source_table)

    for name, table in schema.tables.items():
        # Always lay down deterministic metadata as a baseline / fallback.
        _deterministic_table(table)

        sig = _table_signature(table)
        cached = cache.get(name)
        if cached and cached.get("signature") == sig:
            _apply_llm_result(table, cached)
            report[name] = "cache"
            continue

        if use_llm and llm is not None:
            try:
                result = llm.chat_json(
                    _SYSTEM,
                    _llm_prompt(table, sorted(related_map.get(name, set()))),
                    temperature=0.2,
                    max_tokens=900,
                )
                _apply_llm_result(table, result)
                cache[name] = {"signature": sig, **_extract_cacheable(result)}
                report[name] = "llm"
                continue
            except LLMError:
                report[name] = "deterministic (llm failed)"
                continue

        report[name] = "deterministic"

    if cache_path:
        _save_cache(cache_path, cache)
    return report


def _extract_cacheable(result: dict) -> dict:
    return {
        "description": result.get("description", ""),
        "summary": result.get("summary", ""),
        "keywords": result.get("keywords", []),
        "synonyms": result.get("synonyms", []),
        "columns": result.get("columns", {}),
        "column_synonyms": result.get("column_synonyms", {}),
    }


def _merge_synonyms(base: list, extra) -> list:
    """Union of deterministic + LLM synonyms, lowercased, order-preserving."""
    out = list(base)
    if isinstance(extra, list):
        for s in extra:
            val = str(s).strip().lower()
            if val and val not in out:
                out.append(val)
    return out


def _apply_llm_result(table: TableSchema, result: dict) -> None:
    if result.get("description"):
        table.description = str(result["description"]).strip()
    if result.get("summary"):
        table.summary = str(result["summary"]).strip()
    if isinstance(result.get("keywords"), list) and result["keywords"]:
        table.keywords = [str(k).lower() for k in result["keywords"]]
    table.synonyms = _merge_synonyms(table.synonyms, result.get("synonyms"))
    col_desc = result.get("columns") or {}
    col_syn = result.get("column_synonyms") or {}
    for col in table.columns:
        if isinstance(col_desc, dict) and col_desc.get(col.name):
            col.description = str(col_desc[col.name]).strip()
            col.semantic_meaning = str(col_desc[col.name]).strip()
        if isinstance(col_syn, dict):
            col.synonyms = _merge_synonyms(col.synonyms, col_syn.get(col.name))
