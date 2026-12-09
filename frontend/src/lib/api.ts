import type { Role } from '@/monitor/types';

/** Base URL of the FastAPI server. Override with NEXT_PUBLIC_API_URL. */
export const API_BASE_URL = process.env.NEXT_PUBLIC_API_URL || 'http://127.0.0.1:8000';

const TOKEN_KEY = 'meye_token';
const USER_KEY = 'meye_user';

/* ---------- Helpers ---------- */
export function mediaUrl(path?: string | null): string | null {
  if (!path) return null;
  const clean = path.trim();
  if (!clean) return null;
  if (/^https?:\/\//i.test(clean)) return clean;
  if (clean.startsWith('/media/')) return `${API_BASE_URL}${clean}`;
  if (clean.startsWith('/')) return `${API_BASE_URL}${clean}`;
  return `${API_BASE_URL}/media/${clean}`;
}

function buildQuery(params?: Record<string, string | number | boolean | null | undefined>): string {
  if (!params) return '';
  const sp = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== null && v !== '') {
      sp.set(k, String(v));
    }
  }
  const qs = sp.toString();
  return qs ? `?${qs}` : '';
}

/** Format "YYYY-MM-DD" or ISO timestamp as "14 Dec" (or "14 Dec 2026" with year). */
export function fmtIsoDate(iso?: string | null, withYear = false): string {
  if (!iso) return '—';
  const datePart = iso.slice(0, 10);
  const parts = datePart.split('-').map(Number);
  if (parts.length !== 3 || parts.some(Number.isNaN)) return iso;
  const d = new Date(parts[0], parts[1] - 1, parts[2]);
  return d.toLocaleDateString('en-GB', withYear ? { day: 'numeric', month: 'short', year: 'numeric' } : { day: 'numeric', month: 'short' });
}

/** Format "YYYY-MM-DD" as "Mon, 14 Dec". */
export function fmtIsoDateWithDay(iso?: string | null): string {
  if (!iso) return '—';
  const parts = iso.slice(0, 10).split('-').map(Number);
  if (parts.length !== 3 || parts.some(Number.isNaN)) return iso;
  const d = new Date(parts[0], parts[1] - 1, parts[2]);
  return d.toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short' });
}

/** Format "HH:MM:SS" or "HH:MM" as "9:30 AM". */
export function fmtApiTime(t?: string | null): string {
  if (!t) return '—';
  const m = t.match(/^(\d{1,2}):(\d{2})/);
  if (!m) return t;
  const h24 = Number(m[1]);
  const mins = m[2];
  const suffix = h24 >= 12 ? 'PM' : 'AM';
  const h12 = h24 % 12 || 12;
  return `${h12}:${mins} ${suffix}`;
}

/** Format "HH:MM:SS" range as "9:30 AM – 10:30 AM". */
export function fmtTimeRange(start?: string | null, end?: string | null): string {
  if (!start) return '—';
  return end ? `${fmtApiTime(start)} – ${fmtApiTime(end)}` : fmtApiTime(start);
}

/** Format an ISO UTC timestamp relative to now (e.g. "Just now", "12m ago", "2h ago", "3d ago"). */
export function fmtRelativeTime(iso?: string | null): string {
  if (!iso) return '';
  const normalized = /[zZ]|[+-]\d{2}:\d{2}$/.test(iso) ? iso : `${iso}Z`;
  const ts = Date.parse(normalized);
  if (Number.isNaN(ts)) return fmtIsoDate(iso);
  const diffMin = Math.max(0, Math.floor((Date.now() - ts) / 60000));
  if (diffMin < 1) return 'Just now';
  if (diffMin < 60) return `${diffMin}m ago`;
  const diffHr = Math.floor(diffMin / 60);
  if (diffHr < 24) return `${diffHr}h ago`;
  const diffDay = Math.floor(diffHr / 24);
  if (diffDay < 7) return `${diffDay}d ago`;
  return fmtIsoDate(iso);
}

/* ---------- Core Types ---------- */
export interface ApiUser {
  user_id: number;
  role: Role;
  full_name: string;
  email: string | null;
  employee_no: string | null;
  arid_no: string | null;
  department: string | null;
  discipline: string | null;
  session_label: string | null;
  section_id: number | null;
  section_code: string | null;
  push_enabled: boolean;
}

export interface LoginResponse {
  access_token: string;
  token_type: 'bearer';
  user: ApiUser;
}

