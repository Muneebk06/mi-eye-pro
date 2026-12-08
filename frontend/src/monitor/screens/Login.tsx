import { useState } from 'react';
import { ApiError, ApiUser, authApi } from '@/lib/api';

const logo = '/biit.png';

export default function Login({ onLogin }: { onLogin: (user: ApiUser) => void }) {
  const [id, setId] = useState('');
  const [password, setPassword] = useState('');
  const [show, setShow] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const ready = Boolean(id.trim() && password && !loading);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!id.trim() || !password || loading) return;
    setError('');
    setLoading(true);
    try {
      const user = await authApi.login(id, password);
      onLogin(user);
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err.message);
      } else {
        setError('Unable to sign in. Please try again.');
      }
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="login-layout min-h-screen flex flex-col bg-[#F8FAFC]">
      <div className="flex flex-col items-center justify-end pb-8 px-6" style={{ background: '#166534', borderRadius: '0 0 24px 24px', paddingTop: 'calc(env(safe-area-inset-top) + 40px)' }}>
        <div className="w-24 h-24 rounded-full bg-white flex items-center justify-center mb-4" style={{ boxShadow: '0 4px 16px rgba(0,0,0,.18)' }}>
          <img src={logo} alt="BIIT" className="w-20 h-20 rounded-full object-cover" />
        </div>
        <h1 className="text-white text-[22px] font-bold text-center">BIIT AI Classroom Monitor</h1>
        <p className="text-white/80 text-xs font-medium mt-1 text-center">Barani Institute of Information Technology</p>
      </div>

      <form onSubmit={handleSubmit} className="flex-1 px-4 pt-6 pb-8 space-y-4">
        <div>
          <h2 className="title-section !text-xl !font-bold">Sign in</h2>
          <p className="text-gray-500 text-sm mt-1">Sign in with your BIIT email, ARID No., or Employee No.</p>
        </div>

        {error && (
          <div role="alert" className="rounded-xl bg-red-50 border border-red-200 text-red-700 text-xs font-semibold p-3.5">
            {error}
          </div>
        )}

        <div>
          <label htmlFor="identifier" className="label">Email, Arid No., or Employee No.</label>
          <input
            id="identifier"
            autoComplete="username"
            value={id}
            disabled={loading}
            onChange={e => { setId(e.target.value); if (error) setError(''); }}
            placeholder="name@biit.edu.pk or 2023-ARID-3855"
            className="field"
            autoCapitalize="none"
          />
        </div>

        <div>
          <label htmlFor="password" className="label">Password</label>
          <div className="relative">
            <input
              id="password"
              autoComplete="current-password"
              type={show ? 'text' : 'password'}
              value={password}
              disabled={loading}
              onChange={e => { setPassword(e.target.value); if (error) setError(''); }}
              placeholder="••••••••"
              className="field pr-16"
            />
            <button type="button" onClick={() => setShow(!show)} className="absolute right-0 top-0 h-12 px-4 text-xs font-semibold text-gray-500 active:opacity-60">
              {show ? 'Hide' : 'Show'}
            </button>
          </div>
        </div>

        <button type="submit" disabled={!ready} className="btn">
          {loading ? 'Signing in…' : 'Sign In'}
        </button>
      </form>
    </div>
  );
}
