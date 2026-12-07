/**
 * Minimal Reactive Application Store
 * Manages shared client state including navigation, API status,
 * and client-side demonstration session state (NOTE: client-side session
 * state is for demo navigation only and does NOT enforce production authorization).
 */

const SESSION_KEY = 'meridian_demo_session_v1';

const ROLE_DISPLAY_NAMES = {
  admin: 'Admin',
  manager: 'Manager',
  loan_officer: 'Loan Officer',
};

function loadPersistedAuth() {
  try {
    const raw = window.sessionStorage.getItem(SESSION_KEY);
    if (!raw) return { authenticated: false, user: null, role: null, roleKey: null, accessToken: null, permissions: [], authMode: 'demo' };
    const parsed = JSON.parse(raw);
    if (parsed && parsed.authenticated && parsed.user?.email) {
      return parsed;
    }
  } catch {
    // Ignore storage read issues
  }
  return { authenticated: false, user: null, role: null, roleKey: null, accessToken: null, permissions: [], authMode: 'demo' };
}

const initialState = {
  route: '/',
  auth: loadPersistedAuth(),
  apiStatus: {
    healthy: null,
    checkedAt: null,
  },
};

let state = structuredClone(initialState);
const listeners = new Set();

export function getState() {
  return state;
}

export function setState(updater) {
  const patch = typeof updater === 'function' ? updater(state) : updater;
  state = { ...state, ...patch };
  listeners.forEach((listener) => listener(state));
}

export function saveDemoAuthSession(authData) {
  try {
    window.sessionStorage.setItem(SESSION_KEY, JSON.stringify(authData));
  } catch {
    // Ignore storage write issues
  }
  setState({ auth: authData });
}

export function saveVerifiedAuthSession({ accessToken, user }) {
  const roleKey = user?.role_key || null;
  const role = user?.role_label || ROLE_DISPLAY_NAMES[roleKey] || user?.role || 'Manager';
  const authData = {
    authenticated: true,
    authMode: 'backend',
    accessToken,
    roleKey,
    role,
    permissions: Array.isArray(user?.permissions) ? user.permissions : [],
    user: {
      id: user?.user_id ?? user?.id ?? null,
      email: user?.email || '',
      name: user?.full_name || user?.name || user?.email || 'Authenticated User',
      institutionId: user?.institution_id ?? null,
    },
  };
  saveDemoAuthSession(authData);
  return authData;
}

export function clearDemoAuthSession() {
  try {
    window.sessionStorage.removeItem(SESSION_KEY);
  } catch {
    // Ignore storage clear issues
  }
  setState({
    auth: { authenticated: false, user: null, role: null, roleKey: null, accessToken: null, permissions: [], authMode: 'demo' },
  });
}

export function subscribe(listener) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}
