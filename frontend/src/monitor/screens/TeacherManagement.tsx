import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  AdminUserItem,
  CourseItem,
  UserPhotoItem,
  adminApi,
  mediaUrl,
} from '@/lib/api';
import { Screen } from '../types';
import Header from '../components/Header';
import PhotoGrid from '../components/PhotoGrid';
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
import { ConfirmDialog, EmbeddingStatusBar } from './ManageList';

const DEFAULT_DEPARTMENTS = ['Computer Science', 'Software Engineering', 'Artificial Intelligence', 'Humanities'];
const nb = (s: string) => s.replace(/-/g, '\u2011');
const Err = ({ msg }: { msg?: string }) => (msg ? <p className="text-xs font-semibold text-red-700 mt-1">{msg}</p> : null);

interface TeacherFormValue {
  full_name: string;
  employee_no: string;
  email: string;
  department: string;
  password: string;
  is_active: boolean;
  files: File[];
}

function TeacherForm({
  initial,
  departments,
  onSave,
}: {
  initial?: AdminUserItem;
  departments: string[];
  onSave: (t: TeacherFormValue) => Promise<void>;
}) {
  const editing = !!initial;
  const [photos, setPhotos] = useState<(string | null)[]>([null, null, null, null]);
  const [photoFiles, setPhotoFiles] = useState<(File | null)[]>([null, null, null, null]);
  const [savedPhotos, setSavedPhotos] = useState<UserPhotoItem[]>([]);
  const [name, setName] = useState(initial?.full_name ?? '');
  const [empNo, setEmpNo] = useState(initial?.employee_no ?? '');
  const [email, setEmail] = useState(initial?.email ?? '');
  const [department, setDepartment] = useState(initial?.department ?? '');
  const [password, setPassword] = useState('');
  const [status, setStatus] = useState<'Active' | 'Inactive'>(initial ? (initial.is_active ? 'Active' : 'Inactive') : 'Active');
  const [touched, setTouched] = useState<Record<string, boolean>>({});
  const [tried, setTried] = useState(false);
  const [saving, setSaving] = useState(false);
  const [submitErr, setSubmitErr] = useState<string | null>(null);

  useEffect(() => {
    if (!initial) return;
    let cancelled = false;
    adminApi
      .getUserPhotos(initial.user_id)
      .then(res => {
        if (cancelled) return;
        const slots: (string | null)[] = [null, null, null, null];
        res.photos.forEach(p => {
          const idx = p.photo_no - 1;
          if (idx >= 0 && idx < 4) slots[idx] = mediaUrl(p.url || p.photo_path);
        });
        setPhotos(slots);
        setSavedPhotos(res.photos);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [initial]);

  const deptOptions = useMemo(() => {
    const set = new Set([...DEFAULT_DEPARTMENTS, ...departments]);
    if (department) set.add(department);
    return Array.from(set).sort();
  }, [departments, department]);

  const t = (k: string) => () => setTouched(p => ({ ...p, [k]: true }));
  const errs: Record<string, string> = {};
  if (!name.trim()) errs.name = 'Name is required.';
  if (!empNo.trim()) errs.empNo = 'Employee No. is required.';
  if (!email.trim()) errs.email = 'Email is required.';
  else if (!/^\S+@\S+\.\S+$/.test(email.trim())) errs.email = 'Enter a valid email address.';
  if (!department) errs.department = 'Select a department.';
  if (password && password.length < 6) errs.password = 'Password must be at least 6 characters.';
  const valid = Object.keys(errs).length === 0;
  const e = (k: string) => (tried || touched[k] ? errs[k] : undefined);

  const submit = async () => {
    setTried(true);
    if (!valid || saving) return;
    setSaving(true);
    setSubmitErr(null);
    try {
      await onSave({
        full_name: name.trim(),
        employee_no: empNo.trim().toUpperCase(),
        email: email.trim(),
        department,
        password: password.trim(),
        is_active: status === 'Active',
        files: photoFiles.filter((f): f is File => f !== null),
      });
    } catch (err) {
      setSubmitErr(err instanceof Error ? err.message : 'Failed to save teacher');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="px-4 pt-4 pb-24 space-y-4">
      {submitErr && <div className="card border-red-200 bg-red-50 text-sm text-red-700">{submitErr}</div>}

      <div className="card">
        <span className="label">Face photos (up to 4)</span>
        <PhotoGrid
          value={photos}
          onChange={v => {
            setPhotos(v);
            t('photos')();
          }}
          onPickFile={(idx, f) => setPhotoFiles(prev => prev.map((x, j) => (j === idx ? f : x)))}
          columns={2}
        />
        <p className="text-xs text-gray-500 mt-2">
          Used for teacher CHR face recognition · {photos.filter(Boolean).length}/4 selected
        </p>
        {initial && (
          <EmbeddingStatusBar
            userId={initial.user_id}
            savedPhotos={savedPhotos}
            onPhotosUpdated={setSavedPhotos}
          />
        )}
      </div>

      <div className="card space-y-4">
        <div>
          <label className="label">Name</label>
          <input className="field" value={name} onChange={x => setName(x.target.value)} onBlur={t('name')} aria-invalid={!!e('name')} />
          <Err msg={e('name')} />
        </div>
        <div>
          <label className="label">Employee No.</label>
          <input
            className="field"
            value={empNo}
            placeholder="EMP-1000"
            onChange={x => setEmpNo(x.target.value)}
            onBlur={t('empNo')}
            aria-invalid={!!e('empNo')}
          />
          <Err msg={e('empNo')} />
        </div>
        <div>
          <label className="label">Email</label>
          <input
            className="field"
            type="email"
            value={email}
            onChange={x => setEmail(x.target.value)}
            onBlur={t('email')}
            aria-invalid={!!e('email')}
          />
          <Err msg={e('email')} />
        </div>
        <div>
          <label className="label">Department</label>
          <select
            className="field"
            value={department}
            onChange={x => setDepartment(x.target.value)}
            onBlur={t('department')}
            aria-invalid={!!e('department')}
          >
            <option value="">Select</option>
            {deptOptions.map(d => (
              <option key={d} value={d}>
                {d}
              </option>
            ))}
          </select>
          <Err msg={e('department')} />
        </div>
        <div>
          <label className="label">Password</label>
          <input
            className="field"
            type="password"
            value={password}
            placeholder={editing ? 'Leave blank to keep current' : 'Leave blank for default (Demo@1234)'}
            onChange={x => setPassword(x.target.value)}
            onBlur={t('password')}
            aria-invalid={!!e('password')}
          />
          <Err msg={e('password')} />
        </div>
        <div>
          <label className="label">Status</label>
          <select className="field" value={status} onChange={x => setStatus(x.target.value as 'Active' | 'Inactive')}>
            <option>Active</option>
            <option>Inactive</option>
          </select>
        </div>
      </div>

      <button className="btn" disabled={saving} onClick={submit}>
        {saving ? 'Saving…' : 'Save Teacher'}
      </button>
    </div>
  );
}

export default function TeacherManagement({ navigate }: { navigate: (s: Screen) => void }) {
  const [items, setItems] = useState<AdminUserItem[]>([]);
  const [courses, setCourses] = useState<CourseItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [q, setQ] = useSticky('teacherMgmt.q', '');
  const [filters, setFilters] = useSticky<FilterValues>('teacherMgmt.filters', {});
  const [sheet, setSheet] = useState(false);
  const [editing, setEditing] = useState<AdminUserItem | 'new' | null>(null);
  const [confirm, setConfirm] = useState<AdminUserItem | null>(null);
  const [busyId, setBusyId] = useState<number | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [users, crs] = await Promise.all([
        adminApi.getUsers({ role: 'teacher' }),
        adminApi.getCourses(),
      ]);
      setItems(users);
      setCourses(crs);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load teachers');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const departments = useMemo(
    () => Array.from(new Set(items.map(i => i.department).filter((x): x is string => Boolean(x)))).sort(),
    [items],
  );

  const groups: FilterGroup[] = useMemo(
    () => [
      { key: 'department', label: 'Department', options: departments.length ? departments : DEFAULT_DEPARTMENTS },
      { key: 'status', label: 'Status', options: ['Active', 'Inactive'] },
      { key: 'course', label: 'Course', options: courses.map(c => c.course_code) },
    ],
    [departments, courses],
  );

  const handleSave = async (v: TeacherFormValue) => {
    if (!editing) return;
    let saved: AdminUserItem;
    if (editing === 'new') {
      saved = await adminApi.createUser({
        role: 'teacher',
        full_name: v.full_name,
        employee_no: v.employee_no,
        email: v.email,
        department: v.department,
        password: v.password || null,
        is_active: v.is_active,
      });
    } else {
      saved = await adminApi.updateUser(editing.user_id, {
        full_name: v.full_name,
        employee_no: v.employee_no,
        email: v.email,
        department: v.department,
        is_active: v.is_active,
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
        <Header title={isNew ? 'Add Teacher' : 'Edit Teacher'} onBack={() => setEditing(null)} />
        <TeacherForm initial={isNew ? undefined : editing} departments={departments} onSave={handleSave} />
      </div>
    );
  }

  const list = items.filter(r => {
    if (!matches(q, r.full_name, r.employee_no ?? '', r.email ?? '')) return false;
    const statusLabel = r.is_active ? 'Active' : 'Inactive';
    if (filters.department && r.department !== filters.department) return false;
    if (filters.status && statusLabel !== filters.status) return false;
    if (filters.course && !r.courses.includes(filters.course)) return false;
    return true;
  });
  const active = Object.values(filters).filter(Boolean).length;

  return (
    <div className="pb-24">
      <Header title="Teacher Management" onBack={() => navigate('adminPanel')} />
      <div className="px-4 pt-4 space-y-3">
        <SearchBar
          value={q}
          onChange={setQ}
          placeholder="Search name, Employee No. or email"
          count={list.length}
          noun="teacher"
          filterCount={active}
          onFilters={() => setSheet(true)}
        />
        <FilterChips groups={groups} values={filters} onRemove={k => setFilters(f => ({ ...f, [k]: '' }))} />
        <button className="btn" onClick={() => setEditing('new')}>
          Add Teacher
        </button>

        {error && <div className="card border-red-200 bg-red-50 text-sm text-red-700">{error}</div>}
        {loading && <div className="card text-sm text-gray-500 text-center">Loading teachers…</div>}
        {!loading && list.length === 0 && <NoResults onClear={() => { setQ(''); setFilters({}); }} />}

        {!loading &&
          list.map(r => (
            <div key={r.user_id} className="card !p-4">
              <div className="flex items-start justify-between gap-2">
                <div className="text-sm font-bold text-gray-900 min-w-0">{r.full_name}</div>
                <span className={`tag ${r.is_active ? 'tag-green' : 'tag-red'}`}>{r.is_active ? 'Active' : 'Inactive'}</span>
              </div>
              <div className="text-xs text-gray-600 mt-1">
                {[r.employee_no ? nb(r.employee_no) : null, r.department, `${r.enrolled_photos_count}/4 photos`]
                  .filter(Boolean)
                  .join(' · ')}
              </div>
              {r.courses.length > 0 && (
                <div className="flex flex-wrap gap-1.5 mt-2">
                  {r.courses.map(c => (
                    <span key={c} className="tag tag-neutral !text-xs !px-2 whitespace-nowrap">
                      {nb(c)}
                    </span>
                  ))}
                </div>
              )}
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
