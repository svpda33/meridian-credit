/**
 * Meridian Credit — Stage 4 Reports & Analytics Service
 *
 * Computes deterministic portfolio, trend, credit-risk, and operational metrics
 * from the live interactive application dataset (applicationsStore) and audit log
 * (decisionService), strictly matching active filters and role scope.
 *
 * IMPORTANT GOVERNANCE & ARCHITECTURE DISCLOSURES:
 *  - Current data comes from the 14-record interactive demonstration registry in
 *    browser sessionStorage (separate from Overview Dashboard's static 148-record
 *    snapshot) until FastAPI + MySQL 8 reporting endpoints are connected.
 *  - Stage 1 (0.80) predicts a historical acceptance proxy (not verified loan eligibility).
 *  - Stage 2 (0.30) estimates repayment-risk watch probability (NOT an observed
 *    default rate and NOT model default recall).
 *  - Model predictions are decision support only and never automatic lending decisions.
 *  - Client-side role scoping is for demonstration preview only; production RBAC and
 *    row-level filtering must be enforced server-side by FastAPI + MySQL 8.
 */

import { getAppBackendBaseUrl, isBackendModeActive } from '../core/config.js';
import { apiRequest, downloadAuthenticatedBlob } from '../core/api.js';
import {
  LOAN_OFFICERS,
  LOAN_TYPES,
  WORKFLOW_STATUSES,
} from '../data/applicationsDemoData.js';
import { getAllApplications, getAvailableOfficers, getVerificationSummary } from './applicationsStore.js';
import { getDecisionAuditLog } from './decisionService.js';

export const REPORT_STATUS_OPTIONS = Object.freeze([
  ...WORKFLOW_STATUSES,
  'Approved',
  'Rejected',
]);

export const REPORT_DATE_BOUNDS = Object.freeze({
  referenceDate: '2026-12-04',
});

const MONTH_INDEX = Object.freeze({
  jan: 0,
  feb: 1,
  mar: 2,
  apr: 3,
  may: 4,
  jun: 5,
  jul: 6,
  aug: 7,
  sep: 8,
  oct: 9,
  nov: 10,
  dec: 11,
});

const VALID_DECISION_OUTCOMES = new Set([
  'Approved',
  'Rejected',
  'Returned for Additional Information',
]);

/**
 * Resolve role among the three operational roles (Manager, Loan Officer, Admin).
 */
export function resolveReportRole(role) {
  if (!role) return 'Manager';
  const r = String(role).trim().toLowerCase();
  if (!r) return 'Manager';
  if (r.includes('admin')) return 'Admin';
  if (r.includes('officer')) return 'Loan Officer';
  if (r.includes('manager')) return 'Manager';
  return 'Restricted';
}

/**
 * Role-Based Report Access Policy (Client-Side Demo Preview Only)
 *  - Manager      : Institution-wide reporting across all records
 *  - Admin        : Authorized system-level reporting across all records
 *  - Loan Officer : Strictly scoped to assigned applications only
 */
export function getReportPermissions(auth) {
  const role = resolveReportRole(auth?.roleKey || auth?.role);
  const actorName = auth?.user?.name || 'Employee';

  if (role === 'Restricted') {
    return {
      role,
      allowed: false,
      scope: 'none',
      assignedOfficerName: null,
      readOnly: true,
      canExportCsv: false,
      notice: 'Access Denied: Valid Admin, Loan Officer, or Manager role required.',
    };
  }

  if (role === 'Loan Officer') {
    return {
      role,
      allowed: true,
      scope: 'assigned_only',
      assignedOfficerName: actorName,
      readOnly: true,
      canExportCsv: true,
      notice: `Loan Officer Scope (${actorName}): Scoped to applications assigned to you.`,
    };
  }

  if (role === 'Admin') {
    return {
      role,
      allowed: true,
      scope: 'institution',
      assignedOfficerName: null,
      readOnly: true,
      canExportCsv: true,
      notice:
        'Admin Scope: Institution-wide portfolio and system oversight (no lending decision authority).',
    };
  }

  return {
    role: 'Manager',
    allowed: true,
    scope: 'institution',
    assignedOfficerName: null,
    readOnly: false,
    canExportCsv: true,
    notice:
      'Manager Scope: Institution-wide reporting across all officers, risk bands, and decisions.',
  };
}

/**
 * Parse timestamps cleanly:
 *  - ISO date ('YYYY-MM-DD') -> UTC midnight or local consistent ms
 *  - UI timestamp ('DD MMM YYYY, HH:MM') -> ms
 * Returns null if invalid or unparseable.
 */
