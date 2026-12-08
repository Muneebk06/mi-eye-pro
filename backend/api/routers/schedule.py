"""Schedule router: dated sessions, teacher home summary, venue/time swaps, free slots, and rescheduling."""
from __future__ import annotations

from datetime import date, datetime, time
from typing import Any, Dict, List, Optional, Set

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from ..deps import get_current_user, get_db, require_roles

router = APIRouter(prefix="/api/schedule", tags=["schedule"])


# --------------------------------------------------------------------------- #
# Pydantic schemas
# --------------------------------------------------------------------------- #
class SwapCreateRequest(BaseModel):
    change_type: str = Field(..., min_length=1)  # venue | time
    from_session_id: int
    to_session_id: int


class SwapRespondRequest(BaseModel):
    decision: str = Field(..., min_length=1)  # accepted | declined


class RescheduleRequest(BaseModel):
    session_id: int
    target_date: date
    target_start: time
    target_end: time
    target_venue_id: int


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


SESSION_SELECT = (
    "SELECT ls.session_id, ls.slot_id, ls.section_id, s.section_code, "
    "ls.course_id, c.course_code, c.short_name, c.course_name, "
    "ls.teacher_id, t.full_name AS teacher_name, t.employee_no, "
    "ls.venue_id, v.venue_code, v.venue_type, "
    "ls.original_venue_id, ov.venue_code AS original_venue_code, "
    "ls.session_date, ls.scheduled_start, ls.scheduled_end, "
    "ls.original_date, ls.original_start, ls.original_end, "
    "ls.session_state, ls.is_swapped, ls.schedule_remark, "
    "ls.held_status, ls.actual_time_in, ls.actual_time_out, ls.ai_status "
    "FROM dbo.lecture_sessions AS ls "
    "JOIN dbo.sections AS s ON s.section_id = ls.section_id "
    "JOIN dbo.courses AS c ON c.course_id = ls.course_id "
    "JOIN dbo.users AS t ON t.user_id = ls.teacher_id "
    "JOIN dbo.venues AS v ON v.venue_id = ls.venue_id "
    "LEFT JOIN dbo.venues AS ov ON ov.venue_id = ls.original_venue_id "
)


def _serialize_session(r: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "session_id": int(r["session_id"]),
        "slot_id": int(r["slot_id"]) if r["slot_id"] is not None else None,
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
        "venue_type": r["venue_type"],
        "is_online": str(r["venue_type"]).lower() == "online",
        "original_venue_id": int(r["original_venue_id"]) if r["original_venue_id"] is not None else None,
        "original_venue_code": r["original_venue_code"],
        "session_date": _fmt_date(r["session_date"]),
        "scheduled_start": _fmt_time(r["scheduled_start"]),
        "scheduled_end": _fmt_time(r["scheduled_end"]),
        "original_date": _fmt_date(r["original_date"]),
        "original_start": _fmt_time(r["original_start"]),
        "original_end": _fmt_time(r["original_end"]),
        "session_state": r["session_state"],
        "is_swapped": bool(r["is_swapped"]),
        "schedule_remark": r["schedule_remark"],
        "held_status": r["held_status"],
        "actual_time_in": _fmt_time(r["actual_time_in"]),
        "actual_time_out": _fmt_time(r["actual_time_out"]),
        "ai_status": r["ai_status"],
    }


def _fetch_session(db: Session, session_id: int) -> Optional[Dict[str, Any]]:
    row = db.execute(text(SESSION_SELECT + "WHERE ls.session_id = :sid"), {"sid": session_id}).mappings().first()
    return dict(row) if row is not None else None


