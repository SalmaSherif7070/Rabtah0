"""Backward-compatible facade over the pluggable LLM providers.

The concrete backends and the factory now live in :mod:`llm_provider`. This
module re-exports them and keeps ``LLMClient`` as an alias for the Groq backend
so older imports continue to work. Prefer :func:`make_llm` for new code - it
honours ``settings.LLM_PROVIDER`` and can return either the Groq or the
self-hosted HTTP client.
"""
from __future__ import annotations

from .llm_provider import BaseLLM, GroqLLM, HttpLLM, LLMError, make_llm

# Legacy name: existing code constructed `LLMClient()` directly (Groq only).
LLMClient = GroqLLM

__all__ = ["BaseLLM", "GroqLLM", "HttpLLM", "LLMError", "make_llm", "LLMClient"]
