import { useEffect, useLayoutEffect, useMemo, useState } from 'react';
import {
  StudentAttendanceSummary,
  StudentHistoryItem,
  attendanceApi,
  fmtApiTime,
  fmtIsoDate,
} from '@/lib/api';
import { Screen } from '../types';
import { RANGES, attScroll, pctColor, rangeDateFrom } from './AdminAttendance';
import Header from '../components/Header';
import Bar from '../components/Bar';
import { useSticky } from '../components/Search';

interface Props {
  navigate: (s: Screen) => void;
  studentId: number | null;
}

export default function StudentAttendanceDetail({ navigate, studentId }: Props) {
  const [course, setCourse] = useSticky(`sad-course-${studentId ?? 'none'}`, '');
  const [range, setRange] = useSticky(`sad-range-${studentId ?? 'none'}`, '');
  const [summary, setSummary] = useState<StudentAttendanceSummary | null>(null);
  const [history, setHistory] = useState<StudentHistoryItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useLayoutEffect(() => {
    window.scrollTo(0, 0);
  }, [studentId]);

  const back = () => {
    attScroll.restore = true;
    navigate('attendance');
  };

  useEffect(() => {
    if (!studentId) {
      setLoading(false);
      return;
    }
    let cancelled = false;
    setLoading(true);
    setError(null);
    Promise.all([
      attendanceApi.getStudentSummary(studentId),
      attendanceApi.getStudentHistory({ student_id: studentId }),
    ])
      .then(([sum, hist]) => {
        if (cancelled) return;
        setSummary(sum);
        setHistory(hist);
      })
      .catch(err => {
        if (!cancelled) setError(err instanceof Error ? err.message : 'Failed to load student attendance');
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [studentId]);

  const filteredHistory = useMemo(() => {
    const from = rangeDateFrom(range);
    return history.filter(a => (!course || a.course_code === course) && (!from || a.session_date >= from));
  }, [history, course, range]);

  if (!studentId) {
    return (
      <div>
        <Header title="Student Attendance" onBack={back} />
        <div className="p-4">
          <div className="card text-sm text-gray-500 text-center">No student selected.</div>
        </div>
      </div>
    );
  }

  const overallPct = Math.round(summary?.overall.pct ?? 0);

  return (
    <div className="pb-6">
      <Header title="Student Attendance" onBack={back} />
      <div className="px-4 pt-4 space-y-4">
        {error && <div className="card border-red-200 bg-red-50 text-sm text-red-700">{error}</div>}
        {loading && <div className="card text-sm text-gray-500 text-center">Loading student details…</div>}

        {!loading && summary && (
          <>
            <div className="card text-center">
              <div className="text-base font-bold text-gray-900">{summary.full_name}</div>
              <div className="text-xs text-gray-500 whitespace-nowrap">
                {[summary.arid_no, summary.section_code].filter(Boolean).join(' · ')}
              </div>
              <div className="text-5xl font-bold mt-3" style={{ color: pctColor(overallPct) }}>
                {overallPct}%
              </div>
              <div className="text-xs text-gray-500 mt-1">
                attended {summary.overall.attended} of {summary.overall.total} classes
              </div>
            </div>

            <div className="card space-y-3">
              <h3 className="label !mb-0">By course</h3>
              {summary.courses.length === 0 && (
                <div className="text-sm text-gray-500">No attendance recorded yet.</div>
              )}
              {summary.courses.map(c => {
                const pctRounded = Math.round(c.pct);
                return (
                  <div key={c.course_id}>
                    <div className="flex items-center justify-between text-sm mb-1.5">
                      <span className="font-semibold text-gray-900">
                        {c.course_code} · {c.course_name}
                      </span>
                      <span className="font-bold" style={{ color: pctColor(pctRounded) }}>
                        {pctRounded}%
                      </span>
                    </div>
                    <Bar value={pctRounded} />
                    <div className="text-xs text-gray-500 mt-1">
                      attended {c.attended} of {c.total} classes
                    </div>
                  </div>
                );
              })}
            </div>

            <div>
              <h3 className="title-section mb-2">Lecture history</h3>
              <div className="grid grid-cols-2 gap-2 mb-3">
                <select className="field" aria-label="Course" value={course} onChange={e => setCourse(e.target.value)}>
                  <option value="">All courses</option>
                  {summary.courses.map(c => (
                    <option key={c.course_id} value={c.course_code}>
                      {c.course_code}
                    </option>
                  ))}
                </select>
                <select className="field" aria-label="Date range" value={range} onChange={e => setRange(e.target.value)}>
                  <option value="">All dates</option>
                  {RANGES.map(r => (
                    <option key={r} value={r}>
                      {r}
                    </option>
                  ))}
                </select>
              </div>
              <div className="space-y-2">
                {filteredHistory.length === 0 && (
                  <div className="card text-center text-sm text-gray-500">No lectures in this range</div>
                )}
                {filteredHistory.map(a => (
                  <div key={a.attendance_id} className="card !py-3 flex items-center gap-3">
                    <div className="min-w-0 flex-1">
                      <div className="text-sm font-semibold text-gray-900">
                        {fmtIsoDate(a.session_date)} · {fmtApiTime(a.scheduled_start)}
                      </div>
                      <div className="text-xs text-gray-500">
                        {a.short_name} ({a.course_code}) · {a.venue_code}
                      </div>
                      <div className="text-xs text-gray-500">
                        Detected in {a.detected_count} of {a.total_captures}
                        {a.is_override ? ' · Overridden' : ''}
                      </div>
                    </div>
                    <span className={`tag ${a.final_status === 'Present' ? 'tag-green' : 'tag-red'}`}>
                      {a.final_status}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
