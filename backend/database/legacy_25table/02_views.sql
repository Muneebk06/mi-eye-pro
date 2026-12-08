/* ============================================================================
   MEyeProDB - 02_views.sql
   Creates 5 reporting Views and covering nonclustered indexes.
   Cleanly re-runnable on MEyeProDB.
   ============================================================================ */

SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
GO

USE MEyeProDB;
GO

SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
GO

/* ============================================================================
   Covering Nonclustered Indexes
   ============================================================================ */

IF EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_users_role_active' AND object_id = OBJECT_ID(N'dbo.users'))
    DROP INDEX IX_users_role_active ON dbo.users;
GO
CREATE NONCLUSTERED INDEX IX_users_role_active
    ON dbo.users (role, is_active)
    INCLUDE (full_name, email, employee_no, arid_no, ai_identity_key, section_id);
GO

IF EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_lecture_sessions_date_offering' AND object_id = OBJECT_ID(N'dbo.lecture_sessions'))
    DROP INDEX IX_lecture_sessions_date_offering ON dbo.lecture_sessions;
GO
CREATE NONCLUSTERED INDEX IX_lecture_sessions_date_offering
    ON dbo.lecture_sessions (session_date, offering_id)
    INCLUDE (scheduled_teacher_id, venue_id, scheduled_start, scheduled_end, session_state, is_swapped);
GO

IF EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_attendance_records_student_final' AND object_id = OBJECT_ID(N'dbo.attendance_records'))
    DROP INDEX IX_attendance_records_student_final ON dbo.attendance_records;
GO
CREATE NONCLUSTERED INDEX IX_attendance_records_student_final
    ON dbo.attendance_records (student_id, final_status)
    INCLUDE (session_id, detected_count, ai_status, is_proxy_suspect);
GO

IF EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_attendance_records_session_final' AND object_id = OBJECT_ID(N'dbo.attendance_records'))
    DROP INDEX IX_attendance_records_session_final ON dbo.attendance_records;
GO
CREATE NONCLUSTERED INDEX IX_attendance_records_session_final
    ON dbo.attendance_records (session_id, final_status)
    INCLUDE (student_id, detected_count, ai_status, is_proxy_suspect);
GO

IF EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_attendance_disputes_status_student' AND object_id = OBJECT_ID(N'dbo.attendance_disputes'))
    DROP INDEX IX_attendance_disputes_status_student ON dbo.attendance_disputes;
GO
CREATE NONCLUSTERED INDEX IX_attendance_disputes_status_student
    ON dbo.attendance_disputes (status, student_id)
    INCLUDE (attendance_id, submitted_at, decided_at);
GO

IF EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_teacher_chr_reports_status' AND object_id = OBJECT_ID(N'dbo.teacher_chr_reports'))
    DROP INDEX IX_teacher_chr_reports_status ON dbo.teacher_chr_reports;
GO
CREATE NONCLUSTERED INDEX IX_teacher_chr_reports_status
    ON dbo.teacher_chr_reports (held_status)
    INCLUDE (session_id, actual_time_in, actual_time_out, late_in_minutes, early_out_minutes, presence_coverage_pct);
GO

IF EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_student_alerts_type_created' AND object_id = OBJECT_ID(N'dbo.student_alerts'))
    DROP INDEX IX_student_alerts_type_created ON dbo.student_alerts;
GO
CREATE NONCLUSTERED INDEX IX_student_alerts_type_created
    ON dbo.student_alerts (alert_type, is_resolved, created_at DESC)
    INCLUDE (student_id, session_id, confidence);
GO

IF EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_gate_entry_logs_student_time' AND object_id = OBJECT_ID(N'dbo.gate_entry_logs'))
    DROP INDEX IX_gate_entry_logs_student_time ON dbo.gate_entry_logs;
GO
CREATE NONCLUSTERED INDEX IX_gate_entry_logs_student_time
    ON dbo.gate_entry_logs (student_id, detected_at DESC)
    INCLUDE (venue_id, confidence, is_matched);
GO

IF EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_notifications_role_created' AND object_id = OBJECT_ID(N'dbo.notifications'))
    DROP INDEX IX_notifications_role_created ON dbo.notifications;
GO
CREATE NONCLUSTERED INDEX IX_notifications_role_created
    ON dbo.notifications (target_role, is_read, created_at DESC)
    INCLUDE (target_user_id, target_section_id, notice_type, title);
GO

IF EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_timetable_slots_active_day' AND object_id = OBJECT_ID(N'dbo.timetable_slots'))
    DROP INDEX IX_timetable_slots_active_day ON dbo.timetable_slots;
GO
CREATE NONCLUSTERED INDEX IX_timetable_slots_active_day
    ON dbo.timetable_slots (is_active, day_of_week, start_time)
    INCLUDE (offering_id, venue_id, end_time);
GO

/* ============================================================================
   Reporting Views (5)
   ============================================================================ */

