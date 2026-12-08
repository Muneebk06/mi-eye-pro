import { useEffect, useState } from 'react';
import {
  AdminOverview,
  ApiUser,
  adminApi,
  attendanceApi,
  reportsApi,
} from '@/lib/api';
import { Screen } from '../types';
import Header from '../components/Header';

function greeting(): string {
  const h = new Date().getHours();
  return h < 12 ? 'Good morning,' : h < 17 ? 'Good afternoon,' : 'Good evening,';
}

export default function AdminDashboard({
  navigate,
  onMenu,
  user,
}: {
  navigate: (s: Screen) => void;
  onMenu?: () => void;
  user?: ApiUser | null;
}) {
  const [overview, setOverview] = useState<AdminOverview | null>(null);
  const [shortageCount, setShortageCount] = useState<number | null>(null);
  const [activityCount, setActivityCount] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    Promise.all([
      adminApi.getOverview(),
      attendanceApi.getShortage().catch(() => []),
      reportsApi.getActivity().catch(() => []),
    ])
      .then(([ov, shortage, activity]) => {
        if (cancelled) return;
        setOverview(ov);
        setShortageCount(shortage.length);
        setActivityCount(activity.length);
      })
      .catch(err => {
        if (!cancelled) setError(err instanceof Error ? err.message : 'Failed to load dashboard overview');
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const links: [string, string, Screen][] = [
    [
      'Reports',
      activityCount !== null ? `${activityCount} classes with activity analysis` : 'Class activity analysis',
      'reports',
    ],
    [
      'Attendance Shortage',
      shortageCount !== null ? `${shortageCount} course-student alerts below 75%` : 'Students below 75%',
      'attendanceShortage',
    ],
    ['Class Archive', 'Attendance evidence by session', 'classArchive'],
    ['Analytics', 'Attendance across all classes', 'adminAnalytics'],
  ];

  const kpis: [string, string][] = [
    [overview ? String(overview.today_classes) : '—', 'Today Classes'],
    [overview ? String(overview.total_teachers) : '—', 'Teachers'],
    [overview ? String(overview.total_students) : '—', 'Students'],
    [overview ? String(overview.total_cameras) : '—', 'Cameras'],
    [overview ? String(overview.pending_disputes) : '—', 'Pending Disputes'],
  ];

  return (
    <div className="pb-6">
      <Header title="Dashboard" showMenu onMenu={onMenu} onNotifications={() => navigate('notifications')} />
      <div className="dashboard-grid admin-grid px-4 pt-4 space-y-4">
        <div>
          <p className="text-gray-500 text-sm">{greeting()}</p>
          <h2 className="text-gray-900 text-xl font-bold">{user?.full_name ?? 'Admin'}</h2>
        </div>

        {error && <div className="card border-red-200 bg-red-50 text-sm text-red-700">{error}</div>}

        <div className="card">
          <div className="flex items-center justify-between mb-2">
            <h3 className="label !mb-0">Today&apos;s overview</h3>
            {loading && <span className="text-xs text-gray-400">Loading…</span>}
          </div>
          <div className="grid grid-cols-3 gap-2">
            {kpis.slice(0, 3).map(([v, l]) => (
              <div key={l} className="rounded-xl p-3 text-center" style={{ background: '#F8FAFC' }}>
                <div className="text-2xl font-bold text-gray-900">{v}</div>
                <div className="text-xs text-gray-500 mt-0.5">{l}</div>
              </div>
            ))}
          </div>
          <div className="grid grid-cols-2 gap-2 mt-2">
            {kpis.slice(3).map(([v, l]) => (
              <div key={l} className="rounded-xl p-2.5 text-center" style={{ background: '#F8FAFC' }}>
                <div className="text-lg font-bold text-gray-900">{v}</div>
                <div className="text-xs text-gray-500 mt-0.5">{l}</div>
              </div>
            ))}
          </div>
        </div>

        <div className="card !py-2">
          {links.map(([t, s, scr]) => (
            <button
              key={t}
              onClick={() => navigate(scr)}
              className="w-full min-h-14 flex items-center justify-between border-t border-gray-100 first:border-0 text-left active:opacity-70"
            >
              <div>
                <div className="text-sm font-semibold text-gray-900">{t}</div>
                <div className="text-xs text-gray-500">{s}</div>
              </div>
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none">
                <path d="M9 18l6-6-6-6" stroke="#64748B" strokeWidth="2" strokeLinecap="round" />
              </svg>
            </button>
          ))}
        </div>

        <button onClick={() => navigate('adminPanel')} className="btn">
          Open Admin Panel
        </button>
      </div>
    </div>
  );
}
