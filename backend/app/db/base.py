"""SQLAlchemy engine, session factory and declarative base for app state.

This is a *separate* database from the queryable knowledge-base data - it only
holds application state (users, datasource configs, chats, messages).
"""
from __future__ import annotations

from collections.abc import Iterator

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from ..config import settings


class Base(DeclarativeBase):
    pass


# SQLite needs check_same_thread=False because FastAPI serves requests across
# a threadpool. The app DB sees light, short-lived transactions.
_engine = create_engine(
    f"sqlite:///{settings.APP_DB_PATH.as_posix()}",
    connect_args={"check_same_thread": False},
    future=True,
)

SessionLocal = sessionmaker(bind=_engine, autoflush=False, autocommit=False, future=True)


def init_db() -> None:
    """Create all app-state tables if they do not exist."""
    settings.ensure_dirs()
    # Import models so they register on the metadata before create_all.
    from . import models  # noqa: F401

    Base.metadata.create_all(bind=_engine)


def get_db() -> Iterator[Session]:
    """FastAPI dependency yielding a scoped session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
