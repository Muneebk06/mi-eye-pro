import { useEffect, useMemo, useState } from 'react';
import {
  AdminUserItem,
  SectionItem,
  UserPhotoItem,
  adminApi,
  mediaUrl,
} from '@/lib/api';
import { Screen } from '../types';
import Header from '../components/Header';
import PhotoGrid from '../components/PhotoGrid';
import { EmbeddingStatusBar } from './ManageList';

const ARID_RE = /^\d{4}-ARID-\d{4}$/i;
const DEFAULT_DISCIPLINES = ['BSAI', 'BSCS', 'BSSE', 'BSIT'];
const DEFAULT_SESSIONS = ['Fall 2026', 'Spring 2026', 'Fall 2025', 'Spring 2025'];

function Select({
  value,
  onChange,
  options,
  placeholder,
  invalid,
  onBlur,
}: {
  value: string;
  onChange: (v: string) => void;
  options: { value: string; label: string }[];
  placeholder: string;
  invalid?: boolean;
  onBlur?: () => void;
}) {
  return (
    <select
      value={value}
      onChange={e => onChange(e.target.value)}
      onBlur={onBlur}
      aria-invalid={invalid}
      className="field"
      style={{ color: value ? '#0F172A' : '#64748B' }}
    >
      <option value="">{placeholder}</option>
      {options.map(o => (
        <option key={o.value} value={o.value}>
          {o.label}
        </option>
      ))}
    </select>
  );
}

const Err = ({ msg }: { msg?: string }) => (msg ? <p className="text-xs font-semibold text-red-700 mt-1">{msg}</p> : null);

export interface StudentFormValue {
  arid_no: string;
  full_name: string;
  email: string;
  discipline: string;
  session_label: string;
  section_id: number;
  password: string;
  files: File[];
}

interface FormProps {
  initial?: AdminUserItem;
  sections: SectionItem[];
  onSave: (v: StudentFormValue) => Promise<void>;
  saveLabel?: string;
}

