/**
 * Applications Management Store & Client-Side/Backend Role Helpers
 *
 * Dual-mode architecture:
 *  - Backend Mode (`isBackendModeActive() === true`): hydrates directly from FastAPI + MySQL 8
 *    (`/api/v1/applications/*`), never using browser sessionStorage as authoritative storage.
 *  - Demo Preview Mode (`appBackendBaseUrl === null`): persists interactive demo updates in sessionStorage.
 */

import { apiRequest, downloadAuthenticatedBlob } from '../core/api.js';
import { isBackendModeActive } from '../core/config.js';
import { INITIAL_DEMO_APPLICATIONS, WORKFLOW_STATUSES, LOAN_OFFICERS } from '../data/applicationsDemoData.js';

const STORAGE_KEY = 'meridian_demo_applications_v1';

function loadApplications() {
  if (isBackendModeActive()) {
    return [];
  }
  try {
    const raw = window.sessionStorage.getItem(STORAGE_KEY);
    if (raw) {
      const parsed = JSON.parse(raw);
      if (Array.isArray(parsed) && parsed.length > 0) {
        return parsed;
      }
    }
  } catch {
    // Fallback to initial demo dataset
  }
  return structuredClone(INITIAL_DEMO_APPLICATIONS);
}

let applications = loadApplications();
let backendOfficersCache = [];

function persist() {
  try {
    window.sessionStorage.setItem(STORAGE_KEY, JSON.stringify(applications));
  } catch {
    // Ignore storage write issues
  }
}

function nowTimestamp() {
  const now = new Date();
  const datePart = now.toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' });
  const timePart = now.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit', hour12: false });
  return `${datePart}, ${timePart}`;
}

export function normalizeRole(role) {
  if (!role) return 'Manager';
  const r = String(role).trim().toLowerCase();
  if (!r) return 'Manager';
  if (r.includes('admin')) return 'Admin';
  if (r.includes('officer')) return 'Loan Officer';
  if (r.includes('manager')) return 'Manager';
  return 'Restricted';
}

/**
 * Role responsibility checks (enforced server-side in FastAPI when backend mode is active):
 *  - Manager      : view all, assign officers, supervise status, verify docs, add notes
 *  - Loan Officer : manage assigned applications (verify docs, edit financials, run ML/simulations, add recommendations)
 *  - Admin        : user/role governance, DB oversight & audit logs (no officer assignment / no loan approval)
 */
export function getRolePermissions(auth, appRecord = null) {
  const role = normalizeRole(auth?.roleKey || auth?.role);
  const actorName = auth?.user?.name || 'Employee';
  const isAssignedToOfficer = Boolean(appRecord && appRecord.assignedOfficer === actorName);

  if (role === 'Restricted') {
    return {
      role,
      readOnly: true,
      canSubmitApplication: false,
      canUploadDocuments: false,
      canAssignOfficer: false,
      canUpdateStatus: false,
      canVerifyDocuments: false,
      canEditFinancialProfile: false,
      canAddNotes: false,
      allowedNoteTypes: [],
      notice: 'Restricted View: Recognized operational role (Admin, Loan Officer, or Manager) required.',
    };
  }

  if (role === 'Admin') {
    return {
      role,
      readOnly: false,
      canSubmitApplication: false,
      canUploadDocuments: false,
      canAssignOfficer: false,
      canUpdateStatus: false,
      canVerifyDocuments: false,
      canEditFinancialProfile: false,
      canAddNotes: true,
      allowedNoteTypes: ['Internal Note'],
      notice: 'System Admin: User governance, system telemetry, and audit logs. Lending approvals belong to Managers.',
    };
  }

  if (role === 'Loan Officer') {
    return {
      role,
      readOnly: !isAssignedToOfficer,
      canSubmitApplication: true,
      canUploadDocuments: isAssignedToOfficer,
      canAssignOfficer: false,
      canUpdateStatus: isAssignedToOfficer,
      canVerifyDocuments: isAssignedToOfficer,
      canEditFinancialProfile: isAssignedToOfficer,
      canAddNotes: isAssignedToOfficer,
      allowedNoteTypes: ['Officer Recommendation', 'Internal Note'],
      notice: isAssignedToOfficer
        ? `Assigned Officer (${actorName}): Verify documents, update status, edit financials, run ML & What-If simulations.`
        : `Read-Only: Assigned to ${appRecord?.assignedOfficer || 'Unassigned'}. Modify only applications assigned to ${actorName}.`,
    };
  }

  // Manager (default)
  return {
    role: 'Manager',
    readOnly: false,
    canSubmitApplication: false,
    canUploadDocuments: true,
    canAssignOfficer: true,
    canUpdateStatus: true,
    canVerifyDocuments: true,
    canEditFinancialProfile: true,
    canAddNotes: true,
    allowedNoteTypes: ['Supervisory Note', 'Internal Note'],
    notice: 'Manager: Assign officers, verify documents, supervise workflow, and review decisions.',
  };
}

