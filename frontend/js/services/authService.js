/**
 * Meridian Credit — Authentication & Role Session Service
 * Connects Login / Logout / Session Restoration to FastAPI `/api/v1/auth/*` when
 * backend mode is active, while keeping safe demo-mode compatibility otherwise.
 */

import { apiRequest } from '../core/api.js';
import { isBackendModeActive } from '../core/config.js';
import {
  clearDemoAuthSession,
  getState,
  saveVerifiedAuthSession,
} from '../core/store.js';

export function getCanonicalRoleKey(auth) {
  const raw = String(auth?.roleKey || auth?.role || '').trim().toLowerCase();
  if (!raw) return 'manager';
  if (raw.includes('admin')) return 'admin';
  if (raw.includes('officer')) return 'loan_officer';
  if (raw.includes('manager')) return 'manager';
  return 'restricted';
}

export async function loginWithBackend(email, password) {
  const res = await apiRequest('/api/v1/auth/login', {
    method: 'POST',
    body: JSON.stringify({ email, password }),
  });
  if (!res.ok || !res.data?.access_token) {
    return { ok: false, error: res.error || 'Authentication failed.' };
  }
  const session = saveVerifiedAuthSession({
    accessToken: res.data.access_token,
    user: res.data.user,
  });
  return { ok: true, session };
}

export async function fetchDemoStakeholders() {
  if (!isBackendModeActive()) {
    return {
      ok: true,
      enabled: true,
      stakeholders: [
        { role_key: 'admin', role_label: 'System Admin', email: 'admin@meridiancredit.io', full_name: 'Kiran Deshmukh' },
        { role_key: 'loan_officer', role_label: 'Loan Officer', email: 'ananya.rao@meridiancredit.io', full_name: 'Ananya Rao' },
        { role_key: 'manager', role_label: 'Credit Manager', email: 'manager@meridiancredit.io', full_name: 'Shiva Prasad' },
      ],
    };
  }
  const res = await apiRequest('/api/v1/auth/demo-stakeholders', { method: 'GET' });
  if (!res.ok || !res.data) {
    return { ok: false, enabled: false, stakeholders: [], error: res.error || 'Could not load stakeholder options.' };
  }
  return {
    ok: true,
    enabled: Boolean(res.data.enabled),
    stakeholders: Array.isArray(res.data.stakeholders) ? res.data.stakeholders : [],
  };
}

export async function enterDemoStakeholderWithBackend(roleKey) {
  const res = await apiRequest('/api/v1/auth/demo-entry', {
    method: 'POST',
    body: JSON.stringify({ role_key: roleKey }),
  });
  if (!res.ok || !res.data?.access_token) {
    return { ok: false, error: res.error || 'Stakeholder entry failed.' };
  }
  const session = saveVerifiedAuthSession({
    accessToken: res.data.access_token,
    user: res.data.user,
  });
  return { ok: true, session };
}

export async function restoreVerifiedSession() {
  if (!isBackendModeActive()) return Boolean(getState().auth?.authenticated);
  const auth = getState().auth;
  if (auth?.accessToken && auth?.authMode === 'backend') {
    const me = await apiRequest('/api/v1/auth/me', { method: 'GET' });
    if (me.ok && me.data) {
      saveVerifiedAuthSession({ accessToken: auth.accessToken, user: me.data });
      return true;
    }
  }
  const refresh = await apiRequest('/api/v1/auth/refresh', { method: 'POST' });
  if (refresh.ok && refresh.data?.access_token) {
    saveVerifiedAuthSession({
      accessToken: refresh.data.access_token,
      user: refresh.data.user,
    });
    return true;
  }
  clearDemoAuthSession();
  return false;
}

export async function logoutSession() {
  if (isBackendModeActive()) {
    await apiRequest('/api/v1/auth/logout', { method: 'POST' });
  }
  clearDemoAuthSession();
}
