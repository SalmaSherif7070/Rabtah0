"""Evidence-based foreign-key detection.

A shared or similar column name is *not* sufficient to declare a relationship.
We corroborate each candidate with:

  * type compatibility (child vs. parent primary key),
  * value overlap (fraction of distinct non-null child values that appear in the
    parent's primary-key value set),
  * parent-key uniqueness (the referenced column must be a real key),
  * naming evidence (exact name match is a strong disambiguator).

Candidates are classified as ``strong`` or ``ambiguous``. Ambiguous candidates
are kept but flagged (``confidence="ambiguous"``) so a human can confirm them,
and they are never silently used as if certain.
"""
from __future__ import annotations

import pandas as pd

from ..config import settings
from .schema_models import Relationship, TableSchema


def _canonical_value_set(series: pd.Series, sqlite_type: str) -> set:
    """Return a set of canonicalised non-null values for overlap comparison."""
    non_null = series.dropna()
    if sqlite_type in ("INTEGER", "REAL"):
        nums = pd.to_numeric(non_null, errors="coerce").dropna()
        if sqlite_type == "INTEGER":
            return set(int(v) for v in nums)
        return set(float(v) for v in nums)
    return set(str(v).strip() for v in non_null)


def _type_compatible(a: str, b: str) -> bool:
    numeric = {"INTEGER", "REAL"}
    if a in numeric and b in numeric:
        return True
    return a == b


def _name_exact_match(child_col: str, parent_pk: str) -> bool:
    return child_col.lower() == parent_pk.lower()


def _name_plausible(child_col: str, parent_table: str, parent_pk: str) -> bool:
    """Weak naming evidence that a column could be a foreign key."""
    c = child_col.lower()
    if c == parent_pk.lower():
        return True
    if not c.endswith("_id"):
        return False
    singular = parent_table[:-1] if parent_table.endswith("s") else parent_table
    # e.g. 'department_id' plausibly references the 'departments' table
    return singular.lower() in c or parent_table.lower() in c


def detect_relationships(
    schemas: dict[str, tuple[TableSchema, pd.DataFrame]],
) -> list[Relationship]:
    """Detect foreign-key relationships across all tables.

    Mutates column ``is_foreign_key`` flags on the passed schemas and returns
    the list of discovered relationships.
    """
    # Parent candidates: every table's primary key column.
    parents: list[tuple[str, str, str]] = []  # (table, pk_col, pk_type)
    for name, (schema, _) in schemas.items():
        if schema.primary_key:
            pk_col = schema.column(schema.primary_key)
            parents.append((name, schema.primary_key, pk_col.sqlite_type))

    relationships: list[Relationship] = []

    for child_name, (child_schema, child_df) in schemas.items():
        for col in child_schema.columns:
            # The table's own primary key is never a foreign key to another table.
            if col.is_primary_key:
                continue
            if col.distinct_count == 0:
                continue

            child_values = _canonical_value_set(child_df[col.name], col.sqlite_type)
            if not child_values:
                continue

            # Naming convention gate: a foreign key column almost always ends in
            # ``_id`` or matches the parent key name exactly. This prevents
            # coincidental value overlap (e.g. a 'quantity' of 1..5 falling inside
            # a customer_id range) from being mistaken for a relationship.
            col_is_idlike = col.name.lower().endswith("_id")

            candidates: list[tuple[float, bool, bool, tuple]] = []
            for parent_name, parent_pk, parent_type in parents:
                # Allow self / circular references across tables, but a column
                # cannot reference its own table's own PK via itself.
                if parent_name == child_name and parent_pk == col.name:
                    continue
                if not _type_compatible(col.sqlite_type, parent_type):
                    continue

                exact = _name_exact_match(col.name, parent_pk)
                if not (exact or col_is_idlike):
                    continue

                parent_schema, parent_df = schemas[parent_name]
                parent_values = _canonical_value_set(parent_df[parent_pk], parent_type)
                if not parent_values:
                    continue

                overlap = len(child_values & parent_values) / len(child_values)
                if overlap < settings.FK_OVERLAP_AMBIGUOUS:
                    continue

                plausible = _name_plausible(col.name, parent_name, parent_pk)
                candidates.append(
                    (overlap, exact, plausible, len(parent_values),
                     (parent_name, parent_pk, parent_type))
                )

            chosen = _pick_candidate(candidates)
            if chosen is None:
                continue

            overlap, exact, plausible, _psize, (parent_name, parent_pk, _ptype), confidence = chosen

            # Cardinality: unique child column -> one-to-one, else many-to-one.
            cardinality = "one-to-one" if col.unique else "many-to-one"

            rel = Relationship(
                source_table=child_name,
                source_column=col.name,
                target_table=parent_name,
                target_column=parent_pk,
                cardinality=cardinality,
                overlap=overlap,
                confidence=confidence,
            )
            relationships.append(rel)
            col.is_foreign_key = True

    return relationships


def _pick_candidate(candidates):
    """Choose the best parent candidate for a child column, or None.

    Candidate tuple: (overlap, exact, plausible, parent_size, parent_tuple).
    Returns (overlap, exact, plausible, parent_size, parent_tuple, confidence) or None.
    """
    if not candidates:
        return None

    # When several candidates are otherwise tied, prefer the higher overlap and
    # then the MOST SPECIFIC parent (smallest key domain). This disambiguates
    # sequential-id collisions (e.g. a ``manager_id`` whose small value set is
    # fully contained by several unrelated tables' id ranges) toward the tightest
    # fitting table rather than an arbitrary alphabetical winner.
    def rank(c):
        return (c[0], -c[3])

    # Prefer an exact name match that also has strong overlap - unambiguous.
    exact_strong = [
        c for c in candidates
        if c[1] and c[0] >= settings.FK_OVERLAP_STRONG
    ]
    if len(exact_strong) == 1:
        c = exact_strong[0]
        return (*c, "strong")
    if len(exact_strong) > 1:
        # Multiple exact-name strong matches (unusual) -> ambiguous.
        best = max(exact_strong, key=rank)
        return (*best, "ambiguous")

    # No exact match. Consider strong-overlap candidates.
    strong = [c for c in candidates if c[0] >= settings.FK_OVERLAP_STRONG]
    if len(strong) == 1:
        c = strong[0]
        # Single strong-overlap candidate: accept, but require at least weak
        # naming plausibility to be called "strong"; otherwise flag it.
        confidence = "strong" if c[2] else "ambiguous"
        return (*c, confidence)
    if len(strong) > 1:
        # Several tables could be the parent -> genuinely ambiguous.
        best = max(strong, key=rank)
        return (*best, "ambiguous")

    # Only medium-overlap candidates remain -> ambiguous at best.
    best = max(candidates, key=rank)
    # Require some naming plausibility to even surface it.
    if not best[2]:
        return None
    return (*best, "ambiguous")