export function StudentForm({ initial, sections, onSave, saveLabel }: FormProps) {
  const editing = !!initial;
  const [photos, setPhotos] = useState<(string | null)[]>([null, null, null, null]);
  const [photoFiles, setPhotoFiles] = useState<(File | null)[]>([null, null, null, null]);
  const [savedPhotos, setSavedPhotos] = useState<UserPhotoItem[]>([]);
  const [arid, setArid] = useState(initial?.arid_no ?? '');
  const [name, setName] = useState(initial?.full_name ?? '');
  const [email, setEmail] = useState(initial?.email ?? '');
  const [discipline, setDiscipline] = useState(initial?.discipline ?? '');
  const [sessionLabel, setSessionLabel] = useState(initial?.session_label ?? '');
  const [sectionId, setSectionId] = useState(initial?.section_id ? String(initial.section_id) : '');
  const [password, setPassword] = useState('');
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

  const disciplineOptions = useMemo(() => {
    const set = new Set(DEFAULT_DISCIPLINES);
    sections.forEach(s => {
      if (s.discipline) set.add(s.discipline);
    });
    if (discipline) set.add(discipline);
    return Array.from(set).map(d => ({ value: d, label: d }));
  }, [sections, discipline]);

  const sessionOptions = useMemo(() => {
    const set = new Set(DEFAULT_SESSIONS);
    sections.forEach(s => {
      if (s.session_label) set.add(s.session_label);
    });
    if (sessionLabel) set.add(sessionLabel);
    return Array.from(set).map(s => ({ value: s, label: s }));
  }, [sections, sessionLabel]);

  const sectionOptions = useMemo(
    () => sections.filter(s => s.is_active).map(s => ({ value: String(s.section_id), label: s.section_code })),
    [sections],
  );

  const t = (k: string) => () => setTouched(p => ({ ...p, [k]: true }));
  const show = (k: string) => tried || touched[k];

  const errs: Record<string, string> = {};
  if (!arid.trim()) errs.arid = 'Arid No. is required.';
  else if (!ARID_RE.test(arid.trim())) errs.arid = 'Arid No. must match the format 2023-ARID-3855.';
  if (!name.trim()) errs.name = 'Student name is required.';
  if (email.trim() && !/^\S+@\S+\.\S+$/.test(email.trim())) errs.email = 'Enter a valid email address.';
  if (!discipline) errs.discipline = 'Select a discipline.';
  if (!sessionLabel) errs.session = 'Select a session.';
  if (!sectionId) errs.section = 'Select a section.';
  if (!editing && password && password.length < 6) errs.password = 'Password must be at least 6 characters.';
  const valid = Object.keys(errs).length === 0;
  const e = (k: string) => (show(k) ? errs[k] : undefined);

  const handleSectionChange = (val: string) => {
    setSectionId(val);
    const sec = sections.find(s => String(s.section_id) === val);
    if (sec) {
      if (!discipline && sec.discipline) setDiscipline(sec.discipline);
      if (!sessionLabel && sec.session_label) setSessionLabel(sec.session_label);
    }
  };

  const submit = async () => {
    setTried(true);
    if (!valid || saving) return;
    setSaving(true);
    setSubmitErr(null);
    try {
      const files = photoFiles.filter((f): f is File => f !== null);
      await onSave({
        arid_no: arid.trim().toUpperCase(),
        full_name: name.trim(),
        email: email.trim(),
        discipline,
        session_label: sessionLabel,
        section_id: Number(sectionId),
        password: password.trim(),
        files,
      });
    } catch (err) {
      setSubmitErr(err instanceof Error ? err.message : 'Failed to save student');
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
          onPickFile={(idx, f) =>
            setPhotoFiles(prev => prev.map((x, j) => (j === idx ? f : x)))
          }
          columns={2}
        />
        <p className="text-xs text-gray-500 mt-2">
          Used for ArcFace512 recognition · {photos.filter(Boolean).length}/4 selected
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
          <label className="label">Arid No.</label>
          <input
            value={arid}
            onChange={ev => setArid(ev.target.value)}
            onBlur={t('arid')}
            aria-invalid={!!e('arid')}
            placeholder="2023-ARID-3855"
            className="field"
          />
          <Err msg={e('arid')} />
        </div>
        <div>
          <label className="label">Student Name</label>
          <input
            value={name}
            onChange={ev => setName(ev.target.value)}
            onBlur={t('name')}
            aria-invalid={!!e('name')}
            placeholder="Full name"
            className="field"
          />
          <Err msg={e('name')} />
        </div>
        <div>
          <label className="label">Email (optional)</label>
          <input
            type="email"
            value={email}
            onChange={ev => setEmail(ev.target.value)}
            onBlur={t('email')}
            aria-invalid={!!e('email')}
            placeholder="student@biit.edu.pk"
            className="field"
          />
          <Err msg={e('email')} />
        </div>
        <div>
          <label className="label">Section</label>
          <Select
            value={sectionId}
            onChange={handleSectionChange}
            onBlur={t('section')}
            invalid={!!e('section')}
            options={sectionOptions}
            placeholder="Select section"
          />
          <Err msg={e('section')} />
        </div>
        <div>
          <label className="label">Discipline</label>
          <Select
            value={discipline}
            onChange={setDiscipline}
            onBlur={t('discipline')}
            invalid={!!e('discipline')}
            options={disciplineOptions}
            placeholder="Select discipline"
          />
          <Err msg={e('discipline')} />
        </div>
        <div>
          <label className="label">Session</label>
          <Select
            value={sessionLabel}
            onChange={setSessionLabel}
            onBlur={t('session')}
            invalid={!!e('session')}
            options={sessionOptions}
            placeholder="Select session"
          />
          <Err msg={e('session')} />
        </div>
        <div>
          <label className="label">Password</label>
          <input
            type="password"
            value={password}
            onChange={ev => setPassword(ev.target.value)}
            onBlur={t('password')}
            aria-invalid={!!e('password')}
            placeholder={editing ? 'Leave blank to keep current' : 'Leave blank for default (Demo@1234)'}
            className="field"
          />
          <Err msg={e('password')} />
        </div>
      </div>

      <button onClick={submit} disabled={saving} className="btn">
        {saving ? 'Saving…' : saveLabel ?? (editing ? 'Save Student' : 'Register Student')}
      </button>
    </div>
  );
}

export default function RegisterStudent({ navigate }: { navigate: (s: Screen) => void }) {
  const [sections, setSections] = useState<SectionItem[]>([]);
  const [banner, setBanner] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [k, setK] = useState(0);

  useEffect(() => {
    let cancelled = false;
    adminApi
      .getSections()
      .then(list => {
        if (!cancelled) setSections(list);
      })
      .catch(err => {
        if (!cancelled) setError(err instanceof Error ? err.message : 'Failed to load sections');
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const handleCreate = async (v: StudentFormValue) => {
    const created = await adminApi.createUser({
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
    let photoMsg = '';
    if (v.files.length > 0) {
      const up = await adminApi.uploadUserPhotos(created.user_id, v.files);
      photoMsg = ` · ${up.uploaded} photo${up.uploaded === 1 ? '' : 's'} uploaded`;
    }
    setBanner(`Added ${created.arid_no ?? created.full_name} (${created.section_code ?? ''})${photoMsg}`);
    setK(x => x + 1);
  };

  return (
    <div>
      <Header title="Register Student" onBack={() => navigate('adminPanel')} />
      {error && <div className="mx-4 mt-4 card border-red-200 bg-red-50 text-sm text-red-700">{error}</div>}
      {banner && (
        <div className="mx-4 mt-4 rounded-xl bg-green-50 border border-green-200 text-green-700 text-sm font-semibold p-4">
          {banner}
        </div>
      )}
      <StudentForm key={k} sections={sections} onSave={handleCreate} />
    </div>
  );
}