export function parseGenuineTimestamp(value) {
  if (!value || typeof value !== 'string') return null;
  const trimmed = value.trim();

  // ISO-8601 date-only ('YYYY-MM-DD')
  const isoDateMatch = /^(\d{4})-(\d{2})-(\d{2})$/.exec(trimmed);
  if (isoDateMatch) {
    const [, y, m, d] = isoDateMatch;
    const ms = Date.UTC(Number(y), Number(m) - 1, Number(d), 0, 0, 0);
    return Number.isFinite(ms) ? ms : null;
  }

  // 'DD MMM YYYY, HH:MM' (used by applicationsStore & decisionService)
  const uiMatch = /^(\d{1,2})\s+([A-Za-z]{3})\s+(\d{4}),\s*(\d{2}):(\d{2})$/.exec(trimmed);
  if (uiMatch) {
    const [, dayStr, monStr, yearStr, hourStr, minStr] = uiMatch;
    const monIdx = MONTH_INDEX[monStr.toLowerCase()];
    if (monIdx === undefined) return null;
    const ms = Date.UTC(
      Number(yearStr),
      monIdx,
      Number(dayStr),
      Number(hourStr),
      Number(minStr),
      0
    );
    return Number.isFinite(ms) ? ms : null;
  }

  // Full ISO datetime string
  if (trimmed.includes('T') || /^\d{4}-\d{2}-\d{2}\s/.test(trimmed)) {
    const parsed = Date.parse(trimmed);
    return Number.isFinite(parsed) ? parsed : null;
  }

  return null;
}

/**
 * Return the latest valid Manager decision recorded on an application (if any).
 * Ignores malformed/non-Manager decision records and preserves newest-first ordering.
 */
export function getLatestValidManagerDecision(app) {
  const decisions = Array.isArray(app?.decisions) ? app.decisions : [];
  if (decisions.length === 0) return null;

  const valid = decisions.filter(
    (d) =>
      d &&
      VALID_DECISION_OUTCOMES.has(d.outcome) &&
      (d.role === 'Manager' || !d.role) &&
      typeof d.rationale === 'string' &&
      d.rationale.trim().length > 0
  );
  if (valid.length === 0) return null;

  // Sort stably by timestamp desc when parseable; preserve existing newest-first order on ties
  const ranked = valid.map((d, idx) => ({
    d,
    idx,
    ms: parseGenuineTimestamp(d.timestamp),
  }));
  ranked.sort((a, b) => {
    if (a.ms !== null && b.ms !== null && a.ms !== b.ms) {
      return b.ms - a.ms;
    }
    return a.idx - b.idx;
  });

  return ranked[0].d;
}

function getGenuineSubmittedTimestampMs(app) {
  if (app?.submittedAt) {
    const ms = parseGenuineTimestamp(app.submittedAt);
    if (ms !== null) return ms;
  }
  const histSubmitted = (app?.history || []).find(
    (ev) => ev?.action === 'Application Submitted' && ev?.timestamp
  );
  if (histSubmitted) {
    const ms = parseGenuineTimestamp(histSubmitted.timestamp);
    if (ms !== null) return ms;
  }
  return parseGenuineTimestamp(app?.submissionDate);
}

function isFiniteNumber(v) {
  return typeof v === 'number' && Number.isFinite(v);
}

function formatMonthLabel(ym) {
  const [y, m] = ym.split('-');
  const d = new Date(Date.UTC(Number(y), Number(m) - 1, 1));
  if (Number.isNaN(d.getTime())) return ym;
  return d.toLocaleDateString('en-GB', { month: 'short', year: 'numeric', timeZone: 'UTC' });
}

function formatDayLabel(isoDate) {
  const [y, m, d] = isoDate.split('-');
  const dt = new Date(Date.UTC(Number(y), Number(m) - 1, Number(d)));
  if (Number.isNaN(dt.getTime())) return isoDate;
  return dt.toLocaleDateString('en-GB', { day: '2-digit', month: 'short', timeZone: 'UTC' });
}

