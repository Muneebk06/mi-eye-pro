/* ============================================================================
   MEyeProDB - 03_seed.sql
   Idempotent BIIT pilot seed data across all core tables and all 5 views.
   Demo password (Argon2id hash below): Demo@1234
   ============================================================================ */

SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
SET XACT_ABORT ON;
GO

USE MEyeProDB;
GO

SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
GO

BEGIN TRANSACTION;

DECLARE @DemoHash NVARCHAR(255) = N'$argon2id$v=19$m=65536,t=3,p=4$dswnkfaj7m+HfNJI/pc3HQ$jYOWTGznXAKiuaxPUbOIIBr3N0Uzw/aX9i3GshgpaQA';

/* 1. Departments */
IF NOT EXISTS (SELECT 1 FROM dbo.departments WHERE department_code = N'CS')
    INSERT INTO dbo.departments (department_code, department_name) VALUES (N'CS', N'Computer Science');
IF NOT EXISTS (SELECT 1 FROM dbo.departments WHERE department_code = N'AI')
    INSERT INTO dbo.departments (department_code, department_name) VALUES (N'AI', N'Artificial Intelligence');
IF NOT EXISTS (SELECT 1 FROM dbo.departments WHERE department_code = N'SE')
    INSERT INTO dbo.departments (department_code, department_name) VALUES (N'SE', N'Software Engineering');

DECLARE @DeptCS INT = (SELECT department_id FROM dbo.departments WHERE department_code = N'CS');
DECLARE @DeptAI INT = (SELECT department_id FROM dbo.departments WHERE department_code = N'AI');

/* 2. Academic Session */
IF NOT EXISTS (SELECT 1 FROM dbo.academic_sessions WHERE session_name = N'Fall 2026')
    INSERT INTO dbo.academic_sessions (session_name, start_date, end_date, is_current)
    VALUES (N'Fall 2026', '2026-09-01', '2027-01-31', 1);

DECLARE @AcadSessionId INT = (SELECT academic_session_id FROM dbo.academic_sessions WHERE session_name = N'Fall 2026');

/* 3. Sections */
IF NOT EXISTS (SELECT 1 FROM dbo.sections WHERE section_code = N'BSAI-7A')
    INSERT INTO dbo.sections (section_code, discipline, academic_session_id, department_id)
    VALUES (N'BSAI-7A', N'BSAI', @AcadSessionId, @DeptAI);
IF NOT EXISTS (SELECT 1 FROM dbo.sections WHERE section_code = N'BSCS-5A')
    INSERT INTO dbo.sections (section_code, discipline, academic_session_id, department_id)
    VALUES (N'BSCS-5A', N'BSCS', @AcadSessionId, @DeptCS);

DECLARE @SecBSAI7A INT = (SELECT section_id FROM dbo.sections WHERE section_code = N'BSAI-7A');
DECLARE @SecBSCS5A INT = (SELECT section_id FROM dbo.sections WHERE section_code = N'BSCS-5A');

/* 4. Users (Admin, Director, Teachers, Students) */
IF NOT EXISTS (SELECT 1 FROM dbo.users WHERE email = N'nadia.hussain@biit.edu.pk')
    INSERT INTO dbo.users (full_name, email, password_hash, role, department_id)
    VALUES (N'Nadia Hussain', N'nadia.hussain@biit.edu.pk', @DemoHash, 'admin', @DeptCS);

IF NOT EXISTS (SELECT 1 FROM dbo.users WHERE email = N'tariq.mehmood@biit.edu.pk')
    INSERT INTO dbo.users (full_name, email, password_hash, role, department_id)
    VALUES (N'Prof. Tariq Mehmood', N'tariq.mehmood@biit.edu.pk', @DemoHash, 'director', @DeptCS);

IF NOT EXISTS (SELECT 1 FROM dbo.users WHERE employee_no = N'EMP-1001')
    INSERT INTO dbo.users (full_name, email, password_hash, role, employee_no, ai_identity_key, department_id)
    VALUES (N'Sir Naseer', N'naseer@biit.edu.pk', @DemoHash, 'teacher', N'EMP-1001', N'teacher:Naseer', @DeptAI);

IF NOT EXISTS (SELECT 1 FROM dbo.users WHERE employee_no = N'EMP-1002')
    INSERT INTO dbo.users (full_name, email, password_hash, role, employee_no, ai_identity_key, department_id)
    VALUES (N'Sir Umer Farooq', N'umar.farooq@biit.edu.pk', @DemoHash, 'teacher', N'EMP-1002', N'teacher:UmerFarooq', @DeptCS);

IF NOT EXISTS (SELECT 1 FROM dbo.users WHERE arid_no = N'2023-ARID-3855')
    INSERT INTO dbo.users (full_name, email, password_hash, role, arid_no, ai_identity_key, department_id, section_id)
    VALUES (N'Muneeb Ur Rehman', N'muneeb.3855@biit.edu.pk', @DemoHash, 'student', N'2023-ARID-3855', N'student:Muneeb', @DeptAI, @SecBSAI7A);

IF NOT EXISTS (SELECT 1 FROM dbo.users WHERE arid_no = N'2023-ARID-3581')
    INSERT INTO dbo.users (full_name, email, password_hash, role, arid_no, ai_identity_key, department_id, section_id)
    VALUES (N'Abdullah Farooqi', N'abdullah.3581@biit.edu.pk', @DemoHash, 'student', N'2023-ARID-3581', N'student:Abdullah', @DeptAI, @SecBSAI7A);

