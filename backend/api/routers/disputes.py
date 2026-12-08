"""Disputes router: student false-absent dispute submission, listing, and teacher decision."""
from __future__ import annotations

import io
import json
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from ..deps import get_current_user, get_db, require_roles

router = APIRouter(prefix="/api/disputes", tags=["disputes"])

STORAGE_DIR = Path(__file__).resolve().parents[2] / "storage"
DISPUTES_DIR = STORAGE_DIR / "disputes"
MAX_REASON_LEN = 500
MAX_COMMENT_LEN = 500


# --------------------------------------------------------------------------- #
# Pydantic schemas
# --------------------------------------------------------------------------- #
class DisputeDecisionRequest(BaseModel):
    decision: str = Field(..., min_length=1)
    comment: Optional[str] = None


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _fmt_date(val: Any) -> Optional[str]:
    if val is None:
        return None
    return val.isoformat() if hasattr(val, "isoformat") else str(val)


def _fmt_time(val: Any) -> Optional[str]:
    if val is None:
        return None
    return val.strftime("%H:%M:%S") if hasattr(val, "strftime") else str(val)


def _media_url(path: Optional[str]) -> Optional[str]:
    if not path:
        return None
    rel = path.strip().lstrip("/")
    return f"/media/{rel}" if rel else None


def _parse_json_list(raw: Optional[str]) -> List[int]:
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, list):
            return [int(x) for x in parsed]
    except (ValueError, TypeError):
        pass
    return []


DISPUTE_SELECT = (
    "SELECT d.dispute_id, d.attendance_id, a.session_id, d.student_id, "
    "stu.full_name AS student_name, stu.arid_no, s.section_code, "
    "c.course_id, c.course_code, c.short_name, c.course_name, "
    "ls.teacher_id, t.full_name AS teacher_name, v.venue_code, "
    "ls.session_date, ls.scheduled_start, ls.scheduled_end, "
    "a.detected_count, a.total_captures, a.auto_status, a.final_status, a.detected_indexes_json, "
    "d.reason, d.evidence_photo_path, d.status, d.teacher_comment, "
    "d.decided_by, d.submitted_at, d.decided_at "
    "FROM dbo.disputes AS d "
    "JOIN dbo.attendance AS a ON a.attendance_id = d.attendance_id "
    "JOIN dbo.lecture_sessions AS ls ON ls.session_id = a.session_id "
    "JOIN dbo.users AS stu ON stu.user_id = d.student_id "
    "LEFT JOIN dbo.sections AS s ON s.section_id = stu.section_id "
    "JOIN dbo.courses AS c ON c.course_id = ls.course_id "
    "JOIN dbo.users AS t ON t.user_id = ls.teacher_id "
    "JOIN dbo.venues AS v ON v.venue_id = ls.venue_id "
)


def _serialize_dispute(r: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "dispute_id": int(r["dispute_id"]),
        "attendance_id": int(r["attendance_id"]),
        "session_id": int(r["session_id"]),
        "student_id": int(r["student_id"]),
        "student_name": r["student_name"],
        "arid_no": r["arid_no"],
        "section_code": r["section_code"],
        "course_id": int(r["course_id"]),
        "course_code": r["course_code"],
        "short_name": r["short_name"],
        "course_name": r["course_name"],
        "teacher_id": int(r["teacher_id"]),
        "teacher_name": r["teacher_name"],
        "venue_code": r["venue_code"],
        "session_date": _fmt_date(r["session_date"]),
        "scheduled_start": _fmt_time(r["scheduled_start"]),
        "scheduled_end": _fmt_time(r["scheduled_end"]),
        "detected_count": int(r["detected_count"]),
        "total_captures": int(r["total_captures"]),
        "auto_status": r["auto_status"],
        "final_status": r["final_status"],
        "detected_indexes": _parse_json_list(r["detected_indexes_json"]),
        "reason": r["reason"],
        "evidence_photo_path": r["evidence_photo_path"],
        "evidence_photo_url": _media_url(r["evidence_photo_path"]),
        "has_photo": bool(r["evidence_photo_path"]),
        "status": r["status"],
        "teacher_comment": r["teacher_comment"],
        "decided_by": int(r["decided_by"]) if r["decided_by"] is not None else None,
        "submitted_at": _fmt_date(r["submitted_at"]),
        "decided_at": _fmt_date(r["decided_at"]),
    }


