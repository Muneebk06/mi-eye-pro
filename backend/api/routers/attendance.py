"""Attendance router: student summary/history, archive, session details, overrides, shortage, and admin analytics.

Single authoritative status rule: every endpoint computes attendance from
dbo.attendance.final_status so Teacher overrides and approved Disputes are
immediately reflected across Student, Teacher, Admin, and Director views.
"""
from __future__ import annotations

import json
from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from ..deps import get_current_user, get_db, require_roles

router = APIRouter(prefix="/api/attendance", tags=["attendance"])

SHORTAGE_THRESHOLD = 75.0


# --------------------------------------------------------------------------- #
# Pydantic schemas
# --------------------------------------------------------------------------- #
class OverrideRequest(BaseModel):
    final_status: str = Field(..., min_length=1)


class BulkShortageAlertRequest(BaseModel):
    section_id: Optional[int] = None
    course_id: Optional[int] = None
    student_ids: Optional[List[int]] = None


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _calc_attendance_stats(attended: int, total: int) -> Tuple[float, bool, int]:
    """Compute (pct, is_shortage, classes_needed). 75.0% exact is safe."""
    if total <= 0:
        return 0.0, False, 0
    pct = round(100.0 * attended / total, 2)
    is_shortage = pct < SHORTAGE_THRESHOLD
    classes_needed = max(0, 3 * total - 4 * attended) if is_shortage else 0
    return pct, is_shortage, classes_needed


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


def _parse_json_any(raw: Optional[str]) -> Any:
    if not raw:
        return None
    try:
        return json.loads(raw)
    except (ValueError, TypeError):
        return None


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


def _serialize_capture(r: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "capture_id": int(r["capture_id"]),
        "session_id": int(r["session_id"]),
        "camera_id": int(r["camera_id"]) if r["camera_id"] is not None else None,
        "capture_index": int(r["capture_index"]),
        "captured_at": _fmt_time(r["captured_at"]),
        "frame_image_path": r["frame_image_path"],
        "frame_image_url": _media_url(r["frame_image_path"]),
        "annotated_image_path": r["annotated_image_path"],
        "annotated_image_url": _media_url(r["annotated_image_path"]),
        "detections": _parse_json_any(r["detections_json"]),
    }


def _fetch_captures_by_sessions(db: Session, session_ids: List[int]) -> Dict[int, List[Dict[str, Any]]]:
    if not session_ids:
        return {}
    unique_ids = sorted(set(int(s) for s in session_ids))
    placeholders = ", ".join(f":s{i}" for i in range(len(unique_ids)))
    params = {f"s{i}": sid for i, sid in enumerate(unique_ids)}
    rows = db.execute(
        text(
            "SELECT capture_id, session_id, camera_id, capture_index, captured_at, "
            "frame_image_path, annotated_image_path, detections_json "
            f"FROM dbo.session_captures WHERE session_id IN ({placeholders}) "
            "ORDER BY session_id, capture_index"
        ),
        params,
    ).mappings().all()
    grouped: Dict[int, List[Dict[str, Any]]] = {sid: [] for sid in unique_ids}
    for r in rows:
        grouped[int(r["session_id"])].append(_serialize_capture(dict(r)))
    return grouped


def _resolve_student_id(user: Dict[str, Any], requested_student_id: Optional[int], db: Session) -> int:
    role = user["role"].lower()
    if role == "student":
        if requested_student_id is not None and int(requested_student_id) != int(user["user_id"]):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Students can only view their own attendance",
            )
        return int(user["user_id"])

    if requested_student_id is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="student_id query parameter is required for non-student roles",
        )
    exists = db.execute(
        text("SELECT user_id FROM dbo.users WHERE user_id = :uid AND role = 'student'"),
        {"uid": requested_student_id},
    ).scalar_one_or_none()
    if exists is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Student not found")
    return int(exists)


