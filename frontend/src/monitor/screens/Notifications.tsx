import { useCallback, useEffect, useState } from 'react';
import {
  NotificationItem,
  SwapItem,
  fmtRelativeTime,
  notificationsApi,
  scheduleApi,
} from '@/lib/api';
import { Role, Screen } from '../types';
import Header from '../components/Header';

interface Props {
  navigate: (s: Screen) => void;
  role: Role;
  onOpenRemark: (sessionId: number) => void;
  onUnreadChange?: (count: number) => void;
}

type NoticeFilter = 'all' | 'remark' | 'swap' | 'change' | 'timetable' | 'shortage' | 'dispute' | 'report';

const NOTICE_LABEL: Record<string, string> = {
  report: 'Report',
  shortage: 'Shortage',
  timetable: 'Timetable',
  dispute: 'Dispute',
  swap: 'Swap',
  change: 'Change',
  remark: 'Remark',
};

const STYLE: Record<string, { bg: string; color: string }> = {
  report: { bg: '#DCFCE7', color: '#166534' },
  shortage: { bg: '#FEF3C7', color: '#92400E' },
  timetable: { bg: '#DBEAFE', color: '#1D4ED8' },
  dispute: { bg: '#F1F5F9', color: '#475569' },
  swap: { bg: '#FEF3C7', color: '#92400E' },
  change: { bg: '#DBEAFE', color: '#1D4ED8' },
  remark: { bg: '#DCFCE7', color: '#166534' },
};

const FILTERS: NoticeFilter[] = ['all', 'remark', 'swap', 'change', 'timetable', 'shortage', 'dispute', 'report'];

