/* ============================================================================
   MEyeProDB - 01_schema.sql
   Microsoft SQL Server 2022 (Express Edition compatible)
   Idempotent database & 25-table schema creation in strict Parent -> Child order.
   All FKs use ON DELETE NO ACTION to prevent multi-cascade path errors (Msg 1785).
   ============================================================================ */

SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
GO

USE master;
GO

IF DB_ID(N'MEyeProDB') IS NOT NULL
BEGIN
    ALTER DATABASE MEyeProDB SET SINGLE_USER WITH ROLLBACK IMMEDIATE;
    DROP DATABASE MEyeProDB;
END;
GO

CREATE DATABASE MEyeProDB;
GO

USE MEyeProDB;
GO

SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
GO

/* 1. Departments */
CREATE TABLE dbo.departments (
    department_id   INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_departments PRIMARY KEY,
    department_code NVARCHAR(20)      NOT NULL CONSTRAINT UQ_departments_code UNIQUE,
    department_name NVARCHAR(100)     NOT NULL CONSTRAINT UQ_departments_name UNIQUE,
    created_at      DATETIME2(0)      NOT NULL CONSTRAINT DF_departments_created_at DEFAULT SYSUTCDATETIME()
);
GO

/* 2. Academic Sessions */
CREATE TABLE dbo.academic_sessions (
    academic_session_id INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_academic_sessions PRIMARY KEY,
    session_name        NVARCHAR(50)      NOT NULL CONSTRAINT UQ_academic_sessions_name UNIQUE,
    start_date          DATE              NOT NULL,
    end_date            DATE              NOT NULL,
    is_current          BIT               NOT NULL CONSTRAINT DF_academic_sessions_is_current DEFAULT 0,
    created_at          DATETIME2(0)      NOT NULL CONSTRAINT DF_academic_sessions_created_at DEFAULT SYSUTCDATETIME(),
    CONSTRAINT CK_academic_sessions_dates CHECK (end_date > start_date)
);
GO

CREATE UNIQUE NONCLUSTERED INDEX UX_academic_sessions_current
    ON dbo.academic_sessions (is_current)
    WHERE is_current = 1;
GO

/* 3. Sections */
CREATE TABLE dbo.sections (
    section_id          INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_sections PRIMARY KEY,
    section_code        NVARCHAR(30)      NOT NULL CONSTRAINT UQ_sections_code UNIQUE,
    discipline          NVARCHAR(20)      NOT NULL,
    academic_session_id INT               NOT NULL CONSTRAINT FK_sections_academic_session FOREIGN KEY REFERENCES dbo.academic_sessions(academic_session_id) ON DELETE NO ACTION,
    department_id       INT               NOT NULL CONSTRAINT FK_sections_department FOREIGN KEY REFERENCES dbo.departments(department_id) ON DELETE NO ACTION,
    is_active           BIT               NOT NULL CONSTRAINT DF_sections_is_active DEFAULT 1,
    created_at          DATETIME2(0)      NOT NULL CONSTRAINT DF_sections_created_at DEFAULT SYSUTCDATETIME()
);
GO

/* 4. Users (Admin, Director, Teacher, Student) */
CREATE TABLE dbo.users (
    user_id         INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_users PRIMARY KEY,
    full_name       NVARCHAR(120)     NOT NULL,
    email           NVARCHAR(150)     NULL,
    password_hash   NVARCHAR(255)     NOT NULL,
    role            VARCHAR(20)       NOT NULL CONSTRAINT CK_users_role CHECK (role IN ('admin', 'director', 'teacher', 'student')),
    employee_no     NVARCHAR(30)      NULL,
    arid_no         NVARCHAR(30)      NULL,
    ai_identity_key NVARCHAR(100)     NULL,
    department_id   INT               NULL CONSTRAINT FK_users_department FOREIGN KEY REFERENCES dbo.departments(department_id) ON DELETE NO ACTION,
    section_id      INT               NULL CONSTRAINT FK_users_section FOREIGN KEY REFERENCES dbo.sections(section_id) ON DELETE NO ACTION,
    is_active       BIT               NOT NULL CONSTRAINT DF_users_is_active DEFAULT 1,
    push_enabled    BIT               NOT NULL CONSTRAINT DF_users_push_enabled DEFAULT 1,
    created_at      DATETIME2(0)      NOT NULL CONSTRAINT DF_users_created_at DEFAULT SYSUTCDATETIME(),
    updated_at      DATETIME2(0)      NOT NULL CONSTRAINT DF_users_updated_at DEFAULT SYSUTCDATETIME(),
    CONSTRAINT CK_users_student_fields CHECK (role <> 'student' OR (arid_no IS NOT NULL AND section_id IS NOT NULL)),
    CONSTRAINT CK_users_teacher_fields CHECK (role <> 'teacher' OR employee_no IS NOT NULL)
);
GO