function applyScopeAndFilters(records, filters = {}, perms = null) {
  // 1. Role row-level scope (Loan Officer sees only assigned applications)
  const scoped =
    perms && perms.scope === 'assigned_only'
      ? records.filter((app) => app.assignedOfficer === perms.assignedOfficerName)
      : [...records];

  const dateFrom = (filters.dateFrom || '').trim();
  const dateTo = (filters.dateTo || '').trim();
  const status = filters.status || 'all';
  const loanType = filters.loanType || 'all';
  const officer =
    perms && perms.scope === 'assigned_only'
      ? perms.assignedOfficerName
      : (filters.officer || 'all');

  const filtered = scoped.filter((app) => {
    const subDate = String(app.submissionDate || '').slice(0, 10);
    if (dateFrom && subDate && subDate < dateFrom) return false;
    if (dateTo && subDate && subDate > dateTo) return false;
    if (dateFrom && !subDate) return false;
    if (dateTo && !subDate) return false;

    if (status !== 'all' && app.status !== status) return false;
    if (loanType !== 'all' && app.loanType !== loanType) return false;
    if (officer !== 'all' && app.assignedOfficer !== officer) return false;
    return true;
  });

  return { scoped, filtered };
}

/**
 * Pure Aggregation Engine (Exported directly for unit testing with synthetic edge datasets)
 */
