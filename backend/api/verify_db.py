from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.api.config import settings
from backend.api.db import SessionLocal, engine
from backend.api.security import create_access_token, decode_access_token, verify_password

SAMPLE_CHR_PATH = Path(
    os.environ.get(
        "MEYE_SAMPLE_CHR",
        REPO_ROOT / "backend" / "storage" / "outputs" / "teacher_runs" / "test_b_holdout_img7410" / "chr_report.json",
    )
)

EXPECTED_TABLES = [
    "departments",
    "academic_sessions",
    "sections",
    "users",
    "courses",
    "course_offerings",
    "student_course_enrollments",
    "venues",
    "cameras",
    "timetable_uploads",
    "timetable_slots",
    "lecture_sessions",
    "enrollment_photos",
    "face_embeddings",
    "ai_processing_runs",
    "teacher_chr_reports",
    "session_activity_modules",
    "attendance_records",
    "attendance_capture_hits",
    "attendance_disputes",
    "schedule_swaps",
    "gate_entry_logs",
    "student_alerts",
    "director_remarks",
    "notifications",
]

EXPECTED_VIEWS = [
    "vw_StudentAttendanceSummary",
    "vw_ClassHeldReportGrid",
    "vw_StudentSessionHistory",
    "vw_TeacherAlertsFeed",
    "vw_ActiveTimetableGrid",
]


def verify_connection_and_objects() -> None:
    print(f"[1/5] Connecting to {settings.db_server} / {settings.db_name} ...")
    with engine.connect() as conn:
        row = conn.execute(
            text(
                "SELECT DB_NAME() AS db_name, "
                "CAST(SESSIONPROPERTY('QUOTED_IDENTIFIER') AS INT) AS quoted_id, "
                "CAST(SERVERPROPERTY('ProductVersion') AS NVARCHAR(50)) AS sql_ver"
            )
        ).mappings().one()
        assert row["db_name"] == settings.db_name, f"Unexpected DB: {row['db_name']}"
        assert row["quoted_id"] == 1, "QUOTED_IDENTIFIER must be ON"
        print(f"      Connected: db={row['db_name']}, SQL Server={row['sql_ver']}, QUOTED_IDENTIFIER=1")

        tables = {
            r[0]
            for r in conn.execute(
                text("SELECT name FROM sys.tables WHERE is_ms_shipped = 0")
            ).all()
        }
        views = {
            r[0]
            for r in conn.execute(
                text("SELECT name FROM sys.views WHERE is_ms_shipped = 0")
            ).all()
        }

        missing_tables = set(EXPECTED_TABLES) - tables
        missing_views = set(EXPECTED_VIEWS) - views
        assert not missing_tables, f"Missing tables: {sorted(missing_tables)}"
        assert not missing_views, f"Missing views: {sorted(missing_views)}"
        assert len(tables) == 25, f"Expected 25 tables, got {len(tables)}: {sorted(tables)}"
        assert len(views) == 5, f"Expected 5 views, got {len(views)}: {sorted(views)}"
        print(f"      Verified {len(tables)} tables and {len(views)} views.")


def verify_security_and_views() -> None:
    print("[2/5] Verifying Argon2id login hash, JWT round-trip, and all 5 reporting views ...")
    with SessionLocal() as db:
        admin = db.execute(
            text("SELECT user_id, email, role, password_hash FROM dbo.users WHERE email = :email"),
            {"email": "nadia.hussain@biit.edu.pk"},
        ).mappings().one()
        assert verify_password("Demo@1234", admin["password_hash"]), "Argon2id demo password verify failed"
        token = create_access_token(str(admin["user_id"]), admin["role"])
        claims = decode_access_token(token)
        assert claims["sub"] == str(admin["user_id"]) and claims["role"] == "admin"
        print("      Argon2id password check & PyJWT encode/decode passed.")

        for view_name in EXPECTED_VIEWS:
            count = db.execute(text(f"SELECT COUNT(*) FROM dbo.{view_name}")).scalar_one()
            assert count > 0, f"View dbo.{view_name} returned 0 rows"
            print(f"      dbo.{view_name}: {count} row(s)")


