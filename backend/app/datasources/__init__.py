"""Pluggable datasource connectors.

Each connector introspects a backend into the shared :class:`DatabaseSchema`
dataclasses and executes read-only SQL into :class:`ExecutionResult`, so the
rest of the pipeline (schema graph, agent) is datasource-agnostic.
"""
from .base import DataSource, IntrospectResult  # noqa: F401
from .factory import make_datasource  # noqa: F401