export function buildReportsSnapshotFromDataset(records = [], filters = {}, auth = null, auditLog = []) {
  const perms = getReportPermissions(auth);

  if (!perms.allowed) {
    return {
      permissions: perms,
      authorized: false,
      meta: {
        datasetMode: 'Demonstration Data',
        scopedTotal: 0,
        filteredTotal: 0,
        fullInteractiveRegistryTotal: records.length,
        auditEntriesInSession: 0,
      },
      portfolio: null,
      trends: null,
      riskAnalytics: null,
      operational: null,
      filteredRecords: [],
    };
  }

  const { scoped, filtered } = applyScopeAndFilters(records, filters, perms);

  // -------------------------------------------------------------------------
  // 1. Portfolio Overview (Strict metric definitions & null safety)
  // -------------------------------------------------------------------------
  let approvedCount = 0;
  let rejectedCount = 0;
  let pendingInProgressCount = 0;
  let returnedAppsCount = 0;
  let totalRequestedAmount = 0;
  let validAmountCount = 0;
  const processingDurationsHours = [];

  for (const app of filtered) {
    if (app.status === 'Approved') approvedCount += 1;
    else if (app.status === 'Rejected') rejectedCount += 1;
    else if (WORKFLOW_STATUSES.includes(app.status)) pendingInProgressCount += 1;

    // Count unique returned applications ONCE, never once per return event
    const hasReturnedDecision =
      Array.isArray(app.decisions) &&
      app.decisions.some(
        (d) => d && d.outcome === 'Returned for Additional Information'
      );
    if (hasReturnedDecision) {
      returnedAppsCount += 1;
    }

    if (isFiniteNumber(Number(app.requestedAmount)) && app.requestedAmount !== null && app.requestedAmount !== '') {
      totalRequestedAmount += Number(app.requestedAmount);
      validAmountCount += 1;
    }

    // Genuine processing time only for finalized applications with valid non-negative timestamps
    if (app.status === 'Approved' || app.status === 'Rejected') {
      const latestDec = getLatestValidManagerDecision(app);
      const subMs = getGenuineSubmittedTimestampMs(app);
      const decMs = latestDec ? parseGenuineTimestamp(latestDec.timestamp) : null;
      if (subMs !== null && decMs !== null && decMs >= subMs) {
        processingDurationsHours.push((decMs - subMs) / (1000 * 60 * 60));
      }
    }
  }

  const finalizedCount = approvedCount + rejectedCount;
  const approvalRate = finalizedCount > 0 ? (approvedCount / finalizedCount) * 100 : null;
  const rejectionRate = finalizedCount > 0 ? (rejectedCount / finalizedCount) * 100 : null;
  const avgRequestedAmount = validAmountCount > 0 ? totalRequestedAmount / validAmountCount : null;
  const avgProcessingHours =
    processingDurationsHours.length > 0
      ? processingDurationsHours.reduce((sum, h) => sum + h, 0) / processingDurationsHours.length
      : null;

  const portfolio = {
    totalApplications: filtered.length,
    scopedTotal: scoped.length,
    approvedCount,
    rejectedCount,
    pendingInProgressCount,
    returnedAppsCount,
    finalizedCount,
    totalRequestedAmount,
    avgRequestedAmount,
    approvalRate,
    rejectionRate,
    avgProcessingHours,
    validTimestampSampleSize: processingDurationsHours.length,
  };

  // -------------------------------------------------------------------------
  // 2. Application Trends (Daily, Monthly, Status, Loan Type)
  // -------------------------------------------------------------------------
  const dailyMap = new Map();
  const monthlyMap = new Map();
  const statusMap = new Map(REPORT_STATUS_OPTIONS.map((st) => [st, 0]));
  const loanTypeMap = new Map();

  for (const app of filtered) {
    const dayKey = String(app.submissionDate || '').slice(0, 10);
    if (/^\d{4}-\d{2}-\d{2}$/.test(dayKey)) {
      dailyMap.set(dayKey, (dailyMap.get(dayKey) || 0) + 1);
      const monthKey = dayKey.slice(0, 7);
      monthlyMap.set(monthKey, (monthlyMap.get(monthKey) || 0) + 1);
    }

    const st = app.status || 'Submitted';
    statusMap.set(st, (statusMap.get(st) || 0) + 1);

    const lt = app.loanType || 'Unspecified';
    if (!loanTypeMap.has(lt)) {
      loanTypeMap.set(lt, { loanType: lt, count: 0, totalAmount: 0 });
    }
    const ltRow = loanTypeMap.get(lt);
    ltRow.count += 1;
    if (isFiniteNumber(Number(app.requestedAmount)) && app.requestedAmount !== null && app.requestedAmount !== '') {
      ltRow.totalAmount += Number(app.requestedAmount);
    }
  }

  const dailySeries = Array.from(dailyMap.entries())
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([key, count]) => ({ key, label: formatDayLabel(key), count }));

  const monthlySeries = Array.from(monthlyMap.entries())
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([key, count]) => ({ key, label: formatMonthLabel(key), count }));

  const statusDistribution = Array.from(statusMap.entries())
    .map(([status, count]) => ({ status, count }))
    .filter((item) => item.count > 0 || filtered.length === 0);

  const loanTypeDistribution = Array.from(loanTypeMap.values())
    .sort((a, b) => b.count - a.count || a.loanType.localeCompare(b.loanType))
    .map((item) => ({
      ...item,
      sharePercent: filtered.length > 0 ? (item.count / filtered.length) * 100 : 0,
    }));

  const trends = {
    dailySeries,
    monthlySeries,
    statusDistribution,
    loanTypeDistribution,
  };

  // -------------------------------------------------------------------------
  // 3. Credit Risk Analytics (Strict Separation & Valid Denominators)
  // -------------------------------------------------------------------------
  let stage1EvaluatedCount = 0;
  let stage1UnavailableCount = 0;
  let stage1AcceptedProxyCount = 0;
  let stage1RejectedProxyCount = 0;
  let stage1ProbSum = 0;

  let stage2EvaluatedCount = 0;
  let stage2UnavailableCount = 0;
  let stage2FlaggedCount = 0;
  let stage2BelowWatchCount = 0;
  let stage2ProbSum = 0;

  const riskBands = [
    { key: 'lt10', label: '< 10% Low', count: 0, isFlaggedBand: false },
    { key: '10_20', label: '10%–20%', count: 0, isFlaggedBand: false },
    { key: '20_30', label: '20%–30% Watch', count: 0, isFlaggedBand: false },
    { key: '30_45', label: '30%–45% Flagged', count: 0, isFlaggedBand: true },
    { key: 'gt45', label: '≥ 45% High', count: 0, isFlaggedBand: true },
  ];

  // Matrix rows based strictly on latest valid Manager decision vs. Stage 2 watch signal
  const matrixBuckets = {
    flagged: {
      label: 'Stage 2 Flagged (≥ 0.30 Watch)',
      total: 0,
      approved: 0,
      rejected: 0,
      returned: 0,
      awaitingDecision: 0,
    },
    belowWatch: {
      label: 'Stage 2 Below Watch (< 0.30)',
      total: 0,
      approved: 0,
      rejected: 0,
      returned: 0,
      awaitingDecision: 0,
    },
    unavailable: {
      label: 'Stage 2 Prediction Unavailable',
      total: 0,
      approved: 0,
      rejected: 0,
      returned: 0,
      awaitingDecision: 0,
    },
  };

  for (const app of filtered) {
    const fin = app.financial || {};
    const s1 = fin.stage1ProxyProb;
    const s2 = fin.stage2DefaultProb;

    if (isFiniteNumber(s1)) {
      stage1EvaluatedCount += 1;
      stage1ProbSum += s1;
      if (s1 >= 0.8) stage1AcceptedProxyCount += 1;
      else stage1RejectedProxyCount += 1;
    } else {
      stage1UnavailableCount += 1;
    }

    let matrixBucket;
    if (isFiniteNumber(s2)) {
      stage2EvaluatedCount += 1;
      stage2ProbSum += s2;
      if (s2 >= 0.3) {
        stage2FlaggedCount += 1;
        matrixBucket = matrixBuckets.flagged;
      } else {
        stage2BelowWatchCount += 1;
        matrixBucket = matrixBuckets.belowWatch;
      }

      if (s2 < 0.1) riskBands[0].count += 1;
      else if (s2 < 0.2) riskBands[1].count += 1;
      else if (s2 < 0.3) riskBands[2].count += 1;
      else if (s2 < 0.45) riskBands[3].count += 1;
      else riskBands[4].count += 1;
    } else {
      stage2UnavailableCount += 1;
      matrixBucket = matrixBuckets.unavailable;
    }

    // Classify using latest valid Manager decision
    matrixBucket.total += 1;
    const latestDec = getLatestValidManagerDecision(app);
    if (latestDec?.outcome === 'Approved') matrixBucket.approved += 1;
    else if (latestDec?.outcome === 'Rejected') matrixBucket.rejected += 1;
    else if (latestDec?.outcome === 'Returned for Additional Information') matrixBucket.returned += 1;
    else matrixBucket.awaitingDecision += 1;
  }

  const riskAnalytics = {
    stage1: {
      evaluatedCount: stage1EvaluatedCount,
      unavailableCount: stage1UnavailableCount,
      acceptedProxyCount: stage1AcceptedProxyCount,
      rejectedProxyCount: stage1RejectedProxyCount,
      acceptedProxyRate:
        stage1EvaluatedCount > 0 ? (stage1AcceptedProxyCount / stage1EvaluatedCount) * 100 : null,
      meanProxyProb: stage1EvaluatedCount > 0 ? stage1ProbSum / stage1EvaluatedCount : null,
      threshold: 0.8,
    },
    stage2: {
      evaluatedCount: stage2EvaluatedCount,
      unavailableCount: stage2UnavailableCount,
      flaggedCount: stage2FlaggedCount,
      belowWatchCount: stage2BelowWatchCount,
      flaggedShareRate:
        stage2EvaluatedCount > 0 ? (stage2FlaggedCount / stage2EvaluatedCount) * 100 : null,
      meanRiskScore: stage2EvaluatedCount > 0 ? stage2ProbSum / stage2EvaluatedCount : null,
      threshold: 0.3,
    },
    riskBands,
    decisionComparisonMatrix: [
      matrixBuckets.flagged,
      matrixBuckets.belowWatch,
      ...(matrixBuckets.unavailable.total > 0 ? [matrixBuckets.unavailable] : []),
    ],
  };

  // -------------------------------------------------------------------------
  // 4. Operational Performance (Calculable Workload & Progress Only)
  // -------------------------------------------------------------------------
  let pendingVerificationCases = 0;
  let missingRequiredDocsCases = 0;
  let readyForDecisionCount = 0;
  let escalatedForManagerCount = 0;
  let unassignedCount = 0;
  let verificationPercentSum = 0;

  const officerMap = new Map();

  for (const app of filtered) {
    const ver = getVerificationSummary(app);
    verificationPercentSum += ver.percent;

    if (app.status === 'Verification Pending') pendingVerificationCases += 1;
    if (ver.missingRequired.length > 0) missingRequiredDocsCases += 1;
    if (app.status === 'Ready for Decision Review') readyForDecisionCount += 1;
    if (app.status === 'Escalated for Manager Review') escalatedForManagerCount += 1;
    if (!app.assignedOfficer || app.assignedOfficer === 'Unassigned') unassignedCount += 1;

    const officerName = app.assignedOfficer || 'Unassigned';
    if (!officerMap.has(officerName)) {
      officerMap.set(officerName, {
        officer: officerName,
        assignedCount: 0,
        requestedVolume: 0,
        pendingVerificationCount: 0,
        readyOrEscalatedCount: 0,
        approvedCount: 0,
        rejectedCount: 0,
        recommendationNotesCount: 0,
        docPercentSum: 0,
      });
    }

    const row = officerMap.get(officerName);
    row.assignedCount += 1;
    if (isFiniteNumber(Number(app.requestedAmount)) && app.requestedAmount !== null && app.requestedAmount !== '') {
      row.requestedVolume += Number(app.requestedAmount);
    }
    if (app.status === 'Verification Pending' || ver.missingRequired.length > 0) {
      row.pendingVerificationCount += 1;
    }
    if (app.status === 'Ready for Decision Review' || app.status === 'Escalated for Manager Review') {
      row.readyOrEscalatedCount += 1;
    }
    if (app.status === 'Approved') row.approvedCount += 1;
    if (app.status === 'Rejected') row.rejectedCount += 1;
    row.docPercentSum += ver.percent;

    const recCount = (app.notes || []).filter((n) => n.type === 'Officer Recommendation').length;
    row.recommendationNotesCount += recCount;
  }

  const officerPerformance = Array.from(officerMap.values())
    .map((r) => ({
      officer: r.officer,
      assignedCount: r.assignedCount,
      requestedVolume: r.requestedVolume,
      pendingVerificationCount: r.pendingVerificationCount,
      readyOrEscalatedCount: r.readyOrEscalatedCount,
      finalizedCount: r.approvedCount + r.rejectedCount,
      approvedCount: r.approvedCount,
      rejectedCount: r.rejectedCount,
      recommendationNotesCount: r.recommendationNotesCount,
      avgDocCompletionPercent: r.assignedCount > 0 ? r.docPercentSum / r.assignedCount : null,
    }))
    .sort((a, b) => {
      if (a.officer === 'Unassigned') return 1;
      if (b.officer === 'Unassigned') return -1;
      return b.assignedCount - a.assignedCount || a.officer.localeCompare(b.officer);
    });

  const operational = {
    pendingVerificationCases,
    missingRequiredDocsCases,
    readyForDecisionCount,
    escalatedForManagerCount,
    unassignedCount,
    avgDocCompletionPercent:
      filtered.length > 0 ? verificationPercentSum / filtered.length : null,
    officerPerformance,
  };

  // Count audit entries matching scoped applications
  const filteredIds = new Set(filtered.map((a) => a.id));
  const matchingAuditEntries = (auditLog || []).filter((e) => filteredIds.has(e.applicationId)).length;

  return {
    permissions: perms,
    authorized: true,
    meta: {
      datasetMode: 'Interactive Demonstration Registry (14 Demo Applications)',
      overviewNote:
        'Metrics reflect the live 14-record interactive workspace dataset (plus session workflow & Manager decisions) — separate from the Overview Dashboard 148-record illustrative snapshot.',
      scopedTotal: scoped.length,
      filteredTotal: filtered.length,
      fullInteractiveRegistryTotal: records.length,
      auditEntriesMatchingFilter: matchingAuditEntries,
      filterOptions: {
        statuses: REPORT_STATUS_OPTIONS,
        loanTypes: LOAN_TYPES,
        officers: perms.scope === 'assigned_only' ? [perms.assignedOfficerName] : LOAN_OFFICERS,
      },
    },
    portfolio,
    trends,
    riskAnalytics,
    operational,
    filteredRecords: filtered,
    academicEvaluation: ACADEMIC_EVALUATION_SUMMARY,
  };
}

