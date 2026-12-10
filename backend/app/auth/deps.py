"""FastAPI dependencies for authentication and role gating."""
from __future__ import annotations

from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from ..db.base import get_db
from ..db.models import User
from .security import decode_token

# tokenUrl is where the interactive docs send the login form.
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="api/auth/login")


def get_current_user(
    token: str = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
) -> User:
    credentials_error = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    payload = decode_token(token)
    if not payload or not payload.get("sub"):
        raise credentials_error
    user = db.query(User).filter(User.email == payload["sub"]).first()
    if user is None:
        raise credentials_error
    return user


def require_role(*roles: str):
    """Dependency factory: allow only the given roles (admin always allowed)."""
    allowed = set(roles) | {"admin"}

    def _checker(user: User = Depends(get_current_user)) -> User:
        if user.role not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Requires one of roles: {', '.join(sorted(allowed))}",
            )
        return user

    return _checker
