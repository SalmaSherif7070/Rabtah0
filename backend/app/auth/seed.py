"""Seed the three built-in users on startup (idempotent)."""
from __future__ import annotations

import logging

from ..config import settings
from ..db.base import SessionLocal
from ..db.models import User
from .security import hash_password

logger = logging.getLogger("auth.seed")

_SEED = [
    ("admin@local", "admin", "Admin", lambda: settings.SEED_ADMIN_PASSWORD),
    ("analyst@local", "analyst", "Analyst", lambda: settings.SEED_ANALYST_PASSWORD),
    ("viewer@local", "viewer", "Viewer", lambda: settings.SEED_VIEWER_PASSWORD),
]


def seed_users() -> None:
    db = SessionLocal()
    try:
        created = 0
        for email, role, display_name, pw in _SEED:
            if db.query(User).filter(User.email == email).first():
                continue
            db.add(
                User(
                    email=email,
                    hashed_password=hash_password(pw()),
                    role=role,
                    display_name=display_name,
                )
            )
            created += 1
        if created:
            db.commit()
            logger.info("Seeded %d built-in user(s).", created)
    finally:
        db.close()
