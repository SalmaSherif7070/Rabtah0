"""Chat history + memory-aware messaging API (ownership-scoped).

A chat belongs to a user and targets one datasource. Sending a message persists
the user turn, runs the agent **with the chat's prior turns as memory**, then
persists the assistant turn.
"""
from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..auth.deps import get_current_user
from ..config import settings
from ..db.base import get_db
from ..db.models import Chat, Datasource, Message, User
from ..graph.schema_graph import DEFAULT_DATASOURCE
from ..service import service

router = APIRouter(prefix="/api/chats", tags=["chats"])


class ChatCreate(BaseModel):
    title: str = Field("New chat", max_length=200)
    datasource_id: int | None = None


class MessageSend(BaseModel):
    question: str = Field(..., min_length=1, max_length=2000)
    max_depth: int = Field(2, ge=0, le=5)


def _get_owned_chat(chat_id: int, user: User, db: Session) -> Chat:
    chat = db.get(Chat, chat_id)
    if chat is None:
        raise HTTPException(404, "Chat not found")
    if user.role != "admin" and chat.owner_id != user.id:
        raise HTTPException(403, "Not your chat")
    return chat


def _ds_key(chat: Chat) -> str:
    """Resolve the service-level datasource key for a chat."""
    return str(chat.datasource_id) if chat.datasource_id else DEFAULT_DATASOURCE


@router.get("")
def list_chats(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    chats = (
        db.query(Chat)
        .filter(Chat.owner_id == user.id)
        .order_by(Chat.updated_at.desc())
        .all()
    )
    return {"chats": [c.to_dict() for c in chats]}


@router.post("")
def create_chat(
    body: ChatCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    if body.datasource_id is not None:
        ds = db.get(Datasource, body.datasource_id)
        if ds is None:
            raise HTTPException(404, "Datasource not found")
        if user.role != "admin" and ds.owner_id != user.id:
            raise HTTPException(403, "Not your datasource")
    chat = Chat(owner_id=user.id, title=body.title or "New chat", datasource_id=body.datasource_id)
    db.add(chat)
    db.commit()
    db.refresh(chat)
    return chat.to_dict()


@router.get("/{chat_id}")
def get_chat(
    chat_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict:
    return _get_owned_chat(chat_id, user, db).to_dict(with_messages=True)


@router.delete("/{chat_id}")
def delete_chat(
    chat_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict:
    chat = _get_owned_chat(chat_id, user, db)
    db.delete(chat)
    db.commit()
    return {"deleted": chat_id}


def _build_history(chat: Chat) -> list[dict]:
    """Last N turns of the chat as compact {role, content} memory."""
    turns = settings.CHAT_MEMORY_TURNS
    recent = chat.messages[-(turns * 2):] if turns > 0 else []
    history = []
    for m in recent:
        if m.content:
            history.append({"role": m.role, "content": m.content})
    return history


@router.post("/{chat_id}/message")
def send_message(
    chat_id: int,
    body: MessageSend,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    chat = _get_owned_chat(chat_id, user, db)

    # Memory = prior turns (before adding the new question).
    history = _build_history(chat)

    user_msg = Message(chat_id=chat.id, role="user", content=body.question)
    db.add(user_msg)
    # Auto-title from the first user message.
    if not chat.messages and (not chat.title or chat.title == "New chat"):
        chat.title = body.question[:60]

    result = service.ask(
        body.question,
        max_depth=body.max_depth,
        datasource_id=_ds_key(chat),
        history=history,
    )

    assistant_msg = Message(
        chat_id=chat.id,
        role="assistant",
        content=result.get("answer", ""),
        result_json=json.dumps(result, default=str),
    )
    db.add(assistant_msg)
    db.commit()
    db.refresh(user_msg)
    db.refresh(assistant_msg)

    return {
        "chat_id": chat.id,
        "user_message": user_msg.to_dict(),
        "assistant_message": assistant_msg.to_dict(),
        "result": result,
    }
