/**
 * Application Configuration
 * Centralized environment settings for the existing external Render ML API,
 * local/deployed Main FastAPI Application Backend (`loan-app-backend`),
 * and Meridian Credit RBAC roles.
 */

function resolveBackendUrlFromLocationOrStorage() {
  if (typeof window === 'undefined') return null;
  if (window.__MERIDIAN_BACKEND_URL__) {
    return String(window.__MERIDIAN_BACKEND_URL__).replace(/\/+$/, '');
  }
  try {
    const params = new URLSearchParams(window.location.search || '');
    const paramUrl = params.get('backend');
    if (paramUrl) {
      if (paramUrl === 'off' || paramUrl === 'demo') {
        window.localStorage.removeItem('meridian_backend_url');
        return null;
      }
      const cleaned = paramUrl.replace(/\/+$/, '');
      window.localStorage.setItem('meridian_backend_url', cleaned);
      return cleaned;
    }
    const stored = window.localStorage.getItem('meridian_backend_url');
    return stored ? stored.replace(/\/+$/, '') : null;
  } catch {
    return null;
  }
}

export const APP_CONFIG = Object.freeze({
  appName: 'Loan Eligibility & Repayment Risk Decision Support',
  mlApiBaseUrl: 'https://loan-risk-api-g7ij.onrender.com',
  localMlApiBaseUrl: 'http://127.0.0.1:8000',
  // Set `window.__MERIDIAN_BACKEND_URL__ = 'http://127.0.0.1:8001'` or open `?backend=http://127.0.0.1:8001`
  // (or replace `null` below with 'http://127.0.0.1:8001' once local MySQL 8 backend is started)
  appBackendBaseUrl: null,
  recommendedLocalBackendUrl: 'http://127.0.0.1:8001',
  requestTimeoutMs: 45000,
  roles: Object.freeze([
    'loan_officer',
    'manager',
    'admin',
  ]),
});

export function getAppBackendBaseUrl() {
  const dynamicUrl = resolveBackendUrlFromLocationOrStorage();
  if (dynamicUrl) return dynamicUrl;
  return APP_CONFIG.appBackendBaseUrl
    ? String(APP_CONFIG.appBackendBaseUrl).replace(/\/+$/, '')
    : null;
}

export function isBackendModeActive() {
  return Boolean(getAppBackendBaseUrl());
}
