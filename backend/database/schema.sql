/* ============================================================================
   MEyeProDB - schema.sql  (simple 14-table schema)
   Microsoft SQL Server 2022 Express.
   Plain tables only: INT IDENTITY primary keys + simple foreign keys.
   No views, no CHECK constraints, no filtered/unique indexes.
   All business rules (8/10 attendance, >10 min late, <75% shortage,
   mandatory rejection comment, swap conflicts, ...) live in FastAPI code.
   Run through backend/database/reset_and_seed.py (splits on GO).
   ============================================================================ */

USE MEyeProDB;
GO

/* 1. Sections */
CREATE TABLE dbo.sections (
    section_id    INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    section_code  NVARCHAR(30)  NOT NULL,
    discipline    NVARCHAR(20)  NOT NULL,
    session_label NVARCHAR(30)  NOT NULL,
    is_active     BIT           NOT NULL DEFAULT 1
);
GO

/* 2. Courses */
CREATE TABLE dbo.courses (
    course_id   INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    course_code NVARCHAR(20)  NOT NULL,
    short_name  NVARCHAR(20)  NOT NULL,
    course_name NVARCHAR(120) NOT NULL,
    department  NVARCHAR(80)  NULL,
    is_active   BIT           NOT NULL DEFAULT 1
);
GO

/* 3. Venues (Lt1-Lt3, Lab1-Lab5, Online, Gate1) */
CREATE TABLE dbo.venues (
    venue_id   INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    venue_code NVARCHAR(30) NOT NULL,
    venue_type VARCHAR(20)  NOT NULL,   -- LectureTheater | Lab | Online | Gate
    is_active  BIT          NOT NULL DEFAULT 1
);
GO

/* 4. Cameras (Front / Back / Gate, many per venue allowed) */
CREATE TABLE dbo.cameras (
    camera_id          INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    venue_id           INT           NOT NULL REFERENCES dbo.venues(venue_id),
    position           VARCHAR(10)   NOT NULL,   -- Front | Back | Gate
    stream_url         NVARCHAR(300) NULL,
    roi_json           NVARCHAR(MAX) NULL,
    zone_polygons_json NVARCHAR(MAX) NULL,
    is_active          BIT           NOT NULL DEFAULT 1
);
GO

/* 5. Users (student / teacher / admin / director) */
CREATE TABLE dbo.users (
    user_id       INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    role          VARCHAR(20)   NOT NULL,   -- student | teacher | admin | director
    full_name     NVARCHAR(120) NOT NULL,
    email         NVARCHAR(150) NULL,
    password_hash NVARCHAR(255) NOT NULL,
    employee_no   NVARCHAR(30)  NULL,
    arid_no       NVARCHAR(30)  NULL,
    department    NVARCHAR(80)  NULL,
    discipline    NVARCHAR(20)  NULL,
    session_label NVARCHAR(30)  NULL,
    section_id    INT           NULL REFERENCES dbo.sections(section_id),
    is_active     BIT           NOT NULL DEFAULT 1,
    push_enabled  BIT           NOT NULL DEFAULT 1,
    created_at    DATETIME2(0)  NOT NULL DEFAULT SYSUTCDATETIME()
);
GO

/* 6. Face embeddings (ArcFace512 original + horizontally flipped, 4 photos/person) */
CREATE TABLE dbo.face_embeddings (
    embedding_id            INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    user_id                 INT           NOT NULL REFERENCES dbo.users(user_id),
    photo_no                TINYINT       NOT NULL,
    photo_path              NVARCHAR(500) NULL,
    embedding_bytes         VARBINARY(MAX) NULL,
    flipped_embedding_bytes VARBINARY(MAX) NULL,
    model_name              VARCHAR(40)   NOT NULL DEFAULT 'ArcFace512',
    created_at              DATETIME2(0)  NOT NULL DEFAULT SYSUTCDATETIME()
);
GO

