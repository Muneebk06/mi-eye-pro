"""
reset_and_seed.py
=================
Drops every old object (views, foreign keys, tables) inside MEyeProDB, runs
backend/database/schema.sql (14 plain tables) and seeds BIIT pilot demo data.

Demo password for every account: Demo@1234 (hashed with Argon2id from security.py)

Run (bsaigpu env):
    python backend/database/reset_and_seed.py
"""
from __future__ import annotations

import json
import random
import re
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path

import pyodbc

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.api.config import settings  # noqa: E402
from backend.api.security import hash_password  # noqa: E402

SCHEMA_PATH = Path(__file__).with_name("schema.sql")
DEMO_PASSWORD = "Demo@1234"
EXPECTED_TABLES = 14


# --------------------------------------------------------------------------- #
# Connection + schema
# --------------------------------------------------------------------------- #
def _conn_str(database: str) -> str:
    parts = [
        f"DRIVER={{{settings.db_driver}}}",
        f"SERVER={settings.db_server}",
        f"DATABASE={database}",
        f"TrustServerCertificate={settings.db_trust_server_certificate}",
    ]
    if settings.db_trusted_connection.lower() in {"yes", "true", "1"} and not settings.db_user:
        parts.append("Trusted_Connection=yes")
    else:
        parts += [f"UID={settings.db_user}", f"PWD={settings.db_password}"]
    return ";".join(parts) + ";"


def ensure_database() -> None:
    conn = pyodbc.connect(_conn_str("master"), autocommit=True)
    conn.cursor().execute(f"IF DB_ID(N'{settings.db_name}') IS NULL CREATE DATABASE [{settings.db_name}]")
    conn.close()


def drop_everything(cur: pyodbc.Cursor) -> None:
    """Drop all views, all foreign keys, then all tables (old 25-table schema included)."""
    for (schema, name) in cur.execute(
        "SELECT SCHEMA_NAME(schema_id), name FROM sys.views WHERE is_ms_shipped = 0"
    ).fetchall():
        cur.execute(f"DROP VIEW [{schema}].[{name}]")
    fks = cur.execute(
        "SELECT SCHEMA_NAME(t.schema_id), t.name, fk.name "
        "FROM sys.foreign_keys fk JOIN sys.tables t ON t.object_id = fk.parent_object_id"
    ).fetchall()
    for (schema, table, fk) in fks:
        cur.execute(f"ALTER TABLE [{schema}].[{table}] DROP CONSTRAINT [{fk}]")
    for (schema, name) in cur.execute(
        "SELECT SCHEMA_NAME(schema_id), name FROM sys.tables WHERE is_ms_shipped = 0"
    ).fetchall():
        cur.execute(f"DROP TABLE [{schema}].[{name}]")


def run_schema(cur: pyodbc.Cursor) -> None:
    sql = SCHEMA_PATH.read_text(encoding="utf-8")
    for batch in re.split(r"^\s*GO\s*$", sql, flags=re.MULTILINE | re.IGNORECASE):
        batch = batch.strip()
        if not batch:
            continue
        if batch.upper().startswith("USE "):
            batch = f"USE [{settings.db_name}];"
        cur.execute(batch)


# --------------------------------------------------------------------------- #
# Seed helpers
# --------------------------------------------------------------------------- #
def ins(cur: pyodbc.Cursor, table: str, pk: str, **cols) -> int:
    names = ", ".join(cols)
    marks = ", ".join("?" for _ in cols)
    row = cur.execute(
        f"INSERT INTO dbo.{table} ({names}) OUTPUT INSERTED.{pk} VALUES ({marks})",
        *cols.values(),
    ).fetchone()
    return int(row[0])


def now0() -> datetime:
    return datetime.now().replace(microsecond=0)


def t_add(t: time, minutes: float) -> time:
    dt = datetime.combine(date.today(), t) + timedelta(minutes=minutes)
    return dt.time().replace(microsecond=0)