/* 1. Student Attendance Summary (overall & shortage threshold 75%) */
CREATE OR ALTER VIEW dbo.vw_StudentAttendanceSummary
AS
SELECT
    u.user_id                                                   AS student_id,
    u.full_name,
    u.arid_no,
    u.ai_identity_key,
    s.section_id,
    s.section_code,
    co.offering_id,
    acs.academic_session_id,
    acs.session_name,
    c.course_id,
    c.course_code,
    c.short_name,
    c.course_name,
    COUNT(ar.attendance_id)                                     AS total_sessions,
    SUM(CASE WHEN ar.final_status = 'Present' THEN 1 ELSE 0 END) AS attended_sessions,
    CASE
        WHEN COUNT(ar.attendance_id) = 0 THEN CAST(100.00 AS DECIMAL(5,2))
        ELSE CAST(ROUND(100.0 * SUM(CASE WHEN ar.final_status = 'Present' THEN 1 ELSE 0 END) / COUNT(ar.attendance_id), 2) AS DECIMAL(5,2))
    END                                                         AS attendance_pct,
    CASE
        WHEN COUNT(ar.attendance_id) > 0
         AND (100.0 * SUM(CASE WHEN ar.final_status = 'Present' THEN 1 ELSE 0 END) / COUNT(ar.attendance_id)) < 75.0
            THEN CAST(1 AS BIT)
        ELSE CAST(0 AS BIT)
    END                                                         AS is_shortage,
    CASE
        WHEN COUNT(ar.attendance_id) = 0 THEN 0
        WHEN (100.0 * SUM(CASE WHEN ar.final_status = 'Present' THEN 1 ELSE 0 END) / COUNT(ar.attendance_id)) >= 75.0 THEN 0
        ELSE CAST(CEILING(3.0 * COUNT(ar.attendance_id) - 4.0 * SUM(CASE WHEN ar.final_status = 'Present' THEN 1 ELSE 0 END)) AS INT)
    END                                                         AS classes_needed
FROM dbo.student_course_enrollments AS sce
INNER JOIN dbo.users AS u
    ON u.user_id = sce.student_id
INNER JOIN dbo.course_offerings AS co
    ON co.offering_id = sce.offering_id
INNER JOIN dbo.academic_sessions AS acs
    ON acs.academic_session_id = co.academic_session_id
INNER JOIN dbo.sections AS s
    ON s.section_id = co.section_id
INNER JOIN dbo.courses AS c
    ON c.course_id = co.course_id
LEFT JOIN dbo.lecture_sessions AS ls
    ON ls.offering_id = co.offering_id
   AND ls.session_state = 'Completed'
LEFT JOIN dbo.attendance_records AS ar
    ON ar.session_id = ls.session_id
   AND ar.student_id = sce.student_id
WHERE sce.is_active = 1
  AND u.role = 'student'
  AND u.is_active = 1
GROUP BY
    u.user_id,
    u.full_name,
    u.arid_no,
    u.ai_identity_key,
    s.section_id,
    s.section_code,
    co.offering_id,
    acs.academic_session_id,
    acs.session_name,
    c.course_id,
    c.course_code,
    c.short_name,
    c.course_name;
GO

/* 2. Class Held Report Grid (Director / Teacher CHR view) */
CREATE OR ALTER VIEW dbo.vw_ClassHeldReportGrid
AS
SELECT
    ls.session_id,
    ls.session_code,
    ls.session_date,
    s.section_code,
    c.course_code,
    c.short_name                   AS course_short,
    c.course_name,
    ls.scheduled_teacher_id        AS teacher_id,
    t.full_name                    AS teacher_name,
    t.employee_no,
    t.ai_identity_key              AS teacher_ai_key,
    v.venue_id,
    v.venue_code,
    v.venue_alias,
    v.is_monitorable,
    ls.scheduled_start,
    ls.scheduled_end,
    ls.session_state,
    ls.is_swapped,
    ls.schedule_remark,
    chr.chr_id,
    chr.actual_time_in,
    chr.actual_time_out,
    chr.late_in_minutes,
    chr.early_out_minutes,
    chr.active_presence_seconds,
    chr.presence_coverage_pct,
    chr.held_status,
    chr.entry_observed,
    chr.exit_observed,
    chr.wrong_teacher_detected,
    dr.remark_id,
    dr.status                      AS director_remark_status,
    dr.remark_text                 AS director_remark_text
FROM dbo.lecture_sessions AS ls
INNER JOIN dbo.course_offerings AS co
    ON co.offering_id = ls.offering_id
INNER JOIN dbo.sections AS s
    ON s.section_id = co.section_id
INNER JOIN dbo.courses AS c
    ON c.course_id = co.course_id
INNER JOIN dbo.users AS t
    ON t.user_id = ls.scheduled_teacher_id
INNER JOIN dbo.venues AS v
    ON v.venue_id = ls.venue_id
LEFT JOIN dbo.teacher_chr_reports AS chr
    ON chr.session_id = ls.session_id
LEFT JOIN dbo.director_remarks AS dr
    ON dr.session_id = ls.session_id;
GO

