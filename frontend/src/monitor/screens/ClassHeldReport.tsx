import { useEffect, useMemo, useState } from 'react';
import { ChrRowItem, fmtIsoDate, reportsApi } from '@/lib/api';
import { Icon } from '../components/Icons';
import { NoResults, SearchBar, matches, useSticky } from '../components/Search';
import { DateField, EmptyDay, SlotBand, groupByTimeSlot } from '../components/SlotGroups';

const logo = '/biit.png';

const COLS = 'var(--report-columns, 18px 38px minmax(0,1fr) 54px 42px 62px)';
const ROW_BG: Record<string, string> = {
  'Held On Time': '#fff',
  Late: '#FFFBEB',
  'Not Held': '#FEE2E2',
};
const ROW_EDGE: Record<string, string> = {
  'Held On Time': 'transparent',
  Late: '#D97706',
  'Not Held': '#B91C1C',
};
const CHIP: Record<string, { bg: string; fg: string }> = {
  'Held On Time': { bg: '#DCFCE7', fg: '#166534' },
  Late: { bg: '#FEF3C7', fg: '#92400E' },
  'Not Held': { bg: '#FEE2E2', fg: '#B91C1C' },
};

const Chip = ({ r }: { r: ChrRowItem }) => {
  const status = r.held_status || r.session_state || 'Scheduled';
  const style = CHIP[status] ?? { bg: '#E2E8F0', fg: '#334155' };
  return (
    <div className="flex flex-col items-center gap-0.5">
      <span
        className="rounded-full px-1.5 py-0.5 text-[11px] font-semibold leading-tight text-center"
        style={{ background: style.bg, color: style.fg }}
      >
        {status}
      </span>
      {status === 'Late' && r.late_in_minutes !== null && (
        <span className="text-[11px] font-semibold text-amber-800">{Math.round(r.late_in_minutes)} min</span>
      )}
    </div>
  );
};