def _has_conflict(
    db: Session,
    target_date: date,
    start_t: time,
    end_t: time,
    venue_id: Optional[int] = None,
    teacher_id: Optional[int] = None,
    section_id: Optional[int] = None,
    exclude_session_ids: Optional[List[int]] = None,
) -> Optional[str]:
    """Return a conflict reason string if venue, teacher, or section overlaps, else None."""
    excl = exclude_session_ids or []
    excl_clause = ""
    params: Dict[str, Any] = {"d": target_date, "st": start_t, "en": end_t}
    if excl:
        ph = ", ".join(f":ex{i}" for i in range(len(excl)))
        excl_clause = f" AND session_id NOT IN ({ph})"
        for i, sid in enumerate(excl):
            params[f"ex{i}"] = sid

    base = (
        "SELECT TOP 1 session_id FROM dbo.lecture_sessions "
        "WHERE session_date = :d AND session_state <> 'Cancelled' "
        "AND scheduled_start < :en AND scheduled_end > :st" + excl_clause
    )
    if venue_id is not None:
        hit = db.execute(text(base + " AND venue_id = :vid"), {**params, "vid": venue_id}).scalar_one_or_none()
        if hit is not None:
            return "Selected venue is already booked in that time slot"
    if teacher_id is not None:
        hit = db.execute(text(base + " AND teacher_id = :tid"), {**params, "tid": teacher_id}).scalar_one_or_none()
        if hit is not None:
            return "Teacher already has another class in that time slot"
    if section_id is not None:
        hit = db.execute(text(base + " AND section_id = :sec"), {**params, "sec": section_id}).scalar_one_or_none()
        if hit is not None:
            return "Section already has another class in that time slot"
    return None


def _notify_section_students(db: Session, section_ids: Set[int], notice_type: str, title: str, body: str, ref_id: Optional[int]) -> None:
    recipients: Set[int] = set()
    for sec_id in section_ids:
        rows = db.execute(
            text("SELECT user_id FROM dbo.users WHERE role = 'student' AND is_active = 1 AND section_id = :sid"),
            {"sid": sec_id},
        ).scalars().all()
        recipients.update(int(u) for u in rows)
    for uid in sorted(recipients):
        db.execute(
            text(
                "INSERT INTO dbo.notifications (user_id, notice_type, title, body, ref_id, is_read) "
                "VALUES (:uid, :nt, :title, :body, :ref, 0)"
            ),
            {"uid": uid, "nt": notice_type, "title": title, "body": body[:500], "ref": ref_id},
        )


def _fetch_swap_detail(db: Session, change_id: int, viewer_user_id: Optional[int] = None) -> Optional[Dict[str, Any]]:
    row = db.execute(
        text(
            "SELECT sc.change_id, sc.change_type, sc.from_session_id, sc.to_session_id, "
            "sc.requested_by, req.full_name AS requested_by_name, "
            "sc.target_teacher_id, tgt.full_name AS target_teacher_name, "
            "sc.target_date, sc.target_start, sc.target_end, "
            "sc.from_venue_id, fv.venue_code AS from_venue_code, "
            "sc.target_venue_id, tv.venue_code AS target_venue_code, "
            "sc.status, sc.created_at, sc.decided_at "
            "FROM dbo.schedule_changes AS sc "
            "JOIN dbo.users AS req ON req.user_id = sc.requested_by "
            "LEFT JOIN dbo.users AS tgt ON tgt.user_id = sc.target_teacher_id "
            "LEFT JOIN dbo.venues AS fv ON fv.venue_id = sc.from_venue_id "
            "LEFT JOIN dbo.venues AS tv ON tv.venue_id = sc.target_venue_id "
            "WHERE sc.change_id = :cid"
        ),
        {"cid": change_id},
    ).mappings().first()
    if row is None:
        return None
    r = dict(row)
    from_sess = _fetch_session(db, int(r["from_session_id"]))
    to_sess = _fetch_session(db, int(r["to_session_id"])) if r["to_session_id"] is not None else None
    direction = None
    if viewer_user_id is not None:
        if int(r["requested_by"]) == int(viewer_user_id):
            direction = "sent"
        elif r["target_teacher_id"] is not None and int(r["target_teacher_id"]) == int(viewer_user_id):
            direction = "received"
    return {
        "change_id": int(r["change_id"]),
        "change_type": r["change_type"],
        "status": r["status"],
        "direction": direction,
        "from_session_id": int(r["from_session_id"]),
        "to_session_id": int(r["to_session_id"]) if r["to_session_id"] is not None else None,
        "requested_by": int(r["requested_by"]),
        "requested_by_name": r["requested_by_name"],
        "target_teacher_id": int(r["target_teacher_id"]) if r["target_teacher_id"] is not None else None,
        "target_teacher_name": r["target_teacher_name"],
        "target_date": _fmt_date(r["target_date"]),
        "target_start": _fmt_time(r["target_start"]),
        "target_end": _fmt_time(r["target_end"]),
        "from_venue_id": int(r["from_venue_id"]) if r["from_venue_id"] is not None else None,
        "from_venue_code": r["from_venue_code"],
        "target_venue_id": int(r["target_venue_id"]) if r["target_venue_id"] is not None else None,
        "target_venue_code": r["target_venue_code"],
        "created_at": _fmt_date(r["created_at"]),
        "decided_at": _fmt_date(r["decided_at"]),
        "from_session": _serialize_session(from_sess) if from_sess else None,
        "to_session": _serialize_session(to_sess) if to_sess else None,
    }