export interface SectionItem {
  section_id: number;
  section_code: string;
  discipline: string | null;
  session_label: string | null;
  is_active: boolean;
}

export interface CourseItem {
  course_id: number;
  course_code: string;
  short_name: string;
  course_name: string;
  department: string | null;
  is_active: boolean;
}

export interface VenueItem {
  venue_id: number;
  venue_code: string;
  venue_type: string;
  is_active: boolean;
}

export interface AdminUserItem extends ApiUser {
  is_active: boolean;
  enrolled_photos_count: number;
  courses: string[];
  created_at: string | null;
}

export interface UserPhotoItem {
  embedding_id?: number;
  photo_no: number;
  photo_path: string;
  url: string | null;
  has_embedding: boolean;
  model_name?: string;
  created_at?: string | null;
}

export interface CameraItem {
  camera_id: number;
  venue_id: number;
  venue_code: string;
  venue_type: string;
  position: 'Front' | 'Back' | 'Gate' | string;
  stream_url: string | null;
  roi_json: string | null;
  zone_polygons_json: string | null;
  is_active: boolean;
}

export interface AdminOverview {
  total_students: number;
  total_teachers: number;
  total_cameras: number;
  today_classes: number;
  pending_disputes: number;
}

export interface TimetableSlotItem {
  slot_id: number;
  section_id: number;
  section_code: string;
  course_id: number;
  course_code: string;
  course_short: string;
  course_name: string;
  teacher_id: number;
  teacher_name: string;
  employee_no: string | null;
  venue_id: number;
  venue_code: string;
  venue_type: string;
  day_of_week: number;
  day_name: string;
  start_time: string;
  end_time: string;
  upload_file_name: string | null;
  uploaded_at: string | null;
}

export interface TimetableUploadResult {
  uploaded_file: string;
  slots_created: number;
  sessions_generated: number;
  warnings: string[];
}

export interface TimetableUploadHistoryItem {
  upload_file_name: string;
  uploaded_by: number | null;
  uploaded_by_name: string | null;
  uploaded_at: string | null;
  slots_count: number;
  is_current: boolean;
}

export interface CourseAttendanceStat {
  course_id: number;
  course_code: string;
  short_name: string;
  course_name: string;
  attended: number;
  total: number;
  pct: number;
  is_shortage: boolean;
  classes_needed: number;
}

export interface StudentAttendanceSummary {
  student_id: number;
  full_name: string;
  arid_no: string | null;
  section_id: number | null;
  section_code: string | null;
  overall: {
    attended: number;
    total: number;
    pct: number;
    is_shortage: boolean;
    classes_needed: number;
  };
  courses: CourseAttendanceStat[];
}

export interface SessionCaptureItem {
  capture_id: number;
  session_id: number;
  camera_id: number | null;
  capture_index: number;
  captured_at: string | null;
  frame_image_path: string | null;
  frame_image_url: string | null;
  annotated_image_path: string | null;
  annotated_image_url: string | null;
  detections: unknown;
}

export interface StudentHistoryDispute {
  dispute_id: number;
  reason: string;
  evidence_photo_path: string | null;
  evidence_photo_url: string | null;
  has_photo: boolean;
  status: 'pending' | 'approved' | 'rejected';
  teacher_comment: string | null;
  submitted_at: string | null;
  decided_at: string | null;
}

export interface StudentHistoryItem {
  attendance_id: number;
  session_id: number;
  session_date: string;
  scheduled_start: string;
  scheduled_end: string;
  course_id: number;
  course_code: string;
  short_name: string;
  course_name: string;
  teacher_name: string;
  venue_code: string;
  detected_count: number;
  total_captures: number;
  auto_status: 'Present' | 'Absent';
  final_status: 'Present' | 'Absent';
  is_override: boolean;
  detected_indexes: number[];
  dispute: StudentHistoryDispute | null;
  captures: SessionCaptureItem[];
}

export interface ArchiveSessionItem {
  session_id: number;
  session_date: string;
  scheduled_start: string;
  scheduled_end: string;
  held_status: string | null;
  schedule_remark: string | null;
  section_id: number;
  section_code: string;
  course_id: number;
  course_code: string;
  short_name: string;
  course_name: string;
  teacher_id: number;
  teacher_name: string;
  venue_id: number;
  venue_code: string;
  present_count: number;
  absent_count: number;
  total_students: number;
}