/* 7. Timetable slots (recurring weekly rules; old rows are deactivated on re-upload) */
CREATE TABLE dbo.timetable_slots (
    slot_id          INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    section_id       INT           NOT NULL REFERENCES dbo.sections(section_id),
    course_id        INT           NOT NULL REFERENCES dbo.courses(course_id),
    teacher_id       INT           NOT NULL REFERENCES dbo.users(user_id),
    venue_id         INT           NOT NULL REFERENCES dbo.venues(venue_id),
    day_of_week      TINYINT       NOT NULL,   -- 1=Mon .. 5=Fri
    start_time       TIME(0)       NOT NULL,
    end_time         TIME(0)       NOT NULL,
    upload_file_name NVARCHAR(255) NULL,
    uploaded_by      INT           NULL REFERENCES dbo.users(user_id),
    uploaded_at      DATETIME2(0)  NULL,
    is_active        BIT           NOT NULL DEFAULT 1
);
GO

/* 8. Lecture sessions (dated instance + CHR + activity summaries + director remark) */
CREATE TABLE dbo.lecture_sessions (
    session_id              INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    slot_id                 INT           NULL REFERENCES dbo.timetable_slots(slot_id),
    section_id              INT           NOT NULL REFERENCES dbo.sections(section_id),
    course_id               INT           NOT NULL REFERENCES dbo.courses(course_id),
    teacher_id              INT           NOT NULL REFERENCES dbo.users(user_id),
    venue_id                INT           NOT NULL REFERENCES dbo.venues(venue_id),
    original_venue_id       INT           NULL REFERENCES dbo.venues(venue_id),
    session_date            DATE          NOT NULL,
    scheduled_start         TIME(0)       NOT NULL,
    scheduled_end           TIME(0)       NOT NULL,
    original_date           DATE          NULL,
    original_start          TIME(0)       NULL,
    original_end            TIME(0)       NULL,
    session_state           VARCHAR(20)   NOT NULL DEFAULT 'Scheduled',  -- Scheduled | Completed | Rescheduled | Cancelled
    is_swapped              BIT           NOT NULL DEFAULT 0,
    schedule_remark         NVARCHAR(255) NULL,
    source_mode             VARCHAR(20)   NULL,       -- live_rtsp | uploaded_video
    video_path              NVARCHAR(500) NULL,
    ai_status               VARCHAR(20)   NOT NULL DEFAULT 'none',       -- none | queued | processing | ready | failed
    ai_error                NVARCHAR(500) NULL,
    held_status             VARCHAR(20)   NULL,       -- Held On Time | Late | Not Held
    actual_time_in          TIME(0)       NULL,
    actual_time_out         TIME(0)       NULL,
    late_in_minutes         DECIMAL(6,2)  NULL,
    early_out_minutes       DECIMAL(6,2)  NULL,
    teacher_presence_pct    DECIMAL(5,2)  NULL,
    chr_evidence_json       NVARCHAR(MAX) NULL,
    mobile_status           VARCHAR(20)   NULL,       -- ready | processing | nodata
    mobile_user_count       INT           NULL,
    sitting_status          VARCHAR(20)   NULL,
    sitting_good_pct        DECIMAL(5,2)  NULL,
    teacher_tracking_status VARCHAR(20)   NULL,
    board_usage_pct         DECIMAL(5,2)  NULL,
    teacher_zones_json      NVARCHAR(MAX) NULL,
    activity_details_json   NVARCHAR(MAX) NULL,
    director_remark_text    NVARCHAR(500) NULL,
    director_remark_by      INT           NULL REFERENCES dbo.users(user_id),
    director_remark_sent_at DATETIME2(0)  NULL,
    director_remark_status  VARCHAR(20)   NULL        -- delivered | seen
);
GO

/* 9. Session captures (the 10 shared evidence frames per lecture) */
CREATE TABLE dbo.session_captures (
    capture_id           INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    session_id           INT           NOT NULL REFERENCES dbo.lecture_sessions(session_id),
    camera_id            INT           NULL REFERENCES dbo.cameras(camera_id),
    capture_index        TINYINT       NOT NULL,   -- 0..9
    captured_at          TIME(0)       NULL,
    frame_image_path     NVARCHAR(500) NULL,
    annotated_image_path NVARCHAR(500) NULL,
    detections_json      NVARCHAR(MAX) NULL
);
GO

