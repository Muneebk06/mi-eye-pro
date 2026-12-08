import { useCallback, useEffect, useState } from 'react';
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
import { DISPUTE_LABEL, DISPUTE_TAG } from './MySessionHistory';

interface Props {
  navigate: (s: Screen) => void;
  attendanceId: number | null;
  initialRecord?: StudentHistoryItem | null;
  onSubmitted?: () => void;
}

function Tracker({ status, comment }: { status: 'pending' | 'approved' | 'rejected'; comment: string | null }) {
  const decided = status !== 'pending';
  const steps = [
    { label: 'Submitted', state: 'done' },
    { label: 'Under Teacher Review', state: decided ? 'done' : 'active' },
    {
      label: decided ? (status === 'approved' ? 'Approved' : 'Rejected') : 'Approved / Rejected',
      state: decided ? (status === 'approved' ? 'ok' : 'bad') : 'todo',
    },
  ];
  const color = (s: string) => (s === 'bad' ? '#B91C1C' : s === 'todo' ? '#CBD5E1' : s === 'active' ? '#D97706' : '#166534');
  return (
    <div className="card">
      <span className="label">Dispute status</span>
      {steps.map((s, i) => (
        <div key={s.label} className="flex gap-3">
          <div className="flex flex-col items-center">
            <div
              className="w-5 h-5 rounded-full flex items-center justify-center text-[11px] text-white font-bold"
              style={{ background: color(s.state) }}
            >
              {s.state === 'todo' ? '' : s.state === 'bad' ? '✕' : s.state === 'active' ? '•' : '✓'}
            </div>
            {i < steps.length - 1 && (
              <div className="w-0.5 h-6" style={{ background: color(steps[i + 1].state === 'todo' ? 'todo' : 'done') }} />
            )}
          </div>
          <div className="text-sm pb-4 font-semibold" style={{ color: s.state === 'todo' ? '#64748B' : '#111827' }}>
            {s.label}
          </div>
        </div>
      ))}
      {decided && (
        <div className="rounded-xl p-3 mt-1" style={{ background: status === 'approved' ? '#F0FDF4' : '#FEE2E2' }}>
          <div className="text-xs font-bold text-gray-500">Teacher&apos;s comment</div>
          <p className="text-sm text-gray-800 mt-1">{comment || 'No comment provided.'}</p>
          {status === 'approved' && (
            <p className="text-xs font-bold text-green-700 mt-2">Your attendance for this session is now Present.</p>
          )}
        </div>
      )}
    </div>
  );
}