CREATE UNIQUE NONCLUSTERED INDEX UX_users_email
    ON dbo.users (email)
    WHERE email IS NOT NULL;
GO

CREATE UNIQUE NONCLUSTERED INDEX UX_users_employee_no
    ON dbo.users (employee_no)
    WHERE employee_no IS NOT NULL;
GO

CREATE UNIQUE NONCLUSTERED INDEX UX_users_arid_no
    ON dbo.users (arid_no)
    WHERE arid_no IS NOT NULL;
GO

CREATE UNIQUE NONCLUSTERED INDEX UX_users_ai_identity_key
    ON dbo.users (ai_identity_key)
    WHERE ai_identity_key IS NOT NULL;
GO

/* 5. Courses */
CREATE TABLE dbo.courses (
    course_id     INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_courses PRIMARY KEY,
    course_code   NVARCHAR(20)      NOT NULL CONSTRAINT UQ_courses_code UNIQUE,
    short_name    NVARCHAR(20)      NOT NULL,
    course_name   NVARCHAR(120)     NOT NULL,
    department_id INT               NOT NULL CONSTRAINT FK_courses_department FOREIGN KEY REFERENCES dbo.departments(department_id) ON DELETE NO ACTION,
    credit_hours  TINYINT           NOT NULL CONSTRAINT DF_courses_credit_hours DEFAULT 3 CONSTRAINT CK_courses_credit_hours CHECK (credit_hours BETWEEN 1 AND 6),
    is_active     BIT               NOT NULL CONSTRAINT DF_courses_is_active DEFAULT 1
);
GO

/* 6. Course Offerings (Section + Course + Primary Teacher per Academic Session) */
CREATE TABLE dbo.course_offerings (
    offering_id         INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_course_offerings PRIMARY KEY,
    academic_session_id INT               NOT NULL CONSTRAINT FK_offerings_academic_session FOREIGN KEY REFERENCES dbo.academic_sessions(academic_session_id) ON DELETE NO ACTION,
    section_id          INT               NOT NULL CONSTRAINT FK_offerings_section FOREIGN KEY REFERENCES dbo.sections(section_id) ON DELETE NO ACTION,
    course_id           INT               NOT NULL CONSTRAINT FK_offerings_course FOREIGN KEY REFERENCES dbo.courses(course_id) ON DELETE NO ACTION,
    teacher_id          INT               NOT NULL CONSTRAINT FK_offerings_teacher FOREIGN KEY REFERENCES dbo.users(user_id) ON DELETE NO ACTION,
    is_active           BIT               NOT NULL CONSTRAINT DF_offerings_is_active DEFAULT 1,
    CONSTRAINT UQ_course_offerings_key UNIQUE (academic_session_id, section_id, course_id)
);
GO

/* 7. Student Course Enrollments */
CREATE TABLE dbo.student_course_enrollments (
    enrollment_id INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_student_course_enrollments PRIMARY KEY,
    offering_id   INT               NOT NULL CONSTRAINT FK_enrollments_offering FOREIGN KEY REFERENCES dbo.course_offerings(offering_id) ON DELETE NO ACTION,
    student_id    INT               NOT NULL CONSTRAINT FK_enrollments_student FOREIGN KEY REFERENCES dbo.users(user_id) ON DELETE NO ACTION,
    is_active     BIT               NOT NULL CONSTRAINT DF_enrollments_is_active DEFAULT 1,
    enrolled_at   DATETIME2(0)      NOT NULL CONSTRAINT DF_enrollments_enrolled_at DEFAULT SYSUTCDATETIME(),
    CONSTRAINT UQ_student_course_enrollments UNIQUE (offering_id, student_id)
);
GO

/* 8. Venues (Lt1-Lt3, Lab1-Lab5, Online, Gate1) */
CREATE TABLE dbo.venues (
    venue_id               INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_venues PRIMARY KEY,
    venue_code             NVARCHAR(30)      NOT NULL CONSTRAINT UQ_venues_code UNIQUE,
    venue_alias            NVARCHAR(30)      NULL,
    venue_type             VARCHAR(20)       NOT NULL CONSTRAINT CK_venues_type CHECK (venue_type IN ('LectureTheater', 'Lab', 'Online', 'Gate')),
    is_monitorable         BIT               NOT NULL CONSTRAINT DF_venues_is_monitorable DEFAULT 1,
    capacity               INT               NULL CONSTRAINT CK_venues_capacity CHECK (capacity IS NULL OR capacity > 0),
    teaching_zone_roi_json NVARCHAR(MAX)     NULL CONSTRAINT CK_venues_roi_json CHECK (teaching_zone_roi_json IS NULL OR ISJSON(teaching_zone_roi_json) = 1),
    is_active              BIT               NOT NULL CONSTRAINT DF_venues_is_active DEFAULT 1
);
GO

