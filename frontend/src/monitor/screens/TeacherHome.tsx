import { useEffect, useState } from 'react';
import {
  ApiUser,
  ScheduleSessionItem,
  TeacherTodayResponse,
  fmtApiTime,
  fmtIsoDateWithDay,
  fmtTimeRange,
  scheduleApi,
} from '@/lib/api';
import { Screen } from '../types';
import Header from '../components/Header';
import { Icon } from '../components/Icons';

interface Props {
  navigate: (s: Screen) => void;
  onMenu: () => void;
  user?: ApiUser | null;
  onBadgesChange?: (badges: TeacherTodayResponse['badges']) => void;
}

type ChipState = 'upcoming' | 'held' | 'nothld' | 'resched';

const CHIP: Record<ChipState, { t: string; c: string }> = {
  upcoming: { t: 'Upcoming', c: 'tag-blue' },
  held: { t: 'Held', c: 'tag-green' },
  nothld: { t: 'Not Held', c: 'tag-red' },
  resched: { t: 'Rescheduled', c: 'tag-info' },
};

function greeting(): string {
  const h = new Date().getHours();
  return h < 12 ? 'Good morning,' : h < 17 ? 'Good afternoon,' : 'Good evening,';
}

function minutesUntil(timeStr: string): number | null {
  const m = timeStr.match(/^(\d{1,2}):(\d{2})/);
  if (!m) return null;
  const now = new Date();
  const targetMins = Number(m[1]) * 60 + Number(m[2]);
  const nowMins = now.getHours() * 60 + now.getMinutes();
  return targetMins - nowMins;
}

function fmtInMins(m: number): string {
  if (m <= 0) return 'Starting now';
  return m < 60 ? `in ${m} min` : `in ${Math.floor(m / 60)} h${m % 60 ? ` ${m % 60} min` : ''}`;
}

function sessionChipState(s: ScheduleSessionItem): ChipState {
  if (s.session_state === 'Rescheduled') return 'resched';
  if (s.held_status === 'Not Held') return 'nothld';
  if (s.session_state === 'Completed' || (s.held_status && s.held_status !== 'Not Held')) return 'held';
  return 'upcoming';
}

export default function TeacherHome({ navigate, onMenu, user, onBadgesChange }: Props) {
  const [data, setData] = useState<TeacherTodayResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    scheduleApi
      .getTeacherToday()
      .then(res => {
        if (cancelled) return;
        setData(res);
        onBadgesChange?.(res.badges);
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
  }, [onBadgesChange]);

  const next = data?.next_upcoming ?? null;
  const isNextToday = next && data ? next.session_date === data.date : false;
  const minsLeft = isNextToday && next ? minutesUntil(next.scheduled_start) : null;
  const badges = data?.badges;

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
            <h2 className="text-white text-[22px] font-bold leading-tight">{user?.full_name ?? 'Teacher'}</h2>
            <p className="text-xs text-white/80 mt-0.5">
              {user?.employee_no ? `Employee No. ${user.employee_no}` : ''}
              {user?.department ? `${user.employee_no ? ' · ' : ''}${user.department}` : ''}
            </p>
          </div>
        }
      />

      <div className="dashboard-grid px-4 -mt-6 relative z-30 space-y-3">
        <div className="card" style={{ borderLeft: '4px solid #166534' }}>
          <h3 className="label !mb-1 !text-gray-600">Next class</h3>
          {loading ? (
            <div className="text-sm text-gray-500">Loading next class…</div>
          ) : next ? (
            <>
              <div className="stat">
                {isNextToday
                  ? fmtApiTime(next.scheduled_start)
                  : `${fmtIsoDateWithDay(next.session_date)} · ${fmtApiTime(next.scheduled_start)}`}
              </div>
              <div className="title-card mt-1">
                {next.course_code} · {next.course_name}
              </div>
              <div className="flex items-center gap-4 mt-2 text-sm text-gray-600 flex-wrap">
                <span className="flex items-center gap-1">
                  <Icon name="user" size={16} />
                  {next.section_code}
                </span>
                <span className="flex items-center gap-1">
                  <Icon name="pin" size={16} />
                  {next.venue_code}
                </span>
                {minsLeft !== null && minsLeft >= 0 && (
                  <span className="ml-auto text-xs font-semibold text-gray-600">{fmtInMins(minsLeft)}</span>
                )}
              </div>
            </>
          ) : (
            <div className="text-sm text-gray-500">No upcoming classes.</div>
          )}
        </div>

        {badges && (
          <div className="grid grid-cols-3 gap-2">
            <button onClick={() => navigate('disputes')} className="card !p-3 text-left active:opacity-80">
              <div className="text-xs font-semibold text-gray-500">Disputes</div>
              <div className="text-lg font-extrabold text-gray-900 mt-0.5">{badges.pending_disputes}</div>
            </button>
            <button onClick={() => navigate('mySwaps')} className="card !p-3 text-left active:opacity-80">
              <div className="text-xs font-semibold text-gray-500">Swaps</div>
              <div className="text-lg font-extrabold text-gray-900 mt-0.5">{badges.pending_swaps}</div>
            </button>
            <button onClick={() => navigate('alerts')} className="card !p-3 text-left active:opacity-80">
              <div className="text-xs font-semibold text-gray-500">Alerts</div>
              <div className="text-lg font-extrabold text-gray-900 mt-0.5">{badges.active_alerts}</div>
            </button>
          </div>
        )}

        {error && <div className="card border-red-200 bg-red-50 text-sm text-red-700">{error}</div>}

        <div className="card">
          <h3 className="title-card">Today&apos;s classes</h3>
          {loading ? (
            <p className="text-sm text-gray-500 text-center py-6">Loading today&apos;s classes…</p>
          ) : !data || data.today_sessions.length === 0 ? (
            <p className="text-sm text-gray-500 text-center py-6">No classes today.</p>
          ) : (
            <div className="mt-2 divide-y divide-gray-100">
              {data.today_sessions.map(s => {
                const chip = CHIP[sessionChipState(s)];
                return (
                  <div key={s.session_id} className="py-3 first:pt-1 last:pb-0">
                    <div className="flex items-start justify-between gap-2">
                      <span className="text-sm min-w-0">
                        <b className="font-semibold text-gray-900">{s.course_code}</b>{' '}
                        <span className="text-gray-600">{s.course_name}</span>
                      </span>
                      <span className={`tag flex-shrink-0 ${chip.c}`}>{chip.t}</span>
                    </div>
                    <div className="text-xs text-gray-500 mt-1">
                      {fmtTimeRange(s.scheduled_start, s.scheduled_end)} · {s.section_code} · {s.venue_code}
                    </div>
                    {s.schedule_remark && (
                      <div className="text-xs text-amber-700 font-semibold mt-1">{s.schedule_remark}</div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
