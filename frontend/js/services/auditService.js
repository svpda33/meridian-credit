/**
 * Meridian Credit — Audit Trail, Live MySQL 8 Database Activity & User Governance Service
 */

import { apiRequest } from '../core/api.js';
import { isBackendModeActive } from '../core/config.js';
import { getAllApplications } from './applicationsStore.js';
import { getDecisionAuditLog } from './decisionService.js';

export const DATABASE_EXPLORER_ENTITIES = Object.freeze([
  { id: 'applications', label: 'Applications' },
  { id: 'financial_profiles', label: 'Financial Profiles' },
  { id: 'documents', label: 'Documents' },
  { id: 'assignments', label: 'Assignments' },
  { id: 'predictions', label: 'Model Predictions' },
  { id: 'decisions', label: 'Manager Decisions' },
  { id: 'status_history', label: 'Status History' },
  { id: 'audit_logs', label: 'Audit Logs' },
  { id: 'users', label: 'Users (Redacted)' },
]);

export async function fetchAuditLogs({ eventType = 'all', entityId = '', limit = 100 } = {}) {
  if (isBackendModeActive()) {
    const params = new URLSearchParams();
    if (eventType && eventType !== 'all') params.set('event_type', eventType);
    if (entityId && entityId.trim()) params.set('entity_id', entityId.trim());
    params.set('limit', String(limit));
    return apiRequest(`/api/v1/audit?${params.toString()}`, { method: 'GET' });
  }

  // Honest offline demo fallback reading existing session events
  const sessionDecisions = getDecisionAuditLog().map((d, idx) => ({
    auditId: idx + 1,
    eventType: d.eventType,
    entityType: 'loan_application',
    entityId: d.applicationId,
    actorEmail: d.actor,
    actorRole: d.role,
    summary: `${d.outcome} (${d.previousStatus} -> ${d.newStatus})`,
    previousState: { status: d.previousStatus },
    newState: { status: d.newStatus, reasonCode: d.reasonCode },
    createdAt: d.timestamp,
  }));

  const appHistoryEvents = getAllApplications().flatMap((app) =>
    (app.history || []).map((ev, i) => ({
      auditId: `demo_${app.id}_${i}`,
      eventType: String(ev.action || 'EVENT').toUpperCase().replace(/\s+/g, '_'),
      entityType: 'loan_application',
      entityId: app.id,
      actorEmail: ev.actor,
      actorRole: ev.role,
      summary: ev.detail,
      previousState: null,
      newState: null,
      createdAt: ev.timestamp,
    }))
  );

  const combined = [...sessionDecisions, ...appHistoryEvents].filter((ev) => {
    if (eventType !== 'all' && ev.eventType !== eventType) return false;
    if (entityId && !String(ev.entityId).toLowerCase().includes(entityId.toLowerCase())) return false;
    return true;
  });

  return {
    ok: true,
    data: { items: combined.slice(0, limit), total: combined.length, mode: 'demo' },
  };
}

export async function fetchDatabaseOverview() {
  if (!isBackendModeActive()) {
    return {
      ok: false,
      status: 0,
      error:
        'Live MySQL 8 connection requires starting the local FastAPI backend (`loan-app-backend`) and opening the frontend with `?backend=http://127.0.0.1:8001` (never simulated).',
    };
  }
  return apiRequest('/api/v1/database/overview', { method: 'GET' });
}

export async function fetchDatabaseExplorer(entity, page = 1, pageSize = 15) {
  if (!isBackendModeActive()) {
    return {
      ok: false,
      status: 0,
      error: 'Database Record Explorer queries live MySQL 8 through FastAPI and is unavailable in offline demo mode.',
    };
  }
  return apiRequest(
    `/api/v1/database/explorer/${encodeURIComponent(entity)}?page=${page}&page_size=${pageSize}`,
    { method: 'GET' }
  );
}

export async function fetchUsersAdmin() {
  if (!isBackendModeActive()) {
    return { ok: false, error: 'User management requires live FastAPI + MySQL 8 backend.' };
  }
  return apiRequest('/api/v1/users', { method: 'GET' });
}

export async function createUserAdmin(payload) {
  return apiRequest('/api/v1/users', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export async function toggleUserActiveAdmin(userId, isActive) {
  return apiRequest(`/api/v1/users/${userId}`, {
    method: 'PATCH',
    body: JSON.stringify({ is_active: isActive }),
  });
}