CREATE UNIQUE NONCLUSTERED INDEX UX_venues_alias
    ON dbo.venues (venue_alias)
    WHERE venue_alias IS NOT NULL;
GO

/* 9. Cameras (Strictly 1 camera per physical venue) */
CREATE TABLE dbo.cameras (
    camera_id        INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_cameras PRIMARY KEY,
    venue_id         INT               NOT NULL CONSTRAINT FK_cameras_venue FOREIGN KEY REFERENCES dbo.venues(venue_id) ON DELETE NO ACTION CONSTRAINT UQ_cameras_venue UNIQUE,
    camera_code      NVARCHAR(40)      NOT NULL CONSTRAINT UQ_cameras_code UNIQUE,
    camera_position  VARCHAR(20)       NOT NULL CONSTRAINT CK_cameras_position CHECK (camera_position IN ('Front', 'Back', 'Gate')),
    stream_url       NVARCHAR(300)     NULL,
    zone_config_path NVARCHAR(400)     NULL,
    is_active        BIT               NOT NULL CONSTRAINT DF_cameras_is_active DEFAULT 1,
    created_at       DATETIME2(0)      NOT NULL CONSTRAINT DF_cameras_created_at DEFAULT SYSUTCDATETIME()
);
GO

/* 10. Timetable Uploads */
CREATE TABLE dbo.timetable_uploads (
    upload_id            INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_timetable_uploads PRIMARY KEY,
    academic_session_id  INT               NOT NULL CONSTRAINT FK_uploads_academic_session FOREIGN KEY REFERENCES dbo.academic_sessions(academic_session_id) ON DELETE NO ACTION,
    uploaded_by          INT               NOT NULL CONSTRAINT FK_uploads_user FOREIGN KEY REFERENCES dbo.users(user_id) ON DELETE NO ACTION,
    file_name            NVARCHAR(255)     NOT NULL,
    parsed_classes_count INT               NOT NULL CONSTRAINT CK_uploads_count CHECK (parsed_classes_count >= 0),
    status               VARCHAR(20)       NOT NULL CONSTRAINT DF_uploads_status DEFAULT 'Applied' CONSTRAINT CK_uploads_status CHECK (status IN ('Applied', 'Failed', 'Superseded')),
    uploaded_at          DATETIME2(0)      NOT NULL CONSTRAINT DF_uploads_uploaded_at DEFAULT SYSUTCDATETIME()
);
GO

/* 11. Timetable Slots (Recurring Weekly Schedule) */
CREATE TABLE dbo.timetable_slots (
    slot_id     INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_timetable_slots PRIMARY KEY,
    offering_id INT               NOT NULL CONSTRAINT FK_slots_offering FOREIGN KEY REFERENCES dbo.course_offerings(offering_id) ON DELETE NO ACTION,
    venue_id    INT               NOT NULL CONSTRAINT FK_slots_venue FOREIGN KEY REFERENCES dbo.venues(venue_id) ON DELETE NO ACTION,
    upload_id   INT               NULL CONSTRAINT FK_slots_upload FOREIGN KEY REFERENCES dbo.timetable_uploads(upload_id) ON DELETE NO ACTION,
    day_of_week TINYINT           NOT NULL CONSTRAINT CK_slots_dow CHECK (day_of_week BETWEEN 1 AND 7),
    start_time  TIME(0)           NOT NULL,
    end_time    TIME(0)           NOT NULL,
    is_active   BIT               NOT NULL CONSTRAINT DF_slots_is_active DEFAULT 1,
    created_at  DATETIME2(0)      NOT NULL CONSTRAINT DF_slots_created_at DEFAULT SYSUTCDATETIME(),
    CONSTRAINT CK_slots_time CHECK (end_time > start_time)
);
GO

CREATE UNIQUE NONCLUSTERED INDEX UX_timetable_slots_active_offering
    ON dbo.timetable_slots (offering_id, day_of_week, start_time)
    WHERE is_active = 1;
GO