export function getAllApplications() {
  return applications;
}

export function getApplicationById(id) {
  return applications.find((a) => a.id === id) || null;
}

export function getVerificationSummary(app) {
  const docs = app?.documents || [];
  const total = docs.length;
  const verified = docs.filter((d) => d.status === 'Verified').length;
  const missingRequired = docs.filter((d) => d.required && d.status === 'Missing');
  const pendingCount = docs.filter((d) => d.status === 'Pending').length;
  const percent = total > 0 ? Math.round((verified / total) * 100) : 0;
  return { total, verified, missingRequired, pendingCount, percent };
}

export function assignApplicationOfficer(appId, newOfficer, auth) {
  const app = getApplicationById(appId);
  if (!app) return { ok: false, error: 'Application not found.' };

  const perms = getRolePermissions(auth, app);
  if (!perms.canAssignOfficer) {
    return { ok: false, error: 'Only a Manager can assign or reassign officers.' };
  }
  if (!LOAN_OFFICERS.includes(newOfficer)) {
    return { ok: false, error: 'Invalid officer selected.' };
  }
  if (app.assignedOfficer === newOfficer) {
    return { ok: false, error: `Application is already assigned to ${newOfficer}.` };
  }

  const prev = app.assignedOfficer;
  const ts = nowTimestamp();
  const actor = auth?.user?.name || 'Shiva Prasad';

  app.assignedOfficer = newOfficer;
  if (app.status === 'Submitted' && newOfficer !== 'Unassigned') {
    app.status = 'Under Review';
  }
  app.history.unshift({
    id: `h_${Date.now()}`,
    actor,
    role: perms.role,
    action: 'Officer Assigned',
    detail: `Changed assigned officer from ${prev} to ${newOfficer}.`,
    timestamp: ts,
  });

  persist();
  return { ok: true, application: app };
}

export function updateApplicationStatus(appId, newStatus, auth) {
  const app = getApplicationById(appId);
  if (!app) return { ok: false, error: 'Application not found.' };

  const perms = getRolePermissions(auth, app);
  if (!perms.canUpdateStatus) {
    return { ok: false, error: 'Your current role does not permit updating this application status.' };
  }
  if (app.status === 'Approved' || app.status === 'Rejected') {
    return {
      ok: false,
      error: `Application is finalized (${app.status}) in Decision Review and cannot be overwritten from Applications Management.`,
    };
  }
  if (!WORKFLOW_STATUSES.includes(newStatus)) {
    return { ok: false, error: 'Status not permitted in Applications Management.' };
  }
  if (app.status === newStatus) {
    return { ok: false, error: `Status is already "${newStatus}".` };
  }

  const prev = app.status;
  const ts = nowTimestamp();
  const actor = auth?.user?.name || 'Employee';

  app.status = newStatus;
  app.history.unshift({
    id: `h_${Date.now()}`,
    actor,
    role: perms.role,
    action: 'Status Updated',
    detail: `Updated status from ${prev} to ${newStatus}.`,
    timestamp: ts,
  });

  persist();
  return { ok: true, application: app };
}

export function updateDocumentStatus(appId, docId, nextStatus, auth) {
  const app = getApplicationById(appId);
  if (!app) return { ok: false, error: 'Application not found.' };

  const perms = getRolePermissions(auth, app);
  if (!perms.canVerifyDocuments) {
    return { ok: false, error: 'Your current role cannot modify document verification.' };
  }

  const doc = app.documents.find((d) => d.id === docId);
  if (!doc) return { ok: false, error: 'Document item not found.' };
  if (!['Verified', 'Pending', 'Missing'].includes(nextStatus)) {
    return { ok: false, error: 'Invalid verification state.' };
  }
  if (doc.status === nextStatus) return { ok: true, application: app };

  const prev = doc.status;
  const ts = nowTimestamp();
  const actor = auth?.user?.name || 'Employee';

  doc.status = nextStatus;
  doc.updatedBy = actor;
  doc.updatedAt = ts;

  app.history.unshift({
    id: `h_${Date.now()}`,
    actor,
    role: perms.role,
    action: 'Document Verification',
    detail: `Updated "${doc.name}" from ${prev} to ${nextStatus}.`,
    timestamp: ts,
  });

  persist();
  return { ok: true, application: app };
}

