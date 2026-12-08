import { useEffect, useMemo, useState } from 'react';
import {
  ActivityModuleSummary,
  ActivityReportItem,
  fmtApiTime,
  fmtIsoDate,
  reportsApi,
} from '@/lib/api';
import { Role, Screen } from '../types';
import Header from '../components/Header';
import Bar from '../components/Bar';
import { NoResults, SearchBar, matches, useSticky } from '../components/Search';
import { DateField, EmptyDay, SlotBand, groupByTimeSlot } from '../components/SlotGroups';
import ClassHeldReport from './ClassHeldReport';

interface Props {
  navigate: (s: Screen) => void;
  role: Role;
  tab: 'chr' | 'activity';
  setTab: (t: 'chr' | 'activity') => void;
  date: string;
  setDate: (d: string) => void;
  onOpenChr: (sessionId: number) => void;
  onMenu?: () => void;
}

const MOD_TAG: Record<string, string> = {
  ready: 'tag-green',
  processing: 'tag-info',
  nodata: 'tag-blue',
};
const MOD_LABEL: Record<string, string> = {
  ready: 'Ready',
  processing: 'Processing',
  nodata: 'No data',
};

const Chip = ({ m }: { m: ActivityModuleSummary }) => (
  <span className={`tag ${MOD_TAG[m.status] ?? 'tag-blue'}`}>{m.chip}</span>
);

function formatZoneLabel(raw: string): string {
  return raw
    .replace(/_/g, ' ')
    .replace(/\b\w/g, ch => ch.toUpperCase());
}

