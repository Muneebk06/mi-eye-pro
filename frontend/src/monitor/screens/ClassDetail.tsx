import { useEffect, useState } from 'react';
import {
  ChrDetailItem,
  fmtApiTime,
  fmtIsoDate,
  fmtRelativeTime,
  fmtTimeRange,
  reportsApi,
} from '@/lib/api';
import { Screen } from '../types';
import Header from '../components/Header';

const Item = ({ k, v }: { k: string; v: string }) => (
  <div className="flex items-start justify-between gap-4 py-2.5 border-t border-gray-100 first:border-0">
    <span className="text-xs font-semibold text-gray-500">{k}</span>
    <span className="text-sm font-semibold text-gray-900 text-right">{v}</span>
  </div>
);

const MAX = 500;
const MOD_TAG: Record<string, string> = { ready: 'tag-green', processing: 'tag-info', nodata: 'tag-blue' };

export default function ClassDetail({ navigate, sessionId }: { navigate: (s: Screen) => void; sessionId: number | null }) {
  const [detail, setDetail] = useState<ChrDetailItem | null>(null);
  const [loading, setLoading] = useState(true);
  const [text, setText] = useState('');
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    window.scrollTo(0, 0);
    if (!sessionId) {
      setLoading(false);
      return;
    }
    let cancelled = false;
    setLoading(true);
    setError(null);
    reportsApi
      .getChrDetail(sessionId)
      .then(res => {
        if (!cancelled) setDetail(res);
      })
      .catch(err => {
        if (!cancelled) setError(err instanceof Error ? err.message : 'Failed to load class detail');
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [sessionId]);

  const doSend = async () => {
    if (!detail || !text.trim() || sending) return;
    setSending(true);
    setError(null);
    try {
      const res = await reportsApi.postRemark(detail.session_id, text.trim());
      setDetail(prev =>
        prev
          ? {
              ...prev,
              director_remark_text: res.director_remark_text,
              director_remark_by: res.director_remark_by,
              director_remark_sent_at: res.director_remark_sent_at,
              director_remark_status: res.director_remark_status,
              director_remark: {
                text: res.director_remark_text,
                sent_by: res.director_remark_by,
                sent_by_name: prev.director_remark?.sent_by_name ?? 'Director',
                sent_at: res.director_remark_sent_at,
                status: res.director_remark_status,
              },
            }
          : prev,
      );
      setText('');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to send remark');
    } finally {
      setSending(false);
    }
  };

  if (!sessionId) {
    return (
      <div>
        <Header title="Class Detail" onBack={() => navigate('reports')} />
        <div className="p-4">
          <div className="card text-sm text-gray-500 text-center">No lecture selected.</div>
        </div>
      </div>
    );
  }

  const remark = detail?.director_remark ?? null;

  return (
    <div className="pb-6">
      <Header
        title={detail ? `${detail.short_name} - ${detail.section_code}` : 'Class Detail'}
        onBack={() => navigate('reports')}
      />
      <div className="px-4 pt-4 space-y-4">
        {error && <div className="card border-red-200 bg-red-50 text-sm text-red-700">{error}</div>}
        {loading && <div className="card text-sm text-gray-500 text-center">Loading class details…</div>}

        {!loading && detail && (
          <>
            <div className="card">
              <Item k="Teacher" v={detail.teacher_name} />
              <Item k="Course" v={`${detail.course_code} · ${detail.course_name}`} />
              <Item k="Date" v={fmtIsoDate(detail.session_date, true)} />
              <Item k="Venue" v={detail.venue_code} />
              <Item k="Scheduled" v={fmtTimeRange(detail.scheduled_start, detail.scheduled_end)} />
              <Item k="Status" v={detail.held_status || detail.session_state} />
              <Item k="Time In" v={detail.actual_time_in ? fmtApiTime(detail.actual_time_in) : 'Not detected'} />
              <Item k="Time Out" v={detail.actual_time_out ? fmtApiTime(detail.actual_time_out) : 'Not detected'} />
              <Item k="Late In (min)" v={detail.late_in_minutes === null ? '--' : String(Math.round(detail.late_in_minutes))} />
              <Item k="Left Early (min)" v={detail.early_out_minutes === null ? '--' : String(Math.round(detail.early_out_minutes))} />
              {detail.teacher_presence_pct !== null && (
                <Item k="Teacher Presence" v={`${Math.round(detail.teacher_presence_pct)}%`} />
              )}
              <Item
                k="Student Attendance"
                v={`${detail.attendance.present_count}/${detail.attendance.total_students} present`}
              />
              <Item k="Schedule Remarks" v={detail.schedule_remark || '--'} />
              <p className="text-xs text-gray-500 mt-3">
                Time In and Time Out come from camera detection of the teacher.
              </p>
            </div>

            {detail.chr_evidence && Object.keys(detail.chr_evidence).length > 0 && (
              <div className="card">
                <h3 className="label !mb-2">CHR Evidence Summary</h3>
                {Object.entries(detail.chr_evidence).map(([k, v]) => (
                  <Item
                    key={k}
                    k={k.replace(/_/g, ' ')}
                    v={typeof v === 'object' ? JSON.stringify(v) : String(v)}
                  />
                ))}
              </div>
            )}

            {detail.modules && detail.modules.length > 0 && (
              <div className="card space-y-2.5">
                <h3 className="label !mb-0">Class Activity Summary</h3>
                {detail.modules.map(m => (
                  <div key={m.name} className="pt-2 border-t border-gray-100 first:border-0 first:pt-0">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-sm font-bold text-gray-900">{m.name}</span>
                      <span className={`tag ${MOD_TAG[m.status] ?? 'tag-blue'}`}>{m.chip}</span>
                    </div>
                    <p className="text-xs text-gray-600 mt-1">{m.summary}</p>
                  </div>
                ))}
              </div>
            )}

            <div className="card">
              <h3 className="title-section mb-3">Remarks to teacher</h3>
              {remark ? (
                <div className="rounded-xl p-3 space-y-2" style={{ background: '#F8FAFC' }}>
                  <p className="text-sm text-gray-900 whitespace-pre-wrap break-words">{remark.text}</p>
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs text-gray-500 font-medium">
                      Sent {fmtRelativeTime(remark.sent_at)}
                    </span>
                    <span className={`tag ${remark.status === 'seen' ? 'tag-green' : 'tag-blue'}`}>
                      {remark.status === 'seen' ? 'Seen by teacher' : 'Delivered'}
                    </span>
                  </div>
                </div>
              ) : (
                <div>
                  <textarea
                    rows={3}
                    maxLength={MAX}
                    value={text}
                    disabled={sending}
                    onChange={e => setText(e.target.value)}
                    placeholder={`Write a remark for ${detail.teacher_name}`}
                    className="field py-3 min-h-[72px]"
                    aria-label="Remarks to teacher"
                  />
                  <div className="text-right text-xs text-gray-500 mt-1">
                    {text.length}/{MAX}
                  </div>
                </div>
              )}
            </div>
          </>
        )}
      </div>

      {!loading && detail && !remark && text.trim() !== '' && (
        <div
          className="sticky z-10 px-4 pt-3 pb-3 bg-gradient-to-t from-[#F8FAFC] via-[#F8FAFC] to-transparent"
          style={{ bottom: 'calc(64px + env(safe-area-inset-bottom))' }}
        >
          <button className="btn" disabled={sending} onClick={doSend}>
            {sending ? 'Sending…' : 'Send Remarks'}
          </button>
        </div>
      )}
    </div>
  );
}
