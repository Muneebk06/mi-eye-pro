"""Reports router: Class Held Report (CHR), Director remarks, Activity modules, and Student Alerts."""
from __future__ import annotations

import json
from datetime import date
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from ..deps import get_db, require_roles

router = APIRouter(prefix="/api/reports", tags=["reports"])

MAX_REMARK_LEN = 500


# --------------------------------------------------------------------------- #
# Pydantic schemas
# --------------------------------------------------------------------------- #
class DirectorRemarkRequest(BaseModel):
    text: str = Field(..., min_length=1)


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


def _parse_json(raw: Optional[str]) -> Any:
    if not raw:
        return None
    try:
        return json.loads(raw)
    except (ValueError, TypeError):
        return None


def _media_url(path: Optional[str]) -> Optional[str]:
    if not path:
        return None
    rel = path.strip().lstrip("/")
    return f"/media/{rel}" if rel else None


def _num(val: Any) -> Optional[float]:
    return float(val) if val is not None else None


def _build_activity_modules(r: Dict[str, Any]) -> List[Dict[str, Any]]:
    mob_st = r.get("mobile_status") or "nodata"
    mob_cnt = int(r["mobile_user_count"]) if r.get("mobile_user_count") is not None else None
    sit_st = r.get("sitting_status") or "nodata"
    sit_pct = _num(r.get("sitting_good_pct"))
    tt_st = r.get("teacher_tracking_status") or "nodata"
    board_pct = _num(r.get("board_usage_pct"))
    zones = _parse_json(r.get("teacher_zones_json"))

    if mob_st == "ready" and mob_cnt is not None:
        mob_chip = f"Mobile {mob_cnt}"
        mob_summary = f"{mob_cnt} student(s) seen using mobile phones"
    elif mob_st == "processing":
        mob_chip = "Mobile ..."
        mob_summary = "Processing. Results will appear shortly."
    else:
        mob_chip = "Mobile --"
        mob_summary = "No data captured for Mobile Usage."

    if sit_st == "ready" and sit_pct is not None:
        sit_chip = f"Sitting {round(sit_pct)}%"
        sit_summary = f"{sit_pct:.1f}% of students seated properly"
    elif sit_st == "processing":
        sit_chip = "Sitting ..."
        sit_summary = "Processing. Results will appear shortly."
    else:
        sit_chip = "Sitting --"
        sit_summary = "No data captured for Sitting."

    if tt_st == "ready" and board_pct is not None:
        tt_chip = f"Board {round(board_pct)}%"
        tt_summary = f"Teacher active at whiteboard for {board_pct:.1f}% of session"
    elif tt_st == "processing":
        tt_chip = "Board ..."
        tt_summary = "Processing. Results will appear shortly."
    else:
        tt_chip = "Board --"
        tt_summary = "No data captured for Teacher Tracking."

    return [
        {"name": "Mobile Usage", "status": mob_st, "metric_value": mob_cnt, "chip": mob_chip, "summary": mob_summary},
        {"name": "Sitting", "status": sit_st, "metric_value": sit_pct, "chip": sit_chip, "summary": sit_summary},
        {
            "name": "Teacher Tracking",
            "status": tt_st,
            "metric_value": board_pct,
            "chip": tt_chip,
            "summary": tt_summary,
            "zones": zones,
        },
    ]


CHR_SELECT = (
    "SELECT ls.session_id, ls.session_date, ls.scheduled_start, ls.scheduled_end, "
    "s.section_id, s.section_code, c.course_id, c.course_code, c.short_name, c.course_name, "
    "ls.teacher_id, t.full_name AS teacher_name, t.employee_no, "
    "v.venue_id, v.venue_code, v.venue_type, "
    "ls.session_state, ls.is_swapped, ls.schedule_remark, ls.ai_status, "
    "ls.held_status, ls.actual_time_in, ls.actual_time_out, "
    "ls.late_in_minutes, ls.early_out_minutes, ls.teacher_presence_pct, ls.chr_evidence_json, "
    "ls.mobile_status, ls.mobile_user_count, ls.sitting_status, ls.sitting_good_pct, "
    "ls.teacher_tracking_status, ls.board_usage_pct, ls.teacher_zones_json, ls.activity_details_json, "
    "ls.director_remark_text, ls.director_remark_by, dr.full_name AS director_remark_by_name, "
    "ls.director_remark_sent_at, ls.director_remark_status "
    "FROM dbo.lecture_sessions AS ls "
    "JOIN dbo.sections AS s ON s.section_id = ls.section_id "
    "JOIN dbo.courses AS c ON c.course_id = ls.course_id "
    "JOIN dbo.users AS t ON t.user_id = ls.teacher_id "
    "JOIN dbo.venues AS v ON v.venue_id = ls.venue_id "
    "LEFT JOIN dbo.users AS dr ON dr.user_id = ls.director_remark_by "
)


