import { useEffect, useState } from 'react';
import { UserPhotoItem, adminApi, aiApi } from '@/lib/api';
import Header from '../components/Header';
import {
  FilterChips,
  FilterGroup,
  FilterSheet,
  FilterValues,
  NoResults,
  SearchBar,
  matches,
  useSticky,
} from '../components/Search';

export function EmbeddingStatusBar({
  userId,
  savedPhotos,
  onPhotosUpdated,
}: {
  userId: number;
  savedPhotos: UserPhotoItem[];
  onPhotosUpdated?: (photos: UserPhotoItem[]) => void;
}) {
  const [extracting, setExtracting] = useState(false);
  const [activeJobId, setActiveJobId] = useState<string | null>(null);
  const [errMsg, setErrMsg] = useState<string | null>(null);

  const totalSaved = savedPhotos.length;
  const readyCount = savedPhotos.filter(p => p.has_embedding).length;
  const allReady = totalSaved > 0 && readyCount === totalSaved;
  const pendingExtraction = extracting || (totalSaved > 0 && readyCount < totalSaved);

  useEffect(() => {
    if (!pendingExtraction) return;
    let cancelled = false;
    const timer = setInterval(async () => {
      try {
        if (activeJobId) {
          const job = await aiApi.getJob(activeJobId);
          if (job.status === 'failed') {
            if (!cancelled) {
              setExtracting(false);
              setActiveJobId(null);
              setErrMsg(job.error || 'Embedding extraction failed');
            }
            return;
          }
          if (job.status === 'completed') {
            const res = await adminApi.getUserPhotos(userId);
            if (!cancelled) {
              onPhotosUpdated?.(res.photos);
              setExtracting(false);
              setActiveJobId(null);
            }
            return;
          }
        } else {
          const res = await adminApi.getUserPhotos(userId);
          if (!cancelled) {
            onPhotosUpdated?.(res.photos);
            if (res.photos.length > 0 && res.photos.every(p => p.has_embedding)) {
              setExtracting(false);
            }
          }
        }
      } catch {
        // ignore transient poll failures
      }
    }, 2000);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [pendingExtraction, activeJobId, userId, onPhotosUpdated]);

  const handleReExtract = async () => {
    if (extracting || totalSaved === 0) return;
    setExtracting(true);
    setErrMsg(null);
    try {
      const res = await aiApi.enrollUser(userId);
      setActiveJobId(res.job_id);
    } catch (err) {
      setExtracting(false);
      setErrMsg(err instanceof Error ? err.message : 'Could not trigger embedding extraction');
    }
  };

  if (totalSaved === 0) return null;

  return (
    <div className="mt-3 pt-3 border-t border-gray-100 space-y-2">
      <div className="flex items-center justify-between gap-2 flex-wrap">
        <div className="flex items-center gap-2">
          {allReady && !extracting ? (
            <span className="tag tag-green">ArcFace Ready ({readyCount}/{totalSaved})</span>
          ) : (
            <span className="tag tag-amber">Extracting... ({readyCount}/{totalSaved})</span>
          )}
        </div>
        <button
          type="button"
          disabled={extracting}
          onClick={handleReExtract}
          className="min-h-8 px-3 rounded-lg border border-gray-300 bg-white text-xs font-semibold text-gray-700 active:bg-gray-100 disabled:opacity-50"
        >
          {extracting ? 'Extracting…' : 'Re-extract Embeddings'}
        </button>
      </div>
      {errMsg && <p className="text-xs text-red-700 font-semibold">{errMsg}</p>}
    </div>
  );
}

export function ConfirmDialog({
  title,
  onCancel,
  onConfirm,
  confirmLabel = 'Deactivate',
}: {
  title: string;
  onCancel: () => void;
  onConfirm: () => void;
  confirmLabel?: string;
}) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-6" role="alertdialog" aria-modal="true" aria-label={title}>
      <button className="absolute inset-0 bg-gray-900/50" onClick={onCancel} aria-label="Cancel" />
      <div className="relative w-full max-w-[340px] bg-white rounded-2xl p-5">
        <h3 className="title-section">{title}</h3>
        <p className="text-sm text-gray-600 mt-2">
          They will no longer be able to sign in or be marked in attendance. You can activate again later.
        </p>
        <div className="grid grid-cols-2 gap-3 mt-5">
          <button className="btn btn-secondary" onClick={onCancel}>
            Cancel
          </button>
          <button className="btn" style={{ background: '#B91C1C', borderColor: '#B91C1C' }} onClick={onConfirm}>
            {confirmLabel}
          </button>
        </div>
      </div>
    </div>
  );
}

