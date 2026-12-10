"""Datasource management API (create / test / ingest / list / delete).

Ownership-scoped: a user sees and manages their own datasources; admins see all.
Creating or ingesting requires the analyst or admin role.
"""
from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..auth.deps import get_current_user, require_role
from ..datasources.factory import SUPPORTED_KINDS, make_datasource
from ..db.base import get_db
from ..db.models import Datasource, User
from ..service import service

router = APIRouter(prefix="/api/datasources", tags=["datasources"])

# Kinds creatable through this API (CSV is handled by the upload endpoint).
_API_KINDS = tuple(k for k in SUPPORTED_KINDS if k != "csv")


class DatasourceCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    kind: str
    config: dict = Field(default_factory=dict)


def _get_owned(ds_id: int, user: User, db: Session) -> Datasource:
    ds = db.get(Datasource, ds_id)
    if ds is None:
        raise HTTPException(404, "Datasource not found")
    if user.role != "admin" and ds.owner_id != user.id:
        raise HTTPException(403, "Not your datasource")
    return ds


@router.get("")
def list_datasources(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict:
    q = db.query(Datasource)
    if user.role != "admin":
        q = q.filter(Datasource.owner_id == user.id)
    return {"datasources": [d.to_dict() for d in q.order_by(Datasource.id).all()]}


@router.post("")
def create_datasource(
    body: DatasourceCreate,
    user: User = Depends(require_role("analyst")),
    db: Session = Depends(get_db),
) -> dict:
    kind = body.kind.strip().lower()
    if kind not in _API_KINDS:
        raise HTTPException(400, f"kind must be one of: {', '.join(_API_KINDS)}")
    ds = Datasource(
        owner_id=user.id,
        name=body.name,
        kind=kind,
        config_json=json.dumps(body.config),
        status="new",
    )
    db.add(ds)
    db.commit()
    db.refresh(ds)
    return ds.to_dict()


@router.get("/{ds_id}")
def get_datasource(
    ds_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict:
    return _get_owned(ds_id, user, db).to_dict()


@router.delete("/{ds_id}")
def delete_datasource(
    ds_id: int,
    user: User = Depends(require_role("analyst")),
    db: Session = Depends(get_db),
) -> dict:
    ds = _get_owned(ds_id, user, db)
    db.delete(ds)
    db.commit()
    return {"deleted": ds_id}


@router.post("/{ds_id}/test")
def test_datasource(
    ds_id: int,
    user: User = Depends(require_role("analyst")),
    db: Session = Depends(get_db),
) -> dict:
    ds = _get_owned(ds_id, user, db)
    connector = make_datasource(ds.kind, json.loads(ds.config_json or "{}"))
    return connector.test_connection()


@router.post("/{ds_id}/ingest")
def ingest_datasource(
    ds_id: int,
    use_llm: bool = True,
    user: User = Depends(require_role("analyst")),
    db: Session = Depends(get_db),
) -> dict:
    ds = _get_owned(ds_id, user, db)
    config = json.loads(ds.config_json or "{}")
    try:
        status = service.ingest_source(str(ds.id), ds.kind, config, use_llm=use_llm)
    except Exception as exc:
        ds.status = "error"
        ds.report_json = json.dumps({"error": str(exc)})
        db.commit()
        raise HTTPException(400, f"Ingest failed: {exc}")
    ds.status = "ready"
    ds.report_json = json.dumps(status.get("database", {}))
    db.commit()
    return status
