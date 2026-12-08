import type { Role } from '@/monitor/types';

/** Base URL of the FastAPI server. Override with NEXT_PUBLIC_API_URL. */
export const API_BASE_URL = process.env.NEXT_PUBLIC_API_URL || 'http://127.0.0.1:8000';

const TOKEN_KEY = 'meye_token';
const USER_KEY = 'meye_user';

/** Profile returned by /api/auth/login and /api/auth/me (never contains the password hash). */
export interface ApiUser {
  user_id: number;
  role: Role;
  full_name: string;
  email: string | null;
  employee_no: string | null;
  arid_no: string | null;
  department: string | null;
  discipline: string | null;
  session_label: string | null;
  section_id: number | null;
  section_code: string | null;
  push_enabled: boolean;
}

export interface LoginResponse {
  access_token: string;
  token_type: 'bearer';
  user: ApiUser;
}

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
  }
}

/* ---------- Session storage (browser only) ---------- */
const hasStorage = () => typeof window !== 'undefined' && !!window.localStorage;

export const session = {
  getToken(): string | null {
    return hasStorage() ? window.localStorage.getItem(TOKEN_KEY) : null;
  },
  getUser(): ApiUser | null {
    if (!hasStorage()) return null;
    try {
      const raw = window.localStorage.getItem(USER_KEY);
      return raw ? (JSON.parse(raw) as ApiUser) : null;
    } catch {
      return null;
    }
  },
  save(token: string, user: ApiUser) {
    if (!hasStorage()) return;
    window.localStorage.setItem(TOKEN_KEY, token);
    window.localStorage.setItem(USER_KEY, JSON.stringify(user));
  },
  saveUser(user: ApiUser) {
    if (hasStorage()) window.localStorage.setItem(USER_KEY, JSON.stringify(user));
  },
  clear() {
    if (!hasStorage()) return;
    window.localStorage.removeItem(TOKEN_KEY);
    window.localStorage.removeItem(USER_KEY);
  },
};

/* ---------- Typed fetch helper ---------- */
function errorMessage(body: unknown, fallback: string): string {
  const detail = (body as { detail?: unknown } | null)?.detail;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail) && detail.length) {
    const first = detail[0] as { msg?: string };
    if (first?.msg) return first.msg;
  }
  return fallback;
}

export async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.body !== undefined && !headers.has('Content-Type')) headers.set('Content-Type', 'application/json');
  const token = session.getToken();
  if (token) headers.set('Authorization', `Bearer ${token}`);

  let res: Response;
  try {
    res = await fetch(`${API_BASE_URL}${path}`, { ...init, headers });
  } catch {
    throw new ApiError(0, 'Cannot reach the server. Check that the API is running.');
  }

  const text = await res.text();
  let body: unknown = null;
  if (text) {
    try {
      body = JSON.parse(text);
    } catch {
      body = null;
    }
  }
  if (!res.ok) throw new ApiError(res.status, errorMessage(body, `Request failed (${res.status})`));
  return body as T;
}

/* ---------- Auth ---------- */
export const authApi = {
  async login(identifier: string, password: string): Promise<ApiUser> {
    const res = await apiFetch<LoginResponse>('/api/auth/login', {
      method: 'POST',
      body: JSON.stringify({ identifier: identifier.trim(), password }),
    });
    session.save(res.access_token, res.user);
    return res.user;
  },
  async me(): Promise<ApiUser> {
    const user = await apiFetch<ApiUser>('/api/auth/me');
    session.saveUser(user);
    return user;
  },
  changePassword(currentPassword: string, newPassword: string) {
    return apiFetch<{ ok: boolean }>('/api/auth/change-password', {
      method: 'POST',
      body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
    });
  },
  async setPushPreference(pushEnabled: boolean): Promise<boolean> {
    const res = await apiFetch<{ push_enabled: boolean }>('/api/auth/push-preference', {
      method: 'PATCH',
      body: JSON.stringify({ push_enabled: pushEnabled }),
    });
    const user = session.getUser();
    if (user) session.saveUser({ ...user, push_enabled: res.push_enabled });
    return res.push_enabled;
  },
  logout() {
    session.clear();
  },
};
