"""Shared pytest fixtures."""
from __future__ import annotations

import hashlib
import math
import re

import pytest

from backend.app.config import settings
from backend.app.data.generate_data import generate_all
from backend.app.graph.neo4j_client import verify_connectivity
from backend.app.ingestion.relationship_detector import detect_relationships
from backend.app.ingestion.schema_inspector import inspect_csv_dir


class HashEmbedder:
    """Deterministic, dependency-free stand-in for a real embedder.

    Bags tokens into fixed-dimension buckets via a stable hash, then L2-normalizes
    so cosine similarity reflects token overlap. Good enough to exercise the
    vector-index plumbing and the agent's selection logic without downloading a
    sentence-transformers model.
    """

    model = "stub-hash"

    def __init__(self, dim: int | None = None):
        self.dim = int(dim or settings.EMBEDDING_DIM)

    def embed(self, texts: list[str]) -> list[list[float]]:
        out = []
        for text in texts:
            vec = [0.0] * self.dim
            for tok in re.split(r"[^a-z0-9]+", (text or "").lower()):
                if not tok:
                    continue
                bucket = int(hashlib.md5(tok.encode()).hexdigest(), 16) % self.dim
                vec[bucket] += 1.0
            norm = math.sqrt(sum(v * v for v in vec)) or 1.0
            out.append([v / norm for v in vec])
        return out

    def embed_one(self, text: str) -> list[float]:
        return self.embed([text])[0]


@pytest.fixture(scope="session")
def csv_dir(tmp_path_factory) -> str:
    d = tmp_path_factory.mktemp("data_csv")
    generate_all(d)
    return str(d)


@pytest.fixture(scope="session")
def inspected(csv_dir):
    return inspect_csv_dir(csv_dir)


@pytest.fixture(scope="session")
def relationships(inspected):
    return detect_relationships(inspected)


@pytest.fixture(scope="session")
def neo4j_available() -> bool:
    return verify_connectivity()


@pytest.fixture(scope="session")
def llm_available() -> bool:
    return settings.has_llm()


requires_neo4j = pytest.mark.skipif(
    not verify_connectivity(), reason="Neo4j not reachable (start docker compose)"
)
requires_llm = pytest.mark.skipif(
    not settings.has_llm(), reason="GROQ_API_KEY not set"
)