/* 12. Lecture Sessions (Dated Session Instances; single scheduled_teacher_id) */
CREATE TABLE dbo.lecture_sessions (
    session_id           INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_lecture_sessions PRIMARY KEY,
    session_code         NVARCHAR(60)      NOT NULL CONSTRAINT UQ_lecture_sessions_code UNIQUE,
    slot_id              INT               NULL CONSTRAINT FK_sessions_slot FOREIGN KEY REFERENCES dbo.timetable_slots(slot_id) ON DELETE NO ACTION,
    offering_id          INT               NOT NULL CONSTRAINT FK_sessions_offering FOREIGN KEY REFERENCES dbo.course_offerings(offering_id) ON DELETE NO ACTION,
    scheduled_teacher_id INT               NOT NULL CONSTRAINT FK_sessions_teacher FOREIGN KEY REFERENCES dbo.users(user_id) ON DELETE NO ACTION,
    venue_id             INT               NOT NULL CONSTRAINT FK_sessions_venue FOREIGN KEY REFERENCES dbo.venues(venue_id) ON DELETE NO ACTION,
    session_date         DATE              NOT NULL,
    scheduled_start      TIME(0)           NOT NULL,
    scheduled_end        TIME(0)           NOT NULL,
    session_state        VARCHAR(20)       NOT NULL CONSTRAINT DF_sessions_state DEFAULT 'Scheduled' CONSTRAINT CK_sessions_state CHECK (session_state IN ('Scheduled', 'Completed', 'Rescheduled', 'Cancelled')),
    is_swapped           BIT               NOT NULL CONSTRAINT DF_sessions_is_swapped DEFAULT 0,
    schedule_remark      NVARCHAR(255)     NULL,
    video_path           NVARCHAR(500)     NULL,
    created_at           DATETIME2(0)      NOT NULL CONSTRAINT DF_sessions_created_at DEFAULT SYSUTCDATETIME(),
    CONSTRAINT CK_sessions_time CHECK (scheduled_end > scheduled_start)
);
GO

CREATE UNIQUE NONCLUSTERED INDEX UX_lecture_sessions_active_venue_slot
    ON dbo.lecture_sessions (venue_id, session_date, scheduled_start)
    WHERE session_state IN ('Scheduled', 'Completed');
GO

/* 13. Enrollment Photos (Media paths on disk) */
CREATE TABLE dbo.enrollment_photos (
    photo_id       INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_enrollment_photos PRIMARY KEY,
    user_id        INT               NOT NULL CONSTRAINT FK_photos_user FOREIGN KEY REFERENCES dbo.users(user_id) ON DELETE NO ACTION,
    file_path      NVARCHAR(500)     NOT NULL,
    sha256_hex     CHAR(64)          NULL,
    view_label     VARCHAR(30)       NULL,
    det_confidence DECIMAL(5,4)      NULL CONSTRAINT CK_photos_conf CHECK (det_confidence IS NULL OR det_confidence BETWEEN 0 AND 1),
    is_active      BIT               NOT NULL CONSTRAINT DF_photos_is_active DEFAULT 1,
    uploaded_at    DATETIME2(0)      NOT NULL CONSTRAINT DF_photos_uploaded_at DEFAULT SYSUTCDATETIME()
);
GO

/* 14. Face Embeddings (Packed float32 VARBINARY(MAX) templates) */
CREATE TABLE dbo.face_embeddings (
    embedding_id     INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_face_embeddings PRIMARY KEY,
    user_id          INT               NOT NULL CONSTRAINT FK_embeddings_user FOREIGN KEY REFERENCES dbo.users(user_id) ON DELETE NO ACTION,
    photo_id         INT               NULL CONSTRAINT FK_embeddings_photo FOREIGN KEY REFERENCES dbo.enrollment_photos(photo_id) ON DELETE NO ACTION,
    model_name       VARCHAR(40)       NOT NULL CONSTRAINT CK_embeddings_model CHECK (model_name IN ('FaceNet512', 'Dlib128', 'FaceNet512_Mean')),
    embedding_dim    SMALLINT          NOT NULL CONSTRAINT CK_embeddings_dim CHECK (embedding_dim IN (128, 512)),
    embedding_bytes  VARBINARY(MAX)    NOT NULL CONSTRAINT CK_embeddings_bytes CHECK (DATALENGTH(embedding_bytes) > 0),
    is_mean_template BIT               NOT NULL CONSTRAINT DF_embeddings_is_mean DEFAULT 0,
    is_active        BIT               NOT NULL CONSTRAINT DF_embeddings_is_active DEFAULT 1,
    created_at       DATETIME2(0)      NOT NULL CONSTRAINT DF_embeddings_created_at DEFAULT SYSUTCDATETIME()
);
GO