export default function RaiseDispute({ navigate, attendanceId, initialRecord, onSubmitted }: Props) {
  const [record, setRecord] = useState<StudentHistoryItem | null>(initialRecord ?? null);
  const [disputes, setDisputes] = useState<DisputeItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [reason, setReason] = useState('');
  const [photoFile, setPhotoFile] = useState<File | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const back = () => navigate('mySessionHistory');

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [hist, dispList] = await Promise.all([attendanceApi.getStudentHistory(), disputesApi.list()]);
      setDisputes(dispList);
      if (attendanceId !== null) {
        const found = hist.find(h => h.attendance_id === attendanceId) ?? null;
        setRecord(found);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load dispute details');
    } finally {
      setLoading(false);
    }
  }, [attendanceId]);

  useEffect(() => {
    load();
  }, [load]);

  const activeDispute = record
    ? disputes.find(d => d.attendance_id === record.attendance_id) ?? null
    : attendanceId !== null
    ? disputes.find(d => d.attendance_id === attendanceId) ?? null
    : null;

  const handleSubmit = async () => {
    if (!record || !reason.trim() || submitting) return;
    setSubmitting(true);
    setError(null);
    try {
      const created = await disputesApi.create(record.attendance_id, reason.trim(), photoFile);
      setDisputes(prev => [created, ...prev.filter(d => d.dispute_id !== created.dispute_id)]);
      setReason('');
      setPhotoFile(null);
      onSubmitted?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to submit dispute');
    } finally {
      setSubmitting(false);
    }
  };

  if (loading && !record) {
    return (
      <div className="pb-6">
        <Header title="Raise Dispute" onBack={back} />
        <div className="px-4 pt-4">
          <div className="card text-sm text-gray-500 text-center">Loading…</div>
        </div>
      </div>
    );
  }

  if (!record) {
    return (
      <div className="pb-6">
        <Header title="My Disputes" onBack={back} />
        <div className="px-4 pt-4 space-y-3">
          {error && <div className="card border-red-200 bg-red-50 text-sm text-red-700">{error}</div>}
          <div className="card text-sm text-gray-600">
            Select an Absent session from <b>My Sessions</b> to raise a new dispute.
          </div>
          <button onClick={back} className="btn">
            Back to My Sessions
          </button>
          {disputes.length > 0 && (
            <div className="space-y-2 pt-2">
              <h3 className="text-xs font-bold text-gray-500 uppercase tracking-wide">Dispute history</h3>
              {disputes.map(d => (
                <div key={d.dispute_id} className="card">
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <div className="text-sm font-bold text-gray-900">
                        {d.course_code} · {d.course_name}
                      </div>
                      <div className="text-xs text-gray-500 mt-1">
                        {fmtIsoDate(d.session_date)} · {fmtApiTime(d.scheduled_start)}
                      </div>
                      <p className="text-xs text-gray-700 mt-2">{d.reason}</p>
                    </div>
                    <span className={`tag ${DISPUTE_TAG[d.status]}`}>{DISPUTE_LABEL[d.status]}</span>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    );
  }

  const captureByIdx = new Map<number, { url: string | null; capturedAt: string | null }>();
  record.captures.forEach(c => {
    const idx0 = Math.max(0, c.capture_index - 1);
    captureByIdx.set(idx0, {
      url: mediaUrl(c.annotated_image_url || c.frame_image_url || c.annotated_image_path || c.frame_image_path),
      capturedAt: c.captured_at,
    });
  });

  const rawIdx = record.detected_indexes ?? [];
  let idx0List: number[];
  if (rawIdx.length > 0) {
    const looksOneBased = !rawIdx.includes(0) && Math.max(...rawIdx) <= record.total_captures && Math.min(...rawIdx) >= 1;
    idx0List = looksOneBased ? rawIdx.map(i => i - 1) : rawIdx;
  } else if (record.detected_count > 0) {
    idx0List = Array.from({ length: record.detected_count }, (_, i) => i);
  } else {
    idx0List = [];
  }

  const evidenceImgUrl = activeDispute?.evidence_photo_url ? mediaUrl(activeDispute.evidence_photo_url) : null;

  return (
    <div className="pb-6">
      <Header title={activeDispute ? 'My Dispute' : 'Raise Dispute'} onBack={back} />
      <div className="px-4 pt-4 space-y-4">
        {error && <div className="card border-red-200 bg-red-50 text-sm text-red-700">{error}</div>}

        <div className="card">
          <div className="flex items-start justify-between gap-2">
            <div>
              <div className="text-sm font-bold text-gray-900">
                {record.course_code} · {record.course_name}
              </div>
              <div className="text-xs text-gray-500 mt-1">
                {fmtIsoDate(record.session_date)} · {fmtApiTime(record.scheduled_start)} · {record.venue_code}
              </div>
              <div className="text-xs text-gray-500">{record.teacher_name}</div>
            </div>
            <span className={`tag ${record.final_status === 'Present' ? 'tag-green' : 'tag-red'}`}>
              {record.final_status}
            </span>
          </div>
          <div className="mt-3 pt-3 border-t border-gray-100 text-sm font-semibold text-gray-900">
            Detected in {record.detected_count} of {record.total_captures} captures
          </div>
          <div className="mt-3">
            {idx0List.length > 0 ? (
              <CaptureGrid
                seed={`att-${record.attendance_id}`}
                indexes={idx0List}
                time={i =>
                  captureByIdx.get(i)?.capturedAt
                    ? fmtApiTime(captureByIdx.get(i)!.capturedAt)
                    : captureSlotTime(record.scheduled_start, i)
                }
                imageUrl={i => captureByIdx.get(i)?.url ?? null}
                label="me"
              />
            ) : (
              <p className="text-sm text-gray-500">No captures detected you.</p>
            )}
          </div>
        </div>

        {activeDispute ? (
          <>
            <div className="card space-y-2">
              <span className="label">Your reason</span>
              <p className="text-sm text-gray-800">{activeDispute.reason}</p>
              {evidenceImgUrl && (
                <img
                  src={evidenceImgUrl}
                  alt="Dispute evidence"
                  className="mt-2 rounded-xl border border-gray-200 max-h-56 w-full object-cover"
                />
              )}
              {activeDispute.has_photo && !evidenceImgUrl && (
                <p className="text-xs text-green-700 font-semibold mt-2">Photo attached</p>
              )}
            </div>
            <Tracker status={activeDispute.status} comment={activeDispute.teacher_comment} />
          </>
        ) : (
          <>
            <div className="card space-y-4">
              <div>
                <label className="label">Reason (required)</label>
                <textarea
                  value={reason}
                  onChange={e => setReason(e.target.value)}
                  maxLength={500}
                  rows={3}
                  placeholder="Briefly explain why you were present"
                  className="field py-3"
                />
              </div>
              <div>
                <span className="label">Photo (optional)</span>
                <label className="field flex items-center justify-between text-gray-500 cursor-pointer">
                  <span className="truncate">{photoFile ? photoFile.name : 'Attach a photo'}</span>
                  {photoFile && (
                    <span
                      role="button"
                      onClick={e => {
                        e.preventDefault();
                        setPhotoFile(null);
                      }}
                      className="text-xs font-semibold text-red-600 ml-2"
                    >
                      Remove
                    </span>
                  )}
                  <input
                    type="file"
                    accept="image/*"
                    className="hidden"
                    onChange={e => setPhotoFile(e.target.files?.[0] ?? null)}
                  />
                </label>
              </div>
            </div>
            <button disabled={!reason.trim() || submitting} onClick={handleSubmit} className="btn">
              {submitting ? 'Submitting…' : 'Submit Dispute'}
            </button>
          </>
        )}
      </div>
    </div>
  );
}