/* 10. Attendance (one authoritative row per session + student) */
CREATE TABLE dbo.attendance (
    attendance_id         INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    session_id            INT           NOT NULL REFERENCES dbo.lecture_sessions(session_id),
    student_id            INT           NOT NULL REFERENCES dbo.users(user_id),
    detected_count        TINYINT       NOT NULL DEFAULT 0,
    total_captures        TINYINT       NOT NULL DEFAULT 10,
    auto_status           VARCHAR(20)   NOT NULL,   -- Present | Absent (camera result)
    final_status          VARCHAR(20)   NOT NULL,   -- Present | Absent (after override / dispute)
    is_override           BIT           NOT NULL DEFAULT 0,
    override_by           INT           NULL REFERENCES dbo.users(user_id),
    detected_indexes_json NVARCHAR(MAX) NULL,
    updated_at            DATETIME2(0)  NOT NULL DEFAULT SYSUTCDATETIME()
);
GO

/* 11. Disputes */
CREATE TABLE dbo.disputes (
    dispute_id          INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    attendance_id       INT           NOT NULL REFERENCES dbo.attendance(attendance_id),
    student_id          INT           NOT NULL REFERENCES dbo.users(user_id),
    reason              NVARCHAR(500) NOT NULL,
    evidence_photo_path NVARCHAR(500) NULL,
    status              VARCHAR(20)   NOT NULL DEFAULT 'pending',   -- pending | approved | rejected
    teacher_comment     NVARCHAR(500) NULL,
    decided_by          INT           NULL REFERENCES dbo.users(user_id),
    submitted_at        DATETIME2(0)  NOT NULL DEFAULT SYSUTCDATETIME(),
    decided_at          DATETIME2(0)  NULL
);
GO

/* 12. Schedule changes (venue swap / time swap / reschedule) */
CREATE TABLE dbo.schedule_changes (
    change_id         INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    change_type       VARCHAR(20)  NOT NULL,   -- venue | time | reschedule
    from_session_id   INT          NOT NULL REFERENCES dbo.lecture_sessions(session_id),
    to_session_id     INT          NULL REFERENCES dbo.lecture_sessions(session_id),
    requested_by      INT          NOT NULL REFERENCES dbo.users(user_id),
    target_teacher_id INT          NULL REFERENCES dbo.users(user_id),
    target_date       DATE         NULL,
    target_start      TIME(0)      NULL,
    target_end        TIME(0)      NULL,
    from_venue_id     INT          NULL REFERENCES dbo.venues(venue_id),
    target_venue_id   INT          NULL REFERENCES dbo.venues(venue_id),
    status            VARCHAR(20)  NOT NULL DEFAULT 'pending',   -- pending | accepted | declined | applied
    created_at        DATETIME2(0) NOT NULL DEFAULT SYSUTCDATETIME(),
    decided_at        DATETIME2(0) NULL
);
GO

/* 13. Student alerts (gate_entry / mobile / bunk / proxy) */
CREATE TABLE dbo.student_alerts (
    alert_id      INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    event_type    VARCHAR(20)   NOT NULL,
    student_id    INT           NULL REFERENCES dbo.users(user_id),
    session_id    INT           NULL REFERENCES dbo.lecture_sessions(session_id),
    camera_id     INT           NULL REFERENCES dbo.cameras(camera_id),
    detected_at   DATETIME2(0)  NOT NULL DEFAULT SYSUTCDATETIME(),
    confidence    DECIMAL(5,4)  NULL,
    snapshot_path NVARCHAR(500) NULL,
    details       NVARCHAR(300) NULL,
    is_resolved   BIT           NOT NULL DEFAULT 0
);
GO

/* 14. Notifications (one row per recipient user, is_read is per user) */
CREATE TABLE dbo.notifications (
    notification_id INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    user_id         INT           NOT NULL REFERENCES dbo.users(user_id),
    notice_type     VARCHAR(20)   NOT NULL,   -- timetable | shortage | dispute | report | swap | change | remark
    title           NVARCHAR(150) NOT NULL,
    body            NVARCHAR(500) NOT NULL,
    ref_id          INT           NULL,
    is_read         BIT           NOT NULL DEFAULT 0,
    created_at      DATETIME2(0)  NOT NULL DEFAULT SYSUTCDATETIME()
);
GO