def verify_constraints_rolled_back() -> None:
    print("[3/5] Verifying relational & CHECK constraints inside rolled-back transactions ...")

    # Test 1: cameras rejects duplicate venue_id
    with engine.connect() as conn:
        trans = conn.begin()
        try:
            lt1_id = conn.execute(
                text("SELECT venue_id FROM dbo.venues WHERE venue_code = N'Lt1'")
            ).scalar_one()
            raised = False
            try:
                conn.execute(
                    text(
                        "INSERT INTO dbo.cameras (venue_id, camera_code, camera_position) "
                        "VALUES (:vid, N'CAM-DUP-TEST', 'Front')"
                    ),
                    {"vid": lt1_id},
                )
            except IntegrityError:
                raised = True
            assert raised, "Expected cameras duplicate venue_id insert to fail"
            print("      OK: dbo.cameras rejected duplicate venue_id")
        finally:
            trans.rollback()

    # Test 2: attendance_disputes rejects 'rejected' without teacher_comment
    with engine.connect() as conn:
        trans = conn.begin()
        try:
            dispute = conn.execute(
                text("SELECT TOP 1 dispute_id FROM dbo.attendance_disputes WHERE status = 'pending'")
            ).mappings().one()
            raised = False
            try:
                conn.execute(
                    text(
                        "UPDATE dbo.attendance_disputes "
                        "SET status = 'rejected', teacher_comment = NULL "
                        "WHERE dispute_id = :did"
                    ),
                    {"did": dispute["dispute_id"]},
                )
            except IntegrityError:
                raised = True
            assert raised, "Expected rejecting dispute without teacher_comment to fail"
            print("      OK: dbo.attendance_disputes rejected 'rejected' without teacher_comment")
        finally:
            trans.rollback()

    # Test 3: lecture_sessions rejects duplicate active (venue_id, session_date, scheduled_start)
    with engine.connect() as conn:
        trans = conn.begin()
        try:
            sess = conn.execute(
                text(
                    "SELECT TOP 1 offering_id, scheduled_teacher_id, venue_id, session_date, scheduled_start, scheduled_end "
                    "FROM dbo.lecture_sessions WHERE session_state = 'Completed'"
                )
            ).mappings().one()
            raised = False
            try:
                conn.execute(
                    text(
                        "INSERT INTO dbo.lecture_sessions "
                        "(session_code, offering_id, scheduled_teacher_id, venue_id, session_date, scheduled_start, scheduled_end, session_state) "
                        "VALUES (N'TEST-DUP-SLOT', :offering_id, :scheduled_teacher_id, :venue_id, :session_date, :scheduled_start, :scheduled_end, 'Scheduled')"
                    ),
                    dict(sess),
                )
            except IntegrityError:
                raised = True
            assert raised, "Expected UX_lecture_sessions_active_venue_slot to reject colliding active session"
            print("      OK: UX_lecture_sessions_active_venue_slot rejected duplicate active venue+slot")
        finally:
            trans.rollback()

    # Test 4: users rejects duplicate non-null ai_identity_key (while admin & director both allow NULL)
    with engine.connect() as conn:
        trans = conn.begin()
        try:
            raised = False
            try:
                conn.execute(
                    text(
                        "INSERT INTO dbo.users (full_name, email, password_hash, role, employee_no, ai_identity_key) "
                        "VALUES (N'Dup Teacher', N'dup@biit.edu.pk', N'hash', 'teacher', N'EMP-9999', N'teacher:Naseer')"
                    )
                )
            except IntegrityError:
                raised = True
            assert raised, "Expected UX_users_ai_identity_key to reject duplicate non-null ai_identity_key"
            print("      OK: UX_users_ai_identity_key rejected duplicate non-null ai_identity_key")
        finally:
            trans.rollback()

    # Test 5: vw_StudentSessionHistory exposes 'Dispute Approved' when dispute is approved
    with engine.connect() as conn:
        trans = conn.begin()
        try:
            row = conn.execute(
                text("SELECT TOP 1 dispute_id, attendance_id FROM dbo.attendance_disputes WHERE status = 'pending'")
            ).mappings().one()
            conn.execute(
                text(
                    "UPDATE dbo.attendance_disputes SET status = 'approved', teacher_comment = N'Verified' WHERE dispute_id = :did"
                ),
                {"did": row["dispute_id"]},
            )
            conn.execute(
                text("UPDATE dbo.attendance_records SET final_status = 'Present' WHERE attendance_id = :aid"),
                {"aid": row["attendance_id"]},
            )
            disp = conn.execute(
                text("SELECT display_status FROM dbo.vw_StudentSessionHistory WHERE attendance_id = :aid"),
                {"aid": row["attendance_id"]},
            ).scalar_one()
            assert disp == "Dispute Approved", f"Expected 'Dispute Approved', got {disp!r}"
            print("      OK: dbo.vw_StudentSessionHistory computed display_status = 'Dispute Approved'")
        finally:
            trans.rollback()


