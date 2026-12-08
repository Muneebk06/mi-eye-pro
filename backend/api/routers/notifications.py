"""Notifications router: per-user notification feed and read-state management."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import text
from sqlalchemy.orm import Session

from ..deps import get_current_user, get_db

router = APIRouter(prefix="/api/notifications", tags=["notifications"])


@router.get("")
def list_notifications(
    notice_type: Optional[str] = Query(default=None),
    unread_only: bool = Query(default=False),
    user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    uid = int(user["user_id"])

    unread_count = db.execute(
        text("SELECT COUNT(*) FROM dbo.notifications WHERE user_id = :uid AND is_read = 0"),
        {"uid": uid},
    ).scalar_one()

    clauses = ["user_id = :uid"]
    params: Dict[str, Any] = {"uid": uid}
    if notice_type is not None and notice_type.strip():
        clauses.append("LOWER(notice_type) = :nt")
        params["nt"] = notice_type.strip().lower()
    if unread_only:
        clauses.append("is_read = 0")

    rows = db.execute(
        text(
            "SELECT notification_id, user_id, notice_type, title, body, ref_id, is_read, created_at "
            "FROM dbo.notifications "
            "WHERE " + " AND ".join(clauses) + " "
            "ORDER BY created_at DESC, notification_id DESC"
        ),
        params,
    ).mappings().all()

    items: List[Dict[str, Any]] = [
        {
            "notification_id": int(r["notification_id"]),
            "user_id": int(r["user_id"]),
            "notice_type": r["notice_type"],
            "title": r["title"],
            "body": r["body"],
            "ref_id": int(r["ref_id"]) if r["ref_id"] is not None else None,
            "is_read": bool(r["is_read"]),
            "created_at": r["created_at"].isoformat() if hasattr(r["created_at"], "isoformat") else r["created_at"],
        }
        for r in rows
    ]
    return {"unread_count": int(unread_count), "items": items}


@router.patch("/read-all")
def mark_all_notifications_read(
    user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    res = db.execute(
        text("UPDATE dbo.notifications SET is_read = 1 WHERE user_id = :uid AND is_read = 0"),
        {"uid": int(user["user_id"])},
    )
    db.commit()
    return {"updated_count": int(res.rowcount or 0)}


@router.patch("/{notification_id}/read")
def mark_notification_read(
    notification_id: int,
    user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    row = db.execute(
        text("SELECT notification_id, user_id FROM dbo.notifications WHERE notification_id = :nid"),
        {"nid": notification_id},
    ).mappings().first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Notification not found")
    if int(row["user_id"]) != int(user["user_id"]):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cannot modify another user's notification")

    db.execute(
        text("UPDATE dbo.notifications SET is_read = 1 WHERE notification_id = :nid"),
        {"nid": notification_id},
    )
    db.commit()
    return {"notification_id": notification_id, "is_read": True}