export function addInternalNote(appId, noteType, text, auth) {
  const app = getApplicationById(appId);
  if (!app) return { ok: false, error: 'Application not found.' };

  const perms = getRolePermissions(auth, app);
  if (!perms.canAddNotes) {
    return { ok: false, error: 'Your current role has read-only access and cannot add notes.' };
  }

  const cleaned = String(text || '').trim();
  if (cleaned.length < 4) {
    return { ok: false, error: 'Please enter a concise note (at least 4 characters).' };
  }

  const resolvedType = perms.allowedNoteTypes.includes(noteType)
    ? noteType
    : perms.allowedNoteTypes[0] || 'Internal Note';
  const ts = nowTimestamp();
  const actor = auth?.user?.name || 'Employee';

  app.notes.unshift({
    id: `n_${Date.now()}`,
    author: actor,
    role: perms.role,
    type: resolvedType,
    text: cleaned,
    timestamp: ts,
  });

  app.history.unshift({
    id: `h_${Date.now()}`,
    actor,
    role: perms.role,
    action: `${resolvedType} Added`,
    detail: cleaned.length > 90 ? `${cleaned.slice(0, 90)}…` : cleaned,
    timestamp: ts,
  });

  persist();
  return { ok: true, application: app };
}

/**
 * Additive decision transition hook used by Stage 3 (Decision Review).
 * Appends to app.decisions[] and app.history[] without overwriting prior entries,
 * updates app.status, and persists to the shared sessionStorage dataset.
 */
export function applyDecisionTransition(appId, transition) {
  const app = getApplicationById(appId);
  if (!app) return { ok: false, error: 'Application not found.' };

  if (!Array.isArray(app.decisions)) {
    app.decisions = [];
  }
  if (!Array.isArray(app.notes)) {
    app.notes = [];
  }
  if (!Array.isArray(app.history)) {
    app.history = [];
  }

  const previousStatus = app.status;
  app.status = transition.newStatus;

  const decisionEntry = {
    id: transition.id,
    applicationId: app.id,
    outcome: transition.outcome,
    reasonCode: transition.reasonCode,
    rationale: transition.rationale,
    previousStatus,
    newStatus: transition.newStatus,
    actor: transition.actor,
    role: transition.role,
    timestamp: transition.timestamp,
    warningsAcknowledged: Boolean(transition.warningsAcknowledged),
    acknowledgedWarnings: Array.isArray(transition.acknowledgedWarnings)
      ? [...transition.acknowledgedWarnings]
      : [],
    modelSnapshot: transition.modelSnapshot,
  };

  // Additive history: never overwrite previous decisions
  app.decisions.unshift(decisionEntry);

  // Mirror returned-for-info guidance into notes so Loan Officers see it in Stage 2
  if (transition.outcome === 'Returned for Additional Information') {
    app.notes.unshift({
      id: `n_${Date.now()}_${Math.floor(Math.random() * 1000)}`,
      author: transition.actor,
      role: transition.role,
      type: 'Supervisory Note',
      text: `[Returned from Decision Review — ${transition.reasonCode}] ${transition.rationale}`,
      timestamp: transition.timestamp,
    });
  }

  // Additive activity timeline entry
  const warnSuffix = decisionEntry.warningsAcknowledged && decisionEntry.acknowledgedWarnings.length > 0
    ? ` (Acknowledged ${decisionEntry.acknowledgedWarnings.length} risk/evidence warning${decisionEntry.acknowledgedWarnings.length === 1 ? '' : 's'}).`
    : '';
  app.history.unshift({
    id: `h_${Date.now()}_${Math.floor(Math.random() * 1000)}`,
    actor: transition.actor,
    role: transition.role,
    action: `Decision Review: ${transition.outcome}`,
    detail: `Status ${previousStatus} → ${transition.newStatus}. Reason: ${transition.reasonCode}. Rationale: ${transition.rationale}${warnSuffix}`,
    timestamp: transition.timestamp,
  });

  persist();
  return { ok: true, application: app, decisionEntry };
}

export function resetDemoApplications() {
  if (isBackendModeActive()) return applications;
  applications = structuredClone(INITIAL_DEMO_APPLICATIONS);
  persist();
  return applications;
}

/* ==========================================================================
   FastAPI + MySQL 8 Backend Integration Adapters (Used when Backend Active)
   ========================================================================== */
