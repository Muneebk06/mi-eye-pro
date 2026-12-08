import { useEffect, useMemo, useState } from 'react';
import {
  ScheduleSessionItem,
  fmtIsoDate,
  fmtTimeRange,
  scheduleApi,
} from '@/lib/api';
import { Screen } from '../types';
import Header from '../components/Header';
import { Icon, IconName } from '../components/Icons';

interface Props {
  navigate: (s: Screen) => void;
  onSwap: (session: ScheduleSessionItem) => void;
  onReschedule: (session: ScheduleSessionItem) => void;
  onMenu: () => void;
}

type Mode = 'reschedule' | 'preschedule';
const WEEK_DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri'] as const;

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

function isoWeekday(iso: string): number {
  const g = parseIso(iso).getDay();
  return g === 0 ? 7 : g;
}

function startWeekday(): string {
  const today = localIso(new Date());
  const dow = isoWeekday(today);
  return dow <= 5 ? today : addDaysIso(today, 8 - dow);
}

function mondayOf(iso: string): string {
  return addDaysIso(iso, -(isoWeekday(iso) - 1));
}

const SelectDot = ({ selected }: { selected: boolean }) => (
  <span
    className={`w-5 h-5 rounded-full border-2 flex items-center justify-center flex-shrink-0 ${
      selected ? 'border-primary' : 'border-gray-300'
    }`}
  >
    {selected && <span className="w-2.5 h-2.5 rounded-full bg-primary" />}
  </span>
);

const ModeCard = ({
  active,
  icon,
  title,
  subtitle,
  onClick,
}: {
  active: boolean;
  icon: IconName;
  title: string;
  subtitle: string;
  onClick: () => void;
}) => (
  <button
    onClick={onClick}
    role="radio"
    aria-checked={active}
    className={`card w-full text-left flex items-center gap-3 active:opacity-80 ${active ? 'border-green-600 bg-green-50' : ''}`}
  >
    <span className="menu-icon">
      <Icon name={icon} size={20} />
    </span>
    <span className="min-w-0">
      <span className="block text-sm font-bold text-gray-900">{title}</span>
      <span className="block text-xs text-gray-500 mt-0.5">{subtitle}</span>
    </span>
  </button>
);

