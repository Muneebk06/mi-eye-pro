import { useCallback, useEffect, useState } from 'react';
import {
  DisputeItem,
  disputesApi,
  fmtApiTime,
  fmtIsoDate,
  mediaUrl,
} from '@/lib/api';
import { Screen } from '../types';
import Header from '../components/Header';
import { Icon } from '../components/Icons';
import { CaptureGrid, captureSlotTime } from '../components/Capture';
import { DISPUTE_LABEL, DISPUTE_TAG } from './MySessionHistory';

interface Props {
  navigate: (s: Screen) => void;
  onMenu: () => void;
  onDecided?: () => void;
}

export default function DisputeManagement({ navigate, onMenu, onDecided }: Props) {
  const [tab, setTab] = useState<'pending' | 'past'>('pending');
  const [disputes, setDisputes] = useState<DisputeItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [comments, setComments] = useState<Record<number, string>>({});
  const [commentErrId, setCommentErrId] = useState<number | null>(null);
  const [busyId, setBusyId] = useState<number | null>(null);
  const [evidence, setEvidence] = useState<DisputeItem | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const list = await disputesApi.list();
      setDisputes(list);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load disputes');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const pending = disputes.filter(d => d.status === 'pending');
  const past = disputes.filter(d => d.status !== 'pending');
  const list = tab === 'pending' ? pending : past;

  const decide = async (d: DisputeItem, decision: 'approved' | 'rejected') => {
    const c = (comments[d.dispute_id] ?? '').trim();
    if (decision === 'rejected' && !c) {
      setCommentErrId(d.dispute_id);
      return;
    }
    setCommentErrId(null);
    setBusyId(d.dispute_id);
    setError(null);
    try {
      const updated = await disputesApi.decide(d.dispute_id, decision, c);
      setDisputes(prev => prev.map(x => (x.dispute_id === updated.dispute_id ? updated : x)));
      onDecided?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to save decision');
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div className="pb-6">
      <Header title="Disputes" onMenu={onMenu} onNotifications={() => navigate('notifications')} />
      <div className="px-4 pt-4 space-y-3">
        <div className="grid seg grid-cols-2">
          {([['pending', `Pending (${pending.length})`], ['past', `Decided (${past.length})`]] as const).map(([k, l]) => (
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
        {loading && <div className="card text-sm text-gray-500 text-center">Loading disputes…</div>}

        {!loading && list.length === 0 && (
          <div className="card text-sm text-gray-500 text-center">
            {tab === 'pending' ? 'No pending disputes.' : 'No decided disputes yet.'}
          </div>
        )}

        {!loading &&
          list.map(d => {
            const imgUrl = d.evidence_photo_url ? mediaUrl(d.evidence_photo_url) : null;
            return (
              <div key={d.dispute_id} className="card space-y-2.5">
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <div className="text-sm font-bold text-gray-900">{d.student_name}</div>
                    {d.arid_no && <div className="text-xs text-gray-500 mt-0.5">Arid No. {d.arid_no}</div>}
                    <div className="text-xs text-gray-500 mt-1">
                      {d.course_code} · {d.course_name}
                    </div>
                    <div className="text-xs text-gray-500">
                      {fmtIsoDate(d.session_date)} · {fmtApiTime(d.scheduled_start)} · {d.venue_code}
                    </div>
                  </div>
                  <div className="flex items-center gap-2 flex-shrink-0">
                    {d.status !== 'pending' && <span className={`tag ${DISPUTE_TAG[d.status]}`}>{DISPUTE_LABEL[d.status]}</span>}
                    <button
                      type="button"
                      onClick={() => setEvidence(d)}
                      aria-label={`View evidence for ${d.student_name}`}
                      className="w-10 h-10 rounded-full bg-green-50 text-primary flex items-center justify-center flex-shrink-0"
                    >
                      <Icon name="info" size={20} />
                    </button>
                  </div>
                </div>

                <div className="rounded-lg bg-gray-50 border border-gray-100 p-2.5 text-xs text-gray-800">
                  <span className="font-semibold text-gray-500 block mb-0.5">Student reason</span>
                  {d.reason}
                </div>

                {imgUrl && (
                  <img
                    src={imgUrl}
                    alt={`Evidence from ${d.student_name}`}
                    className="rounded-xl border border-gray-200 max-h-48 w-full object-cover cursor-pointer"
                    onClick={() => setEvidence(d)}
                  />
                )}

                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-semibold text-gray-600">
                    Detected {d.detected_count}/{d.total_captures}
                  </span>
                  {d.has_photo && <span className="tag tag-blue">Photo attached</span>}
                </div>

                {d.status === 'pending' ? (
                  <>
                    <textarea
                      rows={2}
                      maxLength={500}
                      value={comments[d.dispute_id] ?? ''}
                      onChange={e => {
                        setComments(p => ({ ...p, [d.dispute_id]: e.target.value }));
                        if (commentErrId === d.dispute_id) setCommentErrId(null);
                      }}
                      className="field py-2 min-h-16"
                      placeholder="Teacher comment (required to reject)"
                    />
                    {commentErrId === d.dispute_id && (
                      <p className="text-xs text-red-700 font-semibold">Comment required to reject.</p>
                    )}
                    <div className="grid grid-cols-2 gap-2">
                      <button
                        type="button"
                        disabled={busyId === d.dispute_id}
                        onClick={() => decide(d, 'rejected')}
                        className="btn btn-danger !min-h-10"
                      >
                        Reject
                      </button>
                      <button
                        type="button"
                        disabled={busyId === d.dispute_id}
                        onClick={() => decide(d, 'approved')}
                        className="btn !min-h-10"
                      >
                        Approve
                      </button>
                    </div>
                  </>
                ) : (
                  <div className="rounded-lg bg-gray-50 border border-gray-200 p-2.5 text-xs text-gray-700">
                    <span className="font-semibold text-gray-500 block">Teacher comment</span>
                    {d.teacher_comment || 'No comment provided.'}
                  </div>
                )}
              </div>
            );
          })}
      </div>

      {evidence && (() => {
        const rawIdx = evidence.detected_indexes ?? [];
        const looksOneBased =
          rawIdx.length > 0 && !rawIdx.includes(0) && Math.max(...rawIdx) <= evidence.total_captures && Math.min(...rawIdx) >= 1;
        const idx0 =
          rawIdx.length > 0
            ? looksOneBased
              ? rawIdx.map(i => i - 1)
              : rawIdx
            : Array.from({ length: evidence.detected_count }, (_, i) => i);
        const evImg = evidence.evidence_photo_url ? mediaUrl(evidence.evidence_photo_url) : null;

        return (
          <div
            className="review-sheet fixed inset-0 z-50 bg-gray-900/50 flex items-end justify-center"
            role="dialog"
            aria-modal="true"
            aria-label="Evidence frames"
          >
            <button className="absolute inset-0" onClick={() => setEvidence(null)} aria-label="Close evidence" />
            <div className="relative bg-white rounded-t-2xl w-full max-w-[430px] p-4 pb-6 max-h-[85vh] overflow-y-auto space-y-3">
              <div className="flex items-center justify-between gap-2">
                <div>
                  <div className="text-sm font-bold text-gray-900">{evidence.student_name}</div>
                  <div className="text-xs text-gray-500">
                    Detected {evidence.detected_count}/{evidence.total_captures} captures
                  </div>
                </div>
                <button
                  className="w-10 h-10 rounded-full bg-gray-100 text-gray-600"
                  onClick={() => setEvidence(null)}
                  aria-label="Close"
                >
                  ×
                </button>
              </div>
              {evImg && (
                <div>
                  <span className="label">Uploaded evidence photo</span>
                  <img src={evImg} alt="Uploaded evidence" className="rounded-xl border border-gray-200 w-full max-h-64 object-cover" />
                </div>
              )}
              <div>
                <span className="label">Detected captures</span>
                {idx0.length > 0 ? (
                  <CaptureGrid
                    seed={`disp-${evidence.dispute_id}`}
                    indexes={idx0}
                    time={i => captureSlotTime(evidence.scheduled_start, i)}
                    label="s"
                    square
                  />
                ) : (
                  <div className="text-sm text-gray-500 py-2">No capture detections recorded.</div>
                )}
              </div>
            </div>
          </div>
        );
      })()}
    </div>
  );
}