def _query_shortage_rows(
    db: Session,
    user: Dict[str, Any],
    section_id: Optional[int] = None,
    course_id: Optional[int] = None,
    search: Optional[str] = None,
    student_ids: Optional[List[int]] = None,
) -> List[Dict[str, Any]]:
    clauses = ["u.role = 'student'", "u.is_active = 1", "ls.session_state <> 'Cancelled'"]
    params: Dict[str, Any] = {}

    if user["role"].lower() == "teacher":
        clauses.append("ls.teacher_id = :tid")
        params["tid"] = int(user["user_id"])
    if section_id is not None:
        clauses.append("u.section_id = :section_id")
        params["section_id"] = section_id
    if course_id is not None:
        clauses.append("c.course_id = :course_id")
        params["course_id"] = course_id
    if search is not None and search.strip():
        clauses.append("(LOWER(u.full_name) LIKE :q OR LOWER(ISNULL(u.arid_no, '')) LIKE :q)")
        params["q"] = f"%{search.strip().lower()}%"

    rows = db.execute(
        text(
            "SELECT u.user_id AS student_id, u.full_name, u.arid_no, "
            "s.section_id, s.section_code, "
            "c.course_id, c.course_code, c.short_name, c.course_name, "
            "SUM(CASE WHEN a.final_status = 'Present' THEN 1 ELSE 0 END) AS attended, "
            "COUNT(*) AS total "
            "FROM dbo.attendance AS a "
            "JOIN dbo.users AS u ON u.user_id = a.student_id "
            "LEFT JOIN dbo.sections AS s ON s.section_id = u.section_id "
            "JOIN dbo.lecture_sessions AS ls ON ls.session_id = a.session_id "
            "JOIN dbo.courses AS c ON c.course_id = ls.course_id "
            "WHERE " + " AND ".join(clauses) + " "
            "GROUP BY u.user_id, u.full_name, u.arid_no, s.section_id, s.section_code, "
            "c.course_id, c.course_code, c.short_name, c.course_name"
        ),
        params,
    ).mappings().all()

    allowed_students = set(int(x) for x in student_ids) if student_ids else None
    out: List[Dict[str, Any]] = []
    for r in rows:
        sid = int(r["student_id"])
        if allowed_students is not None and sid not in allowed_students:
            continue
        attended = int(r["attended"] or 0)
        total = int(r["total"] or 0)
        pct, is_shortage, classes_needed = _calc_attendance_stats(attended, total)
        if not is_shortage:
            continue
        out.append(
            {
                "student_id": sid,
                "full_name": r["full_name"],
                "arid_no": r["arid_no"],
                "section_id": int(r["section_id"]) if r["section_id"] is not None else None,
                "section_code": r["section_code"],
                "course_id": int(r["course_id"]),
                "course_code": r["course_code"],
                "short_name": r["short_name"],
                "course_name": r["course_name"],
                "attended": attended,
                "total": total,
                "pct": pct,
                "is_shortage": True,
                "classes_needed": classes_needed,
            }
        )

    out.sort(key=lambda item: (item["pct"], item["full_name"], item["course_code"]))
    return out