IF NOT EXISTS (SELECT 1 FROM dbo.users WHERE arid_no = N'2023-ARID-3653')
    INSERT INTO dbo.users (full_name, email, password_hash, role, arid_no, ai_identity_key, department_id, section_id)
    VALUES (N'Farrukh Waheed', N'farrukh.3653@biit.edu.pk', @DemoHash, 'student', N'2023-ARID-3653', N'student:Farrukh', @DeptAI, @SecBSAI7A);

IF NOT EXISTS (SELECT 1 FROM dbo.users WHERE arid_no = N'2023-ARID-3866')
    INSERT INTO dbo.users (full_name, email, password_hash, role, arid_no, ai_identity_key, department_id, section_id)
    VALUES (N'Nehal Raza', N'nehal.3866@biit.edu.pk', @DemoHash, 'student', N'2023-ARID-3866', N'student:Nehal', @DeptAI, @SecBSAI7A);

IF NOT EXISTS (SELECT 1 FROM dbo.users WHERE arid_no = N'2023-ARID-3871')
    INSERT INTO dbo.users (full_name, email, password_hash, role, arid_no, ai_identity_key, department_id, section_id)
    VALUES (N'Ahmed Khan', N'ahmed.3871@biit.edu.pk', @DemoHash, 'student', N'2023-ARID-3871', N'student:Ahmed', @DeptCS, @SecBSCS5A);

IF NOT EXISTS (SELECT 1 FROM dbo.users WHERE arid_no = N'2023-ARID-3872')
    INSERT INTO dbo.users (full_name, email, password_hash, role, arid_no, ai_identity_key, department_id, section_id)
    VALUES (N'Ali Raza', N'ali.3872@biit.edu.pk', @DemoHash, 'student', N'2023-ARID-3872', N'student:Ali', @DeptCS, @SecBSCS5A);

DECLARE @AdminId     INT = (SELECT user_id FROM dbo.users WHERE email = N'nadia.hussain@biit.edu.pk');
DECLARE @DirectorId  INT = (SELECT user_id FROM dbo.users WHERE email = N'tariq.mehmood@biit.edu.pk');
DECLARE @NaseerId    INT = (SELECT user_id FROM dbo.users WHERE ai_identity_key = N'teacher:Naseer');
DECLARE @UmerId      INT = (SELECT user_id FROM dbo.users WHERE ai_identity_key = N'teacher:UmerFarooq');
DECLARE @MuneebId    INT = (SELECT user_id FROM dbo.users WHERE arid_no = N'2023-ARID-3855');
DECLARE @AbdullahId  INT = (SELECT user_id FROM dbo.users WHERE arid_no = N'2023-ARID-3581');
DECLARE @FarrukhId   INT = (SELECT user_id FROM dbo.users WHERE arid_no = N'2023-ARID-3653');
DECLARE @NehalId     INT = (SELECT user_id FROM dbo.users WHERE arid_no = N'2023-ARID-3866');
DECLARE @AhmedId     INT = (SELECT user_id FROM dbo.users WHERE arid_no = N'2023-ARID-3871');
DECLARE @AliId       INT = (SELECT user_id FROM dbo.users WHERE arid_no = N'2023-ARID-3872');

/* 5. Courses */
IF NOT EXISTS (SELECT 1 FROM dbo.courses WHERE course_code = N'CS-501')
    INSERT INTO dbo.courses (course_code, short_name, course_name, department_id, credit_hours)
    VALUES (N'CS-501', N'SE', N'Software Engineering', @DeptCS, 3);
IF NOT EXISTS (SELECT 1 FROM dbo.courses WHERE course_code = N'CS-502')
    INSERT INTO dbo.courses (course_code, short_name, course_name, department_id, credit_hours)
    VALUES (N'CS-502', N'DS', N'Data Structures', @DeptCS, 3);
IF NOT EXISTS (SELECT 1 FROM dbo.courses WHERE course_code = N'CS-505')
    INSERT INTO dbo.courses (course_code, short_name, course_name, department_id, credit_hours)
    VALUES (N'CS-505', N'AI', N'Artificial Intelligence', @DeptAI, 3);
IF NOT EXISTS (SELECT 1 FROM dbo.courses WHERE course_code = N'HU-101')
    INSERT INTO dbo.courses (course_code, short_name, course_name, department_id, credit_hours)
    VALUES (N'HU-101', N'PS', N'Pakistan Studies', @DeptCS, 2);

DECLARE @CourseSE INT = (SELECT course_id FROM dbo.courses WHERE course_code = N'CS-501');
DECLARE @CourseDS INT = (SELECT course_id FROM dbo.courses WHERE course_code = N'CS-502');
DECLARE @CourseAI INT = (SELECT course_id FROM dbo.courses WHERE course_code = N'CS-505');
DECLARE @CoursePS INT = (SELECT course_id FROM dbo.courses WHERE course_code = N'HU-101');

/* 6. Course Offerings */
IF NOT EXISTS (SELECT 1 FROM dbo.course_offerings WHERE academic_session_id = @AcadSessionId AND section_id = @SecBSAI7A AND course_id = @CourseAI)
    INSERT INTO dbo.course_offerings (academic_session_id, section_id, course_id, teacher_id)
    VALUES (@AcadSessionId, @SecBSAI7A, @CourseAI, @NaseerId);
IF NOT EXISTS (SELECT 1 FROM dbo.course_offerings WHERE academic_session_id = @AcadSessionId AND section_id = @SecBSAI7A AND course_id = @CourseSE)
    INSERT INTO dbo.course_offerings (academic_session_id, section_id, course_id, teacher_id)
    VALUES (@AcadSessionId, @SecBSAI7A, @CourseSE, @UmerId);
IF NOT EXISTS (SELECT 1 FROM dbo.course_offerings WHERE academic_session_id = @AcadSessionId AND section_id = @SecBSAI7A AND course_id = @CoursePS)
    INSERT INTO dbo.course_offerings (academic_session_id, section_id, course_id, teacher_id)
    VALUES (@AcadSessionId, @SecBSAI7A, @CoursePS, @UmerId);