export interface Field {
  key: string;
  label: string;
  type?: 'text' | 'email' | 'password' | 'select';
  options?: string[];
  required?: boolean;
  placeholder?: string;
}

export type Rec = Record<string, string> & { id: string; status: 'Active' | 'Inactive' };

interface Props {
  title: string;
  noun: string;
  onBack: () => void;
  fields: Field[];
  items: Rec[];
  loading?: boolean;
  error?: string | null;
  onSaveItem: (editing: Rec | 'new', form: Record<string, string>) => Promise<void>;
  onToggleItem: (r: Rec) => Promise<void>;
  primary: (r: Rec) => string;
  secondary: (r: Rec) => string;
  stickyKey: string;
  searchPlaceholder: string;
  searchKeys: string[];
  filterGroups: { key: string; label: string; options: string[] }[];
}

export default function ManageList({
  title,
  noun,
  onBack,
  fields,
  items,
  loading,
  error,
  onSaveItem,
  onToggleItem,
  primary,
  secondary,
  stickyKey,
  searchPlaceholder,
  searchKeys,
  filterGroups,
}: Props) {
  const [q, setQ] = useSticky(`${stickyKey}.q`, '');
  const [filters, setFilters] = useSticky<FilterValues>(`${stickyKey}.filters`, {});
  const [sheet, setSheet] = useState(false);
  const [confirm, setConfirm] = useState<Rec | null>(null);
  const [editing, setEditing] = useState<Rec | 'new' | null>(null);
  const [form, setForm] = useState<Record<string, string>>({});
  const [errors, setErrors] = useState<string[]>([]);
  const [saving, setSaving] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);

  const begin = (r: Rec | 'new') => {
    setEditing(r);
    setForm(r === 'new' ? { status: 'Active' } : { ...r, password: '' });
    setErrors([]);
  };

  const save = async () => {
    const e: string[] = [];
    fields.forEach(f => {
      const v = (form[f.key] ?? '').trim();
      const needed = f.required !== false && !(f.type === 'password' && editing !== 'new');
      if (needed && !v) e.push(`${f.label} is required.`);
      else if (f.type === 'email' && v && !/^\S+@\S+\.\S+$/.test(v)) e.push('Enter a valid email address.');
    });
    setErrors(e);
    if (e.length || !editing || saving) return;

    setSaving(true);
    try {
      await onSaveItem(editing, form);
      setEditing(null);
    } catch (err) {
      setErrors([err instanceof Error ? err.message : `Failed to save ${noun.toLowerCase()}`]);
    } finally {
      setSaving(false);
    }
  };

  const toggle = async (r: Rec) => {
    if (busyId !== null) return;
    setBusyId(r.id);
    try {
      await onToggleItem(r);
    } finally {
      setBusyId(null);
    }
  };

  if (editing) {
    return (
      <div className="pb-24">
        <Header title={editing === 'new' ? `Add ${noun}` : `Edit ${noun}`} onBack={() => setEditing(null)} />
        <div className="px-4 pt-4 space-y-4">
          {errors.length > 0 && (
            <div className="rounded-xl bg-red-50 border border-red-200 text-red-700 text-xs font-semibold p-4 space-y-1">
              {errors.map(x => (
                <div key={x}>• {x}</div>
              ))}
            </div>
          )}
          <div className="card space-y-4">
            {fields.map(f => (
              <div key={f.key}>
                <label className="label">{f.label}</label>
                {f.type === 'select' ? (
                  <select className="field" value={form[f.key] ?? ''} onChange={e => setForm(p => ({ ...p, [f.key]: e.target.value }))}>
                    <option value="">Select</option>
                    {f.options!.map(o => (
                      <option key={o}>{o}</option>
                    ))}
                  </select>
                ) : (
                  <input
                    className="field"
                    type={f.type ?? 'text'}
                    value={form[f.key] ?? ''}
                    placeholder={f.type === 'password' && editing !== 'new' ? 'Leave blank to keep current' : f.placeholder}
                    onChange={e => setForm(p => ({ ...p, [f.key]: e.target.value }))}
                  />
                )}
              </div>
            ))}
            <div>
              <label className="label">Status</label>
              <select className="field" value={form.status ?? 'Active'} onChange={e => setForm(p => ({ ...p, status: e.target.value }))}>
                <option>Active</option>
                <option>Inactive</option>
              </select>
            </div>
          </div>
          <button className="btn" disabled={saving} onClick={save}>
            {saving ? 'Saving…' : `Save ${noun}`}
          </button>
        </div>
      </div>
    );
  }

  const groups: FilterGroup[] = filterGroups;
  const list = items.filter(
    r => matches(q, ...searchKeys.map(k => r[k])) && groups.every(g => !filters[g.key] || r[g.key] === filters[g.key]),
  );
  const active = Object.values(filters).filter(Boolean).length;

  return (
    <div className="pb-24">
      <Header title={title} onBack={onBack} />
      <div className="px-4 pt-4 space-y-3">
        <SearchBar
          value={q}
          onChange={setQ}
          placeholder={searchPlaceholder}
          count={list.length}
          noun={noun.toLowerCase()}
          filterCount={active}
          onFilters={() => setSheet(true)}
        />
        <FilterChips groups={groups} values={filters} onRemove={k => setFilters(f => ({ ...f, [k]: '' }))} />
        <button className="btn" onClick={() => begin('new')}>
          Add {noun}
        </button>

        {error && <div className="card border-red-200 bg-red-50 text-sm text-red-700">{error}</div>}
        {loading && <div className="card text-sm text-gray-500 text-center">Loading…</div>}
        {!loading && list.length === 0 && <NoResults onClear={() => { setQ(''); setFilters({}); }} />}

        {!loading &&
          list.map(r => (
            <div key={r.id} className="card">
              <div className="flex items-start justify-between gap-2">
                <div className="min-w-0">
                  <div className="text-sm font-bold text-gray-900 truncate">{primary(r)}</div>
                  <div className="text-xs text-gray-500 mt-1">{secondary(r)}</div>
                </div>
                <span className={`tag ${r.status === 'Active' ? 'tag-green' : 'tag-red'}`}>{r.status}</span>
              </div>
              <div className="grid grid-cols-2 gap-2 mt-3">
                <button className="btn btn-secondary" onClick={() => begin(r)}>
                  Edit
                </button>
                <button
                  disabled={busyId === r.id}
                  className={`btn ${r.status === 'Active' ? 'btn-danger' : 'btn-secondary'}`}
                  onClick={() => (r.status === 'Active' ? setConfirm(r) : toggle(r))}
                >
                  {busyId === r.id ? 'Updating…' : r.status === 'Active' ? 'Deactivate' : 'Activate'}
                </button>
              </div>
            </div>
          ))}
      </div>
      <FilterSheet open={sheet} groups={groups} values={filters} onApply={setFilters} onClose={() => setSheet(false)} />
      {confirm && (
        <ConfirmDialog
          title={`Deactivate ${confirm.name}?`}
          onCancel={() => setConfirm(null)}
          onConfirm={() => {
            const target = confirm;
            setConfirm(null);
            toggle(target);
          }}
        />
      )}
    </div>
  );
}