/**
 * Primary Entrypoint for Reports View
 * Consumes FastAPI `/api/v1/reports/snapshot` when backend mode is active; falls back
 * cleanly to the local interactive dataset when `appBackendBaseUrl` is null.
 */
export async function getReportsSnapshot(filters = {}, auth = null) {
  const baseUrl = getAppBackendBaseUrl();
  if (baseUrl) {
    const query = new URLSearchParams();
    if (filters.dateFrom) query.set('date_from', filters.dateFrom);
    if (filters.dateTo) query.set('date_to', filters.dateTo);
    if (filters.status && filters.status !== 'all') query.set('status', filters.status);
    if (filters.loanType && filters.loanType !== 'all') query.set('loan_type', filters.loanType);
    if (filters.officer && filters.officer !== 'all') {
      const match = getAvailableOfficers().find(
        (o) => String(o.userId) === String(filters.officer) || o.fullName === filters.officer
      );
      if (match?.userId) query.set('officer_id', String(match.userId));
    }
    const res = await apiRequest(`/api/v1/reports/snapshot?${query.toString()}`, { method: 'GET' });
    if (res.ok && res.data) {
      return res.data;
    }
    if (res.status === 403) {
      return {
        authorized: false,
        permissions: getReportPermissions(auth),
        meta: { filteredTotal: 0, scopedTotal: 0 },
      };
    }
    return {
      authorized: true,
      error: res.error || 'Failed loading reports from backend.',
      permissions: getReportPermissions(auth),
      meta: { filteredTotal: 0, scopedTotal: 0 },
      portfolio: null,
    };
  }

  return buildReportsSnapshotFromDataset(
    getAllApplications(),
    filters,
    auth,
    getDecisionAuditLog()
  );
}