def _serialize_chr_row(r: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "session_id": int(r["session_id"]),
        "session_date": _fmt_date(r["session_date"]),
        "scheduled_start": _fmt_time(r["scheduled_start"]),
        "scheduled_end": _fmt_time(r["scheduled_end"]),
        "section_id": int(r["section_id"]),
        "section_code": r["section_code"],
        "course_id": int(r["course_id"]),
        "course_code": r["course_code"],
        "short_name": r["short_name"],
        "course_name": r["course_name"],
        "teacher_id": int(r["teacher_id"]),
        "teacher_name": r["teacher_name"],
        "employee_no": r["employee_no"],
        "venue_id": int(r["venue_id"]),
        "venue_code": r["venue_code"],
        "session_state": r["session_state"],
        "is_swapped": bool(r["is_swapped"]),
        "schedule_remark": r["schedule_remark"],
        "ai_status": r["ai_status"],
        "held_status": r["held_status"],
        "actual_time_in": _fmt_time(r["actual_time_in"]),
        "actual_time_out": _fmt_time(r["actual_time_out"]),
        "late_in_minutes": _num(r["late_in_minutes"]),
        "early_out_minutes": _num(r["early_out_minutes"]),
        "teacher_presence_pct": _num(r["teacher_presence_pct"]),
        "director_remark_text": r["director_remark_text"],
        "director_remark_by": int(r["director_remark_by"]) if r["director_remark_by"] is not None else None,
        "director_remark_by_name": r["director_remark_by_name"],
        "director_remark_sent_at": _fmt_date(r["director_remark_sent_at"]),
        "director_remark_status": r["director_remark_status"],
    }


