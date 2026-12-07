/**
 * Meridian Credit — Stage 3 Decision Review & Audit Trail Service
 *
 * Reuses the Stage 2 applicationsStore as the single source of truth for application
 * records and maintains an additive demonstration decision audit log in sessionStorage.
 *
 * IMPORTANT DISCLOSURES:
 *  - Client-side Manager authorization is a demonstration preview only and does NOT
 *    replace server-side authenticated RBAC.
 *  - Browser sessionStorage persistence is a demonstration audit implementation and
 *    is NOT a genuinely immutable production audit system.
 *  - Policy guidelines below are demonstration underwriting guidelines, not verified
 *    institutional lending policies or regulatory requirements.
 */

import { APP_CONFIG, isBackendModeActive } from '../core/config.js';
import { apiRequest, requestJson } from '../core/api.js';
import {
  getAllApplications,
  getApplicationById,
  getVerificationSummary,
  normalizeRole,
  applyDecisionTransition,
  resetDemoApplications,
  fetchApplicationDetailAsync,
} from './applicationsStore.js';

const AUDIT_STORAGE_KEY = 'meridian_demo_decision_audit_v1';

export const DECISION_OUTCOMES = Object.freeze({
  APPROVE: 'Approved',
  REJECT: 'Rejected',
  RETURN: 'Returned for Additional Information',
});

export const DECISION_REASON_CODES = Object.freeze({
  Approved: [
    'Strong Repayment Capacity & Clean Credit Profile',
    'Verified Income & Acceptable Affordability Ratio',
    'Risk Mitigated After Manual Underwriter Review',
    'Approved with Noted Risk Acknowledgement',
  ],
  Rejected: [
    'Elevated Stage 2 Repayment Risk & Affordability Pressure',
    'Excessive DTI or Revolving Credit Utilization',
    'Recent Credit Delinquency / Bureau Risk Profile',
    'Insufficient Verified Repayment Capacity',
  ],
  'Returned for Additional Information': [
    'Missing or Unverified Required Documentation',
    'Income or Employment Verification Clarification Needed',
    'Missing Loan Officer Recommendation / Underwriting Notes',
    'Requested Debt Payoff or Cash-Flow Confirmation',
  ],
});

function loadAuditLog() {
  try {
    const raw = window.sessionStorage.getItem(AUDIT_STORAGE_KEY);
    if (raw) {
      const parsed = JSON.parse(raw);
      if (Array.isArray(parsed)) return parsed;
    }
  } catch {
    // Ignore storage read issues
  }
  return [];
}

let decisionAuditLog = loadAuditLog();