export async function exportBackendReportsCsv(kind, filters = {}) {
  if (!isBackendModeActive()) return { ok: false, fallbackDemo: true };
  const query = new URLSearchParams();
  if (filters.dateFrom) query.set('date_from', filters.dateFrom);
  if (filters.dateTo) query.set('date_to', filters.dateTo);
  if (filters.status && filters.status !== 'all') query.set('status', filters.status);
  if (filters.loanType && filters.loanType !== 'all') query.set('loan_type', filters.loanType);
  if (filters.officer && filters.officer !== 'all') {
    const match = getAvailableOfficers().find(
      (o) => String(o.userId) === String(filters.officer) || o.fullName === filters.officer
    );
    if (match?.userId) query.set('officer_id', String(match.userId));
  }
  const stamp = new Date().toISOString().slice(0, 10);
  const path =
    kind === 'officers'
      ? `/api/v1/reports/officers.csv?${query.toString()}`
      : `/api/v1/reports/export.csv?${query.toString()}`;
  const filename =
    kind === 'officers'
      ? `meridian_reports_officers_${stamp}.csv`
      : `meridian_reports_applications_${stamp}.csv`;
  return downloadAuthenticatedBlob(path, filename);
}

/**
 * RFC-4180 CSV Cell Sanitization + Spreadsheet Formula-Injection Neutralization
 */