def _fetch_dispute_by_id(db: Session, dispute_id: int) -> Optional[Dict[str, Any]]:
    row = db.execute(
        text(DISPUTE_SELECT + "WHERE d.dispute_id = :did"),
        {"did": dispute_id},
    ).mappings().first()
    return _serialize_dispute(dict(row)) if row is not None else None


# --------------------------------------------------------------------------- #
# Routes
# --------------------------------------------------------------------------- #
@router.post("", status_code=status.HTTP_201_CREATED)
def raise_dispute(
    attendance_id: int = Form(...),
    reason: str = Form(...),
    evidence_photo: Optional[UploadFile] = File(default=None),
    student: Dict[str, Any] = Depends(require_roles("student")),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    reason_clean = reason.strip()
    if not reason_clean:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Dispute reason is required")
    if len(reason_clean) > MAX_REASON_LEN:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Dispute reason must be at most {MAX_REASON_LEN} characters",
        )

    att = db.execute(
        text(
            "SELECT a.attendance_id, a.student_id, a.final_status, a.session_id, "
            "ls.teacher_id, ls.session_date, c.course_code "
            "FROM dbo.attendance AS a "
            "JOIN dbo.lecture_sessions AS ls ON ls.session_id = a.session_id "
            "JOIN dbo.courses AS c ON c.course_id = ls.course_id "
            "WHERE a.attendance_id = :aid"
        ),
        {"aid": attendance_id},
    ).mappings().first()

    if att is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Attendance record not found")
    if int(att["student_id"]) != int(student["user_id"]):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You can only raise a dispute for your own attendance record",
        )
    if att["final_status"] != "Absent":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Disputes can only be raised for Absent attendance records",
        )

    existing = db.execute(
        text("SELECT TOP 1 dispute_id FROM dbo.disputes WHERE attendance_id = :aid"),
        {"aid": attendance_id},
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A dispute has already been submitted for this attendance record",
        )

    rel_photo_path: Optional[str] = None
    if evidence_photo is not None and evidence_photo.filename:
        raw = evidence_photo.file.read()
        if raw:
            try:
                img = Image.open(io.BytesIO(raw)).convert("RGB")
            except (UnidentifiedImageError, OSError) as exc:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Evidence attachment must be a valid image file",
                ) from exc
            DISPUTES_DIR.mkdir(parents=True, exist_ok=True)
            fname = f"dispute_att{attendance_id}_{uuid.uuid4().hex[:8]}.jpg"
            img.save(DISPUTES_DIR / fname, format="JPEG", quality=90)
            rel_photo_path = f"disputes/{fname}"

    dispute_id = db.execute(
        text(
            "INSERT INTO dbo.disputes "
            "(attendance_id, student_id, reason, evidence_photo_path, status, teacher_comment, decided_by, decided_at) "
            "OUTPUT INSERTED.dispute_id "
            "VALUES (:aid, :sid, :reason, :photo, 'pending', NULL, NULL, NULL)"
        ),
        {
            "aid": attendance_id,
            "sid": int(student["user_id"]),
            "reason": reason_clean,
            "photo": rel_photo_path,
        },
    ).scalar_one()

    db.execute(
        text(
            "INSERT INTO dbo.notifications (user_id, notice_type, title, body, ref_id, is_read) "
            "VALUES (:tid, 'dispute', 'New Dispute', :body, :ref_id, 0)"
        ),
        {
            "tid": int(att["teacher_id"]),
            "body": f"{student['full_name']} raised a dispute for {att['course_code']} on {_fmt_date(att['session_date'])}.",
            "ref_id": int(dispute_id),
        },
    )
    db.commit()
    return _fetch_dispute_by_id(db, int(dispute_id))  # type: ignore[return-value]