def seed(cur: pyodbc.Cursor) -> None:
    rng = random.Random(3855)
    today = date.today()
    now = now0()
    pwd_cache: dict = {}

    def pw() -> str:
        # Argon2id, fresh salt per account
        return hash_password(DEMO_PASSWORD)

    # ---- Sections ---------------------------------------------------------
    sec = {}
    for code, disc in [("BSAI-7A", "BSAI"), ("BSCS-5A", "BSCS")]:
        sec[code] = ins(cur, "sections", "section_id", section_code=code, discipline=disc,
                        session_label="Fall 2023", is_active=1)

    # ---- Courses ----------------------------------------------------------
    crs = {}
    for code, short, name, dept in [
        ("CS-501", "SE", "Software Engineering", "Computer Science"),
        ("CS-502", "DS", "Data Structures", "Computer Science"),
        ("CS-505", "AI", "Artificial Intelligence", "Artificial Intelligence"),
        ("HU-101", "PS", "Pakistan Studies", "Humanities"),
    ]:
        crs[code] = ins(cur, "courses", "course_id", course_code=code, short_name=short,
                        course_name=name, department=dept, is_active=1)

    # ---- Venues -----------------------------------------------------------
    ven = {}
    for code in ["Lt1", "Lt2", "Lt3"]:
        ven[code] = ins(cur, "venues", "venue_id", venue_code=code, venue_type="LectureTheater", is_active=1)
    for i in range(1, 6):
        ven[f"Lab{i}"] = ins(cur, "venues", "venue_id", venue_code=f"Lab{i}", venue_type="Lab", is_active=1)
    ven["Online"] = ins(cur, "venues", "venue_id", venue_code="Online", venue_type="Online", is_active=1)
    ven["Gate1"] = ins(cur, "venues", "venue_id", venue_code="Gate1", venue_type="Gate", is_active=1)

    # ---- Cameras ----------------------------------------------------------
    zones = {  # normalized polygons (from Member 3 calibration of the Lt1 teacher view)
        "board_surface": [[0.4016, 0.3486], [0.4172, 0.6653], [0.9977, 0.6792], [0.9922, 0.3069]],
        "whiteboard_area": [[0.4063, 0.5208], [0.3250, 0.5056], [0.3422, 0.7819], [0.4938, 0.7542], [0.4742, 0.5222]],
        "podium_area": [[0.2586, 0.4917], [0.2656, 0.8500], [0.4109, 0.8264], [0.3859, 0.4958]],
    }
    cam = {}
    cam["Lt1-Front"] = ins(cur, "cameras", "camera_id", venue_id=ven["Lt1"], position="Front",
                           stream_url=None, roi_json=None, zone_polygons_json=json.dumps(zones), is_active=1)
    cam["Lt1-Back"] = ins(cur, "cameras", "camera_id", venue_id=ven["Lt1"], position="Back",
                          stream_url=None, roi_json=json.dumps({"x_min": 0.0, "x_max": 1.0, "y_min": 0.25, "y_max": 1.0}),
                          zone_polygons_json=None, is_active=1)
    cam["Lab3-Front"] = ins(cur, "cameras", "camera_id", venue_id=ven["Lab3"], position="Front",
                            stream_url=None, roi_json=None, zone_polygons_json=None, is_active=1)
    cam["Gate1"] = ins(cur, "cameras", "camera_id", venue_id=ven["Gate1"], position="Gate",
                       stream_url=None, roi_json=None, zone_polygons_json=None, is_active=1)

    # ---- Users ------------------------------------------------------------
    def user(role, name, email, **kw) -> int:
        return ins(cur, "users", "user_id", role=role, full_name=name, email=email, password_hash=pw(),
                   employee_no=kw.get("employee_no"), arid_no=kw.get("arid_no"),
                   department=kw.get("department"), discipline=kw.get("discipline"),
                   session_label=kw.get("session_label"), section_id=kw.get("section_id"),
                   is_active=1, push_enabled=1)

    admin = user("admin", "Admin BIIT", "admin@biit.edu.pk", department="Computer Science")
    director = user("director", "Director BIIT", "director@biit.edu.pk", department="Computer Science")
    naseer = user("teacher", "Sir Naseer", "naseer@biit.edu.pk", employee_no="EMP-1001", department="Artificial Intelligence")
    umer = user("teacher", "Sir Umer Farooq", "umer@biit.edu.pk", employee_no="EMP-1002", department="Computer Science")

    students = {}  # arid -> (user_id, section_code, attendance bias)
    roster = [
        ("Muneeb Ur Rehman", "2023-ARID-3855", "muneeb@biit.edu.pk", "BSAI-7A", 0.88),
        ("Abdullah Farooqi", "2023-ARID-3581", "abdullah@biit.edu.pk", "BSAI-7A", 0.92),
        ("Farrukh Waheed", "2023-ARID-3653", "farrukh@biit.edu.pk", "BSAI-7A", 0.60),
        ("Nehal Raza", "2023-ARID-3866", "nehal@biit.edu.pk", "BSAI-7A", 0.82),
        ("Ahmed Khan", "2023-ARID-3871", "ahmed@biit.edu.pk", "BSCS-5A", 0.90),
        ("Ali Raza", "2023-ARID-3872", "ali@biit.edu.pk", "BSCS-5A", 0.85),
    ]
    for name, arid, email, sc, bias in roster:
        disc = "BSAI" if sc == "BSAI-7A" else "BSCS"
        uid = user("student", name, email, arid_no=arid,
                   department="Artificial Intelligence" if disc == "BSAI" else "Computer Science",
                   discipline=disc, session_label="Fall 2023", section_id=sec[sc])
        students[arid] = (uid, sc, bias, name)
    by_section = {}
    for arid, (uid, sc, bias, name) in students.items():
        by_section.setdefault(sc, []).append(arid)

    # ---- Timetable slots (1=Mon .. 5=Fri) ---------------------------------
    upload_ts = now - timedelta(days=30)
    slot_defs = [
        # section, course, teacher, venue, days, start, end
        ("BSAI-7A", "CS-505", naseer, "Lt1", [1, 3], time(9, 30), time(10, 30)),
        ("BSAI-7A", "CS-501", umer, "Lab3", [2, 4], time(10, 30), time(11, 30)),
        ("BSAI-7A", "CS-502", naseer, "Lt2", [5], time(9, 30), time(10, 30)),
        ("BSAI-7A", "HU-101", umer, "Online", [3], time(12, 30), time(13, 30)),
        ("BSCS-5A", "CS-501", umer, "Lab3", [1, 3], time(9, 30), time(10, 30)),
        ("BSCS-5A", "CS-505", naseer, "Lt1", [2, 4], time(9, 30), time(10, 30)),
    ]
    slots = []  # dicts
    for sc, cc, teacher, vn, days, st, en in slot_defs:
        for d in days:
            sid = ins(cur, "timetable_slots", "slot_id", section_id=sec[sc], course_id=crs[cc], teacher_id=teacher,
                      venue_id=ven[vn], day_of_week=d, start_time=st, end_time=en,
                      upload_file_name="timetable-fall-2026.xlsx", uploaded_by=admin, uploaded_at=upload_ts, is_active=1)
            slots.append(dict(slot_id=sid, sc=sc, cc=cc, teacher=teacher, vn=vn, dow=d, st=st, en=en))

    # ---- Lecture sessions -------------------------------------------------
    # Build dated sessions from -21 days to +7 days
    plan = []
    for offset in range(-21, 8):
        d = today + timedelta(days=offset)
        if d.isoweekday() > 5:
            continue
        for s in slots:
            if s["dow"] == d.isoweekday():
                plan.append((d, s))
    plan.sort(key=lambda x: (x[0], x[1]["st"]))

    def is_past(d: date, en: time) -> bool:
        return d < today or (d == today and datetime.combine(d, en) <= now)

    # Per-teacher status forcing so every status is present
    held_status_for: dict = {}
    counters = {naseer: 0, umer: 0}
    for d, s in plan:
        if s["vn"] == "Online" or not is_past(d, s["en"]):
            continue
        n = counters[s["teacher"]]
        counters[s["teacher"]] += 1
        key = (d, s["slot_id"])
        if s["teacher"] == naseer:
            held_status_for[key] = "Late" if n == 2 else "Not Held" if n == 5 else "Held On Time"
        else:
            held_status_for[key] = "Late" if n == 3 else "Not Held" if n == 6 else "Held On Time"

    sessions = []  # dicts for later steps
    for d, s in plan:
        past = is_past(d, s["en"])
        online = s["vn"] == "Online"
        row = dict(
            slot_id=s["slot_id"], section_id=sec[s["sc"]], course_id=crs[s["cc"]], teacher_id=s["teacher"],
            venue_id=ven[s["vn"]], original_venue_id=ven[s["vn"]],
            session_date=d, scheduled_start=s["st"], scheduled_end=s["en"],
            original_date=d, original_start=s["st"], original_end=s["en"],
            session_state="Completed" if past else "Scheduled", is_swapped=0, schedule_remark=None,
            source_mode=None, video_path=None, ai_status="none",
        )
        info = dict(d=d, s=s, past=past, online=online, held=None)
        if past and not online:
            held = held_status_for[(d, s["slot_id"])]
            info["held"] = held
            row["source_mode"] = "uploaded_video"
            row["held_status"] = held
            if held == "Not Held":
                row.update(late_in_minutes=None, early_out_minutes=None, teacher_presence_pct=0,
                           chr_evidence_json=json.dumps({"entry_observed": None, "exit_observed": None,
                                                         "wrong_teacher_detected": False, "flags": []}),
                           ai_status="ready", mobile_status="nodata", sitting_status="nodata",
                           teacher_tracking_status="nodata")
            else:
                late = rng.randint(11, 24) if held == "Late" else rng.randint(0, 8)
                early = rng.choice([0, 0, 0, 0, 7, 11])
                row.update(
                    actual_time_in=t_add(s["st"], late), actual_time_out=t_add(s["en"], -early),
                    late_in_minutes=late, early_out_minutes=early,
                    teacher_presence_pct=round(rng.uniform(82, 99), 2),
                    chr_evidence_json=json.dumps({"entry_observed": True, "exit_observed": early == 0,
                                                  "wrong_teacher_detected": False,
                                                  "flags": [] if early == 0 else ["exit_not_observed"]}),
                    ai_status="ready", mobile_status="ready", mobile_user_count=rng.randint(0, 6),
                    sitting_status="ready", sitting_good_pct=round(rng.uniform(72, 96), 1),
                    teacher_tracking_status="ready", board_usage_pct=round(rng.uniform(15, 70), 1),
                    teacher_zones_json=json.dumps({
                        "durations": {"whiteboard_area": 610.0, "podium_area": 1180.0, "student_area": 420.0, "other": 300.0, "unknown": 12.0},
                        "percentages": {"whiteboard_area": 24.2, "podium_area": 46.9, "student_area": 16.7, "other": 11.9, "unknown": 0.3}}),
                    activity_details_json=json.dumps({"mobile_events": [], "sitting_breakdown": {}}),
                )
        info["row"] = row
        sessions.append(info)

    # most recent finished physical session still "processing"
    finished = [i for i in sessions if i["past"] and not i["online"] and i["held"] != "Not Held"]
    if finished:
        r = finished[-1]["row"]
        r.update(ai_status="processing", mobile_status="processing", mobile_user_count=None, sitting_status="processing",
                 sitting_good_pct=None, teacher_tracking_status="processing", board_usage_pct=None,
                 teacher_zones_json=None, activity_details_json=None)

    for info in sessions:
        info["session_id"] = ins(cur, "lecture_sessions", "session_id", **info["row"])

    def teacher_name(tid: int) -> str:
        return "Sir Naseer" if tid == naseer else "Sir Umer Farooq"

    # ---- Attendance -------------------------------------------------------
    att_rows = {}  # (session_id, arid) -> dict
    for info in sessions:
        if not (info["past"] and not info["online"] and info["held"] != "Not Held"):
            continue
        sc = info["s"]["sc"]
        for arid in by_section[sc]:
            uid, _, bias, _name = students[arid]
            present = rng.random() < bias
            detected = rng.randint(8, 10) if present else rng.randint(0, 7)
            att_rows[(info["session_id"], arid)] = dict(session_id=info["session_id"], student_id=uid, detected=detected, info=info)

    # Demo-driving overrides: Muneeb absent (dispute) + Nehal absent (bunk)
    bsai_held = [i for i in finished if i["s"]["sc"] == "BSAI-7A"]
    naseer_bsai = [i for i in bsai_held if i["s"]["teacher"] == naseer]
    dispute_session = naseer_bsai[-2] if len(naseer_bsai) >= 2 else bsai_held[-1]
    att_rows[(dispute_session["session_id"], "2023-ARID-3855")]["detected"] = 5
    bunk_session = bsai_held[-3] if len(bsai_held) >= 3 else bsai_held[0]
    att_rows[(bunk_session["session_id"], "2023-ARID-3866")]["detected"] = 2
    mobile_session = bsai_held[-1]

    for (sid, arid), a in att_rows.items():
        status = "Present" if a["detected"] >= 8 else "Absent"
        a["status"] = status
        a["attendance_id"] = ins(
            cur, "attendance", "attendance_id", session_id=sid, student_id=a["student_id"], detected_count=a["detected"],
            total_captures=10, auto_status=status, final_status=status, is_override=0, override_by=None,
            detected_indexes_json=json.dumps(sorted(rng.sample(range(10), a["detected"]))), updated_at=now)

    # ---- Dispute (1 pending) ---------------------------------------------
    d_att = att_rows[(dispute_session["session_id"], "2023-ARID-3855")]
    dispute_id = ins(cur, "disputes", "dispute_id", attendance_id=d_att["attendance_id"],
                     student_id=d_att["student_id"],
                     reason="I sat in the third row but the camera did not pick me up.",
                     evidence_photo_path=None, status="pending", teacher_comment=None, decided_by=None,
                     submitted_at=now - timedelta(hours=3), decided_at=None)

    # ---- Pending venue swap (Naseer BSAI-7A CS-505 <-> Umer BSCS-5A CS-501 at same upcoming slot) ----
    upcoming = [i for i in sessions if not i["past"]]
    swap_id = None
    for i in upcoming:
        if i["s"]["sc"] == "BSAI-7A" and i["s"]["cc"] == "CS-505" and i["s"]["teacher"] == naseer:
            mate = next((j for j in upcoming if j["d"] == i["d"] and j["s"]["sc"] == "BSCS-5A"
                         and j["s"]["cc"] == "CS-501" and j["s"]["st"] == i["s"]["st"]), None)
            if mate:
                swap_id = ins(cur, "schedule_changes", "change_id", change_type="venue",
                              from_session_id=i["session_id"], to_session_id=mate["session_id"],
                              requested_by=naseer, target_teacher_id=umer, target_date=i["d"],
                              target_start=i["s"]["st"], target_end=i["s"]["en"],
                              from_venue_id=ven["Lt1"], target_venue_id=ven["Lab3"], status="pending",
                              created_at=now - timedelta(minutes=45), decided_at=None)
                break

    # ---- Alerts: gate entry + bunk (Nehal), mobile (Farrukh) -------------------
    bunk_dt = datetime.combine(bunk_session["d"], time(9, 20))
    bunk_student = students["2023-ARID-3866"][0]
    gate_alert = ins(cur, "student_alerts", "alert_id", event_type="gate_entry", student_id=bunk_student,
                     session_id=None, camera_id=cam["Gate1"], detected_at=bunk_dt, confidence=0.8123,
                     snapshot_path=None, details="Entered campus gate", is_resolved=0)
    ins(cur, "student_alerts", "alert_id", event_type="bunk", student_id=bunk_student,
        session_id=bunk_session["session_id"], camera_id=cam["Gate1"], detected_at=bunk_dt + timedelta(minutes=20),
        confidence=0.8123, snapshot_path=None,
        details="Seen at gate before lecture but detected in only 2 of 10 captures", is_resolved=0)
    ins(cur, "student_alerts", "alert_id", event_type="mobile", student_id=students["2023-ARID-3653"][0],
        session_id=mobile_session["session_id"], camera_id=cam["Lt1-Back"],
        detected_at=datetime.combine(mobile_session["d"], time(10, 5)), confidence=0.7099,
        snapshot_path=None, details="Phone usage confirmed for 14 seconds", is_resolved=0)

    # ---- Director remark on the first Late Naseer session -----------------------
    remark_session = next((i for i in sessions if i["held"] == "Late" and i["s"]["teacher"] == naseer), None)
    if remark_session:
        cur.execute(
            "UPDATE dbo.lecture_sessions SET director_remark_text = ?, director_remark_by = ?, "
            "director_remark_sent_at = ?, director_remark_status = 'delivered' WHERE session_id = ?",
            "Please start the lecture on time. Students reported waiting outside.", director,
            now - timedelta(hours=6), remark_session["session_id"])

    # ---- Attendance percentages for shortage notifications ----------------------
    totals: dict = {}
    for (sid, arid), a in att_rows.items():
        t = totals.setdefault(arid, [0, 0])
        t[1] += 1
        t[0] += 1 if a["status"] == "Present" else 0
    below = [arid for arid, (p, t) in totals.items() if t and 100.0 * p / t < 75.0]

    # ---- Notifications (one row per recipient) ---------------------------------
    def notice(user_id, ntype, title, body, ref=None, minutes_ago=30):
        ins(cur, "notifications", "notification_id", user_id=user_id, notice_type=ntype, title=title, body=body,
            ref_id=ref, is_read=0, created_at=now - timedelta(minutes=minutes_ago))

    everyone = [admin, naseer, umer] + [v[0] for v in students.values()]
    for uid in everyone:
        notice(uid, "timetable", "Timetable Updated",
               "The Fall 2026 timetable has been uploaded. Check Lt and Lab assignments.", None, 1440)
    notice(naseer, "dispute", "New Dispute",
           f"Muneeb Ur Rehman raised a dispute for CS-505 on {dispute_session['d'].isoformat()}", dispute_id, 180)
    if swap_id:
        notice(umer, "swap", "Swap request",
               "Sir Naseer wants Lab3 for CS-505. Your class would move to Lt1.", swap_id, 45)
    if remark_session:
        notice(naseer, "remark", "Director remark",
               "Director remark on CS-505: Please start the lecture on time.", remark_session["session_id"], 360)
    if finished:
        last_sid = finished[-1]["session_id"]
        for uid in (naseer, umer, admin, director):
            notice(uid, "report", "Class Report Ready", "Class activity analysis is available in Reports.", last_sid, 120)
    notice(director, "report", "Class Held Report Ready", "The Class Held Report is available in Reports.", None, 240)
    for uid in (admin, director):
        notice(uid, "shortage", "Attendance Shortage",
               f"{len(below)} students are below the 75% threshold institution-wide.", None, 300)
    for arid in below:
        notice(students[arid][0], "shortage", "Attendance Shortage",
               "Your overall attendance is below the 75% minimum.", None, 300)

    return None