export const ACADEMIC_EVALUATION_SUMMARY = Object.freeze({
  sourceScope: 'Validated Offline Evaluation (Notebooks 04–10 & Saved Joblib Artifacts)',
  isOperationalPortfolioData: false,
  tasks: [
    {
      stage: 'Stage 1',
      taskName: 'Historical Approval Proxy',
      algorithm: 'Random Forest (4 inputs -> 66 encoded)',
      threshold: 0.80,
      evalSplit: 'Held-out test split (N = 17,880; 1,347 accepted)',
      rocAuc: 0.9463,
      prAuc: 0.6281,
      accuracy: 0.9497,
      precisionPos: 0.6462,
      recallPos: 0.7335,
      f1Pos: 0.6871,
      confusion: { tn: 15992, fp: 541, fn: 359, tp: 988 },
      baselineRef: { threshold: 0.50, fp: 1666, fn: 154, costInr: 11816000 },
      selectedCost: { fpUnitCostInr: 7000, fnUnitCostInr: 1000, totalCostInr: 4146000, costPerRecordInr: 231.88 },
      allRejectCostInr: 1347000,
      featureImportance: [
        { feature: 'employment_length', metric: 'Gini (sum)', value: 0.8280 },
        { feature: 'dti_percent', metric: 'Gini', value: 0.1061 },
        { feature: 'loan_amount', metric: 'Gini', value: 0.0596 },
        { feature: 'state', metric: 'Gini (sum)', value: 0.0063 },
      ],
    },
    {
      stage: 'Stage 2',
      taskName: 'Future Repayment-Risk Prediction',
      algorithm: 'LightGBM (Expanded 24 features)',
      threshold: 0.30,
      evalSplit: 'Temporal holdout 2015-08..2015-12 (N = 105,045; 15,440 defaults)',
      rocAuc: 0.7061,
      prAuc: 0.2855,
      accuracy: 0.6787,
      precisionPos: 0.2519,
      recallPos: 0.6021,
      f1Pos: 0.3552,
      confusion: { tn: 61997, fp: 27608, fn: 6143, tp: 9297 },
      featureImportance: [
        { feature: 'addr_state', metric: 'Split count', value: 978 },
        { feature: 'sub_grade', metric: 'Split count', value: 602 },
        { feature: 'annual_inc', metric: 'Split count', value: 274 },
        { feature: 'emp_length', metric: 'Split count', value: 237 },
        { feature: 'total_rev_hi_lim', metric: 'Split count', value: 181 },
        { feature: 'purpose', metric: 'Split count', value: 174 },
        { feature: 'dti', metric: 'Split count', value: 171 },
        { feature: 'fico_range_low', metric: 'Split count', value: 168 },
      ],
    },
  ],
  fairnessEvaluation: {
    source: 'Notebook 06 — Stage 1 Random Forest at threshold 0.50 (N = 17,880)',
    note: 'Employment tenure exhibits strong FPR/FNR disparity. Stage 2 fairness was not evaluated as protected demographic attributes are absent from the LendingClub dataset.',
    subgroups: [
      { attribute: 'Employment Length', group: '< 1 year', n: 13883, fpr: 0.000, fnr: 1.000 },
      { attribute: 'Employment Length', group: '5 years', n: 1441, fpr: 0.386, fnr: 0.145 },
      { attribute: 'Employment Length', group: '10+ years', n: 678, fpr: 0.937, fnr: 0.000 },
      { attribute: 'Employment Length', group: 'Other groups', n: 740, fpr: 0.978, fnr: 0.000 },
      { attribute: 'Employment Length', group: 'Missing', n: 620, fpr: 0.616, fnr: 0.116 },
    ],
  },
});