/* 15. AI Processing Runs */
CREATE TABLE dbo.ai_processing_runs (
    run_id               INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_ai_processing_runs PRIMARY KEY,
    session_id           INT               NULL CONSTRAINT FK_runs_session FOREIGN KEY REFERENCES dbo.lecture_sessions(session_id) ON DELETE NO ACTION,
    venue_id             INT               NULL CONSTRAINT FK_runs_venue FOREIGN KEY REFERENCES dbo.venues(venue_id) ON DELETE NO ACTION,
    camera_id            INT               NULL CONSTRAINT FK_runs_camera FOREIGN KEY REFERENCES dbo.cameras(camera_id) ON DELETE NO ACTION,
    module_type          VARCHAR(30)       NOT NULL CONSTRAINT CK_runs_module_type CHECK (module_type IN ('TeacherCHR', 'StudentAttendance', 'MobileUsage', 'Sitting', 'GateEntry')),
    run_status           VARCHAR(20)       NOT NULL CONSTRAINT DF_runs_status DEFAULT 'Completed' CONSTRAINT CK_runs_status CHECK (run_status IN ('Queued', 'Processing', 'Completed', 'Failed')),
    source_video_path    NVARCHAR(500)     NULL,
    annotated_video_path NVARCHAR(500)     NULL,
    sampled_frames       INT               NULL CONSTRAINT CK_runs_frames CHECK (sampled_frames IS NULL OR sampled_frames >= 0),
    processing_sec       DECIMAL(10,2)     NULL CONSTRAINT CK_runs_proc_sec CHECK (processing_sec IS NULL OR processing_sec >= 0),
    diagnostics_json     NVARCHAR(MAX)     NULL CONSTRAINT CK_runs_diag_json CHECK (diagnostics_json IS NULL OR ISJSON(diagnostics_json) = 1),
    started_at           DATETIME2(0)      NOT NULL CONSTRAINT DF_runs_started_at DEFAULT SYSUTCDATETIME(),
    finished_at          DATETIME2(0)      NULL
);
GO

/* 16. Teacher Class Held Reports (CHR) */
CREATE TABLE dbo.teacher_chr_reports (
    chr_id                  INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_teacher_chr_reports PRIMARY KEY,
    session_id              INT               NOT NULL CONSTRAINT UQ_chr_session UNIQUE CONSTRAINT FK_chr_session FOREIGN KEY REFERENCES dbo.lecture_sessions(session_id) ON DELETE NO ACTION,
    run_id                  INT               NULL CONSTRAINT FK_chr_run FOREIGN KEY REFERENCES dbo.ai_processing_runs(run_id) ON DELETE NO ACTION,
    actual_time_in          TIME(0)           NULL,
    actual_time_out         TIME(0)           NULL,
    late_in_minutes         DECIMAL(6,2)      NULL CONSTRAINT CK_chr_late_in CHECK (late_in_minutes IS NULL OR late_in_minutes >= 0),
    early_out_minutes       DECIMAL(6,2)      NULL CONSTRAINT CK_chr_early_out CHECK (early_out_minutes IS NULL OR early_out_minutes >= 0),
    active_presence_seconds DECIMAL(10,2)     NOT NULL CONSTRAINT DF_chr_active_sec DEFAULT 0 CONSTRAINT CK_chr_active_sec CHECK (active_presence_seconds >= 0),
    presence_coverage_pct   DECIMAL(5,2)      NOT NULL CONSTRAINT DF_chr_cov_pct DEFAULT 0 CONSTRAINT CK_chr_cov_pct CHECK (presence_coverage_pct BETWEEN 0 AND 100),
    held_status             VARCHAR(20)       NOT NULL CONSTRAINT CK_chr_held_status CHECK (held_status IN ('Held On Time', 'Late', 'Not Held')),
    entry_observed          BIT               NULL,
    exit_observed           BIT               NULL,
    wrong_teacher_detected  BIT               NOT NULL CONSTRAINT DF_chr_wrong_teacher DEFAULT 0,
    flags_json              NVARCHAR(MAX)     NULL CONSTRAINT CK_chr_flags_json CHECK (flags_json IS NULL OR ISJSON(flags_json) = 1),
    evidence_frames_json    NVARCHAR(MAX)     NULL CONSTRAINT CK_chr_evidence_json CHECK (evidence_frames_json IS NULL OR ISJSON(evidence_frames_json) = 1),
    diagnostics_json        NVARCHAR(MAX)     NULL CONSTRAINT CK_chr_diag_json CHECK (diagnostics_json IS NULL OR ISJSON(diagnostics_json) = 1),
    created_at              DATETIME2(0)      NOT NULL CONSTRAINT DF_chr_created_at DEFAULT SYSUTCDATETIME(),
    updated_at              DATETIME2(0)      NOT NULL CONSTRAINT DF_chr_updated_at DEFAULT SYSUTCDATETIME()
);
GO

