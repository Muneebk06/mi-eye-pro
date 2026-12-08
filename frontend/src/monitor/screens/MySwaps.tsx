import { useCallback, useEffect, useState } from 'react';
import {
  SwapItem,
  fmtIsoDate,
  fmtTimeRange,
  scheduleApi,
} from '@/lib/api';
import { Screen } from '../types';
import Header from '../components/Header';

interface Props {
  navigate: (s: Screen) => void;
  onSwapsChanged?: () => void;
}

const TAG = { pending: 'tag-amber', accepted: 'tag-green', declined: 'tag-red', applied: 'tag-green' } as const;
const LABEL = { pending: 'Pending', accepted: 'Accepted', declined: 'Declined', applied: 'Applied' } as const;

export default function MySwaps({ navigate, onSwapsChanged }: Props) {
  const [tab, setTab] = useState<'sent' | 'received'>('received');
  const [swaps, setSwaps] = useState<SwapItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const list = await scheduleApi.listSwaps();
      setSwaps(list.filter(w => w.change_type !== 'reschedule'));
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load swaps');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const handleRespond = async (changeId: number, decision: 'accepted' | 'declined') => {
    if (busyId !== null) return;
    setBusyId(changeId);
    setError(null);
    try {
      const updated = await scheduleApi.respondSwap(changeId, decision);
      setSwaps(prev => prev.map(w => (w.change_id === changeId ? updated : w)));
      onSwapsChanged?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to respond to swap');
    } finally {
      setBusyId(null);
    }
  };

  const sent = swaps.filter(w => w.direction === 'sent');
  const received = swaps.filter(w => w.direction === 'received');
  const list = tab === 'sent' ? sent : received;

  return (
    <div className="pb-6">
      <Header title="My Swaps" onBack={() => navigate('myClasses')} />
      <div className="px-4 pt-4 space-y-3">
        <div className="grid seg grid-cols-2">
          {([['sent', `Sent (${sent.length})`], ['received', `Received (${received.length})`]] as const).map(([k, l]) => (
            <button
              key={k}
              onClick={() => setTab(k)}
              className="seg-btn"
              style={{ background: tab === k ? '#166534' : 'transparent', color: tab === k ? '#fff' : '#64748B' }}
            >
              {l}
            </button>
          ))}
        </div>

        {error && <div className="card border-red-200 bg-red-50 text-sm text-red-700">{error}</div>}
        {loading && <div className="card text-sm text-gray-500 text-center">Loading swaps…</div>}

        {!loading && list.length === 0 && (
          <div className="card text-sm text-gray-500 text-center">
            {tab === 'sent' ? 'You have not sent any swap requests.' : 'No swap requests received.'}
          </div>
        )}

        {!loading &&
          list.map(w => {
            const otherName = tab === 'sent' ? w.target_teacher_name : w.requested_by_name;
            const mine = tab === 'sent' ? w.from_session : w.to_session;
            const theirs = tab === 'sent' ? w.to_session : w.from_session;
            const swapDate = mine?.session_date ?? w.target_date;
            const route =
              w.change_type === 'venue' && w.from_venue_code && w.target_venue_code
                ? tab === 'sent'
                  ? `${w.from_venue_code} → ${w.target_venue_code}`
                  : `${w.target_venue_code} → ${w.from_venue_code}`
                : '';

            return (
              <div key={w.change_id} className="card">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-sm font-bold text-gray-900">
                    {w.change_type === 'venue' ? 'Venue' : 'Time'} · {fmtIsoDate(swapDate)}
                  </span>
                  <span className={`tag ${TAG[w.status]}`}>{LABEL[w.status]}</span>
                </div>

                {route && <div className="text-sm font-semibold text-gray-900 mt-2">{route}</div>}

                {otherName && (
                  <div className="text-xs text-gray-500 mt-2">
                    {tab === 'sent' ? 'To' : 'From'} <b className="text-gray-900">{otherName}</b>
                  </div>
                )}

                <div className="text-xs text-gray-600 mt-1 space-y-0.5">
                  {mine && (
                    <div>
                      Your class: <b>{mine.course_code}</b> ({mine.section_code}) · {fmtIsoDate(mine.session_date)}{' '}
                      {fmtTimeRange(mine.scheduled_start, mine.scheduled_end)} · {mine.venue_code}
                    </div>
                  )}
                  {theirs && (
                    <div>
                      With: <b>{theirs.course_code}</b> ({theirs.section_code}) · {fmtIsoDate(theirs.session_date)}{' '}
                      {fmtTimeRange(theirs.scheduled_start, theirs.scheduled_end)} · {theirs.venue_code}
                    </div>
                  )}
                </div>

                {(w.status === 'accepted' || w.status === 'applied') && (
                  <div className="text-xs font-semibold mt-2" style={{ color: '#166534' }}>
                    Applied to {fmtIsoDate(swapDate)} only
                  </div>
                )}

                {w.status === 'pending' && tab === 'received' && (
                  <div className="grid grid-cols-2 gap-2 mt-3">
                    <button
                      type="button"
                      disabled={busyId === w.change_id}
                      className="btn btn-secondary !text-red-700 !border-red-200"
                      onClick={() => handleRespond(w.change_id, 'declined')}
                    >
                      Decline
                    </button>
                    <button
                      type="button"
                      disabled={busyId === w.change_id}
                      className="btn"
                      onClick={() => handleRespond(w.change_id, 'accepted')}
                    >
                      Accept
                    </button>
                  </div>
                )}
              </div>
            );
          })}
      </div>
    </div>
  );
}
