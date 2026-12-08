import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  ArchiveSessionItem,
  CourseItem,
  SectionItem,
  SessionAttendanceDetail,
  SessionStudentAttendance,
  adminApi,
  attendanceApi,
  fmtApiTime,
  fmtIsoDate,
  mediaUrl,
} from '@/lib/api';
import { Role, Screen } from '../types';
import Header from '../components/Header';
import { CaptureGrid, captureSlotTime } from '../components/Capture';
import { Icon } from '../components/Icons';
import { NoResults, SearchBar, matches, useSticky } from '../components/Search';

interface Props {
  navigate: (s: Screen) => void;
  role: Role;
  onMenu?: () => void;
}

const STU_CHIPS = ['All', 'Present', 'Absent'] as const;
const nb = (s: string) => s.replace(/-/g, '\u2011');

export default function ClassArchive({ navigate, role, onMenu }: Props) {
  const [sections, setSections] = useState<SectionItem[]>([]);
  const [courses, setCourses] = useState<CourseItem[]>([]);
  const [sectionId, setSectionId] = useState<string>('all');
  const [courseId, setCourseId] = useState<string>('all');
  const [sessions, setSessions] = useState<ArchiveSessionItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [openId, setOpenId] = useState<number | null>(null);
  const [detail, setDetail] = useState<SessionAttendanceDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [savingAttId, setSavingAttId] = useState<number | null>(null);

  const [q, setQ] = useSticky('archive-q', '');
  const [chip, setChip] = useSticky<string>('archive-chip', 'All');
  const activeChip = STU_CHIPS.includes(chip as (typeof STU_CHIPS)[number]) ? chip : 'All';

  useEffect(() => {
    let cancelled = false;
    Promise.all([adminApi.getSections(), adminApi.getCourses()])
      .then(([secList, crsList]) => {
        if (cancelled) return;
        setSections(secList.filter(s => s.is_active));
        setCourses(crsList.filter(c => c.is_active));
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, []);

  const loadArchive = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const list = await attendanceApi.getArchive({
        section_id: sectionId !== 'all' ? Number(sectionId) : undefined,
        course_id: courseId !== 'all' ? Number(courseId) : undefined,
      });
      setSessions(list);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load class archive');
    } finally {
      setLoading(false);
    }
  }, [sectionId, courseId]);

  useEffect(() => {
    loadArchive();
  }, [loadArchive]);

  const openSession = async (sid: number) => {
    setOpenId(sid);
    setDetail(null);
    setDetailLoading(true);
    setError(null);
    try {
      const d = await attendanceApi.getSessionDetail(sid);
      setDetail(d);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load session details');
    } finally {
      setDetailLoading(false);
    }
  };

  const handleToggleAttendance = async (stu: SessionStudentAttendance) => {
    if (!detail || !detail.can_edit || savingAttId !== null) return;
    const nextStatus: 'Present' | 'Absent' = stu.final_status === 'Present' ? 'Absent' : 'Present';
    setSavingAttId(stu.attendance_id);
    setError(null);
    try {
      const updated = await attendanceApi.override(stu.attendance_id, nextStatus);
      setDetail(prev => {
        if (!prev) return prev;
        const students = prev.students.map(s =>
          s.attendance_id === updated.attendance_id
            ? { ...s, final_status: updated.final_status, is_override: updated.is_override }
            : s,
        );
        const present_count = students.filter(s => s.final_status === 'Present').length;
        return {
          ...prev,
          students,
          session: {
            ...prev.session,
            present_count,
            absent_count: students.length - present_count,
          },
        };
      });
      setSessions(prev =>
        prev.map(s => {
          if (s.session_id !== detail.session.session_id) return s;
          const delta = nextStatus === 'Present' ? 1 : -1;
          return { ...s, present_count: s.present_count + delta, absent_count: s.absent_count - delta };
        }),
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to update attendance');
    } finally {
      setSavingAttId(null);
    }
  };

  const captureByIndex = useMemo(() => {
    const map: Record<number, { url: string | null; capturedAt: string | null }> = {};
    detail?.captures.forEach(c => {
      const idx0 = Math.max(0, c.capture_index - 1);
      map[idx0] = {
        url: mediaUrl(c.annotated_image_url || c.frame_image_url || c.annotated_image_path || c.frame_image_path),
        capturedAt: c.captured_at,
      };
    });
    return map;
  }, [detail]);

  if (openId !== null) {
    const people = (detail?.students ?? []).filter(p => {
      if (!matches(q, p.full_name, p.arid_no ?? '')) return false;
      return activeChip === 'All' || p.final_status === activeChip;
    });
    const totalCaptures = Math.max(detail?.captures.length ?? 0, detail?.students[0]?.total_captures ?? 10, 10);

    return (
      <div className="pb-6">
        <Header title="Dated Lecture" onBack={() => { setOpenId(null); setDetail(null); }} />
        <div className="px-4 pt-4 space-y-4">
          {error && <div className="card border-red-200 bg-red-50 text-sm text-red-700">{error}</div>}
          {detailLoading && <div className="card text-sm text-gray-500 text-center">Loading lecture details…</div>}

          {detail && (
            <>
              <div className="card">
                <div className="text-sm font-bold text-gray-900">
                  {detail.session.course_code} · {detail.session.course_name}
                </div>
                <div className="text-xs text-gray-500 mt-1">
                  {fmtIsoDate(detail.session.session_date)} · {fmtApiTime(detail.session.scheduled_start)} · {detail.session.section_code} · {detail.session.venue_code}
                </div>
                <div className="text-xs text-gray-500">
                  {detail.session.teacher_name} · {detail.session.present_count}/{detail.session.total_students} present
                </div>
                {detail.session.schedule_remark && <span className="tag tag-amber mt-2">{detail.session.schedule_remark}</span>}
              </div>

              <div className="card">
                <div className="flex items-center justify-between gap-2 mb-2">
                  <span className="label !mb-0">Captures</span>
                  <span className="text-xs text-gray-500">
                    {detail.captures.length > 0 ? `${detail.captures.length} saved` : 'Awaiting CV captures'}
                  </span>
                </div>
                <CaptureGrid
                  seed={`sess-${detail.session.session_id}`}
                  indexes={Array.from({ length: totalCaptures }, (_, i) => i)}
                  time={i =>
                    captureByIndex[i]?.capturedAt
                      ? fmtApiTime(captureByIndex[i].capturedAt)
                      : captureSlotTime(detail.session.scheduled_start, i)
                  }
                  imageUrl={i => captureByIndex[i]?.url ?? null}
                  cols={5}
                />
              </div>

              <div className="card">
                <span className="label">Students</span>
                <SearchBar value={q} onChange={setQ} placeholder="Search name or Arid No." count={people.length} noun="student" />
                <div className="flex flex-wrap gap-2 mt-2 mb-2" role="group" aria-label="Status">
                  {STU_CHIPS.map(c => (
                    <button
                      key={c}
                      onClick={() => setChip(c)}
                      aria-pressed={activeChip === c}
                      className="min-h-11 px-3 rounded-full border text-xs font-semibold"
                      style={{
                        background: activeChip === c ? '#166534' : '#fff',
                        color: activeChip === c ? '#fff' : '#334155',
                        borderColor: activeChip === c ? '#166534' : '#CBD5E1',
                      }}
                    >
                      {c}
                    </button>
                  ))}
                </div>
                {people.length === 0 && (
                  <NoResults onClear={q || activeChip !== 'All' ? () => { setQ(''); setChip('All'); } : undefined} />
                )}
                {people.map(p => {
                  const st = p.final_status;
                  const busy = savingAttId === p.attendance_id;
                  return (
                    <div key={p.attendance_id} className="w-full min-h-16 py-2 flex items-center justify-between gap-2 border-t border-gray-100">
                      <div className="min-w-0">
                        <div className="text-sm font-semibold text-gray-900 truncate">{p.full_name}</div>
                        <div className="text-xs text-gray-500 whitespace-nowrap">
                          {p.arid_no ? `Arid No. ${nb(p.arid_no)}` : ''}
                          {` · ${p.detected_count}/${p.total_captures}`}
                          {p.is_override ? ' · Overridden' : ''}
                        </div>
                      </div>
                      {detail.can_edit ? (
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => handleToggleAttendance(p)}
                          className={`min-h-11 px-3 rounded-lg border flex items-center gap-2 flex-shrink-0 text-xs font-semibold disabled:opacity-50 ${
                            st === 'Present'
                              ? 'bg-green-50 border-green-200 text-green-700'
                              : 'bg-red-50 border-red-200 text-red-700'
                          }`}
                        >
                          <span
                            className={`w-5 h-5 rounded border flex items-center justify-center ${
                              st === 'Present' ? 'bg-primary border-primary text-white' : 'bg-white border-red-300'
                            }`}
                          >
                            {st === 'Present' && <Icon name="check" size={14} />}
                          </span>
                          {busy ? 'Saving…' : st}
                        </button>
                      ) : (
                        <span className={`tag ${st === 'Present' ? 'tag-green' : 'tag-red'}`}>{st}</span>
                      )}
                    </div>
                  );
                })}
              </div>
              {!detail.can_edit && <p className="text-xs text-gray-500 text-center">View only</p>}
            </>
          )}
        </div>
      </div>
    );
  }

  return (
    <div className="pb-6">
      <Header title="Class Archive" onBack={onMenu ? undefined : () => navigate('dashboard')} onMenu={onMenu} />
      <div className="px-4 pt-4 space-y-4">
        <div className="card grid grid-cols-2 gap-3">
          <div>
            <label className="label">Section</label>
            <select className="field" value={sectionId} onChange={e => setSectionId(e.target.value)}>
              <option value="all">All sections</option>
              {sections.map(s => (
                <option key={s.section_id} value={String(s.section_id)}>
                  {s.section_code}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="label">Course</label>
            <select className="field" value={courseId} onChange={e => setCourseId(e.target.value)}>
              <option value="all">All courses</option>
              {courses.map(c => (
                <option key={c.course_id} value={String(c.course_id)}>
                  {c.course_code}
                </option>
              ))}
            </select>
          </div>
        </div>

        <h3 className="text-xs font-bold text-gray-500 uppercase tracking-wide">Previous lectures</h3>
        {error && <div className="card border-red-200 bg-red-50 text-sm text-red-700">{error}</div>}
        {loading && <div className="card text-sm text-gray-500 text-center">Loading lectures…</div>}
        {!loading && !error && sessions.length === 0 && (
          <div className="card text-sm text-gray-500 text-center">No lectures yet.</div>
        )}
        {!loading &&
          sessions.map(r => (
            <button
              key={r.session_id}
              onClick={() => openSession(r.session_id)}
              className="card w-full text-left flex items-center justify-between gap-2 active:opacity-80"
            >
              <div className="min-w-0">
                <div className="text-sm font-bold text-gray-900">
                  {fmtIsoDate(r.session_date)} · {r.course_code}
                </div>
                <div className="text-xs text-gray-500 mt-1">
                  {fmtApiTime(r.scheduled_start)} · {r.section_code} · {r.venue_code}
                  {r.schedule_remark ? ` · ${r.schedule_remark}` : ''}
                </div>
              </div>
              <span className="tag tag-green flex-shrink-0">
                {r.present_count}/{r.total_students}
              </span>
            </button>
          ))}
      </div>
    </div>
  );
}