export default function ClassHeldReport({
  date,
  setDate,
  onOpen,
}: {
  date: string;
  setDate: (iso: string) => void;
  onOpen: (sessionId: number) => void;
}) {
  const [q, setQ] = useSticky('chr-q', '');
  const [chip, setChip] = useSticky<string>('chr-chip', 'All');
  const [allRows, setAllRows] = useState<ChrRowItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    reportsApi
      .getChr({ date: date || undefined })
      .then(list => {
        if (cancelled) return;
        // Show completed/evaluated CHR sessions (with held_status) first; fall back to all returned physical sessions if date-specific
        const evaluated = list.filter(r => r.held_status !== null);
        setAllRows(evaluated.length > 0 ? evaluated : list);
      })
      .catch(err => {
        if (!cancelled) setError(err instanceof Error ? err.message : 'Failed to load Class Held Report');
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [date]);

  const rows = useMemo(
    () =>
      allRows.filter(
        r =>
          (chip === 'All' || r.held_status === chip) &&
          matches(q, r.short_name, r.course_name, r.course_code, r.teacher_name, r.venue_code, r.section_code),
      ),
    [allRows, chip, q],
  );

  // If browsing a single date, group by time slot; if viewing all dates, group by date + time slot
  const groups = useMemo(() => {
    if (date) return groupByTimeSlot(rows);
    const map = new Map<string, { label: string; items: ChrRowItem[] }>();
    const sorted = [...rows].sort(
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
  }, [rows, date]);

  return (
    <div className="space-y-4">
      <div className="card no-print grid grid-cols-[1fr_auto] gap-3 items-end">
        <DateField value={date} onChange={setDate} />
        <button onClick={() => window.print()} className="btn !w-auto !min-h-12 gap-2">
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none">
            <path
              d="M12 3v12m0 0l-4-4m4 4l4-4M4 17v3h16v-3"
              stroke="currentColor"
              strokeWidth="2"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </svg>
          Export PDF
        </button>
      </div>

      <div className="no-print space-y-2">
        <SearchBar value={q} onChange={setQ} placeholder="Search course, teacher or venue" count={rows.length} noun="result" />
        <div className="flex flex-wrap gap-2" role="group" aria-label="Status">
          {(['All', 'Held On Time', 'Late', 'Not Held'] as const).map(c => (
            <button
              key={c}
              onClick={() => setChip(c)}
              aria-pressed={chip === c}
              className="min-h-11 px-3 rounded-full border text-xs font-semibold"
              style={{
                background: chip === c ? '#166534' : '#fff',
                color: chip === c ? '#fff' : '#334155',
                borderColor: chip === c ? '#166534' : '#CBD5E1',
              }}
            >
              {c}
            </button>
          ))}
        </div>
      </div>

      {error && <div className="card border-red-200 bg-red-50 text-sm text-red-700">{error}</div>}
      {loading && <div className="card text-sm text-gray-500 text-center">Loading Class Held Report…</div>}

      {!loading && (
        <div className="print-area -mx-2 sm:mx-0">
          <div className="flex items-center gap-3 px-2 pb-3">
            <img src={logo} alt="BIIT" className="w-12 h-12 rounded-full bg-white object-cover flex-shrink-0" />
            <div className="min-w-0">
              <div className="text-[15px] font-extrabold leading-tight" style={{ color: '#102a43' }}>
                Barani Institute of Information Technology
              </div>
              <div className="text-sm font-bold mt-0.5" style={{ color: '#166534' }}>
                Class held report {date ? fmtIsoDate(date, true) : '(All dates)'}
              </div>
            </div>
          </div>

          {groups.length === 0 ? (
            <div className="px-2">
              {allRows.length > 0 ? (
                <NoResults
                  onClear={() => {
                    setQ('');
                    setChip('All');
                  }}
                />
              ) : (
                <EmptyDay iso={date} onJump={setDate} />
              )}
            </div>
          ) : (
            <div className="bg-white border border-gray-200 rounded-2xl overflow-hidden text-[12px] leading-tight text-gray-900">
              <div
                className="grid items-center gap-x-1 px-1 py-2 font-bold text-white text-center"
                style={{ gridTemplateColumns: COLS, background: '#102a43' }}
              >
                <span>Sr#</span>
                <span>Course</span>
                <span className="text-left">Teacher</span>
                <span>Discipline</span>
                <span>Venue</span>
                <span>Status</span>
              </div>
              {groups.map(group => (
                <div key={group.key}>
                  <SlotBand label={group.label} />
                  {group.items.map((r, i) => {
                    const st = r.held_status || 'Held On Time';
                    const bg = ROW_BG[st] ?? '#fff';
                    const edge = ROW_EDGE[st] ?? 'transparent';
                    return (
                      <button
                        key={r.session_id}
                        onClick={() => onOpen(r.session_id)}
                        className="grid w-full items-center gap-x-1 px-1 py-2 min-h-11 border-t border-gray-200 text-center active:opacity-70"
                        style={{ gridTemplateColumns: COLS, background: bg, boxShadow: `inset 3px 0 0 ${edge}` }}
                      >
                        <span>{i + 1}</span>
                        <span className="font-bold">{r.short_name}</span>
                        <span className="text-left break-words">
                          {r.teacher_name}
                          {r.director_remark_text && (
                            <span
                              className="inline-flex items-center gap-0.5 align-middle ml-1 text-[10px] font-bold"
                              style={{ color: r.director_remark_status === 'seen' ? '#166534' : '#1D4ED8' }}
                              title={r.director_remark_status === 'seen' ? 'Remark seen by teacher' : 'Remark delivered'}
                            >
                              <Icon name="remark" size={13} />
                              <span>{r.director_remark_status === 'seen' ? 'Seen' : 'Sent'}</span>
                            </span>
                          )}
                        </span>
                        <span className="break-words">{r.section_code}</span>
                        <span className="font-semibold">{r.venue_code}</span>
                        <Chip r={r} />
                      </button>
                    );
                  })}
                </div>
              ))}
            </div>
          )}
          <p className="no-print text-xs text-gray-500 text-center mt-3">
            Tap a row for details. Late means more than 10 minutes after the scheduled start. Online classes are not included.
          </p>
        </div>
      )}
    </div>
  );
}