export interface SessionStudentAttendance {
  attendance_id: number;
  student_id: number;
  full_name: string;
  arid_no: string | null;
  detected_count: number;
  total_captures: number;
  auto_status: 'Present' | 'Absent';
  final_status: 'Present' | 'Absent';
  is_override: boolean;
  override_by: number | null;
  detected_indexes: number[];
  updated_at: string | null;
}

export interface SessionAttendanceDetail {
  session: ArchiveSessionItem & { session_state: string };
  can_edit: boolean;
  captures: SessionCaptureItem[];
  students: SessionStudentAttendance[];
}

export interface ShortageRow {
  student_id: number;
  full_name: string;
  arid_no: string | null;
  section_id: number | null;
  section_code: string | null;
  course_id: number;
  course_code: string;
  short_name: string;
  course_name: string;
  attended: number;
  total: number;
  pct: number;
  is_shortage: boolean;
  classes_needed: number;
}

export interface AdminAttendanceStudentRow {
  student_id: number;
  full_name: string;
  arid_no: string | null;
  section_id: number | null;
  section_code: string | null;
  attended: number;
  total: number;
  pct: number;
  is_shortage: boolean;
  classes_needed: number;
}

export interface AdminAnalyticsResponse {
  overall_attendance_pct: number;
  classes_held_pct: number;
  total_students: number;
  total_shortage_count: number;
  unique_shortage_students: number;
  weekly_trend: { week_start: string; label: string; attended: number; total: number; pct: number }[];
  by_course: { course_id: number; course_code: string; short_name: string; course_name: string; attended: number; total: number; pct: number }[];
  by_section: { section_id: number; section_code: string; attended: number; total: number; pct: number; total_students: number; shortage_count: number }[];
  shortage_rows: ShortageRow[];
}

export interface DisputeItem {
  dispute_id: number;
  attendance_id: number;
  session_id: number;
  student_id: number;
  student_name: string;
  arid_no: string | null;
  section_code: string | null;
  course_id: number;
  course_code: string;
  short_name: string;
  course_name: string;
  teacher_id: number;
  teacher_name: string;
  venue_code: string;
  session_date: string;
  scheduled_start: string;
  scheduled_end: string;
  detected_count: number;
  total_captures: number;
  auto_status: 'Present' | 'Absent';
  final_status: 'Present' | 'Absent';
  detected_indexes: number[];
  reason: string;
  evidence_photo_path: string | null;
  evidence_photo_url: string | null;
  has_photo: boolean;
  status: 'pending' | 'approved' | 'rejected';
  teacher_comment: string | null;
  decided_by: number | null;
  submitted_at: string | null;
  decided_at: string | null;
}

export interface ScheduleSessionItem {
  session_id: number;
  slot_id: number | null;
  section_id: number;
  section_code: string;
  course_id: number;
  course_code: string;
  short_name: string;
  course_name: string;
  teacher_id: number;
  teacher_name: string;
  employee_no: string | null;
  venue_id: number;
  venue_code: string;
  venue_type: string;
  is_online: boolean;
  original_venue_id: number | null;
  original_venue_code: string | null;
  session_date: string;
  scheduled_start: string;
  scheduled_end: string;
  original_date: string | null;
  original_start: string | null;
  original_end: string | null;
  session_state: string;
  is_swapped: boolean;
  schedule_remark: string | null;
  held_status: string | null;
  actual_time_in: string | null;
  actual_time_out: string | null;
  ai_status: string | null;
}

export interface TeacherTodayResponse {
  date: string;
  today_sessions: ScheduleSessionItem[];
  next_upcoming: ScheduleSessionItem | null;
  badges: {
    pending_disputes: number;
    pending_swaps: number;
    unread_notifications: number;
    active_alerts: number;
  };
}

export interface SwapItem {
  change_id: number;
  change_type: 'venue' | 'time' | 'reschedule';
  status: 'pending' | 'accepted' | 'declined' | 'applied';
  direction: 'sent' | 'received' | null;
  from_session_id: number;
  to_session_id: number | null;
  requested_by: number;
  requested_by_name: string;
  target_teacher_id: number | null;
  target_teacher_name: string | null;
  target_date: string | null;
  target_start: string | null;
  target_end: string | null;
  from_venue_id: number | null;
  from_venue_code: string | null;
  target_venue_id: number | null;
  target_venue_code: string | null;
  created_at: string | null;
  decided_at: string | null;
  from_session: ScheduleSessionItem | null;
  to_session: ScheduleSessionItem | null;
}