IF NOT EXISTS (SELECT 1 FROM dbo.course_offerings WHERE academic_session_id = @AcadSessionId AND section_id = @SecBSCS5A AND course_id = @CourseSE)
    INSERT INTO dbo.course_offerings (academic_session_id, section_id, course_id, teacher_id)
    VALUES (@AcadSessionId, @SecBSCS5A, @CourseSE, @UmerId);
IF NOT EXISTS (SELECT 1 FROM dbo.course_offerings WHERE academic_session_id = @AcadSessionId AND section_id = @SecBSCS5A AND course_id = @CourseDS)
    INSERT INTO dbo.course_offerings (academic_session_id, section_id, course_id, teacher_id)
    VALUES (@AcadSessionId, @SecBSCS5A, @CourseDS, @NaseerId);

DECLARE @Off_7A_AI INT = (SELECT offering_id FROM dbo.course_offerings WHERE academic_session_id = @AcadSessionId AND section_id = @SecBSAI7A AND course_id = @CourseAI);
DECLARE @Off_7A_SE INT = (SELECT offering_id FROM dbo.course_offerings WHERE academic_session_id = @AcadSessionId AND section_id = @SecBSAI7A AND course_id = @CourseSE);
DECLARE @Off_7A_PS INT = (SELECT offering_id FROM dbo.course_offerings WHERE academic_session_id = @AcadSessionId AND section_id = @SecBSAI7A AND course_id = @CoursePS);
DECLARE @Off_5A_SE INT = (SELECT offering_id FROM dbo.course_offerings WHERE academic_session_id = @AcadSessionId AND section_id = @SecBSCS5A AND course_id = @CourseSE);
DECLARE @Off_5A_DS INT = (SELECT offering_id FROM dbo.course_offerings WHERE academic_session_id = @AcadSessionId AND section_id = @SecBSCS5A AND course_id = @CourseDS);

/* 7. Student Course Enrollments */
INSERT INTO dbo.student_course_enrollments (offering_id, student_id)
SELECT co.offering_id, u.user_id
FROM dbo.course_offerings AS co
INNER JOIN dbo.users AS u
    ON u.section_id = co.section_id
   AND u.role = 'student'
WHERE NOT EXISTS (
    SELECT 1 FROM dbo.student_course_enrollments AS sce
    WHERE sce.offering_id = co.offering_id AND sce.student_id = u.user_id
);

/* 8. Venues (Lt1-Lt3 with L1-L3 aliases, Lab1-Lab5, Online, Gate1) */
IF NOT EXISTS (SELECT 1 FROM dbo.venues WHERE venue_code = N'Lt1')
    INSERT INTO dbo.venues (venue_code, venue_alias, venue_type, is_monitorable, capacity) VALUES (N'Lt1', N'L1', 'LectureTheater', 1, 60);
IF NOT EXISTS (SELECT 1 FROM dbo.venues WHERE venue_code = N'Lt2')
    INSERT INTO dbo.venues (venue_code, venue_alias, venue_type, is_monitorable, capacity) VALUES (N'Lt2', N'L2', 'LectureTheater', 1, 60);
IF NOT EXISTS (SELECT 1 FROM dbo.venues WHERE venue_code = N'Lt3')
    INSERT INTO dbo.venues (venue_code, venue_alias, venue_type, is_monitorable, capacity) VALUES (N'Lt3', N'L3', 'LectureTheater', 1, 60);
IF NOT EXISTS (SELECT 1 FROM dbo.venues WHERE venue_code = N'Lab1')
    INSERT INTO dbo.venues (venue_code, venue_alias, venue_type, is_monitorable, capacity) VALUES (N'Lab1', NULL, 'Lab', 1, 40);
IF NOT EXISTS (SELECT 1 FROM dbo.venues WHERE venue_code = N'Lab2')
    INSERT INTO dbo.venues (venue_code, venue_alias, venue_type, is_monitorable, capacity) VALUES (N'Lab2', NULL, 'Lab', 1, 40);
IF NOT EXISTS (SELECT 1 FROM dbo.venues WHERE venue_code = N'Lab3')
    INSERT INTO dbo.venues (venue_code, venue_alias, venue_type, is_monitorable, capacity) VALUES (N'Lab3', NULL, 'Lab', 1, 40);
IF NOT EXISTS (SELECT 1 FROM dbo.venues WHERE venue_code = N'Lab4')
    INSERT INTO dbo.venues (venue_code, venue_alias, venue_type, is_monitorable, capacity) VALUES (N'Lab4', NULL, 'Lab', 1, 40);
IF NOT EXISTS (SELECT 1 FROM dbo.venues WHERE venue_code = N'Lab5')
    INSERT INTO dbo.venues (venue_code, venue_alias, venue_type, is_monitorable, capacity) VALUES (N'Lab5', NULL, 'Lab', 1, 40);
IF NOT EXISTS (SELECT 1 FROM dbo.venues WHERE venue_code = N'Online')
    INSERT INTO dbo.venues (venue_code, venue_alias, venue_type, is_monitorable, capacity) VALUES (N'Online', NULL, 'Online', 0, NULL);
IF NOT EXISTS (SELECT 1 FROM dbo.venues WHERE venue_code = N'Gate1')
    INSERT INTO dbo.venues (venue_code, venue_alias, venue_type, is_monitorable, capacity) VALUES (N'Gate1', NULL, 'Gate', 1, NULL);

