import { useState } from 'react';
import { ApiError, authApi } from '@/lib/api';
import Header from '../components/Header';
import { Icon } from '../components/Icons';

function PasswordField({ label, value, onChange, error, disabled }: { label: string; value: string; onChange: (v: string) => void; error?: string; disabled?: boolean }) {
  const [show, setShow] = useState(false);
  return (
    <div>
      <label className="label">{label}</label>
      <div className="relative">
        <input className="field pr-12" type={show ? 'text' : 'password'} value={value} disabled={disabled} onChange={e => onChange(e.target.value)} aria-invalid={!!error} autoComplete="off" />
        <button type="button" onClick={() => setShow(v => !v)} aria-label={show ? 'Hide password' : 'Show password'} className="absolute right-0 top-0 w-12 h-12 flex items-center justify-center text-gray-500 active:opacity-60">
          <Icon name={show ? 'eyeOff' : 'eye'} size={20} />
        </button>
      </div>
      {error && <p className="text-xs font-semibold text-red-700 mt-1">{error}</p>}
    </div>
  );
}

export default function ChangePassword({ onBack }: { onBack: () => void }) {
  const [cur, setCur] = useState('');
  const [next, setNext] = useState('');
  const [conf, setConf] = useState('');
  const [saving, setSaving] = useState(false);
  const [serverError, setServerError] = useState('');
  const [done, setDone] = useState(false);

  const errs = {
    cur: cur ? '' : 'Enter your current password.',
    next: next.length >= 8 ? '' : 'Use at least 8 characters.',
    conf: conf === next && conf ? '' : 'Passwords do not match.',
  };
  const valid = !errs.cur && !errs.next && !errs.conf;
  const show = (v: string, e: string) => (v ? e : '');

  const save = async () => {
    if (!valid || saving || done) return;
    setServerError('');
    setSaving(true);
    try {
      await authApi.changePassword(cur, next);
      setDone(true);
      setTimeout(onBack, 1200);
    } catch (err) {
      setServerError(err instanceof ApiError ? err.message : 'Could not update password. Please try again.');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div>
      <Header title="Change Password" onBack={onBack} />
      <div className="px-4 pt-4 pb-24 space-y-4">
        {serverError && (
          <div role="alert" className="rounded-xl bg-red-50 border border-red-200 text-red-700 text-xs font-semibold p-3.5">
            {serverError}
          </div>
        )}
        <div className="card space-y-4">
          <PasswordField label="Current password" value={cur} disabled={saving || done} onChange={v => { setCur(v); if (serverError) setServerError(''); }} />
          <PasswordField label="New password" value={next} disabled={saving || done} onChange={v => { setNext(v); if (serverError) setServerError(''); }} error={show(next, errs.next)} />
          <PasswordField label="Confirm new password" value={conf} disabled={saving || done} onChange={v => { setConf(v); if (serverError) setServerError(''); }} error={show(conf, errs.conf)} />
        </div>
        {done && <div className="card flex items-center gap-2 text-sm font-semibold text-green-800" role="status"><Icon name="check" size={18} />Password changed successfully.</div>}
        <button className="btn" disabled={!valid || saving || done} onClick={save}>
          {saving ? 'Saving…' : 'Save Password'}
        </button>
      </div>
    </div>
  );
}