@router.get("")
def list_disputes(
    dispute_status: Optional[str] = Query(default=None, alias="status"),
    user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    clauses: List[str] = []
    params: Dict[str, Any] = {}

    role = user["role"].lower()
    if role == "student":
        clauses.append("d.student_id = :uid")
        params["uid"] = int(user["user_id"])
    elif role == "teacher":
        clauses.append("ls.teacher_id = :uid")
        params["uid"] = int(user["user_id"])
    # admin & director view all

    if dispute_status is not None and dispute_status.strip():
        clauses.append("LOWER(d.status) = :st")
        params["st"] = dispute_status.strip().lower()

    where_sql = ("WHERE " + " AND ".join(clauses) + " ") if clauses else ""
    rows = db.execute(
        text(DISPUTE_SELECT + where_sql + "ORDER BY d.submitted_at DESC"),
        params,
    ).mappings().all()
    return [_serialize_dispute(dict(r)) for r in rows]


@router.patch("/{dispute_id}/decide")
def decide_dispute(
    dispute_id: int,
    body: DisputeDecisionRequest,
    teacher: Dict[str, Any] = Depends(require_roles("teacher")),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    decision = body.decision.strip().lower()
    if decision not in {"approved", "rejected"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="decision must be 'approved' or 'rejected'",
        )

    comment_clean = (body.comment or "").strip()
    if len(comment_clean) > MAX_COMMENT_LEN:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Teacher comment must be at most {MAX_COMMENT_LEN} characters",
        )
    if decision == "rejected" and not comment_clean:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A teacher comment is required when rejecting a dispute",
        )

    row = db.execute(
        text(
            "SELECT d.dispute_id, d.attendance_id, d.student_id, d.status, "
            "ls.teacher_id, ls.session_date, c.course_code "
            "FROM dbo.disputes AS d "
            "JOIN dbo.attendance AS a ON a.attendance_id = d.attendance_id "
            "JOIN dbo.lecture_sessions AS ls ON ls.session_id = a.session_id "
            "JOIN dbo.courses AS c ON c.course_id = ls.course_id "
            "WHERE d.dispute_id = :did"
        ),
        {"did": dispute_id},
    ).mappings().first()

    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dispute not found")
    if int(row["teacher_id"]) != int(teacher["user_id"]):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You can only decide disputes for your own lecture sessions",
        )
    if row["status"] != "pending":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Dispute has already been {row['status']}",
        )

    # Atomic transaction: update dispute + sync authoritative attendance + notify student
    db.execute(
        text(
            "UPDATE dbo.disputes "
            "SET status = :st, teacher_comment = :c, decided_by = :tid, decided_at = SYSUTCDATETIME() "
            "WHERE dispute_id = :did"
        ),
        {
            "st": decision,
            "c": comment_clean or None,
            "tid": int(teacher["user_id"]),
            "did": dispute_id,
        },
    )

    if decision == "approved":
        db.execute(
            text(
                "UPDATE dbo.attendance "
                "SET final_status = 'Present', is_override = 1, override_by = :tid, updated_at = SYSUTCDATETIME() "
                "WHERE attendance_id = :aid"
            ),
            {"tid": int(teacher["user_id"]), "aid": int(row["attendance_id"])},
        )

    title = "Dispute Approved" if decision == "approved" else "Dispute Rejected"
    outcome = "attendance changed to Present" if decision == "approved" else "attendance stays Absent"
    note_body = f"{row['course_code']} ({_fmt_date(row['session_date'])}): {outcome}. Comment: {comment_clean or 'none'}"
    db.execute(
        text(
            "INSERT INTO dbo.notifications (user_id, notice_type, title, body, ref_id, is_read) "
            "VALUES (:sid, 'dispute', :title, :body, :ref_id, 0)"
        ),
        {
            "sid": int(row["student_id"]),
            "title": title,
            "body": note_body[:500],
            "ref_id": dispute_id,
        },
    )

    db.commit()
    return _fetch_dispute_by_id(db, dispute_id)  # type: ignore[return-value]