DECLARE @V_Lt1    INT = (SELECT venue_id FROM dbo.venues WHERE venue_code = N'Lt1');
DECLARE @V_Lt2    INT = (SELECT venue_id FROM dbo.venues WHERE venue_code = N'Lt2');
DECLARE @V_Lt3    INT = (SELECT venue_id FROM dbo.venues WHERE venue_code = N'Lt3');
DECLARE @V_Lab1   INT = (SELECT venue_id FROM dbo.venues WHERE venue_code = N'Lab1');
DECLARE @V_Lab2   INT = (SELECT venue_id FROM dbo.venues WHERE venue_code = N'Lab2');
DECLARE @V_Lab3   INT = (SELECT venue_id FROM dbo.venues WHERE venue_code = N'Lab3');
DECLARE @V_Lab4   INT = (SELECT venue_id FROM dbo.venues WHERE venue_code = N'Lab4');
DECLARE @V_Lab5   INT = (SELECT venue_id FROM dbo.venues WHERE venue_code = N'Lab5');
DECLARE @V_Online INT = (SELECT venue_id FROM dbo.venues WHERE venue_code = N'Online');
DECLARE @V_Gate1  INT = (SELECT venue_id FROM dbo.venues WHERE venue_code = N'Gate1');

/* 9. Cameras (1 per physical venue) */
IF NOT EXISTS (SELECT 1 FROM dbo.cameras WHERE venue_id = @V_Lt1)
    INSERT INTO dbo.cameras (venue_id, camera_code, camera_position, zone_config_path)
    VALUES (@V_Lt1, N'CAM-LT1', 'Front', N'dataset/member_3/teacher_tracking/calibration/test_03_board_podium_IMG_7410_zones.json');
IF NOT EXISTS (SELECT 1 FROM dbo.cameras WHERE venue_id = @V_Lt2)
    INSERT INTO dbo.cameras (venue_id, camera_code, camera_position) VALUES (@V_Lt2, N'CAM-LT2', 'Back');
IF NOT EXISTS (SELECT 1 FROM dbo.cameras WHERE venue_id = @V_Lt3)
    INSERT INTO dbo.cameras (venue_id, camera_code, camera_position) VALUES (@V_Lt3, N'CAM-LT3', 'Front');
IF NOT EXISTS (SELECT 1 FROM dbo.cameras WHERE venue_id = @V_Lab1)
    INSERT INTO dbo.cameras (venue_id, camera_code, camera_position) VALUES (@V_Lab1, N'CAM-LAB1', 'Front');
IF NOT EXISTS (SELECT 1 FROM dbo.cameras WHERE venue_id = @V_Lab2)
    INSERT INTO dbo.cameras (venue_id, camera_code, camera_position) VALUES (@V_Lab2, N'CAM-LAB2', 'Front');
IF NOT EXISTS (SELECT 1 FROM dbo.cameras WHERE venue_id = @V_Lab3)
    INSERT INTO dbo.cameras (venue_id, camera_code, camera_position) VALUES (@V_Lab3, N'CAM-LAB3', 'Front');
IF NOT EXISTS (SELECT 1 FROM dbo.cameras WHERE venue_id = @V_Lab4)
    INSERT INTO dbo.cameras (venue_id, camera_code, camera_position) VALUES (@V_Lab4, N'CAM-LAB4', 'Back');
IF NOT EXISTS (SELECT 1 FROM dbo.cameras WHERE venue_id = @V_Lab5)
    INSERT INTO dbo.cameras (venue_id, camera_code, camera_position) VALUES (@V_Lab5, N'CAM-LAB5', 'Back');
IF NOT EXISTS (SELECT 1 FROM dbo.cameras WHERE venue_id = @V_Gate1)
    INSERT INTO dbo.cameras (venue_id, camera_code, camera_position) VALUES (@V_Gate1, N'CAM-GATE1', 'Gate');

DECLARE @CamGate1 INT = (SELECT camera_id FROM dbo.cameras WHERE venue_id = @V_Gate1);
DECLARE @CamLt1   INT = (SELECT camera_id FROM dbo.cameras WHERE venue_id = @V_Lt1);

/* 10. Timetable Upload Log */
IF NOT EXISTS (SELECT 1 FROM dbo.timetable_uploads WHERE file_name = N'timetable-fall-2026.xlsx')
    INSERT INTO dbo.timetable_uploads (academic_session_id, uploaded_by, file_name, parsed_classes_count, status)
    VALUES (@AcadSessionId, @AdminId, N'timetable-fall-2026.xlsx', 10, 'Applied');

DECLARE @UploadId INT = (SELECT TOP 1 upload_id FROM dbo.timetable_uploads WHERE file_name = N'timetable-fall-2026.xlsx' ORDER BY upload_id DESC);

/* 11. Timetable Slots (Mon=1 .. Fri=5) */
IF NOT EXISTS (SELECT 1 FROM dbo.timetable_slots WHERE offering_id = @Off_7A_AI AND day_of_week = 1 AND start_time = '08:30:00')
    INSERT INTO dbo.timetable_slots (offering_id, venue_id, upload_id, day_of_week, start_time, end_time)
    VALUES (@Off_7A_AI, @V_Lt1, @UploadId, 1, '08:30:00', '09:30:00');
IF NOT EXISTS (SELECT 1 FROM dbo.timetable_slots WHERE offering_id = @Off_7A_AI AND day_of_week = 3 AND start_time = '08:30:00')
    INSERT INTO dbo.timetable_slots (offering_id, venue_id, upload_id, day_of_week, start_time, end_time)
    VALUES (@Off_7A_AI, @V_Lt1, @UploadId, 3, '08:30:00', '09:30:00');
IF NOT EXISTS (SELECT 1 FROM dbo.timetable_slots WHERE offering_id = @Off_7A_SE AND day_of_week = 1 AND start_time = '09:30:00')
    INSERT INTO dbo.timetable_slots (offering_id, venue_id, upload_id, day_of_week, start_time, end_time)
    VALUES (@Off_7A_SE, @V_Lab3, @UploadId, 1, '09:30:00', '10:30:00');
