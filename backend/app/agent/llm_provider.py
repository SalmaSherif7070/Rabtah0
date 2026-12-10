"""Pluggable LLM backends selected by a factory.

Two providers implement a common :class:`BaseLLM` interface so the rest of the
agent never cares where completions come from:

  * ``"groq"`` – Groq cloud API via the official SDK.
  * ``"http"`` – a self-hosted HTTP endpoint exposing ``POST {API_URL}/ask``
    (e.g. a local Qwen server). This mirrors the simple request/response shape
    used by the top-level ``main.py`` smoke-test script.

Which one is built is driven by ``settings.LLM_PROVIDER``; call
:func:`make_llm` to get the configured client. API keys are read from settings
and never logged or returned to the frontend.
"""
from __future__ import annotations

import json
from abc import ABC, abstractmethod
from typing import Optional

from ..config import settings


class LLMError(RuntimeError):
    pass


def _parse_json(raw: str) -> dict:
    """Parse a JSON object, salvaging the outermost ``{...}`` if needed."""
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        start, end = raw.find("{"), raw.rfind("}")
        if start != -1 and end != -1 and end > start:
            try:
                return json.loads(raw[start : end + 1])
            except json.JSONDecodeError:
                pass
        raise LLMError(f"Expected JSON from model, got: {raw[:200]}") from exc


class BaseLLM(ABC):
    """Common interface every provider implements."""

    model: str

    @abstractmethod
    def chat(
        self,
        system: str,
        user: str,
        *,
        temperature: float = 0.1,
        max_tokens: int = 1024,
        json_mode: bool = False,
    ) -> str:
        """Single-turn chat completion. Returns the raw assistant text."""

    def chat_json(
        self,
        system: str,
        user: str,
        *,
        temperature: float = 0.1,
        max_tokens: int = 1024,
    ) -> dict:
        """Chat completion constrained to a JSON object, parsed to a dict."""
        raw = self.chat(
            system,
            user,
            temperature=temperature,
            max_tokens=max_tokens,
            json_mode=True,
        )
        return _parse_json(raw)

    def choose_tool(
        self,
        system: str,
        user: str,
        tools: list[dict],
        *,
        temperature: float = 0.0,
        max_tokens: int = 400,
    ) -> Optional[dict]:
        """Agentic tool selection: pick exactly one of ``tools`` and fill its args.

        ``tools`` are OpenAI/Groq-style function schemas. Returns
        ``{"tool": <name>, "arguments": {...}}`` for the chosen tool, or ``None``
        if the model declined / returned something unusable.

        This default implementation *emulates* tool calling over
        :meth:`chat_json`, so every provider works even without native support.
        Providers with real function calling may override for stronger guarantees.
        """
        names = [t["function"]["name"] for t in tools]
        if not names:
            return None
        catalog = "\n".join(
            f"- {t['function']['name']}: {t['function'].get('description', '')}" for t in tools
        )
        schema_sys = (
            f"{system}\n\nAvailable chart tools:\n{catalog}\n\n"
            f"Call exactly ONE tool. The parameter schema for each tool is:\n"
            f"{json.dumps([t['function']['parameters'] for t in tools])}\n\n"
            'Respond ONLY with JSON: {"tool": "<one of: '
            f"{', '.join(names)}"
            '>", "arguments": { ...the tool\'s parameters... }}'
        )
        try:
            raw = self.chat_json(schema_sys, user, temperature=temperature, max_tokens=max_tokens)
        except LLMError:
            return None
        name = raw.get("tool") or raw.get("name")
        if name not in names:
            return None
        args = raw.get("arguments") or raw.get("parameters") or {}
        return {"tool": name, "arguments": args if isinstance(args, dict) else {}}