# --------------------------------------------------------------------------- #
# Class Held Report (CHR) & Director Remarks
# --------------------------------------------------------------------------- #
@router.get("/chr")
def list_chr_reports(
    session_date: Optional[date] = Query(default=None, alias="date"),
    date_from: Optional[date] = Query(default=None),
    date_to: Optional[date] = Query(default=None),
    held_status: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    user: Dict[str, Any] = Depends(require_roles("director", "admin", "teacher")),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    clauses = ["v.venue_type NOT IN ('Online', 'Gate')", "ls.session_state <> 'Cancelled'"]
    params: Dict[str, Any] = {}

    if user["role"].lower() == "teacher":
        clauses.append("ls.teacher_id = :tid")
        params["tid"] = int(user["user_id"])
    if session_date is not None:
        clauses.append("ls.session_date = :d")
        params["d"] = session_date
    if date_from is not None:
        clauses.append("ls.session_date >= :dfrom")
        params["dfrom"] = date_from
    if date_to is not None:
        clauses.append("ls.session_date <= :dto")
        params["dto"] = date_to
    if held_status is not None and held_status.strip():
        clauses.append("LOWER(ISNULL(ls.held_status, '')) = :hs")
        params["hs"] = held_status.strip().lower()
    if search is not None and search.strip():
        clauses.append(
            "(LOWER(c.course_code) LIKE :q OR LOWER(c.short_name) LIKE :q OR LOWER(c.course_name) LIKE :q "
            "OR LOWER(t.full_name) LIKE :q OR LOWER(v.venue_code) LIKE :q OR LOWER(s.section_code) LIKE :q)"
        )
        params["q"] = f"%{search.strip().lower()}%"

    rows = db.execute(
        text(CHR_SELECT + "WHERE " + " AND ".join(clauses) + " ORDER BY ls.session_date DESC, ls.scheduled_start ASC"),
        params,
    ).mappings().all()
    return [_serialize_chr_row(dict(r)) for r in rows]


@router.get("/chr/{session_id}")
def get_chr_detail(
    session_id: int,
    user: Dict[str, Any] = Depends(require_roles("director", "admin", "teacher")),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    row = db.execute(text(CHR_SELECT + "WHERE ls.session_id = :sid"), {"sid": session_id}).mappings().first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lecture session not found")
    r = dict(row)
    if user["role"].lower() == "teacher" and int(r["teacher_id"]) != int(user["user_id"]):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Teachers can only view their own sessions")

    att_counts = db.execute(
        text(
            "SELECT "
            "SUM(CASE WHEN final_status = 'Present' THEN 1 ELSE 0 END) AS present_count, "
            "SUM(CASE WHEN final_status = 'Absent' THEN 1 ELSE 0 END) AS absent_count, "
            "COUNT(*) AS total_students "
            "FROM dbo.attendance WHERE session_id = :sid"
        ),
        {"sid": session_id},
    ).mappings().one()

    base = _serialize_chr_row(r)
    base["chr_evidence"] = _parse_json(r["chr_evidence_json"])
    base["attendance"] = {
        "present_count": int(att_counts["present_count"] or 0),
        "absent_count": int(att_counts["absent_count"] or 0),
        "total_students": int(att_counts["total_students"] or 0),
    }
    base["modules"] = _build_activity_modules(r)
    base["activity_details"] = _parse_json(r["activity_details_json"])
    base["director_remark"] = (
        {
            "text": r["director_remark_text"],
            "sent_by": int(r["director_remark_by"]) if r["director_remark_by"] is not None else None,
            "sent_by_name": r["director_remark_by_name"],
            "sent_at": _fmt_date(r["director_remark_sent_at"]),
            "status": r["director_remark_status"],
        }
        if r["director_remark_text"]
        else None
    )
    return base


@router.post("/chr/{session_id}/remark")
def send_director_remark(
    session_id: int,
    body: DirectorRemarkRequest,
    director: Dict[str, Any] = Depends(require_roles("director")),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    remark_clean = body.text.strip()
    if not remark_clean:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Remark text is required")
    if len(remark_clean) > MAX_REMARK_LEN:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Remark text must be at most {MAX_REMARK_LEN} characters",
        )

    sess = db.execute(
        text(
            "SELECT ls.session_id, ls.teacher_id, ls.session_date, c.short_name, s.section_code "
            "FROM dbo.lecture_sessions AS ls "
            "JOIN dbo.courses AS c ON c.course_id = ls.course_id "
            "JOIN dbo.sections AS s ON s.section_id = ls.section_id "
            "WHERE ls.session_id = :sid"
        ),
        {"sid": session_id},
    ).mappings().first()
    if sess is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lecture session not found")

    db.execute(
        text(
            "UPDATE dbo.lecture_sessions "
            "SET director_remark_text = :txt, director_remark_by = :did, "
            "director_remark_sent_at = SYSUTCDATETIME(), director_remark_status = 'delivered' "
            "WHERE session_id = :sid"
        ),
        {"txt": remark_clean, "did": int(director["user_id"]), "sid": session_id},
    )

    preview = remark_clean[:80] + ("..." if len(remark_clean) > 80 else "")
    db.execute(
        text(
            "INSERT INTO dbo.notifications (user_id, notice_type, title, body, ref_id, is_read) "
            "VALUES (:tid, 'remark', 'Director remark', :body, :ref, 0)"
        ),
        {
            "tid": int(sess["teacher_id"]),
            "body": f"Director remark on {sess['short_name']} - {sess['section_code']} ({_fmt_date(sess['session_date'])}): {preview}"[:500],
            "ref": session_id,
        },
    )
    db.commit()

    updated = db.execute(
        text(
            "SELECT director_remark_text, director_remark_by, director_remark_sent_at, director_remark_status "
            "FROM dbo.lecture_sessions WHERE session_id = :sid"
        ),
        {"sid": session_id},
    ).mappings().one()
    return {
        "session_id": session_id,
        "director_remark_text": updated["director_remark_text"],
        "director_remark_by": int(updated["director_remark_by"]),
        "director_remark_sent_at": _fmt_date(updated["director_remark_sent_at"]),
        "director_remark_status": updated["director_remark_status"],
    }


@router.patch("/chr/{session_id}/remark/seen")
def mark_remark_seen(
    session_id: int,
    teacher: Dict[str, Any] = Depends(require_roles("teacher")),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    sess = db.execute(
        text(
            "SELECT session_id, teacher_id, director_remark_text, director_remark_status "
            "FROM dbo.lecture_sessions WHERE session_id = :sid"
        ),
        {"sid": session_id},
    ).mappings().first()
    if sess is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lecture session not found")
    if int(sess["teacher_id"]) != int(teacher["user_id"]):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You can only acknowledge remarks on your own sessions")
    if not sess["director_remark_text"]:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No director remark exists on this session")

    db.execute(
        text("UPDATE dbo.lecture_sessions SET director_remark_status = 'seen' WHERE session_id = :sid"),
        {"sid": session_id},
    )
    db.commit()
    return {"session_id": session_id, "director_remark_status": "seen"}


# --------------------------------------------------------------------------- #
# Class Activity Reports (Mobile Usage, Sitting, Teacher Tracking)
# --------------------------------------------------------------------------- #
@router.get("/activity")
def list_activity_reports(
    session_date: Optional[date] = Query(default=None, alias="date"),
    date_from: Optional[date] = Query(default=None),
    date_to: Optional[date] = Query(default=None),
    search: Optional[str] = Query(default=None),
    user: Dict[str, Any] = Depends(require_roles("teacher", "admin", "director")),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    clauses = [
        "v.venue_type NOT IN ('Online', 'Gate')",
        "ls.session_state = 'Completed'",
        "(ls.held_status IS NULL OR ls.held_status <> 'Not Held')",
    ]
    params: Dict[str, Any] = {}

    if user["role"].lower() == "teacher":
        clauses.append("ls.teacher_id = :tid")
        params["tid"] = int(user["user_id"])
    if session_date is not None:
        clauses.append("ls.session_date = :d")
        params["d"] = session_date
    if date_from is not None:
        clauses.append("ls.session_date >= :dfrom")
        params["dfrom"] = date_from
    if date_to is not None:
        clauses.append("ls.session_date <= :dto")
        params["dto"] = date_to
    if search is not None and search.strip():
        clauses.append(
            "(LOWER(c.course_code) LIKE :q OR LOWER(c.short_name) LIKE :q OR LOWER(c.course_name) LIKE :q "
            "OR LOWER(t.full_name) LIKE :q OR LOWER(s.section_code) LIKE :q)"
        )
        params["q"] = f"%{search.strip().lower()}%"

    rows = db.execute(
        text(CHR_SELECT + "WHERE " + " AND ".join(clauses) + " ORDER BY ls.session_date DESC, ls.scheduled_start ASC"),
        params,
    ).mappings().all()

    out: List[Dict[str, Any]] = []
    for row in rows:
        r = dict(row)
        out.append(
            {
                "session_id": int(r["session_id"]),
                "session_date": _fmt_date(r["session_date"]),
                "scheduled_start": _fmt_time(r["scheduled_start"]),
                "scheduled_end": _fmt_time(r["scheduled_end"]),
                "actual_time_in": _fmt_time(r["actual_time_in"]),
                "section_id": int(r["section_id"]),
                "section_code": r["section_code"],
                "course_id": int(r["course_id"]),
                "course_code": r["course_code"],
                "short_name": r["short_name"],
                "course_name": r["course_name"],
                "teacher_id": int(r["teacher_id"]),
                "teacher_name": r["teacher_name"],
                "venue_code": r["venue_code"],
                "schedule_remark": r["schedule_remark"],
                "ai_status": r["ai_status"],
                "mobile_status": r["mobile_status"] or "nodata",
                "mobile_user_count": int(r["mobile_user_count"]) if r["mobile_user_count"] is not None else None,
                "sitting_status": r["sitting_status"] or "nodata",
                "sitting_good_pct": _num(r["sitting_good_pct"]),
                "teacher_tracking_status": r["teacher_tracking_status"] or "nodata",
                "board_usage_pct": _num(r["board_usage_pct"]),
                "teacher_zones": _parse_json(r["teacher_zones_json"]),
                "activity_details": _parse_json(r["activity_details_json"]),
                "modules": _build_activity_modules(r),
            }
        )
    return out


# --------------------------------------------------------------------------- #
# Student Alerts (Mobile / Bunk / Gate Entry)
# --------------------------------------------------------------------------- #
@router.get("/alerts")
def list_alerts(
    event_type: Optional[str] = Query(default=None),
    is_resolved: Optional[bool] = Query(default=None),
    user: Dict[str, Any] = Depends(require_roles("teacher", "admin", "director")),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    clauses: List[str] = []
    params: Dict[str, Any] = {}

    if user["role"].lower() == "teacher":
        clauses.append("ls.teacher_id = :tid")
        params["tid"] = int(user["user_id"])
    if event_type is not None and event_type.strip():
        clauses.append("LOWER(sa.event_type) = :et")
        params["et"] = event_type.strip().lower()
    if is_resolved is not None:
        clauses.append("sa.is_resolved = :res")
        params["res"] = 1 if is_resolved else 0

    where_sql = ("WHERE " + " AND ".join(clauses) + " ") if clauses else ""
    rows = db.execute(
        text(
            "SELECT sa.alert_id, sa.event_type, sa.student_id, stu.full_name AS student_name, stu.arid_no, "
            "sa.session_id, ls.session_date, ls.scheduled_start, "
            "c.course_id, c.course_code, c.short_name, c.course_name, "
            "COALESCE(s_ls.section_code, s_stu.section_code) AS section_code, "
            "COALESCE(v_ls.venue_code, v_cam.venue_code) AS venue_code, "
            "sa.camera_id, sa.detected_at, sa.confidence, sa.snapshot_path, sa.details, sa.is_resolved "
            "FROM dbo.student_alerts AS sa "
            "LEFT JOIN dbo.users AS stu ON stu.user_id = sa.student_id "
            "LEFT JOIN dbo.sections AS s_stu ON s_stu.section_id = stu.section_id "
            "LEFT JOIN dbo.lecture_sessions AS ls ON ls.session_id = sa.session_id "
            "LEFT JOIN dbo.sections AS s_ls ON s_ls.section_id = ls.section_id "
            "LEFT JOIN dbo.courses AS c ON c.course_id = ls.course_id "
            "LEFT JOIN dbo.venues AS v_ls ON v_ls.venue_id = ls.venue_id "
            "LEFT JOIN dbo.cameras AS cam ON cam.camera_id = sa.camera_id "
            "LEFT JOIN dbo.venues AS v_cam ON v_cam.venue_id = cam.venue_id "
            + where_sql
            + "ORDER BY sa.detected_at DESC, sa.alert_id DESC"
        ),
        params,
    ).mappings().all()

    return [
        {
            "alert_id": int(r["alert_id"]),
            "event_type": r["event_type"],
            "student_id": int(r["student_id"]) if r["student_id"] is not None else None,
            "student_name": r["student_name"],
            "arid_no": r["arid_no"],
            "session_id": int(r["session_id"]) if r["session_id"] is not None else None,
            "session_date": _fmt_date(r["session_date"]),
            "scheduled_start": _fmt_time(r["scheduled_start"]),
            "course_id": int(r["course_id"]) if r["course_id"] is not None else None,
            "course_code": r["course_code"],
            "short_name": r["short_name"],
            "course_name": r["course_name"],
            "section_code": r["section_code"],
            "venue_code": r["venue_code"],
            "camera_id": int(r["camera_id"]) if r["camera_id"] is not None else None,
            "detected_at": _fmt_date(r["detected_at"]),
            "confidence": _num(r["confidence"]),
            "snapshot_path": r["snapshot_path"],
            "snapshot_url": _media_url(r["snapshot_path"]),
            "details": r["details"],
            "is_resolved": bool(r["is_resolved"]),
        }
        for r in rows
    ]


@router.patch("/alerts/{alert_id}/resolve")
def resolve_alert(
    alert_id: int,
    user: Dict[str, Any] = Depends(require_roles("teacher", "admin")),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    row = db.execute(
        text(
            "SELECT sa.alert_id, sa.session_id, ls.teacher_id "
            "FROM dbo.student_alerts AS sa "
            "LEFT JOIN dbo.lecture_sessions AS ls ON ls.session_id = sa.session_id "
            "WHERE sa.alert_id = :aid"
        ),
        {"aid": alert_id},
    ).mappings().first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Alert not found")
    if user["role"].lower() == "teacher":
        if row["teacher_id"] is None or int(row["teacher_id"]) != int(user["user_id"]):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You can only resolve alerts for your own sessions")

    db.execute(text("UPDATE dbo.student_alerts SET is_resolved = 1 WHERE alert_id = :aid"), {"aid": alert_id})
    db.commit()
    return {"alert_id": alert_id, "is_resolved": True}
