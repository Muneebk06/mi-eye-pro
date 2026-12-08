import { useCallback, useEffect, useState } from 'react';
import {
  CameraItem,
  VenueItem,
  adminApi,
} from '@/lib/api';
import { Screen } from '../types';
import Header from '../components/Header';

const POSITIONS = ['Front', 'Back', 'Gate'] as const;
type CamPos = (typeof POSITIONS)[number];

export default function CameraManagement({ navigate }: { navigate: (s: Screen) => void }) {
  const [cams, setCams] = useState<CameraItem[]>([]);
  const [venues, setVenues] = useState<VenueItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [editing, setEditing] = useState<CameraItem | 'new' | null>(null);
  const [venueId, setVenueId] = useState('');
  const [position, setPosition] = useState<CamPos>('Front');
  const [streamUrl, setStreamUrl] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [removing, setRemoving] = useState<CameraItem | null>(null);
  const [deleting, setDeleting] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const [camList, venueList] = await Promise.all([adminApi.getCameras(), adminApi.getVenues()]);
      setCams(camList);
      setVenues(venueList.filter(v => v.is_active && v.venue_type.toLowerCase() !== 'online'));
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load cameras');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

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
      await adminApi.deleteCamera(removing.camera_id);
      setCams(prev => prev.filter(x => x.camera_id !== removing.camera_id));
      setRemoving(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to remove camera');
    } finally {
      setDeleting(false);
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
              <label className="label">Stream URL (optional)</label>
              <input
                className="field"
                value={streamUrl}
                onChange={e => setStreamUrl(e.target.value)}
                placeholder="rtsp://192.168.1.10:554/stream1"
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

  return (
    <div className="pb-6">
      <Header title="Camera Management" onBack={() => navigate('adminPanel')} />
      <div className="px-4 pt-4 space-y-3">
        <button className="btn" onClick={() => begin('new')}>
          Add Camera
        </button>

        {error && <div className="card border-red-200 bg-red-50 text-sm text-red-700">{error}</div>}
        {loading && <div className="card text-sm text-gray-500 text-center">Loading cameras…</div>}
        {!loading && cams.length === 0 && <div className="card text-sm text-gray-500 text-center">No cameras added.</div>}

        {!loading &&
          cams.map(c => (
            <div key={c.camera_id} className="card">
              <div className="flex items-center justify-between gap-2">
                <div className="min-w-0">
                  <div className="text-sm font-bold text-gray-900">{c.venue_code}</div>
                  <div className="text-xs text-gray-500 mt-0.5 truncate">
                    {c.stream_url || 'No RTSP stream URL configured'}
                  </div>
                </div>
                <span className="tag tag-blue flex-shrink-0">{c.position}</span>
              </div>
              <div className="grid grid-cols-2 gap-2 mt-3">
                <button className="btn btn-secondary" onClick={() => begin(c)}>
                  Update
                </button>
                <button className="btn btn-danger" onClick={() => setRemoving(c)}>
                  Remove
                </button>
              </div>
            </div>
          ))}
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