# --------------------------------------------------------------------------- #
# Sessions & Teacher Today
# --------------------------------------------------------------------------- #
@router.get("/sessions")
def list_sessions(
    session_date: Optional[date] = Query(default=None, alias="date"),
    date_from: Optional[date] = Query(default=None),
    date_to: Optional[date] = Query(default=None),
    section_id: Optional[int] = Query(default=None),
    teacher_id: Optional[int] = Query(default=None),
    held_status: Optional[str] = Query(default=None),
    session_state: Optional[str] = Query(default=None),
    user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    clauses: List[str] = []
    params: Dict[str, Any] = {}

    role = user["role"].lower()
    if role == "teacher":
        clauses.append("ls.teacher_id = :own_tid")
        params["own_tid"] = int(user["user_id"])
    elif role == "student":
        if user["section_id"] is None:
            return []
        clauses.append("ls.section_id = :own_sid")
        params["own_sid"] = int(user["section_id"])
    else:
        if section_id is not None:
            clauses.append("ls.section_id = :sec_id")
            params["sec_id"] = section_id
        if teacher_id is not None:
            clauses.append("ls.teacher_id = :tid")
            params["tid"] = teacher_id

    if role == "teacher" and section_id is not None:
        clauses.append("ls.section_id = :sec_id")
        params["sec_id"] = section_id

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
    if session_state is not None and session_state.strip():
        clauses.append("LOWER(ls.session_state) = :ss")
        params["ss"] = session_state.strip().lower()

    where_sql = ("WHERE " + " AND ".join(clauses) + " ") if clauses else ""
    rows = db.execute(
        text(SESSION_SELECT + where_sql + "ORDER BY ls.session_date ASC, ls.scheduled_start ASC"),
        params,
    ).mappings().all()
    return [_serialize_session(dict(r)) for r in rows]


@router.get("/teacher/today")
def teacher_today(
    teacher: Dict[str, Any] = Depends(require_roles("teacher")),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    tid = int(teacher["user_id"])
    today = date.today()
    now_time = datetime.now().time().replace(microsecond=0)

    today_rows = db.execute(
        text(
            SESSION_SELECT
            + "WHERE ls.teacher_id = :tid AND ls.session_date = :today AND ls.session_state <> 'Cancelled' "
            "ORDER BY ls.scheduled_start ASC"
        ),
        {"tid": tid, "today": today},
    ).mappings().all()
    today_sessions = [_serialize_session(dict(r)) for r in today_rows]

    next_row = db.execute(
        text(
            SESSION_SELECT
            + "WHERE ls.teacher_id = :tid AND ls.session_state IN ('Scheduled', 'Rescheduled') "
            "AND (ls.session_date > :today OR (ls.session_date = :today AND ls.scheduled_start > :now_t)) "
            "ORDER BY ls.session_date ASC, ls.scheduled_start ASC"
        ),
        {"tid": tid, "today": today, "now_t": now_time},
    ).mappings().first()
    next_upcoming = _serialize_session(dict(next_row)) if next_row is not None else None

    pending_disputes = db.execute(
        text(
            "SELECT COUNT(*) FROM dbo.disputes AS d "
            "JOIN dbo.attendance AS a ON a.attendance_id = d.attendance_id "
            "JOIN dbo.lecture_sessions AS ls ON ls.session_id = a.session_id "
            "WHERE ls.teacher_id = :tid AND d.status = 'pending'"
        ),
        {"tid": tid},
    ).scalar_one()

    pending_swaps = db.execute(
        text(
            "SELECT COUNT(*) FROM dbo.schedule_changes "
            "WHERE target_teacher_id = :tid AND status = 'pending' AND change_type IN ('venue', 'time')"
        ),
        {"tid": tid},
    ).scalar_one()

    unread_notifications = db.execute(
        text("SELECT COUNT(*) FROM dbo.notifications WHERE user_id = :tid AND is_read = 0"),
        {"tid": tid},
    ).scalar_one()

    active_alerts = db.execute(
        text(
            "SELECT COUNT(*) FROM dbo.student_alerts AS sa "
            "JOIN dbo.lecture_sessions AS ls ON ls.session_id = sa.session_id "
            "WHERE ls.teacher_id = :tid AND sa.is_resolved = 0 AND sa.event_type IN ('mobile', 'bunk', 'proxy')"
        ),
        {"tid": tid},
    ).scalar_one()

    return {
        "date": today.isoformat(),
        "today_sessions": today_sessions,
        "next_upcoming": next_upcoming,
        "badges": {
            "pending_disputes": int(pending_disputes),
            "pending_swaps": int(pending_swaps),
            "unread_notifications": int(unread_notifications),
            "active_alerts": int(active_alerts),
        },
    }


# --------------------------------------------------------------------------- #
# Swaps (Venue & Time)
# --------------------------------------------------------------------------- #
@router.get("/swap-candidates")
def get_swap_candidates(
    session_id: int = Query(...),
    kind: str = Query(default="venue"),
    teacher: Dict[str, Any] = Depends(require_roles("teacher")),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    kind_clean = kind.strip().lower()
    if kind_clean not in {"venue", "time"}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="kind must be 'venue' or 'time'")

    src = _fetch_session(db, session_id)
    if src is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lecture session not found")
    if int(src["teacher_id"]) != int(teacher["user_id"]):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You can only swap your own sessions")
    if src["session_state"] in {"Completed", "Cancelled"}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Only upcoming sessions can be swapped")
    if str(src["venue_type"]).lower() == "online":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Online sessions cannot be swapped")

    today = date.today()
    if kind_clean == "venue":
        rows = db.execute(
            text(
                SESSION_SELECT
                + "WHERE ls.teacher_id <> :tid AND ls.session_state IN ('Scheduled', 'Rescheduled') "
                "AND v.venue_type NOT IN ('Online', 'Gate') "
                "AND ls.session_date = :d AND ls.scheduled_start = :st AND ls.venue_id <> :vid "
                "ORDER BY v.venue_code ASC"
            ),
            {
                "tid": int(teacher["user_id"]),
                "d": src["session_date"],
                "st": src["scheduled_start"],
                "vid": int(src["venue_id"]),
            },
        ).mappings().all()
        return [_serialize_session(dict(r)) for r in rows]

    # Time swap: other teachers' upcoming physical sessions that don't cause schedule clashes
    rows = db.execute(
        text(
            SESSION_SELECT
            + "WHERE ls.teacher_id <> :tid AND ls.session_state IN ('Scheduled', 'Rescheduled') "
            "AND v.venue_type NOT IN ('Online', 'Gate') "
            "AND ls.session_date >= :today "
            "AND NOT (ls.session_date = :d AND ls.scheduled_start = :st) "
            "ORDER BY CASE WHEN ls.session_date = :d THEN 0 ELSE 1 END, ls.session_date ASC, ls.scheduled_start ASC"
        ),
        {
            "tid": int(teacher["user_id"]),
            "today": today,
            "d": src["session_date"],
            "st": src["scheduled_start"],
        },
    ).mappings().all()

    eligible: List[Dict[str, Any]] = []
    for r in rows:
        cand = dict(r)
        excl = [int(src["session_id"]), int(cand["session_id"])]
        # Verify moving src -> cand's slot and cand -> src's slot causes no teacher/section conflicts
        c1 = _has_conflict(
            db, cand["session_date"], cand["scheduled_start"], cand["scheduled_end"],
            teacher_id=int(src["teacher_id"]), section_id=int(src["section_id"]), exclude_session_ids=excl,
        )
        c2 = _has_conflict(
            db, src["session_date"], src["scheduled_start"], src["scheduled_end"],
            teacher_id=int(cand["teacher_id"]), section_id=int(cand["section_id"]), exclude_session_ids=excl,
        )
        if not c1 and not c2:
            eligible.append(_serialize_session(cand))
    return eligible


@router.post("/swaps", status_code=status.HTTP_201_CREATED)
def create_swap_request(
    body: SwapCreateRequest,
    teacher: Dict[str, Any] = Depends(require_roles("teacher")),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    ctype = body.change_type.strip().lower()
    if ctype not in {"venue", "time"}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="change_type must be 'venue' or 'time'")
    if body.from_session_id == body.to_session_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot swap a session with itself")

    src = _fetch_session(db, body.from_session_id)
    tgt = _fetch_session(db, body.to_session_id)
    if src is None or tgt is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="One or both lecture sessions were not found")
    if int(src["teacher_id"]) != int(teacher["user_id"]):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="from_session_id must belong to the logged-in teacher")
    if int(tgt["teacher_id"]) == int(teacher["user_id"]):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Target session must belong to another teacher")
    if src["session_state"] in {"Completed", "Cancelled"} or tgt["session_state"] in {"Completed", "Cancelled"}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Both sessions must be upcoming (not Completed or Cancelled)")
    if str(src["venue_type"]).lower() == "online" or str(tgt["venue_type"]).lower() == "online":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Online sessions cannot be swapped")

    dup = db.execute(
        text(
            "SELECT TOP 1 change_id FROM dbo.schedule_changes "
            "WHERE from_session_id = :fs AND to_session_id = :ts AND status = 'pending'"
        ),
        {"fs": body.from_session_id, "ts": body.to_session_id},
    ).scalar_one_or_none()
    if dup is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="A pending swap request already exists for these sessions")

    change_id = db.execute(
        text(
            "INSERT INTO dbo.schedule_changes "
            "(change_type, from_session_id, to_session_id, requested_by, target_teacher_id, "
            "target_date, target_start, target_end, from_venue_id, target_venue_id, status, decided_at) "
            "OUTPUT INSERTED.change_id "
            "VALUES (:ct, :fs, :ts, :req, :tgt, :td, :tst, :ten, :fv, :tv, 'pending', NULL)"
        ),
        {
            "ct": ctype,
            "fs": int(src["session_id"]),
            "ts": int(tgt["session_id"]),
            "req": int(teacher["user_id"]),
            "tgt": int(tgt["teacher_id"]),
            "td": tgt["session_date"],
            "tst": tgt["scheduled_start"],
            "ten": tgt["scheduled_end"],
            "fv": int(src["venue_id"]),
            "tv": int(tgt["venue_id"]),
        },
    ).scalar_one()

    if ctype == "venue":
        msg = (
            f"{teacher['full_name']} requested a venue swap on {_fmt_date(src['session_date'])}: "
            f"{src['venue_code']} <-> {tgt['venue_code']} ({src['course_code']} / {tgt['course_code']})."
        )
    else:
        msg = (
            f"{teacher['full_name']} requested a time swap: {src['course_code']} ({_fmt_date(src['session_date'])} "
            f"{_fmt_time(src['scheduled_start'])}) <-> {tgt['course_code']} ({_fmt_date(tgt['session_date'])} "
            f"{_fmt_time(tgt['scheduled_start'])})."
        )

    db.execute(
        text(
            "INSERT INTO dbo.notifications (user_id, notice_type, title, body, ref_id, is_read) "
            "VALUES (:uid, 'swap', 'Swap request', :body, :ref, 0)"
        ),
        {"uid": int(tgt["teacher_id"]), "body": msg[:500], "ref": int(change_id)},
    )
    db.commit()
    return _fetch_swap_detail(db, int(change_id), viewer_user_id=int(teacher["user_id"]))  # type: ignore[return-value]


