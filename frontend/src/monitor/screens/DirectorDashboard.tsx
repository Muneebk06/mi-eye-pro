import { useEffect, useMemo, useState } from 'react';
import {
  ApiUser,
  ChrRowItem,
  attendanceApi,
  reportsApi,
} from '@/lib/api';
import { Screen } from '../types';
import Header from '../components/Header';
import MenuList from '../components/MenuList';
import { IconName } from '../components/Icons';

const ICON: Record<string, IconName> = {
  Reports: 'reports',
  'Attendance Shortage': 'shortage',
  'Class Archive': 'archive',
};

function greeting(): string {
  const h = new Date().getHours();
  return h < 12 ? 'Good morning,' : h < 17 ? 'Good afternoon,' : 'Good evening,';
}

export default function DirectorDashboard({
  navigate,
  onMenu,
  user,
}: {
  navigate: (s: Screen) => void;
  onMenu: () => void;
  user?: ApiUser | null;
}) {
  const [chrRows, setChrRows] = useState<ChrRowItem[]>([]);
  const [shortageCount, setShortageCount] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    Promise.all([reportsApi.getChr(), attendanceApi.getShortage()])
      .then(([chr, shortage]) => {
        if (cancelled) return;
        setChrRows(chr);
        setShortageCount(shortage.length);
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
  }, []);

  const summary = useMemo(() => {
    const completed = chrRows.filter(r => r.held_status !== null);
    const onTime = completed.filter(r => r.held_status === 'Held On Time').length;
    const late = completed.filter(r => r.held_status === 'Late').length;
    const notHeld = completed.filter(r => r.held_status === 'Not Held').length;
    const total = completed.length;
    const heldPct = total > 0 ? Math.round(((onTime + late) / total) * 100) : 0;
    return { onTime, late, notHeld, total, heldPct };
  }, [chrRows]);

  const stats: [string, string][] = [
    ['Classes held', loading ? '—' : `${summary.heldPct}%`],
    ['On time', loading ? '—' : String(summary.onTime)],
    ['Below threshold', shortageCount === null ? '—' : String(shortageCount)],
  ];

  const links: [string, string, Screen][] = [
    ['Reports', 'Class Held Report and Class Activity', 'reports'],
    [
      'Attendance Shortage',
      shortageCount !== null ? `${shortageCount} course-student rows below 75%` : 'Students below 75%',
      'attendanceShortage',
    ],
    ['Class Archive', 'View attendance evidence', 'classArchive'],
  ];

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
            <h2 className="text-white text-[22px] font-bold leading-tight">{user?.full_name ?? 'Director'}</h2>
          </div>
        }
      />

      <div className="dashboard-grid px-4 -mt-6 relative z-30 space-y-3">
        {error && <div className="card border-red-200 bg-red-50 text-sm text-red-700">{error}</div>}

        <div className="grid grid-cols-3 gap-3">
          {stats.map(([l, v]) => {
            const bad = l === 'Below threshold';
            return (
              <div key={l} className="card !p-3 text-center">
                <div className="text-2xl font-bold text-gray-900">{v}</div>
                {bad ? (
                  <div className="mt-1 flex justify-center">
                    <span className="tag tag-red !text-xs !px-2 !whitespace-normal text-center leading-tight">
                      Below threshold
                    </span>
                  </div>
                ) : (
                  <div className="text-xs text-gray-500 mt-1 leading-tight">{l}</div>
                )}
              </div>
            );
          })}
        </div>

        <div className="card">
          <div className="flex items-center justify-between mb-2">
            <h3 className="label !mb-0">CHR Summary</h3>
            <span className="text-xs text-gray-500">{summary.total} sessions</span>
          </div>
          <div className="grid grid-cols-3 gap-2 text-center">
            <div className="rounded-xl p-2.5 bg-green-50">
              <div className="text-lg font-bold text-green-800">{loading ? '—' : summary.onTime}</div>
              <div className="text-[11px] font-semibold text-green-700">Held On Time</div>
            </div>
            <div className="rounded-xl p-2.5 bg-amber-50">
              <div className="text-lg font-bold text-amber-800">{loading ? '—' : summary.late}</div>
              <div className="text-[11px] font-semibold text-amber-700">Late</div>
            </div>
            <div className="rounded-xl p-2.5 bg-red-50">
              <div className="text-lg font-bold text-red-800">{loading ? '—' : summary.notHeld}</div>
              <div className="text-[11px] font-semibold text-red-700">Not Held</div>
            </div>
          </div>
        </div>

        <MenuList
          items={links.map(([title, sub, scr]) => ({
            title,
            sub,
            icon: ICON[title],
            onClick: () => navigate(scr),
          }))}
        />
      </div>
    </div>
  );
}