IF NOT EXISTS (SELECT 1 FROM dbo.timetable_slots WHERE offering_id = @Off_7A_PS AND day_of_week = 2 AND start_time = '12:30:00')
    INSERT INTO dbo.timetable_slots (offering_id, venue_id, upload_id, day_of_week, start_time, end_time)
    VALUES (@Off_7A_PS, @V_Online, @UploadId, 2, '12:30:00', '13:30:00');
IF NOT EXISTS (SELECT 1 FROM dbo.timetable_slots WHERE offering_id = @Off_5A_SE AND day_of_week = 5 AND start_time = '08:30:00')
    INSERT INTO dbo.timetable_slots (offering_id, venue_id, upload_id, day_of_week, start_time, end_time)
    VALUES (@Off_5A_SE, @V_Lab3, @UploadId, 5, '08:30:00', '09:30:00');
IF NOT EXISTS (SELECT 1 FROM dbo.timetable_slots WHERE offering_id = @Off_5A_DS AND day_of_week = 5 AND start_time = '10:30:00')
    INSERT INTO dbo.timetable_slots (offering_id, venue_id, upload_id, day_of_week, start_time, end_time)
    VALUES (@Off_5A_DS, @V_Lt2, @UploadId, 5, '10:30:00', '11:30:00');

DECLARE @Slot_7A_AI_Mon INT = (SELECT slot_id FROM dbo.timetable_slots WHERE offering_id = @Off_7A_AI AND day_of_week = 1 AND start_time = '08:30:00');
DECLARE @Slot_7A_SE_Mon INT = (SELECT slot_id FROM dbo.timetable_slots WHERE offering_id = @Off_7A_SE AND day_of_week = 1 AND start_time = '09:30:00');
DECLARE @Slot_5A_SE_Fri INT = (SELECT slot_id FROM dbo.timetable_slots WHERE offering_id = @Off_5A_SE AND day_of_week = 5 AND start_time = '08:30:00');
DECLARE @Slot_5A_DS_Fri INT = (SELECT slot_id FROM dbo.timetable_slots WHERE offering_id = @Off_5A_DS AND day_of_week = 5 AND start_time = '10:30:00');

/* 12. Lecture Sessions (including IMG_7410 holdout session for CHR test) */
IF NOT EXISTS (SELECT 1 FROM dbo.lecture_sessions WHERE session_code = N'2026-10-12-BSAI-7A-CS-505')
    INSERT INTO dbo.lecture_sessions (session_code, slot_id, offering_id, scheduled_teacher_id, venue_id, session_date, scheduled_start, scheduled_end, session_state, video_path)
    VALUES (N'2026-10-12-BSAI-7A-CS-505', @Slot_7A_AI_Mon, @Off_7A_AI, @NaseerId, @V_Lt1, '2026-10-12', '08:30:00', '09:30:00', 'Completed', N'dataset/teacher_videos/train/03_board_naseer.mp4');

IF NOT EXISTS (SELECT 1 FROM dbo.lecture_sessions WHERE session_code = N'2026-10-12-BSAI-7A-CS-501')
    INSERT INTO dbo.lecture_sessions (session_code, slot_id, offering_id, scheduled_teacher_id, venue_id, session_date, scheduled_start, scheduled_end, session_state, video_path)
    VALUES (N'2026-10-12-BSAI-7A-CS-501', @Slot_7A_SE_Mon, @Off_7A_SE, @UmerId, @V_Lab3, '2026-10-12', '09:30:00', '10:30:00', 'Completed', N'dataset/student_videos/train/01_front_IMG_7390.mov');

IF NOT EXISTS (SELECT 1 FROM dbo.lecture_sessions WHERE session_code = N'2026-10-16-BSCS-5A-CS-501')
    INSERT INTO dbo.lecture_sessions (session_code, slot_id, offering_id, scheduled_teacher_id, venue_id, session_date, scheduled_start, scheduled_end, session_state)
    VALUES (N'2026-10-16-BSCS-5A-CS-501', @Slot_5A_SE_Fri, @Off_5A_SE, @UmerId, @V_Lab3, '2026-10-16', '08:30:00', '09:30:00', 'Completed');

IF NOT EXISTS (SELECT 1 FROM dbo.lecture_sessions WHERE session_code = N'2026-10-16-BSCS-5A-CS-502')
    INSERT INTO dbo.lecture_sessions (session_code, slot_id, offering_id, scheduled_teacher_id, venue_id, session_date, scheduled_start, scheduled_end, session_state)
    VALUES (N'2026-10-16-BSCS-5A-CS-502', @Slot_5A_DS_Fri, @Off_5A_DS, @NaseerId, @V_Lt2, '2026-10-16', '10:30:00', '11:30:00', 'Scheduled');

IF NOT EXISTS (SELECT 1 FROM dbo.lecture_sessions WHERE session_code = N'2026-10-23-BSCS-5A-CS-501')
    INSERT INTO dbo.lecture_sessions (session_code, slot_id, offering_id, scheduled_teacher_id, venue_id, session_date, scheduled_start, scheduled_end, session_state)
    VALUES (N'2026-10-23-BSCS-5A-CS-501', @Slot_5A_SE_Fri, @Off_5A_SE, @UmerId, @V_Lab3, '2026-10-23', '08:30:00', '09:30:00', 'Scheduled');