export default function Notifications({ navigate, role, onOpenRemark, onUnreadChange }: Props) {
  const [filter, setFilter] = useState<NoticeFilter>('all');
  const [items, setItems] = useState<NotificationItem[]>([]);
  const [unreadCount, setUnreadCount] = useState(0);
  const [swaps, setSwaps] = useState<Record<number, SwapItem>>({});
  const [loading, setLoading] = useState(true);
  const [busySwapId, setBusySwapId] = useState<number | null>(null);
  const [markingAll, setMarkingAll] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const [feed, swapList] = await Promise.all([
        notificationsApi.list(),
        role === 'teacher' ? scheduleApi.listSwaps().catch(() => []) : Promise.resolve([]),
      ]);
      setItems(feed.items);
      setUnreadCount(feed.unread_count);
      onUnreadChange?.(feed.unread_count);
      const map: Record<number, SwapItem> = {};
      swapList.forEach(s => {
        map[s.change_id] = s;
      });
      setSwaps(map);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load notifications');
    } finally {
      setLoading(false);
    }
  }, [role, onUnreadChange]);

  useEffect(() => {
    load();
  }, [load]);

  const handleMarkRead = async (n: NotificationItem) => {
    if (!n.is_read) {
      try {
        await notificationsApi.markRead(n.notification_id);
        setItems(prev => prev.map(x => (x.notification_id === n.notification_id ? { ...x, is_read: true } : x)));
        const next = Math.max(0, unreadCount - 1);
        setUnreadCount(next);
        onUnreadChange?.(next);
      } catch {
        // non-blocking
      }
    }
    if (n.notice_type === 'remark' && n.ref_id) {
      onOpenRemark(n.ref_id);
    }
  };

  const handleMarkAllRead = async () => {
    if (unreadCount === 0 || markingAll) return;
    setMarkingAll(true);
    try {
      await notificationsApi.markAllRead();
      setItems(prev => prev.map(x => ({ ...x, is_read: true })));
      setUnreadCount(0);
      onUnreadChange?.(0);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not mark notifications as read');
    } finally {
      setMarkingAll(false);
    }
  };

  const handleSwapRespond = async (n: NotificationItem, decision: 'accepted' | 'declined') => {
    if (!n.ref_id) return;
    setBusySwapId(n.ref_id);
    setError(null);
    try {
      const updated = await scheduleApi.respondSwap(n.ref_id, decision);
      setSwaps(prev => ({ ...prev, [updated.change_id]: updated }));
      if (!n.is_read) {
        await notificationsApi.markRead(n.notification_id).catch(() => {});
        setItems(prev => prev.map(x => (x.notification_id === n.notification_id ? { ...x, is_read: true } : x)));
        const next = Math.max(0, unreadCount - 1);
        setUnreadCount(next);
        onUnreadChange?.(next);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to update swap request');
    } finally {
      setBusySwapId(null);
    }
  };

  const feed = items.filter(n => filter === 'all' || n.notice_type.toLowerCase() === filter);

  return (
    <div className="pb-6">
      <Header
        title="Notifications"
        onBack={() => navigate('dashboard')}
        rightAction={
          unreadCount > 0 ? (
            <button
              type="button"
              onClick={handleMarkAllRead}
              disabled={markingAll}
              className="text-xs font-semibold text-white/95 bg-white/15 px-3 py-1.5 rounded-full active:opacity-70 disabled:opacity-50"
            >
              {markingAll ? 'Marking…' : 'Mark all read'}
            </button>
          ) : undefined
        }
      />
      <div className="px-4 pt-4 space-y-3">
        <div className="flex gap-2 overflow-x-auto -mx-4 px-4">
          {FILTERS.map(f => (
            <button
              key={f}
              onClick={() => setFilter(f)}
              className="flex-shrink-0 min-h-11 px-4 rounded-full text-xs font-bold"
              style={{
                background: filter === f ? '#166534' : '#fff',
                color: filter === f ? '#fff' : '#64748B',
                border: '1px solid #E2E8F0',
              }}
            >
              {f === 'all' ? 'All' : NOTICE_LABEL[f] ?? f}
            </button>
          ))}
        </div>

        {error && <div className="card border-red-200 bg-red-50 text-sm text-red-700">{error}</div>}
        {loading && <div className="card text-sm text-gray-500 text-center">Loading notifications…</div>}
        {!loading && feed.length === 0 && <div className="card text-sm text-gray-500 text-center">No notifications.</div>}

        {!loading &&
          feed.map(n => {
            const nType = n.notice_type.toLowerCase();
            const badgeStyle = STYLE[nType] ?? { bg: '#F1F5F9', color: '#475569' };
            const swap = nType === 'swap' && n.ref_id ? swaps[n.ref_id] : undefined;
            const canRespondSwap =
              role === 'teacher' &&
              nType === 'swap' &&
              n.title.toLowerCase().includes('swap request') &&
              swap &&
              swap.direction === 'received';

            return (
              <div
                key={n.notification_id}
                role="button"
                tabIndex={0}
                onClick={() => handleMarkRead(n)}
                onKeyDown={e => {
                  if (e.key === 'Enter' || e.key === ' ') {
                    e.preventDefault();
                    handleMarkRead(n);
                  }
                }}
                className={`card cursor-pointer transition-colors ${!n.is_read ? 'border-green-200 bg-green-50/30' : ''}`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="flex items-center gap-2">
                    <span className="tag" style={badgeStyle}>
                      {NOTICE_LABEL[nType] ?? n.notice_type}
                    </span>
                    {!n.is_read && <span className="w-2 h-2 rounded-full bg-red-500" aria-label="Unread" />}
                  </span>
                  <span className="text-xs text-gray-500">{fmtRelativeTime(n.created_at)}</span>
                </div>
                <div className="text-sm font-bold text-gray-900 mt-2">{n.title}</div>
                <p className="text-sm text-gray-600 mt-1">{n.body}</p>

                {nType === 'remark' && n.ref_id && (
                  <div className="text-xs font-semibold text-green-700 mt-2">Tap to view Director remark →</div>
                )}

                {canRespondSwap && swap && (
                  <div onClick={e => e.stopPropagation()}>
                    {swap.status === 'pending' ? (
                      <div className="grid grid-cols-2 gap-2 mt-3">
                        <button
                          type="button"
                          disabled={busySwapId === swap.change_id}
                          className="btn btn-secondary !text-red-700 !border-red-200"
                          onClick={() => handleSwapRespond(n, 'declined')}
                        >
                          Decline
                        </button>
                        <button
                          type="button"
                          disabled={busySwapId === swap.change_id}
                          className="btn"
                          onClick={() => handleSwapRespond(n, 'accepted')}
                        >
                          Accept
                        </button>
                      </div>
                    ) : (
                      <span className={`tag mt-3 ${swap.status === 'accepted' ? 'tag-green' : 'tag-red'}`}>
                        {swap.status === 'accepted' ? 'Accepted' : 'Declined'}
                      </span>
                    )}
                  </div>
                )}
              </div>
            );
          })}
      </div>
    </div>
  );
}