export default function Reports({ navigate, role, tab: tabIn, setTab, date, setDate, onOpenChr, onMenu }: Props) {
  const tabs =
    role === 'director'
      ? ([
          ['chr', 'Class Held Report'],
          ['activity', 'Class Activity'],
        ] as const)
      : ([['activity', 'Class Activity']] as const);
  const tab = (tabs as readonly (readonly ['chr' | 'activity', string])[]).some(t => t[0] === tabIn) ? tabIn : tabs[0][0];

  const [open, setOpen] = useState<ActivityReportItem | null>(null);
  const [q, setQ] = useSticky('activity-q', '');
  const [items, setItems] = useState<ActivityReportItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (tab !== 'activity') return;
    let cancelled = false;
    setLoading(true);
    setError(null);
    reportsApi
      .getActivity({ date: date || undefined })
      .then(list => {
        if (!cancelled) setItems(list);
      })
      .catch(err => {
        if (!cancelled) setError(err instanceof Error ? err.message : 'Failed to load activity reports');
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [tab, date]);

  const filtered = useMemo(
    () =>
      items.filter(r => matches(q, r.short_name, r.course_name, r.course_code, r.teacher_name, r.section_code, r.venue_code)),
    [items, q],
  );

  const groups = useMemo(() => {
    if (date) return groupByTimeSlot(filtered);
    const map = new Map<string, { label: string; items: ActivityReportItem[] }>();
    const sorted = [...filtered].sort(
      (a, b) => b.session_date.localeCompare(a.session_date) || a.scheduled_start.localeCompare(b.scheduled_start),
    );
    for (const r of sorted) {
      const key = `${r.session_date}::${r.scheduled_start}`;
      const existing = map.get(key);
      if (existing) {
        existing.items.push(r);
      } else {
        const slot = groupByTimeSlot([r])[0];
        map.set(key, { label: `${fmtIsoDate(r.session_date)} · ${slot.label}`, items: [r] });
      }
    }
    return Array.from(map.entries()).map(([key, v]) => ({ key, label: v.label, items: v.items }));
  }, [filtered, date]);

  if (open) {
    return (
      <div className="pb-6">
        <Header title="Class Activity" onBack={() => setOpen(null)} />
        <div className="px-4 pt-4 space-y-3">
          <div className="card">
            <div className="text-sm font-bold text-gray-900">
              {open.short_name} · {open.course_name}
            </div>
            <div className="text-xs text-gray-500 mt-1">
              {fmtIsoDate(open.session_date, true)} · {fmtApiTime(open.actual_time_in ?? open.scheduled_start)} · {open.section_code}
            </div>
            <div className="text-xs text-gray-500">
              {open.teacher_name} · {open.venue_code}
            </div>
            {open.schedule_remark && <span className="tag tag-amber mt-2">{open.schedule_remark}</span>}
          </div>

          {open.modules.map(m => {
            const zones = m.name === 'Teacher Tracking' ? (m.zones ?? open.teacher_zones) : null;
            const zoneEntries = zones
              ? Object.entries(zones).filter(([, val]) => typeof val === 'number')
              : [];

            return (
              <div key={m.name} className="card space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <div className="text-sm font-bold text-gray-900">{m.name}</div>
                  <span className={`tag ${MOD_TAG[m.status] ?? 'tag-blue'}`}>
                    {MOD_LABEL[m.status] ?? m.status}
                  </span>
                </div>
                <p className="text-sm text-gray-600">{m.summary}</p>

                {m.name === 'Sitting' && m.status === 'ready' && m.metric_value !== null && (
                  <Bar value={Math.round(m.metric_value)} />
                )}

                {m.name === 'Teacher Tracking' && m.status === 'ready' && m.metric_value !== null && (
                  <div className="space-y-2 pt-1">
                    <div>
                      <div className="flex items-center justify-between text-xs mb-1">
                        <span className="font-semibold text-gray-700">Whiteboard Usage</span>
                        <span className="font-bold text-gray-900">{Math.round(m.metric_value)}%</span>
                      </div>
                      <Bar value={Math.round(m.metric_value)} />
                    </div>
                    {zoneEntries.length > 0 && (
                      <div className="pt-2 border-t border-gray-100 space-y-1.5">
                        <div className="text-xs font-bold text-gray-500 uppercase tracking-wide">
                          Classroom Zone Breakdown
                        </div>
                        {zoneEntries.map(([zone, pct]) => (
                          <div key={zone} className="flex items-center justify-between gap-3 text-xs">
                            <span className="text-gray-700 font-medium">{formatZoneLabel(zone)}</span>
                            <div className="flex items-center gap-2 flex-1 max-w-[180px]">
                              <div className="h-2 bg-gray-100 rounded-full overflow-hidden flex-1">
                                <div
                                  className="h-full rounded-full"
                                  style={{ width: `${Math.min(100, Math.max(0, pct))}%`, background: '#166534' }}
                                />
                              </div>
                              <span className="font-semibold text-gray-900 w-9 text-right">{Math.round(pct)}%</span>
                            </div>
                          </div>
                        ))}
                      </div>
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

  return (
    <div className="pb-6">
      <Header title="Reports" onBack={onMenu ? undefined : () => navigate('dashboard')} onMenu={onMenu} />
      <div className="px-4 pt-4 space-y-4">
        {tabs.length > 1 && (
          <div className="no-print seg grid grid-cols-2">
            {tabs.map(([k, l]) => (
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
        )}

        {tab === 'chr' ? (
          <ClassHeldReport date={date} setDate={setDate} onOpen={onOpenChr} />
        ) : (
          <>
            <div className="card">
              <DateField value={date} onChange={setDate} />
            </div>
            <SearchBar value={q} onChange={setQ} placeholder="Search course, teacher or section" count={filtered.length} />

            {error && <div className="card border-red-200 bg-red-50 text-sm text-red-700">{error}</div>}
            {loading && <div className="card text-sm text-gray-500 text-center">Loading activity reports…</div>}

            {!loading &&
              groups.length === 0 &&
              (items.length > 0 ? <NoResults onClear={() => setQ('')} /> : <EmptyDay iso={date} onJump={setDate} />)}

            {!loading &&
              groups.map(group => (
                <div key={group.key} className="rounded-xl overflow-hidden border border-gray-200 bg-white">
                  <SlotBand label={group.label} />
                  {group.items.map(r => (
                    <button
                      key={r.session_id}
                      onClick={() => setOpen(r)}
                      className="w-full text-left px-3 py-3 border-t border-gray-100 active:opacity-70"
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div className="min-w-0">
                          <div className="text-sm font-bold text-gray-900">
                            {r.short_name} · {r.section_code}
                          </div>
                          <div className="text-xs text-gray-500 mt-0.5">
                            {r.teacher_name} · {r.venue_code}
                          </div>
                        </div>
                        <div className="flex flex-wrap justify-end gap-1.5 flex-shrink-0">
                          {r.modules.map(m => (
                            <Chip key={m.name} m={m} />
                          ))}
                        </div>
                      </div>
                    </button>
                  ))}
                </div>
              ))}
          </>
        )}
      </div>
    </div>
  );
}