IF NOT EXISTS (SELECT 1 FROM dbo.lecture_sessions WHERE session_code = N'2026-10-23-BSCS-5A-CS-502')
    INSERT INTO dbo.lecture_sessions (session_code, slot_id, offering_id, scheduled_teacher_id, venue_id, session_date, scheduled_start, scheduled_end, session_state)
    VALUES (N'2026-10-23-BSCS-5A-CS-502', @Slot_5A_DS_Fri, @Off_5A_DS, @NaseerId, @V_Lt1, '2026-10-23', '08:30:00', '09:30:00', 'Scheduled');

IF NOT EXISTS (SELECT 1 FROM dbo.lecture_sessions WHERE session_code = N'IMG_7410')
    INSERT INTO dbo.lecture_sessions (session_code, slot_id, offering_id, scheduled_teacher_id, venue_id, session_date, scheduled_start, scheduled_end, session_state, video_path)
    VALUES (N'IMG_7410', NULL, @Off_7A_AI, @NaseerId, @V_Lt1, '2026-10-14', '09:00:00', '10:00:00', 'Completed', N'dataset/teacher_videos/test/test_03_board_podium_IMG_7410.mov');

DECLARE @Sess_AI_12   INT = (SELECT session_id FROM dbo.lecture_sessions WHERE session_code = N'2026-10-12-BSAI-7A-CS-505');
DECLARE @Sess_SE_12   INT = (SELECT session_id FROM dbo.lecture_sessions WHERE session_code = N'2026-10-12-BSAI-7A-CS-501');
DECLARE @Sess_5A_SE16 INT = (SELECT session_id FROM dbo.lecture_sessions WHERE session_code = N'2026-10-16-BSCS-5A-CS-501');
DECLARE @Sess_5A_SE23 INT = (SELECT session_id FROM dbo.lecture_sessions WHERE session_code = N'2026-10-23-BSCS-5A-CS-501');
DECLARE @Sess_5A_DS23 INT = (SELECT session_id FROM dbo.lecture_sessions WHERE session_code = N'2026-10-23-BSCS-5A-CS-502');
DECLARE @Sess_IMG7410 INT = (SELECT session_id FROM dbo.lecture_sessions WHERE session_code = N'IMG_7410');

/* 13. Enrollment Photos (Media paths on disk) */
IF NOT EXISTS (SELECT 1 FROM dbo.enrollment_photos WHERE user_id = @NaseerId)
    INSERT INTO dbo.enrollment_photos (user_id, file_path, view_label, det_confidence)
    VALUES (@NaseerId, N'dataset/enrollment_photos/teacher/naseer/photo_01.jpeg', 'front', 0.9950);

IF NOT EXISTS (SELECT 1 FROM dbo.enrollment_photos WHERE user_id = @MuneebId)
    INSERT INTO dbo.enrollment_photos (user_id, file_path, view_label, det_confidence)
    VALUES (@MuneebId, N'dataset/enrollment_photos/students/muneeb_khan/photo_01.jpeg', 'front', 0.9920);

DECLARE @PhotoNaseer INT = (SELECT TOP 1 photo_id FROM dbo.enrollment_photos WHERE user_id = @NaseerId);

/* 14. Face Embeddings (Packed float32 VARBINARY placeholder sample) */
IF NOT EXISTS (SELECT 1 FROM dbo.face_embeddings WHERE user_id = @NaseerId AND model_name = 'FaceNet512_Mean')
    INSERT INTO dbo.face_embeddings (user_id, photo_id, model_name, embedding_dim, embedding_bytes, is_mean_template)
    VALUES (@NaseerId, @PhotoNaseer, 'FaceNet512_Mean', 512, 0x0000803F00000000, 1);

/* 15. AI Processing Runs */
IF NOT EXISTS (SELECT 1 FROM dbo.ai_processing_runs WHERE session_id = @Sess_AI_12 AND module_type = 'TeacherCHR')
    INSERT INTO dbo.ai_processing_runs (session_id, venue_id, camera_id, module_type, run_status, source_video_path, sampled_frames, processing_sec)
    VALUES (@Sess_AI_12, @V_Lt1, @CamLt1, 'TeacherCHR', 'Completed', N'dataset/teacher_videos/train/03_board_naseer.mp4', 60, 42.50);

DECLARE @Run_AI_12 INT = (SELECT TOP 1 run_id FROM dbo.ai_processing_runs WHERE session_id = @Sess_AI_12 AND module_type = 'TeacherCHR');

/* 16. Teacher CHR Reports ('Held On Time', 'Late', 'Not Held') */
IF NOT EXISTS (SELECT 1 FROM dbo.teacher_chr_reports WHERE session_id = @Sess_AI_12)
    INSERT INTO dbo.teacher_chr_reports (session_id, run_id, actual_time_in, actual_time_out, late_in_minutes, early_out_minutes, active_presence_seconds, presence_coverage_pct, held_status, entry_observed, exit_observed, flags_json)
    VALUES (@Sess_AI_12, @Run_AI_12, '08:33:00', '09:28:00', 3.00, 2.00, 2940.00, 81.67, 'Held On Time', 1, 1, N'[]');

IF NOT EXISTS (SELECT 1 FROM dbo.teacher_chr_reports WHERE session_id = @Sess_SE_12)
    INSERT INTO dbo.teacher_chr_reports (session_id, actual_time_in, actual_time_out, late_in_minutes, early_out_minutes, active_presence_seconds, presence_coverage_pct, held_status, entry_observed, exit_observed, flags_json)
    VALUES (@Sess_SE_12, '09:44:00', '10:30:00', 14.00, 0.00, 2400.00, 66.67, 'Late', 1, 1, N'[]');

