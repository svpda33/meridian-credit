/**
 * Meridian Credit — Application Details Dossier (#/workspace/applications/:id)
 *
 * Structured operational dossier covering:
 *  - Applicant Information, Loan Information, Financial Information
 *  - Documents & Verification checklist with progress bar & missing indicators
 *  - Role-aware workflow controls (Assign Officer, Update Permitted Status — NO Approve/Reject)
 *  - Internal Notes / Officer Recommendations & Chronological Activity History
 */

import { navigate } from '../core/router.js';
import { isBackendModeActive } from '../core/config.js';
import { getState, saveDemoAuthSession } from '../core/store.js';
import { renderIcon } from '../components/brand.js';
import {
  WORKFLOW_STATUSES,
  DEMO_ROLES,
} from '../data/applicationsDemoData.js';
import {
  getApplicationById,
  getAvailableOfficers,
  getRolePermissions,
  getVerificationSummary,
  fetchApplicationDetailAsync,
  assignApplicationOfficerAsync,
  updateApplicationStatusAsync,
  updateFinancialProfileAsync,
  updateDocumentStatusAsync,
  uploadDocumentFileAsync,
  downloadDocumentFileAsync,
  downloadCompletedApplicationAsync,
  addInternalNoteAsync,
} from '../services/applicationsStore.js';
import {
  STAGE1_EMPLOYMENT_OPTIONS,
  getMissingStage2Fields,
  runLiveStage1ApiCheckAsync,
  runLiveStage2ApiCheckAsync,
  runStage1SimulationAsync,
  runStage2SimulationAsync,
} from '../services/decisionService.js';
import { fetchApplicationIntegrityAsync } from '../services/integrityService.js';
import { bindIntegrityPanelEvents, renderIntegrityPanelMarkup } from '../components/integrityPanel.js';
import { getWorkflowStatusClass } from './applicationsView.js';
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
  return `${(decimalVal * 100).toFixed(1)}%`;
}

function getDocPillClass(status) {
  if (status === 'Verified') return 'ws-status-pill--approved';
  if (status === 'Missing') return 'ws-status-pill--review';
  return 'ws-status-pill--pending';
}