# --------------------------------------------------------------------------- #
# Student Summary & History
# --------------------------------------------------------------------------- #
@router.get("/student/summary")
def student_attendance_summary(
    student_id: Optional[int] = Query(default=None),
    user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    target_id = _resolve_student_id(user, student_id, db)

    stu = db.execute(
        text(
            "SELECT u.user_id, u.full_name, u.arid_no, u.section_id, s.section_code "
            "FROM dbo.users AS u LEFT JOIN dbo.sections AS s ON s.section_id = u.section_id "
            "WHERE u.user_id = :uid"
        ),
        {"uid": target_id},
    ).mappings().one()

    rows = db.execute(
        text(
            "SELECT c.course_id, c.course_code, c.short_name, c.course_name, "
            "SUM(CASE WHEN a.final_status = 'Present' THEN 1 ELSE 0 END) AS attended, "
            "COUNT(*) AS total "
            "FROM dbo.attendance AS a "
            "JOIN dbo.lecture_sessions AS ls ON ls.session_id = a.session_id "
            "JOIN dbo.courses AS c ON c.course_id = ls.course_id "
            "WHERE a.student_id = :uid AND ls.session_state <> 'Cancelled' "
            "GROUP BY c.course_id, c.course_code, c.short_name, c.course_name "
            "ORDER BY c.course_code"
        ),
        {"uid": target_id},
    ).mappings().all()

    courses: List[Dict[str, Any]] = []
    overall_attended = 0
    overall_total = 0
    for r in rows:
        attended = int(r["attended"] or 0)
        total = int(r["total"] or 0)
        overall_attended += attended
        overall_total += total
        pct, is_shortage, classes_needed = _calc_attendance_stats(attended, total)
        courses.append(
            {
                "course_id": int(r["course_id"]),
                "course_code": r["course_code"],
                "short_name": r["short_name"],
                "course_name": r["course_name"],
                "attended": attended,
                "total": total,
                "pct": pct,
                "is_shortage": is_shortage,
                "classes_needed": classes_needed,
            }
        )

    ov_pct, ov_shortage, ov_needed = _calc_attendance_stats(overall_attended, overall_total)
    return {
        "student_id": int(stu["user_id"]),
        "full_name": stu["full_name"],
        "arid_no": stu["arid_no"],
        "section_id": int(stu["section_id"]) if stu["section_id"] is not None else None,
        "section_code": stu["section_code"],
        "overall": {
            "attended": overall_attended,
            "total": overall_total,
            "pct": ov_pct,
            "is_shortage": ov_shortage,
            "classes_needed": ov_needed,
        },
        "courses": courses,
    }


@router.get("/student/history")
def student_attendance_history(
    student_id: Optional[int] = Query(default=None),
    course_id: Optional[int] = Query(default=None),
    attendance_status: Optional[str] = Query(default=None, alias="status"),
    user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    target_id = _resolve_student_id(user, student_id, db)

    clauses = ["a.student_id = :uid", "ls.session_state <> 'Cancelled'"]
    params: Dict[str, Any] = {"uid": target_id}
    if course_id is not None:
        clauses.append("ls.course_id = :cid")
        params["cid"] = course_id
    if attendance_status is not None and attendance_status.strip():
        clauses.append("LOWER(a.final_status) = :st")
        params["st"] = attendance_status.strip().lower()

    rows = db.execute(
        text(
            "SELECT a.attendance_id, a.session_id, ls.session_date, ls.scheduled_start, ls.scheduled_end, "
            "c.course_id, c.course_code, c.short_name, c.course_name, "
            "t.full_name AS teacher_name, v.venue_code, "
            "a.detected_count, a.total_captures, a.auto_status, a.final_status, a.is_override, "
            "a.detected_indexes_json, "
            "d.dispute_id, d.reason AS dispute_reason, d.evidence_photo_path, "
            "d.status AS dispute_status, d.teacher_comment, d.submitted_at, d.decided_at "
            "FROM dbo.attendance AS a "
            "JOIN dbo.lecture_sessions AS ls ON ls.session_id = a.session_id "
            "JOIN dbo.courses AS c ON c.course_id = ls.course_id "
            "JOIN dbo.users AS t ON t.user_id = ls.teacher_id "
            "JOIN dbo.venues AS v ON v.venue_id = ls.venue_id "
            "LEFT JOIN dbo.disputes AS d ON d.attendance_id = a.attendance_id "
            "WHERE " + " AND ".join(clauses) + " "
            "ORDER BY ls.session_date DESC, ls.scheduled_start DESC"
        ),
        params,
    ).mappings().all()

    captures_map = _fetch_captures_by_sessions(db, [int(r["session_id"]) for r in rows])

    result: List[Dict[str, Any]] = []
    for r in rows:
        dispute = None
        if r["dispute_id"] is not None:
            dispute = {
                "dispute_id": int(r["dispute_id"]),
                "reason": r["dispute_reason"],
                "evidence_photo_path": r["evidence_photo_path"],
                "evidence_photo_url": _media_url(r["evidence_photo_path"]),
                "has_photo": bool(r["evidence_photo_path"]),
                "status": r["dispute_status"],
                "teacher_comment": r["teacher_comment"],
                "submitted_at": _fmt_date(r["submitted_at"]),
                "decided_at": _fmt_date(r["decided_at"]),
            }
        sid = int(r["session_id"])
        result.append(
            {
                "attendance_id": int(r["attendance_id"]),
                "session_id": sid,
                "session_date": _fmt_date(r["session_date"]),
                "scheduled_start": _fmt_time(r["scheduled_start"]),
                "scheduled_end": _fmt_time(r["scheduled_end"]),
                "course_id": int(r["course_id"]),
                "course_code": r["course_code"],
                "short_name": r["short_name"],
                "course_name": r["course_name"],
                "teacher_name": r["teacher_name"],
                "venue_code": r["venue_code"],
                "detected_count": int(r["detected_count"]),
                "total_captures": int(r["total_captures"]),
                "auto_status": r["auto_status"],
                "final_status": r["final_status"],
                "is_override": bool(r["is_override"]),
                "detected_indexes": _parse_json_list(r["detected_indexes_json"]),
                "dispute": dispute,
                "captures": captures_map.get(sid, []),
            }
        )
    return result


# --------------------------------------------------------------------------- #
# Class Archive, Session Detail & Teacher Override
# --------------------------------------------------------------------------- #
@router.get("/archive")
def attendance_archive(
    section_id: Optional[int] = Query(default=None),
    course_id: Optional[int] = Query(default=None),
    date_from: Optional[date] = Query(default=None),
    date_to: Optional[date] = Query(default=None),
    user: Dict[str, Any] = Depends(require_roles("teacher", "admin", "director")),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    clauses = [
        "ls.session_state = 'Completed'",
        "v.venue_type <> 'Online'",
        "(ls.held_status IS NULL OR ls.held_status <> 'Not Held')",
    ]
    params: Dict[str, Any] = {}

    if user["role"].lower() == "teacher":
        clauses.append("ls.teacher_id = :tid")
        params["tid"] = int(user["user_id"])
    if section_id is not None:
        clauses.append("ls.section_id = :sid")
        params["sid"] = section_id
    if course_id is not None:
        clauses.append("ls.course_id = :cid")
        params["cid"] = course_id
    if date_from is not None:
        clauses.append("ls.session_date >= :dfrom")
        params["dfrom"] = date_from
    if date_to is not None:
        clauses.append("ls.session_date <= :dto")
        params["dto"] = date_to

    rows = db.execute(
        text(
            "SELECT ls.session_id, ls.session_date, ls.scheduled_start, ls.scheduled_end, "
            "ls.held_status, ls.schedule_remark, "
            "s.section_id, s.section_code, "
            "c.course_id, c.course_code, c.short_name, c.course_name, "
            "t.user_id AS teacher_id, t.full_name AS teacher_name, "
            "v.venue_id, v.venue_code, "
            "SUM(CASE WHEN a.final_status = 'Present' THEN 1 ELSE 0 END) AS present_count, "
            "SUM(CASE WHEN a.final_status = 'Absent' THEN 1 ELSE 0 END) AS absent_count, "
            "COUNT(a.attendance_id) AS total_students "
            "FROM dbo.lecture_sessions AS ls "
            "JOIN dbo.sections AS s ON s.section_id = ls.section_id "
            "JOIN dbo.courses AS c ON c.course_id = ls.course_id "
            "JOIN dbo.users AS t ON t.user_id = ls.teacher_id "
            "JOIN dbo.venues AS v ON v.venue_id = ls.venue_id "
            "LEFT JOIN dbo.attendance AS a ON a.session_id = ls.session_id "
            "WHERE " + " AND ".join(clauses) + " "
            "GROUP BY ls.session_id, ls.session_date, ls.scheduled_start, ls.scheduled_end, "
            "ls.held_status, ls.schedule_remark, s.section_id, s.section_code, "
            "c.course_id, c.course_code, c.short_name, c.course_name, "
            "t.user_id, t.full_name, v.venue_id, v.venue_code "
            "ORDER BY ls.session_date DESC, ls.scheduled_start DESC"
        ),
        params,
    ).mappings().all()

    return [
        {
            "session_id": int(r["session_id"]),
            "session_date": _fmt_date(r["session_date"]),
            "scheduled_start": _fmt_time(r["scheduled_start"]),
            "scheduled_end": _fmt_time(r["scheduled_end"]),
            "held_status": r["held_status"],
            "schedule_remark": r["schedule_remark"],
            "section_id": int(r["section_id"]),
            "section_code": r["section_code"],
            "course_id": int(r["course_id"]),
            "course_code": r["course_code"],
            "short_name": r["short_name"],
            "course_name": r["course_name"],
            "teacher_id": int(r["teacher_id"]),
            "teacher_name": r["teacher_name"],
            "venue_id": int(r["venue_id"]),
            "venue_code": r["venue_code"],
            "present_count": int(r["present_count"] or 0),
            "absent_count": int(r["absent_count"] or 0),
            "total_students": int(r["total_students"] or 0),
        }
        for r in rows
    ]


@router.get("/sessions/{session_id}")
def session_attendance_detail(
    session_id: int,
    user: Dict[str, Any] = Depends(require_roles("teacher", "admin", "director")),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    sess = db.execute(
        text(
            "SELECT ls.session_id, ls.session_date, ls.scheduled_start, ls.scheduled_end, "
            "ls.session_state, ls.held_status, ls.schedule_remark, ls.teacher_id, "
            "s.section_id, s.section_code, "
            "c.course_id, c.course_code, c.short_name, c.course_name, "
            "t.full_name AS teacher_name, v.venue_id, v.venue_code "
            "FROM dbo.lecture_sessions AS ls "
            "JOIN dbo.sections AS s ON s.section_id = ls.section_id "
            "JOIN dbo.courses AS c ON c.course_id = ls.course_id "
            "JOIN dbo.users AS t ON t.user_id = ls.teacher_id "
            "JOIN dbo.venues AS v ON v.venue_id = ls.venue_id "
            "WHERE ls.session_id = :sid"
        ),
        {"sid": session_id},
    ).mappings().first()

    if sess is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lecture session not found")
    if user["role"].lower() == "teacher" and int(sess["teacher_id"]) != int(user["user_id"]):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Teachers can only access their own sessions",
        )

    captures_map = _fetch_captures_by_sessions(db, [session_id])

    att_rows = db.execute(
        text(
            "SELECT a.attendance_id, a.student_id, u.full_name, u.arid_no, "
            "a.detected_count, a.total_captures, a.auto_status, a.final_status, "
            "a.is_override, a.override_by, a.detected_indexes_json, a.updated_at "
            "FROM dbo.attendance AS a "
            "JOIN dbo.users AS u ON u.user_id = a.student_id "
            "WHERE a.session_id = :sid ORDER BY u.full_name"
        ),
        {"sid": session_id},
    ).mappings().all()

    students = [
        {
            "attendance_id": int(r["attendance_id"]),
            "student_id": int(r["student_id"]),
            "full_name": r["full_name"],
            "arid_no": r["arid_no"],
            "detected_count": int(r["detected_count"]),
            "total_captures": int(r["total_captures"]),
            "auto_status": r["auto_status"],
            "final_status": r["final_status"],
            "is_override": bool(r["is_override"]),
            "override_by": int(r["override_by"]) if r["override_by"] is not None else None,
            "detected_indexes": _parse_json_list(r["detected_indexes_json"]),
            "updated_at": _fmt_date(r["updated_at"]),
        }
        for r in att_rows
    ]
    present_count = sum(1 for s in students if s["final_status"] == "Present")

    return {
        "session": {
            "session_id": int(sess["session_id"]),
            "session_date": _fmt_date(sess["session_date"]),
            "scheduled_start": _fmt_time(sess["scheduled_start"]),
            "scheduled_end": _fmt_time(sess["scheduled_end"]),
            "session_state": sess["session_state"],
            "held_status": sess["held_status"],
            "schedule_remark": sess["schedule_remark"],
            "section_id": int(sess["section_id"]),
            "section_code": sess["section_code"],
            "course_id": int(sess["course_id"]),
            "course_code": sess["course_code"],
            "short_name": sess["short_name"],
            "course_name": sess["course_name"],
            "teacher_id": int(sess["teacher_id"]),
            "teacher_name": sess["teacher_name"],
            "venue_id": int(sess["venue_id"]),
            "venue_code": sess["venue_code"],
            "present_count": present_count,
            "absent_count": len(students) - present_count,
            "total_students": len(students),
        },
        "can_edit": user["role"].lower() == "teacher",
        "captures": captures_map.get(session_id, []),
        "students": students,
    }


@router.patch("/{attendance_id}/override")
def override_attendance(
    attendance_id: int,
    body: OverrideRequest,
    teacher: Dict[str, Any] = Depends(require_roles("teacher")),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    norm = body.final_status.strip().capitalize()
    if norm not in {"Present", "Absent"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="final_status must be 'Present' or 'Absent'",
        )

    row = db.execute(
        text(
            "SELECT a.attendance_id, a.session_id, a.student_id, ls.teacher_id "
            "FROM dbo.attendance AS a "
            "JOIN dbo.lecture_sessions AS ls ON ls.session_id = a.session_id "
            "WHERE a.attendance_id = :aid"
        ),
        {"aid": attendance_id},
    ).mappings().first()

    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Attendance record not found")
    if int(row["teacher_id"]) != int(teacher["user_id"]):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You can only override attendance for your own lecture sessions",
        )

    db.execute(
        text(
            "UPDATE dbo.attendance "
            "SET final_status = :fs, is_override = 1, override_by = :uid, updated_at = SYSUTCDATETIME() "
            "WHERE attendance_id = :aid"
        ),
        {"fs": norm, "uid": int(teacher["user_id"]), "aid": attendance_id},
    )
    db.commit()

    updated = db.execute(
        text(
            "SELECT attendance_id, session_id, student_id, detected_count, total_captures, "
            "auto_status, final_status, is_override, override_by, detected_indexes_json, updated_at "
            "FROM dbo.attendance WHERE attendance_id = :aid"
        ),
        {"aid": attendance_id},
    ).mappings().one()

    return {
        "attendance_id": int(updated["attendance_id"]),
        "session_id": int(updated["session_id"]),
        "student_id": int(updated["student_id"]),
        "detected_count": int(updated["detected_count"]),
        "total_captures": int(updated["total_captures"]),
        "auto_status": updated["auto_status"],
        "final_status": updated["final_status"],
        "is_override": bool(updated["is_override"]),
        "override_by": int(updated["override_by"]) if updated["override_by"] is not None else None,
        "detected_indexes": _parse_json_list(updated["detected_indexes_json"]),
        "updated_at": _fmt_date(updated["updated_at"]),
    }


# --------------------------------------------------------------------------- #
# Shortage & Bulk Alert
# --------------------------------------------------------------------------- #
@router.get("/shortage")
def attendance_shortage(
    section_id: Optional[int] = Query(default=None),
    course_id: Optional[int] = Query(default=None),
    search: Optional[str] = Query(default=None),
    user: Dict[str, Any] = Depends(require_roles("teacher", "admin", "director")),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    return _query_shortage_rows(db, user, section_id=section_id, course_id=course_id, search=search)


@router.post("/shortage/bulk-alert")
def send_shortage_bulk_alert(
    body: Optional[BulkShortageAlertRequest] = None,
    user: Dict[str, Any] = Depends(require_roles("admin", "teacher")),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    req = body or BulkShortageAlertRequest()
    shortage_rows = _query_shortage_rows(
        db,
        user,
        section_id=req.section_id,
        course_id=req.course_id,
        student_ids=req.student_ids,
    )

    by_student: Dict[int, List[Dict[str, Any]]] = {}
    for item in shortage_rows:
        by_student.setdefault(item["student_id"], []).append(item)

    notified_ids: List[int] = []
    for sid, items in sorted(by_student.items()):
        summary = ", ".join(f"{it['course_code']} ({it['pct']}%)" for it in items[:4])
        extra = f" and {len(items) - 4} more" if len(items) > 4 else ""
        msg = f"Your attendance is below 75% in: {summary}{extra}. Attend upcoming classes to recover."
        db.execute(
            text(
                "INSERT INTO dbo.notifications (user_id, notice_type, title, body, ref_id, is_read) "
                "VALUES (:uid, 'shortage', 'Attendance Shortage Warning', :body, NULL, 0)"
            ),
            {"uid": sid, "body": msg[:500]},
        )
        notified_ids.append(sid)

    db.commit()
    return {"notified_count": len(notified_ids), "student_ids": notified_ids}


# --------------------------------------------------------------------------- #
# Admin Attendance List & Analytics
# --------------------------------------------------------------------------- #
@router.get("/admin/list")
def admin_attendance_list(
    section_id: Optional[int] = Query(default=None),
    course_id: Optional[int] = Query(default=None),
    date_from: Optional[date] = Query(default=None),
    date_to: Optional[date] = Query(default=None),
    shortage_only: bool = Query(default=False),
    search: Optional[str] = Query(default=None),
    _admin: Dict[str, Any] = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    clauses = ["u.role = 'student'", "u.is_active = 1", "ls.session_state <> 'Cancelled'"]
    params: Dict[str, Any] = {}

    if section_id is not None:
        clauses.append("u.section_id = :sid")
        params["sid"] = section_id
    if course_id is not None:
        clauses.append("ls.course_id = :cid")
        params["cid"] = course_id
    if date_from is not None:
        clauses.append("ls.session_date >= :dfrom")
        params["dfrom"] = date_from
    if date_to is not None:
        clauses.append("ls.session_date <= :dto")
        params["dto"] = date_to
    if search is not None and search.strip():
        clauses.append("(LOWER(u.full_name) LIKE :q OR LOWER(ISNULL(u.arid_no, '')) LIKE :q)")
        params["q"] = f"%{search.strip().lower()}%"

    rows = db.execute(
        text(
            "SELECT u.user_id AS student_id, u.full_name, u.arid_no, "
            "s.section_id, s.section_code, "
            "SUM(CASE WHEN a.final_status = 'Present' THEN 1 ELSE 0 END) AS attended, "
            "COUNT(*) AS total "
            "FROM dbo.attendance AS a "
            "JOIN dbo.users AS u ON u.user_id = a.student_id "
            "LEFT JOIN dbo.sections AS s ON s.section_id = u.section_id "
            "JOIN dbo.lecture_sessions AS ls ON ls.session_id = a.session_id "
            "WHERE " + " AND ".join(clauses) + " "
            "GROUP BY u.user_id, u.full_name, u.arid_no, s.section_id, s.section_code"
        ),
        params,
    ).mappings().all()

    out: List[Dict[str, Any]] = []
    for r in rows:
        attended = int(r["attended"] or 0)
        total = int(r["total"] or 0)
        pct, is_shortage, classes_needed = _calc_attendance_stats(attended, total)
        if shortage_only and not is_shortage:
            continue
        out.append(
            {
                "student_id": int(r["student_id"]),
                "full_name": r["full_name"],
                "arid_no": r["arid_no"],
                "section_id": int(r["section_id"]) if r["section_id"] is not None else None,
                "section_code": r["section_code"],
                "attended": attended,
                "total": total,
                "pct": pct,
                "is_shortage": is_shortage,
                "classes_needed": classes_needed,
            }
        )

    out.sort(key=lambda x: (x["pct"], x["full_name"]))
    return out


@router.get("/admin/analytics")
def admin_attendance_analytics(
    section_id: Optional[int] = Query(default=None),
    admin: Dict[str, Any] = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    sec_clause = " AND ls.section_id = :sid" if section_id is not None else ""
    params: Dict[str, Any] = {"sid": section_id} if section_id is not None else {}

    # 1. All attendance records in scope for overall + weekly trend
    att_rows = db.execute(
        text(
            "SELECT ls.session_date, a.final_status, ls.section_id, s.section_code, "
            "c.course_id, c.course_code, c.short_name, c.course_name "
            "FROM dbo.attendance AS a "
            "JOIN dbo.lecture_sessions AS ls ON ls.session_id = a.session_id "
            "JOIN dbo.sections AS s ON s.section_id = ls.section_id "
            "JOIN dbo.courses AS c ON c.course_id = ls.course_id "
            "JOIN dbo.users AS u ON u.user_id = a.student_id "
            f"WHERE u.is_active = 1 AND ls.session_state <> 'Cancelled'{sec_clause}"
        ),
        params,
    ).mappings().all()

    overall_attended = 0
    overall_total = 0
    week_buckets: Dict[date, List[int]] = {}
    course_buckets: Dict[int, Dict[str, Any]] = {}
    section_buckets: Dict[int, Dict[str, Any]] = {}

    for r in att_rows:
        is_present = 1 if r["final_status"] == "Present" else 0
        overall_attended += is_present
        overall_total += 1

        d = r["session_date"]
        if isinstance(d, date):
            monday = d - timedelta(days=d.weekday())
            wb = week_buckets.setdefault(monday, [0, 0])
            wb[0] += is_present
            wb[1] += 1

        cid = int(r["course_id"])
        cb = course_buckets.setdefault(
            cid,
            {
                "course_id": cid,
                "course_code": r["course_code"],
                "short_name": r["short_name"],
                "course_name": r["course_name"],
                "attended": 0,
                "total": 0,
            },
        )
        cb["attended"] += is_present
        cb["total"] += 1

        sid = int(r["section_id"])
        sb = section_buckets.setdefault(
            sid,
            {
                "section_id": sid,
                "section_code": r["section_code"],
                "attended": 0,
                "total": 0,
            },
        )
        sb["attended"] += is_present
        sb["total"] += 1

    overall_pct, _, _ = _calc_attendance_stats(overall_attended, overall_total)

    weekly_trend = []
    for idx, monday in enumerate(sorted(week_buckets.keys()), start=1):
        att, tot = week_buckets[monday]
        pct, _, _ = _calc_attendance_stats(att, tot)
        weekly_trend.append(
            {
                "week_start": monday.isoformat(),
                "label": f"W{idx}",
                "attended": att,
                "total": tot,
                "pct": pct,
            }
        )

    by_course = []
    for cb in sorted(course_buckets.values(), key=lambda x: x["course_code"]):
        pct, _, _ = _calc_attendance_stats(cb["attended"], cb["total"])
        by_course.append({**cb, "pct": pct})

    shortage_rows = _query_shortage_rows(db, admin, section_id=section_id)
    shortage_by_section: Dict[int, int] = {}
    for sr in shortage_rows:
        if sr["section_id"] is not None:
            shortage_by_section[sr["section_id"]] = shortage_by_section.get(sr["section_id"], 0) + 1

    stu_counts = {
        int(r["section_id"]): int(r["cnt"])
        for r in db.execute(
            text(
                "SELECT section_id, COUNT(*) AS cnt FROM dbo.users "
                "WHERE role = 'student' AND is_active = 1 AND section_id IS NOT NULL "
                "GROUP BY section_id"
            )
        ).mappings().all()
    }

    by_section = []
    for sb in sorted(section_buckets.values(), key=lambda x: x["section_code"]):
        pct, _, _ = _calc_attendance_stats(sb["attended"], sb["total"])
        by_section.append(
            {
                **sb,
                "pct": pct,
                "total_students": stu_counts.get(sb["section_id"], 0),
                "shortage_count": shortage_by_section.get(sb["section_id"], 0),
            }
        )

    # Classes held % (physical completed sessions)
    sess_stats = db.execute(
        text(
            "SELECT "
            "SUM(CASE WHEN ls.held_status IS NOT NULL AND ls.held_status <> 'Not Held' THEN 1 ELSE 0 END) AS held, "
            "COUNT(*) AS total "
            "FROM dbo.lecture_sessions AS ls "
            "JOIN dbo.venues AS v ON v.venue_id = ls.venue_id "
            f"WHERE ls.session_state = 'Completed' AND v.venue_type <> 'Online'{sec_clause}"
        ),
        params,
    ).mappings().one()
    held_cnt = int(sess_stats["held"] or 0)
    sess_tot = int(sess_stats["total"] or 0)
    classes_held_pct = round(100.0 * held_cnt / sess_tot, 2) if sess_tot > 0 else 0.0

    total_students = db.execute(
        text(
            "SELECT COUNT(*) FROM dbo.users WHERE role = 'student' AND is_active = 1"
            + (" AND section_id = :sid" if section_id is not None else "")
        ),
        params,
    ).scalar_one()

    return {
        "overall_attendance_pct": overall_pct,
        "classes_held_pct": classes_held_pct,
        "total_students": int(total_students),
        "total_shortage_count": len(shortage_rows),
        "unique_shortage_students": len({r["student_id"] for r in shortage_rows}),
        "weekly_trend": weekly_trend,
        "by_course": by_course,
        "by_section": by_section,
        "shortage_rows": shortage_rows,
    }
