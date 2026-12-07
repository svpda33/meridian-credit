/**
 * Meridian Credit — Stage 3 Decision Dossier (#/workspace/decision-review/:id)
 *
 * Consolidates all underwriting evidence for Manager determination:
 *  - Stored Demonstration Predictions (clearly separated from human lending decisions)
 *  - Optional non-mutating Live Stage 1 API verification
 *  - Explainable Risk Indicators, Demonstration Policy Guidelines, Missing-Evidence Warnings
 *  - Officer Recommendations, Applicant/Loan/Financial/Document summaries
 *  - Manager-only Approve, Reject (two-step confirmation + warning acknowledgement), and Return workflow
 *  - Additive Decision History and Session Audit Trail with demo storage disclosure
 */

import { navigate } from '../core/router.js';
import { isBackendModeActive } from '../core/config.js';
import { getState, saveDemoAuthSession } from '../core/store.js';
import { renderIcon } from '../components/brand.js';
import { DEMO_ROLES } from '../data/applicationsDemoData.js';
import {
  fetchApplicationDetailAsync,
  getApplicationById,
  getVerificationSummary,
} from '../services/applicationsStore.js';
import {
  DECISION_OUTCOMES,
  DECISION_REASON_CODES,
  computeDecisionPriority,
  evaluateRiskAndPolicy,
  getDecisionPermissions,
  getDecisionAuditLog,
  submitManagerDecisionAsync,
  runLiveStage1ApiCheckAsync,
} from '../services/decisionService.js';
import { fetchApplicationIntegrityAsync } from '../services/integrityService.js';
import { bindIntegrityPanelEvents, renderIntegrityPanelMarkup } from '../components/integrityPanel.js';
import { getWorkflowStatusClass } from './applicationsView.js';
import { getPriorityPillClass, getDecisionOutcomePillClass } from './decisionReviewView.js';
import { mountWorkspaceShell } from './workspaceShell.js';

function formatCurrency(value) {
  if (value === null || value === undefined) return 'Unavailable';
  return `$${Number(value).toLocaleString('en-US')}`;
}

function formatDate(isoDate) {
  const d = new Date(`${isoDate}T00:00:00`);
  if (Number.isNaN(d.getTime())) return isoDate;
  return d.toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' });
}

function formatPct(decimalVal) {
  if (decimalVal === null || decimalVal === undefined) return 'Unavailable';
  return `${(Number(decimalVal) * 100).toFixed(1)}%`;
}