export interface ActivityModuleSummary {
  name: 'Mobile Usage' | 'Sitting' | 'Teacher Tracking' | string;
  status: 'ready' | 'processing' | 'nodata' | string;
  metric_value: number | null;
  chip: string;
  summary: string;
  zones?: Record<string, number> | null;
}

export interface ChrRowItem {
  session_id: number;
  session_date: string;
  scheduled_start: string;
  scheduled_end: string;
  section_id: number;
  section_code: string;
  course_id: number;
  course_code: string;
  short_name: string;
  course_name: string;
  teacher_id: number;
  teacher_name: string;
  employee_no: string | null;
  venue_id: number;
  venue_code: string;
  session_state: string;
  is_swapped: boolean;
  schedule_remark: string | null;
  ai_status: string | null;
  held_status: string | null;
  actual_time_in: string | null;
  actual_time_out: string | null;
  late_in_minutes: number | null;
  early_out_minutes: number | null;
  teacher_presence_pct: number | null;
  director_remark_text: string | null;
  director_remark_by: number | null;
  director_remark_by_name: string | null;
  director_remark_sent_at: string | null;
  director_remark_status: 'delivered' | 'seen' | null;
}

export interface ChrDetailItem extends ChrRowItem {
  chr_evidence: Record<string, unknown> | null;
  attendance: {
    present_count: number;
    absent_count: number;
    total_students: number;
  };
  modules: ActivityModuleSummary[];
  activity_details: Record<string, unknown> | null;
  director_remark: {
    text: string;
    sent_by: number | null;
    sent_by_name: string | null;
    sent_at: string | null;
    status: 'delivered' | 'seen' | null;
  } | null;
}

export interface ActivityReportItem {
  session_id: number;
  session_date: string;
  scheduled_start: string;
  scheduled_end: string;
  actual_time_in: string | null;
  section_id: number;
  section_code: string;
  course_id: number;
  course_code: string;
  short_name: string;
  course_name: string;
  teacher_id: number;
  teacher_name: string;
  venue_code: string;
  schedule_remark: string | null;
  ai_status: string | null;
  mobile_status: string;
  mobile_user_count: number | null;
  sitting_status: string;
  sitting_good_pct: number | null;
  teacher_tracking_status: string;
  board_usage_pct: number | null;
  teacher_zones: Record<string, number> | null;
  activity_details: Record<string, unknown> | null;
  modules: ActivityModuleSummary[];
}

export interface StudentAlertItem {
  alert_id: number;
  event_type: 'mobile' | 'bunk' | 'gate_entry' | string;
  student_id: number | null;
  student_name: string | null;
  arid_no: string | null;
  session_id: number | null;
  session_date: string | null;
  scheduled_start: string | null;
  course_id: number | null;
  course_code: string | null;
  short_name: string | null;
  course_name: string | null;
  section_code: string | null;
  venue_code: string | null;
  camera_id: number | null;
  detected_at: string | null;
  confidence: number | null;
  snapshot_path: string | null;
  snapshot_url: string | null;
  details: string | null;
  is_resolved: boolean;
}

export interface NotificationItem {
  notification_id: number;
  user_id: number;
  notice_type: string;
  title: string;
  body: string;
  ref_id: number | null;
  is_read: boolean;
  created_at: string | null;
}

export interface NotificationFeedResponse {
  unread_count: number;
  items: NotificationItem[];
}

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
  }
}

/* ---------- Session storage (browser only) ---------- */
const hasStorage = () => typeof window !== 'undefined' && !!window.localStorage;

export const session = {
  getToken(): string | null {
    return hasStorage() ? window.localStorage.getItem(TOKEN_KEY) : null;
  },
  getUser(): ApiUser | null {
    if (!hasStorage()) return null;
    try {
      const raw = window.localStorage.getItem(USER_KEY);
      return raw ? (JSON.parse(raw) as ApiUser) : null;
    } catch {
      return null;
    }
  },
  save(token: string, user: ApiUser) {
    if (!hasStorage()) return;
    window.localStorage.setItem(TOKEN_KEY, token);
    window.localStorage.setItem(USER_KEY, JSON.stringify(user));
  },
  saveUser(user: ApiUser) {
    if (hasStorage()) window.localStorage.setItem(USER_KEY, JSON.stringify(user));
  },
  clear() {
    if (!hasStorage()) return;
    window.localStorage.removeItem(TOKEN_KEY);
    window.localStorage.removeItem(USER_KEY);
  },
};