export default function MyClasses({ navigate, onSwap, onReschedule, onMenu }: Props) {
  const todayIso = useMemo(() => localIso(new Date()), []);
  const [mode, setMode] = useState<Mode>('reschedule');
  const [date, setDate] = useState(startWeekday);
  const [selected, setSelected] = useState<ScheduleSessionItem | null>(null);
  const [sessions, setSessions] = useState<ScheduleSessionItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    scheduleApi
      .getSessions()
      .then(list => {
        if (cancelled) return;
        setSessions(list);
        // Auto-select the first upcoming date with a swappable session if today has none
        const upcomingPhysical = list.filter(
          s => !s.is_online && (s.session_state === 'Scheduled' || s.session_state === 'Rescheduled') && s.session_date >= todayIso,
        );
        if (upcomingPhysical.length > 0 && !upcomingPhysical.some(s => s.session_date === date)) {
          setDate(upcomingPhysical[0].session_date);
        }
      })
      .catch(err => {
        if (!cancelled) setError(err instanceof Error ? err.message : 'Failed to load sessions');
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [todayIso]);

  const week = useMemo(() => WEEK_DAYS.map((_, i) => addDaysIso(mondayOf(date), i)), [date]);

  const missed = useMemo(
    () =>
      sessions
        .filter(s => s.held_status === 'Not Held' && s.session_state !== 'Rescheduled' && s.session_state !== 'Cancelled')
        .sort((a, b) => b.session_date.localeCompare(a.session_date)),
    [sessions],
  );

  const upcomingOnDate = useMemo(
    () =>
      sessions.filter(
        s =>
          s.session_date === date &&
          !s.is_online &&
          (s.session_state === 'Scheduled' || s.session_state === 'Rescheduled'),
      ),
    [sessions, date],
  );

  const datesWithUpcoming = useMemo(
    () =>
      new Set(
        sessions
          .filter(s => !s.is_online && (s.session_state === 'Scheduled' || s.session_state === 'Rescheduled'))
          .map(s => s.session_date),
      ),
    [sessions],
  );

  const visible = mode === 'reschedule' ? missed : upcomingOnDate;

  const changeMode = (next: Mode) => {
    setMode(next);
    setSelected(null);
  };
  const changeDate = (next: string) => {
    setDate(next);
    setSelected(null);
  };
  const shift = (n: number) => changeDate(addDaysIso(date, n * 7));
  const proceed = () => {
    if (!selected) return;
    if (mode === 'reschedule') onReschedule(selected);
    else onSwap(selected);
  };

  return (
    <div className="pb-28">
      <Header title="Schedule a class" onMenu={onMenu} onNotifications={() => navigate('notifications')} />
      <div className="px-4 pt-4 space-y-4">
        <div className="space-y-2" role="radiogroup" aria-label="Schedule action">
          <ModeCard
            active={mode === 'reschedule'}
            icon="clock"
            title="Reschedule missed class"
            subtitle="Choose a class that was not held"
            onClick={() => changeMode('reschedule')}
          />
          <ModeCard
            active={mode === 'preschedule'}
            icon="timetable"
            title="Swap / Pre-schedule a class"
            subtitle="Choose an upcoming class for venue or time swap"
            onClick={() => changeMode('preschedule')}
          />
        </div>

        {mode === 'preschedule' && (
          <>
            <div className="flex items-center justify-between">
              <button
                onClick={() => shift(-1)}
                aria-label="Previous week"
                className="w-11 h-11 -ml-3 flex items-center justify-center text-gray-600 active:opacity-60"
              >
                <Icon name="back" size={20} />
              </button>
              <span className="text-xs font-semibold text-gray-600">
                {fmtIsoDate(week[0])} – {fmtIsoDate(week[4])}
              </span>
              <button
                onClick={() => shift(1)}
                aria-label="Next week"
                className="w-11 h-11 -mr-3 flex items-center justify-center text-gray-600 active:opacity-60"
              >
                <Icon name="chevron" size={20} />
              </button>
            </div>
            <div className="seg grid grid-cols-5">
              {week.map((day, idx) => {
                const hasClass = datesWithUpcoming.has(day);
                return (
                  <button
                    key={day}
                    onClick={() => changeDate(day)}
                    className="seg-btn !min-h-12 !text-xs leading-tight"
                    style={{
                      background: date === day ? '#166534' : 'transparent',
                      color: date === day ? '#fff' : '#64748B',
                    }}
                  >
                    {day === todayIso ? 'Today' : WEEK_DAYS[idx]}
                    <br />
                    {Number(day.slice(8))}
                    {hasClass ? ' •' : ''}
                  </button>
                );
              })}
            </div>
            <div>
              <label className="label" htmlFor="schedule-date">
                Go to date
              </label>
              <input
                id="schedule-date"
                type="date"
                className="field"
                value={date}
                onChange={event => changeDate(event.target.value)}
              />
            </div>
          </>
        )}

        {error && <div className="card border-red-200 bg-red-50 text-sm text-red-700">{error}</div>}

        <div className="space-y-2" role="radiogroup" aria-label={mode === 'reschedule' ? 'Missed classes' : 'Upcoming classes'}>
          <h3 className="text-xs font-bold text-gray-500 uppercase tracking-wide">
            {mode === 'reschedule' ? 'Missed classes' : 'Upcoming classes'}
          </h3>
          {loading && <div className="card text-sm text-gray-500 text-center">Loading classes…</div>}
          {!loading && visible.length === 0 && (
            <div className="card text-sm text-gray-500 text-center">
              {mode === 'reschedule' ? 'No missed classes to reschedule.' : 'No upcoming classes on this day.'}
            </div>
          )}
          {!loading &&
            visible.map(lecture => {
              const active = selected?.session_id === lecture.session_id;
              return (
                <button
                  key={lecture.session_id}
                  onClick={() => setSelected(lecture)}
                  role="radio"
                  aria-checked={active}
                  className={`card w-full text-left flex gap-3 active:opacity-80 ${active ? 'border-green-600 bg-green-50' : ''}`}
                >
                  <SelectDot selected={active} />
                  <span className="min-w-0 flex-1">
                    <span className="flex items-start justify-between gap-2">
                      <span className="text-sm font-bold text-gray-900">
                        {lecture.course_code} · {lecture.course_name}
                      </span>
                      <span className={`tag flex-shrink-0 ${mode === 'reschedule' ? 'tag-red' : 'tag-blue'}`}>
                        {mode === 'reschedule' ? 'Not Held' : lecture.session_state}
                      </span>
                    </span>
                    <span className="block text-xs text-gray-600 mt-2">
                      {fmtIsoDate(lecture.session_date)} · {fmtTimeRange(lecture.scheduled_start, lecture.scheduled_end)}
                    </span>
                    <span className="block text-xs text-gray-500 mt-1">
                      {lecture.section_code} · {lecture.venue_code}
                    </span>
                  </span>
                </button>
              );
            })}
        </div>
      </div>

      <div
        className="class-action fixed left-1/2 -translate-x-1/2 z-30 w-full max-w-[430px] px-4 py-3 bg-surface/95 border-t border-gray-200"
        style={{ bottom: 'calc(4rem + env(safe-area-inset-bottom))' }}
      >
        <button className="btn" disabled={!selected} onClick={proceed}>
          {mode === 'reschedule' ? 'Reschedule' : 'Request Swap'}
        </button>
      </div>
    </div>
  );
}
