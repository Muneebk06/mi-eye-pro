import { useCallback, useEffect, useLayoutEffect, useMemo, useState } from 'react';
import {
  AdminAttendanceStudentRow,
  CourseItem,
  SectionItem,
  adminApi,
  attendanceApi,
} from '@/lib/api';
import { Screen } from '../types';
import Header from '../components/Header';
import Bar from '../components/Bar';
import { Icon } from '../components/Icons';
import {
  FilterChips,
  FilterGroup,
  FilterSheet,
  FilterValues,
  NoResults,
  SearchBar,
  useSticky,
} from '../components/Search';

export const RANGES = ['Last 7 days', 'Last 14 days', 'Last 30 days'] as const;
export const attScroll = { y: 0, restore: false };

export function rangeDateFrom(range: string | undefined): string | undefined {
  if (!range) return undefined;
  const days = range === 'Last 7 days' ? 7 : range === 'Last 14 days' ? 14 : range === 'Last 30 days' ? 30 : 0;
  if (!days) return undefined;
  const d = new Date();
  d.setDate(d.getDate() - days);
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, '0');
  const day = String(d.getDate()).padStart(2, '0');
  return `${y}-${m}-${day}`;
}

const TOGGLES = [{ key: 'below', label: 'Below 75% only' }];

export const pctColor = (v: number) => (v >= 80 ? '#16A34A' : v >= 75 ? '#D97706' : '#B91C1C');

interface Props {
  navigate: (s: Screen) => void;
  onMenu: () => void;
  onOpenStudent: (studentId: number) => void;
}

export default function AdminAttendance({ navigate: _n, onMenu, onOpenStudent }: Props) {
  const [q, setQ] = useSticky('att-q', '');
  const [f, setF] = useSticky<FilterValues>('att-f', {});
  const [open, setOpen] = useState(false);

  const [sections, setSections] = useState<SectionItem[]>([]);
  const [courses, setCourses] = useState<CourseItem[]>([]);
  const [rows, setRows] = useState<AdminAttendanceStudentRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useLayoutEffect(() => {
    window.scrollTo(0, attScroll.restore ? attScroll.y : 0);
    attScroll.restore = false;
  }, []);

  useEffect(() => {
    let cancelled = false;
    Promise.all([adminApi.getSections(), adminApi.getCourses()])
      .then(([secs, crs]) => {
        if (cancelled) return;
        setSections(secs.filter(s => s.is_active));
        setCourses(crs.filter(c => c.is_active));
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, []);

  const groups: FilterGroup[] = useMemo(
    () => [
      { key: 'section', label: 'Section', options: sections.map(s => s.section_code) },
      { key: 'course', label: 'Course', options: courses.map(c => c.course_code) },
      { key: 'range', label: 'Date range', options: [...RANGES], allLabel: 'All dates' },
      { key: 'sort', label: 'Sort by', options: ['Name'], allLabel: 'Lowest first' },
    ],
    [sections, courses],
  );

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const secObj = f.section ? sections.find(s => s.section_code === f.section) : undefined;
      const crsObj = f.course ? courses.find(c => c.course_code === f.course) : undefined;
      const data = await attendanceApi.getAdminList({
        section_id: secObj?.section_id,
        course_id: crsObj?.course_id,
        date_from: rangeDateFrom(f.range),
        shortage_only: Boolean(f.below),
        search: q.trim() || undefined,
      });
      setRows(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load attendance list');
    } finally {
      setLoading(false);
    }
  }, [f.section, f.course, f.range, f.below, q, sections, courses]);

  useEffect(() => {
    load();
  }, [load]);

  const shown = useMemo(() => {
    const copy = [...rows];
    copy.sort((a, b) =>
      f.sort === 'Name'
        ? a.full_name.localeCompare(b.full_name) || (a.arid_no ?? '').localeCompare(b.arid_no ?? '')
        : a.pct - b.pct || a.full_name.localeCompare(b.full_name),
    );
    return copy;
  }, [rows, f.sort]);

  const below = shown.filter(r => r.is_shortage).length;
  const filterCount = groups.filter(g => f[g.key]).length + (f.below ? 1 : 0);
  const clear = () => {
    setF({});
    setQ('');
  };
  const open1 = (r: AdminAttendanceStudentRow) => {
    attScroll.y = window.scrollY;
    onOpenStudent(r.student_id);
  };

  return (
    <div className="pb-6">
      <Header title="Attendance" onMenu={onMenu} />
      <div className="px-4 pt-4 space-y-3">
        <SearchBar
          value={q}
          onChange={setQ}
          placeholder="Search name or Arid No."
          count={shown.length}
          summary={`${shown.length} ${shown.length === 1 ? 'student' : 'students'} · ${below} below 75%`}
          filterCount={filterCount}
          onFilters={() => setOpen(true)}
        />
        <div className="flex flex-wrap gap-2 empty:hidden">
          <FilterChips groups={groups} values={f} onRemove={k => setF({ ...f, [k]: '' })} />
          {f.below && (
            <button
              onClick={() => setF({ ...f, below: '' })}
              className="tag tag-green !min-h-8 active:opacity-70"
              aria-label="Remove Below 75% filter"
            >
              Below 75% only
              <Icon name="close" size={14} />
            </button>
          )}
        </div>

        {error && <div className="card border-red-200 bg-red-50 text-sm text-red-700">{error}</div>}
        {loading && <div className="card text-sm text-gray-500 text-center">Loading attendance…</div>}

        {!loading && shown.length === 0 ? (
          <NoResults text="No students match your filters" onClear={clear} />
        ) : (
          !loading &&
          shown.map(r => {
            const pctRounded = Math.round(r.pct);
            return (
              <button key={r.student_id} onClick={() => open1(r)} className="card w-full text-left active:opacity-80">
                <div className="flex items-center gap-3">
                  <span
                    className="w-10 h-10 rounded-full bg-green-100 text-primary font-bold flex items-center justify-center flex-shrink-0"
                    aria-hidden="true"
                  >
                    {r.full_name[0]?.toUpperCase() ?? 'S'}
                  </span>
                  <div className="min-w-0 flex-1">
                    <div className="text-sm font-semibold text-gray-900 truncate">{r.full_name}</div>
                    <div className="text-xs text-gray-500 whitespace-nowrap">
                      {[r.arid_no, r.section_code].filter(Boolean).join(' · ')}
                    </div>
                  </div>
                  <div className="text-xl font-bold flex-shrink-0" style={{ color: pctColor(pctRounded) }}>
                    {pctRounded}%
                  </div>
                </div>
                <div className="mt-3">
                  <Bar value={pctRounded} />
                </div>
                <div className="text-xs text-gray-500 mt-2">
                  {f.course ? `${f.course}: ` : ''}attended {r.attended} of {r.total} classes
                </div>
              </button>
            );
          })
        )}
      </div>
      <FilterSheet open={open} groups={groups} toggles={TOGGLES} values={f} onApply={setF} onClose={() => setOpen(false)} />
    </div>
  );
}