function upsertCachedApplication(updatedApp) {
  if (!updatedApp?.id) return;
  const idx = applications.findIndex((a) => a.id === updatedApp.id);
  if (idx >= 0) {
    applications[idx] = updatedApp;
  } else {
    applications.unshift(updatedApp);
  }
}

export function getAvailableOfficers() {
  if (isBackendModeActive() && backendOfficersCache.length > 0) {
    return backendOfficersCache;
  }
  return LOAN_OFFICERS.filter((o) => o !== 'Unassigned').map((name) => ({
    userId: null,
    fullName: name,
  }));
}

export async function hydrateApplicationsFromBackend() {
  if (!isBackendModeActive()) {
    return { ok: true, items: applications, mode: 'demo' };
  }
  const [appsRes, offRes] = await Promise.all([
    apiRequest('/api/v1/applications', { method: 'GET' }),
    apiRequest('/api/v1/users/officers', { method: 'GET' }),
  ]);
  if (offRes.ok && Array.isArray(offRes.data?.items)) {
    backendOfficersCache = offRes.data.items;
  }
  if (!appsRes.ok) {
    return { ok: false, error: appsRes.error || 'Failed loading applications from backend.' };
  }
  applications = Array.isArray(appsRes.data?.items) ? appsRes.data.items : [];
  return { ok: true, items: applications, mode: 'backend' };
}

export async function fetchApplicationDetailAsync(appId) {
  if (!isBackendModeActive()) {
    const found = getApplicationById(appId);
    return found ? { ok: true, application: found } : { ok: false, error: 'Application not found.' };
  }
  const [detailRes, offRes] = await Promise.all([
    apiRequest(`/api/v1/applications/${encodeURIComponent(appId)}`, { method: 'GET' }),
    apiRequest('/api/v1/users/officers', { method: 'GET' }),
  ]);
  if (offRes.ok && Array.isArray(offRes.data?.items)) {
    backendOfficersCache = offRes.data.items;
  }
  if (!detailRes.ok || !detailRes.data?.application) {
    return { ok: false, error: detailRes.error || 'Application not found.' };
  }
  upsertCachedApplication(detailRes.data.application);
  return { ok: true, application: detailRes.data.application };
}

