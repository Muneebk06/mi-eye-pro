import { ReactNode } from 'react';
import { fmtIsoDate, fmtTimeRange } from '@/lib/api';

function parseIso(iso: string): Date | null {
  const parts = iso.slice(0, 10).split('-').map(Number);
  if (parts.length !== 3 || parts.some(Number.isNaN)) return null;
  return new Date(parts[0], parts[1] - 1, parts[2]);
}

function localIso(d: Date): string {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, '0');
  const day = String(d.getDate()).padStart(2, '0');
  return `${y}-${m}-${day}`;
}

export function prevWeekdayIso(iso: string): string {
  const d = parseIso(iso) ?? new Date();
  d.setDate(d.getDate() - 1);
  while (d.getDay() === 0 || d.getDay() === 6) {
    d.setDate(d.getDate() - 1);
  }
  return localIso(d);
}

export function groupByTimeSlot<T extends { scheduled_start: string; scheduled_end?: string | null }>(
  rows: T[],
): { key: string; label: string; items: T[] }[] {
  const map = new Map<string, { label: string; items: T[] }>();
  const sorted = [...rows].sort((a, b) => a.scheduled_start.localeCompare(b.scheduled_start));
  for (const r of sorted) {
    const key = r.scheduled_start;
    const existing = map.get(key);
    if (existing) {
      existing.items.push(r);
    } else {
      map.set(key, { label: fmtTimeRange(r.scheduled_start, r.scheduled_end), items: [r] });
    }
  }
  return Array.from(map.entries()).map(([key, v]) => ({ key, label: v.label, items: v.items }));
}

export function DateField({
  value,
  onChange,
  allowAll = true,
}: {
  value: string;
  onChange: (iso: string) => void;
  allowAll?: boolean;
}) {
  return (
    <div>
      <div className="flex items-center justify-between gap-2 mb-1">
        <label className="label !mb-0">Date</label>
        {allowAll && value && (
          <button
            type="button"
            onClick={() => onChange('')}
            className="text-xs font-semibold text-primary active:opacity-70"
          >
            Show all dates
          </button>
        )}
      </div>
      <input
        type="date"
        className="field"
        value={value}
        onChange={e => onChange(e.target.value)}
      />
    </div>
  );
}

export function SlotBand({ label }: { label: string }) {
  return (
    <div
      className="px-3 py-2 text-center text-xs font-extrabold tracking-wide"
      style={{ background: '#E2E8F0', color: '#102a43' }}
    >
      {label}
    </div>
  );
}

export function EmptyDay({ iso, onJump }: { iso: string; onJump: (iso: string) => void }) {
  const d = iso ? parseIso(iso) : null;
  const dow = d ? d.getDay() : -1;
  const weekend = dow === 0 || dow === 6;
  const prev = iso ? prevWeekdayIso(iso) : '';

  return (
    <div className="card text-center text-sm text-gray-500 space-y-3">
      <p>
        {!iso
          ? 'No completed physical classes found yet.'
          : weekend
          ? `No classes on ${dow === 6 ? 'Saturday' : 'Sunday'} (${fmtIsoDate(iso)}).`
          : `No physical classes found on ${fmtIsoDate(iso)}.`}
      </p>
      {iso && (
        <div className="flex gap-2 justify-center">
          <button type="button" className="btn btn-secondary !w-auto px-4" onClick={() => onJump('')}>
            Show all dates
          </button>
          {weekend && (
            <button type="button" className="btn btn-secondary !w-auto px-4" onClick={() => onJump(prev)}>
              Go to {fmtIsoDate(prev)}
            </button>
          )}
        </div>
      )}
    </div>
  );
}

export function BottomSheet({
  title,
  onClose,
  children,
}: {
  title: string;
  onClose: () => void;
  children: ReactNode;
}) {
  return (
    <div
      className="review-sheet fixed inset-0 z-40 flex items-end justify-center no-print"
      role="dialog"
      aria-modal="true"
      aria-label={title}
    >
      <button aria-label="Close" className="absolute inset-0 bg-black/40" onClick={onClose} />
      <div className="relative w-full bg-white rounded-t-2xl p-5 pb-6 max-h-[85vh] overflow-y-auto" style={{ maxWidth: 430 }}>
        <div className="w-10 h-1 rounded-full bg-gray-300 mx-auto mb-4" />
        <div className="flex items-center justify-between mb-3">
          <h3 className="text-base font-extrabold text-gray-900">{title}</h3>
          <button onClick={onClose} aria-label="Close" className="w-11 h-11 -mr-3 flex items-center justify-center text-gray-500">
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none">
              <path d="M6 6l12 12M18 6L6 18" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
            </svg>
          </button>
        </div>
        {children}
      </div>
    </div>
  );
}