def persist_sample_chr_report() -> None:
    print(f"[4/5] Persisting real CHR report from {SAMPLE_CHR_PATH} ...")
    assert SAMPLE_CHR_PATH.is_file(), f"Missing CHR sample JSON: {SAMPLE_CHR_PATH}"
    payload = json.loads(SAMPLE_CHR_PATH.read_text(encoding="utf-8"))

    with SessionLocal() as db:
        venue = db.execute(
            text(
                "SELECT venue_id, venue_code, venue_alias FROM dbo.venues "
                "WHERE venue_code = :v OR venue_alias = :v"
            ),
            {"v": payload["venue"]},
        ).mappings().one()
        assert venue["venue_code"] == "Lt1", f"Expected L1 -> Lt1 mapping, got {venue['venue_code']}"

        teacher = db.execute(
            text("SELECT user_id, full_name, ai_identity_key FROM dbo.users WHERE ai_identity_key = :k"),
            {"k": payload["scheduled_teacher_id"]},
        ).mappings().one()

        session_row = db.execute(
            text(
                "SELECT session_id, session_code, venue_id, scheduled_teacher_id "
                "FROM dbo.lecture_sessions WHERE session_code = :sc"
            ),
            {"sc": payload["session_id"]},
        ).mappings().one()
        assert session_row["venue_id"] == venue["venue_id"]
        assert session_row["scheduled_teacher_id"] == teacher["user_id"]

        camera_id = db.execute(
            text("SELECT camera_id FROM dbo.cameras WHERE venue_id = :vid"),
            {"vid": venue["venue_id"]},
        ).scalar_one_or_none()

        diag = payload.get("diagnostics") or {}
        run_id = db.execute(
            text(
                "INSERT INTO dbo.ai_processing_runs "
                "(session_id, venue_id, camera_id, module_type, run_status, source_video_path, annotated_video_path, sampled_frames, processing_sec, diagnostics_json, finished_at) "
                "OUTPUT INSERTED.run_id "
                "VALUES (:sid, :vid, :cid, 'TeacherCHR', 'Completed', :src, :ann, :frames, :psec, :djson, SYSUTCDATETIME())"
            ),
            {
                "sid": session_row["session_id"],
                "vid": venue["venue_id"],
                "cid": camera_id,
                "src": str(SAMPLE_CHR_PATH),
                "ann": diag.get("annotated_video"),
                "frames": diag.get("sampled_frames"),
                "psec": diag.get("processing_sec"),
                "djson": json.dumps(diag),
            },
        ).scalar_one()

        held_status = payload["held_status"]
        if held_status == "Held on Time":
            held_status = "Held On Time"

        params = {
            "sid": session_row["session_id"],
            "run_id": run_id,
            "tin": payload["actual_time_in"],
            "tout": payload["actual_time_out"],
            "late": payload["late_in_minutes"],
            "early": payload["early_out_minutes"],
            "active_sec": payload["active_presence_seconds"],
            "cov": payload["presence_coverage_pct"],
            "held": held_status,
            "eobs": payload["entry_observed"],
            "xobs": payload["exit_observed"],
            "wrong": 1 if diag.get("wrong_teacher_detected") else 0,
            "flags": json.dumps(payload.get("flags", [])),
            "evidence": json.dumps(payload.get("evidence_frames", {})),
            "diag": json.dumps(diag),
        }

        existing = db.execute(
            text("SELECT chr_id FROM dbo.teacher_chr_reports WHERE session_id = :sid"),
            {"sid": session_row["session_id"]},
        ).scalar_one_or_none()

        if existing is None:
            db.execute(
                text(
                    "INSERT INTO dbo.teacher_chr_reports "
                    "(session_id, run_id, actual_time_in, actual_time_out, late_in_minutes, early_out_minutes, "
                    "active_presence_seconds, presence_coverage_pct, held_status, entry_observed, exit_observed, "
                    "wrong_teacher_detected, flags_json, evidence_frames_json, diagnostics_json) "
                    "VALUES (:sid, :run_id, :tin, :tout, :late, :early, :active_sec, :cov, :held, :eobs, :xobs, :wrong, :flags, :evidence, :diag)"
                ),
                params,
            )
            op = "Inserted"
        else:
            db.execute(
                text(
                    "UPDATE dbo.teacher_chr_reports SET "
                    "run_id = :run_id, actual_time_in = :tin, actual_time_out = :tout, "
                    "late_in_minutes = :late, early_out_minutes = :early, "
                    "active_presence_seconds = :active_sec, presence_coverage_pct = :cov, "
                    "held_status = :held, entry_observed = :eobs, exit_observed = :xobs, "
                    "wrong_teacher_detected = :wrong, flags_json = :flags, "
                    "evidence_frames_json = :evidence, diagnostics_json = :diag, updated_at = SYSUTCDATETIME() "
                    "WHERE session_id = :sid"
                ),
                params,
            )
            op = "Updated"

        db.commit()

        grid = db.execute(
            text(
                "SELECT session_code, venue_code, venue_alias, teacher_name, teacher_ai_key, held_status, active_presence_seconds, presence_coverage_pct "
                "FROM dbo.vw_ClassHeldReportGrid WHERE session_code = :sc"
            ),
            {"sc": payload["session_id"]},
        ).mappings().one()
        print(
            f"      {op} CHR report (run_id={run_id}): "
            f"session={grid['session_code']}, venue={payload['venue']}->{grid['venue_code']}, "
            f"teacher={grid['teacher_ai_key']} ({grid['teacher_name']}), "
            f"held_status={grid['held_status']}, coverage={grid['presence_coverage_pct']}%"
        )


def main() -> None:
    verify_connection_and_objects()
    verify_security_and_views()
    verify_constraints_rolled_back()
    persist_sample_chr_report()
    print("[5/5] All MEyeProDB checks passed.")


if __name__ == "__main__":
    main()
