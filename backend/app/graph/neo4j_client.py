"""Thin wrapper around the official Neo4j driver.

A single module-level driver is reused across requests (the driver is a
thread-safe connection pool). Call :func:`get_driver` to obtain it and
:func:`close_driver` on application shutdown.
"""
from __future__ import annotations

from neo4j import Driver, GraphDatabase

from ..config import settings

_driver: Driver | None = None


def get_driver() -> Driver:
    global _driver
    if _driver is None:
        _driver = GraphDatabase.driver(
            settings.NEO4J_URI,
            auth=(settings.NEO4J_USER, settings.NEO4J_PASSWORD),
        )
    return _driver


def close_driver() -> None:
    global _driver
    if _driver is not None:
        _driver.close()
        _driver = None


def verify_connectivity() -> bool:
    """Return True if the Neo4j server is reachable and authenticated."""
    try:
        get_driver().verify_connectivity()
        return True
    except Exception:
        return False