export async function createApplicationAsync(payload) {
  if (!isBackendModeActive()) {
    return { ok: false, error: 'Submitting new applications requires the FastAPI + MySQL 8 backend.' };
  }
  const res = await apiRequest('/api/v1/applications', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
  if (!res.ok || !res.data?.application) {
    return { ok: false, error: res.error || 'Failed creating application.' };
  }
  upsertCachedApplication(res.data.application);
  return { ok: true, application: res.data.application };
}

export async function assignApplicationOfficerAsync(appId, officerSelection, auth) {
  if (!isBackendModeActive()) {
    return assignApplicationOfficer(appId, officerSelection, auth);
  }
  const app = getApplicationById(appId);
  let officerId = null;
  if (officerSelection && officerSelection !== 'Unassigned') {
    const match = backendOfficersCache.find(
      (o) => String(o.userId) === String(officerSelection) || o.fullName === officerSelection
    );
    officerId = match ? Number(match.userId) : Number(officerSelection) || null;
  }
  const res = await apiRequest(`/api/v1/applications/${encodeURIComponent(appId)}/assignment`, {
    method: 'PATCH',
    body: JSON.stringify({
      assigned_officer_id: officerId,
      expected_version: app?.version ?? null,
    }),
  });
  if (!res.ok || !res.data?.application) {
    return { ok: false, error: res.error || 'Officer assignment failed.' };
  }
  upsertCachedApplication(res.data.application);
  return { ok: true, application: res.data.application };
}

export async function updateApplicationStatusAsync(appId, nextStatus, auth) {
  if (!isBackendModeActive()) {
    return updateApplicationStatus(appId, nextStatus, auth);
  }
  const app = getApplicationById(appId);
  const res = await apiRequest(`/api/v1/applications/${encodeURIComponent(appId)}/status`, {
    method: 'PATCH',
    body: JSON.stringify({
      status: nextStatus,
      expected_version: app?.version ?? null,
    }),
  });
  if (!res.ok || !res.data?.application) {
    return { ok: false, error: res.error || 'Status update failed.' };
  }
  upsertCachedApplication(res.data.application);
  return { ok: true, application: res.data.application };
}

export async function updateFinancialProfileAsync(appId, patchPayload) {
  if (!isBackendModeActive()) {
    return { ok: false, error: 'Financial profile persistence requires the FastAPI + MySQL 8 backend.' };
  }
  const app = getApplicationById(appId);
  const res = await apiRequest(`/api/v1/applications/${encodeURIComponent(appId)}/financial-profile`, {
    method: 'PATCH',
    body: JSON.stringify({
      ...patchPayload,
      expected_version: app?.version ?? null,
    }),
  });
  if (!res.ok || !res.data?.application) {
    return { ok: false, error: res.error || 'Financial update failed.' };
  }
  upsertCachedApplication(res.data.application);
  return { ok: true, application: res.data.application };
}

export async function updateDocumentStatusAsync(appId, docId, nextStatus, auth) {
  if (!isBackendModeActive()) {
    return updateDocumentStatus(appId, docId, nextStatus, auth);
  }
  const res = await apiRequest(
    `/api/v1/applications/${encodeURIComponent(appId)}/documents/${encodeURIComponent(docId)}`,
    {
      method: 'PATCH',
      body: JSON.stringify({ verification_status: nextStatus }),
    }
  );
  if (!res.ok || !res.data?.application) {
    return { ok: false, error: res.error || 'Document verification update failed.' };
  }
  upsertCachedApplication(res.data.application);
  return { ok: true, application: res.data.application };
}

export async function uploadDocumentFileAsync(appId, docId, file) {
  if (!isBackendModeActive()) {
    return { ok: false, error: 'Secure file uploads require the FastAPI + MySQL 8 backend.' };
  }
  const formData = new FormData();
  formData.append('file', file);
  const res = await apiRequest(
    `/api/v1/applications/${encodeURIComponent(appId)}/documents/${encodeURIComponent(docId)}/upload`,
    {
      method: 'POST',
      body: formData,
    }
  );
  if (!res.ok || !res.data?.application) {
    return { ok: false, error: res.error || 'Document upload failed.' };
  }
  upsertCachedApplication(res.data.application);
  return { ok: true, application: res.data.application };
}

export async function downloadDocumentFileAsync(appId, docId, filename) {
  return downloadAuthenticatedBlob(
    `/api/v1/applications/${encodeURIComponent(appId)}/documents/${encodeURIComponent(docId)}/download`,
    filename || `document_${docId}`
  );
}

export async function downloadBlankApplicationTemplateAsync(format = 'xlsx') {
  if (!isBackendModeActive()) {
    return { ok: false, error: 'Downloading bank application templates requires the FastAPI backend.' };
  }
  const ext = format === 'pdf' ? 'pdf' : 'xlsx';
  const filename =
    ext === 'pdf'
      ? 'Meridian_Credit_Blank_Loan_Application.pdf'
      : 'Meridian_Credit_Blank_Loan_Application.xlsx';
  return downloadAuthenticatedBlob(`/api/v1/applications/templates/blank.${ext}`, filename);
}

export async function uploadCompletedExcelForPreviewAsync(file) {
  if (!isBackendModeActive()) {
    return { ok: false, error: 'Uploading and extracting completed Excel forms requires the FastAPI backend.' };
  }
  const formData = new FormData();
  formData.append('file', file);
  const res = await apiRequest('/api/v1/applications/import-excel', {
    method: 'POST',
    body: formData,
  });
  if (!res.ok || !res.data) {
    return { ok: false, error: res.error || 'Could not parse uploaded Excel form.' };
  }
  return { ok: true, preview: res.data };
}

export async function downloadCompletedApplicationAsync(appId, format = 'xlsx') {
  if (!isBackendModeActive()) {
    return { ok: false, error: 'Exporting saved applications requires the FastAPI + MySQL 8 backend.' };
  }
  const ext = format === 'pdf' ? 'pdf' : 'xlsx';
  return downloadAuthenticatedBlob(
    `/api/v1/applications/${encodeURIComponent(appId)}/export.${ext}`,
    `Meridian_Credit_${appId}.${ext}`
  );
}

export async function addInternalNoteAsync(appId, noteType, text, auth) {
  if (!isBackendModeActive()) {
    return addInternalNote(appId, noteType, text, auth);
  }
  const res = await apiRequest(`/api/v1/applications/${encodeURIComponent(appId)}/notes`, {
    method: 'POST',
    body: JSON.stringify({ note_type: noteType, note_text: text }),
  });
  if (!res.ok || !res.data?.application) {
    return { ok: false, error: res.error || 'Failed saving note.' };
  }
  upsertCachedApplication(res.data.application);
  return { ok: true, application: res.data.application };
}
