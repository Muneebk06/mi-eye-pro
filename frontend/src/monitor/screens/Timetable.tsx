import { useEffect, useMemo, useState } from 'react';
import {
  ApiUser,
  ScheduleSessionItem,
  SectionItem,
  TimetableSlotItem,
  adminApi,
  fmtIsoDate,
  fmtTimeRange,
  scheduleApi,
  timetableApi,
} from '@/lib/api';
import { Role, Screen } from '../types';
import Header from '../components/Header';

interface Props {
  navigate: (s: Screen) => void;
  role: Role;
  user?: ApiUser | null;
  onMenu?: () => void;
}

const WEEK_DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri'] as const;
const DAY_FULL = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'] as const;

function localIso(d: Date): string {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, '0');
  const day = String(d.getDate()).padStart(2, '0');
  return `${y}-${m}-${day}`;
}

function parseIso(iso: string): Date {
  const [y, m, d] = iso.split('-').map(Number);
  return new Date(y, m - 1, d);
}

function addDaysIso(iso: string, delta: number): string {
  const d = parseIso(iso);
  d.setDate(d.getDate() + delta);
  return localIso(d);
}

/** ISO weekday 1 (Mon) .. 7 (Sun). */
function isoWeekday(iso: string): number {
  const g = parseIso(iso).getDay();
  return g === 0 ? 7 : g;
}

function initialWeekday(): string {
  const today = localIso(new Date());
  const dow = isoWeekday(today);
  if (dow <= 5) return today;
  return addDaysIso(today, 8 - dow);
}

function mondayOf(iso: string): string {
  return addDaysIso(iso, -(isoWeekday(iso) - 1));
}