export function mountApplicationDetailView(root, applicationId) {
  return mountWorkspaceShell(
    root,
    { activeNavId: 'applications', pageLabel: `Application ${applicationId}` },
    (outlet) => {
      const cleanups = [];
      let isDisposed = false;
      cleanups.push(() => {
        isDisposed = true;
      });
      const backendActive = isBackendModeActive();
      let flashFeedback = null;
      let mlRunningStage = null; // null | 'stage1' | 'stage2'
      let loadError = null;
      let showFinancialEditor = false;
      let simOpen = false;
      let simState = {
        stage: 'stage1', // 'stage1' | 'stage2'
        loading: false,
        error: null,
        result: null,
        draft: null,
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
            <a href="#/workspace/applications" class="dossier-breadcrumb" data-route="/workspace/applications">
              ${renderIcon('arrowLeft')}
              <span>Back to Applications Registry</span>
            </a>
            <article class="ws-planned-card">
              <h1 style="font-size: 1.4rem;">${loadError ? 'Unable to Load Application' : 'Application Not Found'}</h1>
              <p style="font-size: 0.9rem; color: var(--color-text-secondary);">
                ${
                  loadError
                    ? loadError
                    : `No ${backendActive ? 'MySQL 8' : 'demonstration'} record matches ID <code>${applicationId}</code>.`
                }
              </p>
              <div>
                <a href="#/workspace/applications" class="btn btn--primary btn--sm" data-route="/workspace/applications">
                  Return to Applications Registry
                </a>
              </div>
            </article>
          `;
          return;
        }

        const perms = getRolePermissions(auth, app);
        const ver = getVerificationSummary(app);
        const officers = getAvailableOfficers();
        const showMlButtons = backendActive && perms.role !== 'Admin';
        const canUseSimulator =
          perms.role === 'Manager' || (perms.role === 'Loan Officer' && !perms.readOnly);
        const stage2Missing = getMissingStage2Fields(app);
        const showFileCol = backendActive && (perms.canUploadDocuments || perms.canVerifyDocuments || app.documents.some((d) => d.hasFile));

        if (!simState.draft) {
          simState.draft = {
            loan_amount: String(app.requestedAmount ?? 15000),
            dti_percent: app.financial?.dtiPercent != null ? String(app.financial.dtiPercent) : '18.0',
            employment_length: app.applicant?.employmentLength || '5 years',
            state: String(app.state || 'CA').toUpperCase(),
            s2_loan_amnt: String(app.requestedAmount ?? ''),
            s2_int_rate: app.financial?.intRate != null ? String(app.financial.intRate) : '',
            s2_annual_inc: app.applicant?.annualIncome != null ? String(app.applicant.annualIncome) : '',
            s2_dti: app.financial?.dtiPercent != null ? String(app.financial.dtiPercent) : '',
            s2_fico: app.financial?.ficoRangeLow != null ? String(app.financial.ficoRangeLow) : '',
            s2_installment: app.financial?.installment != null ? String(app.financial.installment) : '',
            s2_pub_rec: app.financial?.pubRec != null ? String(app.financial.pubRec) : '',
            s2_app_type: app.financial?.applicationType || '',
            s2_sub_grade: app.financial?.subGrade || '',
          };
        }

        outlet.innerHTML = `
          <div>
            <a href="#/workspace/applications" class="dossier-breadcrumb" data-route="/workspace/applications">
              ${renderIcon('arrowLeft')}
              <span>Back to Applications Registry</span>
            </a>

            <div class="ws-page-header">
              <div>
                <span class="ws-page-header__eyebrow">APPLICATION DOSSIER • ${backendActive ? 'LIVE MYSQL RECORD' : 'DEMO RECORD'}</span>
                <div class="cluster">
                  <h1 class="ws-page-header__title">${app.applicantName}</h1>
                  <span class="app-count-badge">${app.id}</span>
                  <span class="app-status ${getWorkflowStatusClass(app.status)}">${app.status}</span>
                </div>
                <p class="ws-page-header__desc">
                  ${app.loanType} • ${formatCurrency(app.requestedAmount)} (${app.tenure}) • Submitted ${formatDate(app.submissionDate)}
                </p>
              </div>

              ${
                backendActive
                  ? `
                    <div class="cluster" style="gap: 0.5rem; flex-wrap: wrap;">
                      <button type="button" class="btn btn--outline btn--sm" id="detailExportXlsxBtn">Download Excel (.xlsx)</button>
                      <button type="button" class="btn btn--outline btn--sm" id="detailExportPdfBtn">Download PDF</button>
                    </div>
                  `
                  : ''
              }
            </div>
          </div>

          ${
            flashFeedback
              ? `<div class="inline-feedback inline-feedback--${flashFeedback.type}" role="status">${flashFeedback.text}</div>`
              : ''
          }

          <!-- Structured Summary Strip -->
          <section class="dossier-summary-strip" aria-label="Key application indicators">
            <div class="dossier-summary-cell">
              <span class="dossier-summary-cell__label">Requested Amount</span>
              <span class="dossier-summary-cell__value">${formatCurrency(app.requestedAmount)}</span>
            </div>
            <div class="dossier-summary-cell">
              <span class="dossier-summary-cell__label">Assigned Officer</span>
              <span class="dossier-summary-cell__value">${app.assignedOfficer}</span>
            </div>
            <div class="dossier-summary-cell">
              <span class="dossier-summary-cell__label">Verification Progress</span>
              <span class="dossier-summary-cell__value">${ver.verified} / ${ver.total} Verified (${ver.percent}%)</span>
            </div>
            <div class="dossier-summary-cell">
              <span class="dossier-summary-cell__label">Stage 1 Screening (0.80)</span>
              <span class="dossier-summary-cell__value">${formatPct(app.financial.stage1ProxyProb)}</span>
            </div>
            <div class="dossier-summary-cell">
              <span class="dossier-summary-cell__label">Stage 2 Repayment Risk (0.30)</span>
              <span class="dossier-summary-cell__value" style="${app.financial.stage2RiskFlag ? 'color: var(--color-primary);' : ''}">
                ${formatPct(app.financial.stage2DefaultProb)}${app.financial.stage2RiskFlag ? ' • Flagged' : ''}
              </span>
            </div>
          </section>

          <!-- TWO-COLUMN OPERATIONAL DOSSIER -->
          <div class="dossier-layout">
            <!-- LEFT: EVIDENCE & VERIFICATION TABLES -->
            <div class="dossier-main">
              <!-- 1. Applicant Information -->
              <section class="ws-panel" aria-labelledby="sec-applicant">
                <div class="ws-panel__header">
                  <div>
                    <h2 id="sec-applicant" class="ws-panel__title">Applicant Information</h2>
                    <p class="ws-panel__subtitle">Synthetic demonstration applicant profile and employment standing.</p>
                  </div>
                </div>
                <div class="kv-split-grid">
                  <table class="kv-table">
                    <tbody>
                      <tr><th>Full Name</th><td>${app.applicantName}</td></tr>
                      <tr><th>Date of Birth</th><td>${app.applicant.dateOfBirth || 'Not Provided'}</td></tr>
                      <tr><th>Contact Email</th><td>${app.email}</td></tr>
                      <tr><th>Phone</th><td>${app.phone || 'Not Provided'}</td></tr>
                      <tr><th>Residential Address</th><td>${app.applicant.residentialAddress || 'Not Provided'}</td></tr>
                      <tr><th>State</th><td>${app.state}</td></tr>
                    </tbody>
                  </table>
                  <table class="kv-table">
                    <tbody>
                      <tr><th>Employment Status</th><td>${app.applicant.employmentStatus || 'Not Provided'}</td></tr>
                      <tr><th>Occupation</th><td>${app.applicant.occupation || 'Not Provided'}</td></tr>
                      <tr><th>Employer</th><td>${app.applicant.employer || 'Not Provided'}</td></tr>
                      <tr><th>Employment Length</th><td>${app.applicant.employmentLength || 'Not Provided'}</td></tr>
                      <tr><th>Annual Income</th><td>${formatCurrency(app.applicant.annualIncome)} (${app.applicant.verificationStatus})</td></tr>
                    </tbody>
                  </table>
                </div>
              </section>

              <!-- 2. Loan Information -->
              <section class="ws-panel" aria-labelledby="sec-loan">
                <div class="ws-panel__header">
                  <div>
                    <h2 id="sec-loan" class="ws-panel__title">Loan Information</h2>
                    <p class="ws-panel__subtitle">Requested credit structure and stated purpose.</p>
                  </div>
                </div>
                <div class="kv-split-grid">
                  <table class="kv-table">
                    <tbody>
                      <tr><th>Application ID</th><td class="ws-id-cell">${app.id}</td></tr>
                      <tr><th>Loan Type</th><td>${app.loanType}</td></tr>
                      <tr><th>Requested Amount</th><td>${formatCurrency(app.requestedAmount)}</td></tr>
                    </tbody>
                  </table>
                  <table class="kv-table">
                    <tbody>
                      <tr><th>Loan Tenure</th><td>${app.tenure}</td></tr>
                      <tr><th>Submission Date</th><td>${formatDate(app.submissionDate)}</td></tr>
                      <tr><th>Housing Status</th><td>${app.applicant.homeOwnership}</td></tr>
                    </tbody>
                  </table>
                </div>
                <table class="kv-table" style="border-top: 1px solid var(--color-border-subtle);">
                  <tbody>
                    <tr><th style="width: 19%;">Stated Purpose</th><td>${app.purpose}</td></tr>
                  </tbody>
                </table>
              </section>

              <!-- 3. Financial Information -->
              <section class="ws-panel" aria-labelledby="sec-financial">
                <div class="ws-panel__header">
                  <div>
                    <h2 id="sec-financial" class="ws-panel__title">Financial Information &amp; Credit Indicators</h2>
                    <p class="ws-panel__subtitle">Cash-flow obligations, bureau indicators, and separate ML decision-support signals (${backendActive ? 'MySQL + Render ML' : 'demo'}).</p>
                  </div>
                  <div class="cluster">
                    ${
                      backendActive && perms.canEditFinancialProfile
                        ? `<button type="button" class="btn btn--outline btn--sm" id="toggleFinancialEditBtn">${showFinancialEditor ? 'Close Editor' : 'Edit Financial / Stage 2 Terms'}</button>`
                        : ''
                    }
                    ${
                      showMlButtons
                        ? `
                          <button type="button" class="btn btn--outline btn--sm" id="runStage1Btn" ${mlRunningStage ? 'disabled' : ''}>
                            ${mlRunningStage === 'stage1' ? 'Running Stage 1: Eligibility (RF)...' : 'Run Stage 1: Eligibility (0.80)'}
                          </button>
                          <button type="button" class="btn btn--primary btn--sm" id="runStage2Btn" ${mlRunningStage ? 'disabled' : ''}>
                            ${mlRunningStage === 'stage2' ? 'Running Stage 2: Repayment Risk (LGBM)...' : 'Run Stage 2: Repayment Risk (0.30)'}
                          </button>
                        `
                        : ''
                    }
                  </div>
                </div>
                <div class="kv-split-grid">
                  <table class="kv-table">
                    <tbody>
                      <tr><th>Gross Monthly Income</th><td>${formatCurrency(app.financial.monthlyIncome)}</td></tr>
                      <tr><th>Estimated Monthly Expenses</th><td>${formatCurrency(app.financial.monthlyExpenses)}</td></tr>
                      <tr><th>Existing Monthly Obligations</th><td>${formatCurrency(app.financial.existingObligations)}</td></tr>
                      <tr><th>Debt-to-Income (DTI)</th><td>${app.financial.dtiPercent}%</td></tr>
                      <tr><th>Interest Rate / Installment</th><td>${app.financial.intRate != null ? `${app.financial.intRate}%` : 'Unavailable'} / ${formatCurrency(app.financial.installment)}</td></tr>
                      <tr><th>Application Type</th><td>${app.financial.applicationType || 'Unavailable'}</td></tr>
                      <tr><th>Stage 1 Eligibility Screening</th><td>${formatPct(app.financial.stage1ProxyProb)} — ${app.financial.stage1ProxyLabel}</td></tr>
                    </tbody>
                  </table>
                  <table class="kv-table">
                    <tbody>
                      <tr><th>FICO Lower Bound</th><td>${app.financial.ficoRangeLow}</td></tr>
                      <tr><th>Credit History Age</th><td>${app.financial.creditAgeYears} years</td></tr>
                      <tr><th>Open / Total Credit Lines</th><td>${app.financial.openAccounts} / ${app.financial.totalAccounts}</td></tr>
                      <tr><th>Revolving Bal. / Utilization</th><td>${formatCurrency(app.financial.revolvingBalance)} (${app.financial.revolvingUtil}%)</td></tr>
                      <tr><th>Public Records / Sub Grade</th><td>${app.financial.pubRec != null ? app.financial.pubRec : 'Unavailable'} / ${app.financial.subGrade || 'Unavailable'}</td></tr>
                      <tr><th>Mortgage / Rev Hi Lim</th><td>${app.financial.mortAcc != null ? app.financial.mortAcc : 'Unavailable'} / ${formatCurrency(app.financial.totalRevHiLim)}</td></tr>
                      <tr><th>Stage 2 Repayment Risk</th><td style="${app.financial.stage2RiskFlag ? 'color: var(--color-primary);' : ''}">${formatPct(app.financial.stage2DefaultProb)} (${app.financial.stage2RiskFlag ? 'Risk Flag ≥ 0.30' : 'Below 0.30 Flag'})</td></tr>
                    </tbody>
                  </table>
                </div>
                ${
                  backendActive && perms.canEditFinancialProfile && showFinancialEditor
                    ? `
                      <form id="financialEditForm" style="margin-top: 1rem; padding-top: 1rem; border-top: 1px solid var(--color-border-subtle); display: grid; gap: 0.75rem;">
                        <div style="font-size: 0.78rem; color: var(--color-text-secondary);">
                          Optional Stage 2 loan terms (<code>int_rate</code>, <code>installment</code>, <code>pub_rec</code>, <code>mort_acc</code>, <code>total_rev_hi_lim</code>, <code>application_type</code>, <code>sub_grade</code>) are stored as <code>NULL</code> unless entered explicitly—never fabricated.
                        </div>
                        <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 0.6rem;">
                          <div>
                            <label for="finAnnualIncome" class="app-filter-label">Annual Income</label>
                            <input id="finAnnualIncome" type="number" step="0.01" class="app-input" value="${app.applicant.annualIncome ?? ''}">
                          </div>
                          <div>
                            <label for="finEmpLength" class="app-filter-label">Employment Length</label>
                            <input id="finEmpLength" type="text" maxlength="32" class="app-input" value="${app.applicant.employmentLength ?? ''}" placeholder="e.g. 6 years">
                          </div>
                          <div>
                            <label for="finHomeOwnership" class="app-filter-label">Home Ownership</label>
                            <select id="finHomeOwnership" class="app-select">
                              <option value="">-- Unset --</option>
                              ${['RENT', 'MORTGAGE', 'OWN', 'OTHER']
                                .map((h) => `<option value="${h}" ${app.applicant.homeOwnership === h ? 'selected' : ''}>${h}</option>`)
                                .join('')}
                            </select>
                          </div>
                          <div>
                            <label for="finDti" class="app-filter-label">DTI (%)</label>
                            <input id="finDti" type="number" step="0.01" class="app-input" value="${app.financial.dtiPercent ?? ''}">
                          </div>
                          <div>
                            <label for="finFico" class="app-filter-label">FICO Low</label>
                            <input id="finFico" type="number" min="300" max="850" class="app-input" value="${app.financial.ficoRangeLow ?? ''}">
                          </div>
                          <div>
                            <label for="finCreditAge" class="app-filter-label">Credit Age (Years)</label>
                            <input id="finCreditAge" type="number" min="0" step="0.1" class="app-input" value="${app.financial.creditAgeYears ?? ''}" placeholder="e.g. 10.5">
                          </div>
                          <div>
                            <label for="finOpenAcc" class="app-filter-label">Open Credit Lines</label>
                            <input id="finOpenAcc" type="number" min="0" step="1" class="app-input" value="${app.financial.openAccounts ?? ''}" placeholder="e.g. 9">
                          </div>
                          <div>
                            <label for="finTotalAcc" class="app-filter-label">Total Credit Lines</label>
                            <input id="finTotalAcc" type="number" min="0" step="1" class="app-input" value="${app.financial.totalAccounts ?? ''}" placeholder="e.g. 18">
                          </div>
                          <div>
                            <label for="finRevolBal" class="app-filter-label">Revolving Balance (USD)</label>
                            <input id="finRevolBal" type="number" min="0" step="0.01" class="app-input" value="${app.financial.revolvingBalance ?? ''}" placeholder="e.g. 9200">
                          </div>
                          <div>
                            <label for="finRevolUtil" class="app-filter-label">Revolving Util (%)</label>
                            <input id="finRevolUtil" type="number" min="0" step="0.1" class="app-input" value="${app.financial.revolvingUtil ?? ''}" placeholder="e.g. 22.0">
                          </div>
                          <div>
                            <label for="finDelinq2yrs" class="app-filter-label">Delinquencies (2 Yrs)</label>
                            <input id="finDelinq2yrs" type="number" min="0" step="1" class="app-input" value="${app.financial.delinq2yrs ?? ''}" placeholder="0">
                          </div>
                          <div>
                            <label for="finInq6m" class="app-filter-label">Inquiries (6 Mos)</label>
                            <input id="finInq6m" type="number" min="0" step="1" class="app-input" value="${app.financial.inqLast6mths ?? ''}" placeholder="0">
                          </div>
                          <div>
                            <label for="finIncomeVer" class="app-filter-label">Income Verification</label>
                            <select id="finIncomeVer" class="app-select">
                              ${['Verified', 'Source Verified', 'Not Verified']
                                .map((v) => `<option value="${v}" ${app.applicant.verificationStatus === v ? 'selected' : ''}>${v}</option>`)
                                .join('')}
                            </select>
                          </div>
                          <div>
                            <label for="finIntRate" class="app-filter-label">Interest Rate (%)</label>
                            <input id="finIntRate" type="number" step="0.01" class="app-input" value="${app.financial.intRate ?? ''}" placeholder="e.g. 11.99">
                          </div>
                          <div>
                            <label for="finInstallment" class="app-filter-label">Installment (USD)</label>
                            <input id="finInstallment" type="number" step="0.01" class="app-input" value="${app.financial.installment ?? ''}" placeholder="e.g. 598.00">
                          </div>
                          <div>
                            <label for="finPubRec" class="app-filter-label">Public Records</label>
                            <input id="finPubRec" type="number" min="0" class="app-input" value="${app.financial.pubRec ?? ''}" placeholder="0">
                          </div>
                          <div>
                            <label for="finMortAcc" class="app-filter-label">Mortgage Accounts</label>
                            <input id="finMortAcc" type="number" min="0" class="app-input" value="${app.financial.mortAcc ?? ''}" placeholder="1">
                          </div>
                          <div>
                            <label for="finTotalRevHi" class="app-filter-label">Total Rev Hi Lim</label>
                            <input id="finTotalRevHi" type="number" step="0.01" class="app-input" value="${app.financial.totalRevHiLim ?? ''}" placeholder="45000">
                          </div>
                          <div>
                            <label for="finAppType" class="app-filter-label">Application Type</label>
                            <select id="finAppType" class="app-select">
                              <option value="">-- Unset --</option>
                              <option value="Individual" ${app.financial.applicationType === 'Individual' ? 'selected' : ''}>Individual</option>
                            </select>
                          </div>
                          <div>
                            <label for="finSubGrade" class="app-filter-label">Sub Grade</label>
                            <input id="finSubGrade" type="text" maxlength="8" class="app-input" value="${app.financial.subGrade ?? ''}" placeholder="e.g. B3">
                          </div>
                        </div>
                        <div class="cluster">
                      <button type="submit" class="btn btn--primary btn--sm" id="saveFinancialBtn">Save Financial Profile</button>
                        </div>
                      </form>
                    `
                    : ''
                }
              </section>

              <!-- 3b. What-If Loan Scenario Simulator (Stateless Hypothetical Testing) -->
              ${
                canUseSimulator
                  ? `
                    <section class="ws-panel" id="sec-simulator" aria-labelledby="sec-simulator-title">
                      <div class="ws-panel__header">
                        <div>
                          <h2 id="sec-simulator-title" class="ws-panel__title">What-If Scenario Simulator</h2>
                          <p class="ws-panel__subtitle">Hypothetical ML sensitivity check (does not alter saved application or lending decisions).</p>
                        </div>
                        <div class="cluster">
                          <span class="app-count-badge">Hypothetical Only</span>
                          <button type="button" class="btn btn--outline btn--sm" id="toggleSimBtn">${simOpen ? 'Hide Simulator' : 'Open Simulator'}</button>
                        </div>
                      </div>

                      ${
                        !simOpen
                          ? `<p style="font-size: 0.82rem; color: var(--color-text-secondary);">Open the Scenario Simulator to compare baseline predictions against hypothetical input changes.</p>`
                          : `
                        <div class="cluster" style="margin-bottom: 0.65rem; justify-content: space-between; align-items: center;">
                          <div class="ws-segmented" role="group" aria-label="Simulation stage toggle">
                            <button type="button" class="ws-segmented__btn${simState.stage === 'stage1' ? ' is-active' : ''}" data-sim-stage="stage1">Stage 1: Eligibility (4 Features • 0.80)</button>
                            <button type="button" class="ws-segmented__btn${simState.stage === 'stage2' ? ' is-active' : ''}" data-sim-stage="stage2">Stage 2: Repayment Risk (24 Features • 0.30)</button>
                          </div>
                          <span class="app-count-badge">
                            ${simState.stage === 'stage1' ? 'Active: Stage 1 Random Forest' : 'Active: Stage 2 LightGBM'}
                          </span>
                        </div>

                        ${
                          simState.stage === 'stage2' && stage2Missing.length > 0
                            ? `
                              <div class="missing-alert" role="note">
                                <strong>Stage 2 Simulation Unavailable:</strong> Missing required features (<code>${stage2Missing.join(', ')}</code>). Complete all 24 verified inputs before running Stage 2 simulations. Missing features are never fabricated.
                                ${
                                  backendActive && perms.canEditFinancialProfile
                                    ? `<div style="margin-top: 0.55rem;"><button type="button" class="btn btn--outline btn--sm" id="openFinancialEditorFromSimBtn">Enter Stage 2 Terms in Financial Editor</button></div>`
                                    : ''
                                }
                              </div>
                            `
                            : `
                              <form id="simForm">
                                ${
                                  simState.stage === 'stage1'
                                    ? `
                                      <div class="sim-grid">
                                        <div>
                                          <label for="simLoanAmount" class="app-filter-label">Loan Amount (USD)</label>
                                          <input id="simLoanAmount" type="number" min="100" step="100" class="app-input" required value="${simState.draft.loan_amount}">
                                        </div>
                                        <div>
                                          <label for="simDti" class="app-filter-label">DTI (%)</label>
                                          <input id="simDti" type="number" min="0" max="999" step="0.1" class="app-input" value="${simState.draft.dti_percent}">
                                        </div>
                                        <div>
                                          <label for="simEmpLength" class="app-filter-label">Employment Length</label>
                                          <select id="simEmpLength" class="app-select">
                                            ${STAGE1_EMPLOYMENT_OPTIONS.map(
                                              (opt) => `<option value="${opt}" ${simState.draft.employment_length === opt ? 'selected' : ''}>${opt}</option>`
                                            ).join('')}
                                          </select>
                                        </div>
                                        <div>
                                          <label for="simState" class="app-filter-label">State (2-Letter)</label>
                                          <input id="simState" type="text" maxlength="2" pattern="[A-Za-z]{2}" class="app-input" required value="${simState.draft.state}">
                                        </div>
                                      </div>
                                    `
                                    : `
                                      <div class="sim-grid">
                                        <div>
                                          <label for="simS2Amount" class="app-filter-label">Loan Amount (USD)</label>
                                          <input id="simS2Amount" type="number" min="100" step="100" class="app-input" required value="${simState.draft.s2_loan_amnt}">
                                        </div>
                                        <div>
                                          <label for="simS2IntRate" class="app-filter-label">Interest Rate (%)</label>
                                          <input id="simS2IntRate" type="number" min="0.1" max="100" step="0.01" class="app-input" required value="${simState.draft.s2_int_rate}">
                                        </div>
                                        <div>
                                          <label for="simS2Income" class="app-filter-label">Annual Income (USD)</label>
                                          <input id="simS2Income" type="number" min="100" step="100" class="app-input" required value="${simState.draft.s2_annual_inc}">
                                        </div>
                                        <div>
                                          <label for="simS2Dti" class="app-filter-label">DTI (%)</label>
                                          <input id="simS2Dti" type="number" min="0" max="999" step="0.1" class="app-input" required value="${simState.draft.s2_dti}">
                                        </div>
                                        <div>
                                          <label for="simS2Fico" class="app-filter-label">FICO Lower Bound</label>
                                          <input id="simS2Fico" type="number" min="300" max="850" step="1" class="app-input" required value="${simState.draft.s2_fico}">
                                        </div>
                                        <div>
                                          <label for="simS2Installment" class="app-filter-label">Installment (USD)</label>
                                          <input id="simS2Installment" type="number" min="1" step="0.01" class="app-input" required value="${simState.draft.s2_installment}">
                                        </div>
                                        <div>
                                          <label for="simS2PubRec" class="app-filter-label">Public Records</label>
                                          <input id="simS2PubRec" type="number" min="0" step="1" class="app-input" required value="${simState.draft.s2_pub_rec}">
                                        </div>
                                        <div>
                                          <label for="simS2AppType" class="app-filter-label">Application Type</label>
                                          <select id="simS2AppType" class="app-select" required>
                                            <option value="Individual" selected>Individual</option>
                                          </select>
                                        </div>
                                        <div>
                                          <label for="simS2SubGrade" class="app-filter-label">Sub Grade</label>
                                          <input id="simS2SubGrade" type="text" maxlength="8" class="app-input" required value="${simState.draft.s2_sub_grade}">
                                        </div>
                                      </div>
                                    `
                                }
                                <div class="cluster" style="margin-top: 0.75rem;">
                                  <button type="submit" class="btn btn--primary btn--sm" id="runSimBtn" ${simState.loading ? 'disabled' : ''}>
                                    ${
                                      simState.loading
                                        ? (simState.stage === 'stage1' ? 'Running What-If: Stage 1 Eligibility...' : 'Running What-If: Stage 2 Repayment Risk...')
                                        : (simState.stage === 'stage1' ? 'Run What-If: Stage 1 Eligibility' : 'Run What-If: Stage 2 Repayment Risk')
                                    }
                                  </button>
                                  <button type="button" class="btn btn--outline btn--sm" id="resetSimBtn" ${simState.loading ? 'disabled' : ''}>
                                    Reset Scenario
                                  </button>
                                </div>
                              </form>
                            `
                        }

                        ${
                          simState.error
                            ? `<div class="inline-feedback inline-feedback--error" role="alert" style="margin-top: 0.75rem;">${simState.error}</div>`
                            : ''
                        }

                        ${
                          simState.result
                            ? (() => {
                                const r = simState.result;
                                const basePct = (Number(r.baseline.probability) * 100).toFixed(1);
                                const hypoPct = (Number(r.hypothetical.probability) * 100).toFixed(1);
                                const deltaPp = (Number(r.probability_delta) * 100).toFixed(1);
                                const deltaPrefix = Number(r.probability_delta) > 0 ? '+' : '';
                                const stageLabel = simState.stage === 'stage1' ? 'Stage 1 Eligibility (RF)' : 'Stage 2 Repayment Risk (LGBM)';
                                return `
                                  <div class="sim-compare-grid" aria-live="polite">
                                    <div class="sim-result-card">
                                      <span class="sim-result-card__label">Original Baseline — ${stageLabel}</span>
                                      <div class="sim-result-card__metric">${basePct}%</div>
                                      <div style="font-size: 0.78rem; color: var(--color-text-secondary);">
                                        <strong>${r.baseline.predicted_label}</strong> (Threshold ${r.threshold.toFixed(2)})
                                      </div>
                                    </div>
                                    <div class="sim-result-card sim-result-card--hypo">
                                      <span class="sim-result-card__label">Hypothetical Scenario — ${stageLabel}</span>
                                      <div class="sim-result-card__metric" style="color: var(--color-primary);">${hypoPct}%</div>
                                      <div style="font-size: 0.78rem; color: var(--color-text-secondary);">
                                        <strong>${r.hypothetical.predicted_label}</strong> (Threshold ${r.threshold.toFixed(2)})
                                      </div>
                                    </div>
                                  </div>
                                  <div class="sim-delta-bar">
                                    <span><strong>Model Output Change:</strong> ${deltaPrefix}${deltaPp} percentage points (${r.changed_fields.length ? `Modified: ${r.changed_fields.join(', ')}` : 'No input changed'})</span>
                                    <span class="app-count-badge">Hypothetical • Non-Binding</span>
                                  </div>
                                  <p style="font-size: 0.75rem; color: var(--color-text-muted); margin-top: 0.5rem;">
                                    ${r.safeguard_notice}
                                  </p>
                                `;
                              })()
                            : ''
                        }
                      `
                      }
                    </section>
                  `
                  : ''
              }

              ${
                backendActive
                  ? renderIntegrityPanelMarkup({
                      integrityData: integrityState.data,
                      loading: integrityState.loading,
                      error: integrityState.error,
                      activeAction: integrityState.activeAction,
                      canRunCheck:
                        perms.role === 'Manager' ||
                        perms.role === 'Admin' ||
                        (perms.role === 'Loan Officer' && !perms.readOnly),
                      canReview:
                        perms.role === 'Manager' ||
                        (perms.role === 'Loan Officer' && !perms.readOnly),
                      canReopen: perms.role === 'Manager',
                    })
                  : ''
              }

              <!-- 4. Documents & Verification -->
              <section class="ws-panel" aria-labelledby="sec-docs">
                <div class="ws-panel__header">
                  <div>
                    <h2 id="sec-docs" class="ws-panel__title">Documents &amp; Verification Checklist</h2>
                    <p class="ws-panel__subtitle">Required supporting documentation and verification audit status.</p>
                  </div>
                  <span class="app-count-badge">${ver.verified} of ${ver.total} Verified</span>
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

                ${
                  ver.missingRequired.length > 0
                    ? `<div class="missing-alert" role="alert">
                        <strong>Missing Required Information (${ver.missingRequired.length}):</strong>
                        ${ver.missingRequired.map((d) => d.name).join(', ')}. Complete verification before handoff to Decision Review.
                      </div>`
                    : ''
                }

                <div class="ws-table-wrap">
                  <table class="ws-table">
                    <thead>
                      <tr>
                        <th>Document</th>
                        <th>Requirement</th>
                        <th>Status</th>
                        <th>Last Updated</th>
                        ${showFileCol ? '<th>File</th>' : ''}
                        ${perms.canVerifyDocuments ? '<th>Update</th>' : ''}
                      </tr>
                    </thead>
                    <tbody>
                      ${app.documents
                        .map(
                          (doc) => `
                          <tr>
                            <td style="font-weight: 600;">${doc.name}</td>
                            <td>${doc.required ? 'Required' : 'Optional'}</td>
                            <td>
                              <span class="ws-status-pill ${getDocPillClass(doc.status)}">${doc.status}</span>
                            </td>
                            <td style="font-size: 0.76rem; color: var(--color-text-secondary);">
                              ${doc.updatedBy} • ${doc.updatedAt}
                            </td>
                            ${
                              showFileCol
                                ? `
                                  <td>
                                    <div class="cluster" style="gap: 0.35rem;">
                                      ${
                                        doc.status !== 'Verified' && (perms.canUploadDocuments || perms.canVerifyDocuments)
                                          ? `
                                            <input type="file" hidden data-doc-upload-input="${doc.id}">
                                            <button type="button" class="ws-row-action" data-doc-upload-btn="${doc.id}">${doc.hasFile ? 'Replace' : 'Upload'}</button>
                                          `
                                          : ''
                                      }
                                      ${
                                        doc.hasFile
                                          ? `<button type="button" class="ws-row-action" data-doc-download-btn="${doc.id}" data-doc-filename="${doc.originalFilename || doc.name}">Download</button>`
                                          : doc.status === 'Verified'
                                            ? '<span style="font-size: 0.76rem; color: var(--color-text-muted);">Verified on file</span>'
                                            : ''
                                      }
                                    </div>
                                  </td>
                                `
                                : ''
                            }
                            ${
                              perms.canVerifyDocuments
                                ? `
                                  <td>
                                    <select
                                      class="doc-status-select"
                                      data-doc-select="${doc.id}"
                                      aria-label="Update status for ${doc.name}"
                                    >
                                      <option value="Verified" ${doc.status === 'Verified' ? 'selected' : ''}>Verified</option>
                                      <option value="Pending" ${doc.status === 'Pending' ? 'selected' : ''}>Pending</option>
                                      <option value="Missing" ${doc.status === 'Missing' ? 'selected' : ''}>Missing</option>
                                    </select>
                                  </td>
                                `
                                : ''
                            }
                          </tr>
                        `
                        )
                        .join('')}
                    </tbody>
                  </table>
                </div>
              </section>
            </div>

            <!-- RIGHT RAIL: WORKFLOW, INTERNAL NOTES & ACTIVITY HISTORY -->
            <aside class="dossier-rail" aria-label="Application workflow and audit trail">
              <!-- Workflow Controls -->
              ${
                perms.canAssignOfficer || perms.canUpdateStatus
                  ? `
                    <section class="ws-panel" aria-labelledby="sec-workflow">
                      <div class="ws-panel__header">
                        <div>
                          <h2 id="sec-workflow" class="ws-panel__title">Workflow Management</h2>
                          <p class="ws-panel__subtitle">Operational assignment and pre-decision routing.</p>
                        </div>
                      </div>

                      ${
                        perms.canAssignOfficer
                          ? `
                            <form id="assignOfficerForm" class="workflow-form">
                              <label for="detailAssignSelect" class="app-filter-label">Assigned Loan Officer</label>
                              <div class="workflow-inline">
                                <select id="detailAssignSelect" class="app-select">
                                  <option value="Unassigned" ${app.assignedOfficer === 'Unassigned' ? 'selected' : ''}>Unassigned</option>
                                  ${officers.map(
                                    (off) => `<option value="${off.fullName}" ${off.fullName === app.assignedOfficer ? 'selected' : ''}>${off.fullName}</option>`
                                  ).join('')}
                                </select>
                                <button type="submit" class="btn btn--primary btn--sm" id="detailAssignBtn">
                                  Assign
                                </button>
                              </div>
                            </form>
                          `
                          : ''
                      }

                      ${
                        perms.canUpdateStatus
                          ? `
                            <form id="updateStatusForm" class="workflow-form" style="${perms.canAssignOfficer ? 'padding-top: 0.65rem; border-top: 1px solid var(--color-border-subtle);' : ''}">
                              <label for="detailStatusSelect" class="app-filter-label">Operational Workflow Status</label>
                              <div class="workflow-inline">
                                <select id="detailStatusSelect" class="app-select">
                                  ${WORKFLOW_STATUSES.map(
                                    (st) => `<option value="${st}" ${st === app.status ? 'selected' : ''}>${st}</option>`
                                  ).join('')}
                                </select>
                                <button type="submit" class="btn btn--outline btn--sm" id="detailStatusBtn">
                                  Update
                                </button>
                              </div>
                            </form>
                          `
                          : ''
                      }
                    </section>
                  `
                  : ''
              }

              <!-- Internal Notes & Recommendations -->
              <section class="ws-panel" aria-labelledby="sec-notes">
                <div class="ws-panel__header">
                  <div>
                    <h2 id="sec-notes" class="ws-panel__title">Internal Notes &amp; Recommendations</h2>
                    <p class="ws-panel__subtitle">${app.notes.length} recorded note${app.notes.length === 1 ? '' : 's'}.</p>
                  </div>
                </div>

                ${
                  perms.canAddNotes
                    ? `
                      <form id="addNoteForm" class="workflow-form">
                        <label for="detailNoteType" class="app-filter-label">Note Category</label>
                        <select id="detailNoteType" class="app-select">
                          ${perms.allowedNoteTypes.map((t) => `<option value="${t}">${t}</option>`).join('')}
                        </select>
                        <label for="detailNoteText" class="app-filter-label">Note Details</label>
                        <textarea id="detailNoteText" class="app-textarea" placeholder="Add verification observation, recommendation, or supervisory guidance..."></textarea>
                        <button type="submit" class="btn btn--primary btn--sm" id="detailAddNoteBtn">
                          Add Note
                        </button>
                      </form>
                    `
                    : ''
                }

                <div class="notes-list" id="detailNotesList">
                  ${
                    app.notes.length === 0
                      ? `<p style="font-size: 0.8rem; color: var(--color-text-muted);">No internal notes recorded yet for this demonstration application.</p>`
                      : app.notes
                          .map(
                            (n) => `
                            <article class="note-entry">
                              <div class="note-entry__head">
                                <span class="note-entry__author">${n.author} (${n.role})</span>
                                <span class="note-entry__type">${n.type}</span>
                              </div>
                              <p class="note-entry__text">${n.text}</p>
                              <span class="note-entry__time">${n.timestamp}</span>
                            </article>
                          `
                          )
                          .join('')
                  }
                </div>
              </section>

              <!-- Chronological Activity History -->
              <section class="ws-panel" aria-labelledby="sec-activity">
                <div class="ws-panel__header">
                  <div>
                    <h2 id="sec-activity" class="ws-panel__title">Application Activity History</h2>
                    <p class="ws-panel__subtitle">Audit log of demonstration actions with actor and timestamp.</p>
                  </div>
                </div>

                <ol class="activity-list" id="detailActivityList">
                  ${app.history
                    .map(
                      (ev) => `
                      <li class="activity-item">
                        <div class="activity-item__title">${ev.action}</div>
                        <div class="activity-item__detail">${ev.detail}</div>
                        <div class="activity-item__meta">${ev.actor} (${ev.role}) • ${ev.timestamp}</div>
                      </li>
                    `
                    )
                    .join('')}
                </ol>
              </section>
            </aside>
          </div>
        `;

        // Bind role switcher
        const roleSelect = outlet.querySelector('#detailDemoRoleSwitch');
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
          navigate(`/workspace/applications/${applicationId}`);
        });

        // Assign Officer submit
        outlet.querySelector('#assignOfficerForm')?.addEventListener('submit', async (e) => {
          e.preventDefault();
          const chosenOfficer = outlet.querySelector('#detailAssignSelect')?.value;
          const res = await assignApplicationOfficerAsync(app.id, chosenOfficer, getState().auth);
          flashFeedback = res.ok
            ? { type: 'success', text: `Assigned ${app.id} to ${chosenOfficer} and logged in Activity History.` }
            : { type: 'error', text: res.error };
          renderDossier();
        });

        // Update Workflow Status submit
        outlet.querySelector('#updateStatusForm')?.addEventListener('submit', async (e) => {
          e.preventDefault();
          const nextStatus = outlet.querySelector('#detailStatusSelect')?.value;
          const res = await updateApplicationStatusAsync(app.id, nextStatus, getState().auth);
          flashFeedback = res.ok
            ? { type: 'success', text: `Updated operational status to "${nextStatus}" and recorded in Activity History.` }
            : { type: 'error', text: res.error };
          renderDossier();
        });

        // Financial Profile Editor toggle & submit
        outlet.querySelector('#toggleFinancialEditBtn')?.addEventListener('click', () => {
          showFinancialEditor = !showFinancialEditor;
          renderDossier();
        });

        outlet.querySelector('#financialEditForm')?.addEventListener('submit', async (e) => {
          e.preventDefault();
          const numOrNull = (sel) => {
            const val = outlet.querySelector(sel)?.value?.trim();
            return val === '' || val === undefined ? null : Number(val);
          };
          const strOrNull = (sel) => {
            const val = outlet.querySelector(sel)?.value?.trim();
            return val ? val : null;
          };
          const patchPayload = {
            employment_length: strOrNull('#finEmpLength'),
            home_ownership: strOrNull('#finHomeOwnership'),
            annual_income: numOrNull('#finAnnualIncome'),
            dti_percent: numOrNull('#finDti'),
            fico_range_low: numOrNull('#finFico'),
            credit_age_years: numOrNull('#finCreditAge'),
            open_accounts: numOrNull('#finOpenAcc'),
            total_accounts: numOrNull('#finTotalAcc'),
            revolving_balance: numOrNull('#finRevolBal'),
            revolving_util: numOrNull('#finRevolUtil'),
            delinq_2yrs: numOrNull('#finDelinq2yrs'),
            inq_last_6mths: numOrNull('#finInq6m'),
            income_verification_status: outlet.querySelector('#finIncomeVer')?.value || undefined,
            int_rate: numOrNull('#finIntRate'),
            installment: numOrNull('#finInstallment'),
            pub_rec: numOrNull('#finPubRec'),
            mort_acc: numOrNull('#finMortAcc'),
            total_rev_hi_lim: numOrNull('#finTotalRevHi'),
            application_type: strOrNull('#finAppType'),
            sub_grade: strOrNull('#finSubGrade')?.toUpperCase() ?? null,
          };
          Object.keys(patchPayload).forEach((k) => {
            if (patchPayload[k] === undefined) delete patchPayload[k];
          });
          const res = await updateFinancialProfileAsync(app.id, patchPayload);
          if (res.ok) {
            showFinancialEditor = false;
            simState.draft = null;
          }
          flashFeedback = res.ok
            ? { type: 'success', text: 'Financial profile updated in MySQL 8 and logged in Activity History.' }
            : { type: 'error', text: res.error };
          renderDossier();
        });

        // Live ML Stage 1 & Stage 2 actions
        outlet.querySelector('#runStage1Btn')?.addEventListener('click', async () => {
          if (mlRunningStage) return;
          mlRunningStage = 'stage1';
          flashFeedback = {
            type: 'info',
            text: 'Running Stage 1 Eligibility Screening (Random Forest • 4 features • threshold 0.80)...',
          };
          renderDossier();
          const res = await runLiveStage1ApiCheckAsync(app);
          mlRunningStage = null;
          const prob = res.response?.probabilities?.accepted_1;
          flashFeedback = res.ok
            ? {
                type: 'success',
                text: `Stage 1 Eligibility Complete (Random Forest): ${prob != null ? `${(Number(prob) * 100).toFixed(1)}%` : 'Recorded'} acceptance proxy (${res.response?.predicted_label || 'Completed'} • Threshold 0.80 • Saved to MySQL).`,
              }
            : { type: 'error', text: res.error };
          renderDossier();
        });

        outlet.querySelector('#runStage2Btn')?.addEventListener('click', async () => {
          if (mlRunningStage) return;
          mlRunningStage = 'stage2';
          flashFeedback = {
            type: 'info',
            text: 'Running Stage 2 Repayment Risk Assessment (LightGBM • 24 features • threshold 0.30)...',
          };
          renderDossier();
          const res = await runLiveStage2ApiCheckAsync(app);
          mlRunningStage = null;
          const prob = res.response?.probabilities?.charged_off_or_default_1;
          flashFeedback = res.ok
            ? {
                type: 'success',
                text: `Stage 2 Repayment Risk Complete (LightGBM): ${prob != null ? `${(Number(prob) * 100).toFixed(1)}%` : 'Recorded'} default probability (${res.response?.predicted_label || 'Completed'} • Threshold 0.30 • Saved to MySQL).`,
              }
            : { type: 'error', text: res.error };
          renderDossier();
        });

        // What-If Scenario Simulator handlers
        outlet.querySelector('#toggleSimBtn')?.addEventListener('click', () => {
          simOpen = !simOpen;
          renderDossier();
        });

        outlet.querySelector('#openFinancialEditorFromSimBtn')?.addEventListener('click', () => {
          showFinancialEditor = true;
          renderDossier();
          outlet.querySelector('#finIntRate')?.scrollIntoView({ behavior: 'smooth', block: 'center' });
          outlet.querySelector('#finIntRate')?.focus();
        });

        outlet.querySelectorAll('[data-sim-stage]').forEach((btn) => {
          btn.addEventListener('click', () => {
            if (simState.loading) return;
            simState.stage = btn.getAttribute('data-sim-stage');
            simState.error = null;
            simState.result = null;
            renderDossier();
          });
        });

        outlet.querySelector('#resetSimBtn')?.addEventListener('click', () => {
          if (simState.loading) return;
          simState.draft = null;
          simState.error = null;
          simState.result = null;
          renderDossier();
        });

        outlet.querySelector('#simForm')?.addEventListener('submit', async (e) => {
          e.preventDefault();
          if (simState.loading) return;
          simState.loading = true;
          simState.error = null;

          if (simState.stage === 'stage1') {
            simState.draft.loan_amount = outlet.querySelector('#simLoanAmount')?.value ?? simState.draft.loan_amount;
            simState.draft.dti_percent = outlet.querySelector('#simDti')?.value ?? simState.draft.dti_percent;
            simState.draft.employment_length = outlet.querySelector('#simEmpLength')?.value ?? simState.draft.employment_length;
            simState.draft.state = (outlet.querySelector('#simState')?.value ?? simState.draft.state).trim().toUpperCase();
            renderDossier();

            const simRes = await runStage1SimulationAsync(app, {
              loan_amount: simState.draft.loan_amount,
              dti_percent: simState.draft.dti_percent,
              employment_length: simState.draft.employment_length,
              state: simState.draft.state,
            });
            simState.loading = false;
            if (!simRes.ok) {
              simState.error = simRes.error;
              simState.result = null;
            } else {
              simState.result = simRes;
            }
            renderDossier();
            return;
          }

          simState.draft.s2_loan_amnt = outlet.querySelector('#simS2Amount')?.value ?? simState.draft.s2_loan_amnt;
          simState.draft.s2_int_rate = outlet.querySelector('#simS2IntRate')?.value ?? simState.draft.s2_int_rate;
          simState.draft.s2_annual_inc = outlet.querySelector('#simS2Income')?.value ?? simState.draft.s2_annual_inc;
          simState.draft.s2_dti = outlet.querySelector('#simS2Dti')?.value ?? simState.draft.s2_dti;
          simState.draft.s2_fico = outlet.querySelector('#simS2Fico')?.value ?? simState.draft.s2_fico;
          simState.draft.s2_installment = outlet.querySelector('#simS2Installment')?.value ?? simState.draft.s2_installment;
          simState.draft.s2_pub_rec = outlet.querySelector('#simS2PubRec')?.value ?? simState.draft.s2_pub_rec;
          simState.draft.s2_app_type = outlet.querySelector('#simS2AppType')?.value ?? simState.draft.s2_app_type;
          simState.draft.s2_sub_grade = (outlet.querySelector('#simS2SubGrade')?.value ?? simState.draft.s2_sub_grade).trim().toUpperCase();
          renderDossier();

          const simRes = await runStage2SimulationAsync(app, {
            loan_amnt: Number(simState.draft.s2_loan_amnt),
            int_rate: Number(simState.draft.s2_int_rate),
            annual_inc: Number(simState.draft.s2_annual_inc),
            dti: Number(simState.draft.s2_dti),
            fico_range_low: Number(simState.draft.s2_fico),
            installment: Number(simState.draft.s2_installment),
            pub_rec: Number(simState.draft.s2_pub_rec),
            application_type: simState.draft.s2_app_type,
            sub_grade: simState.draft.s2_sub_grade,
          });
          simState.loading = false;
          if (!simRes.ok) {
            simState.error = simRes.error;
            simState.result = null;
          } else {
            simState.result = simRes;
          }
          renderDossier();
        });

        // Document Verification toggles
        outlet.querySelectorAll('[data-doc-select]').forEach((sel) => {
          sel.addEventListener('change', async () => {
            const docId = sel.getAttribute('data-doc-select');
            const res = await updateDocumentStatusAsync(app.id, docId, sel.value, getState().auth);
            flashFeedback = res.ok
              ? { type: 'success', text: `Document verification updated to "${sel.value}" and recorded in Activity History.` }
              : { type: 'error', text: res.error };
            renderDossier();
          });
        });

        // Document File Uploads & Downloads
        outlet.querySelectorAll('[data-doc-upload-btn]').forEach((btn) => {
          btn.addEventListener('click', () => {
            const docId = btn.getAttribute('data-doc-upload-btn');
            const fileInput = outlet.querySelector(`[data-doc-upload-input="${docId}"]`);
            fileInput?.click();
          });
        });

        outlet.querySelectorAll('[data-doc-upload-input]').forEach((input) => {
          input.addEventListener('change', async () => {
            const docId = input.getAttribute('data-doc-upload-input');
            const file = input.files?.[0];
            if (!file) return;
            flashFeedback = { type: 'info', text: `Uploading "${file.name}" to FastAPI storage...` };
            renderDossier();
            const res = await uploadDocumentFileAsync(app.id, docId, file);
            flashFeedback = res.ok
              ? { type: 'success', text: `Uploaded "${file.name}" securely and recorded SHA-256 hash in MySQL 8.` }
              : { type: 'error', text: res.error };
            renderDossier();
          });
        });

        outlet.querySelectorAll('[data-doc-download-btn]').forEach((btn) => {
          btn.addEventListener('click', async () => {
            const docId = btn.getAttribute('data-doc-download-btn');
            const filename = btn.getAttribute('data-doc-filename') || `document_${docId}`;
            const res = await downloadDocumentFileAsync(app.id, docId, filename);
            if (res && !res.ok) {
              flashFeedback = { type: 'error', text: res.error || 'Could not download document.' };
              renderDossier();
            }
          });
        });

        // Completed Application Export (Excel & Printable PDF from MySQL 8)
        outlet.querySelector('#detailExportXlsxBtn')?.addEventListener('click', async () => {
          const res = await downloadCompletedApplicationAsync(app.id, 'xlsx');
          flashFeedback = res.ok
            ? { type: 'success', text: `Downloaded Meridian_Credit_${app.id}.xlsx from MySQL 8.` }
            : { type: 'error', text: res.error || 'Could not export Excel application.' };
          renderDossier();
        });

        outlet.querySelector('#detailExportPdfBtn')?.addEventListener('click', async () => {
          const res = await downloadCompletedApplicationAsync(app.id, 'pdf');
          flashFeedback = res.ok
            ? { type: 'success', text: `Downloaded Meridian_Credit_${app.id}.pdf from MySQL 8.` }
            : { type: 'error', text: res.error || 'Could not export PDF application.' };
          renderDossier();
        });

        // Application Integrity Panel controls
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

        // Add Internal Note submit
        outlet.querySelector('#addNoteForm')?.addEventListener('submit', async (e) => {
          e.preventDefault();
          const noteType = outlet.querySelector('#detailNoteType')?.value;
          const noteText = outlet.querySelector('#detailNoteText')?.value;
          const res = await addInternalNoteAsync(app.id, noteType, noteText, getState().auth);
          flashFeedback = res.ok
            ? { type: 'success', text: `${noteType} added and logged in Activity History.` }
            : { type: 'error', text: res.error };
          renderDossier();
        });
      };

      if (!backendActive) {
        renderDossier();
      } else {
        outlet.innerHTML = `<div class="ws-demo-banner"><span>Loading application <code>${applicationId}</code> from MySQL 8...</span></div>`;
        Promise.all([
          fetchApplicationDetailAsync(applicationId),
          fetchApplicationIntegrityAsync(applicationId),
        ]).then(([res, intRes]) => {
          if (isDisposed) return;
          if (!res.ok) loadError = res.error || 'Failed fetching application details.';
          if (intRes.ok) integrityState.data = intRes.data;
          renderDossier();
        });
      }
      return () => cleanups.forEach((fn) => fn());
    }
  );
}