/* ---------- Typed fetch helper ---------- */
function errorMessage(body: unknown, fallback: string): string {
  const detail = (body as { detail?: unknown } | null)?.detail;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail) && detail.length) {
    const first = detail[0] as { msg?: string };
    if (first?.msg) return first.msg;
  }
  return fallback;
}

export async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  const isForm = typeof FormData !== 'undefined' && init.body instanceof FormData;
  if (init.body !== undefined && !isForm && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }
  const token = session.getToken();
  if (token) headers.set('Authorization', `Bearer ${token}`);

  let res: Response;
  try {
    res = await fetch(`${API_BASE_URL}${path}`, { ...init, headers });
  } catch {
    throw new ApiError(0, 'Cannot reach the server. Check that the API is running.');
  }

  const text = await res.text();
  let body: unknown = null;
  if (text) {
    try {
      body = JSON.parse(text);
    } catch {
      body = null;
    }
  }
  if (!res.ok) throw new ApiError(res.status, errorMessage(body, `Request failed (${res.status})`));
  return body as T;
}

/* ---------- Auth ---------- */
export const authApi = {
  async login(identifier: string, password: string): Promise<ApiUser> {
    const res = await apiFetch<LoginResponse>('/api/auth/login', {
      method: 'POST',
      body: JSON.stringify({ identifier: identifier.trim(), password }),
    });
    session.save(res.access_token, res.user);
    return res.user;
  },
  async me(): Promise<ApiUser> {
    const user = await apiFetch<ApiUser>('/api/auth/me');
    session.saveUser(user);
    return user;
  },
  changePassword(currentPassword: string, newPassword: string) {
    return apiFetch<{ ok: boolean }>('/api/auth/change-password', {
      method: 'POST',
      body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
    });
  },
  async setPushPreference(pushEnabled: boolean): Promise<boolean> {
    const res = await apiFetch<{ push_enabled: boolean }>('/api/auth/push-preference', {
      method: 'PATCH',
      body: JSON.stringify({ push_enabled: pushEnabled }),
    });
    const user = session.getUser();
    if (user) session.saveUser({ ...user, push_enabled: res.push_enabled });
    return res.push_enabled;
  },
  logout() {
    session.clear();
  },
};

/* ---------- Admin & Lookups ---------- */
export const adminApi = {
  getSections() {
    return apiFetch<SectionItem[]>('/api/admin/sections');
  },
  getCourses() {
    return apiFetch<CourseItem[]>('/api/admin/courses');
  },
  getVenues() {
    return apiFetch<VenueItem[]>('/api/admin/venues');
  },
  getUsers(params?: { role?: string; section_id?: number; search?: string; is_active?: boolean }) {
    return apiFetch<AdminUserItem[]>(`/api/admin/users${buildQuery(params)}`);
  },
  createUser(body: {
    role: string;
    full_name: string;
    email?: string | null;
    password?: string | null;
    employee_no?: string | null;
    arid_no?: string | null;
    department?: string | null;
    discipline?: string | null;
    session_label?: string | null;
    section_id?: number | null;
    section_code?: string | null;
    is_active?: boolean;
  }) {
    return apiFetch<AdminUserItem>('/api/admin/users', { method: 'POST', body: JSON.stringify(body) });
  },
  updateUser(userId: number, body: Record<string, unknown>) {
    return apiFetch<AdminUserItem>(`/api/admin/users/${userId}`, { method: 'PUT', body: JSON.stringify(body) });
  },
  toggleUserStatus(userId: number, isActive?: boolean) {
    return apiFetch<AdminUserItem>(`/api/admin/users/${userId}/status`, {
      method: 'PATCH',
      body: JSON.stringify(isActive === undefined ? {} : { is_active: isActive }),
    });
  },
  uploadUserPhotos(userId: number, files: File[]) {
    const fd = new FormData();
    files.forEach(f => fd.append('files', f));
    return apiFetch<{ user_id: number; uploaded: number; photos: UserPhotoItem[] }>(`/api/admin/users/${userId}/photos`, {
      method: 'POST',
      body: fd,
    });
  },
  getUserPhotos(userId: number) {
    return apiFetch<{ user_id: number; photos: UserPhotoItem[] }>(`/api/admin/users/${userId}/photos`);
  },
  getCameras() {
    return apiFetch<CameraItem[]>('/api/admin/cameras');
  },
  createCamera(body: {
    venue_id?: number;
    venue_code?: string;
    position: string;
    stream_url?: string | null;
    roi_json?: string | Record<string, unknown> | null;
    zone_polygons_json?: string | Record<string, unknown> | null;
    is_active?: boolean;
  }) {
    return apiFetch<CameraItem>('/api/admin/cameras', { method: 'POST', body: JSON.stringify(body) });
  },
  updateCamera(cameraId: number, body: Record<string, unknown>) {
    return apiFetch<CameraItem>(`/api/admin/cameras/${cameraId}`, { method: 'PUT', body: JSON.stringify(body) });
  },
  deleteCamera(cameraId: number) {
    return apiFetch<{ deleted: boolean; camera_id: number }>(`/api/admin/cameras/${cameraId}`, { method: 'DELETE' });
  },
  getOverview() {
    return apiFetch<AdminOverview>('/api/admin/overview');
  },
};

