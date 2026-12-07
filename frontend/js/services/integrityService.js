/**
 * Meridian Credit — Application Integrity & Anomaly Detection Frontend Service
 * Connects Application Details, Manager Decision Review, and Reports directly to FastAPI + MySQL 8.
 */

import { apiRequest, downloadAuthenticatedBlob } from '../core/api.js';
import { isBackendModeActive } from '../core/config.js';

function buildQuery(params = {}) {
  const qs = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== null && String(v).trim() !== '') {
      qs.set(k, String(v).trim());
    }
  });
  const s = qs.toString();
  return s ? `?${s}` : '';
}

export async function fetchApplicationIntegrityAsync(appCode, filters = {}) {
  if (!isBackendModeActive()) {
    return { ok: false, error: 'Application Integrity requires the FastAPI + MySQL 8 backend.' };
  }
  const res = await apiRequest(
    `/api/v1/applications/${encodeURIComponent(appCode)}/integrity-findings${buildQuery(filters)}`,
    { method: 'GET' }
  );
  if (!res.ok || !res.data) {
    return { ok: false, error: res.error || 'Could not load integrity findings.' };
  }
  return { ok: true, data: res.data };
}

export async function runApplicationIntegrityCheckAsync(appCode) {
  if (!isBackendModeActive()) {
    return { ok: false, error: 'Running integrity checks requires the FastAPI + MySQL 8 backend.' };
  }
  const res = await apiRequest(
    `/api/v1/applications/${encodeURIComponent(appCode)}/integrity-checks`,
    { method: 'POST' }
  );
  if (!res.ok || !res.data) {
    return { ok: false, error: res.error || 'Integrity check failed.' };
  }
  return { ok: true, data: res.data };
}

export async function reviewIntegrityFindingAsync(findingId, payload) {
  const res = await apiRequest(`/api/v1/integrity-findings/${encodeURIComponent(findingId)}/review`, {
    method: 'PATCH',
    body: JSON.stringify(payload),
  });
  if (!res.ok || !res.data?.finding) {
    return { ok: false, error: res.error || 'Could not save review comment.' };
  }
  return { ok: true, finding: res.data.finding };
}

export async function resolveIntegrityFindingAsync(findingId, payload) {
  const res = await apiRequest(`/api/v1/integrity-findings/${encodeURIComponent(findingId)}/resolve`, {
    method: 'POST',
    body: JSON.stringify(payload),
  });
  if (!res.ok || !res.data?.finding) {
    return { ok: false, error: res.error || 'Could not resolve finding.' };
  }
  return { ok: true, finding: res.data.finding };
}

export async function markIntegrityFalsePositiveAsync(findingId, payload) {
  const res = await apiRequest(
    `/api/v1/integrity-findings/${encodeURIComponent(findingId)}/false-positive`,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    }
  );
  if (!res.ok || !res.data?.finding) {
    return { ok: false, error: res.error || 'Could not mark finding as false positive.' };
  }
  return { ok: true, finding: res.data.finding };
}

export async function reopenIntegrityFindingAsync(findingId, payload) {
  const res = await apiRequest(`/api/v1/integrity-findings/${encodeURIComponent(findingId)}/reopen`, {
    method: 'POST',
    body: JSON.stringify(payload),
  });
  if (!res.ok || !res.data?.finding) {
    return { ok: false, error: res.error || 'Could not reopen finding.' };
  }
  return { ok: true, finding: res.data.finding };
}

export async function fetchIntegrityReportAsync(filters = {}) {
  if (!isBackendModeActive()) {
    return { ok: false, error: 'Integrity reports require the FastAPI + MySQL 8 backend.' };
  }
  const res = await apiRequest(`/api/v1/reports/integrity${buildQuery(filters)}`, { method: 'GET' });
  if (!res.ok || !res.data) {
    return { ok: false, error: res.error || 'Could not load integrity report.' };
  }
  return { ok: true, data: res.data };
}

export async function exportIntegrityReportCsvAsync(filters = {}) {
  if (!isBackendModeActive()) {
    return { ok: false, error: 'Integrity CSV export requires the FastAPI + MySQL 8 backend.' };
  }
  const stamp = new Date().toISOString().slice(0, 10);
  return downloadAuthenticatedBlob(
    `/api/v1/reports/integrity.csv${buildQuery(filters)}`,
    `meridian_integrity_findings_${stamp}.csv`
  );
}

export async function fetchIntegrityRulesAsync() {
  if (!isBackendModeActive()) {
    return { ok: false, error: 'Integrity rule configuration requires the FastAPI + MySQL 8 backend.' };
  }
  const res = await apiRequest('/api/v1/integrity/rules', { method: 'GET' });
  if (!res.ok || !res.data) {
    return { ok: false, error: res.error || 'Could not load integrity rules.' };
  }
  return { ok: true, items: res.data.items || [] };
}

export async function updateIntegrityRuleAsync(ruleId, payload) {
  if (!isBackendModeActive()) {
    return { ok: false, error: 'Integrity rule configuration requires the FastAPI + MySQL 8 backend.' };
  }
  const res = await apiRequest(`/api/v1/integrity/rules/${encodeURIComponent(ruleId)}`, {
    method: 'PATCH',
    body: JSON.stringify(payload),
  });
  if (!res.ok || !res.data?.rule) {
    return { ok: false, error: res.error || 'Could not update integrity rule.' };
  }
  return { ok: true, rule: res.data.rule };
}
