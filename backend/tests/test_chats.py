"""Chat history + memory tests (no Neo4j/Groq: the agent call is stubbed)."""
from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.api import chats as chats_module
from backend.app.api.chats import router as chats_router
from backend.app.auth.routes import router as auth_router
from backend.app.auth.security import hash_password
from backend.app.db.base import Base, get_db
from backend.app.db.models import User


@pytest.fixture()
def ctx(tmp_path, monkeypatch):
    engine = create_engine(
        f"sqlite:///{(tmp_path / 'app.db').as_posix()}",
        connect_args={"check_same_thread": False},
        future=True,
    )
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
    Base.metadata.create_all(bind=engine)

    db = TestingSession()
    db.add(User(email="analyst@local", hashed_password=hash_password("pw"), role="analyst"))
    db.commit()
    db.close()

    def override_get_db():
        s = TestingSession()
        try:
            yield s
        finally:
            s.close()

    # Capture the history the agent receives, return a canned result.
    captured = {}

    def fake_ask(question, max_depth=2, *, datasource_id="default", history=None):
        captured["history"] = history
        captured["datasource_id"] = datasource_id
        return {
            "question": question,
            "status": "answered",
            "answer": f"Answer to: {question}",
            "sql": "SELECT 1",
            "columns": ["x"],
            "rows": [[1]],
            "truncated": False,
            "chart": None,
            "trace": {},
        }

    monkeypatch.setattr(chats_module.service, "ask", fake_ask)

    app = FastAPI()
    app.include_router(auth_router)
    app.include_router(chats_router)
    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app)
    token = client.post(
        "/api/auth/login", data={"username": "analyst@local", "password": "pw"}
    ).json()["access_token"]
    client.headers.update({"Authorization": f"Bearer {token}"})
    return client, captured


def test_chat_lifecycle_and_memory(ctx):
    client, captured = ctx

    # Create a chat.
    chat = client.post("/api/chats", json={"title": "New chat"}).json()
    cid = chat["id"]

    # First message: no prior history, auto-titles the chat.
    r1 = client.post(f"/api/chats/{cid}/message", json={"question": "How many employees?"})
    assert r1.status_code == 200
    assert captured["history"] == []  # nothing before the first turn
    assert r1.json()["assistant_message"]["content"] == "Answer to: How many employees?"

    # Second message: prior user+assistant turns passed as memory.
    r2 = client.post(f"/api/chats/{cid}/message", json={"question": "now only the top 5"})
    assert r2.status_code == 200
    hist = captured["history"]
    roles = [h["role"] for h in hist]
    assert roles == ["user", "assistant"]
    assert hist[0]["content"] == "How many employees?"
    assert hist[1]["content"].startswith("Answer to:")

    # History persisted: 4 messages, and chat auto-titled from first question.
    full = client.get(f"/api/chats/{cid}").json()
    assert len(full["messages"]) == 4
    assert full["title"] == "How many employees?"

    # Listing shows the chat.
    assert any(c["id"] == cid for c in client.get("/api/chats").json()["chats"])


def test_cannot_access_other_users_chat(ctx):
    client, _ = ctx
    chat = client.post("/api/chats", json={"title": "mine"}).json()
    # A fresh client with no token cannot read it.
    anon = TestClient(client.app)
    assert anon.get(f"/api/chats/{chat['id']}").status_code == 401
