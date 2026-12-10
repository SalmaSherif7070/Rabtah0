from __future__ import annotations

from backend.app.agent.llm_provider import LLMError, make_llm
from backend.app.config import settings


def main() -> None:
    if not settings.has_llm():
        raise SystemExit(
            f"LLM provider '{settings.LLM_PROVIDER}' is not configured. "
            "Set the relevant keys in your .env file."
        )

    llm = make_llm()
    print(f"Provider: {settings.LLM_PROVIDER}  |  Model: {llm.model}\n")

    try:
        answer = llm.chat(
            system="You are a helpful assistant.",
            user="Explain what a knowledge graph is in two sentences.",
        )
    except LLMError as exc:
        raise SystemExit(f"LLM request failed: {exc}")

    print(answer)


if __name__ == "__main__":
    main()
