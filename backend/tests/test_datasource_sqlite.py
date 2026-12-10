"""DataSource abstraction tests that need neither Neo4j nor Groq."""
from __future__ import annotations

import sqlite3

import pytest

from backend.app.datasources import make_datasource
from backend.app.datasources.base import normalize_type
from backend.app.datasources.factory import SUPPORTED_KINDS


@pytest.fixture()
def external_db(tmp_path):
    path = tmp_path / "external.db"
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE teams (
            team_id INTEGER PRIMARY KEY,
            name TEXT NOT NULL
        );
        CREATE TABLE players (
            player_id INTEGER PRIMARY KEY,
            name TEXT,
            team_id INTEGER,
            FOREIGN KEY (team_id) REFERENCES teams(team_id)
        );
        INSERT INTO teams VALUES (1, 'Red'), (2, 'Blue');
        INSERT INTO players VALUES (1, 'Ann', 1), (2, 'Ben', 1), (3, 'Cy', 2);
        """
    )
    conn.commit()
    conn.close()
    return path


def test_factory_builds_known_kinds():
    for kind in SUPPORTED_KINDS:
        # Build with empty config; must not raise just from construction.
        ds = make_datasource(kind, {})
        assert ds.dialect


def test_factory_rejects_unknown():
    with pytest.raises(ValueError):
        make_datasource("oracle", {})


def test_normalize_type_buckets():
    assert normalize_type("integer") == "INTEGER"
    assert normalize_type("bigserial") == "INTEGER"
    assert normalize_type("double precision") == "REAL"
    assert normalize_type("varchar(255)") == "TEXT"
    assert normalize_type("boolean") == "INTEGER"


def test_sqlite_source_introspect(external_db):
    ds = make_datasource("sqlite", {"path": str(external_db)})
    result = ds.introspect()
    schema = result.schema

    assert set(schema.tables) == {"teams", "players"}
    assert schema.tables["teams"].primary_key == "team_id"

    # Declared FK players.team_id -> teams.team_id discovered.
    rels = [(r.source_table, r.source_column, r.target_table, r.target_column) for r in schema.relationships]
    assert ("players", "team_id", "teams", "team_id") in rels

    # team_id on players flagged as FK.
    players = schema.tables["players"]
    assert players.column("team_id").is_foreign_key is True
    assert result.report["valid"] is True


def test_sqlite_source_execute(external_db):
    ds = make_datasource("sqlite", {"path": str(external_db)})
    res = ds.execute("SELECT name FROM players ORDER BY name LIMIT 10", max_rows=100, timeout_seconds=5)
    assert res.ok
    assert res.columns == ["name"]
    assert [r[0] for r in res.rows] == ["Ann", "Ben", "Cy"]


def test_sqlite_source_execute_truncation(external_db):
    ds = make_datasource("sqlite", {"path": str(external_db)})
    res = ds.execute("SELECT * FROM players", max_rows=2, timeout_seconds=5)
    assert res.ok
    assert res.row_count == 2
    assert res.truncated is True
