/**
 * HTTP Client Foundation
 * Standardized fetch wrapper supporting:
 *  - JWT Bearer Authorization headers + HttpOnly refresh cookie credentials
 *  - Automatic single-flight refresh on HTTP 401 and clean logout on expired session
 *  - Structured error extraction and authenticated file/CSV downloads
 */

import { APP_CONFIG, getAppBackendBaseUrl } from './config.js';
import { clearDemoAuthSession, getState, saveVerifiedAuthSession } from './store.js';

let activeRefreshPromise = null;

function formatApiError(payload, fallbackStatus) {
  const detail = payload?.detail;
  if (!detail) return `Request failed with HTTP ${fallbackStatus}`;
  if (typeof detail === 'string') return detail;
  if (typeof detail === 'object' && detail.message) {
    if (Array.isArray(detail.missing_fields) && detail.missing_fields.length > 0) {
      return `${detail.message} Missing: ${detail.missing_fields.join(', ')}`;
    }
    if (Array.isArray(detail.warnings) && detail.warnings.length > 0) {
      return `${detail.message} (${detail.warnings.join(' ')})`;
    }
    return detail.message;
  }
  if (Array.isArray(detail) && detail.length > 0) {
    return detail.map((d) => d.msg || JSON.stringify(d)).join('; ');
  }
  return `Request failed with HTTP ${fallbackStatus}`;
}

async function attemptSessionRefresh() {
  const baseUrl = getAppBackendBaseUrl();
  if (!baseUrl) return false;

  if (!activeRefreshPromise) {
    activeRefreshPromise = (async () => {
      try {
        const res = await fetch(`${baseUrl}/api/v1/auth/refresh`, {
          method: 'POST',
          credentials: 'include',
          headers: { Accept: 'application/json' },
        });
        if (!res.ok) return false;
        const data = await res.json();
        if (data?.access_token && data?.user) {
          saveVerifiedAuthSession({ accessToken: data.access_token, user: data.user });
          return true;
        }
        return false;
      } catch {
        return false;
      } finally {
        activeRefreshPromise = null;
      }
    })();
  }
  return activeRefreshPromise;
}

export async function requestJson(url, options = {}) {
  const controller = new AbortController();
  const timeoutMs = options.timeoutMs ?? APP_CONFIG.requestTimeoutMs;
  const timerId = window.setTimeout(() => controller.abort(), timeoutMs);
  const authToken = getState().auth?.accessToken;
  const isFormData = typeof FormData !== 'undefined' && options.body instanceof FormData;
  const useBackendAuth = Boolean(options.useBackendAuth);

  try {
    const response = await fetch(url, {
      ...options,
      credentials: useBackendAuth ? 'include' : options.credentials || 'omit',
      headers: {
        Accept: 'application/json',
        ...(!isFormData && options.body ? { 'Content-Type': 'application/json' } : {}),
        ...(useBackendAuth && authToken ? { Authorization: `Bearer ${authToken}` } : {}),
        ...(options.headers || {}),
      },
      signal: controller.signal,
    });

    // Retry once on HTTP 401 when using backend JWT auth (unless already refreshing/logging in)
    if (
      response.status === 401 &&
      useBackendAuth &&
      !options._retried &&
      !url.includes('/auth/login') &&
      !url.includes('/auth/refresh')
    ) {
      const refreshed = await attemptSessionRefresh();
      if (refreshed) {
        return requestJson(url, { ...options, _retried: true });
      }
      clearDemoAuthSession();
      if (window.location.hash !== '#/login') {
        window.location.hash = '#/login';
      }
    }

    const payload = await response.json().catch(() => null);

    if (!response.ok) {
      return {
        ok: false,
        status: response.status,
        data: null,
        error: formatApiError(payload, response.status),
        rawDetail: payload?.detail ?? null,
      };
    }

    return {
      ok: true,
      status: response.status,
      data: payload,
      error: null,
      rawDetail: null,
    };
  } catch (err) {
    return {
      ok: false,
      status: 0,
      data: null,
      error: err.name === 'AbortError' ? 'Request timed out' : err.message,
      rawDetail: null,
    };
  } finally {
    window.clearTimeout(timerId);
  }
}

export async function apiRequest(path, options = {}) {
  const baseUrl = getAppBackendBaseUrl();
  if (!baseUrl) {
    return { ok: false, status: 0, data: null, error: 'Backend URL not configured.' };
  }
  const normalizedPath = path.startsWith('/') ? path : `/${path}`;
  return requestJson(`${baseUrl}${normalizedPath}`, {
    ...options,
    useBackendAuth: true,
  });
}

export async function downloadAuthenticatedBlob(path, defaultFilename, retried = false) {
  const baseUrl = getAppBackendBaseUrl();
  if (!baseUrl) return { ok: false, error: 'Backend URL not configured.' };
  const normalizedPath = path.startsWith('/') ? path : `/${path}`;
  const authToken = getState().auth?.accessToken;

  const res = await fetch(`${baseUrl}${normalizedPath}`, {
    method: 'GET',
    credentials: 'include',
    headers: authToken ? { Authorization: `Bearer ${authToken}` } : {},
  });

  if (res.status === 401 && !retried) {
    const refreshed = await attemptSessionRefresh();
    if (refreshed) {
      return downloadAuthenticatedBlob(path, defaultFilename, true);
    }
    clearDemoAuthSession();
    window.location.hash = '#/login';
    return { ok: false, error: 'Session expired. Please sign in again.' };
  }

  if (!res.ok) {
    const errJson = await res.json().catch(() => null);
    return { ok: false, error: formatApiError(errJson, res.status) };
  }

  const blob = await res.blob();
  const blobUrl = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = blobUrl;
  a.download = defaultFilename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(blobUrl);
  return { ok: true };
}