IF NOT EXISTS (SELECT 1 FROM dbo.teacher_chr_reports WHERE session_id = @Sess_5A_SE16)
    INSERT INTO dbo.teacher_chr_reports (session_id, actual_time_in, actual_time_out, late_in_minutes, early_out_minutes, active_presence_seconds, presence_coverage_pct, held_status, entry_observed, exit_observed, flags_json)
    VALUES (@Sess_5A_SE16, NULL, NULL, NULL, NULL, 0.00, 0.00, 'Not Held', NULL, NULL, N'["unverified_person_in_teaching_zone"]');

DECLARE @Chr_AI_12 INT = (SELECT chr_id FROM dbo.teacher_chr_reports WHERE session_id = @Sess_AI_12);

/* 17. Session Activity Modules */
IF NOT EXISTS (SELECT 1 FROM dbo.session_activity_modules WHERE session_id = @Sess_AI_12 AND module_name = 'Mobile Usage')
    INSERT INTO dbo.session_activity_modules (session_id, run_id, module_name, module_state, chip_label, summary_text, metric_value)
    VALUES (@Sess_AI_12, @Run_AI_12, 'Mobile Usage', 'ready', N'Mobile 1', N'1 student was seen using a phone', 1.00);

IF NOT EXISTS (SELECT 1 FROM dbo.session_activity_modules WHERE session_id = @Sess_AI_12 AND module_name = 'Sitting')
    INSERT INTO dbo.session_activity_modules (session_id, run_id, module_name, module_state, chip_label, summary_text, metric_value)
    VALUES (@Sess_AI_12, @Run_AI_12, 'Sitting', 'ready', N'Sitting 88%', N'88% of students were seated properly', 88.00);

/* 18. Sample Attendance Records (including shortage case + uncertain case) */
IF NOT EXISTS (SELECT 1 FROM dbo.attendance_records WHERE session_id = @Sess_AI_12 AND student_id = @MuneebId)
    INSERT INTO dbo.attendance_records (session_id, student_id, detected_count, total_captures, ai_status, final_status, is_proxy_suspect)
    VALUES (@Sess_AI_12, @MuneebId, 9, 10, 'Present', 'Present', 0);

IF NOT EXISTS (SELECT 1 FROM dbo.attendance_records WHERE session_id = @Sess_AI_12 AND student_id = @AbdullahId)
    INSERT INTO dbo.attendance_records (session_id, student_id, detected_count, total_captures, ai_status, final_status, is_proxy_suspect)
    VALUES (@Sess_AI_12, @AbdullahId, 6, 10, 'Uncertain', 'Absent', 0);

IF NOT EXISTS (SELECT 1 FROM dbo.attendance_records WHERE session_id = @Sess_AI_12 AND student_id = @FarrukhId)
    INSERT INTO dbo.attendance_records (session_id, student_id, detected_count, total_captures, ai_status, final_status, is_proxy_suspect)
    VALUES (@Sess_AI_12, @FarrukhId, 2, 10, 'Absent', 'Absent', 0);

IF NOT EXISTS (SELECT 1 FROM dbo.attendance_records WHERE session_id = @Sess_AI_12 AND student_id = @NehalId)
    INSERT INTO dbo.attendance_records (session_id, student_id, detected_count, total_captures, ai_status, final_status, is_proxy_suspect)
    VALUES (@Sess_AI_12, @NehalId, 8, 10, 'Present', 'Present', 0);

IF NOT EXISTS (SELECT 1 FROM dbo.attendance_records WHERE session_id = @Sess_SE_12 AND student_id = @MuneebId)
    INSERT INTO dbo.attendance_records (session_id, student_id, detected_count, total_captures, ai_status, final_status, is_proxy_suspect)
    VALUES (@Sess_SE_12, @MuneebId, 10, 10, 'Present', 'Present', 0);

IF NOT EXISTS (SELECT 1 FROM dbo.attendance_records WHERE session_id = @Sess_SE_12 AND student_id = @AbdullahId)
    INSERT INTO dbo.attendance_records (session_id, student_id, detected_count, total_captures, ai_status, final_status, is_proxy_suspect)
    VALUES (@Sess_SE_12, @AbdullahId, 3, 10, 'Absent', 'Absent', 0);

DECLARE @Att_Abdullah_AI12 INT = (SELECT attendance_id FROM dbo.attendance_records WHERE session_id = @Sess_AI_12 AND student_id = @AbdullahId);
DECLARE @Att_Muneeb_AI12   INT = (SELECT attendance_id FROM dbo.attendance_records WHERE session_id = @Sess_AI_12 AND student_id = @MuneebId);

/* 19. Sample Attendance Capture Hits */
IF NOT EXISTS (SELECT 1 FROM dbo.attendance_capture_hits WHERE attendance_id = @Att_Abdullah_AI12)
BEGIN
    INSERT INTO dbo.attendance_capture_hits (attendance_id, capture_index, captured_at, is_detected, similarity_score)
    VALUES
        (@Att_Abdullah_AI12, 0, '08:30:00', 1, 0.7420),
        (@Att_Abdullah_AI12, 1, '08:35:00', 1, 0.7180),
        (@Att_Abdullah_AI12, 2, '08:40:00', 0, 0.4120),
        (@Att_Abdullah_AI12, 3, '08:45:00', 1, 0.6950),
        (@Att_Abdullah_AI12, 4, '08:50:00', 1, 0.7110),
        (@Att_Abdullah_AI12, 5, '08:55:00', 0, 0.3890),
        (@Att_Abdullah_AI12, 6, '09:00:00', 1, 0.7250),
        (@Att_Abdullah_AI12, 7, '09:05:00', 0, 0.4510),
        (@Att_Abdullah_AI12, 8, '09:10:00', 1, 0.7080),
        (@Att_Abdullah_AI12, 9, '09:15:00', 0, 0.3540);
END;

