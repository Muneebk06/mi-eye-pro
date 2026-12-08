"""Timetable router: active slots listing, Excel timetable upload, and upload history."""
from __future__ import annotations

import io
import re
from datetime import date, datetime, time, timedelta
from typing import Any, Dict, List, Optional, Set, Tuple

import openpyxl
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy import text
from sqlalchemy.orm import Session

from ..deps import get_current_user, get_db, require_roles

router = APIRouter(prefix="/api/timetable", tags=["timetable"])

DAY_NAMES = {1: "Mon", 2: "Tue", 3: "Wed", 4: "Thu", 5: "Fri", 6: "Sat", 7: "Sun"}
DAY_LOOKUP = {
    "1": 1, "mon": 1, "monday": 1,
    "2": 2, "tue": 2, "tues": 2, "tuesday": 2,
    "3": 3, "wed": 3, "wednesday": 3,
    "4": 4, "thu": 4, "thur": 4, "thurs": 4, "thursday": 4,
    "5": 5, "fri": 5, "friday": 5,
    "6": 6, "sat": 6, "saturday": 6,
    "7": 7, "sun": 7, "sunday": 7,
}

HEADER_ALIASES = {
    "day": {"day", "dayofweek", "weekday", "days"},
    "start": {"start", "starttime", "from", "fromtime", "begin"},
    "end": {"end", "endtime", "to", "totime", "finish"},
    "time_range": {"time", "slot", "timeslot", "timing", "timings"},
    "section": {"section", "sectioncode", "class", "discipline"},
    "course_code": {"coursecode", "code", "subjectcode"},
    "course_name": {"coursename", "course", "subject", "subjectname", "title"},
    "teacher": {"teacher", "teachername", "instructor", "faculty", "lecturer"},
    "venue": {"venue", "room", "venuecode", "location", "classroom", "lab"},
}

HONORIFIC_RE = re.compile(r"^(sir|dr|prof|mr|mrs|ms|miss)\.?\s+", re.IGNORECASE)


# --------------------------------------------------------------------------- #
# Parsing helpers
# --------------------------------------------------------------------------- #
def _norm_header(raw: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(raw or "").strip().lower())


def _parse_day(raw: Any) -> Optional[int]:
    if raw is None:
        return None
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        n = int(raw)
        return n if 1 <= n <= 7 else None
    key = str(raw).strip().lower()
    if key in DAY_LOOKUP:
        return DAY_LOOKUP[key]
    if len(key) >= 3 and key[:3] in DAY_LOOKUP:
        return DAY_LOOKUP[key[:3]]
    return None


def _parse_time(raw: Any) -> Optional[time]:
    if raw is None:
        return None
    if isinstance(raw, datetime):
        return raw.time().replace(microsecond=0)
    if isinstance(raw, time):
        return raw.replace(microsecond=0)
    if isinstance(raw, (int, float)) and not isinstance(raw, bool) and 0 <= float(raw) < 1:
        total_sec = int(round(float(raw) * 86400))
        h, rem = divmod(total_sec, 3600)
        m, s = divmod(rem, 60)
        return time(h % 24, m, s)
    s = str(raw).strip()
    if not s:
        return None
    for fmt in ("%H:%M:%S", "%H:%M", "%I:%M %p", "%I:%M%p", "%I:%M:%S %p"):
        try:
            return datetime.strptime(s.upper(), fmt).time().replace(microsecond=0)
        except ValueError:
            continue
    return None


def _parse_time_range(raw: Any) -> Tuple[Optional[time], Optional[time]]:
    if raw is None:
        return None, None
    s = str(raw).strip()
    parts = re.split(r"\s*[-–—to]+\s*", s, maxsplit=1, flags=re.IGNORECASE)
    if len(parts) == 2:
        return _parse_time(parts[0]), _parse_time(parts[1])
    t = _parse_time(s)
    return t, None


def _add_minutes(t: time, minutes: int) -> time:
    return (datetime.combine(date.today(), t) + timedelta(minutes=minutes)).time().replace(microsecond=0)


def _strip_honorific(name: str) -> str:
    s = " ".join(name.strip().lower().split())
    while True:
        nxt = HONORIFIC_RE.sub("", s).strip()
        if nxt == s:
            return s
        s = nxt