function escapeHtml(str) {
  return String(str ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function getDocPillClass(status) {
  if (status === 'Verified') return 'ws-status-pill--approved';
  if (status === 'Missing') return 'ws-status-pill--review';
  return 'ws-status-pill--pending';
}

function getPolicyPillClass(status) {
  if (status === 'Pass' || status === 'Supportive') return 'dr-pill--pass';
  if (status === 'Review' || status === 'Watch') return 'dr-pill--review';
  return 'dr-pill--warning';
}

function getHeaderStatusPill(status) {
  if (status === 'Approved') return `<span class="dr-pill dr-pill--approved">Approved</span>`;
  if (status === 'Rejected') return `<span class="dr-pill dr-pill--rejected">Rejected</span>`;
  return `<span class="app-status ${getWorkflowStatusClass(status)}">${escapeHtml(status)}</span>`;
}

export function mountDecisionDossierView(root, applicationId) {
  return mountWorkspaceShell(
    root,
    { activeNavId: 'decision-review', pageLabel: `Decision Dossier ${applicationId}` },
    (outlet) => {
      const cleanups = [];
      let isDisposed = false;
      cleanups.push(() => {
        isDisposed = true;
      });
      const backendActive = isBackendModeActive();
      let flashFeedback = null;
      let loadError = null;
      // Ephemeral UI state (non-mutating, never overwrites stored app data)
      let liveStage1State = { status: 'idle', result: null };
      let draftState = {
        rationale: '',
        reasonCode: DECISION_REASON_CODES.Approved[0],
        pendingOutcome: null, // 'Approved' | 'Rejected' | 'Returned for Additional Information' | null
        warningsAcknowledged: false,
      };
      const integrityState = {
        data: null,
        loading: false,
        error: null,
        activeAction: null,
      };

      const renderDossier = () => {
        if (isDisposed) return;
        const app = getApplicationById(applicationId);
        const auth = getState().auth;

        if (!app) {
          outlet.innerHTML = `
            <a href="#/workspace/decision-review" class="dossier-breadcrumb" data-route="/workspace/decision-review">
              ${renderIcon('arrowLeft')}
              <span>Back to Decision Review Queue</span>
            </a>
            <article class="ws-planned-card">
              <h1 style="font-size: 1.4rem;">${loadError ? 'Unable to Load Dossier' : 'Application Not Found'}</h1>
              <p style="font-size: 0.9rem; color: var(--color-text-secondary);">
                ${
                  loadError
                    ? escapeHtml(loadError)
                    : `No ${backendActive ? 'MySQL 8' : 'demonstration'} record matches ID <code>${escapeHtml(applicationId)}</code>.`
                }
              </p>
              <div>
                <a href="#/workspace/decision-review" class="btn btn--primary btn--sm" data-route="/workspace/decision-review">
                  Return to Decision Review Queue
                </a>
              </div>
            </article>
          `;
          return;
        }

        const perms = getDecisionPermissions(auth, app);
        if (!perms.isManager) {
          const dest = perms.role === 'Admin' ? '/workspace/audit' : `/workspace/applications/${app.id}`;
          navigate(dest);
          return;
        }
        const ver = getVerificationSummary(app);
        const priority = computeDecisionPriority(app);
        const riskEval = evaluateRiskAndPolicy(app);
        const unresolvedHighMedIntegrity = (integrityState.data?.findings || []).filter(
          (f) => (f.status === 'Open' || f.status === 'Under Review') && (f.severity === 'High' || f.severity === 'Medium')
        );
        if (unresolvedHighMedIntegrity.length > 0) {
          const codes = unresolvedHighMedIntegrity.map((f) => `${f.findingCode} (${f.severity})`).join(', ');
          riskEval.acknowledgementWarnings.push(
            `Unresolved High/Medium integrity finding(s) require Manager acknowledgement: ${codes}.`
          );
        }
        const appDecisions = Array.isArray(app.decisions) ? app.decisions : [];
        const appAuditEntries = getDecisionAuditLog(app.id);

        const activeReasonOptions =
          draftState.pendingOutcome && DECISION_REASON_CODES[draftState.pendingOutcome]
            ? DECISION_REASON_CODES[draftState.pendingOutcome]
            : [
                ...DECISION_REASON_CODES.Approved,
                ...DECISION_REASON_CODES.Rejected,
                ...DECISION_REASON_CODES['Returned for Additional Information'],
              ];

        const requiresWarningAck =
          (draftState.pendingOutcome === DECISION_OUTCOMES.APPROVE ||
            draftState.pendingOutcome === DECISION_OUTCOMES.REJECT) &&
          riskEval.acknowledgementWarnings.length > 0;

        outlet.innerHTML = `
          <div>
            <a href="#/workspace/decision-review" class="dossier-breadcrumb" data-route="/workspace/decision-review">
              ${renderIcon('arrowLeft')}
              <span>Back to Decision Review Queue</span>
            </a>

            <div class="ws-page-header">
              <div>
                <span class="ws-page-header__eyebrow">DECISION REVIEW DOSSIER • ${backendActive ? 'LIVE MYSQL RECORD' : 'DEMO RECORD'}</span>
                <div class="cluster">
                  <h1 class="ws-page-header__title">${escapeHtml(app.applicantName)}</h1>
                  <span class="app-count-badge">${escapeHtml(app.id)}</span>
                  ${getHeaderStatusPill(app.status)}
                  <span class="dr-pill ${getPriorityPillClass(priority.level)}">${priority.level} Priority</span>
                </div>
                <p class="ws-page-header__desc">
                  ${escapeHtml(app.loanType)} • ${formatCurrency(app.requestedAmount)} (${escapeHtml(app.tenure)}) • Assigned to ${escapeHtml(app.assignedOfficer)} • Submitted ${formatDate(app.submissionDate)}
                </p>
              </div>

              <div class="cluster">
                <a href="#/workspace/applications/${app.id}" class="btn btn--outline btn--sm" data-route="/workspace/applications/${app.id}">
                  Open in Applications
                </a>
              </div>
            </div>
          </div>

          ${
            flashFeedback
              ? `<div class="inline-feedback inline-feedback--${flashFeedback.type}" role="status">${escapeHtml(flashFeedback.text)}</div>`
              : ''
          }

          <!-- Summary Strip -->
          <section class="dossier-summary-strip" aria-label="Decision review summary metrics">
            <div class="dossier-summary-cell">
              <span class="dossier-summary-cell__label">Requested Amount</span>
              <span class="dossier-summary-cell__value">${formatCurrency(app.requestedAmount)}</span>
            </div>
            <div class="dossier-summary-cell">
              <span class="dossier-summary-cell__label">DTI / FICO</span>
              <span class="dossier-summary-cell__value">${app.financial.dtiPercent}% • ${app.financial.ficoRangeLow}</span>
            </div>
            <div class="dossier-summary-cell">
              <span class="dossier-summary-cell__label">Documents Verified</span>
              <span class="dossier-summary-cell__value">${ver.verified} / ${ver.total} (${ver.percent}%)</span>
            </div>
            <div class="dossier-summary-cell">
              <span class="dossier-summary-cell__label">Stage 1 (Stored Demo)</span>
              <span class="dossier-summary-cell__value">${formatPct(riskEval.storedPredictions.stage1Prob)}</span>
            </div>
            <div class="dossier-summary-cell">
              <span class="dossier-summary-cell__label">Stage 2 Risk (Stored Demo)</span>
              <span class="dossier-summary-cell__value" style="${riskEval.storedPredictions.stage2RiskFlag ? 'color: var(--color-primary);' : ''}">
                ${formatPct(riskEval.storedPredictions.stage2Prob)}${riskEval.storedPredictions.stage2RiskFlag ? ' • Flag' : ''}
              </span>
            </div>
          </section>

          <!-- TWO-COLUMN DECISION DOSSIER -->
          <div class="dossier-layout">
            <!-- LEFT: RISK ASSESSMENT, POLICY GUIDELINES & CONSOLIDATED EVIDENCE -->
            <div class="dossier-main">
              ${
                backendActive
                  ? renderIntegrityPanelMarkup({
                      integrityData: integrityState.data,
                      loading: integrityState.loading,
                      error: integrityState.error,
                      activeAction: integrityState.activeAction,
                      canRunCheck: perms.role === 'Manager' || perms.role === 'Admin',
                      canReview: perms.role === 'Manager',
                      canReopen: perms.role === 'Manager',
                      compactHeading: 'Application Integrity & Anomaly Review',
                    })
                  : ''
              }
              <!-- 1. Risk Assessment & Demonstration Policy Guidelines -->
              <section class="ws-panel" aria-labelledby="sec-dr-risk">
                <div class="ws-panel__header">
                  <div>
                    <h2 id="sec-dr-risk" class="ws-panel__title">Risk Assessment</h2>
                  </div>
                  <span class="app-count-badge">Decision Support Only</span>
                </div>

                <div class="dr-model-disclaimer" role="note">
                  Stage 1 (historical approval proxy) and Stage 2 (repayment risk) scores are decision-support signals; Credit Managers retain final authority.
                </div>

                <!-- Missing Evidence / Active Risk Warnings -->
                ${
                  riskEval.acknowledgementWarnings.length > 0 || riskEval.advisoryWarnings.length > 0
                    ? `
                      <div class="missing-alert" role="alert">
                        <strong>Pre-Decision Warnings &amp; Evidence Advisories:</strong>
                        <ul class="dr-warning-list">
                          ${riskEval.acknowledgementWarnings
                            .map((w) => `<li><strong>Requires Acknowledgement:</strong> ${escapeHtml(w)}</li>`)
                            .join('')}
                          ${riskEval.advisoryWarnings
                            .map((w) => `<li><strong>Advisory:</strong> ${escapeHtml(w)}</li>`)
                            .join('')}
                        </ul>
                      </div>
                    `
                    : ''
                }

                <!-- Stored Demonstration Model Cards -->
                <div class="dr-model-grid">
                  <div class="dr-model-box">
                    <div class="dr-model-box__head">
                      <span class="dr-model-box__title">Stage 1 Eligibility Screening</span>
                      <span class="dr-model-box__source">Stored Demonstration Prediction</span>
                    </div>
                    <div class="dr-model-box__metric">${formatPct(riskEval.storedPredictions.stage1Prob)}</div>
                    <div class="dr-model-box__meta">
                      <strong>${escapeHtml(riskEval.storedPredictions.stage1Label)}</strong> (Threshold: 0.80). Historical accepted-versus-rejected proxy only — not verified loan eligibility.
                    </div>
                  </div>

                  <div class="dr-model-box">
                    <div class="dr-model-box__head">
                      <span class="dr-model-box__title">Stage 2 Repayment Risk</span>
                      <span class="dr-model-box__source">Stored Demonstration Prediction</span>
                    </div>
                    <div class="dr-model-box__metric ${riskEval.storedPredictions.stage2RiskFlag ? 'dr-model-box__metric--flagged' : ''}">
                      ${formatPct(riskEval.storedPredictions.stage2Prob)}
                    </div>
                    <div class="dr-model-box__meta">
                      <strong>${riskEval.storedPredictions.stage2RiskFlag ? 'Default Risk Watch Flag (≥ 0.30)' : 'Below 0.30 Watch Flag'}</strong>. Decision support only — must not automatically reject a loan.
                    </div>
                  </div>
                </div>

                <!-- Optional Non-Mutating Live Stage 1 API Verification -->
                <div class="dr-live-api-box">
                  <div class="dr-live-api-box__head">
                    <div>
                      <strong>Optional Live Stage 1 API Check (Non-Mutating)</strong>
                      <div style="font-size: 0.72rem; color: var(--color-text-muted);">
                        Queries <code>POST /predict/stage1</code> as an ephemeral check; never overwrites stored demonstration scores.
                      </div>
                    </div>
                    <button
                      type="button"
                      class="btn btn--outline btn--sm"
                      id="drRunLiveApiBtn"
                      ${!perms.canRunLiveStage1Check || liveStage1State.status === 'loading' ? 'disabled' : ''}
                    >
                      ${liveStage1State.status === 'loading' ? 'Checking Live API…' : 'Check Live Stage 1 API'}
                    </button>
                  </div>

                  ${
                    liveStage1State.status === 'done' && liveStage1State.result
                      ? liveStage1State.result.ok
                        ? `
                          <div class="dr-live-api-result" role="status">
                            <div>
                              <span class="dr-pill dr-pill--pass">Live API Response</span>
                              <strong style="margin-left: 0.4rem;">
                                Accepted Proxy: ${formatPct(liveStage1State.result.response.probabilities?.accepted_1)}
                                (${escapeHtml(liveStage1State.result.response.predicted_label)})
                              </strong>
                            </div>
                            <div style="margin-top: 0.3rem;">
                              Endpoint: <code>${escapeHtml(liveStage1State.result.endpoint)}</code> • Checked ${escapeHtml(liveStage1State.result.checkedAt)} • Stored record unchanged.
                            </div>
                            <div style="margin-top: 0.25rem; font-style: italic;">
                              ${escapeHtml(liveStage1State.result.response.note)}
                            </div>
                          </div>
                        `
                        : `
                          <div class="dr-live-api-result" role="status">
                            <span class="dr-pill dr-pill--review">Live API Offline / Unreachable</span>
                            <span style="margin-left: 0.4rem;">${escapeHtml(liveStage1State.result.error)}</span>
                            <div style="margin-top: 0.25rem;">
                              Stored demonstration predictions remain displayed separately above without modification.
                            </div>
                          </div>
                        `
                      : ''
                  }
                </div>

                <!-- Explainable Risk Indicators -->
                <div>
                  <h3 style="font-size: 0.875rem; margin-bottom: 0.35rem;">Explainable Risk Indicators</h3>
                  <div class="ws-table-wrap">
                    <table class="dr-policy-table" aria-label="Explainable risk indicators">
                      <thead>
                        <tr>
                          <th>Indicator</th>
                          <th>Observed Value</th>
                          <th>Signal</th>
                          <th>Underwriting Context</th>
                        </tr>
                      </thead>
                      <tbody>
                        ${riskEval.explainableIndicators
                          .map(
                            (ind) => `
                            <tr>
                              <td style="font-weight: 600;">${escapeHtml(ind.factor)}</td>
                              <td style="white-space: nowrap;">${escapeHtml(ind.observed)}</td>
                              <td><span class="dr-pill ${getPolicyPillClass(ind.impact)}">${escapeHtml(ind.impact)}</span></td>
                              <td style="color: var(--color-text-secondary);">${escapeHtml(ind.explanation)}</td>
                            </tr>
                          `
                          )
                          .join('')}
                      </tbody>
                    </table>
                  </div>
                </div>

                <!-- Demonstration Policy Guidelines -->
                <div>
                  <h3 style="font-size: 0.875rem; margin-bottom: 0.2rem;">Demonstration Policy Guidelines</h3>
                  <p style="font-size: 0.74rem; color: var(--color-text-muted); margin-bottom: 0.5rem;">
                    Illustrative demonstration policy guidelines only (DTI ≤ 35%, FICO ≥ 660, Utilization ≤ 60%) — not verified institutional lending policies or regulatory requirements.
                  </p>
                  <div class="ws-table-wrap">
                    <table class="dr-policy-table" aria-label="Demonstration policy guidelines">
                      <thead>
                        <tr>
                          <th>Demonstration Guideline</th>
                          <th>Observed</th>
                          <th>Check Result</th>
                          <th>Basis</th>
                        </tr>
                      </thead>
                      <tbody>
                        ${riskEval.policyChecks
                          .map(
                            (chk) => `
                            <tr>
                              <td style="font-weight: 600;">${escapeHtml(chk.name)}</td>
                              <td>${escapeHtml(chk.measured)}</td>
                              <td><span class="dr-pill ${getPolicyPillClass(chk.status)}">${escapeHtml(chk.status)}</span></td>
                              <td style="color: var(--color-text-muted); font-size: 0.75rem;">${escapeHtml(chk.note)}</td>
                            </tr>
                          `
                          )
                          .join('')}
                      </tbody>
                    </table>
                  </div>
                </div>
              </section>

              <!-- 2. Officer Recommendations & Underwriting Notes -->
              <section class="ws-panel" aria-labelledby="sec-dr-notes">
                <div class="ws-panel__header">
                  <div>
                    <h2 id="sec-dr-notes" class="ws-panel__title">Officer Recommendations &amp; Notes</h2>
                    <p class="ws-panel__subtitle">
                      Underwriting observations recorded during Stage 2 Applications Management (${app.notes.length} total).
                    </p>
                  </div>
                </div>

                ${
                  app.notes.length === 0
                    ? `<p style="font-size: 0.8125rem; color: var(--color-text-muted);">No Loan Officer recommendation or internal notes have been recorded for this dossier yet.</p>`
                    : `
                      <div class="notes-list">
                        ${app.notes
                          .map(
                            (n) => `
                            <article class="${n.type === 'Officer Recommendation' ? 'dr-rec-callout' : 'note-entry'}">
                              <div class="note-entry__head">
                                <span class="note-entry__author">${escapeHtml(n.author)} (${escapeHtml(n.role)})</span>
                                <span class="note-entry__type">${escapeHtml(n.type)}</span>
                              </div>
                              <p class="note-entry__text">${escapeHtml(n.text)}</p>
                              <span class="note-entry__time">${escapeHtml(n.timestamp)}</span>
                            </article>
                          `
                          )
                          .join('')}
                      </div>
                    `
                }
              </section>

              <!-- 3. Consolidated Applicant & Loan Profile -->
              <section class="ws-panel" aria-labelledby="sec-dr-profile">
                <div class="ws-panel__header">
                  <div>
                    <h2 id="sec-dr-profile" class="ws-panel__title">Applicant &amp; Loan Information</h2>
                    <p class="ws-panel__subtitle">Consolidated synthetic applicant standing and requested credit structure.</p>
                  </div>
                </div>
                <div class="kv-split-grid">
                  <table class="kv-table">
                    <tbody>
                      <tr><th>Applicant Name</th><td>${escapeHtml(app.applicantName)}</td></tr>
                      <tr><th>Demo Contact</th><td>${escapeHtml(app.email)}</td></tr>
                      <tr><th>State / Housing</th><td>${escapeHtml(app.state)} • ${escapeHtml(app.applicant.homeOwnership)}</td></tr>
                      <tr><th>Occupation</th><td>${escapeHtml(app.applicant.occupation)}</td></tr>
                      <tr><th>Employer</th><td>${escapeHtml(app.applicant.employer)}</td></tr>
                      <tr><th>Employment Length</th><td>${escapeHtml(app.applicant.employmentLength)}</td></tr>
                    </tbody>
                  </table>
                  <table class="kv-table">
                    <tbody>
                      <tr><th>Application ID</th><td class="ws-id-cell">${escapeHtml(app.id)}</td></tr>
                      <tr><th>Loan Type</th><td>${escapeHtml(app.loanType)}</td></tr>
                      <tr><th>Requested Amount</th><td>${formatCurrency(app.requestedAmount)}</td></tr>
                      <tr><th>Loan Tenure</th><td>${escapeHtml(app.tenure)}</td></tr>
                      <tr><th>Annual Income</th><td>${formatCurrency(app.applicant.annualIncome)} (${escapeHtml(app.applicant.verificationStatus)})</td></tr>
                      <tr><th>Submission Date</th><td>${formatDate(app.submissionDate)}</td></tr>
                    </tbody>
                  </table>
                </div>
                <table class="kv-table" style="border-top: 1px solid var(--color-border-subtle);">
                  <tbody>
                    <tr><th style="width: 19%;">Stated Purpose</th><td>${escapeHtml(app.purpose)}</td></tr>
                  </tbody>
                </table>
              </section>

              <!-- 4. Financial Indicators & Document Verification Summary -->
              <section class="ws-panel" aria-labelledby="sec-dr-fin-docs">
                <div class="ws-panel__header">
                  <div>
                    <h2 id="sec-dr-fin-docs" class="ws-panel__title">Financial Indicators &amp; Document Verification</h2>
                    <p class="ws-panel__subtitle">Cash-flow obligations, bureau indicators, and verified documentation status.</p>
                  </div>
                  <span class="app-count-badge">${ver.verified} / ${ver.total} Docs Verified</span>
                </div>

                <div class="kv-split-grid">
                  <table class="kv-table">
                    <tbody>
                      <tr><th>Gross Monthly Income</th><td>${formatCurrency(app.financial.monthlyIncome)}</td></tr>
                      <tr><th>Monthly Expenses</th><td>${formatCurrency(app.financial.monthlyExpenses)}</td></tr>
                      <tr><th>Existing Obligations</th><td>${formatCurrency(app.financial.existingObligations)}</td></tr>
                      <tr><th>Debt-to-Income (DTI)</th><td>${app.financial.dtiPercent}%</td></tr>
                    </tbody>
                  </table>
                  <table class="kv-table">
                    <tbody>
                      <tr><th>FICO Lower Bound</th><td>${app.financial.ficoRangeLow}</td></tr>
                      <tr><th>Credit Age / Lines</th><td>${app.financial.creditAgeYears} yrs (${app.financial.openAccounts}/${app.financial.totalAccounts} lines)</td></tr>
                      <tr><th>Revolving Balance</th><td>${formatCurrency(app.financial.revolvingBalance)} (${app.financial.revolvingUtil}%)</td></tr>
                      <tr><th>Delinq (24m) / Inq (6m)</th><td>${app.financial.delinq2yrs} / ${app.financial.inqLast6mths}</td></tr>
                    </tbody>
                  </table>
                </div>

                <div class="verify-bar-wrap">
                  <div class="verify-bar-meta">
                    <span>Verification Completion</span>
                    <strong>${ver.percent}%</strong>
                  </div>
                  <div class="verify-bar-track" role="progressbar" aria-valuenow="${ver.percent}" aria-valuemin="0" aria-valuemax="100">
                    <div class="verify-bar-fill" style="width: ${ver.percent}%;"></div>
                  </div>
                </div>

                <div class="ws-table-wrap">
                  <table class="dr-policy-table" aria-label="Read-only document verification summary">
                    <thead>
                      <tr>
                        <th>Document</th>
                        <th>Requirement</th>
                        <th>Status</th>
                        <th>Verified / Updated</th>
                      </tr>
                    </thead>
                    <tbody>
                      ${app.documents
                        .map(
                          (doc) => `
                          <tr>
                            <td style="font-weight: 600;">${escapeHtml(doc.name)}</td>
                            <td>${doc.required ? 'Required' : 'Optional'}</td>
                            <td><span class="ws-status-pill ${getDocPillClass(doc.status)}">${escapeHtml(doc.status)}</span></td>
                            <td style="font-size: 0.75rem; color: var(--color-text-secondary);">
                              ${escapeHtml(doc.updatedBy)} • ${escapeHtml(doc.updatedAt)}
                            </td>
                          </tr>
                        `
                        )
                        .join('')}
                    </tbody>
                  </table>
                </div>
              </section>
            </div>

            <!-- RIGHT RAIL: MANAGER DECISION WORKFLOW, DECISION HISTORY & AUDIT TRAIL -->
            <aside class="dossier-rail" aria-label="Manager decision actions and audit history">
              <!-- Manager Decision Panel -->
              <section class="ws-panel" aria-labelledby="sec-dr-decision">
                <div class="ws-panel__header">
                  <div>
                    <h2 id="sec-dr-decision" class="ws-panel__title">Manager Lending Decision</h2>
                    <p class="ws-panel__subtitle">Authorized final decision or return to underwriting.</p>
                  </div>
                </div>

                ${
                  !perms.isManager
                    ? `
                      <div class="dr-locked-notice" role="status">
                        <strong>Manager Authorization Required:</strong> You are currently previewing as <strong>${escapeHtml(perms.role)}</strong>. Final Approval, Rejection, and Return for Additional Information actions are restricted strictly to the <strong>Credit Manager</strong> role.
                      </div>
                    `
                    : !perms.canDecide
                      ? `
                        <div class="dr-locked-notice" role="status">
                          ${
                            perms.isFinalized
                              ? `<strong>Final Decision Recorded (${escapeHtml(app.status)}):</strong> This application has been finalized. Previous decision records and audit trail entries are preserved additively below.`
                              : `<strong>Not in Decision Queue (${escapeHtml(app.status)}):</strong> Only applications in <em>Ready for Decision Review</em> or <em>Escalated for Manager Review</em> can receive a Manager decision.`
                          }
                        </div>
                      `
                      : `
                        <div class="workflow-form" id="drDecisionForm">
                          <div>
                            <label for="drReasonCode" class="app-filter-label">Primary Reason Category</label>
                            <select id="drReasonCode" class="app-select" ${draftState.pendingOutcome ? 'disabled' : ''}>
                              ${activeReasonOptions
                                .map(
                                  (rc) =>
                                    `<option value="${escapeHtml(rc)}" ${rc === draftState.reasonCode ? 'selected' : ''}>${escapeHtml(rc)}</option>`
                                )
                                .join('')}
                            </select>
                          </div>

                          <div>
                            <label for="drRationale" class="app-filter-label">
                              Mandatory Decision Rationale (min. 15 chars)
                            </label>
                            <textarea
                              id="drRationale"
                              class="app-textarea"
                              placeholder="Document your credit rationale, income/DTI assessment, or specific missing items required..."
                              ${draftState.pendingOutcome ? 'disabled' : ''}
                            >${escapeHtml(draftState.rationale)}</textarea>
                            <div style="font-size: 0.71rem; color: var(--color-text-muted); margin-top: 3px;" id="drCharCount">
                              ${draftState.rationale.trim().length} characters entered (required: ≥ 15)
                            </div>
                          </div>

                          ${
                            !draftState.pendingOutcome
                              ? `
                                <div class="dr-action-buttons">
                                  <button type="button" class="btn btn--approve btn--sm" data-initiate-decision="${DECISION_OUTCOMES.APPROVE}" id="drInitApproveBtn">
                                    Approve
                                  </button>
                                  <button type="button" class="btn btn--reject btn--sm" data-initiate-decision="${DECISION_OUTCOMES.REJECT}" id="drInitRejectBtn">
                                    Reject
                                  </button>
                                  <button type="button" class="btn btn--outline btn--sm dr-action-buttons__full" data-initiate-decision="${DECISION_OUTCOMES.RETURN}" id="drInitReturnBtn">
                                    Return for Additional Information
                                  </button>
                                </div>
                              `
                              : `
                                <div class="dr-confirm-panel" role="region" aria-label="Explicit second confirmation">
                                  <div class="dr-confirm-panel__title">
                                    Confirm Decision: ${escapeHtml(draftState.pendingOutcome)}
                                  </div>
                                  <div class="dr-confirm-panel__summary">
                                    <div><strong>Transition:</strong> ${escapeHtml(app.status)} → <strong>${draftState.pendingOutcome === DECISION_OUTCOMES.RETURN ? 'Verification Pending' : escapeHtml(draftState.pendingOutcome)}</strong></div>
                                    <div><strong>Reason:</strong> ${escapeHtml(draftState.reasonCode)}</div>
                                    <div><strong>Rationale:</strong> "${escapeHtml(draftState.rationale.trim())}"</div>
                                  </div>

                                  ${
                                    requiresWarningAck
                                      ? `
                                        <div class="missing-alert" role="alert">
                                          <strong>Active Risk / Missing-Evidence Warning (${riskEval.acknowledgementWarnings.length}):</strong>
                                          <ul class="dr-warning-list">
                                            ${riskEval.acknowledgementWarnings.map((w) => `<li>${escapeHtml(w)}</li>`).join('')}
                                          </ul>
                                        </div>
                                        <label class="dr-ack-box" for="drWarningAckCheck">
                                          <input
                                            type="checkbox"
                                            id="drWarningAckCheck"
                                            ${draftState.warningsAcknowledged ? 'checked' : ''}
                                          >
                                          <span>I explicitly acknowledge the flagged risk and/or missing-evidence warning(s) above and confirm this Manager decision.</span>
                                        </label>
                                      `
                                      : ''
                                  }

                                  <div class="dr-action-buttons">
                                    <button
                                      type="button"
                                      class="btn ${draftState.pendingOutcome === DECISION_OUTCOMES.APPROVE ? 'btn--approve' : draftState.pendingOutcome === DECISION_OUTCOMES.REJECT ? 'btn--reject' : 'btn--primary'} btn--sm"
                                      id="drConfirmSubmitBtn"
                                      ${requiresWarningAck && !draftState.warningsAcknowledged ? 'disabled' : ''}
                                    >
                                      Confirm ${draftState.pendingOutcome === DECISION_OUTCOMES.RETURN ? 'Return' : escapeHtml(draftState.pendingOutcome)}
                                    </button>
                                    <button type="button" class="btn btn--outline btn--sm" id="drCancelConfirmBtn">
                                      Cancel
                                    </button>
                                  </div>
                                </div>
                              `
                          }
                        </div>
                      `
                }
              </section>

              <!-- Additive Decision History -->
              <section class="ws-panel" aria-labelledby="sec-dr-history">
                <div class="ws-panel__header">
                  <div>
                    <h2 id="sec-dr-history" class="ws-panel__title">Decision History</h2>
                    <p class="ws-panel__subtitle">
                      ${appDecisions.length} recorded decision${appDecisions.length === 1 ? '' : 's'} (preserved additively).
                    </p>
                  </div>
                </div>

                ${
                  appDecisions.length === 0
                    ? `<p style="font-size: 0.8rem; color: var(--color-text-muted);">No formal lending decision has been recorded yet for ${escapeHtml(app.id)}.</p>`
                    : `
                      <div class="notes-list" id="drDecisionHistoryList">
                        ${appDecisions
                          .map(
                            (dec) => `
                            <article class="dr-decision-card">
                              <div class="dr-decision-card__head">
                                <span class="dr-pill ${getDecisionOutcomePillClass(dec.outcome)}">${escapeHtml(dec.outcome)}</span>
                                <span class="dr-decision-card__transition">${escapeHtml(dec.previousStatus)} → ${escapeHtml(dec.newStatus)}</span>
                              </div>
                              <div style="font-size: 0.74rem; font-weight: 600; color: var(--color-text-secondary);">
                                ${escapeHtml(dec.reasonCode)}
                              </div>
                              <p class="dr-decision-card__rationale">${escapeHtml(dec.rationale)}</p>
                              ${
                                dec.warningsAcknowledged && dec.acknowledgedWarnings?.length > 0
                                  ? `<div style="font-size: 0.71rem; color: var(--color-status-warning);">Manager explicitly acknowledged ${dec.acknowledgedWarnings.length} risk/evidence warning(s).</div>`
                                  : ''
                              }
                              <div class="dr-decision-card__meta">
                                ${escapeHtml(dec.actor)} (${escapeHtml(dec.role)}) • ${escapeHtml(dec.timestamp)}
                              </div>
                            </article>
                          `
                          )
                          .join('')}
                      </div>
                    `
                }
              </section>

              <!-- Additive Audit Trail & Application Activity Timeline -->
              <section class="ws-panel" aria-labelledby="sec-dr-audit-timeline">
                <div class="ws-panel__header">
                  <div>
                    <h2 id="sec-dr-audit-timeline" class="ws-panel__title">Audit Trail &amp; Activity Log</h2>
                    <p class="ws-panel__subtitle">
                      ${appAuditEntries.length} decision audit record${appAuditEntries.length === 1 ? '' : 's'} • ${app.history.length} total workflow events.
                    </p>
                  </div>
                </div>

                <div class="dr-audit-disclosure" role="note">
                  <strong>Demo Persistence Disclosure:</strong> Audit entries are stored additively in browser <code>sessionStorage</code> for demonstration traceability and are not a genuinely immutable production audit ledger.
                </div>

                <ol class="activity-list" id="drActivityTimeline">
                  ${app.history
                    .map(
                      (ev) => `
                      <li class="activity-item">
                        <div class="activity-item__title">${escapeHtml(ev.action)}</div>
                        <div class="activity-item__detail">${escapeHtml(ev.detail)}</div>
                        <div class="activity-item__meta">${escapeHtml(ev.actor)} (${escapeHtml(ev.role)}) • ${escapeHtml(ev.timestamp)}</div>
                      </li>
                    `
                    )
                    .join('')}
                </ol>
              </section>
            </aside>
          </div>
        `;

        // Role preview switcher
        const roleSelect = outlet.querySelector('#drDetailRoleSwitch');
        roleSelect?.addEventListener('change', () => {
          const chosen = DEMO_ROLES.find((r) => r.id === roleSelect.value);
          if (!chosen) return;
          const currentAuth = getState().auth;
          saveDemoAuthSession({
            authenticated: true,
            user: {
              email: currentAuth.user?.email || 'manager@meridiancredit.io',
              name: chosen.defaultName,
            },
            role: chosen.id,
          });
          draftState.pendingOutcome = null;
          draftState.warningsAcknowledged = false;
          navigate(`/workspace/decision-review/${applicationId}`);
        });

        // Optional Live Stage 1 API Check
        const liveApiBtn = outlet.querySelector('#drRunLiveApiBtn');
        liveApiBtn?.addEventListener('click', async () => {
          if (!perms.canRunLiveStage1Check) return;
          liveStage1State = { status: 'loading', result: null };
          renderDossier();
          const result = await runLiveStage1ApiCheckAsync(app);
          liveStage1State = { status: 'done', result };
          renderDossier();
        });

        // Rationale & Reason Code inputs
        const rationaleEl = outlet.querySelector('#drRationale');
        const charCountEl = outlet.querySelector('#drCharCount');
        const reasonEl = outlet.querySelector('#drReasonCode');

        rationaleEl?.addEventListener('input', () => {
          draftState.rationale = rationaleEl.value;
          if (charCountEl) {
            charCountEl.textContent = `${draftState.rationale.trim().length} characters entered (required: ≥ 15)`;
          }
        });

        reasonEl?.addEventListener('change', () => {
          draftState.reasonCode = reasonEl.value;
        });

        // Step 1: Initiate Approve / Reject / Return (validates rationale and opens explicit confirmation)
        outlet.querySelectorAll('[data-initiate-decision]').forEach((btn) => {
          btn.addEventListener('click', () => {
            const targetOutcome = btn.getAttribute('data-initiate-decision');
            const trimmed = draftState.rationale.trim();
            if (trimmed.length < 15) {
              flashFeedback = {
                type: 'error',
                text: 'Please enter a mandatory written rationale (at least 15 characters) before initiating a decision.',
              };
              renderDossier();
              return;
            }
            const outcomeReasons = DECISION_REASON_CODES[targetOutcome] || [];
            if (!outcomeReasons.includes(draftState.reasonCode) && outcomeReasons.length > 0) {
              draftState.reasonCode = outcomeReasons[0];
            }
            draftState.pendingOutcome = targetOutcome;
            draftState.warningsAcknowledged = false;
            flashFeedback = null;
            renderDossier();
          });
        });

        // Warning acknowledgement checkbox
        const warnAckCheck = outlet.querySelector('#drWarningAckCheck');
        warnAckCheck?.addEventListener('change', () => {
          draftState.warningsAcknowledged = warnAckCheck.checked;
          const confirmBtn = outlet.querySelector('#drConfirmSubmitBtn');
          if (confirmBtn && requiresWarningAck) {
            confirmBtn.disabled = !draftState.warningsAcknowledged;
          }
        });

        // Step 2: Cancel confirmation
        outlet.querySelector('#drCancelConfirmBtn')?.addEventListener('click', () => {
          draftState.pendingOutcome = null;
          draftState.warningsAcknowledged = false;
          flashFeedback = null;
          renderDossier();
        });

        // Step 2: Confirm and record decision + audit entry
        outlet.querySelector('#drConfirmSubmitBtn')?.addEventListener('click', async () => {
          const outcome = draftState.pendingOutcome;
          const submitBtn = outlet.querySelector('#drConfirmSubmitBtn');
          if (submitBtn) submitBtn.disabled = true;
          const res = await submitManagerDecisionAsync(
            app.id,
            {
              outcome,
              reasonCode: draftState.reasonCode,
              rationale: draftState.rationale,
              confirmed: true,
              warningsAcknowledged: draftState.warningsAcknowledged,
            },
            getState().auth
          );

          if (!res.ok) {
            flashFeedback = { type: 'error', text: res.error };
            renderDossier();
            return;
          }

          flashFeedback = {
            type: 'success',
            text: `Recorded "${outcome}" for ${app.id} (status updated to "${res.decisionEntry.newStatus}") and appended to Decision History and Audit Trail.`,
          };
          draftState = {
            rationale: '',
            reasonCode: DECISION_REASON_CODES.Approved[0],
            pendingOutcome: null,
            warningsAcknowledged: false,
          };
          renderDossier();
        });

        if (backendActive) {
          bindIntegrityPanelEvents({
            container: outlet,
            appCode: app.id,
            state: integrityState,
            onUpdate: renderDossier,
            onFeedback: (fb) => {
              flashFeedback = fb;
            },
          });
        }
      };

      if (!backendActive) {
        renderDossier();
      } else {
        outlet.innerHTML = `<div class="ws-demo-banner"><span>Loading Decision Dossier <code>${escapeHtml(applicationId)}</code> from MySQL 8...</span></div>`;
        Promise.all([
          fetchApplicationDetailAsync(applicationId),
          fetchApplicationIntegrityAsync(applicationId),
        ]).then(([res, intRes]) => {
          if (isDisposed) return;
          if (!res.ok) loadError = res.error || 'Failed loading dossier.';
          if (intRes.ok) integrityState.data = intRes.data;
          renderDossier();
        });
      }
      return () => cleanups.forEach((fn) => fn());
    }
  );
}
