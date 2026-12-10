"""Auth + RBAC tests (no Neo4j/Groq required)."""
from __future__ import annotations

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.auth.deps import get_current_user, require_role
from backend.app.auth.routes import router as auth_router
from backend.app.auth.security import hash_password
from backend.app.db.base import Base, get_db
from backend.app.db.models import User


@pytest.fixture()
def client(tmp_path):
    engine = create_engine(
        f"sqlite:///{(tmp_path / 'app.db').as_posix()}",
        connect_args={"check_same_thread": False},
        future=True,
    )
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
    Base.metadata.create_all(bind=engine)

    db = TestingSession()
    db.add_all(
        [
            User(email="admin@local", hashed_password=hash_password("admin123"), role="admin"),
            User(email="viewer@local", hashed_password=hash_password("viewer123"), role="viewer"),
        ]
    )
    db.commit()
    db.close()

    def override_get_db():
        s = TestingSession()
        try:
            yield s
        finally:
            s.close()

    app = FastAPI()
    app.include_router(auth_router)

    @app.get("/admin-only")
    def admin_only(user: User = Depends(require_role("admin"))):
        return {"ok": True, "role": user.role}

    @app.get("/any-user")
    def any_user(user: User = Depends(get_current_user)):
        return {"ok": True, "email": user.email}

    app.dependency_overrides[get_db] = override_get_db
    return TestClient(app)


def _login(client, email, password):
    return client.post("/api/auth/login", data={"username": email, "password": password})


def test_login_success_returns_token_and_user(client):
    r = _login(client, "admin@local", "admin123")
    assert r.status_code == 200
    body = r.json()
    assert body["token_type"] == "bearer"
    assert body["access_token"]
    assert body["user"]["role"] == "admin"


def test_login_wrong_password_rejected(client):
    assert _login(client, "admin@local", "nope").status_code == 401


def test_me_requires_token(client):
    assert client.get("/api/auth/me").status_code == 401
    token = _login(client, "viewer@local", "viewer123").json()["access_token"]
    r = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200 and r.json()["email"] == "viewer@local"


def test_role_gating(client):
    admin_tok = _login(client, "admin@local", "admin123").json()["access_token"]
    viewer_tok = _login(client, "viewer@local", "viewer123").json()["access_token"]

    assert client.get("/admin-only", headers={"Authorization": f"Bearer {admin_tok}"}).status_code == 200
    # viewer is forbidden from an admin-only route
    assert client.get("/admin-only", headers={"Authorization": f"Bearer {viewer_tok}"}).status_code == 403
    # but can hit a route open to any authenticated user
    assert client.get("/any-user", headers={"Authorization": f"Bearer {viewer_tok}"}).status_code == 200