/* 3. Student Session History (with computed display_status) */
CREATE OR ALTER VIEW dbo.vw_StudentSessionHistory
AS
SELECT
    ar.attendance_id,
    ls.session_id,
    ls.session_code,
    ls.session_date,
    ls.scheduled_start,
    ls.scheduled_end,
    ar.student_id,
    stu.full_name              AS student_name,
    stu.arid_no,
    stu.ai_identity_key        AS student_ai_key,
    s.section_code,
    c.course_code,
    c.short_name               AS course_short,
    c.course_name,
    t.full_name                AS teacher_name,
    v.venue_code,
    ar.detected_count,
    ar.total_captures,
    ar.ai_status,
    ar.final_status,
    CASE
        WHEN d.status = 'approved' THEN 'Dispute Approved'
        ELSE ar.final_status
    END                        AS display_status,
    ar.is_override,
    ar.is_proxy_suspect,
    d.dispute_id,
    d.status                   AS dispute_status,
    d.reason                   AS dispute_reason,
    d.has_photo,
    d.teacher_comment,
    d.submitted_at             AS dispute_submitted_at,
    d.decided_at               AS dispute_decided_at
FROM dbo.attendance_records AS ar
INNER JOIN dbo.lecture_sessions AS ls
    ON ls.session_id = ar.session_id
INNER JOIN dbo.course_offerings AS co
    ON co.offering_id = ls.offering_id
INNER JOIN dbo.sections AS s
    ON s.section_id = co.section_id
INNER JOIN dbo.courses AS c
    ON c.course_id = co.course_id
INNER JOIN dbo.users AS t
    ON t.user_id = ls.scheduled_teacher_id
INNER JOIN dbo.venues AS v
    ON v.venue_id = ls.venue_id
INNER JOIN dbo.users AS stu
    ON stu.user_id = ar.student_id
LEFT JOIN dbo.attendance_disputes AS d
    ON d.attendance_id = ar.attendance_id;
GO

/* 4. Teacher Alerts Feed (Mobile, Bunk, Proxy) */
CREATE OR ALTER VIEW dbo.vw_TeacherAlertsFeed
AS
SELECT
    sa.alert_id,
    sa.alert_type,
    sa.student_id,
    stu.full_name              AS student_name,
    stu.arid_no,
    s.section_code,
    c.course_code,
    c.short_name               AS course_short,
    c.course_name,
    ls.scheduled_teacher_id    AS teacher_id,
    t.full_name                AS teacher_name,
    ls.session_id,
    ls.session_code,
    ls.session_date,
    ls.scheduled_start,
    v.venue_code,
    sa.gate_log_id,
    gl.detected_at             AS gate_detected_at,
    sa.confidence,
    sa.evidence_image_path,
    sa.details,
    sa.is_resolved,
    sa.created_at
FROM dbo.student_alerts AS sa
INNER JOIN dbo.users AS stu
    ON stu.user_id = sa.student_id
INNER JOIN dbo.lecture_sessions AS ls
    ON ls.session_id = sa.session_id
INNER JOIN dbo.course_offerings AS co
    ON co.offering_id = ls.offering_id
INNER JOIN dbo.sections AS s
    ON s.section_id = co.section_id
INNER JOIN dbo.courses AS c
    ON c.course_id = co.course_id
INNER JOIN dbo.users AS t
    ON t.user_id = ls.scheduled_teacher_id
INNER JOIN dbo.venues AS v
    ON v.venue_id = ls.venue_id
LEFT JOIN dbo.gate_entry_logs AS gl
    ON gl.gate_log_id = sa.gate_log_id;
GO

/* 5. Active Timetable Grid */
CREATE OR ALTER VIEW dbo.vw_ActiveTimetableGrid
AS
SELECT
    ts.slot_id,
    acs.session_name           AS academic_session_name,
    ts.day_of_week,
    CASE ts.day_of_week
        WHEN 1 THEN 'Mon'
        WHEN 2 THEN 'Tue'
        WHEN 3 THEN 'Wed'
        WHEN 4 THEN 'Thu'
        WHEN 5 THEN 'Fri'
        WHEN 6 THEN 'Sat'
        ELSE 'Sun'
    END                        AS day_name,
    ts.start_time,
    ts.end_time,
    s.section_id,
    s.section_code,
    c.course_id,
    c.course_code,
    c.short_name               AS course_short,
    c.course_name,
    t.user_id                  AS teacher_id,
    t.full_name                AS teacher_name,
    t.ai_identity_key          AS teacher_ai_key,
    v.venue_id,
    v.venue_code,
    v.venue_alias,
    v.venue_type,
    v.is_monitorable,
    co.offering_id
FROM dbo.timetable_slots AS ts
INNER JOIN dbo.course_offerings AS co
    ON co.offering_id = ts.offering_id
INNER JOIN dbo.academic_sessions AS acs
    ON acs.academic_session_id = co.academic_session_id
INNER JOIN dbo.sections AS s
    ON s.section_id = co.section_id
INNER JOIN dbo.courses AS c
    ON c.course_id = co.course_id
INNER JOIN dbo.users AS t
    ON t.user_id = co.teacher_id
INNER JOIN dbo.venues AS v
    ON v.venue_id = ts.venue_id
WHERE ts.is_active = 1
  AND co.is_active = 1
  AND s.is_active = 1
  AND c.is_active = 1
  AND v.is_active = 1;
GO