function persistAuditLog() {
  try {
    window.sessionStorage.setItem(AUDIT_STORAGE_KEY, JSON.stringify(decisionAuditLog));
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

/**
 * Queue Selectors
 * - Ready queue is strictly 'Ready for Decision Review' (default view).
 * - Escalated queue is strictly 'Escalated for Manager Review' (separate secondary view).
 * - Completed / Returned includes finalized Approved/Rejected records and any record with prior decisions.
 */
export function getReadyDecisionQueue() {
  return getAllApplications().filter((app) => app.status === 'Ready for Decision Review');
}

export function getEscalatedReviewQueue() {
  return getAllApplications().filter((app) => app.status === 'Escalated for Manager Review');
}

export function getCompletedAndReturnedApplications() {
  return getAllApplications().filter(
    (app) =>
      app.status === 'Approved' ||
      app.status === 'Rejected' ||
      (Array.isArray(app.decisions) && app.decisions.length > 0)
  );
}

export function getDecisionAuditLog(applicationId = null) {
  if (!applicationId) return decisionAuditLog;
  return decisionAuditLog.filter((entry) => entry.applicationId === applicationId);
}

export function isDecisionEligibleStatus(status) {
  return status === 'Ready for Decision Review' || status === 'Escalated for Manager Review';
}

/**
 * Deterministic Queue Priority Indicator
 * Transparently scores review urgency without fabricating external SLA claims.
 */
export function computeDecisionPriority(app) {
  const ver = getVerificationSummary(app);
  const reasons = [];
  let score = 1;

  if (app.status === 'Escalated for Manager Review') {
    score += 3;
    reasons.push('Escalated for Manager review');
  }
  if (app.financial?.stage2RiskFlag) {
    score += 3;
    reasons.push(`Stage 2 risk flag (${(app.financial.stage2DefaultProb * 100).toFixed(1)}%)`);
  }
  if (ver.missingRequired.length > 0 || ver.pendingCount > 0) {
    score += 2;
    reasons.push('Incomplete document verification');
  }
  if (app.applicant?.verificationStatus === 'Not Verified') {
    score += 2;
    reasons.push('Income unverified');
  }
  if (Number(app.requestedAmount) >= 20000) {
    score += 1;
    reasons.push('Requested amount ≥ $20,000');
  }

  let level = 'Standard';
  if (score >= 5) {
    level = 'High';
  } else if (score >= 3) {
    level = 'Elevated';
  }

  return {
    level,
    score,
    reasons: reasons.length > 0 ? reasons : ['Standard review profile'],
  };
}

/**
 * Explainable Risk Indicators, Demonstration Policy Guidelines & Missing-Evidence Warnings
 */
export function evaluateRiskAndPolicy(app) {
  const fin = app.financial || {};
  const applicant = app.applicant || {};
  const ver = getVerificationSummary(app);
  const officerRecs = (app.notes || []).filter((n) => n.type === 'Officer Recommendation');

  const dti = Number(fin.dtiPercent ?? 0);
  const fico = Number(fin.ficoRangeLow ?? 0);
  const util = Number(fin.revolvingUtil ?? 0);
  const delinq = Number(fin.delinq2yrs ?? 0);
  const inq = Number(fin.inqLast6mths ?? 0);
  const creditAge = Number(fin.creditAgeYears ?? 0);
  const stage2Prob = Number(fin.stage2DefaultProb ?? 0);
  const stage1Prob = Number(fin.stage1ProxyProb ?? 0);

  // Explainable Risk Indicators derived directly from application attributes
  const explainableIndicators = [
    {
      factor: 'Debt-to-Income Ratio (DTI)',
      observed: `${dti.toFixed(1)}%`,
      impact: dti > 35 ? 'Risk Driver' : dti > 25 ? 'Watch' : 'Supportive',
      explanation:
        dti > 35
          ? 'Monthly obligations consume over 35% of gross monthly income, increasing repayment pressure.'
          : dti > 25
            ? 'Moderate obligation burden; verify stability of monthly cash flow.'
            : 'Comfortable monthly debt service headroom relative to gross income.',
    },
    {
      factor: 'Credit Score (FICO Lower Bound)',
      observed: String(fico || 'Unavailable'),
      impact: fico < 660 ? 'Risk Driver' : fico < 700 ? 'Watch' : 'Supportive',
      explanation:
        fico < 660
          ? 'Below 660 demonstration guideline; historically associated with elevated charge-off incidence.'
          : fico < 700
            ? 'Near-prime credit tier; evaluate alongside utilization and recent inquiries.'
            : 'Prime bureau standing supporting lower historical repayment risk.',
    },
    {
      factor: 'Revolving Credit Utilization',
      observed: `${util.toFixed(1)}% ($${Number(fin.revolvingBalance || 0).toLocaleString('en-US')})`,
      impact: util > 65 ? 'Risk Driver' : util > 45 ? 'Watch' : 'Supportive',
      explanation:
        util > 65
          ? 'High revolving balance utilization (> 65%) indicates tight short-term liquidity.'
          : util > 45
            ? 'Moderate revolving utilization; confirm debt payoff intent if refinancing.'
            : 'Low revolving utilization demonstrates disciplined revolving credit usage.',
    },
    {
      factor: 'Recent Delinquencies & Inquiries',
      observed: `${delinq} delinq (24m) • ${inq} inquiries (6m)`,
      impact: delinq > 0 || inq >= 3 ? 'Risk Driver' : inq >= 2 ? 'Watch' : 'Supportive',
      explanation:
        delinq > 0
          ? `${delinq} delinquency recorded within 24 months; requires explicit Manager review.`
          : inq >= 3
            ? 'Multiple recent credit inquiries (≥ 3 in 6 months) may signal credit-seeking stress.'
            : 'No recent delinquencies and restrained recent inquiry activity.',
    },
    {
      factor: 'Credit History Depth & Employment',
      observed: `${creditAge.toFixed(1)} yrs history • ${applicant.employmentLength || 'Unknown'}`,
      impact: applicant.employmentLength === '< 1 year' ? 'Watch' : creditAge >= 8 ? 'Supportive' : 'Watch',
      explanation:
        applicant.employmentLength === '< 1 year'
          ? 'Model fairness notice: Historical Stage 1 data exhibits a strong disparity for "< 1 year" employment length; do not treat Stage 1 proxy score alone as rejection evidence.'
          : 'Established credit file depth and employment tenure.',
    },
  ];

  // Demonstration Policy Guidelines (explicitly NOT verified institutional or regulatory policy)
  const requiredDocs = (app.documents || []).filter((d) => d.required);
  const verifiedRequired = requiredDocs.filter((d) => d.status === 'Verified').length;
  const allRequiredVerified = requiredDocs.length > 0 && verifiedRequired === requiredDocs.length;

  const policyChecks = [
    {
      id: 'dti',
      name: 'DTI Guideline (≤ 35%)',
      measured: `${dti.toFixed(1)}%`,
      status: dti <= 30 ? 'Pass' : dti <= 35 ? 'Review' : 'Warning',
      note: 'Demo guideline only',
    },
    {
      id: 'fico',
      name: 'FICO Floor Guideline (≥ 660)',
      measured: String(fico),
      status: fico >= 700 ? 'Pass' : fico >= 660 ? 'Review' : 'Warning',
      note: 'Demo guideline only',
    },
    {
      id: 'util',
      name: 'Revolving Utilization (≤ 60%)',
      measured: `${util.toFixed(1)}%`,
      status: util <= 50 ? 'Pass' : util <= 60 ? 'Review' : 'Warning',
      note: 'Demo guideline only',
    },
    {
      id: 'stage2',
      name: 'Stage 2 Watch Flag (< 30.0%)',
      measured: `${(stage2Prob * 100).toFixed(1)}%`,
      status: fin.stage2RiskFlag ? 'Warning' : 'Pass',
      note: 'Model threshold 0.30',
    },
    {
      id: 'income',
      name: 'Income Verification Standing',
      measured: applicant.verificationStatus || 'Unknown',
      status:
        applicant.verificationStatus === 'Verified'
          ? 'Pass'
          : applicant.verificationStatus === 'Source Verified'
            ? 'Review'
            : 'Warning',
      note: 'Evidence check',
    },
    {
      id: 'docs',
      name: 'Required Documents Complete',
      measured: `${verifiedRequired} / ${requiredDocs.length} Verified`,
      status: allRequiredVerified ? 'Pass' : 'Warning',
      note: 'Evidence check',
    },
  ];

  // Warnings requiring explicit Manager acknowledgement before Approve / Reject
  const acknowledgementWarnings = [];
  if (ver.missingRequired.length > 0) {
    acknowledgementWarnings.push(
      `Missing required document(s): ${ver.missingRequired.map((d) => d.name).join(', ')}.`
    );
  }
  const pendingRequired = requiredDocs.filter((d) => d.status === 'Pending');
  if (pendingRequired.length > 0) {
    acknowledgementWarnings.push(
      `Pending required document verification: ${pendingRequired.map((d) => d.name).join(', ')}.`
    );
  }
  if (applicant.verificationStatus === 'Not Verified') {
    acknowledgementWarnings.push('Applicant annual income is currently marked "Not Verified".');
  }
  if (fin.stage2RiskFlag) {
    acknowledgementWarnings.push(
      `Active Stage 2 Repayment Risk Flag: stored demonstration default probability is ${(stage2Prob * 100).toFixed(1)}% (≥ 30.0% watch threshold).`
    );
  }

  // Informational evidence advisories
  const advisoryWarnings = [];
  if (officerRecs.length === 0) {
    advisoryWarnings.push('No formal Loan Officer Recommendation note is currently attached to this dossier.');
  }
  if (applicant.employmentLength === '< 1 year') {
    advisoryWarnings.push('Historical Stage 1 proxy model exhibits a documented disparity for "< 1 year" employment length.');
  }

  return {
    storedPredictions: {
      sourceLabel: 'Stored Demonstration Prediction',
      stage1Prob,
      stage1Label: fin.stage1ProxyLabel || (stage1Prob >= 0.8 ? 'Accepted proxy (≥ 0.80)' : 'Rejected proxy (< 0.80)'),
      stage1Threshold: 0.8,
      stage2Prob,
      stage2RiskFlag: Boolean(fin.stage2RiskFlag),
      stage2Threshold: 0.3,
    },
    explainableIndicators,
    policyChecks,
    acknowledgementWarnings,
    advisoryWarnings,
    officerRecommendations: officerRecs,
  };
}

/**
 * Manager-Only Decision Authorization Helper (Client-Side Demo Preview)
 */
export function getDecisionPermissions(auth, app = null) {
  const role = normalizeRole(auth?.role);
  const isManager = role === 'Manager';
  const isFinalized = Boolean(app && (app.status === 'Approved' || app.status === 'Rejected'));
  const eligibleStatus = !app || isDecisionEligibleStatus(app.status);

  if (!isManager) {
    return {
      role,
      isManager: false,
      canDecide: false,
      canRunLiveStage1Check: role === 'Loan Officer',
      isFinalized,
      notice: `${role} View: Only Credit Manager can finalize Approve, Reject, or Return decisions.`,
    };
  }

  if (isFinalized) {
    return {
      role,
      isManager: true,
      canDecide: false,
      canRunLiveStage1Check: true,
      isFinalized: true,
      notice: `Final Decision Recorded (${app.status}): Previous decision records and audit entries are preserved additively and cannot be silently overwritten.`,
    };
  }

  if (!eligibleStatus) {
    return {
      role,
      isManager: true,
      canDecide: false,
      canRunLiveStage1Check: true,
      isFinalized: false,
      notice: `Application status is "${app.status}". Move the application to "Ready for Decision Review" (or "Escalated for Manager Review") in Applications Management before executing a lending decision.`,
    };
  }

  return {
    role,
    isManager: true,
    canDecide: true,
    canRunLiveStage1Check: true,
    isFinalized: false,
    notice: 'Manager Decision Authority Active (Demo Preview): You may Approve, Reject, or Return for Additional Information. A mandatory written rationale is required for every decision.',
  };
}

/**
 * Submit a Manager Lending Decision (Approve, Reject, or Return for Additional Information)
 * - Strictly restricted to Manager role
 * - Requires mandatory rationale (>= 15 characters)
 * - Requires explicit second confirmation for Approve / Reject
 * - Requires explicit warning acknowledgement if missing docs / unverified income / Stage 2 risk flag exist
 * - Preserves decision history and audit trail additively
 */
export function submitManagerDecision(
  appId,
  { outcome, reasonCode, rationale, confirmed = false, warningsAcknowledged = false },
  auth
) {
  const app = getApplicationById(appId);
  if (!app) {
    return { ok: false, error: 'Application not found.' };
  }

  const perms = getDecisionPermissions(auth, app);
  if (!perms.isManager) {
    return {
      ok: false,
      error: 'Authorization denied: Only a Manager can execute Approve, Reject, or Return decisions.',
    };
  }
  if (!perms.canDecide) {
    return {
      ok: false,
      error: perms.isFinalized
        ? `This application already has a final recorded decision (${app.status}).`
        : `Application status "${app.status}" is not currently eligible for Decision Review action.`,
    };
  }

  const validOutcomes = Object.values(DECISION_OUTCOMES);
  if (!validOutcomes.includes(outcome)) {
    return { ok: false, error: 'Invalid decision outcome requested.' };
  }

  const cleanedRationale = String(rationale || '').trim();
  if (cleanedRationale.length < 15) {
    return {
      ok: false,
      error: 'A mandatory written rationale of at least 15 characters is required for every decision.',
    };
  }

  const riskEval = evaluateRiskAndPolicy(app);
  const isFinalDecision = outcome === DECISION_OUTCOMES.APPROVE || outcome === DECISION_OUTCOMES.REJECT;

  if (isFinalDecision && !confirmed) {
    return {
      ok: false,
      error: `Explicit second confirmation is required before recording "${outcome}".`,
    };
  }

  if (isFinalDecision && riskEval.acknowledgementWarnings.length > 0 && !warningsAcknowledged) {
    return {
      ok: false,
      error: 'Please explicitly acknowledge the active risk and/or missing-evidence warnings before confirming this decision.',
    };
  }

  const actor = auth?.user?.name || 'Shiva Prasad';
  const ts = nowTimestamp();
  const ver = getVerificationSummary(app);
  const newStatus =
    outcome === DECISION_OUTCOMES.RETURN ? 'Verification Pending' : outcome;
  const resolvedReason =
    reasonCode && String(reasonCode).trim()
      ? String(reasonCode).trim()
      : (DECISION_REASON_CODES[outcome]?.[0] || outcome);

  const decisionId = `dec_${Date.now()}_${Math.floor(Math.random() * 1000)}`;
  const previousStatus = app.status;

  const transitionRes = applyDecisionTransition(app.id, {
    id: decisionId,
    outcome,
    reasonCode: resolvedReason,
    rationale: cleanedRationale,
    newStatus,
    actor,
    role: perms.role,
    timestamp: ts,
    warningsAcknowledged: isFinalDecision && riskEval.acknowledgementWarnings.length > 0,
    acknowledgedWarnings: isFinalDecision ? riskEval.acknowledgementWarnings : [],
    modelSnapshot: {
      stage1ProxyProb: app.financial?.stage1ProxyProb ?? null,
      stage2DefaultProb: app.financial?.stage2DefaultProb ?? null,
      stage2RiskFlag: Boolean(app.financial?.stage2RiskFlag),
      verificationPercent: ver.percent,
    },
  });

  if (!transitionRes.ok) {
    return transitionRes;
  }

  const eventType =
    outcome === DECISION_OUTCOMES.APPROVE
      ? 'DECISION_APPROVED'
      : outcome === DECISION_OUTCOMES.REJECT
        ? 'DECISION_REJECTED'
        : 'DECISION_RETURNED';

  // Additive cross-application audit record (never overwrites prior entries)
  const auditEntry = {
    id: `aud_${Date.now()}_${Math.floor(Math.random() * 1000)}`,
    decisionId,
    applicationId: app.id,
    applicantName: app.applicantName,
    eventType,
    outcome,
    reasonCode: resolvedReason,
    rationale: cleanedRationale,
    previousStatus,
    newStatus,
    actor,
    role: perms.role,
    timestamp: ts,
    warningsAcknowledged: isFinalDecision && riskEval.acknowledgementWarnings.length > 0,
    acknowledgedWarningsCount: isFinalDecision ? riskEval.acknowledgementWarnings.length : 0,
  };

  decisionAuditLog.unshift(auditEntry);
  persistAuditLog();

  return {
    ok: true,
    application: transitionRes.application,
    decisionEntry: transitionRes.decisionEntry,
    auditEntry,
  };
}

/**
 * Optional Non-Mutating Live Stage 1 API Verification
 * Calls POST /predict/stage1 without modifying or overwriting stored demo scores.
 */
export async function runLiveStage1ApiCheck(app) {
  if (!isBackendModeActive() && typeof document !== 'undefined') {
    return {
      ok: false,
      endpoint: null,
      checkedAt: nowTimestamp(),
      payload: null,
      response: null,
      error:
        'Live Stage 1 API checks route server-to-server through the local FastAPI backend (?backend=http://127.0.0.1:8001). Direct browser requests to Render ML are blocked by CORS.',
    };
  }

  const payload = {
    loan_amount: Number(app.requestedAmount),
    dti_percent: app.financial?.dtiPercent !== undefined ? Number(app.financial.dtiPercent) : null,
    employment_length: app.applicant?.employmentLength || null,
    state: app.state,
  };

  const candidates = [APP_CONFIG.localMlApiBaseUrl, APP_CONFIG.mlApiBaseUrl].filter(Boolean);
  let lastError = 'Live Stage 1 API is not reachable.';

  for (const baseUrl of candidates) {
    const endpoint = `${baseUrl.replace(/\/+$/, '')}/predict/stage1`;
    const res = await requestJson(endpoint, {
      method: 'POST',
      body: JSON.stringify(payload),
      timeoutMs: baseUrl === APP_CONFIG.localMlApiBaseUrl ? 2500 : 6000,
    });
    if (res.ok && res.data) {
      return {
        ok: true,
        endpoint,
        checkedAt: nowTimestamp(),
        payload,
        response: res.data,
        error: null,
      };
    }
    lastError = typeof res.error === 'string' ? res.error : JSON.stringify(res.error);
  }

  return {
    ok: false,
    endpoint: candidates[0] ? `${candidates[0]}/predict/stage1` : null,
    checkedAt: nowTimestamp(),
    payload,
    response: null,
    error: lastError,
  };
}

export function resetDecisionDemoState() {
  if (isBackendModeActive()) return;
  resetDemoApplications();
  decisionAuditLog = [];
  persistAuditLog();
}

/* ==========================================================================
   FastAPI Backend Adapters for Stage 3 Decision Review & ML Predictions
   ========================================================================== */
export async function hydrateDecisionQueuesAsync() {
  if (!isBackendModeActive()) {
    return {
      ok: true,
      ready: getReadyDecisionQueue(),
      escalated: getEscalatedReviewQueue(),
      completed: getCompletedAndReturnedApplications(),
      audit: getDecisionAuditLog(),
      mode: 'demo',
    };
  }
  const [readyRes, escRes, compRes, audRes] = await Promise.all([
    apiRequest('/api/v1/decisions/queue?queue=ready', { method: 'GET' }),
    apiRequest('/api/v1/decisions/queue?queue=escalated', { method: 'GET' }),
    apiRequest('/api/v1/decisions/queue?queue=completed', { method: 'GET' }),
    apiRequest('/api/v1/audit?limit=40', { method: 'GET' }),
  ]);
  if (!readyRes.ok) {
    return { ok: false, error: readyRes.error || 'Failed loading Decision Review queues.' };
  }
  return {
    ok: true,
    ready: readyRes.data?.items || [],
    escalated: escRes.data?.items || [],
    completed: compRes.data?.items || [],
    audit: (audRes.data?.items || []).filter((a) => String(a.eventType || '').startsWith('DECISION_')),
    mode: 'backend',
  };
}

export async function submitManagerDecisionAsync(
  appId,
  { outcome, reasonCode, rationale, confirmed = false, warningsAcknowledged = false },
  auth
) {
  if (!isBackendModeActive()) {
    return submitManagerDecision(
      appId,
      { outcome, reasonCode, rationale, confirmed, warningsAcknowledged },
      auth
    );
  }
  const current = getApplicationById(appId);
  const res = await apiRequest(`/api/v1/applications/${encodeURIComponent(appId)}/decisions`, {
    method: 'POST',
    body: JSON.stringify({
      outcome,
      reason_code: reasonCode,
      rationale,
      confirmed,
      warnings_acknowledged: warningsAcknowledged,
      expected_version: current?.version ?? null,
    }),
  });
  if (!res.ok || !res.data?.application) {
    return { ok: false, error: res.error || 'Failed recording Manager decision.' };
  }
  await fetchApplicationDetailAsync(appId);
  const updated = res.data.application;
  const latestDec = Array.isArray(updated.decisions) && updated.decisions[0] ? updated.decisions[0] : { newStatus: updated.status };
  return { ok: true, application: updated, decisionEntry: latestDec };
}

export async function runLiveStage1ApiCheckAsync(app) {
  if (!isBackendModeActive()) {
    return runLiveStage1ApiCheck(app);
  }
  const res = await apiRequest(`/api/v1/applications/${encodeURIComponent(app.id)}/predictions/stage1`, {
    method: 'POST',
    body: JSON.stringify({ persist: true }),
  });
  if (!res.ok || !res.data?.ml_response) {
    return {
      ok: false,
      endpoint: '/api/v1/applications/.../predictions/stage1',
      checkedAt: nowTimestamp(),
      response: null,
      error: res.error || 'Server-to-server Stage 1 check failed.',
    };
  }
  await fetchApplicationDetailAsync(app.id);
  return {
    ok: true,
    endpoint: res.data.endpoint,
    checkedAt: res.data.checked_at || nowTimestamp(),
    response: res.data.ml_response,
    predictionId: res.data.prediction_id,
    error: null,
  };
}

export async function runLiveStage2ApiCheckAsync(app, extraTerms = {}) {
  if (!isBackendModeActive()) {
    return {
      ok: false,
      error: 'Live Stage 2 assessment runs server-to-server through the FastAPI backend.',
    };
  }
  const res = await apiRequest(`/api/v1/applications/${encodeURIComponent(app.id)}/predictions/stage2`, {
    method: 'POST',
    body: JSON.stringify({ persist: true, ...extraTerms }),
  });
  if (!res.ok || !res.data?.ml_response) {
    return { ok: false, error: res.error || 'Stage 2 evaluation failed.', rawDetail: res.rawDetail };
  }
  await fetchApplicationDetailAsync(app.id);
  return {
    ok: true,
    endpoint: res.data.endpoint,
    checkedAt: res.data.checked_at || nowTimestamp(),
    response: res.data.ml_response,
    predictionId: res.data.prediction_id,
  };
}

export const STAGE1_EMPLOYMENT_OPTIONS = Object.freeze([
  '< 1 year',
  '1 year',
  '2 years',
  '3 years',
  '4 years',
  '5 years',
  '6 years',
  '7 years',
  '8 years',
  '9 years',
  '10+ years',
]);

export function getMissingStage2Fields(app) {
  if (!app) return ['application'];
  const fin = app.financial || {};
  const ap = app.applicant || {};
  const missing = [];
  if (!app.requestedAmount || Number(app.requestedAmount) <= 0) missing.push('loan_amnt');
  if (fin.intRate == null || Number(fin.intRate) <= 0) missing.push('int_rate');
  if (!ap.annualIncome || Number(ap.annualIncome) <= 0) missing.push('annual_inc');
  if (fin.dtiPercent == null || Number(fin.dtiPercent) < 0) missing.push('dti');
  if (fin.ficoRangeLow == null) missing.push('fico_range_low');
  if (fin.openAccounts == null) missing.push('open_acc');
  if (fin.pubRec == null) missing.push('pub_rec');
  if (fin.revolvingBalance == null) missing.push('revol_bal');
  if (fin.totalAccounts == null) missing.push('total_acc');
  if (fin.installment == null || Number(fin.installment) <= 0) missing.push('installment');
  if (fin.creditAgeYears == null) missing.push('credit_age_years');
  if (!ap.homeOwnership) missing.push('home_ownership');
  if (!app.state) missing.push('addr_state');
  if (!fin.applicationType) missing.push('application_type');
  if (!fin.subGrade) missing.push('sub_grade');
  return missing;
}

const PURPOSE_SLUG_MAP = Object.freeze({
  'Debt Consolidation': 'debt_consolidation',
  'Credit Card Refinancing': 'credit_card',
  'Home Improvement': 'home_improvement',
  'Major Purchase': 'major_purchase',
  'Auto & Mobility': 'car',
  'Small Business': 'small_business',
});

export function buildBaselineStage2Inputs(app) {
  const fin = app.financial || {};
  const ap = app.applicant || {};
  return {
    loan_amnt: Number(app.requestedAmount),
    int_rate: Number(fin.intRate),
    annual_inc: Number(ap.annualIncome),
    dti: Number(fin.dtiPercent),
    delinq_2yrs: Number(fin.delinq2yrs ?? 0),
    fico_range_low: Number(fin.ficoRangeLow),
    inq_last_6mths: Number(fin.inqLast6mths ?? 0),
    open_acc: Number(fin.openAccounts),
    pub_rec: Number(fin.pubRec),
    revol_bal: Number(fin.revolvingBalance),
    revol_util: fin.revolvingUtil != null ? Number(fin.revolvingUtil) : null,
    total_acc: Number(fin.totalAccounts),
    installment: Number(fin.installment),
    credit_age_years: Number(fin.creditAgeYears),
    mort_acc: fin.mortAcc != null ? Number(fin.mortAcc) : null,
    total_rev_hi_lim: fin.totalRevHiLim != null ? Number(fin.totalRevHiLim) : null,
    term: app.tenureMonths === 60 || String(app.tenure).includes('60') ? '60 months' : '36 months',
    emp_length: ap.employmentLength || null,
    home_ownership: ap.homeOwnership,
    verification_status: ap.verificationStatus || 'Not Verified',
    purpose: PURPOSE_SLUG_MAP[app.loanType] || String(app.loanType || 'other').toLowerCase().replace(/\s+/g, '_'),
    addr_state: app.state,
    application_type: fin.applicationType,
    sub_grade: fin.subGrade,
  };
}

export function validateStage1SimulationInputs(inputs) {
  const amount = Number(inputs.loan_amount);
  if (!Number.isFinite(amount) || amount <= 0) {
    return 'Loan amount must be greater than zero.';
  }
  if (inputs.dti_percent !== null && inputs.dti_percent !== '') {
    const dti = Number(inputs.dti_percent);
    if (!Number.isFinite(dti) || dti < 0 || dti > 999) {
      return 'DTI (%) must be a valid non-negative number.';
    }
  }
  const st = String(inputs.state || '').trim().toUpperCase();
  if (!/^[A-Z]{2}$/.test(st)) {
    return 'State must be a valid 2-letter US state code (e.g. CA, NY).';
  }
  return null;
}

/**
 * Stateless What-If Stage 1 Simulation (Exact 4-field contract, threshold 0.80).
 * Never mutates stored application, prediction, or lending decision records.
 */
export async function runStage1SimulationAsync(app, hypotheticalInput) {
  const baselineInputs = {
    loan_amount: Number(app.requestedAmount),
    dti_percent: app.financial?.dtiPercent != null ? Number(app.financial.dtiPercent) : null,
    employment_length: app.applicant?.employmentLength || null,
    state: String(app.state || '').trim().toUpperCase(),
  };

  const cleanHypo = {
    loan_amount: Number(hypotheticalInput.loan_amount),
    dti_percent:
      hypotheticalInput.dti_percent === '' || hypotheticalInput.dti_percent == null
        ? null
        : Number(hypotheticalInput.dti_percent),
    employment_length:
      hypotheticalInput.employment_length && String(hypotheticalInput.employment_length).trim()
        ? String(hypotheticalInput.employment_length).trim()
        : null,
    state: String(hypotheticalInput.state || '').trim().toUpperCase(),
  };

  const errMsg = validateStage1SimulationInputs(cleanHypo);
  if (errMsg) {
    return { ok: false, error: errMsg };
  }

  if (isBackendModeActive()) {
    const res = await apiRequest(
      `/api/v1/applications/${encodeURIComponent(app.id)}/simulate/stage1`,
      {
        method: 'POST',
        body: JSON.stringify(cleanHypo),
      }
    );
    if (!res.ok || !res.data) {
      return { ok: false, error: res.error || 'Stage 1 simulation failed.' };
    }
    return { ok: true, ...res.data };
  }

  if (!isBackendModeActive() && typeof document !== 'undefined') {
    return {
      ok: false,
      error:
        'Live What-If ML simulation routes server-to-server through the local FastAPI backend (?backend=http://127.0.0.1:8001) because Render ML rejects browser CORS preflight requests. Start local servers with .\\scripts\\start_local.ps1.',
    };
  }

  // Node test harness / offline non-browser execution: call public Render ML inference API cleanly
  const mlEndpoint = `${APP_CONFIG.mlApiBaseUrl.replace(/\/+$/, '')}/predict/stage1`;
  const [baseRes, hypoRes] = await Promise.all([
    requestJson(mlEndpoint, { method: 'POST', body: JSON.stringify(baselineInputs), timeoutMs: 12000 }),
    requestJson(mlEndpoint, { method: 'POST', body: JSON.stringify(cleanHypo), timeoutMs: 12000 }),
  ]);

  if (!baseRes.ok || !hypoRes.ok) {
    return {
      ok: false,
      error: hypoRes.error || baseRes.error || 'Could not reach Stage 1 ML API for simulation.',
    };
  }

  const baseProb = Number(baseRes.data.probabilities?.accepted_1 ?? 0);
  const hypoProb = Number(hypoRes.data.probabilities?.accepted_1 ?? 0);
  const changedFields = Object.keys(cleanHypo).filter((k) => cleanHypo[k] !== baselineInputs[k]);

  return {
    ok: true,
    stage: 'stage1',
    is_hypothetical: true,
    persisted: false,
    application_id: app.id,
    endpoint: mlEndpoint,
    threshold: 0.80,
    baseline: {
      inputs: baselineInputs,
      probability: baseProb,
      predicted_class: baseRes.data.predicted_class,
      predicted_label: baseRes.data.predicted_label,
    },
    hypothetical: {
      inputs: cleanHypo,
      probability: hypoProb,
      predicted_class: hypoRes.data.predicted_class,
      predicted_label: hypoRes.data.predicted_label,
    },
    probability_delta: Number((hypoProb - baseProb).toFixed(5)),
    changed_fields: changedFields,
    safeguard_notice:
      'Hypothetical Stage 1 simulation only (historical acceptance proxy). Saved application records and lending decisions were not modified; changing an input does not guarantee loan approval.',
  };
}

/**
 * Stateless What-If Stage 2 Simulation (Strict 24-field contract, threshold 0.30).
 * Refuses simulation if any required baseline features are missing (never fabricates).
 */
export async function runStage2SimulationAsync(app, hypotheticalOverrides) {
  const missing = getMissingStage2Fields(app);
  if (missing.length > 0) {
    return {
      ok: false,
      unavailableReason: 'STAGE2_MISSING_FEATURES',
      missingFields: missing,
      error: `Stage 2 simulation is unavailable because ${missing.length} required feature(s) are missing: ${missing.join(', ')}.`,
    };
  }

  if (isBackendModeActive()) {
    const res = await apiRequest(
      `/api/v1/applications/${encodeURIComponent(app.id)}/simulate/stage2`,
      {
        method: 'POST',
        body: JSON.stringify(hypotheticalOverrides),
      }
    );
    if (!res.ok || !res.data) {
      return { ok: false, error: res.error || 'Stage 2 simulation failed.' };
    }
    return { ok: true, ...res.data };
  }

  if (!isBackendModeActive() && typeof document !== 'undefined') {
    return {
      ok: false,
      error:
        'Live Stage 2 simulation routes server-to-server through the local FastAPI backend (?backend=http://127.0.0.1:8001) because Render ML rejects browser CORS preflight requests.',
    };
  }

  const baselineInputs = buildBaselineStage2Inputs(app);
  const hypoInputs = { ...baselineInputs, ...hypotheticalOverrides };
  const mlEndpoint = `${APP_CONFIG.mlApiBaseUrl.replace(/\/+$/, '')}/predict/stage2`;
  const [baseRes, hypoRes] = await Promise.all([
    requestJson(mlEndpoint, { method: 'POST', body: JSON.stringify(baselineInputs), timeoutMs: 12000 }),
    requestJson(mlEndpoint, { method: 'POST', body: JSON.stringify(hypoInputs), timeoutMs: 12000 }),
  ]);

  if (!baseRes.ok || !hypoRes.ok) {
    return {
      ok: false,
      error: hypoRes.error || baseRes.error || 'Could not reach Stage 2 ML API for simulation.',
    };
  }

  const baseProb = Number(baseRes.data.probabilities?.charged_off_or_default_1 ?? 0);
  const hypoProb = Number(hypoRes.data.probabilities?.charged_off_or_default_1 ?? 0);
  const changedFields = Object.keys(hypoInputs).filter((k) => hypoInputs[k] !== baselineInputs[k]);

  return {
    ok: true,
    stage: 'stage2',
    is_hypothetical: true,
    persisted: false,
    application_id: app.id,
    endpoint: mlEndpoint,
    threshold: 0.30,
    baseline: {
      inputs: baselineInputs,
      probability: baseProb,
      predicted_class: baseRes.data.predicted_class,
      predicted_label: baseRes.data.predicted_label,
    },
    hypothetical: {
      inputs: hypoInputs,
      probability: hypoProb,
      predicted_class: hypoRes.data.predicted_class,
      predicted_label: hypoRes.data.predicted_label,
    },
    probability_delta: Number((hypoProb - baseProb).toFixed(5)),
    changed_fields: changedFields,
    safeguard_notice:
      'Hypothetical Stage 2 repayment-risk simulation only. Saved application records and lending decisions were not modified.',
  };
}
