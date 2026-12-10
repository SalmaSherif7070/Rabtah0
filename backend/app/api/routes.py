"""FastAPI routes exposing the knowledge-base service."""
from __future__ import annotations

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field

from ..auth.deps import get_current_user, require_role
from ..config import settings
from ..data.generate_data import generate_all
from ..db.models import User
from ..graph.neo4j_client import verify_connectivity
from ..graph.schema_graph import DEFAULT_DATASOURCE
from ..service import service

router = APIRouter(prefix="/api")


class ChatRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=2000)
    max_depth: int = Field(2, ge=0, le=5)
    datasource_id: str = Field(DEFAULT_DATASOURCE)


@router.get("/health")
def health() -> dict:
    return {
        "status": "ok",
        "neo4j_connected": verify_connectivity(),
        "llm_enabled": settings.has_llm(),
        "provider": settings.LLM_PROVIDER,
        "model": settings.active_model(),
        "ready": service.ready,
    }


@router.get("/status")
def status(
    datasource_id: str = DEFAULT_DATASOURCE,
    user: User = Depends(get_current_user),
) -> dict:
    return service.status(datasource_id)


@router.post("/ingest/demo")
def ingest_demo(
    use_llm: bool = True,
    user: User = Depends(require_role("analyst")),
) -> dict:
    """(Re)generate the bundled synthetic CSVs and ingest them."""
    if not verify_connectivity():
        raise HTTPException(503, "Neo4j is not reachable. Is the Docker container running?")
    # Start from a clean data directory so previously uploaded CSVs don't linger.
    settings.ensure_dirs()
    for old in settings.DATA_DIR.glob("*.csv"):
        old.unlink()
    generate_all(settings.DATA_DIR)
    try:
        return service.ingest(settings.DATA_DIR, use_llm=use_llm)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@router.post("/upload")
async def upload(
    files: list[UploadFile] = File(...),
    use_llm: bool = True,
    user: User = Depends(require_role("analyst")),
) -> dict:
    """Upload one or more CSV files, then ingest them."""
    if not verify_connectivity():
        raise HTTPException(503, "Neo4j is not reachable. Is the Docker container running?")
    payloads = []
    for f in files:
        content = await f.read()
        payloads.append((f.filename or "table.csv", content))
    if not payloads:
        raise HTTPException(400, "No files received.")
    service.save_uploads(payloads, replace=True)
    try:
        return service.ingest(settings.DATA_DIR, use_llm=use_llm)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@router.get("/tables")
def tables(
    datasource_id: str = DEFAULT_DATASOURCE,
    user: User = Depends(get_current_user),
) -> dict:
    return {"tables": service.tables(datasource_id)}


@router.get("/relationships")
def relationships(
    datasource_id: str = DEFAULT_DATASOURCE,
    user: User = Depends(get_current_user),
) -> dict:
    return {"relationships": service.relationships(datasource_id)}


@router.get("/graph")
def graph(
    datasource_id: str = DEFAULT_DATASOURCE,
    user: User = Depends(get_current_user),
) -> dict:
    return service.graph_overview(datasource_id)


@router.post("/chat")
def chat(req: ChatRequest, user: User = Depends(get_current_user)) -> dict:
    """Stateless single-question endpoint (no persistence/memory).

    Prefer the chat-history API (/api/chats/{id}/message) for memory-aware chats.
    """
    return service.ask(
        req.question, max_depth=req.max_depth, datasource_id=req.datasource_id
    )
