import { useCallback, useEffect, useState } from 'react';
import {
  CourseItem,
  SectionItem,
  ShortageRow,
  adminApi,
  attendanceApi,
} from '@/lib/api';
import { Role, Screen } from '../types';
import Header from '../components/Header';
import { NoResults, SearchBar, matches, useSticky } from '../components/Search';

interface Props {
  navigate: (s: Screen) => void;
  role: Role;
  onMenu?: () => void;
}

const MIN_ATTENDANCE = 75;

export default function AttendanceShortage({ navigate, role, onMenu }: Props) {
  const [courseId, setCourseId] = useState<string>('all');
  const [sectionId, setSectionId] = useState<string>('all');
  const [q, setQ] = useSticky('shortage-q', '');
  const [courses, setCourses] = useState<CourseItem[]>([]);
  const [sections, setSections] = useState<SectionItem[]>([]);
  const [rows, setRows] = useState<ShortageRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [sendingAlert, setSendingAlert] = useState(false);
  const [alertNotice, setAlertNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const own = role === 'teacher';
  const canBulkAlert = role === 'teacher' || role === 'admin';

  useEffect(() => {
    let cancelled = false;
    Promise.all([adminApi.getCourses(), adminApi.getSections()])
      .then(([crs, secs]) => {
        if (cancelled) return;
        setCourses(crs.filter(c => c.is_active));
        setSections(secs.filter(s => s.is_active));
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, []);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await attendanceApi.getShortage({
        course_id: courseId !== 'all' ? Number(courseId) : undefined,
        section_id: !own && sectionId !== 'all' ? Number(sectionId) : undefined,
      });
      setRows(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load shortage list');
    } finally {
      setLoading(false);
    }
  }, [courseId, sectionId, own]);

  useEffect(() => {
    load();
  }, [load]);

  const list = rows.filter(s => matches(q, s.full_name, s.arid_no ?? ''));

  const handleBulkAlert = async () => {
    if (!canBulkAlert || sendingAlert || list.length === 0) return;
    setSendingAlert(true);
    setAlertNotice(null);
    setError(null);
    try {
      const studentIds = Array.from(new Set(list.map(r => r.student_id)));
      const res = await attendanceApi.sendBulkAlert({
        course_id: courseId !== 'all' ? Number(courseId) : undefined,
        section_id: !own && sectionId !== 'all' ? Number(sectionId) : undefined,
        student_ids: studentIds,
      });
      setAlertNotice(`Shortage alert sent to ${res.notified_count} student${res.notified_count === 1 ? '' : 's'}.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to send bulk alert');
    } finally {
      setSendingAlert(false);
    }
  };

  return (
    <div className="pb-6">
      <Header title="Attendance Shortage" onBack={onMenu ? undefined : () => navigate('dashboard')} onMenu={onMenu} />
      <div className="px-4 pt-4 space-y-3">
        <div className="grid grid-cols-2 gap-2">
          <select value={courseId} onChange={e => setCourseId(e.target.value)} className="field">
            <option value="all">All courses</option>
            {courses.map(c => (
              <option key={c.course_id} value={String(c.course_id)}>
                {c.course_code}
              </option>
            ))}
          </select>
          {own ? (
            <div className="field flex items-center text-gray-500">Min. {MIN_ATTENDANCE}%</div>
          ) : (
            <select value={sectionId} onChange={e => setSectionId(e.target.value)} className="field">
              <option value="all">All sections</option>
              {sections.map(s => (
                <option key={s.section_id} value={String(s.section_id)}>
                  {s.section_code}
                </option>
              ))}
            </select>
          )}
        </div>

        <SearchBar value={q} onChange={setQ} placeholder="Search name or Arid No." count={list.length} noun="student" />

        {canBulkAlert && list.length > 0 && (
          <button
            type="button"
            disabled={sendingAlert}
            onClick={handleBulkAlert}
            className="btn !min-h-11"
          >
            {sendingAlert ? 'Sending alerts…' : `Send Bulk Alert (${new Set(list.map(r => r.student_id)).size})`}
          </button>
        )}

        {alertNotice && (
          <div className="rounded-xl bg-green-50 border border-green-200 text-green-700 px-3.5 py-2.5 text-xs font-semibold">
            {alertNotice}
          </div>
        )}
        {error && <div className="card border-red-200 bg-red-50 text-sm text-red-700">{error}</div>}
        {loading && <div className="card text-sm text-gray-500 text-center">Loading shortage list…</div>}

        {!loading && !error && list.length === 0 && (
          q ? (
            <NoResults onClear={() => setQ('')} />
          ) : (
            <div className="card text-sm text-gray-500 text-center">No students below {MIN_ATTENDANCE}%.</div>
          )
        )}

        {!loading &&
          list.map(s => {
            const pctRounded = Math.round(s.pct);
            return (
              <div key={`${s.student_id}-${s.course_id}`} className="card">
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="text-sm font-bold text-gray-900">{s.full_name}</div>
                    {s.arid_no && (
                      <div className="text-xs text-gray-500 whitespace-nowrap">
                        Arid No. {s.arid_no.replace(/-/g, '\u2011')}
                      </div>
                    )}
                  </div>
                  <span className="tag tag-red">{pctRounded}%</span>
                </div>
                <div className="text-xs text-gray-500 mt-2">
                  {s.course_code} · {s.course_name}
                  {s.section_code ? ` · ${s.section_code}` : ''}
                </div>
                <div className="h-2 bg-gray-100 rounded-full overflow-hidden mt-2">
                  <div className="h-full rounded-full" style={{ width: `${Math.min(100, pctRounded)}%`, background: '#B91C1C' }} />
                </div>
                <div className="flex items-center justify-between gap-2 text-xs text-gray-500 mt-3">
                  <span>
                    {s.attended}/{s.total} classes
                  </span>
                  {s.classes_needed > 0 && (
                    <span className="font-semibold text-red-700">
                      Need {s.classes_needed} more class{s.classes_needed === 1 ? '' : 'es'} for 75%
                    </span>
                  )}
                </div>
              </div>
            );
          })}
      </div>
    </div>
  );
}
