import { useEffect, useState } from 'react';
import {
  AdminAnalyticsResponse,
  SectionItem,
  adminApi,
  attendanceApi,
} from '@/lib/api';
import { Role, Screen } from '../types';
import Header from '../components/Header';
import Bar from '../components/Bar';

function TrendChart({ points }: { points: { label: string; pct: number }[] }) {
  if (points.length === 0) {
    return <div className="text-sm text-gray-500 text-center py-6">No weekly trend data yet.</div>;
  }
  const W = 320;
  const H = 160;
  const L = 32;
  const R = 10;
  const T = 8;
  const B = 26;
  const lo = 0;
  const hi = 100;
  const x = (i: number) =>
    points.length === 1 ? L + (W - L - R) / 2 : L + (i * (W - L - R)) / (points.length - 1);
  const y = (v: number) => T + ((hi - Math.max(lo, Math.min(hi, v))) / (hi - lo)) * (H - T - B);
  const path = points.map((p, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(p.pct).toFixed(1)}`).join(' ');

  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-label="Attendance trend">
      {[0, 25, 50, 75, 100].map(v => (
        <g key={v}>
          <line x1={L} x2={W - R} y1={y(v)} y2={y(v)} stroke="#E2E8F0" />
          <text x={L - 6} y={y(v) + 3} textAnchor="end" fontSize="11" fill="#475569">
            {v}
          </text>
        </g>
      ))}
      <line x1={L} x2={W - R} y1={y(75)} y2={y(75)} stroke="#B45309" strokeWidth="1.5" strokeDasharray="4 3" />
      {points.length > 1 && (
        <path d={path} fill="none" stroke="#166534" strokeWidth="2.5" strokeLinejoin="round" strokeLinecap="round" />
      )}
      {points.map((p, i) => (
        <g key={p.label}>
          <circle cx={x(i)} cy={y(p.pct)} r="3.5" fill="#fff" stroke="#166534" strokeWidth="2" />
          <text x={x(i)} y={H - 7} textAnchor="middle" fontSize="11" fill="#475569">
            {p.label}
          </text>
        </g>
      ))}
    </svg>
  );
}

function csvCell(v: string | number | null | undefined): string {
  const s = String(v ?? '');
  return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
}

export default function AdminAnalytics({ navigate, role }: { navigate: (s: Screen) => void; role: Role }) {
  const [sections, setSections] = useState<SectionItem[]>([]);
  const [sectionId, setSectionId] = useState<string>('all');
  const [data, setData] = useState<AdminAnalyticsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);

  useEffect(() => {
    let cancelled = false;
    adminApi
      .getSections()
      .then(list => {
        if (!cancelled) setSections(list.filter(s => s.is_active));
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    setDone(false);
    attendanceApi
      .getAdminAnalytics(sectionId !== 'all' ? Number(sectionId) : undefined)
      .then(res => {
        if (!cancelled) setData(res);
      })
      .catch(err => {
        if (!cancelled) setError(err instanceof Error ? err.message : 'Failed to load analytics');
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [sectionId]);

  const stats = [
    { label: 'Overall attendance', value: data ? `${Math.round(data.overall_attendance_pct)}%` : '—' },
    role === 'director'
      ? { label: 'Classes held', value: data ? `${Math.round(data.classes_held_pct)}%` : '—' }
      : { label: 'Total students', value: data ? String(data.total_students) : '—' },
    { label: 'Below threshold', value: data ? String(data.total_shortage_count) : '—' },
  ];

  const exportCsv = () => {
    if (!data) return;
    const lines: string[] = [
      'Name,Arid No.,Section,Course Code,Course Name,Attended,Total,Attendance %,Classes Needed for 75%',
      ...data.shortage_rows.map(s =>
        [
          s.full_name,
          s.arid_no ?? '',
          s.section_code ?? '',
          s.course_code,
          s.course_name,
          s.attended,
          s.total,
          s.pct,
          s.classes_needed,
        ]
          .map(csvCell)
          .join(','),
      ),
    ];
    if (data.shortage_rows.length === 0) {
      lines.push('');
      lines.push('Course Code,Course Name,Attended,Total,Attendance %');
      data.by_course.forEach(c =>
        lines.push([c.course_code, c.course_name, c.attended, c.total, c.pct].map(csvCell).join(',')),
      );
    }
    const blob = new Blob([lines.join('\n')], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'attendance-analytics.csv';
    a.click();
    URL.revokeObjectURL(url);
    setDone(true);
  };

  return (
    <div className="pb-6">
      <Header title="Analytics" onBack={() => navigate(role === 'admin' ? 'adminPanel' : 'dashboard')} />
      <div className="px-4 pt-4 space-y-4">
        <select value={sectionId} onChange={e => setSectionId(e.target.value)} className="field" aria-label="Section">
          <option value="all">All sections</option>
          {sections.map(s => (
            <option key={s.section_id} value={String(s.section_id)}>
              {s.section_code}
            </option>
          ))}
        </select>

        {error && <div className="card border-red-200 bg-red-50 text-sm text-red-700">{error}</div>}

        <div className="grid grid-cols-3 gap-2">
          {stats.map(s => (
            <div key={s.label} className="card !p-3 text-center">
              <div className="text-2xl font-bold text-gray-900">{s.value}</div>
              <div className="text-xs text-gray-500 font-semibold mt-1 leading-tight">{s.label}</div>
            </div>
          ))}
        </div>

        <div className="card">
          <div className="flex items-center justify-between mb-2">
            <span className="text-sm font-bold text-gray-900">Attendance trend</span>
            <span className="text-xs text-gray-500">Weekly %</span>
          </div>
          {loading ? (
            <div className="text-sm text-gray-500 text-center py-6">Loading trend…</div>
          ) : (
            <TrendChart points={data?.weekly_trend ?? []} />
          )}
          <div className="flex items-center gap-4 text-sm text-gray-600 mt-2">
            <span className="flex items-center gap-2">
              <span className="inline-block w-5 h-0.5 bg-[#166534]" />
              Weekly attendance %
            </span>
            <span className="flex items-center gap-2">
              <span className="inline-block w-5 border-t-2 border-dashed border-[#B45309]" />
              75% threshold
            </span>
          </div>
        </div>

        {!loading && data && data.by_course.length > 0 && (
          <div className="card space-y-3">
            <span className="label !mb-0">By course</span>
            {data.by_course.map(c => {
              const pctRounded = Math.round(c.pct);
              return (
                <div key={c.course_id}>
                  <div className="flex items-center justify-between text-xs mb-1">
                    <span className="font-semibold text-gray-900">
                      {c.course_code} · {c.course_name}
                    </span>
                    <span className="font-bold text-gray-900">{pctRounded}%</span>
                  </div>
                  <Bar value={pctRounded} />
                </div>
              );
            })}
          </div>
        )}

        {!loading && data && data.by_section.length > 0 && (
          <div className="card space-y-2">
            <span className="label !mb-0">By section</span>
            {data.by_section.map(sec => (
              <div key={sec.section_id} className="flex items-center justify-between text-xs py-1.5 border-t border-gray-100 first:border-0">
                <div>
                  <div className="font-bold text-gray-900">{sec.section_code}</div>
                  <div className="text-gray-500">
                    {sec.total_students} students · {sec.shortage_count} shortage alert{sec.shortage_count === 1 ? '' : 's'}
                  </div>
                </div>
                <span className={`tag ${sec.pct >= 75 ? 'tag-green' : 'tag-red'}`}>{Math.round(sec.pct)}%</span>
              </div>
            ))}
          </div>
        )}

        <button onClick={exportCsv} disabled={!data || loading} className="btn">
          Export CSV
        </button>
        {done && (
          <p className="text-xs text-center font-semibold" style={{ color: '#166534' }}>
            Export downloaded
          </p>
        )}
      </div>
    </div>
  );
}
