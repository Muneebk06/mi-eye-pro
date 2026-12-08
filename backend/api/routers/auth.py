"""Auth router: login, profile, change password, push preference."""
from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from ..deps import USER_SELECT, get_current_user, get_db, public_user
from ..security import create_access_token, hash_password, verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])

MIN_PASSWORD_LEN = 8


class LoginRequest(BaseModel):
    identifier: str = Field(..., min_length=1)
    password: str = Field(..., min_length=1)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(..., min_length=1)
    new_password: str = Field(..., min_length=1)


class PushPreferenceRequest(BaseModel):
    push_enabled: bool


def _safe_verify(plain: str, hashed: str) -> bool:
    try:
        return verify_password(plain, hashed)
    except Exception:  # malformed / legacy hash
        return False


@router.post("/login")
def login(body: LoginRequest, db: Session = Depends(get_db)) -> Dict[str, Any]:
    ident = body.identifier.strip().lower()
    row = db.execute(
        text(
            USER_SELECT
            + "WHERE LOWER(u.email) = :i OR LOWER(u.arid_no) = :i OR LOWER(u.employee_no) = :i"
        ),
        {"i": ident},
    ).mappings().first()

    # Same message for unknown user and wrong password (no account enumeration).
    if row is None or not _safe_verify(body.password, row["password_hash"]):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email/ID or password")
    if not row["is_active"]:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This account is inactive. Contact the admin.")

    token = create_access_token(str(row["user_id"]), row["role"])
    return {"access_token": token, "token_type": "bearer", "user": public_user(dict(row))}


@router.get("/me")
def me(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    return public_user(user)


@router.post("/change-password")
def change_password(
    body: ChangePasswordRequest,
    user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    if not _safe_verify(body.current_password, user["password_hash"]):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Current password is incorrect")
    if len(body.new_password) < MIN_PASSWORD_LEN:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"New password must be at least {MIN_PASSWORD_LEN} characters",
        )
    db.execute(
        text("UPDATE dbo.users SET password_hash = :h WHERE user_id = :uid"),
        {"h": hash_password(body.new_password), "uid": user["user_id"]},
    )
    db.commit()
    return {"ok": True}


@router.patch("/push-preference")
def push_preference(
    body: PushPreferenceRequest,
    user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    db.execute(
        text("UPDATE dbo.users SET push_enabled = :p WHERE user_id = :uid"),
        {"p": 1 if body.push_enabled else 0, "uid": user["user_id"]},
    )
    db.commit()
    return {"push_enabled": body.push_enabled}