@router.get("/swaps")
def list_swaps(
    swap_status: Optional[str] = Query(default=None, alias="status"),
    user: Dict[str, Any] = Depends(require_roles("teacher", "admin", "director")),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    clauses: List[str] = []
    params: Dict[str, Any] = {}

    if user["role"].lower() == "teacher":
        clauses.append("(sc.requested_by = :uid OR sc.target_teacher_id = :uid)")
        params["uid"] = int(user["user_id"])
    if swap_status is not None and swap_status.strip():
        clauses.append("LOWER(sc.status) = :st")
        params["st"] = swap_status.strip().lower()

    where_sql = ("WHERE " + " AND ".join(clauses) + " ") if clauses else ""
    ids = db.execute(
        text(f"SELECT sc.change_id FROM dbo.schedule_changes AS sc {where_sql}ORDER BY sc.created_at DESC"),
        params,
    ).scalars().all()

    viewer = int(user["user_id"]) if user["role"].lower() == "teacher" else None
    out: List[Dict[str, Any]] = []
    for cid in ids:
        item = _fetch_swap_detail(db, int(cid), viewer_user_id=viewer)
        if item is not None:
            out.append(item)
    return out


@router.patch("/swaps/{change_id}/respond")
def respond_to_swap(
    change_id: int,
    body: SwapRespondRequest,
    teacher: Dict[str, Any] = Depends(require_roles("teacher")),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    decision = body.decision.strip().lower()
    if decision not in {"accepted", "declined"}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="decision must be 'accepted' or 'declined'")

    sc = db.execute(
        text("SELECT * FROM dbo.schedule_changes WHERE change_id = :cid"),
        {"cid": change_id},
    ).mappings().first()
    if sc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Swap request not found")
    if sc["change_type"] not in {"venue", "time"} or sc["to_session_id"] is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Only venue or time swaps can be responded to")
    if sc["target_teacher_id"] is None or int(sc["target_teacher_id"]) != int(teacher["user_id"]):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only the target teacher can respond to this swap")
    if sc["status"] != "pending":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Swap request is already {sc['status']}")

    src = _fetch_session(db, int(sc["from_session_id"]))
    tgt = _fetch_session(db, int(sc["to_session_id"]))
    if src is None or tgt is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Linked lecture sessions no longer exist")

    if decision == "accepted":
        if sc["change_type"] == "venue":
            src_remark = f"Venue swapped from {src['venue_code']} to {tgt['venue_code']}"
            tgt_remark = f"Venue swapped from {tgt['venue_code']} to {src['venue_code']}"
            db.execute(
                text(
                    "UPDATE dbo.lecture_sessions "
                    "SET original_venue_id = COALESCE(original_venue_id, venue_id), "
                    "venue_id = :new_vid, is_swapped = 1, schedule_remark = :rem "
                    "WHERE session_id = :sid"
                ),
                {"new_vid": int(tgt["venue_id"]), "rem": src_remark, "sid": int(src["session_id"])},
            )
            db.execute(
                text(
                    "UPDATE dbo.lecture_sessions "
                    "SET original_venue_id = COALESCE(original_venue_id, venue_id), "
                    "venue_id = :new_vid, is_swapped = 1, schedule_remark = :rem "
                    "WHERE session_id = :sid"
                ),
                {"new_vid": int(src["venue_id"]), "rem": tgt_remark, "sid": int(tgt["session_id"])},
            )
            stu_msg = (
                f"Venue swap on {_fmt_date(src['session_date'])}: {src['course_code']} ({src['section_code']}) -> "
                f"{tgt['venue_code']}; {tgt['course_code']} ({tgt['section_code']}) -> {src['venue_code']}."
            )
        else:
            # Time swap: swap date, start, end, and venue on both dated lecture_sessions
            src_remark = f"Time swapped to {_fmt_date(tgt['session_date'])} {_fmt_time(tgt['scheduled_start'])} in {tgt['venue_code']}"
            tgt_remark = f"Time swapped to {_fmt_date(src['session_date'])} {_fmt_time(src['scheduled_start'])} in {src['venue_code']}"
            db.execute(
                text(
                    "UPDATE dbo.lecture_sessions "
                    "SET original_venue_id = COALESCE(original_venue_id, venue_id), "
                    "original_date = COALESCE(original_date, session_date), "
                    "original_start = COALESCE(original_start, scheduled_start), "
                    "original_end = COALESCE(original_end, scheduled_end), "
                    "session_date = :nd, scheduled_start = :nst, scheduled_end = :nen, "
                    "venue_id = :nvid, is_swapped = 1, schedule_remark = :rem "
                    "WHERE session_id = :sid"
                ),
                {
                    "nd": tgt["session_date"], "nst": tgt["scheduled_start"], "nen": tgt["scheduled_end"],
                    "nvid": int(tgt["venue_id"]), "rem": src_remark, "sid": int(src["session_id"]),
                },
            )
            db.execute(
                text(
                    "UPDATE dbo.lecture_sessions "
                    "SET original_venue_id = COALESCE(original_venue_id, venue_id), "
                    "original_date = COALESCE(original_date, session_date), "
                    "original_start = COALESCE(original_start, scheduled_start), "
                    "original_end = COALESCE(original_end, scheduled_end), "
                    "session_date = :nd, scheduled_start = :nst, scheduled_end = :nen, "
                    "venue_id = :nvid, is_swapped = 1, schedule_remark = :rem "
                    "WHERE session_id = :sid"
                ),
                {
                    "nd": src["session_date"], "nst": src["scheduled_start"], "nen": src["scheduled_end"],
                    "nvid": int(src["venue_id"]), "rem": tgt_remark, "sid": int(tgt["session_id"]),
                },
            )
            stu_msg = (
                f"Time swap applied: {src['course_code']} ({src['section_code']}) moved to {_fmt_date(tgt['session_date'])} "
                f"{_fmt_time(tgt['scheduled_start'])} ({tgt['venue_code']}); {tgt['course_code']} ({tgt['section_code']}) "
                f"moved to {_fmt_date(src['session_date'])} {_fmt_time(src['scheduled_start'])} ({src['venue_code']})."
            )

        _notify_section_students(
            db,
            {int(src["section_id"]), int(tgt["section_id"])},
            "change",
            "Timetable Change",
            stu_msg,
            change_id,
        )

    db.execute(
        text("UPDATE dbo.schedule_changes SET status = :st, decided_at = SYSUTCDATETIME() WHERE change_id = :cid"),
        {"st": decision, "cid": change_id},
    )

    db.execute(
        text(
            "INSERT INTO dbo.notifications (user_id, notice_type, title, body, ref_id, is_read) "
            "VALUES (:uid, 'swap', :title, :body, :ref, 0)"
        ),
        {
            "uid": int(sc["requested_by"]),
            "title": f"Swap {decision}",
            "body": f"{teacher['full_name']} {decision} your {sc['change_type']} swap request.",
            "ref": change_id,
        },
    )
    db.commit()
    return _fetch_swap_detail(db, change_id, viewer_user_id=int(teacher["user_id"]))  # type: ignore[return-value]


# --------------------------------------------------------------------------- #
# Free Slots & Reschedule Not Held Session
# --------------------------------------------------------------------------- #
@router.get("/free-slots")
def get_free_slots(
    target_date: date = Query(..., alias="date"),
    start_time: time = Query(...),
    end_time: time = Query(...),
    _teacher: Dict[str, Any] = Depends(require_roles("teacher")),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    if end_time <= start_time:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="end_time must be after start_time")

    rows = db.execute(
        text(
            "SELECT v.venue_id, v.venue_code, v.venue_type "
            "FROM dbo.venues AS v "
            "WHERE v.is_active = 1 AND v.venue_type NOT IN ('Online', 'Gate') "
            "AND NOT EXISTS ("
            "    SELECT 1 FROM dbo.lecture_sessions AS ls "
            "    WHERE ls.venue_id = v.venue_id AND ls.session_date = :d "
            "    AND ls.session_state <> 'Cancelled' "
            "    AND ls.scheduled_start < :en AND ls.scheduled_end > :st"
            ") "
            "ORDER BY v.venue_code"
        ),
        {"d": target_date, "st": start_time, "en": end_time},
    ).mappings().all()
    return [
        {"venue_id": int(r["venue_id"]), "venue_code": r["venue_code"], "venue_type": r["venue_type"]}
        for r in rows
    ]


@router.post("/reschedule")
def reschedule_session(
    body: RescheduleRequest,
    teacher: Dict[str, Any] = Depends(require_roles("teacher")),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    if body.target_end <= body.target_start:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="target_end must be after target_start")

    sess = _fetch_session(db, body.session_id)
    if sess is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lecture session not found")
    if int(sess["teacher_id"]) != int(teacher["user_id"]):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You can only reschedule your own sessions")
    if sess["held_status"] != "Not Held":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only sessions with held_status = 'Not Held' can be rescheduled",
        )

    venue = db.execute(
        text("SELECT venue_id, venue_code, venue_type, is_active FROM dbo.venues WHERE venue_id = :vid"),
        {"vid": body.target_venue_id},
    ).mappings().first()
    if venue is None or not venue["is_active"]:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Target venue not found or inactive")
    if str(venue["venue_type"]).lower() in {"online", "gate"}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Target venue must be a physical classroom or lab")

    conflict = _has_conflict(
        db,
        body.target_date,
        body.target_start,
        body.target_end,
        venue_id=body.target_venue_id,
        teacher_id=int(sess["teacher_id"]),
        section_id=int(sess["section_id"]),
        exclude_session_ids=[int(sess["session_id"])],
    )
    if conflict:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=conflict)

    change_id = db.execute(
        text(
            "INSERT INTO dbo.schedule_changes "
            "(change_type, from_session_id, to_session_id, requested_by, target_teacher_id, "
            "target_date, target_start, target_end, from_venue_id, target_venue_id, status, decided_at) "
            "OUTPUT INSERTED.change_id "
            "VALUES ('reschedule', :sid, NULL, :tid, :tid, :td, :tst, :ten, :fv, :tv, 'applied', SYSUTCDATETIME())"
        ),
        {
            "sid": int(sess["session_id"]),
            "tid": int(teacher["user_id"]),
            "td": body.target_date,
            "tst": body.target_start,
            "ten": body.target_end,
            "fv": int(sess["venue_id"]),
            "tv": body.target_venue_id,
        },
    ).scalar_one()

    remark = f"Rescheduled from {_fmt_date(sess['session_date'])} {_fmt_time(sess['scheduled_start'])} ({sess['venue_code']})"
    db.execute(
        text(
            "UPDATE dbo.lecture_sessions "
            "SET original_venue_id = COALESCE(original_venue_id, venue_id), "
            "original_date = COALESCE(original_date, session_date), "
            "original_start = COALESCE(original_start, scheduled_start), "
            "original_end = COALESCE(original_end, scheduled_end), "
            "session_date = :td, scheduled_start = :tst, scheduled_end = :ten, "
            "venue_id = :tv, session_state = 'Rescheduled', schedule_remark = :rem "
            "WHERE session_id = :sid"
        ),
        {
            "td": body.target_date,
            "tst": body.target_start,
            "ten": body.target_end,
            "tv": body.target_venue_id,
            "rem": remark,
            "sid": int(sess["session_id"]),
        },
    )

    note_body = (
        f"{sess['course_code']} ({sess['section_code']}) rescheduled to {body.target_date.isoformat()} "
        f"{_fmt_time(body.target_start)} in {venue['venue_code']}."
    )
    _notify_section_students(db, {int(sess["section_id"])}, "change", "Lecture Rescheduled", note_body, int(change_id))

    director_ids = db.execute(
        text("SELECT user_id FROM dbo.users WHERE role = 'director' AND is_active = 1")
    ).scalars().all()
    for did in director_ids:
        db.execute(
            text(
                "INSERT INTO dbo.notifications (user_id, notice_type, title, body, ref_id, is_read) "
                "VALUES (:uid, 'change', 'Lecture Rescheduled', :body, :ref, 0)"
            ),
            {"uid": int(did), "body": note_body[:500], "ref": int(change_id)},
        )

    db.commit()
    updated_sess = _fetch_session(db, int(sess["session_id"]))
    return {
        "change": _fetch_swap_detail(db, int(change_id), viewer_user_id=int(teacher["user_id"])),
        "session": _serialize_session(updated_sess) if updated_sess else None,
    }
