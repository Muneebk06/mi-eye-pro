import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  DisputeItem,
  StudentHistoryItem,
  attendanceApi,
  disputesApi,
  fmtApiTime,
  fmtIsoDate,
  mediaUrl,
} from '@/lib/api';
import { Screen } from '../types';
import Header from '../components/Header';
import { CaptureGrid, captureSlotTime } from '../components/Capture';

interface Props {
  navigate: (s: Screen) => void;
  selectedAttendanceId: number | null;
  setSelectedAttendanceId: (id: number | null) => void;
  courseId: number | 'all';
  setCourseId: (c: number | 'all') => void;
  onOpenDispute: (item: StudentHistoryItem) => void;
  onMenu?: () => void;
  initialTab?: 'sessions' | 'disputes';
}

export const DISPUTE_TAG = { pending: 'tag-amber', approved: 'tag-green', rejected: 'tag-red' } as const;
export const DISPUTE_LABEL = { pending: 'Pending', approved: 'Approved', rejected: 'Rejected' } as const;

const STATUS_CHIPS = ['all', 'Present', 'Absent'] as const;

export default function MySessionHistory({
  navigate,
  selectedAttendanceId,
  setSelectedAttendanceId,
  courseId,
  setCourseId,
  onOpenDispute,
  onMenu,
  initialTab,
}: Props) {
  const [tab, setTab] = useState<'sessions' | 'disputes'>(initialTab ?? 'sessions');
  const [statusFilter, setStatusFilter] = useState<'all' | 'Present' | 'Absent'>('all');
  const [history, setHistory] = useState<StudentHistoryItem[]>([]);
  const [disputes, setDisputes] = useState<DisputeItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [hist, disp] = await Promise.all([attendanceApi.getStudentHistory(), disputesApi.list()]);
      setHistory(hist);
      setDisputes(disp);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load session history');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const courses = useMemo(() => {
    const map = new Map<number, { course_id: number; course_code: string; course_name: string }>();
    history.forEach(h => {
      if (!map.has(h.course_id)) {
        map.set(h.course_id, { course_id: h.course_id, course_code: h.course_code, course_name: h.course_name });
      }
    });
    return Array.from(map.values()).sort((a, b) => a.course_code.localeCompare(b.course_code));
  }, [history]);

  const presentCount = useMemo(() => history.filter(s => s.final_status === 'Present').length, [history]);
  const attendancePct = history.length > 0 ? Math.round((presentCount / history.length) * 100) : 0;

  const selected = useMemo(
    () => history.find(s => s.attendance_id === selectedAttendanceId) ?? null,
    [history, selectedAttendanceId],
  );

  const Tags = ({ s }: { s: StudentHistoryItem }) => (
    <div className="flex flex-col items-end gap-1 flex-shrink-0">
      <span className={`tag ${s.final_status === 'Present' ? 'tag-green' : 'tag-red'}`}>{s.final_status}</span>
      {s.dispute && (
        <span className={`tag ${DISPUTE_TAG[s.dispute.status]}`}>
          Dispute {DISPUTE_LABEL[s.dispute.status]}
        </span>
      )}
    </div>
  );

  if (selected) {
    const captureByIdx = new Map<number, { url: string | null; capturedAt: string | null }>();
    selected.captures.forEach(c => {
      const idx0 = Math.max(0, c.capture_index - 1);
      captureByIdx.set(idx0, {
        url: mediaUrl(c.annotated_image_url || c.frame_image_url || c.annotated_image_path || c.frame_image_path),
        capturedAt: c.captured_at,
      });
    });

    // Normalize detected_indexes to 0-based indexes for CaptureGrid
    const rawIdx = selected.detected_indexes ?? [];
    let idx0List: number[];
    if (rawIdx.length > 0) {
      const looksOneBased = !rawIdx.includes(0) && Math.max(...rawIdx) <= selected.total_captures && Math.min(...rawIdx) >= 1;
      idx0List = looksOneBased ? rawIdx.map(i => i - 1) : rawIdx;
    } else if (selected.detected_count > 0) {
      idx0List = Array.from({ length: selected.detected_count }, (_, i) => i);
    } else {
      idx0List = [];
    }

    return (
      <div className="pb-6">
        <Header title="Session Details" onBack={() => setSelectedAttendanceId(null)} />
        <div className="px-4 pt-4 space-y-4">
          <div className="card">
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0">
                <div className="text-base font-bold text-gray-900">
                  {selected.course_code} · {selected.course_name}
                </div>
                <div className="text-sm text-gray-500 mt-1">
                  {fmtIsoDate(selected.session_date)} · {fmtApiTime(selected.scheduled_start)}
                </div>
                <div className="text-sm text-gray-500">
                  {selected.teacher_name} · {selected.venue_code}
                </div>
              </div>
              <Tags s={selected} />
            </div>
            <div className="mt-4 pt-4 border-t border-gray-100 text-sm font-semibold text-gray-900">
              Detected in {selected.detected_count} of {selected.total_captures} captures
              {selected.is_override && <span className="text-xs font-medium text-green-700 ml-2">(Updated by teacher)</span>}
            </div>
          </div>

          <div className="card">
            <span className="label">Captures where I was detected</span>
            {idx0List.length > 0 ? (
              <CaptureGrid
                seed={`att-${selected.attendance_id}`}
                indexes={idx0List}
                time={i =>
                  captureByIdx.get(i)?.capturedAt
                    ? fmtApiTime(captureByIdx.get(i)!.capturedAt)
                    : captureSlotTime(selected.scheduled_start, i)
                }
                imageUrl={i => captureByIdx.get(i)?.url ?? null}
                label="me"
              />
            ) : (
              <p className="text-sm text-gray-500">You were not detected in any capture.</p>
            )}
          </div>

          {selected.dispute && (
            <div className="card space-y-2">
              <div className="flex items-center justify-between gap-2">
                <span className="label !mb-0">Dispute</span>
                <span className={`tag ${DISPUTE_TAG[selected.dispute.status]}`}>
                  {DISPUTE_LABEL[selected.dispute.status]}
                </span>
              </div>
              <p className="text-sm text-gray-800">{selected.dispute.reason}</p>
              {selected.dispute.teacher_comment && (
                <div className="rounded-lg bg-gray-50 border border-gray-200 p-2.5 text-xs text-gray-700">
                  <span className="font-semibold text-gray-500 block">Teacher comment</span>
                  {selected.dispute.teacher_comment}
                </div>
              )}
            </div>
          )}

          {selected.final_status === 'Absent' && !selected.dispute && (
            <button onClick={() => onOpenDispute(selected)} className="btn">
              Raise Dispute
            </button>
          )}
          {selected.dispute && (
            <button onClick={() => onOpenDispute(selected)} className="btn btn-secondary">
              View dispute status
            </button>
          )}
        </div>
      </div>
    );
  }

  const list = history.filter(s => {
    if (courseId !== 'all' && s.course_id !== courseId) return false;
    if (statusFilter !== 'all' && s.final_status !== statusFilter) return false;
    return true;
  });
  const recent = list.slice(0, 3);
  const older = list.slice(3);

  const Row = ({ s }: { s: StudentHistoryItem }) => (
    <button
      onClick={() => setSelectedAttendanceId(s.attendance_id)}
      className="card w-full text-left active:opacity-80"
    >
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="title-card">
            {s.course_code} · {s.course_name}
          </div>
          <div className="text-sm text-gray-600 mt-1">
            {fmtIsoDate(s.session_date)} · {fmtApiTime(s.scheduled_start)}
          </div>
          <div className="text-sm text-gray-600">
            {s.teacher_name} · {s.venue_code} · {s.detected_count}/{s.total_captures} captures
          </div>
        </div>
        <Tags s={s} />
      </div>
    </button>
  );

  return (
    <div className="pb-6">
      <Header title="My Sessions" onMenu={onMenu} onNotifications={() => navigate('notifications')} />
      <div className="px-4 pt-4 space-y-4">
        <div className="card flex items-center justify-between">
          <div>
            <div className="text-xs text-gray-500 font-semibold">Overall attendance</div>
            <div className="text-xs text-gray-500 mt-0.5">
              {presentCount} of {history.length} sessions present
            </div>
          </div>
          <span className={`text-xl font-extrabold ${attendancePct >= 75 ? 'text-green-700' : 'text-red-700'}`}>
            {attendancePct}%
          </span>
        </div>

        <div className="grid seg grid-cols-2">
          {([['sessions', 'Sessions'], ['disputes', `My Disputes (${disputes.length})`]] as const).map(([k, l]) => (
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

        {error && <div className="card border-red-200 bg-red-50 text-sm text-red-700">{error}</div>}
        {loading && <div className="card text-sm text-gray-500 text-center">Loading sessions…</div>}

        {!loading && tab === 'sessions' && (
          <>
            <select
              value={courseId === 'all' ? 'all' : String(courseId)}
              onChange={e => setCourseId(e.target.value === 'all' ? 'all' : Number(e.target.value))}
              className="field"
            >
              <option value="all">All courses</option>
              {courses.map(c => (
                <option key={c.course_id} value={String(c.course_id)}>
                  {c.course_code} · {c.course_name}
                </option>
              ))}
            </select>

            <div className="flex flex-wrap gap-2" role="group" aria-label="Filter by status">
              {STATUS_CHIPS.map(st => (
                <button
                  key={st}
                  onClick={() => setStatusFilter(st)}
                  className="min-h-10 px-3.5 rounded-full border text-xs font-semibold"
                  style={{
                    background: statusFilter === st ? '#166534' : '#fff',
                    color: statusFilter === st ? '#fff' : '#334155',
                    borderColor: statusFilter === st ? '#166534' : '#CBD5E1',
                  }}
                >
                  {st === 'all' ? 'All' : st}
                </button>
              ))}
            </div>

            {list.length === 0 && <div className="card text-sm text-gray-500 text-center">No matching sessions.</div>}
            {recent.length > 0 && (
              <div className="space-y-2">
                <h3 className="text-xs font-bold text-gray-500 uppercase tracking-wide">Most recent</h3>
                {recent.map(s => (
                  <Row key={s.attendance_id} s={s} />
                ))}
              </div>
            )}
            {older.length > 0 && (
              <div className="space-y-2">
                <h3 className="text-xs font-bold text-gray-500 uppercase tracking-wide">Earlier</h3>
                {older.map(s => (
                  <Row key={s.attendance_id} s={s} />
                ))}
              </div>
            )}
          </>
        )}

        {!loading && tab === 'disputes' && (
          <div className="space-y-2">
            {disputes.length === 0 && (
              <div className="card text-sm text-gray-500 text-center">You have not raised any disputes.</div>
            )}
            {disputes.map(d => (
              <button
                key={d.dispute_id}
                onClick={() => {
                  const rec = history.find(h => h.attendance_id === d.attendance_id);
                  if (rec) {
                    onOpenDispute(rec);
                  } else {
                    setSelectedAttendanceId(d.attendance_id);
                    navigate('raiseDispute');
                  }
                }}
                className="card w-full text-left active:opacity-80"
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="text-sm font-bold text-gray-900">
                      {d.course_code} · {d.course_name}
                    </div>
                    <div className="text-xs text-gray-500 mt-1">
                      {fmtIsoDate(d.session_date)} · {fmtApiTime(d.scheduled_start)} · {d.venue_code}
                    </div>
                    <div className="text-xs text-gray-600 mt-2 line-clamp-2">{d.reason}</div>
                    {d.teacher_comment && (
                      <div className="text-xs text-gray-500 mt-1">Teacher: {d.teacher_comment}</div>
                    )}
                  </div>
                  <span className={`tag flex-shrink-0 ${DISPUTE_TAG[d.status]}`}>{DISPUTE_LABEL[d.status]}</span>
                </div>
              </button>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
