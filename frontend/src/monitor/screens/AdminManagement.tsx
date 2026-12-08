import { useCallback, useEffect, useState } from 'react';
import { AdminUserItem, adminApi } from '@/lib/api';
import { Screen } from '../types';
import ManageList, { Rec } from './ManageList';

function toRec(u: AdminUserItem): Rec {
  return {
    id: String(u.user_id),
    name: u.full_name,
    email: u.email ?? '',
    role: u.role === 'director' ? 'Director' : 'Admin',
    password: '',
    status: u.is_active ? 'Active' : 'Inactive',
  };
}

export default function AdminManagement({ navigate }: { navigate: (s: Screen) => void }) {
  const [items, setItems] = useState<Rec[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [admins, directors] = await Promise.all([
        adminApi.getUsers({ role: 'admin' }),
        adminApi.getUsers({ role: 'director' }),
      ]);
      setItems([...admins, ...directors].map(toRec));
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load accounts');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const handleSave = async (editing: Rec | 'new', form: Record<string, string>) => {
    const apiRole = (form.role || 'Admin').toLowerCase();
    const isActive = (form.status || 'Active') === 'Active';
    if (editing === 'new') {
      await adminApi.createUser({
        role: apiRole,
        full_name: form.name.trim(),
        email: form.email.trim(),
        password: form.password?.trim() || null,
        is_active: isActive,
      });
    } else {
      await adminApi.updateUser(Number(editing.id), {
        role: apiRole,
        full_name: form.name.trim(),
        email: form.email.trim(),
        is_active: isActive,
        ...(form.password?.trim() ? { password: form.password.trim() } : {}),
      });
    }
    await load();
  };

  const handleToggle = async (r: Rec) => {
    setError(null);
    try {
      const updated = await adminApi.toggleUserStatus(Number(r.id));
      setItems(prev => prev.map(x => (x.id === String(updated.user_id) ? toRec(updated) : x)));
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to update status');
    }
  };

  return (
    <ManageList
      title="Admin Management"
      noun="Account"
      onBack={() => navigate('adminPanel')}
      items={items}
      loading={loading}
      error={error}
      onSaveItem={handleSave}
      onToggleItem={handleToggle}
      stickyKey="adminMgmt"
      searchPlaceholder="Search name or email"
      searchKeys={['name', 'email']}
      filterGroups={[
        { key: 'role', label: 'Role', options: ['Admin', 'Director'] },
        { key: 'status', label: 'Status', options: ['Active', 'Inactive'] },
      ]}
      primary={r => r.name}
      secondary={r => `${r.role} · ${r.email}`}
      fields={[
        { key: 'name', label: 'Name' },
        { key: 'email', label: 'Email', type: 'email' },
        { key: 'role', label: 'Role', type: 'select', options: ['Admin', 'Director'] },
        { key: 'password', label: 'Password', type: 'password', required: false, placeholder: 'Leave blank for default (Demo@1234)' },
      ]}
    />
  );
}
