"""Tests for the embedding provider factory and local embedder.

The real model path is skipped when sentence-transformers / the model are not
available, so CI without the optional dependency still passes.
"""
from __future__ import annotations

import pytest

from backend.app.agent.embedding_provider import make_embedder
from backend.app.config import settings


def test_make_embedder_respects_disabled(monkeypatch):
    monkeypatch.setattr(settings, "EMBEDDING_PROVIDER", "none")
    assert make_embedder() is None


def test_make_embedder_unknown_provider_returns_none(monkeypatch):
    monkeypatch.setattr(settings, "EMBEDDING_PROVIDER", "nope")
    assert make_embedder() is None


def test_local_embedder_shapes():
    emb = make_embedder("local")
    if emb is None:
        pytest.skip("sentence-transformers / model unavailable")
    vecs = emb.embed(["total sales by product", "employee salaries"])
    assert len(vecs) == 2
    assert all(len(v) == emb.dim for v in vecs)
    # Deterministic for identical input.
    assert emb.embed_one("hello world") == emb.embed_one("hello world")
