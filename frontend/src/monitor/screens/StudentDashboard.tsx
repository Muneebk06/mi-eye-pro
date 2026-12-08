import { useEffect, useMemo, useState } from 'react';
import {
  ApiUser,
  ScheduleSessionItem,
  StudentAttendanceSummary,
  attendanceApi,
  fmtApiTime,
  fmtIsoDateWithDay,
  scheduleApi,
} from '@/lib/api';
import { Screen } from '../types';
import Header from '../components/Header';
import Bar from '../components/Bar';
import { Icon } from '../components/Icons';

interface Props {
  navigate: (s: Screen) => void;
  onMenu: () => void;
  onOpenCourse: (courseId: number) => void;
  user?: ApiUser | null;
}

function localIso(d: Date): string {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, '0');
  const day = String(d.getDate()).padStart(2, '0');
  return `${y}-${m}-${day}`;
}

function greeting(): string {
  const h = new Date().getHours();
  return h < 12 ? 'Good morning,' : h < 17 ? 'Good afternoon,' : 'Good evening,';
}

export default function StudentDashboard({ navigate, onOpenCourse, onMenu, user }: Props) {
  const todayIso = useMemo(() => localIso(new Date()), []);
  const [summary, setSummary] = useState<StudentAttendanceSummary | null>(null);
  const [nextClass, setNextClass] = useState<ScheduleSessionItem | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);

    Promise.all([
      attendanceApi.getStudentSummary(),
      scheduleApi.getSessions({ date_from: todayIso }).catch(() => []),
    ])
      .then(([sum, sessions]) => {
        if (cancelled) return;
        setSummary(sum);
        const nowTime = new Date().toTimeString().slice(0, 8);
        const upcoming = sessions.find(
          s =>
            (s.session_state === 'Scheduled' || s.session_state === 'Rescheduled') &&
            (s.session_date > todayIso || (s.session_date === todayIso && s.scheduled_start >= nowTime)),
        );
        setNextClass(upcoming ?? null);
      })
      .catch(err => {
        if (!cancelled) setError(err instanceof Error ? err.message : 'Failed to load dashboard');
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [todayIso]);

  const fullName = summary?.full_name ?? user?.full_name ?? 'Student';
  const aridNo = summary?.arid_no ?? user?.arid_no ?? '';
  const sectionCode = summary?.section_code ?? user?.section_code ?? '';

  return (
    <div className="pb-6">
      <Header
        title="Dashboard"
        showMenu
        onMenu={onMenu}
        onNotifications={() => navigate('notifications')}
        hero={
          <div>
            <p className="text-sm text-white/90">{greeting()}</p>
            <h2 className="text-white text-[22px] font-bold leading-tight">{fullName}</h2>
            <p className="text-xs text-white/90 mt-0.5">
              {aridNo ? `Arid No. ${aridNo}` : ''}
              {sectionCode ? `${aridNo ? ' · ' : ''}${sectionCode}` : ''}
            </p>
          </div>
        }
      />

      <div className="dashboard-grid px-4 -mt-6 relative z-30 space-y-3">
        <div className="card" style={{ borderLeft: '4px solid #166534' }}>
          <h3 className="label !mb-1 !text-gray-600">Next class</h3>
          {loading ? (
            <div className="text-sm text-gray-500">Loading next class…</div>
          ) : nextClass ? (
            <>
              <div className="stat">
                {nextClass.session_date === todayIso
                  ? fmtApiTime(nextClass.scheduled_start)
                  : `${fmtIsoDateWithDay(nextClass.session_date)} · ${fmtApiTime(nextClass.scheduled_start)}`}
              </div>
              <div className="title-card mt-1">
                {nextClass.course_code} · {nextClass.course_name}
              </div>
              <div className="flex items-center gap-4 mt-2 text-sm text-gray-600 flex-wrap">
                <span className="flex items-center gap-1">
                  <Icon name="pin" size={16} />
                  {nextClass.venue_code}
                </span>
                <span className="flex items-center gap-1">
                  <Icon name="user" size={16} />
                  {nextClass.teacher_name}
                </span>
              </div>
            </>
          ) : (
            <div className="text-sm text-gray-500">No upcoming classes scheduled.</div>
          )}
        </div>

        <div className="card space-y-4">
          <div className="flex items-center justify-between gap-2">
            <h3 className="title-card">My attendance</h3>
            {summary && summary.overall.total > 0 && (
              <span
                className={`tag ${summary.overall.is_shortage ? 'tag-red' : 'tag-green'}`}
              >
                Overall {Math.round(summary.overall.pct)}%
              </span>
            )}
          </div>

          {error && <div className="rounded-lg bg-red-50 border border-red-200 p-3 text-xs text-red-700">{error}</div>}
          {loading && <div className="text-sm text-gray-500 text-center py-4">Loading attendance…</div>}

          {!loading && !error && summary && summary.courses.length === 0 && (
            <div className="text-sm text-gray-500 text-center py-4">No attendance records yet.</div>
          )}

          {!loading &&
            summary?.courses.map(c => {
              const pctRounded = Math.round(c.pct);
              return (
                <button
                  key={c.course_id}
                  onClick={() => onOpenCourse(c.course_id)}
                  className="block w-full text-left active:opacity-70"
                >
                  <div className="grid grid-cols-[minmax(0,1fr)_auto_auto] items-start gap-3 mb-2">
                    <span className="text-sm min-w-0">
                      <b className="font-semibold text-gray-900">{c.course_code}</b>{' '}
                      <span className="text-gray-600">{c.course_name}</span>
                    </span>
                    <span
                      className="text-sm font-semibold text-gray-900 w-12 text-right flex-shrink-0"
                      style={c.is_shortage ? { color: '#B91C1C' } : undefined}
                    >
                      {pctRounded}%
                    </span>
                    <span className="text-gray-400 flex-shrink-0">
                      <Icon name="chevron" size={18} />
                    </span>
                  </div>
                  <Bar value={pctRounded} />
                  <div className="flex items-center justify-between gap-2 mt-1.5">
                    <span className="text-xs text-gray-500">
                      {c.attended}/{c.total} classes
                    </span>
                    {c.is_shortage && (
                      <span className="tag tag-red">
                        Below 75%{c.classes_needed > 0 ? ` · Need ${c.classes_needed}` : ''}
                      </span>
                    )}
                  </div>
                </button>
              );
            })}
        </div>
      </div>
    </div>
  );
}