export function sanitizeCsvCell(value) {
  const raw = value === null || value === undefined ? '' : String(value);
  const formulaSafe = /^[=+\-@\t\r]/.test(raw) ? `'${raw}` : raw;
  if (/[",\r\n]/.test(formulaSafe)) {
    return `"${formulaSafe.replace(/"/g, '""')}"`;
  }
  return formulaSafe;
}

/**
 * Generate Filtered Applications CSV strictly matching the snapshot's filteredRecords
 */
export function generateFilteredApplicationsCsv(snapshot) {
  const rows = snapshot?.filteredRecords || [];
  const headers = [
    'Application ID',
    'Applicant',
    'State',
    'Loan Type',
    'Requested Amount (USD)',
    'Tenure',
    'Submission Date',
    'Assigned Officer',
    'Current Status',
    'DTI (%)',
    'FICO Lower Bound',
    'Revolving Util (%)',
    'Docs Verified',
    'Docs Total',
    'Missing Required Docs',
    'Stage 1 Proxy Prob (Stored Demo)',
    'Stage 2 Risk Prob (Stored Demo)',
    'Stage 2 Watch Flag (>=0.30)',
    'Latest Manager Decision',
    'Latest Decision Actor',
    'Latest Decision Timestamp',
    'Data Source',
  ];

  const dataLines = rows.map((app) => {
    const ver = getVerificationSummary(app);
    const fin = app.financial || {};
    const latestDec = getLatestValidManagerDecision(app);
    const s1Str = isFiniteNumber(fin.stage1ProxyProb) ? (fin.stage1ProxyProb * 100).toFixed(1) + '%' : 'Unavailable';
    const s2Str = isFiniteNumber(fin.stage2DefaultProb) ? (fin.stage2DefaultProb * 100).toFixed(1) + '%' : 'Unavailable';
    const flagStr = isFiniteNumber(fin.stage2DefaultProb) ? (fin.stage2DefaultProb >= 0.3 ? 'Yes' : 'No') : 'Unavailable';

    return [
      app.id,
      app.applicantName,
      app.state,
      app.loanType,
      app.requestedAmount,
      app.tenure,
      app.submissionDate,
      app.assignedOfficer,
      app.status,
      fin.dtiPercent ?? 'Unavailable',
      fin.ficoRangeLow ?? 'Unavailable',
      fin.revolvingUtil ?? 'Unavailable',
      ver.verified,
      ver.total,
      ver.missingRequired.length,
      s1Str,
      s2Str,
      flagStr,
      latestDec ? latestDec.outcome : 'None',
      latestDec ? latestDec.actor : '',
      latestDec ? latestDec.timestamp : '',
      'Interactive Demonstration Dataset (Non-Production)',
    ]
      .map(sanitizeCsvCell)
      .join(',');
  });

  return [headers.map(sanitizeCsvCell).join(','), ...dataLines].join('\r\n');
}

/**
 * Generate Filtered Officer Workload CSV strictly matching operational.officerPerformance
 */
export function generateOfficerPerformanceCsv(snapshot) {
  const rows = snapshot?.operational?.officerPerformance || [];
  const headers = [
    'Assigned Officer',
    'Assigned Applications',
    'Total Requested Amount (USD)',
    'Pending Verification / Missing Docs',
    'Ready or Escalated for Decision',
    'Finalized Decisions',
    'Approved',
    'Rejected',
    'Officer Recommendation Notes',
    'Avg Doc Completion (%)',
    'Data Source',
  ];

  const dataLines = rows.map((r) =>
    [
      r.officer,
      r.assignedCount,
      r.requestedVolume,
      r.pendingVerificationCount,
      r.readyOrEscalatedCount,
      r.finalizedCount,
      r.approvedCount,
      r.rejectedCount,
      r.recommendationNotesCount,
      r.avgDocCompletionPercent !== null ? r.avgDocCompletionPercent.toFixed(1) : 'N/A',
      'Interactive Demonstration Dataset (Non-Production)',
    ]
      .map(sanitizeCsvCell)
      .join(',')
  );

  return [headers.map(sanitizeCsvCell).join(','), ...dataLines].join('\r\n');
}
