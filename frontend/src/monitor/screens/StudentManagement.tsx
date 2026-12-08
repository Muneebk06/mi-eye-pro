import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  AdminUserItem,
  SectionItem,
  adminApi,
} from '@/lib/api';
import { Screen } from '../types';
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
import { ConfirmDialog } from './ManageList';
import { StudentForm, StudentFormValue } from './RegisterStudent';

const nb = (s: string) => s.replace(/-/g, '\u2011');

export default function StudentManagement({ navigate }: { navigate: (s: Screen) => void }) {
  const [items, setItems] = useState<AdminUserItem[]>([]);
  const [sections, setSections] = useState<SectionItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [q, setQ] = useSticky('studentMgmt.q', '');
  const [filters, setFilters] = useSticky<FilterValues>('studentMgmt.filters', {});
  const [sheet, setSheet] = useState(false);
  const [editing, setEditing] = useState<AdminUserItem | 'new' | null>(null);
  const [confirm, setConfirm] = useState<AdminUserItem | null>(null);
  const [busyId, setBusyId] = useState<number | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [users, secs] = await Promise.all([
        adminApi.getUsers({ role: 'student' }),
        adminApi.getSections(),
      ]);
      setItems(users);
      setSections(secs);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load students');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const groups: FilterGroup[] = useMemo(() => {
    const disciplines = Array.from(new Set(items.map(i => i.discipline).filter((x): x is string => Boolean(x)))).sort();
    const sessions = Array.from(new Set(items.map(i => i.session_label).filter((x): x is string => Boolean(x)))).sort();
    const sectionCodes = Array.from(
      new Set([
        ...sections.filter(s => s.is_active).map(s => s.section_code),
        ...items.map(i => i.section_code).filter((x): x is string => Boolean(x)),
      ]),
    ).sort();
    return [
      ...(disciplines.length ? [{ key: 'discipline', label: 'Discipline', options: disciplines }] : []),
      ...(sessions.length ? [{ key: 'session_label', label: 'Session', options: sessions }] : []),
      { key: 'section_code', label: 'Section', options: sectionCodes },
      { key: 'status', label: 'Status', options: ['Active', 'Inactive'] },
    ];
  }, [items, sections]);

  const handleSave = async (v: StudentFormValue) => {
    if (!editing) return;
    let saved: AdminUserItem;
    if (editing === 'new') {
      saved = await adminApi.createUser({
        role: 'student',
        full_name: v.full_name,
        arid_no: v.arid_no,
        email: v.email || null,
        discipline: v.discipline,
        session_label: v.session_label,
        section_id: v.section_id,
        password: v.password || null,
        is_active: true,
      });
    } else {
      saved = await adminApi.updateUser(editing.user_id, {
        full_name: v.full_name,
        arid_no: v.arid_no,
        email: v.email || null,
        discipline: v.discipline,
        session_label: v.session_label,
        section_id: v.section_id,
        ...(v.password ? { password: v.password } : {}),
      });
    }

    if (v.files.length > 0) {
      await adminApi.uploadUserPhotos(saved.user_id, v.files);
    }
    setEditing(null);
    await load();
  };

  const handleToggle = async (r: AdminUserItem) => {
    if (busyId !== null) return;
    setBusyId(r.user_id);
    setError(null);
    try {
      const updated = await adminApi.toggleUserStatus(r.user_id);
      setItems(prev => prev.map(x => (x.user_id === updated.user_id ? updated : x)));
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to update status');
    } finally {
      setBusyId(null);
    }
  };

  if (editing) {
    const isNew = editing === 'new';
    return (
      <div>
        <Header title={isNew ? 'Add Student' : 'Edit Student'} onBack={() => setEditing(null)} />
        <StudentForm initial={isNew ? undefined : editing} sections={sections} onSave={handleSave} />
      </div>
    );
  }

  const list = items.filter(r => {
    if (!matches(q, r.full_name, r.arid_no ?? '', r.email ?? '')) return false;
    const statusLabel = r.is_active ? 'Active' : 'Inactive';
    if (filters.status && statusLabel !== filters.status) return false;
    if (filters.section_code && r.section_code !== filters.section_code) return false;
    if (filters.discipline && r.discipline !== filters.discipline) return false;
    if (filters.session_label && r.session_label !== filters.session_label) return false;
    return true;
  });
  const active = Object.values(filters).filter(Boolean).length;
  const clear = () => {
    setQ('');
    setFilters({});
  };

  return (
    <div className="pb-24">
      <Header title="Student Management" onBack={() => navigate('adminPanel')} />
      <div className="px-4 pt-4 space-y-3">
        <SearchBar
          value={q}
          onChange={setQ}
          placeholder="Search name or Arid No."
          count={list.length}
          noun="student"
          filterCount={active}
          onFilters={() => setSheet(true)}
        />
        <FilterChips groups={groups} values={filters} onRemove={k => setFilters(f => ({ ...f, [k]: '' }))} />
        <button className="btn" onClick={() => setEditing('new')}>
          Add Student
        </button>

        {error && <div className="card border-red-200 bg-red-50 text-sm text-red-700">{error}</div>}
        {loading && <div className="card text-sm text-gray-500 text-center">Loading students…</div>}
        {!loading && list.length === 0 && <NoResults onClear={clear} />}

        {!loading &&
          list.map(r => (
            <div key={r.user_id} className="card !p-4">
              <div className="flex items-center gap-3">
                <div className="w-11 h-11 rounded-full bg-green-100 text-green-800 font-bold flex items-center justify-center flex-shrink-0">
                  {r.full_name[0]?.toUpperCase() ?? 'S'}
                </div>
                <div className="min-w-0 flex-1">
                  <div className="text-sm font-bold text-gray-900 truncate">{r.full_name}</div>
                  {r.arid_no && <div className="text-xs text-gray-600 mt-0.5 whitespace-nowrap">{nb(r.arid_no)}</div>}
                  <div className="text-xs text-gray-500 mt-0.5">
                    {[r.section_code ? nb(r.section_code) : null, r.session_label, `${r.enrolled_photos_count}/4 photos`]
                      .filter(Boolean)
                      .join(' · ')}
                  </div>
                </div>
                <span className={`tag ${r.is_active ? 'tag-green' : 'tag-red'}`}>{r.is_active ? 'Active' : 'Inactive'}</span>
              </div>
              <div className="grid grid-cols-2 gap-2 mt-3">
                <button className="btn btn-secondary" onClick={() => setEditing(r)}>
                  Edit
                </button>
                <button
                  disabled={busyId === r.user_id}
                  className={`btn ${r.is_active ? 'btn-danger' : 'btn-secondary'}`}
                  onClick={() => (r.is_active ? setConfirm(r) : handleToggle(r))}
                >
                  {busyId === r.user_id ? 'Updating…' : r.is_active ? 'Deactivate' : 'Activate'}
                </button>
              </div>
            </div>
          ))}
      </div>
      <FilterSheet open={sheet} groups={groups} values={filters} onApply={setFilters} onClose={() => setSheet(false)} />
      {confirm && (
        <ConfirmDialog
          title={`Deactivate ${confirm.full_name}?`}
          onCancel={() => setConfirm(null)}
          onConfirm={() => {
            const target = confirm;
            setConfirm(null);
            handleToggle(target);
          }}
        />
      )}
    </div>
  );
}
