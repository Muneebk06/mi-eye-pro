import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AiJobItem,
  AiStatusResponse,
  AiVideoMode,
  CameraItem,
  ScheduleSessionItem,
  VenueItem,
  adminApi,
  aiApi,
  fmtApiTime,
  fmtIsoDate,
  fmtRelativeTime,
  liveCameraUrl,
  scheduleApi,
} from '@/lib/api';
import { Screen } from '../types';
import Header from '../components/Header';

const POSITIONS = ['Front', 'Back', 'Gate'] as const;
type CamPos = (typeof POSITIONS)[number];

const VIDEO_MODES: { value: AiVideoMode; label: string }[] = [
  { value: 'all', label: 'Full Pipeline (All)' },
  { value: 'attendance', label: 'Attendance (10 Captures)' },
  { value: 'teacher_chr', label: 'Teacher CHR' },
  { value: 'activity', label: 'Activity (Phone + Sitting)' },
  { value: 'teacher_tracking', label: 'Teacher Tracking' },
];

const JOB_TAG: Record<AiJobItem['status'], string> = {
  queued: 'tag-amber',
  running: 'tag-info',
  completed: 'tag-green',
  failed: 'tag-red',
};

function summarizeJobResult(job: AiJobItem): string | null {
  const r = job.result;
  if (!r) return null;

  if (job.task_type === 'gate_video') {
    const matched = r.gate_students_matched ?? 0;
    const gateNew = r.gate_entries_created ?? 0;
    const bunks = r.bunk_alerts_created ?? 0;
    return `Matched ${matched} student(s) · ${gateNew} gate entry · ${bunks} bunk alert(s)`;
  }

  if (job.task_type === 'extract_embeddings') {
    return `Processed ${r.processed ?? 0} photo(s) (${r.model_name ?? 'ArcFace512'})`;
  }

  const parts: string[] = [];
  const att = r.attendance as Record<string, unknown> | undefined;
  const chr = r.teacher_chr as Record<string, unknown> | undefined;
  const act = r.activity as Record<string, unknown> | undefined;
  const tt = r.teacher_tracking as Record<string, unknown> | undefined;

  if (att) {
    parts.push(`Captures ${att.captures_saved ?? 0} (${att.present_count ?? 0}/${att.roster_size ?? 0} Present)`);
  }
  if (chr && chr.held_status) {
    parts.push(`CHR: ${chr.held_status}`);
  }
  if (act) {
    parts.push(`Mobile: ${act.mobile_user_count ?? 0} · Sitting: ${Math.round(Number(act.sitting_good_pct ?? 0))}%`);
  }
  if (tt) {
    parts.push(`Board: ${Math.round(Number(tt.board_usage_pct ?? 0))}%`);
  }
  return parts.length > 0 ? parts.join(' · ') : null;
}