/* ---------- Timetable ---------- */
export const timetableApi = {
  getSlots(params?: { section_id?: number; teacher_id?: number; day_of_week?: number }) {
    return apiFetch<TimetableSlotItem[]>(`/api/timetable/slots${buildQuery(params)}`);
  },
  upload(file: File) {
    const fd = new FormData();
    fd.append('file', file);
    return apiFetch<TimetableUploadResult>('/api/timetable/upload', { method: 'POST', body: fd });
  },
  getUploads() {
    return apiFetch<TimetableUploadHistoryItem[]>('/api/timetable/uploads');
  },
};

/* ---------- Attendance ---------- */
export const attendanceApi = {
  getStudentSummary(studentId?: number) {
    return apiFetch<StudentAttendanceSummary>(`/api/attendance/student/summary${buildQuery({ student_id: studentId })}`);
  },
  getStudentHistory(params?: { student_id?: number; course_id?: number; status?: string }) {
    return apiFetch<StudentHistoryItem[]>(`/api/attendance/student/history${buildQuery(params)}`);
  },
  getArchive(params?: { section_id?: number; course_id?: number; date_from?: string; date_to?: string }) {
    return apiFetch<ArchiveSessionItem[]>(`/api/attendance/archive${buildQuery(params)}`);
  },
  getSessionDetail(sessionId: number) {
    return apiFetch<SessionAttendanceDetail>(`/api/attendance/sessions/${sessionId}`);
  },
  override(attendanceId: number, finalStatus: 'Present' | 'Absent') {
    return apiFetch<SessionStudentAttendance>(`/api/attendance/${attendanceId}/override`, {
      method: 'PATCH',
      body: JSON.stringify({ final_status: finalStatus }),
    });
  },
  getShortage(params?: { section_id?: number; course_id?: number; search?: string }) {
    return apiFetch<ShortageRow[]>(`/api/attendance/shortage${buildQuery(params)}`);
  },
  sendBulkAlert(body?: { section_id?: number; course_id?: number; student_ids?: number[] }) {
    return apiFetch<{ notified_count: number; student_ids: number[] }>('/api/attendance/shortage/bulk-alert', {
      method: 'POST',
      body: JSON.stringify(body ?? {}),
    });
  },
  getAdminList(params?: {
    section_id?: number;
    course_id?: number;
    date_from?: string;
    date_to?: string;
    shortage_only?: boolean;
    search?: string;
  }) {
    return apiFetch<AdminAttendanceStudentRow[]>(`/api/attendance/admin/list${buildQuery(params)}`);
  },
  getAdminAnalytics(sectionId?: number) {
    return apiFetch<AdminAnalyticsResponse>(`/api/attendance/admin/analytics${buildQuery({ section_id: sectionId })}`);
  },
};