/* 17. Session Activity Modules (Mobile Usage, Sitting, Teacher Tracking) */
CREATE TABLE dbo.session_activity_modules (
    module_result_id INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_session_activity_modules PRIMARY KEY,
    session_id       INT               NOT NULL CONSTRAINT FK_mod_session FOREIGN KEY REFERENCES dbo.lecture_sessions(session_id) ON DELETE NO ACTION,
    run_id           INT               NULL CONSTRAINT FK_mod_run FOREIGN KEY REFERENCES dbo.ai_processing_runs(run_id) ON DELETE NO ACTION,
    module_name      VARCHAR(40)       NOT NULL CONSTRAINT CK_mod_name CHECK (module_name IN ('Mobile Usage', 'Sitting', 'Teacher Tracking')),
    module_state     VARCHAR(20)       NOT NULL CONSTRAINT CK_mod_state CHECK (module_state IN ('ready', 'processing', 'nodata')),
    chip_label       NVARCHAR(60)      NULL,
    summary_text     NVARCHAR(300)     NULL,
    metric_value     DECIMAL(8,2)      NULL,
    details_json     NVARCHAR(MAX)     NULL CONSTRAINT CK_mod_details_json CHECK (details_json IS NULL OR ISJSON(details_json) = 1),
    updated_at       DATETIME2(0)      NOT NULL CONSTRAINT DF_mod_updated_at DEFAULT SYSUTCDATETIME(),
    CONSTRAINT UQ_session_activity_module UNIQUE (session_id, module_name)
);
GO

/* 18. Attendance Records */
CREATE TABLE dbo.attendance_records (
    attendance_id    INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_attendance_records PRIMARY KEY,
    session_id       INT               NOT NULL CONSTRAINT FK_att_session FOREIGN KEY REFERENCES dbo.lecture_sessions(session_id) ON DELETE NO ACTION,
    student_id       INT               NOT NULL CONSTRAINT FK_att_student FOREIGN KEY REFERENCES dbo.users(user_id) ON DELETE NO ACTION,
    detected_count   TINYINT           NOT NULL CONSTRAINT DF_att_detected DEFAULT 0 CONSTRAINT CK_att_detected CHECK (detected_count >= 0),
    total_captures   TINYINT           NOT NULL CONSTRAINT DF_att_total_captures DEFAULT 10 CONSTRAINT CK_att_total_captures CHECK (total_captures > 0),
    ai_status        VARCHAR(20)       NOT NULL CONSTRAINT CK_att_ai_status CHECK (ai_status IN ('Present', 'Absent', 'Uncertain')),
    final_status     VARCHAR(20)       NOT NULL CONSTRAINT CK_att_final_status CHECK (final_status IN ('Present', 'Absent')),
    is_override      BIT               NOT NULL CONSTRAINT DF_att_is_override DEFAULT 0,
    override_by      INT               NULL CONSTRAINT FK_att_override_by FOREIGN KEY REFERENCES dbo.users(user_id) ON DELETE NO ACTION,
    is_proxy_suspect BIT               NOT NULL CONSTRAINT DF_att_is_proxy DEFAULT 0,
    updated_at       DATETIME2(0)      NOT NULL CONSTRAINT DF_att_updated_at DEFAULT SYSUTCDATETIME(),
    CONSTRAINT CK_att_detected_le_total CHECK (detected_count <= total_captures),
    CONSTRAINT UQ_attendance_session_student UNIQUE (session_id, student_id)
);
GO

/* 19. Attendance Capture Hits (10 scheduled frame captures per attendance record) */
CREATE TABLE dbo.attendance_capture_hits (
    capture_hit_id   INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_attendance_capture_hits PRIMARY KEY,
    attendance_id    INT               NOT NULL CONSTRAINT FK_hits_attendance FOREIGN KEY REFERENCES dbo.attendance_records(attendance_id) ON DELETE NO ACTION,
    capture_index    TINYINT           NOT NULL CONSTRAINT CK_hits_index CHECK (capture_index BETWEEN 0 AND 9),
    captured_at      TIME(0)           NOT NULL,
    is_detected      BIT               NOT NULL,
    similarity_score DECIMAL(5,4)      NULL CONSTRAINT CK_hits_similarity CHECK (similarity_score IS NULL OR similarity_score BETWEEN -1 AND 1),
    crop_image_path  NVARCHAR(500)     NULL,
    frame_image_path NVARCHAR(500)     NULL,
    CONSTRAINT UQ_capture_hits_att_idx UNIQUE (attendance_id, capture_index)
);
GO