export default function CameraManagement({ navigate }: { navigate: (s: Screen) => void }) {
  const [cams, setCams] = useState<CameraItem[]>([]);
  const [venues, setVenues] = useState<VenueItem[]>([]);
  const [sessions, setSessions] = useState<ScheduleSessionItem[]>([]);
  const [aiStatus, setAiStatus] = useState<AiStatusResponse | null>(null);
  const [loading, setLoading] = useState(true);

  // Camera CRUD form state
  const [editing, setEditing] = useState<CameraItem | 'new' | null>(null);
  const [venueId, setVenueId] = useState('');
  const [position, setPosition] = useState<CamPos>('Front');
  const [streamUrl, setStreamUrl] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [removing, setRemoving] = useState<CameraItem | null>(null);
  const [deleting, setDeleting] = useState(false);

  // Live camera controls
  const [liveBusyCamId, setLiveBusyCamId] = useState<number | null>(null);
  const [previewCams, setPreviewCams] = useState<Record<number, number>>({});

  // AI Video Processing panel state
  const [runnerTab, setRunnerTab] = useState<'session' | 'gate'>('session');
  const [selectedSessionId, setSelectedSessionId] = useState('');
  const [selectedMode, setSelectedMode] = useState<AiVideoMode>('all');
  const [sessionVideoFile, setSessionVideoFile] = useState<File | null>(null);
  const [gateCameraId, setGateCameraId] = useState('');
  const [gateCheckDate, setGateCheckDate] = useState(() => new Date().toISOString().slice(0, 10));
  const [gateVideoFile, setGateVideoFile] = useState<File | null>(null);
  const [submittingJob, setSubmittingJob] = useState(false);
  const [activeJob, setActiveJob] = useState<AiJobItem | null>(null);
  const [runnerError, setRunnerError] = useState('');
  const sessionFileRef = useRef<HTMLInputElement>(null);
  const gateFileRef = useRef<HTMLInputElement>(null);

  const loadStatus = useCallback(async () => {
    try {
      const st = await aiApi.getStatus();
      setAiStatus(st);
    } catch {
      // non-fatal
    }
  }, []);

  const load = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const [camList, venueList, sessList, st] = await Promise.all([
        adminApi.getCameras(),
        adminApi.getVenues(),
        scheduleApi.getSessions().catch(() => []),
        aiApi.getStatus().catch(() => null),
      ]);
      setCams(camList);
      setVenues(venueList.filter(v => v.is_active && v.venue_type.toLowerCase() !== 'online'));
      const physicalSessions = sessList
        .filter(s => !s.is_online && s.session_state !== 'Cancelled')
        .sort((a, b) => b.session_date.localeCompare(a.session_date) || b.scheduled_start.localeCompare(a.scheduled_start));
      setSessions(physicalSessions);
      setSelectedSessionId(prev => prev || (physicalSessions[0] ? String(physicalSessions[0].session_id) : ''));
      if (st) setAiStatus(st);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load cameras');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  // Poll active AI job every 2s until completed/failed
  useEffect(() => {
    const hasRunningInList = aiStatus?.recent_jobs.some(j => j.status === 'queued' || j.status === 'running') ?? false;
    const activePending = activeJob && (activeJob.status === 'queued' || activeJob.status === 'running');
    if (!activePending && !hasRunningInList) return;

    let cancelled = false;
    const timer = setInterval(async () => {
      try {
        if (activeJob && (activeJob.status === 'queued' || activeJob.status === 'running')) {
          const updated = await aiApi.getJob(activeJob.job_id);
          if (!cancelled) setActiveJob(updated);
        }
        const st = await aiApi.getStatus();
        if (!cancelled) setAiStatus(st);
      } catch {
        // ignore transient polling errors
      }
    }, 2000);

    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [activeJob, aiStatus]);

  const activeCameraSet = useMemo(() => new Set(aiStatus?.active_camera_ids ?? []), [aiStatus]);
  const gateCameras = useMemo(
    () => cams.filter(c => c.position.toLowerCase() === 'gate' || c.venue_type.toLowerCase() === 'gate'),
    [cams],
  );

  const begin = (c: CameraItem | 'new') => {
    setEditing(c);
    setError('');
    if (c === 'new') {
      setVenueId('');
      setPosition('Front');
      setStreamUrl('');
    } else {
      setVenueId(String(c.venue_id));
      const pos = POSITIONS.includes(c.position as CamPos) ? (c.position as CamPos) : 'Front';
      setPosition(pos);
      setStreamUrl(c.stream_url ?? '');
    }
  };

  const save = async () => {
    if (!venueId) {
      setError('Venue is required.');
      return;
    }
    if (!editing || saving) return;
    setSaving(true);
    setError('');
    try {
      if (editing === 'new') {
        await adminApi.createCamera({
          venue_id: Number(venueId),
          position,
          stream_url: streamUrl.trim() || null,
          is_active: true,
        });
      } else {
        await adminApi.updateCamera(editing.camera_id, {
          venue_id: Number(venueId),
          position,
          stream_url: streamUrl.trim() || null,
        });
      }
      setEditing(null);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to save camera');
    } finally {
      setSaving(false);
    }
  };

  const confirmRemove = async () => {
    if (!removing || deleting) return;
    setDeleting(true);
    setError('');
    try {
      if (activeCameraSet.has(removing.camera_id)) {
        await aiApi.stopLive(removing.camera_id).catch(() => {});
      }
      await adminApi.deleteCamera(removing.camera_id);
      setCams(prev => prev.filter(x => x.camera_id !== removing.camera_id));
      setRemoving(null);
      await loadStatus();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to remove camera');
    } finally {
      setDeleting(false);
    }
  };

  const handleToggleLive = async (cam: CameraItem) => {
    if (liveBusyCamId !== null) return;
    setLiveBusyCamId(cam.camera_id);
    setError('');
    const isLive = activeCameraSet.has(cam.camera_id);
    try {
      if (isLive) {
        await aiApi.stopLive(cam.camera_id);
        setPreviewCams(prev => {
          const next = { ...prev };
          delete next[cam.camera_id];
          return next;
        });
      } else {
        await aiApi.startLive(cam.camera_id);
        setPreviewCams(prev => ({ ...prev, [cam.camera_id]: Date.now() }));
      }
      await loadStatus();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to toggle live camera stream');
    } finally {
      setLiveBusyCamId(null);
    }
  };

  const togglePreview = (cameraId: number) => {
    setPreviewCams(prev => {
      if (prev[cameraId]) {
        const next = { ...prev };
        delete next[cameraId];
        return next;
      }
      return { ...prev, [cameraId]: Date.now() };
    });
  };

  const handleRunSessionVideo = async () => {
    if (!selectedSessionId || !sessionVideoFile || submittingJob) return;
    setSubmittingJob(true);
    setRunnerError('');
    try {
      const queued = await aiApi.processSessionVideo(Number(selectedSessionId), sessionVideoFile, selectedMode);
      const job = await aiApi.getJob(queued.job_id);
      setActiveJob(job);
      setSessionVideoFile(null);
      if (sessionFileRef.current) sessionFileRef.current.value = '';
      await loadStatus();
    } catch (err) {
      setRunnerError(err instanceof Error ? err.message : 'Failed to submit video for AI processing');
    } finally {
      setSubmittingJob(false);
    }
  };

  const handleRunGateVideo = async () => {
    if (!gateVideoFile || submittingJob) return;
    setSubmittingJob(true);
    setRunnerError('');
    try {
      const queued = await aiApi.processGateVideo(
        gateVideoFile,
        gateCameraId ? Number(gateCameraId) : undefined,
        gateCheckDate || undefined,
      );
      const job = await aiApi.getJob(queued.job_id);
      setActiveJob(job);
      setGateVideoFile(null);
      if (gateFileRef.current) gateFileRef.current.value = '';
      await loadStatus();
    } catch (err) {
      setRunnerError(err instanceof Error ? err.message : 'Failed to submit gate video');
    } finally {
      setSubmittingJob(false);
    }
  };

  if (editing) {
    return (
      <div className="pb-6">
        <Header title={editing === 'new' ? 'Add Camera' : 'Update Camera'} onBack={() => setEditing(null)} />
        <div className="px-4 pt-4 space-y-4">
          {error && <div className="rounded-xl bg-red-50 border border-red-200 text-red-700 text-xs font-semibold p-4">{error}</div>}
          <div className="card space-y-4">
            <div>
              <label className="label">Venue</label>
              <select className="field" value={venueId} onChange={e => setVenueId(e.target.value)}>
                <option value="">Select venue</option>
                {venues.map(v => (
                  <option key={v.venue_id} value={String(v.venue_id)}>
                    {v.venue_code} ({v.venue_type})
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="label">Position</label>
              <div className="grid seg grid-cols-3">
                {POSITIONS.map(p => (
                  <button
                    key={p}
                    type="button"
                    onClick={() => setPosition(p)}
                    className="seg-btn"
                    style={{ background: position === p ? '#166534' : 'transparent', color: position === p ? '#fff' : '#64748B' }}
                  >
                    {p}
                  </button>
                ))}
              </div>
              <p className="text-xs text-gray-500 mt-1.5">
                Multiple cameras can be added per venue (e.g., Front + Back in a classroom, or Gate at entry).
              </p>
            </div>
            <div>
              <label className="label">Stream URL or Webcam Index (optional)</label>
              <input
                className="field"
                value={streamUrl}
                onChange={e => setStreamUrl(e.target.value)}
                placeholder="rtsp://192.168.1.10:554/stream1 or 0 for webcam"
              />
            </div>
          </div>
          <button className="btn" disabled={saving} onClick={save}>
            {saving ? 'Saving…' : editing === 'new' ? 'Add Camera' : 'Update Camera'}
          </button>
        </div>
      </div>
    );
  }

  const rt = aiStatus?.runtime;
  const recentJobs = aiStatus?.recent_jobs ?? [];

  return (
    <div className="pb-10">
      <Header title="Camera & AI Control" onBack={() => navigate('adminPanel')} />
      <div className="px-4 pt-4 space-y-4">
        {/* Hardware & Runtime Profile Badge */}
        {rt && (
          <div className="card !py-3 flex items-center justify-between gap-2 flex-wrap">
            <div className="min-w-0">
              <div className="text-xs font-bold text-gray-500 uppercase tracking-wide">AI Server Runtime</div>
              <div className="text-sm font-bold text-gray-900 truncate mt-0.5">
                {rt.gpu_name}
                {rt.vram_gb > 0 ? ` (${rt.vram_gb} GB)` : ''}
              </div>
              <div className="text-xs text-gray-500 mt-0.5">
                ONNX: {aiStatus?.active_onnx_provider.replace('ExecutionProvider', '')} · YOLO11 {rt.use_fp16 ? 'FP16' : 'FP32'}
              </div>
            </div>
            <span className={`tag ${rt.tier === 1 ? 'tag-green' : rt.tier === 2 ? 'tag-blue' : 'tag-amber'}`}>
              Tier {rt.tier} {rt.device !== 'cpu' ? 'GPU' : 'CPU'}
            </span>
          </div>
        )}

        <button className="btn" onClick={() => begin('new')}>
          Add Camera
        </button>

        {error && <div className="card border-red-200 bg-red-50 text-sm text-red-700">{error}</div>}
        {loading && <div className="card text-sm text-gray-500 text-center">Loading cameras…</div>}
        {!loading && cams.length === 0 && <div className="card text-sm text-gray-500 text-center">No cameras added.</div>}

        {/* Camera Cards with Live Stream & MJPEG Preview */}
        {!loading &&
          cams.map(c => {
            const hasStream = Boolean(c.stream_url && c.stream_url.trim() !== '');
            const isLive = activeCameraSet.has(c.camera_id);
            const previewStamp = previewCams[c.camera_id];
            const busy = liveBusyCamId === c.camera_id;

            return (
              <div key={c.camera_id} className="card space-y-3">
                <div className="flex items-center justify-between gap-2">
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <span className="text-sm font-bold text-gray-900">{c.venue_code}</span>
                      {isLive && <span className="tag tag-green">LIVE</span>}
                    </div>
                    <div className="text-xs text-gray-500 mt-0.5 truncate">
                      {c.stream_url === '0'
                        ? 'Local Webcam (0)'
                        : c.stream_url || 'No RTSP stream URL configured'}
                    </div>
                  </div>
                  <span className="tag tag-blue flex-shrink-0">{c.position}</span>
                </div>

                {hasStream && (
                  <div className="grid grid-cols-2 gap-2">
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => handleToggleLive(c)}
                      className={`btn !min-h-10 !text-xs ${isLive ? 'btn-danger' : ''}`}
                    >
                      {busy ? (isLive ? 'Stopping…' : 'Starting…') : isLive ? 'Stop Live' : 'Start Live'}
                    </button>
                    <button
                      type="button"
                      disabled={!isLive}
                      onClick={() => togglePreview(c.camera_id)}
                      className="btn btn-secondary !min-h-10 !text-xs disabled:opacity-40"
                    >
                      {previewStamp ? 'Hide Preview' : 'Preview'}
                    </button>
                  </div>
                )}

                {isLive && previewStamp && (
                  <div className="rounded-xl overflow-hidden border border-gray-200 bg-black">
                    <img
                      src={liveCameraUrl(c.camera_id, previewStamp)}
                      alt={`Live preview ${c.venue_code} ${c.position}`}
                      className="w-full aspect-video object-contain"
                    />
                  </div>
                )}

                <div className="grid grid-cols-2 gap-2">
                  <button className="btn btn-secondary !min-h-10 !text-xs" onClick={() => begin(c)}>
                    Update
                  </button>
                  <button className="btn btn-danger !min-h-10 !text-xs" onClick={() => setRemoving(c)}>
                    Remove
                  </button>
                </div>
              </div>
            );
          })}

        {/* AI Video Processing Panel */}
        <div className="card space-y-4">
          <div>
            <h3 className="title-section">AI Video Processing</h3>
            <p className="text-xs text-gray-500 mt-0.5">
              Upload recorded classroom or gate footage to run ArcFace512 &amp; YOLO11 in the background queue.
            </p>
          </div>

          <div className="grid seg grid-cols-2">
            {([
              ['session', 'Class Video'],
              ['gate', 'Gate Bunk Check'],
            ] as const).map(([k, label]) => (
              <button
                key={k}
                type="button"
                onClick={() => {
                  setRunnerTab(k);
                  setRunnerError('');
                }}
                className="seg-btn"
                style={{
                  background: runnerTab === k ? '#166534' : 'transparent',
                  color: runnerTab === k ? '#fff' : '#64748B',
                }}
              >
                {label}
              </button>
            ))}
          </div>

          {runnerError && (
            <div className="rounded-xl bg-red-50 border border-red-200 text-red-700 text-xs font-semibold p-3">
              {runnerError}
            </div>
          )}

          {runnerTab === 'session' ? (
            <div className="space-y-3">
              <div>
                <label className="label">Lecture Session</label>
                <select
                  className="field"
                  value={selectedSessionId}
                  onChange={e => setSelectedSessionId(e.target.value)}
                >
                  {sessions.length === 0 && <option value="">No physical sessions available</option>}
                  {sessions.map(s => (
                    <option key={s.session_id} value={String(s.session_id)}>
                      {fmtIsoDate(s.session_date)} · {fmtApiTime(s.scheduled_start)} · {s.course_code} ({s.section_code}) · {s.venue_code}
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label className="label">AI Pipeline Mode</label>
                <select
                  className="field"
                  value={selectedMode}
                  onChange={e => setSelectedMode(e.target.value as AiVideoMode)}
                >
                  {VIDEO_MODES.map(m => (
                    <option key={m.value} value={m.value}>
                      {m.label}
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label className="label">Lecture Video (.mp4 / .avi / .mkv / .mov)</label>
                <input
                  ref={sessionFileRef}
                  type="file"
                  accept=".mp4,.avi,.mkv,.mov,video/*"
                  onChange={e => setSessionVideoFile(e.target.files?.[0] ?? null)}
                  className="field py-2 text-xs"
                />
              </div>

              <button
                type="button"
                disabled={!selectedSessionId || !sessionVideoFile || submittingJob}
                onClick={handleRunSessionVideo}
                className="btn"
              >
                {submittingJob ? 'Uploading & Queueing…' : 'Run AI'}
              </button>
            </div>
          ) : (
            <div className="space-y-3">
              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label className="label">Gate Camera (optional)</label>
                  <select className="field" value={gateCameraId} onChange={e => setGateCameraId(e.target.value)}>
                    <option value="">Auto-detect Gate</option>
                    {gateCameras.map(gc => (
                      <option key={gc.camera_id} value={String(gc.camera_id)}>
                        {gc.venue_code} ({gc.position})
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="label">Check Date</label>
                  <input
                    type="date"
                    className="field"
                    value={gateCheckDate}
                    onChange={e => setGateCheckDate(e.target.value)}
                  />
                </div>
              </div>

              <div>
                <label className="label">Gate Video (.mp4 / .avi / .mkv / .mov)</label>
                <input
                  ref={gateFileRef}
                  type="file"
                  accept=".mp4,.avi,.mkv,.mov,video/*"
                  onChange={e => setGateVideoFile(e.target.files?.[0] ?? null)}
                  className="field py-2 text-xs"
                />
              </div>

              <button
                type="button"
                disabled={!gateVideoFile || submittingJob}
                onClick={handleRunGateVideo}
                className="btn"
              >
                {submittingJob ? 'Uploading & Queueing…' : 'Run Gate Check'}
              </button>
            </div>
          )}

          {activeJob && (
            <div className="rounded-xl border border-gray-200 bg-gray-50 p-3 space-y-1.5">
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs font-bold text-gray-900">
                  Active Job · {activeJob.job_id}
                </span>
                <span className={`tag ${JOB_TAG[activeJob.status]}`}>{activeJob.status.toUpperCase()}</span>
              </div>
              <div className="text-xs text-gray-600">{activeJob.progress_msg}</div>
              {activeJob.error && <div className="text-xs font-semibold text-red-700">{activeJob.error}</div>}
              {activeJob.status === 'completed' && summarizeJobResult(activeJob) && (
                <div className="text-xs font-semibold text-green-800 pt-1 border-t border-gray-200">
                  {summarizeJobResult(activeJob)}
                </div>
              )}
            </div>
          )}
        </div>

        {/* Recent AI Jobs */}
        <div className="card space-y-2.5">
          <div className="flex items-center justify-between gap-2">
            <h3 className="label !mb-0">Recent AI Jobs</h3>
            <button
              type="button"
              onClick={loadStatus}
              className="text-xs font-semibold text-primary active:opacity-70"
            >
              Refresh
            </button>
          </div>

          {recentJobs.length === 0 ? (
            <p className="text-xs text-gray-500">No AI jobs submitted in this server session yet.</p>
          ) : (
            <div className="divide-y divide-gray-100">
              {recentJobs.slice(0, 8).map(j => {
                const summary = summarizeJobResult(j);
                return (
                  <div key={j.job_id} className="py-2.5 first:pt-1 last:pb-0 space-y-1">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-bold text-gray-900">
                        {j.task_type === 'session_video'
                          ? `Session #${j.session_id} (${j.mode})`
                          : j.task_type === 'gate_video'
                          ? 'Gate Bunk Check'
                          : `Enroll User #${j.user_id}`}
                      </span>
                      <span className={`tag ${JOB_TAG[j.status]}`}>{j.status}</span>
                    </div>
                    <div className="text-[11px] text-gray-500 flex items-center justify-between gap-2">
                      <span className="truncate">{j.error || summary || j.progress_msg}</span>
                      <span className="flex-shrink-0">{fmtRelativeTime(j.created_at)}</span>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      </div>

      {removing && (
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-6" onClick={() => setRemoving(null)}>
          <div className="bg-white rounded-[14px] p-5 w-full max-w-[360px]" onClick={e => e.stopPropagation()} role="dialog" aria-modal="true">
            <div className="text-base font-bold text-gray-900">Remove camera?</div>
            <p className="text-sm text-gray-600 mt-2">
              The {removing.position.toLowerCase()} camera in {removing.venue_code} will stop capturing attendance.
            </p>
            <div className="grid grid-cols-2 gap-2 mt-4">
              <button className="btn btn-secondary" onClick={() => setRemoving(null)}>
                Cancel
              </button>
              <button className="btn" disabled={deleting} style={{ background: '#B91C1C' }} onClick={confirmRemove}>
                {deleting ? 'Removing…' : 'Remove'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