IF NOT EXISTS (SELECT 1 FROM dbo.attendance_capture_hits WHERE attendance_id = @Att_Muneeb_AI12)
BEGIN
    INSERT INTO dbo.attendance_capture_hits (attendance_id, capture_index, captured_at, is_detected, similarity_score)
    VALUES
        (@Att_Muneeb_AI12, 0, '08:30:00', 1, 0.8510),
        (@Att_Muneeb_AI12, 1, '08:35:00', 1, 0.8420),
        (@Att_Muneeb_AI12, 2, '08:40:00', 1, 0.8310),
        (@Att_Muneeb_AI12, 3, '08:45:00', 1, 0.8240),
        (@Att_Muneeb_AI12, 4, '08:50:00', 1, 0.8190),
        (@Att_Muneeb_AI12, 5, '08:55:00', 0, 0.4100),
        (@Att_Muneeb_AI12, 6, '09:00:00', 1, 0.8380),
        (@Att_Muneeb_AI12, 7, '09:05:00', 1, 0.8450),
        (@Att_Muneeb_AI12, 8, '09:10:00', 1, 0.8120),
        (@Att_Muneeb_AI12, 9, '09:15:00', 1, 0.8610);
END;

/* 20. Sample Dispute (1 pending dispute) */
IF NOT EXISTS (SELECT 1 FROM dbo.attendance_disputes WHERE attendance_id = @Att_Abdullah_AI12)
    INSERT INTO dbo.attendance_disputes (attendance_id, student_id, reason, has_photo, status)
    VALUES (@Att_Abdullah_AI12, @AbdullahId, N'I sat in the third row near the window; camera angle missed 4 captures.', 0, 'pending');

DECLARE @DisputeId INT = (SELECT dispute_id FROM dbo.attendance_disputes WHERE attendance_id = @Att_Abdullah_AI12);

/* 21. Sample Swap (1 pending venue swap) */
IF NOT EXISTS (SELECT 1 FROM dbo.schedule_swaps WHERE from_session_id = @Sess_5A_SE23)
    INSERT INTO dbo.schedule_swaps (swap_kind, from_session_id, to_session_id, requested_by_teacher_id, target_teacher_id, target_date, target_venue_id, from_venue_id, status)
    VALUES ('venue', @Sess_5A_SE23, @Sess_5A_DS23, @UmerId, @NaseerId, '2026-10-23', @V_Lt1, @V_Lab3, 'pending');

DECLARE @SwapId INT = (SELECT TOP 1 swap_id FROM dbo.schedule_swaps WHERE from_session_id = @Sess_5A_SE23);

/* 22. Sample Gate Entry Log */
IF NOT EXISTS (SELECT 1 FROM dbo.gate_entry_logs WHERE student_id = @FarrukhId AND venue_id = @V_Gate1)
    INSERT INTO dbo.gate_entry_logs (venue_id, camera_id, student_id, detected_at, confidence, snapshot_path, is_matched)
    VALUES (@V_Gate1, @CamGate1, @FarrukhId, '2026-10-12T08:15:00', 0.9120, N'dataset/gate_videos/gate_01.mp4', 1);

DECLARE @GateLogId INT = (SELECT TOP 1 gate_log_id FROM dbo.gate_entry_logs WHERE student_id = @FarrukhId AND venue_id = @V_Gate1);

/* 23. Sample Student Alert (Bunk alert linked to Gate1 log & Absent classroom record) */
IF NOT EXISTS (SELECT 1 FROM dbo.student_alerts WHERE student_id = @FarrukhId AND session_id = @Sess_AI_12 AND alert_type = 'bunk')
    INSERT INTO dbo.student_alerts (alert_type, student_id, session_id, gate_log_id, confidence, details, is_resolved)
    VALUES ('bunk', @FarrukhId, @Sess_AI_12, @GateLogId, 0.9120, N'Entered Gate1 at 08:15 AM but absent from CS-505 in Lt1.', 0);

/* 24. Sample Director Remark */
IF NOT EXISTS (SELECT 1 FROM dbo.director_remarks WHERE session_id = @Sess_AI_12)
    INSERT INTO dbo.director_remarks (session_id, chr_id, director_id, teacher_id, remark_text, status)
    VALUES (@Sess_AI_12, @Chr_AI_12, @DirectorId, @NaseerId, N'Good coverage and timely start. Please monitor back-row mobile usage.', 'delivered');

DECLARE @RemarkId INT = (SELECT remark_id FROM dbo.director_remarks WHERE session_id = @Sess_AI_12);

/* 25. Sample Notifications */
IF NOT EXISTS (SELECT 1 FROM dbo.notifications WHERE swap_id = @SwapId)
    INSERT INTO dbo.notifications (notice_type, title, body, target_role, target_user_id, swap_id)
    VALUES ('swap', N'Swap request', N'Sir Umer Farooq requests Lt1 on 23 Oct 2026, 8:30 AM. Your CS-502 (BSCS-5A) would move to Lab3.', 'teacher', @NaseerId, @SwapId);

IF NOT EXISTS (SELECT 1 FROM dbo.notifications WHERE remark_id = @RemarkId)
    INSERT INTO dbo.notifications (notice_type, title, body, target_role, target_user_id, remark_id)
    VALUES ('remark', N'Director remark', N'Director remark on AI - BSAI-7A, 12 Oct 2026: Good coverage and timely start.', 'teacher', @NaseerId, @RemarkId);

IF NOT EXISTS (SELECT 1 FROM dbo.notifications WHERE dispute_id = @DisputeId)
    INSERT INTO dbo.notifications (notice_type, title, body, target_role, target_user_id, dispute_id)
    VALUES ('dispute', N'New Dispute', N'Abdullah Farooqi raised a dispute for CS-505 on 12 Oct 2026.', 'teacher', @NaseerId, @DisputeId);

COMMIT TRANSACTION;
GO