class GroqLLM(BaseLLM):
    """Groq cloud API backend."""

    def __init__(self, api_key: Optional[str] = None, model: Optional[str] = None):
        from groq import Groq

        key = (api_key or settings.GROQ_API_KEY).strip()
        if not key:
            raise LLMError("GROQ_API_KEY is not set.")
        self._client = Groq(api_key=key)
        self.model = model or settings.GROQ_MODEL

    def chat(
        self,
        system: str,
        user: str,
        *,
        temperature: float = 0.1,
        max_tokens: int = 1024,
        json_mode: bool = False,
    ) -> str:
        kwargs = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}
        try:
            resp = self._client.chat.completions.create(**kwargs)
        except Exception as exc:  # pragma: no cover - network dependent
            raise LLMError(f"Groq request failed: {exc}") from exc
        return (resp.choices[0].message.content or "").strip()

    def choose_tool(
        self,
        system: str,
        user: str,
        tools: list[dict],
        *,
        temperature: float = 0.0,
        max_tokens: int = 400,
    ) -> Optional[dict]:
        """Native Groq function calling; falls back to JSON emulation on error."""
        names = [t["function"]["name"] for t in tools]
        if not names:
            return None
        try:
            resp = self._client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                tools=tools,
                tool_choice="required",  # force the model to pick a chart tool
                temperature=temperature,
                max_tokens=max_tokens,
            )
            calls = resp.choices[0].message.tool_calls or []
            if not calls:
                return None
            call = calls[0]
            if call.function.name not in names:
                return None
            try:
                args = json.loads(call.function.arguments or "{}")
            except json.JSONDecodeError:
                args = {}
            return {"tool": call.function.name, "arguments": args if isinstance(args, dict) else {}}
        except Exception:  # pragma: no cover - native tools unsupported/transient
            # Any failure (model without tool support, transient error) degrades
            # to the portable JSON-based emulation on BaseLLM.
            return super().choose_tool(
                system, user, tools, temperature=temperature, max_tokens=max_tokens
            )


class HttpLLM(BaseLLM):
    """Self-hosted HTTP backend exposing ``POST {API_URL}/ask``.

    The endpoint is expected to accept a JSON body of
    ``{"prompt", "system", "max_tokens", ...}`` and return ``{"answer": ...}`` -
    the same contract the top-level ``main.py`` script talks to.
    """

    def __init__(
        self,
        api_url: Optional[str] = None,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
    ):
        self.api_url = (api_url or settings.LLM_API_URL).strip().rstrip("/")
        if not self.api_url:
            raise LLMError("LLM_API_URL is not set.")
        self.api_key = (api_key or settings.LLM_API_KEY).strip()
        self.model = model or settings.LLM_HTTP_MODEL

    def chat(
        self,
        system: str,
        user: str,
        *,
        temperature: float = 0.1,
        max_tokens: int = 1024,
        json_mode: bool = False,
    ) -> str:
        import requests

        headers = {}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        payload = {
            "prompt": user,
            "system": system,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "json_mode": json_mode,
        }
        try:
            resp = requests.post(
                f"{self.api_url}/ask",
                headers=headers,
                json=payload,
                timeout=settings.LLM_HTTP_TIMEOUT,  # CPU generation can take a while
            )
            resp.raise_for_status()
        except Exception as exc:  # pragma: no cover - network dependent
            raise LLMError(f"HTTP LLM request failed: {exc}") from exc
        return (resp.json().get("answer") or "").strip()


# ---------------------------------------------------------------------------- #
# Factory
# ---------------------------------------------------------------------------- #
_PROVIDERS: dict[str, type[BaseLLM]] = {
    "groq": GroqLLM,
    "http": HttpLLM,
}


def make_llm(provider: Optional[str] = None, **kwargs) -> BaseLLM:
    """Build the configured LLM client.

    ``provider`` defaults to ``settings.LLM_PROVIDER``. Extra keyword arguments
    (``api_key``, ``model``, ``api_url`` …) are forwarded to the provider.
    """
    name = (provider or settings.LLM_PROVIDER).strip().lower()
    try:
        cls = _PROVIDERS[name]
    except KeyError:
        raise LLMError(
            f"Unknown LLM provider '{name}'. Choose one of: {', '.join(sorted(_PROVIDERS))}"
        )
    return cls(**kwargs)