export default function Timetable({ navigate, role, user, onMenu }: Props) {
  const todayIso = useMemo(() => localIso(new Date()), []);
  const [date, setDate] = useState(initialWeekday);
  const [sectionId, setSectionId] = useState<string>('all');
  const [sections, setSections] = useState<SectionItem[]>([]);
  const [slots, setSlots] = useState<TimetableSlotItem[]>([]);
  const [datedSessions, setDatedSessions] = useState<ScheduleSessionItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const wide = role === 'admin' || role === 'director';
  const monday = mondayOf(date);
  const week = useMemo(() => WEEK_DAYS.map((_, i) => addDaysIso(monday, i)), [monday]);
  const selectedDow = isoWeekday(date);

  useEffect(() => {
    if (!wide) return;
    let cancelled = false;
    adminApi
      .getSections()
      .then(list => {
        if (!cancelled) setSections(list.filter(s => s.is_active));
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [wide]);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);

    const slotParams: { section_id?: number; teacher_id?: number } = {};
    const sessParams: { date: string; section_id?: number } = { date };

    if (role === 'student' && user?.section_id) {
      slotParams.section_id = user.section_id;
    } else if (role === 'teacher' && user?.user_id) {
      slotParams.teacher_id = user.user_id;
    } else if (wide && sectionId !== 'all') {
      slotParams.section_id = Number(sectionId);
      sessParams.section_id = Number(sectionId);
    }

    Promise.all([timetableApi.getSlots(slotParams), scheduleApi.getSessions(sessParams).catch(() => [])])
      .then(([slotList, sessList]) => {
        if (cancelled) return;
        setSlots(slotList);
        setDatedSessions(sessList);
      })
      .catch(err => {
        if (!cancelled) setError(err instanceof Error ? err.message : 'Failed to load timetable');
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [role, user?.section_id, user?.user_id, wide, sectionId, date]);

  const dayItems = useMemo(() => {
    // Prefer dated lecture_sessions for this exact date when available (captures date-specific swaps/reschedules),
    // otherwise display recurring weekly slots from GET /api/timetable/slots.
    const activeDated = datedSessions.filter(s => s.session_state !== 'Cancelled');
    if (activeDated.length > 0) {
      return activeDated.map(s => ({
        key: `sess-${s.session_id}`,
        start: s.scheduled_start,
        end: s.scheduled_end,
        courseCode: s.course_code,
        courseName: s.course_name,
        teacherName: s.teacher_name,
        venueCode: s.venue_code,
        sectionCode: s.section_code,
        isOnline: s.is_online,
        isSwapped: s.is_swapped || s.session_state === 'Rescheduled',
        remark: s.schedule_remark,
      }));
    }
    return slots
      .filter(sl => sl.day_of_week === selectedDow)
      .map(sl => ({
        key: `slot-${sl.slot_id}`,
        start: sl.start_time,
        end: sl.end_time,
        courseCode: sl.course_code,
        courseName: sl.course_name,
        teacherName: sl.teacher_name,
        venueCode: sl.venue_code,
        sectionCode: sl.section_code,
        isOnline: sl.venue_type.toLowerCase() === 'online',
        isSwapped: false,
        remark: null as string | null,
      }));
  }, [datedSessions, slots, selectedDow]);

  const shift = (n: number) => setDate(addDaysIso(date, n * 7));

  return (
    <div className="pb-6">
      <Header title="Timetable" onBack={onMenu ? undefined : () => navigate('dashboard')} onMenu={onMenu} />
      <div className="bg-white border-b border-gray-200 px-4 pt-2 pb-2">
        <div className="flex items-center justify-between">
          <button onClick={() => shift(-1)} aria-label="Previous week" className="w-11 h-11 flex items-center justify-center text-gray-600 active:opacity-60">
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none">
              <path d="M15 19l-7-7 7-7" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
          </button>
          <span className="text-xs font-bold text-gray-600">
            {fmtIsoDate(week[0])} – {fmtIsoDate(week[4])}
          </span>
          <button onClick={() => shift(1)} aria-label="Next week" className="w-11 h-11 flex items-center justify-center text-gray-600 active:opacity-60">
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none">
              <path d="M9 5l7 7-7 7" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
          </button>
        </div>
        <div className="grid grid-cols-5 gap-1">
          {week.map((iso, i) => {
            const on = iso === date;
            return (
              <button
                key={iso}
                onClick={() => setDate(iso)}
                className="min-h-12 rounded-lg flex flex-col items-center justify-center"
                style={{ background: on ? '#166534' : 'transparent', color: on ? '#fff' : '#64748B' }}
              >
                <span className="text-xs" style={{ fontWeight: on ? 700 : 500 }}>
                  {WEEK_DAYS[i]}
                </span>
                <span className="text-xs">
                  {Number(iso.slice(8))}
                  {iso === todayIso ? ' •' : ''}
                </span>
              </button>
            );
          })}
        </div>
      </div>

      <div className="px-4 pt-4 space-y-3">
        <div className="flex items-center justify-between gap-3">
          <div>
            <div className="text-sm font-bold text-gray-900">
              {DAY_FULL[selectedDow - 1]}, {fmtIsoDate(date)}
            </div>
            <div className="text-xs text-gray-500">
              {role === 'teacher' ? 'Your classes' : role === 'student' ? user?.section_code ?? 'My section' : 'Read-only'} · swaps apply to this date only
            </div>
          </div>
          {wide && (
            <select value={sectionId} onChange={e => setSectionId(e.target.value)} className="field !w-auto !min-h-11">
              <option value="all">All sections</option>
              {sections.map(s => (
                <option key={s.section_id} value={String(s.section_id)}>
                  {s.section_code}
                </option>
              ))}
            </select>
          )}
        </div>

        {error && <div className="card border-red-200 bg-red-50 text-sm text-red-700">{error}</div>}
        {loading && <div className="card text-sm text-gray-500 text-center">Loading timetable…</div>}
        {!loading && !error && dayItems.length === 0 && (
          <div className="card text-sm text-gray-500 text-center">No classes scheduled.</div>
        )}
        {!loading &&
          dayItems.map(s => (
            <div key={s.key} className="card flex gap-3">
              <div className="w-1 rounded-full self-stretch" style={{ background: s.isSwapped ? '#D97706' : '#166534' }} />
              <div className="flex-1 min-w-0">
                <div className="flex items-start justify-between gap-2">
                  <div className="text-xs text-gray-500 font-semibold">{fmtTimeRange(s.start, s.end)}</div>
                  <div className="flex gap-1.5">
                    {s.isSwapped && <span className="tag tag-amber">Swapped</span>}
                    {s.isOnline && <span className="tag tag-blue">Online</span>}
                  </div>
                </div>
                <div className="text-sm font-bold text-gray-900 mt-1">
                  {s.courseCode} · {s.courseName}
                </div>
                <div className="text-xs text-gray-500 mt-1">
                  {s.teacherName} · {s.venueCode}
                  {role !== 'student' ? ` · ${s.sectionCode}` : ''}
                </div>
                {s.isSwapped && s.remark && <div className="text-xs text-amber-700 font-semibold mt-1">{s.remark}</div>}
              </div>
            </div>
          ))}
      </div>
    </div>
  );
}
