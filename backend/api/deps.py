"""Shared FastAPI dependencies: DB session, current user (JWT), RBAC.

All route handlers that use these must be plain `def` (pyodbc is synchronous).
"""
from __future__ import annotations

from typing import Any, Callable, Dict, Iterator, Optional

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import text
from sqlalchemy.orm import Session

from .db import SessionLocal
from .security import decode_access_token

_bearer = HTTPBearer(auto_error=False)

USER_SELECT = (
    "SELECT u.user_id, u.role, u.full_name, u.email, u.password_hash, u.employee_no, u.arid_no, "
    "u.department, u.discipline, u.session_label, u.section_id, s.section_code, "
    "u.is_active, u.push_enabled "
    "FROM dbo.users AS u LEFT JOIN dbo.sections AS s ON s.section_id = u.section_id "
)


def get_db() -> Iterator[Session]:
    """One SQLAlchemy session per request."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def public_user(row: Dict[str, Any]) -> Dict[str, Any]:
    """User dict that is safe to send to the browser (no password hash)."""
    return {
        "user_id": row["user_id"],
        "role": row["role"],
        "full_name": row["full_name"],
        "email": row["email"],
        "employee_no": row["employee_no"],
        "arid_no": row["arid_no"],
        "department": row["department"],
        "discipline": row["discipline"],
        "session_label": row["session_label"],
        "section_id": row["section_id"],
        "section_code": row["section_code"],
        "push_enabled": bool(row["push_enabled"]),
    }


def _unauthorized(detail: str = "Not authenticated") -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_current_user(
    creds: Optional[HTTPAuthorizationCredentials] = Depends(_bearer),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Validate `Authorization: Bearer <jwt>` and load the user from dbo.users."""
    if creds is None or creds.scheme.lower() != "bearer" or not creds.credentials:
        raise _unauthorized()
    try:
        claims = decode_access_token(creds.credentials)
        user_id = int(claims["sub"])
    except (jwt.PyJWTError, KeyError, ValueError, TypeError):
        raise _unauthorized("Invalid or expired token")

    row = db.execute(text(USER_SELECT + "WHERE u.user_id = :uid"), {"uid": user_id}).mappings().first()
    if row is None:
        raise _unauthorized("User no longer exists")
    if not row["is_active"]:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account is inactive")
    return dict(row)


def require_roles(*roles: str) -> Callable[..., Dict[str, Any]]:
    """RBAC dependency: 403 unless the current user has one of `roles`."""
    allowed = {r.lower() for r in roles}

    def checker(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
        if user["role"].lower() not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{user['role']}' is not allowed here",
            )
        return user

    return checker