def _infer_discipline(section_code: str) -> str:
    m = re.match(r"^([A-Za-z]+)", section_code.strip())
    return (m.group(1).upper()[:20] if m else "BSCS")


def _infer_venue_type(venue_code: str) -> str:
    v = venue_code.strip().lower()
    if v == "online":
        return "Online"
    if v.startswith("lab"):
        return "Lab"
    if v.startswith("gate"):
        return "Gate"
    return "LectureTheater"


def _make_short_name(course_code: str, course_name: str) -> str:
    words = [w for w in re.split(r"\s+", course_name.strip()) if w and w.lower() not in {"of", "and", "to", "in", "for"}]
    if len(words) >= 2:
        return "".join(w[0].upper() for w in words[:4])[:20]
    if words:
        return words[0][:6].upper()
    return course_code[:10].upper()


def _map_columns(header_row: Tuple[Any, ...]) -> Dict[str, int]:
    col_map: Dict[str, int] = {}
    for idx, cell in enumerate(header_row):
        norm = _norm_header(cell)
        if not norm:
            continue
        for canonical, aliases in HEADER_ALIASES.items():
            if norm in aliases and canonical not in col_map:
                col_map[canonical] = idx
    return col_map


def _fmt_time(val: Any) -> Optional[str]:
    if val is None:
        return None
    if hasattr(val, "strftime"):
        return val.strftime("%H:%M:%S")
    return str(val)


