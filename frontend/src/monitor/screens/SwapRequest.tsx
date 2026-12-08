import { useEffect, useState } from 'react';
import {
  ScheduleSessionItem,
  fmtIsoDate,
  fmtTimeRange,
  scheduleApi,
} from '@/lib/api';
import { Screen } from '../types';
import Header from '../components/Header';

interface Props {
  navigate: (s: Screen) => void;
  target: ScheduleSessionItem | null;
  onSwapCreated?: () => void;
}

const Radio = ({ on, children, onClick }: { on: boolean; children: React.ReactNode; onClick: () => void }) => (
  <button
    type="button"
    onClick={onClick}
    role="radio"
    aria-checked={on}
    className="w-full text-left rounded-xl p-4 flex items-start gap-3 min-h-14 active:opacity-80"
    style={{ border: `2px solid ${on ? '#166534' : '#E2E8F0'}`, background: on ? '#F0FDF4' : '#fff' }}
  >
    <span
      className="mt-0.5 w-5 h-5 rounded-full flex-shrink-0 flex items-center justify-center"
      style={{ border: `2px solid ${on ? '#166534' : '#CBD5E1'}` }}
    >
      {on && <span className="w-2.5 h-2.5 rounded-full" style={{ background: '#166534' }} />}
    </span>
    <span className="min-w-0 flex-1">{children}</span>
  </button>
);

export default function SwapRequest({ navigate, target, onSwapCreated }: Props) {
  const [kind, setKind] = useState<'venue' | 'time'>('venue');
  const [options, setOptions] = useState<ScheduleSessionItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [pickId, setPickId] = useState<number | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [sentTo, setSentTo] = useState<ScheduleSessionItem | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!target) return;
    let cancelled = false;
    setLoading(true);
    setError(null);
    setPickId(null);
    scheduleApi
      .getSwapCandidates(target.session_id, kind)
      .then(list => {
        if (!cancelled) setOptions(list);
      })
      .catch(err => {
        if (!cancelled) {
          setOptions([]);
          setError(err instanceof Error ? err.message : 'Failed to load eligible lectures');
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [target, kind]);

  if (!target) {
    return (
      <div className="pb-6">
        <Header title="Request Swap" onBack={() => navigate('myClasses')} />
        <div className="px-4 pt-4 space-y-3">
          <div className="card text-sm text-gray-500 text-center">Select an upcoming class first to request a swap.</div>
          <button className="btn" onClick={() => navigate('myClasses')}>
            Back to Schedule
          </button>
        </div>
      </div>
    );
  }

  const chosen = options.find(o => o.session_id === pickId) ?? null;

  const doSend = async () => {
    if (!chosen || submitting) return;
    setSubmitting(true);
    setError(null);
    try {
      await scheduleApi.createSwap({
        change_type: kind,
        from_session_id: target.session_id,
        to_session_id: chosen.session_id,
      });
      setSentTo(chosen);
      onSwapCreated?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to send swap request');
    } finally {
      setSubmitting(false);
    }
  };

  if (sentTo) {
    return (
      <div className="pb-6">
        <Header title="Request Swap" onBack={() => navigate('myClasses')} />
        <div className="px-4 pt-4 space-y-4">
          <div className="rounded-xl bg-green-50 border border-green-200 text-green-700 p-4 space-y-1">
            <div className="text-sm font-bold">Request sent to {sentTo.teacher_name}</div>
            <div className="text-xs">
              {kind === 'venue' ? 'Venue' : 'Time'} swap · {fmtIsoDate(target.session_date)}
            </div>
          </div>
          <button className="btn" onClick={() => navigate('mySwaps')}>
            Open My Swaps
          </button>
          <button className="btn btn-secondary" onClick={() => navigate('myClasses')}>
            Back to Schedule
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="pb-8">
      <Header title="Request Swap" onBack={() => navigate('myClasses')} />
      <div className="px-4 pt-4 space-y-4">
        <div className="card" style={{ background: '#F0FDF4', borderColor: '#BBF7D0' }}>
          <span className="label !mb-1">Your future lecture</span>
          <div className="text-sm font-bold text-gray-900">
            {target.course_code} · {target.course_name}
          </div>
          <div className="text-xs text-gray-600 mt-1">
            {fmtIsoDate(target.session_date)} · {fmtTimeRange(target.scheduled_start, target.scheduled_end)}
          </div>
          <div className="text-xs text-gray-600 mt-1">
            {target.section_code} · {target.venue_code} · {target.teacher_name}
          </div>
        </div>

        <div className="space-y-2" role="radiogroup" aria-label="Swap type">
          <span className="label !mb-0">1. Swap type</span>
          <Radio on={kind === 'venue'} onClick={() => setKind('venue')}>
            <div className="text-sm font-bold text-gray-900">Venue swap</div>
            <div className="text-xs text-gray-500 mt-1">
              Exchange rooms with another teacher scheduled at the same date &amp; time.
            </div>
          </Radio>
          <Radio on={kind === 'time'} onClick={() => setKind('time')}>
            <div className="text-sm font-bold text-gray-900">Time swap (pre-schedule)</div>
            <div className="text-xs text-gray-500 mt-1">
              Exchange time slots with a conflict-free upcoming lecture from another teacher.
            </div>
          </Radio>
        </div>

        {error && <div className="card border-red-200 bg-red-50 text-sm text-red-700">{error}</div>}

        <div className="space-y-2" role="radiogroup" aria-label="Compatible classes">
          <span className="label !mb-0">2. Eligible lectures</span>
          {loading && <div className="card text-sm text-gray-500 text-center">Finding eligible lectures…</div>}
          {!loading && options.length === 0 && (
            <div className="card text-sm text-gray-500 text-center">
              No eligible lectures are available for a {kind} swap.
            </div>
          )}
          {!loading &&
            options.map(o => (
              <Radio key={o.session_id} on={pickId === o.session_id} onClick={() => setPickId(o.session_id)}>
                <div className="flex items-start justify-between gap-2">
                  <div className="text-sm font-bold text-gray-900">{o.teacher_name}</div>
                  <span className="tag tag-green">Available</span>
                </div>
                <div className="text-xs text-gray-600 mt-1">
                  {o.short_name} ({o.course_code}) · {o.section_code}
                </div>
                <div className="text-xs text-gray-500 mt-0.5">
                  {fmtIsoDate(o.session_date)} · {fmtTimeRange(o.scheduled_start, o.scheduled_end)} · {o.venue_code}
                </div>
              </Radio>
            ))}
        </div>

        {chosen && (
          <div className="card">
            <span className="label !mb-2">Confirm both lectures</span>
            <div className="text-sm font-bold text-gray-900">
              {target.teacher_name} · {target.short_name} ({target.section_code})
            </div>
            <div className="text-xs text-gray-500">
              {fmtIsoDate(target.session_date)} · {fmtTimeRange(target.scheduled_start, target.scheduled_end)} · {target.venue_code}
            </div>
            <div className="border-t border-gray-200 my-3" />
            <div className="text-sm font-bold text-gray-900">
              {chosen.teacher_name} · {chosen.short_name} ({chosen.section_code})
            </div>
            <div className="text-xs text-gray-500">
              {fmtIsoDate(chosen.session_date)} · {fmtTimeRange(chosen.scheduled_start, chosen.scheduled_end)} · {chosen.venue_code}
            </div>
          </div>
        )}

        <button className="btn" disabled={!chosen || submitting} onClick={doSend}>
          {submitting ? 'Sending request…' : `Send request${chosen ? ` to ${chosen.teacher_name}` : ''}`}
        </button>
      </div>
    </div>
  );
}