def main() -> None:
    print(f"[1/5] Ensuring database [{settings.db_name}] on {settings.db_server} ...")
    ensure_database()

    conn = pyodbc.connect(_conn_str(settings.db_name), autocommit=True)
    cur = conn.cursor()
    print("[2/5] Dropping old views / foreign keys / tables ...")
    drop_everything(cur)
    print("[3/5] Creating 14-table schema from schema.sql ...")
    run_schema(cur)
    tables = [r[0] for r in cur.execute("SELECT name FROM sys.tables WHERE is_ms_shipped = 0 ORDER BY name").fetchall()]
    views = cur.execute("SELECT COUNT(*) FROM sys.views WHERE is_ms_shipped = 0").fetchone()[0]
    print(f"      Tables created: {len(tables)} -> {', '.join(tables)}   (views: {views})")
    assert len(tables) == EXPECTED_TABLES, f"Expected {EXPECTED_TABLES} tables, got {len(tables)}"

    print("[4/5] Seeding BIIT pilot data (Argon2id, password Demo@1234) ...")
    conn.autocommit = False
    try:
        seed(cur)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    print("[5/5] Row counts:")
    conn.autocommit = True
    for t in tables:
        n = cur.execute(f"SELECT COUNT(*) FROM dbo.[{t}]").fetchone()[0]
        print(f"      {t:<20} {n}")
    conn.close()
    print("Done.")


if __name__ == "__main__":
    main()