# --------------------------------------------------------------------------- #
# Routes
# --------------------------------------------------------------------------- #
@router.get("/slots")
def list_timetable_slots(
    section_id: Optional[int] = Query(default=None),
    teacher_id: Optional[int] = Query(default=None),
    day_of_week: Optional[int] = Query(default=None),
    _user: Dict[str, Any] = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    clauses = ["ts.is_active = 1"]
    params: Dict[str, Any] = {}
    if section_id is not None:
        clauses.append("ts.section_id = :section_id")
        params["section_id"] = section_id
    if teacher_id is not None:
        clauses.append("ts.teacher_id = :teacher_id")
        params["teacher_id"] = teacher_id
    if day_of_week is not None:
        clauses.append("ts.day_of_week = :day_of_week")
        params["day_of_week"] = day_of_week

    rows = db.execute(
        text(
            "SELECT ts.slot_id, ts.section_id, s.section_code, ts.course_id, c.course_code, "
            "c.short_name AS course_short, c.course_name, ts.teacher_id, t.full_name AS teacher_name, "
            "t.employee_no, ts.venue_id, v.venue_code, v.venue_type, ts.day_of_week, "
            "ts.start_time, ts.end_time, ts.upload_file_name, ts.uploaded_at "
            "FROM dbo.timetable_slots AS ts "
            "JOIN dbo.sections AS s ON s.section_id = ts.section_id "
            "JOIN dbo.courses AS c ON c.course_id = ts.course_id "
            "JOIN dbo.users AS t ON t.user_id = ts.teacher_id "
            "JOIN dbo.venues AS v ON v.venue_id = ts.venue_id "
            "WHERE " + " AND ".join(clauses) + " "
            "ORDER BY ts.day_of_week, ts.start_time, s.section_code"
        ),
        params,
    ).mappings().all()

    return [
        {
            "slot_id": int(r["slot_id"]),
            "section_id": int(r["section_id"]),
            "section_code": r["section_code"],
            "course_id": int(r["course_id"]),
            "course_code": r["course_code"],
            "course_short": r["course_short"],
            "course_name": r["course_name"],
            "teacher_id": int(r["teacher_id"]),
            "teacher_name": r["teacher_name"],
            "employee_no": r["employee_no"],
            "venue_id": int(r["venue_id"]),
            "venue_code": r["venue_code"],
            "venue_type": r["venue_type"],
            "day_of_week": int(r["day_of_week"]),
            "day_name": DAY_NAMES.get(int(r["day_of_week"]), ""),
            "start_time": _fmt_time(r["start_time"]),
            "end_time": _fmt_time(r["end_time"]),
            "upload_file_name": r["upload_file_name"],
            "uploaded_at": r["uploaded_at"].isoformat() if hasattr(r["uploaded_at"], "isoformat") else r["uploaded_at"],
        }
        for r in rows
    ]


@router.post("/upload")
def upload_timetable(
    file: UploadFile = File(...),
    admin: Dict[str, Any] = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    filename = (file.filename or "timetable.xlsx").strip()
    if not filename.lower().endswith((".xlsx", ".xls")):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unsupported file type. Upload an Excel file (.xlsx or .xls).",
        )

    raw = file.file.read()
    if not raw:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Uploaded file is empty")

    try:
        wb = openpyxl.load_workbook(io.BytesIO(raw), data_only=True)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Could not read Excel workbook. Ensure the file is a valid .xlsx file.",
        ) from exc

    ws = wb.active
    rows_iter = list(ws.iter_rows(values_only=True))
    if not rows_iter:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Excel sheet is empty")

    # Find header row within first 5 rows
    header_idx: Optional[int] = None
    col_map: Dict[str, int] = {}
    for idx, r in enumerate(rows_iter[:5]):
        mapped = _map_columns(r)
        if "day" in mapped and "section" in mapped and ("course_code" in mapped or "course_name" in mapped):
            header_idx = idx
            col_map = mapped
            break

    if header_idx is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing required header columns (expected Day, Start/End, Section, Course Code, Teacher, Venue).",
        )

    # Preload teachers for flexible matching
    teacher_rows = db.execute(
        text("SELECT user_id, full_name, email, employee_no FROM dbo.users WHERE role = 'teacher'")
    ).mappings().all()
    teacher_exact: Dict[str, int] = {}
    teacher_stripped: Dict[str, int] = {}
    for tr in teacher_rows:
        tid = int(tr["user_id"])
        for key in (tr["full_name"], tr["email"], tr["employee_no"]):
            if key:
                teacher_exact[" ".join(str(key).strip().lower().split())] = tid
        if tr["full_name"]:
            teacher_stripped[_strip_honorific(str(tr["full_name"]))] = tid

    def match_teacher(val: str) -> Optional[int]:
        k = " ".join(val.strip().lower().split())
        if k in teacher_exact:
            return teacher_exact[k]
        sk = _strip_honorific(val)
        if sk in teacher_stripped:
            return teacher_stripped[sk]
        # Partial surname/given-name match if unambiguous
        hits = [tid for name_k, tid in teacher_stripped.items() if sk and (sk in name_k or name_k in sk)]
        if len(set(hits)) == 1:
            return hits[0]
        return None

    # Parse rows first so a completely invalid workbook never deactivates existing slots
    warnings: List[str] = []
    parsed_rows: List[Dict[str, Any]] = []

    def cell(r: Tuple[Any, ...], key: str) -> Any:
        i = col_map.get(key)
        return r[i] if (i is not None and i < len(r)) else None

    for excel_row_no, r in enumerate(rows_iter[header_idx + 1 :], start=header_idx + 2):
        if not any(v is not None and str(v).strip() != "" for v in r):
            continue

        dow = _parse_day(cell(r, "day"))
        if dow is None:
            warnings.append(f"Row {excel_row_no}: invalid day '{cell(r, 'day')}' — skipped.")
            continue

        start_t = _parse_time(cell(r, "start"))
        end_t = _parse_time(cell(r, "end"))
        if start_t is None and "time_range" in col_map:
            start_t, parsed_end = _parse_time_range(cell(r, "time_range"))
            end_t = end_t or parsed_end
        if start_t is None:
            warnings.append(f"Row {excel_row_no}: invalid start time — skipped.")
            continue
        if end_t is None or end_t <= start_t:
            end_t = _add_minutes(start_t, 60)

        section_code = str(cell(r, "section") or "").strip()
        course_code = str(cell(r, "course_code") or "").strip().upper()
        course_name = str(cell(r, "course_name") or "").strip()
        teacher_raw = str(cell(r, "teacher") or "").strip()
        venue_code = str(cell(r, "venue") or "").strip()

        if not section_code or (not course_code and not course_name) or not teacher_raw or not venue_code:
            warnings.append(
                f"Row {excel_row_no}: missing required field(s) (section/course/teacher/venue) — skipped."
            )
            continue

        if not course_code:
            course_code = re.sub(r"[^A-Z0-9-]+", "", course_name.upper())[:20] or f"CRS-{excel_row_no}"

        teacher_id = match_teacher(teacher_raw)
        if teacher_id is None:
            warnings.append(f"Row {excel_row_no}: teacher '{teacher_raw}' not found — skipped.")
            continue

        parsed_rows.append(
            {
                "day_of_week": dow,
                "start_time": start_t,
                "end_time": end_t,
                "section_code": section_code,
                "course_code": course_code,
                "course_name": course_name or course_code,
                "teacher_id": teacher_id,
                "venue_code": venue_code,
            }
        )

    if not parsed_rows:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No valid timetable rows were found. " + (" ".join(warnings[:5]) if warnings else ""),
        )

    # Helper lookups/auto-creators inside the transaction
    sec_cache: Dict[str, int] = {
        r["section_code"].lower(): int(r["section_id"])
        for r in db.execute(text("SELECT section_id, section_code FROM dbo.sections")).mappings().all()
    }
    crs_cache: Dict[str, int] = {
        r["course_code"].lower(): int(r["course_id"])
        for r in db.execute(text("SELECT course_id, course_code FROM dbo.courses")).mappings().all()
    }
    ven_cache: Dict[str, int] = {
        r["venue_code"].lower(): int(r["venue_id"])
        for r in db.execute(text("SELECT venue_id, venue_code FROM dbo.venues")).mappings().all()
    }

    def get_or_create_section(code: str) -> int:
        k = code.lower()
        if k in sec_cache:
            return sec_cache[k]
        sid = db.execute(
            text(
                "INSERT INTO dbo.sections (section_code, discipline, session_label, is_active) "
                "OUTPUT INSERTED.section_id VALUES (:c, :d, :s, 1)"
            ),
            {"c": code, "d": _infer_discipline(code), "s": "Fall 2026"},
        ).scalar_one()
        sec_cache[k] = int(sid)
        return int(sid)

    def get_or_create_course(code: str, name: str) -> int:
        k = code.lower()
        if k in crs_cache:
            return crs_cache[k]
        cid = db.execute(
            text(
                "INSERT INTO dbo.courses (course_code, short_name, course_name, department, is_active) "
                "OUTPUT INSERTED.course_id VALUES (:c, :sn, :n, NULL, 1)"
            ),
            {"c": code, "sn": _make_short_name(code, name), "n": name},
        ).scalar_one()
        crs_cache[k] = int(cid)
        return int(cid)

    def get_or_create_venue(code: str) -> int:
        k = code.lower()
        if k in ven_cache:
            return ven_cache[k]
        vid = db.execute(
            text(
                "INSERT INTO dbo.venues (venue_code, venue_type, is_active) "
                "OUTPUT INSERTED.venue_id VALUES (:c, :vt, 1)"
            ),
            {"c": code, "vt": _infer_venue_type(code)},
        ).scalar_one()
        ven_cache[k] = int(vid)
        return int(vid)

    uploaded_at = datetime.utcnow().replace(microsecond=0)

    # Deactivate prior recurring slots ONLY (never touch historical lecture_sessions)
    db.execute(text("UPDATE dbo.timetable_slots SET is_active = 0 WHERE is_active = 1"))

    created_slots: List[Dict[str, Any]] = []
    affected_sections: Set[int] = set()
    affected_teachers: Set[int] = set()

    for item in parsed_rows:
        sid = get_or_create_section(item["section_code"])
        cid = get_or_create_course(item["course_code"], item["course_name"])
        vid = get_or_create_venue(item["venue_code"])
        tid = item["teacher_id"]

        slot_id = db.execute(
            text(
                "INSERT INTO dbo.timetable_slots "
                "(section_id, course_id, teacher_id, venue_id, day_of_week, start_time, end_time, "
                "upload_file_name, uploaded_by, uploaded_at, is_active) "
                "OUTPUT INSERTED.slot_id "
                "VALUES (:sid, :cid, :tid, :vid, :dow, :st, :en, :fn, :ub, :ua, 1)"
            ),
            {
                "sid": sid,
                "cid": cid,
                "tid": tid,
                "vid": vid,
                "dow": item["day_of_week"],
                "st": item["start_time"],
                "en": item["end_time"],
                "fn": filename,
                "ub": admin["user_id"],
                "ua": uploaded_at,
            },
        ).scalar_one()

        affected_sections.add(sid)
        affected_teachers.add(tid)
        created_slots.append(
            {
                "slot_id": int(slot_id),
                "section_id": sid,
                "course_id": cid,
                "teacher_id": tid,
                "venue_id": vid,
                "day_of_week": item["day_of_week"],
                "start_time": item["start_time"],
                "end_time": item["end_time"],
            }
        )

    # Generate upcoming lecture_sessions for the next 14 days (deduplicated)
    today = date.today()
    sessions_generated = 0
    for offset in range(0, 14):
        d = today + timedelta(days=offset)
        dow = d.isoweekday()
        for sl in created_slots:
            if sl["day_of_week"] != dow:
                continue
            dup = db.execute(
                text(
                    "SELECT TOP 1 session_id FROM dbo.lecture_sessions "
                    "WHERE session_date = :d AND section_id = :sid "
                    "AND course_id = :cid AND scheduled_start = :st "
                    "AND session_state <> 'Cancelled'"
                ),
                {"d": d, "sid": sl["section_id"], "cid": sl["course_id"], "st": sl["start_time"]},
            ).scalar_one_or_none()
            if dup is not None:
                continue

            db.execute(
                text(
                    "INSERT INTO dbo.lecture_sessions "
                    "(slot_id, section_id, course_id, teacher_id, venue_id, original_venue_id, "
                    "session_date, scheduled_start, scheduled_end, original_date, original_start, original_end, "
                    "session_state, is_swapped, ai_status) "
                    "VALUES (:slot_id, :sid, :cid, :tid, :vid, :vid, :d, :st, :en, :d, :st, :en, "
                    "'Scheduled', 0, 'none')"
                ),
                {
                    "slot_id": sl["slot_id"],
                    "sid": sl["section_id"],
                    "cid": sl["course_id"],
                    "tid": sl["teacher_id"],
                    "vid": sl["venue_id"],
                    "d": d,
                    "st": sl["start_time"],
                    "en": sl["end_time"],
                },
            )
            sessions_generated += 1

    # Per-user timetable notifications for affected teachers & students
    recipient_ids: Set[int] = set(affected_teachers)
    if affected_sections:
        for sec_id in affected_sections:
            stu_rows = db.execute(
                text(
                    "SELECT user_id FROM dbo.users "
                    "WHERE role = 'student' AND is_active = 1 AND section_id = :sid"
                ),
                {"sid": sec_id},
            ).scalars().all()
            recipient_ids.update(int(u) for u in stu_rows)

    for uid in sorted(recipient_ids):
        db.execute(
            text(
                "INSERT INTO dbo.notifications (user_id, notice_type, title, body, ref_id, is_read) "
                "VALUES (:uid, 'timetable', :title, :body, NULL, 0)"
            ),
            {
                "uid": uid,
                "title": "Timetable Updated",
                "body": f"New timetable ({filename}) uploaded with {len(created_slots)} class slot(s).",
            },
        )

    db.commit()
    return {
        "uploaded_file": filename,
        "slots_created": len(created_slots),
        "sessions_generated": sessions_generated,
        "warnings": warnings,
    }