/* 20. Attendance Disputes */
CREATE TABLE dbo.attendance_disputes (
    dispute_id          INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_attendance_disputes PRIMARY KEY,
    attendance_id       INT               NOT NULL CONSTRAINT UQ_disputes_attendance UNIQUE CONSTRAINT FK_disputes_attendance FOREIGN KEY REFERENCES dbo.attendance_records(attendance_id) ON DELETE NO ACTION,
    student_id          INT               NOT NULL CONSTRAINT FK_disputes_student FOREIGN KEY REFERENCES dbo.users(user_id) ON DELETE NO ACTION,
    reason              NVARCHAR(500)     NOT NULL CONSTRAINT CK_disputes_reason CHECK (LEN(LTRIM(RTRIM(reason))) > 0),
    evidence_photo_path NVARCHAR(500)     NULL,
    has_photo           BIT               NOT NULL CONSTRAINT DF_disputes_has_photo DEFAULT 0,
    status              VARCHAR(20)       NOT NULL CONSTRAINT DF_disputes_status DEFAULT 'pending' CONSTRAINT CK_disputes_status CHECK (status IN ('pending', 'approved', 'rejected')),
    teacher_comment     NVARCHAR(500)     NULL,
    decided_by          INT               NULL CONSTRAINT FK_disputes_decided_by FOREIGN KEY REFERENCES dbo.users(user_id) ON DELETE NO ACTION,
    submitted_at        DATETIME2(0)      NOT NULL CONSTRAINT DF_disputes_submitted_at DEFAULT SYSUTCDATETIME(),
    decided_at          DATETIME2(0)      NULL,
    CONSTRAINT CK_disputes_reject_requires_comment CHECK (
        status <> 'rejected' OR (teacher_comment IS NOT NULL AND LEN(LTRIM(RTRIM(teacher_comment))) > 0)
    )
);
GO

/* 21. Schedule Swaps & Reschedules */
CREATE TABLE dbo.schedule_swaps (
    swap_id               INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_schedule_swaps PRIMARY KEY,
    swap_kind             VARCHAR(20)       NOT NULL CONSTRAINT CK_swaps_kind CHECK (swap_kind IN ('venue', 'time', 'reschedule')),
    from_session_id       INT               NOT NULL CONSTRAINT FK_swaps_from_session FOREIGN KEY REFERENCES dbo.lecture_sessions(session_id) ON DELETE NO ACTION,
    to_session_id         INT               NULL CONSTRAINT FK_swaps_to_session FOREIGN KEY REFERENCES dbo.lecture_sessions(session_id) ON DELETE NO ACTION,
    requested_by_teacher_id INT             NOT NULL CONSTRAINT FK_swaps_req_teacher FOREIGN KEY REFERENCES dbo.users(user_id) ON DELETE NO ACTION,
    target_teacher_id     INT               NULL CONSTRAINT FK_swaps_target_teacher FOREIGN KEY REFERENCES dbo.users(user_id) ON DELETE NO ACTION,
    target_date           DATE              NOT NULL,
    target_start_time     TIME(0)           NULL,
    target_end_time       TIME(0)           NULL,
    target_venue_id       INT               NULL CONSTRAINT FK_swaps_target_venue FOREIGN KEY REFERENCES dbo.venues(venue_id) ON DELETE NO ACTION,
    from_venue_id         INT               NULL CONSTRAINT FK_swaps_from_venue FOREIGN KEY REFERENCES dbo.venues(venue_id) ON DELETE NO ACTION,
    status                VARCHAR(20)       NOT NULL CONSTRAINT DF_swaps_status DEFAULT 'pending' CONSTRAINT CK_swaps_status CHECK (status IN ('pending', 'accepted', 'declined', 'applied')),
    created_at            DATETIME2(0)      NOT NULL CONSTRAINT DF_swaps_created_at DEFAULT SYSUTCDATETIME(),
    decided_at            DATETIME2(0)      NULL,
    CONSTRAINT CK_swaps_times CHECK (target_start_time IS NULL OR target_end_time IS NULL OR target_end_time > target_start_time)
);
GO

/* 22. Gate Entry Logs */
CREATE TABLE dbo.gate_entry_logs (
    gate_log_id   INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_gate_entry_logs PRIMARY KEY,
    venue_id      INT               NOT NULL CONSTRAINT FK_gate_venue FOREIGN KEY REFERENCES dbo.venues(venue_id) ON DELETE NO ACTION,
    camera_id     INT               NULL CONSTRAINT FK_gate_camera FOREIGN KEY REFERENCES dbo.cameras(camera_id) ON DELETE NO ACTION,
    student_id    INT               NULL CONSTRAINT FK_gate_student FOREIGN KEY REFERENCES dbo.users(user_id) ON DELETE NO ACTION,
    run_id        INT               NULL CONSTRAINT FK_gate_run FOREIGN KEY REFERENCES dbo.ai_processing_runs(run_id) ON DELETE NO ACTION,
    detected_at   DATETIME2(0)      NOT NULL CONSTRAINT DF_gate_detected_at DEFAULT SYSUTCDATETIME(),
    confidence    DECIMAL(5,4)      NULL CONSTRAINT CK_gate_conf CHECK (confidence IS NULL OR confidence BETWEEN 0 AND 1),
    snapshot_path NVARCHAR(500)     NULL,
    is_matched    BIT               NOT NULL CONSTRAINT DF_gate_matched DEFAULT 1
);
GO

