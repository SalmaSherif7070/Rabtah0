"""FastAPI application entry point.

Run (from the project root, inside the venv):
    uvicorn backend.app.main:app --reload --port 8000
"""
from __future__ import annotations

import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .api.chats import router as chats_router
from .api.datasources import router as datasources_router
from .api.routes import router
from .auth.routes import router as auth_router
from .auth.seed import seed_users
from .config import settings
from .demo_seed import seed_demo
from .db.base import init_db
from .graph.neo4j_client import close_driver, verify_connectivity
from .service import service

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("main")

app = FastAPI(
    title="Graph-Based Agentic CSV Knowledge Base",
    description="Ask natural-language questions about uploaded CSV datasets.",
    version="1.0.0",
)

# Allow the React dev server (Vite default ports) to call the API.
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:3000",
    ],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(datasources_router)
app.include_router(chats_router)
app.include_router(router)


@app.on_event("startup")
def _startup() -> None:
    settings.ensure_dirs()
    # App-state DB + seeded users (independent of Neo4j availability).
    init_db()
    seed_users()
    seed_demo()
    if verify_connectivity():
        logger.info("Connected to Neo4j at %s", settings.NEO4J_URI)
        # Rebuild in-memory state from existing CSVs so the app survives
        # restarts without a manual re-ingest. Uses cached metadata - no LLM cost.
        csvs = list(settings.DATA_DIR.glob("*.csv"))
        if csvs:
            try:
                service.ingest(settings.DATA_DIR, use_llm=False)
                logger.info("Auto-ingested %d existing CSV table(s) on startup.", len(csvs))
            except Exception as exc:  # pragma: no cover - defensive
                logger.warning("Startup auto-ingest skipped: %s", exc)
    else:
        logger.warning("Neo4j not reachable at %s. Start the Docker container.", settings.NEO4J_URI)
    if not settings.has_llm():
        logger.warning("GROQ_API_KEY not set. Chat will be disabled.")


@app.on_event("shutdown")
def _shutdown() -> None:
    close_driver()


@app.get("/")
def root() -> dict:
    return {"service": "csv-knowledge-base", "docs": "/docs", "health": "/api/health"}