@router.get("/uploads")
def list_timetable_uploads(
    _admin: Dict[str, Any] = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    rows = db.execute(
        text(
            "SELECT ts.upload_file_name, ts.uploaded_by, u.full_name AS uploaded_by_name, "
            "ts.uploaded_at, COUNT(*) AS slots_count, "
            "MAX(CAST(ts.is_active AS INT)) AS is_current "
            "FROM dbo.timetable_slots AS ts "
            "LEFT JOIN dbo.users AS u ON u.user_id = ts.uploaded_by "
            "WHERE ts.upload_file_name IS NOT NULL "
            "GROUP BY ts.upload_file_name, ts.uploaded_by, u.full_name, ts.uploaded_at "
            "ORDER BY ts.uploaded_at DESC"
        )
    ).mappings().all()

    return [
        {
            "upload_file_name": r["upload_file_name"],
            "uploaded_by": int(r["uploaded_by"]) if r["uploaded_by"] is not None else None,
            "uploaded_by_name": r["uploaded_by_name"],
            "uploaded_at": r["uploaded_at"].isoformat() if hasattr(r["uploaded_at"], "isoformat") else r["uploaded_at"],
            "slots_count": int(r["slots_count"]),
            "is_current": bool(r["is_current"]),
        }
        for r in rows
    ]
