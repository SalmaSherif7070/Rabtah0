"""Inspect CSV files to infer per-table schema (types, PKs, column stats).

Type inference maps pandas/numpy dtypes onto SQLite's storage classes
(INTEGER / REAL / TEXT). Primary keys are detected deterministically from
uniqueness + non-nullability + naming conventions.
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from .schema_models import ColumnSchema, TableSchema


def load_csv(path: str | Path) -> pd.DataFrame:
    """Read a CSV, keeping empty strings as NaN so NULLs are detected."""
    return pd.read_csv(path, keep_default_na=True, na_values=[""], skipinitialspace=True)


def _infer_sqlite_type(series: pd.Series) -> str:
    """Infer a SQLite storage class from the non-null values of a column."""
    non_null = series.dropna()
    if non_null.empty:
        return "TEXT"

    # Try integer: all values are whole numbers.
    try:
        as_num = pd.to_numeric(non_null)
    except (ValueError, TypeError):
        return "TEXT"

    # INTEGER only if every non-null value is a whole number. This is robust to
    # NULLs forcing an int column into a float dtype (e.g. salary -> 55936.0),
    # while genuine decimals (prices like 12.50) correctly fall through to REAL.
    if (as_num == as_num.round()).all():
        return "INTEGER"
    return "REAL"


def _choose_primary_key(df: pd.DataFrame, table_name: str, columns: list[ColumnSchema]) -> str | None:
    """Pick the most likely primary key column.

    Preference order among columns that are unique and non-null:
      1. column named exactly ``<table_singular>_id`` or ``<table>_id``
      2. a column named ``id``
      3. the first unique, non-null column whose name ends with ``_id``
      4. the first unique, non-null column
    """
    unique_nonnull = [c.name for c in columns if c.unique and c.null_count == 0]
    if not unique_nonnull:
        return None

    singular = table_name[:-1] if table_name.endswith("s") else table_name
    preferred_names = {f"{singular}_id", f"{table_name}_id"}

    for name in unique_nonnull:
        if name.lower() in preferred_names:
            return name
    for name in unique_nonnull:
        if name.lower() == "id":
            return name
    for name in unique_nonnull:
        if name.lower().endswith("_id"):
            return name
    return unique_nonnull[0]


def inspect_dataframe(table_name: str, df: pd.DataFrame) -> TableSchema:
    """Build a :class:`TableSchema` from a dataframe."""
    columns: list[ColumnSchema] = []
    total = len(df)
    for col in df.columns:
        series = df[col]
        null_count = int(series.isna().sum())
        distinct_count = int(series.dropna().nunique())
        is_unique = distinct_count == (total - null_count) and (total - null_count) > 0
        sample = [
            (None if pd.isna(v) else _coerce_sample(v))
            for v in series.dropna().unique()[:5]
        ]
        columns.append(
            ColumnSchema(
                name=str(col),
                sqlite_type=_infer_sqlite_type(series),
                nullable=null_count > 0,
                distinct_count=distinct_count,
                null_count=null_count,
                total_count=total,
                unique=is_unique,
                sample_values=sample,
            )
        )

    pk = _choose_primary_key(df, table_name, columns)
    if pk:
        for c in columns:
            if c.name == pk:
                c.is_primary_key = True

    return TableSchema(
        name=table_name,
        columns=columns,
        primary_key=pk,
        row_count=total,
    )


def _coerce_sample(value):
    """Make a sample value JSON-serializable."""
    try:
        import numpy as np

        if isinstance(value, (np.integer,)):
            return int(value)
        if isinstance(value, (np.floating,)):
            return float(value)
    except ImportError:  # pragma: no cover
        pass
    return value


def inspect_csv_dir(csv_dir: str | Path) -> dict[str, tuple[TableSchema, pd.DataFrame]]:
    """Inspect every ``*.csv`` file in a directory.

    Returns a mapping of table name -> (schema, dataframe).
    """
    csv_dir = Path(csv_dir)
    result: dict[str, tuple[TableSchema, pd.DataFrame]] = {}
    for path in sorted(csv_dir.glob("*.csv")):
        table_name = path.stem
        df = load_csv(path)
        schema = inspect_dataframe(table_name, df)
        result[table_name] = (schema, df)
    return result
