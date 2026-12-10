"""ORM models for app state.

Roles
    admin   - manage users + datasources, ingest/upload, all data ops
    analyst - create/use own datasources, query, own chats
    viewer  - query existing datasources + own chats; no create/ingest
"""
from __future__ import annotations

import datetime as dt
from typing import Optional

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base

ROLES = ("admin", "analyst", "viewer")


def _utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False, default="viewer")
    display_name: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=_utcnow)

    chats: Mapped[list["Chat"]] = relationship(back_populates="owner", cascade="all, delete-orphan")
    datasources: Mapped[list["Datasource"]] = relationship(
        back_populates="owner", cascade="all, delete-orphan"
    )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "email": self.email,
            "role": self.role,
            "display_name": self.display_name or self.email.split("@")[0],
        }


class Datasource(Base):
    __tablename__ = "datasources"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    # kind: csv | sqlite | postgres | mysql | trino | clickhouse
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    # Connection config as JSON string (host/port/db/user/password/path...).
    # NOTE: secrets stored in plaintext for now - encrypt-at-rest is a follow-up.
    config_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    # Last ingest status/report as JSON string.
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="new")
    report_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=_utcnow)

    owner: Mapped[User] = relationship(back_populates="datasources")

    def to_dict(self, *, include_secrets: bool = False) -> dict:
        import json

        config = json.loads(self.config_json or "{}")
        if not include_secrets:
            config = {k: ("***" if k in ("password", "secret") else v) for k, v in config.items()}
        return {
            "id": self.id,
            "owner_id": self.owner_id,
            "name": self.name,
            "kind": self.kind,
            "config": config,
            "status": self.status,
            "report": json.loads(self.report_json or "{}"),
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class Chat(Base):
    __tablename__ = "chats"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    datasource_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("datasources.id", ondelete="SET NULL"), nullable=True
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False, default="New chat")
    # Rolling memory summary to bound token growth on long chats.
    summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=_utcnow)
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime, default=_utcnow, onupdate=_utcnow
    )

    owner: Mapped[User] = relationship(back_populates="chats")
    messages: Mapped[list["Message"]] = relationship(
        back_populates="chat",
        cascade="all, delete-orphan",
        order_by="Message.id",
    )

    def to_dict(self, *, with_messages: bool = False) -> dict:
        d = {
            "id": self.id,
            "owner_id": self.owner_id,
            "datasource_id": self.datasource_id,
            "title": self.title,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
        if with_messages:
            d["messages"] = [m.to_dict() for m in self.messages]
        return d


class Message(Base):
    __tablename__ = "messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    chat_id: Mapped[int] = mapped_column(ForeignKey("chats.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(16), nullable=False)  # user | assistant
    content: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # Full assistant result payload (sql/rows/chart/trace) as JSON string.
    result_json: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=_utcnow)

    chat: Mapped[Chat] = relationship(back_populates="messages")

    def to_dict(self) -> dict:
        import json

        result = json.loads(self.result_json) if self.result_json else None
        return {
            "id": self.id,
            "chat_id": self.chat_id,
            "role": self.role,
            "content": self.content,
            "result": result,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