/* 23. Student Alerts (Mobile Usage, Bunk, Proxy) */
CREATE TABLE dbo.student_alerts (
    alert_id            INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_student_alerts PRIMARY KEY,
    alert_type          VARCHAR(20)       NOT NULL CONSTRAINT CK_alerts_type CHECK (alert_type IN ('mobile', 'bunk', 'proxy')),
    student_id          INT               NOT NULL CONSTRAINT FK_alerts_student FOREIGN KEY REFERENCES dbo.users(user_id) ON DELETE NO ACTION,
    session_id          INT               NOT NULL CONSTRAINT FK_alerts_session FOREIGN KEY REFERENCES dbo.lecture_sessions(session_id) ON DELETE NO ACTION,
    gate_log_id         INT               NULL CONSTRAINT FK_alerts_gate_log FOREIGN KEY REFERENCES dbo.gate_entry_logs(gate_log_id) ON DELETE NO ACTION,
    evidence_image_path NVARCHAR(500)     NULL,
    confidence          DECIMAL(5,4)      NULL CONSTRAINT CK_alerts_conf CHECK (confidence IS NULL OR confidence BETWEEN 0 AND 1),
    details             NVARCHAR(300)     NULL,
    is_resolved         BIT               NOT NULL CONSTRAINT DF_alerts_resolved DEFAULT 0,
    created_at          DATETIME2(0)      NOT NULL CONSTRAINT DF_alerts_created_at DEFAULT SYSUTCDATETIME()
);
GO

/* 24. Director Remarks */
CREATE TABLE dbo.director_remarks (
    remark_id   INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_director_remarks PRIMARY KEY,
    session_id  INT               NOT NULL CONSTRAINT UQ_remarks_session UNIQUE CONSTRAINT FK_remarks_session FOREIGN KEY REFERENCES dbo.lecture_sessions(session_id) ON DELETE NO ACTION,
    chr_id      INT               NULL CONSTRAINT FK_remarks_chr FOREIGN KEY REFERENCES dbo.teacher_chr_reports(chr_id) ON DELETE NO ACTION,
    director_id INT               NOT NULL CONSTRAINT FK_remarks_director FOREIGN KEY REFERENCES dbo.users(user_id) ON DELETE NO ACTION,
    teacher_id  INT               NOT NULL CONSTRAINT FK_remarks_teacher FOREIGN KEY REFERENCES dbo.users(user_id) ON DELETE NO ACTION,
    remark_text NVARCHAR(500)     NOT NULL CONSTRAINT CK_remarks_text CHECK (LEN(LTRIM(RTRIM(remark_text))) > 0),
    status      VARCHAR(20)       NOT NULL CONSTRAINT DF_remarks_status DEFAULT 'delivered' CONSTRAINT CK_remarks_status CHECK (status IN ('delivered', 'seen')),
    sent_at     DATETIME2(0)      NOT NULL CONSTRAINT DF_remarks_sent_at DEFAULT SYSUTCDATETIME(),
    seen_at     DATETIME2(0)      NULL
);
GO

/* 25. Notifications */
CREATE TABLE dbo.notifications (
    notification_id   INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_notifications PRIMARY KEY,
    notice_type       VARCHAR(20)       NOT NULL CONSTRAINT CK_notifications_type CHECK (notice_type IN ('timetable', 'shortage', 'dispute', 'report', 'swap', 'change', 'remark')),
    title             NVARCHAR(150)     NOT NULL,
    body              NVARCHAR(500)     NOT NULL,
    target_role       VARCHAR(20)       NOT NULL CONSTRAINT CK_notifications_role CHECK (target_role IN ('admin', 'director', 'teacher', 'student')),
    target_user_id    INT               NULL CONSTRAINT FK_notifications_user FOREIGN KEY REFERENCES dbo.users(user_id) ON DELETE NO ACTION,
    target_section_id INT               NULL CONSTRAINT FK_notifications_section FOREIGN KEY REFERENCES dbo.sections(section_id) ON DELETE NO ACTION,
    swap_id           INT               NULL CONSTRAINT FK_notifications_swap FOREIGN KEY REFERENCES dbo.schedule_swaps(swap_id) ON DELETE NO ACTION,
    remark_id         INT               NULL CONSTRAINT FK_notifications_remark FOREIGN KEY REFERENCES dbo.director_remarks(remark_id) ON DELETE NO ACTION,
    dispute_id        INT               NULL CONSTRAINT FK_notifications_dispute FOREIGN KEY REFERENCES dbo.attendance_disputes(dispute_id) ON DELETE NO ACTION,
    is_read           BIT               NOT NULL CONSTRAINT DF_notifications_read DEFAULT 0,
    created_at        DATETIME2(0)      NOT NULL CONSTRAINT DF_notifications_created_at DEFAULT SYSUTCDATETIME()
);
GO
