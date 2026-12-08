import { useEffect, useMemo, useState } from 'react';
import {
  ScheduleSessionItem,
  fmtApiTime,
  fmtIsoDate,
  fmtTimeRange,
  scheduleApi,
} from '@/lib/api';
import Header from '../components/Header';
import { Screen } from '../types';

interface Props {
  navigate: (screen: Screen) => void;
  target: ScheduleSessionItem | null;
}

interface TimeSlotDef {
  start: string;
  end: string;
}

interface FreeSlotGroup {
  start: string;
  end: string;
  venues: { venue_id: number; venue_code: string; venue_type: string }[];
}

const STANDARD_SLOTS: TimeSlotDef[] = [
  { start: '08:30:00', end: '09:30:00' },
  { start: '09:30:00', end: '10:30:00' },
  { start: '10:30:00', end: '11:30:00' },
  { start: '11:30:00', end: '12:30:00' },
  { start: '12:30:00', end: '13:30:00' },
  { start: '14:00:00', end: '15:00:00' },
  { start: '15:00:00', end: '16:00:00' },
];

function localIso(d: Date): string {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, '0');
  const day = String(d.getDate()).padStart(2, '0');
  return `${y}-${m}-${day}`;
}

function nextWeekdays(count: number): string[] {
  const res: string[] = [];
  const d = new Date();
  for (let i = 1; res.length < count; i++) {
    const next = new Date(d.getFullYear(), d.getMonth(), d.getDate() + i);
    const dow = next.getDay();
    if (dow !== 0 && dow !== 6) res.push(localIso(next));
  }
  return res;
}

export default function Reschedule({ navigate, target }: Props) {
  const dates = useMemo(() => nextWeekdays(10), []);
  const [date, setDate] = useState(dates[0]);
  const [slotGroups, setSlotGroups] = useState<FreeSlotGroup[]>([]);
  const [loading, setLoading] = useState(false);
  const [choice, setChoice] = useState<{ start: string; end: string; venue_id: number; venue_code: string } | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [done, setDone] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!target) return;
    let cancelled = false;
    setLoading(true);
    setError(null);
    setChoice(null);

    Promise.all(
      STANDARD_SLOTS.map(async sl => {
        const venues = await scheduleApi.getFreeSlots(date, sl.start, sl.end);
        return { start: sl.start, end: sl.end, venues };
      }),
    )
      .then(groups => {
        if (!cancelled) setSlotGroups(groups.filter(g => g.venues.length > 0));
      })
      .catch(err => {
        if (!cancelled) {
          setSlotGroups([]);
          setError(err instanceof Error ? err.message : 'Failed to load free rooms');
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [target, date]);

  const submit = async () => {
    if (!target || !choice || submitting) return;
    setSubmitting(true);
    setError(null);
    try {
      await scheduleApi.reschedule({
        session_id: target.session_id,
        target_date: date,
        target_start: choice.start,
        target_end: choice.end,
        target_venue_id: choice.venue_id,
      });
      setDone(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not reschedule lecture');
    } finally {
      setSubmitting(false);
    }
  };

  if (done) {
    return (
      <div className="pb-6">
        <Header title="Re-schedule" onBack={() => navigate('myClasses')} />
        <div className="px-4 pt-4 space-y-4">
          <div className="card bg-green-50 border-green-200">
            <div className="text-sm font-bold text-green-700">Lecture rescheduled</div>
            <div className="text-xs text-green-700 mt-1">
              {fmtIsoDate(date)} · {choice && fmtApiTime(choice.start)} · {choice?.venue_code}
            </div>
            <div className="text-xs text-green-700 mt-1">Students and Director have been notified.</div>
          </div>
          <button className="btn" onClick={() => navigate('myClasses')}>
            Back to Schedule
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="pb-6">
      <Header title="Re-schedule" onBack={() => navigate('myClasses')} />
      <div className="px-4 pt-4 space-y-4">
        {!target ? (
          <div className="card text-sm text-gray-500 text-center">
            Select a missed lecture from Schedule a class to re-schedule it.
          </div>
        ) : (
          <>
            <div>
              <span className="label">Selected missed lecture</span>
              <div className="card border-red-200 bg-red-50">
                <span className="tag tag-red">Not Held</span>
                <div className="text-sm font-bold text-gray-900 mt-2">
                  {target.course_code} · {target.course_name}
                </div>
                <div className="text-xs text-gray-600 mt-1">
                  {target.section_code} · {fmtIsoDate(target.session_date)}
                </div>
                <div className="text-xs text-gray-600 mt-1">
                  {fmtTimeRange(target.scheduled_start, target.scheduled_end)} · {target.venue_code}
                </div>
              </div>
            </div>

            <div>
              <label className="label" htmlFor="reschedule-date">
                New date
              </label>
              <select
                id="reschedule-date"
                className="field"
                value={date}
                onChange={event => {
                  setDate(event.target.value);
                  setChoice(null);
                }}
              >
                {dates.map(item => (
                  <option key={item} value={item}>
                    {fmtIsoDate(item, true)}
                  </option>
                ))}
              </select>
            </div>

            {error && <div className="card border-red-200 bg-red-50 text-sm text-red-700">{error}</div>}

            <div className="space-y-2">
              {loading && <div className="card text-sm text-gray-500 text-center">Checking free physical rooms…</div>}
              {!loading && slotGroups.length === 0 && (
                <div className="card text-sm text-gray-500 text-center">No free slots on this date.</div>
              )}
              {!loading &&
                slotGroups.map(slot => (
                  <div key={slot.start} className="card">
                    <div className="text-sm font-bold text-gray-900">{fmtTimeRange(slot.start, slot.end)}</div>
                    <div className="flex flex-wrap gap-2 mt-3">
                      {slot.venues.map(venue => {
                        const active = choice?.start === slot.start && choice.venue_id === venue.venue_id;
                        return (
                          <button
                            key={venue.venue_id}
                            type="button"
                            onClick={() =>
                              setChoice({
                                start: slot.start,
                                end: slot.end,
                                venue_id: venue.venue_id,
                                venue_code: venue.venue_code,
                              })
                            }
                            className={`min-h-10 px-3 rounded-lg border text-xs font-semibold ${
                              active ? 'bg-primary border-primary text-white' : 'bg-white border-gray-200 text-gray-600'
                            }`}
                          >
                            {venue.venue_code}
                          </button>
                        );
                      })}
                    </div>
                  </div>
                ))}
            </div>

            <button className="btn" disabled={!choice || submitting} onClick={submit}>
              {submitting ? 'Rescheduling…' : 'Confirm Re-schedule'}
            </button>
          </>
        )}
      </div>
    </div>
  );
}
