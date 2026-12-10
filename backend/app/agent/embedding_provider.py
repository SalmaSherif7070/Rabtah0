"""Pluggable embedding backends for semantic schema retrieval.

Mirrors :mod:`llm_provider`: a common :class:`BaseEmbedder` interface so the
rest of the agent never cares where vectors come from. The default ``"local"``
provider uses sentence-transformers, which runs fully offline (no API key, no
network) and therefore suits on-prem deployments.

The heavy dependency (``sentence_transformers`` -> torch) is imported lazily and
the model is loaded once per process. :func:`make_embedder` returns ``None``
(rather than raising) whenever embeddings are disabled or unavailable, so
callers can fall back to summary-based table selection.
"""
from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from typing import Optional

from ..config import settings

logger = logging.getLogger("embeddings")


class EmbeddingError(RuntimeError):
    pass


class BaseEmbedder(ABC):
    """Common interface every embedding provider implements."""

    model: str
    dim: int

    @abstractmethod
    def embed(self, texts: list[str]) -> list[list[float]]:
        """Embed a batch of texts into unit-normalized float vectors."""

    def embed_one(self, text: str) -> list[float]:
        return self.embed([text])[0]


# --------------------------------------------------------------------------- #
# Local sentence-transformers backend
# --------------------------------------------------------------------------- #
# Cache loaded models by name so repeated ingests/queries reuse one instance
# (loading the model is the expensive part; encoding is cheap).
_MODEL_CACHE: dict[str, object] = {}


class LocalEmbedder(BaseEmbedder):
    """sentence-transformers backend (offline)."""

    def __init__(self, model: Optional[str] = None, dim: Optional[int] = None):
        self.model = (model or settings.EMBEDDING_MODEL).strip()
        self._st = _load_model(self.model)
        # Trust the model's own dimension; fall back to the configured value.
        try:
            self.dim = int(self._st.get_sentence_embedding_dimension())
        except Exception:  # pragma: no cover - defensive
            self.dim = int(dim or settings.EMBEDDING_DIM)

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        try:
            vecs = self._st.encode(
                list(texts),
                normalize_embeddings=True,
                convert_to_numpy=True,
                show_progress_bar=False,
            )
        except Exception as exc:  # pragma: no cover - runtime dependent
            raise EmbeddingError(f"Local embedding failed: {exc}") from exc
        return [v.tolist() for v in vecs]


def _load_model(name: str):
    cached = _MODEL_CACHE.get(name)
    if cached is not None:
        return cached
    try:
        from sentence_transformers import SentenceTransformer
    except Exception as exc:  # pragma: no cover - optional dep
        raise EmbeddingError(
            "sentence-transformers is not installed. Install it or set "
            "EMBEDDING_PROVIDER=none to disable vector retrieval."
        ) from exc
    model = SentenceTransformer(name)
    _MODEL_CACHE[name] = model
    return model


# --------------------------------------------------------------------------- #
# Factory
# --------------------------------------------------------------------------- #
def make_embedder(provider: Optional[str] = None) -> Optional[BaseEmbedder]:
    """Build the configured embedder, or ``None`` when unavailable/disabled.

    Never raises: a missing optional dependency or an unknown provider is logged
    and treated as "no embeddings", letting the agent fall back gracefully.
    """
    name = (provider or settings.EMBEDDING_PROVIDER).strip().lower()
    if not settings.has_embeddings():
        return None
    if name == "local":
        try:
            return LocalEmbedder()
        except EmbeddingError as exc:
            logger.warning("Embeddings unavailable (%s). Falling back to summary selection.", exc)
            return None
    logger.warning("Unknown EMBEDDING_PROVIDER %r. Vector retrieval disabled.", name)
    return None
