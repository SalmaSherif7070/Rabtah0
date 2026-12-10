"""Central configuration loaded from environment / .env file."""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

# Project root = two levels up from this file's package (backend/app/config.py -> SIC/)
PROJECT_ROOT = Path(__file__).resolve().parents[2]

# Load .env from the project root if present.
load_dotenv(PROJECT_ROOT / ".env")


class Settings:
    """Runtime settings. Reads env vars; never log the API key."""

    # Which LLM backend to use: "groq" (cloud) or "http" (self-hosted endpoint).
    LLM_PROVIDER: str = os.getenv("LLM_PROVIDER", "groq").strip().lower()

    # Groq cloud API.
    GROQ_API_KEY: str = os.getenv("GROQ_API_KEY", "").strip()
    # A capable, widely-available Groq model. Override via .env if desired.
    GROQ_MODEL: str = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b").strip()

    # Self-hosted HTTP LLM (POST {LLM_API_URL}/ask). Accepts legacy API_URL/API_KEY.
    LLM_API_URL: str = os.getenv("LLM_API_URL", os.getenv("API_URL", "")).strip()
    LLM_API_KEY: str = os.getenv("LLM_API_KEY", os.getenv("API_KEY", "")).strip()
    LLM_HTTP_MODEL: str = os.getenv("LLM_HTTP_MODEL", "qwen").strip()
    LLM_HTTP_TIMEOUT: float = float(os.getenv("LLM_HTTP_TIMEOUT", "300"))

    # Neo4j (local Docker instance)
    NEO4J_URI: str = os.getenv("NEO4J_URI", "bolt://localhost:7687").strip()
    NEO4J_USER: str = os.getenv("NEO4J_USER", "neo4j").strip()
    NEO4J_PASSWORD: str = os.getenv("NEO4J_PASSWORD", "sicpassword").strip()

    # Embeddings for semantic schema retrieval. "local" = sentence-transformers
    # (offline, on-prem, no API key). "none" disables vector retrieval and the
    # agent falls back to summary-based table selection.
    EMBEDDING_PROVIDER: str = os.getenv("EMBEDDING_PROVIDER", "local").strip().lower()
    EMBEDDING_MODEL: str = os.getenv(
        "EMBEDDING_MODEL", "sentence-transformers/all-MiniLM-L6-v2"
    ).strip()
    EMBEDDING_DIM: int = int(os.getenv("EMBEDDING_DIM", "384"))
    EMBEDDING_SIMILARITY: str = os.getenv("EMBEDDING_SIMILARITY", "cosine").strip().lower()

    # Vector retrieval
    VECTOR_TOP_K: int = int(os.getenv("VECTOR_TOP_K", "15"))
    # Neo4j vector indexes are global (not datasource-scoped); over-fetch this
    # factor x top_k, then filter by datasource id. Raise for multi-datasource installs.
    VECTOR_OVERFETCH: int = int(os.getenv("VECTOR_OVERFETCH", "5"))

    # Storage locations
    DATA_DIR: Path = Path(os.getenv("DATA_DIR", PROJECT_ROOT / "data_csv"))
    STORAGE_DIR: Path = Path(os.getenv("STORAGE_DIR", PROJECT_ROOT / "storage"))
    DB_PATH: Path = Path(os.getenv("DB_PATH", PROJECT_ROOT / "storage" / "knowledge_base.db"))
    METADATA_CACHE: Path = Path(
        os.getenv("METADATA_CACHE", PROJECT_ROOT / "storage" / "metadata.json")
    )
    # Per-datasource SQLite builds (CSV/uploaded sources) live under this dir.
    DATASOURCE_DIR: Path = Path(
        os.getenv("DATASOURCE_DIR", PROJECT_ROOT / "storage" / "datasources")
    )

    # App-state DB (users, chats, messages, datasource configs) - separate from
    # the queryable knowledge-base data.
    APP_DB_PATH: Path = Path(
        os.getenv("APP_DB_PATH", PROJECT_ROOT / "storage" / "app.db")
    )

    # Auth / JWT
    JWT_SECRET: str = os.getenv("JWT_SECRET", "change-me-in-production-please").strip()
    JWT_ALGORITHM: str = os.getenv("JWT_ALGORITHM", "HS256").strip()
    JWT_EXPIRE_MINUTES: int = int(os.getenv("JWT_EXPIRE_MINUTES", "720"))

    # Seed demo chats + fake datasource connections on startup (admin-owned) so
    # a fresh install isn't empty for demos. Set SEED_DEMO=false to disable.
    SEED_DEMO: bool = os.getenv("SEED_DEMO", "true").strip().lower() in ("1", "true", "yes", "on")

    # Seeded user passwords (dev defaults; override in .env).
    SEED_ADMIN_PASSWORD: str = os.getenv("SEED_ADMIN_PASSWORD", "admin123").strip()
    SEED_ANALYST_PASSWORD: str = os.getenv("SEED_ANALYST_PASSWORD", "analyst123").strip()
    SEED_VIEWER_PASSWORD: str = os.getenv("SEED_VIEWER_PASSWORD", "viewer123").strip()

    # How many prior chat turns to feed the agent as memory.
    CHAT_MEMORY_TURNS: int = int(os.getenv("CHAT_MEMORY_TURNS", "6"))

    # Safety limits
    MAX_RESULT_ROWS: int = int(os.getenv("MAX_RESULT_ROWS", "500"))
    QUERY_TIMEOUT_SECONDS: float = float(os.getenv("QUERY_TIMEOUT_SECONDS", "10"))
    # Both agent loops (schema retrieval and SQL repair) run at most this many tries.
    MAX_TRIALS: int = int(os.getenv("MAX_TRIALS", "2"))

    # Relationship detection thresholds
    FK_OVERLAP_STRONG: float = 0.95   # child values found in parent -> strong FK
    FK_OVERLAP_AMBIGUOUS: float = 0.60  # between ambiguous and strong -> flag

    @classmethod
    def ensure_dirs(cls) -> None:
        cls.STORAGE_DIR.mkdir(parents=True, exist_ok=True)
        cls.DATA_DIR.mkdir(parents=True, exist_ok=True)
        cls.DATASOURCE_DIR.mkdir(parents=True, exist_ok=True)

    @classmethod
    def has_llm(cls) -> bool:
        if cls.LLM_PROVIDER == "http":
            return bool(cls.LLM_API_URL)
        return bool(cls.GROQ_API_KEY)

    @classmethod
    def has_embeddings(cls) -> bool:
        """Whether a (non-disabled) embedding provider is configured.

        Actual availability also depends on the optional dependency importing;
        callers fall back gracefully when ``make_embedder()`` returns None.
        """
        return cls.EMBEDDING_PROVIDER not in ("", "none", "off", "disabled")

    @classmethod
    def active_model(cls) -> str:
        """Name of the model for the currently selected provider."""
        return cls.LLM_HTTP_MODEL if cls.LLM_PROVIDER == "http" else cls.GROQ_MODEL


settings = Settings()