/* ---------- Disputes ---------- */
export const disputesApi = {
  create(attendanceId: number, reason: string, evidencePhoto?: File | null) {
    const fd = new FormData();
    fd.append('attendance_id', String(attendanceId));
    fd.append('reason', reason);
    if (evidencePhoto) fd.append('evidence_photo', evidencePhoto);
    return apiFetch<DisputeItem>('/api/disputes', { method: 'POST', body: fd });
  },
  list(status?: string) {
    return apiFetch<DisputeItem[]>(`/api/disputes${buildQuery({ status })}`);
  },
  decide(disputeId: number, decision: 'approved' | 'rejected', comment?: string) {
    return apiFetch<DisputeItem>(`/api/disputes/${disputeId}/decide`, {
      method: 'PATCH',
      body: JSON.stringify({ decision, comment: comment ?? '' }),
    });
  },
};

/* ---------- Schedule, Swaps & Reschedule ---------- */
export const scheduleApi = {
  getSessions(params?: {
    date?: string;
    date_from?: string;
    date_to?: string;
    section_id?: number;
    teacher_id?: number;
    held_status?: string;
    session_state?: string;
  }) {
    return apiFetch<ScheduleSessionItem[]>(`/api/schedule/sessions${buildQuery(params)}`);
  },
  getTeacherToday() {
    return apiFetch<TeacherTodayResponse>('/api/schedule/teacher/today');
  },
  getSwapCandidates(sessionId: number, kind: 'venue' | 'time') {
    return apiFetch<ScheduleSessionItem[]>(`/api/schedule/swap-candidates${buildQuery({ session_id: sessionId, kind })}`);
  },
  createSwap(body: { change_type: 'venue' | 'time'; from_session_id: number; to_session_id: number }) {
    return apiFetch<SwapItem>('/api/schedule/swaps', { method: 'POST', body: JSON.stringify(body) });
  },
  listSwaps(status?: string) {
    return apiFetch<SwapItem[]>(`/api/schedule/swaps${buildQuery({ status })}`);
  },
  respondSwap(changeId: number, decision: 'accepted' | 'declined') {
    return apiFetch<SwapItem>(`/api/schedule/swaps/${changeId}/respond`, {
      method: 'PATCH',
      body: JSON.stringify({ decision }),
    });
  },
  getFreeSlots(date: string, startTime: string, endTime: string) {
    return apiFetch<{ venue_id: number; venue_code: string; venue_type: string }[]>(
      `/api/schedule/free-slots${buildQuery({ date, start_time: startTime, end_time: endTime })}`,
    );
  },
  reschedule(body: {
    session_id: number;
    target_date: string;
    target_start: string;
    target_end: string;
    target_venue_id: number;
  }) {
    return apiFetch<{ change: SwapItem | null; session: ScheduleSessionItem | null }>('/api/schedule/reschedule', {
      method: 'POST',
      body: JSON.stringify(body),
    });
  },
};

/* ---------- Reports (CHR, Remarks, Activity, Alerts) ---------- */
export const reportsApi = {
  getChr(params?: { date?: string; date_from?: string; date_to?: string; held_status?: string; search?: string }) {
    return apiFetch<ChrRowItem[]>(`/api/reports/chr${buildQuery(params)}`);
  },
  getChrDetail(sessionId: number) {
    return apiFetch<ChrDetailItem>(`/api/reports/chr/${sessionId}`);
  },
  postRemark(sessionId: number, text: string) {
    return apiFetch<{
      session_id: number;
      director_remark_text: string;
      director_remark_by: number;
      director_remark_sent_at: string;
      director_remark_status: 'delivered' | 'seen';
    }>(`/api/reports/chr/${sessionId}/remark`, { method: 'POST', body: JSON.stringify({ text }) });
  },
  markRemarkSeen(sessionId: number) {
    return apiFetch<{ session_id: number; director_remark_status: 'seen' }>(`/api/reports/chr/${sessionId}/remark/seen`, {
      method: 'PATCH',
    });
  },
  getActivity(params?: { date?: string; date_from?: string; date_to?: string; search?: string }) {
    return apiFetch<ActivityReportItem[]>(`/api/reports/activity${buildQuery(params)}`);
  },
  getAlerts(params?: { event_type?: string; is_resolved?: boolean }) {
    return apiFetch<StudentAlertItem[]>(`/api/reports/alerts${buildQuery(params)}`);
  },
  resolveAlert(alertId: number) {
    return apiFetch<{ alert_id: number; is_resolved: boolean }>(`/api/reports/alerts/${alertId}/resolve`, {
      method: 'PATCH',
    });
  },
};

