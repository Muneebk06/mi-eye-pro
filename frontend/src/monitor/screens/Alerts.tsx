import { useCallback, useEffect, useState } from 'react';
import {
  StudentAlertItem,
  fmtApiTime,
  fmtIsoDate,
  mediaUrl,
  reportsApi,
} from '@/lib/api';
import Header from '../components/Header';
import { Screen } from '../types';

interface Props {
  navigate: (screen: Screen) => void;
  onResolved?: () => void;
}

type Category = 'mobile' | 'bunk';

export default function Alerts({ navigate, onResolved }: Props) {
  const [category, setCategory] = useState<Category>('mobile');
  const [alerts, setAlerts] = useState<StudentAlertItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [resolvingId, setResolvingId] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await reportsApi.getAlerts();
      setAlerts(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load alerts');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const handleResolve = async (alertId: number) => {
    if (resolvingId !== null) return;
    setResolvingId(alertId);
    setError(null);
    try {
      await reportsApi.resolveAlert(alertId);
      setAlerts(prev => prev.map(a => (a.alert_id === alertId ? { ...a, is_resolved: true } : a)));
      onResolved?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to resolve alert');
    } finally {
      setResolvingId(null);
    }
  };

  const mobileCount = alerts.filter(a => a.event_type === 'mobile' && !a.is_resolved).length;
  const bunkCount = alerts.filter(a => a.event_type === 'bunk' && !a.is_resolved).length;
  const list = alerts.filter(a => a.event_type === category);

  return (
    <div className="pb-6">
      <Header title="Alerts" onBack={() => navigate('dashboard')} />
      <div className="px-4 pt-4 space-y-3">
        <div className="seg grid grid-cols-2">
          <button
            onClick={() => setCategory('mobile')}
            className={`seg-btn ${category === 'mobile' ? 'bg-primary text-white' : 'text-gray-500'}`}
          >
            Mobile Users{mobileCount > 0 ? ` (${mobileCount})` : ''}
          </button>
          <button
            onClick={() => setCategory('bunk')}
            className={`seg-btn ${category === 'bunk' ? 'bg-primary text-white' : 'text-gray-500'}`}
          >
            Bunk Students{bunkCount > 0 ? ` (${bunkCount})` : ''}
          </button>
        </div>

        {error && <div className="card border-red-200 bg-red-50 text-sm text-red-700">{error}</div>}
        {loading && <div className="card text-sm text-gray-500 text-center">Loading alerts…</div>}

        {!loading && list.length === 0 && (
          <div className="card text-sm text-gray-500 text-center">
            No {category === 'mobile' ? 'mobile usage' : 'bunk'} alerts.
          </div>
        )}

        {!loading &&
          list.map(a => {
            const snapUrl = a.snapshot_url ? mediaUrl(a.snapshot_url) : null;
            return (
              <div key={a.alert_id} className="card space-y-2">
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="text-sm font-bold text-gray-900">{a.student_name ?? 'Unknown student'}</div>
                    {a.arid_no && <div className="text-xs text-gray-500">Arid No. {a.arid_no}</div>}
                  </div>
                  <span className={`tag flex-shrink-0 ${a.is_resolved ? 'tag-green' : 'tag-red'}`}>
                    {a.is_resolved ? 'Resolved' : 'Active'}
                  </span>
                </div>

                <div className="text-xs text-gray-600">
                  {[a.course_code, a.section_code].filter(Boolean).join(' · ') || 'Campus alert'}
                </div>
                <div className="text-xs text-gray-500">
                  {[
                    a.session_date ? fmtIsoDate(a.session_date) : fmtIsoDate(a.detected_at),
                    a.scheduled_start ? fmtApiTime(a.scheduled_start) : null,
                    a.venue_code,
                  ]
                    .filter(Boolean)
                    .join(' · ')}
                </div>

                {a.details && <p className="text-xs text-gray-700">{a.details}</p>}

                {snapUrl && (
                  <img
                    src={snapUrl}
                    alt={`${a.event_type} snapshot`}
                    className="rounded-xl border border-gray-200 max-h-48 w-full object-cover"
                  />
                )}

                {!a.is_resolved && (
                  <button
                    type="button"
                    disabled={resolvingId === a.alert_id}
                    onClick={() => handleResolve(a.alert_id)}
                    className="btn btn-secondary !min-h-10 mt-1"
                  >
                    {resolvingId === a.alert_id ? 'Resolving…' : 'Mark Resolved'}
                  </button>
                )}
              </div>
            );
          })}
      </div>
    </div>
  );
}