/* ---------- Notifications ---------- */
export const notificationsApi = {
  list(params?: { notice_type?: string; unread_only?: boolean }) {
    return apiFetch<NotificationFeedResponse>(`/api/notifications${buildQuery(params)}`);
  },
  markRead(notificationId: number) {
    return apiFetch<{ notification_id: number; is_read: boolean }>(`/api/notifications/${notificationId}/read`, {
      method: 'PATCH',
    });
  },
  markAllRead() {
    return apiFetch<{ updated_count: number }>('/api/notifications/read-all', { method: 'PATCH' });
  },
};

/* ---------- AI Orchestration & Live Camera Streams ---------- */
export type AiVideoMode = 'all' | 'attendance' | 'teacher_chr' | 'activity' | 'teacher_tracking';

export interface AiRuntimeProfile {
  tier: number;
  gpu_name: string;
  vram_gb: number;
  has_tensor_cores: boolean;
  device: string;
  use_fp16: boolean;
  phone_imgsz: number;
  pose_imgsz: number;
  sample_fps: number;
  tracker_config: string;
  onnx_providers: string[];
}

export interface AiJobItem {
  job_id: string;
  task_type: 'session_video' | 'gate_video' | 'extract_embeddings' | string;
  session_id: number | null;
  camera_id: number | null;
  user_id: number | null;
  mode: string | null;
  status: 'queued' | 'running' | 'completed' | 'failed';
  progress_msg: string;
  result: Record<string, unknown> | null;
  error: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface AiLiveStreamInfo {
  camera_id: number;
  source: string;
  position: string;
  session_id: number | null;
  started_at: string;
  last_tick_at: string | null;
  last_faces_seen: number;
}

export interface AiStatusResponse {
  runtime: AiRuntimeProfile;
  active_onnx_provider: string;
  active_camera_ids: number[];
  active_streams: AiLiveStreamInfo[];
  recent_jobs: AiJobItem[];
}

/** Build authenticated MJPEG stream URL for `<img src={liveCameraUrl(id)} />`. */
export function liveCameraUrl(cameraId: number, cacheBust?: number): string {
  const token = session.getToken() ?? '';
  const extra = cacheBust ? `&t=${cacheBust}` : '';
  return `${API_BASE_URL}/api/ai/cameras/${cameraId}/live?token=${encodeURIComponent(token)}${extra}`;
}

export const aiApi = {
  getStatus() {
    return apiFetch<AiStatusResponse>('/api/ai/status');
  },
  enrollUser(userId: number) {
    return apiFetch<{ job_id: string; status: string; user_id: number }>(`/api/ai/enroll/${userId}`, {
      method: 'POST',
    });
  },
  processSessionVideo(sessionId: number, file: File, mode: AiVideoMode = 'all', cameraId?: number) {
    const fd = new FormData();
    fd.append('video', file);
    fd.append('mode', mode);
    if (cameraId !== undefined) fd.append('camera_id', String(cameraId));
    return apiFetch<{
      job_id: string;
      status: string;
      session_id: number;
      mode: string;
      video_path: string;
    }>(`/api/ai/sessions/${sessionId}/process-video`, {
      method: 'POST',
      body: fd,
    });
  },
  processGateVideo(file: File, cameraId?: number, checkDate?: string) {
    const fd = new FormData();
    fd.append('video', file);
    if (cameraId !== undefined) fd.append('camera_id', String(cameraId));
    if (checkDate) fd.append('check_date', checkDate);
    return apiFetch<{
      job_id: string;
      status: string;
      video_path: string;
      check_date: string;
    }>('/api/ai/gate/process-video', {
      method: 'POST',
      body: fd,
    });
  },
  listJobs(params?: { limit?: number; session_id?: number }) {
    return apiFetch<AiJobItem[]>(`/api/ai/jobs${buildQuery(params)}`);
  },
  getJob(jobId: string) {
    return apiFetch<AiJobItem>(`/api/ai/jobs/${jobId}`);
  },
  startLive(cameraId: number, body?: { stream_url_override?: string; session_id?: number }) {
    return apiFetch<{ camera_id: number; active: boolean; source: string }>(`/api/ai/cameras/${cameraId}/start-live`, {
      method: 'POST',
      body: JSON.stringify(body ?? {}),
    });
  },
  stopLive(cameraId: number) {
    return apiFetch<{ camera_id: number; active: boolean }>(`/api/ai/cameras/${cameraId}/stop-live`, {
      method: 'POST',
    });
  },
};
