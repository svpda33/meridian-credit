/**
 * Meridian Credit — New Loan Application Intake Workspace (#/workspace/applications/new)
 *
 * Restricted strictly to authorized Loan Officers.
 * Supports two complete, MySQL-persisted intake workflows:
 *  - Method A: Structured Manual Application Entry (Sections A–D, exact Stage 1 & 24-feature Stage 2 contract)
 *  - Method B: Download Blank Bank Form (.xlsx / .pdf), Upload Completed .xlsx, Review/Correct & Confirm
 *  - Post-Submission: Download Completed Application (.xlsx / .pdf) directly from MySQL 8
 */

import { navigate } from '../core/router.js';
import { isBackendModeActive } from '../core/config.js';
import { getState } from '../core/store.js';
import { renderIcon } from '../components/brand.js';
import { LOAN_TYPES } from '../data/applicationsDemoData.js';
import {
  createApplicationAsync,
  downloadBlankApplicationTemplateAsync,
  downloadCompletedApplicationAsync,
  getRolePermissions,
  uploadCompletedExcelForPreviewAsync,
} from '../services/applicationsStore.js';
import { STAGE1_EMPLOYMENT_OPTIONS } from '../services/decisionService.js';
import { mountWorkspaceShell } from './workspaceShell.js';

const EMPLOYMENT_STATUS_OPTIONS = [
  'Full-Time Employed',
  'Part-Time Employed',
  'Self-Employed',
  'Contract',
  'Retired',
  'Unemployed',
];

const HOME_OWNERSHIP_OPTIONS = ['RENT', 'MORTGAGE', 'OWN', 'OTHER'];
const VERIFICATION_OPTIONS = ['Not Verified', 'Source Verified', 'Verified'];
const SUB_GRADE_OPTIONS = ['A', 'B', 'C', 'D', 'E', 'F', 'G'].flatMap((g) =>
  [1, 2, 3, 4, 5].map((n) => `${g}${n}`)
);

function escapeHtml(str) {
  return String(str ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function emptyFormState() {
  return {
    applicant_name: '',
    applicant_dob: '',
    applicant_email: '',
    applicant_phone: '',
    residential_address: '',
    state_code: '',
    employment_status: '',
    employer: '',
    employment_length: '',
    occupation: '',
    requested_amount: '',
    loan_type: 'Debt Consolidation',
    tenure_months: '36',
    purpose: '',
    application_type: '',
    int_rate: '',
    installment: '',
    annual_income: '',
    monthly_income: '',
    monthly_expenses: '',
    existing_obligations: '',
    dti_percent: '',
    home_ownership: '',
    income_verification_status: 'Not Verified',
    fico_range_low: '',
    sub_grade: '',
    credit_age_years: '',
    open_accounts: '',
    total_accounts: '',
    revolving_balance: '',
    revolving_util: '',
    pub_rec: '',
    delinq_2yrs: '',
    inq_last_6mths: '',
    mort_acc: '',
    total_rev_hi_lim: '',
  };
}

export function mountNewApplicationView(root) {
  return mountWorkspaceShell(
    root,
    { activeNavId: 'new-application', pageLabel: 'New Loan Application' },
    (outlet) => {
      let isDisposed = false;
      const backendActive = isBackendModeActive();
      const auth = getState().auth;
      const perms = getRolePermissions(auth, null);

      let activeMethod = 'manual'; // 'manual' | 'upload'
      let formData = emptyFormState();
      let intakeSource = 'manual';
      let intakeFilename = null;
      let uploadPreview = null;
      let fieldErrors = {};
      let flashFeedback = null;
      let isSubmitting = false;
      let isUploading = false;
      let createdApplication = null;

      const captureFormInputs = () => {
        const form = outlet.querySelector('#newLoanIntakeForm');
        if (!form) return;
        Object.keys(formData).forEach((key) => {
          const el = form.querySelector(`[name="${key}"]`);
          if (el) formData[key] = el.value;
        });
      };

      const validateFormBeforeSubmit = () => {
        const errs = {};
        const name = formData.applicant_name.trim();
        if (name.length < 2) errs.applicant_name = 'Enter applicant full name (at least 2 characters).';

        const email = formData.applicant_email.trim();
        if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) errs.applicant_email = 'Enter a valid email address.';

        const state = formData.state_code.trim().toUpperCase();
        if (!/^[A-Z]{2}$/.test(state)) errs.state_code = 'Enter a 2-letter US state code (e.g. CA, NY).';

        if (!formData.loan_type) errs.loan_type = 'Select a loan type.';
        const amount = Number(formData.requested_amount);
        if (!formData.requested_amount.trim() || !Number.isFinite(amount) || amount <= 0) {
          errs.requested_amount = 'Enter a positive requested loan amount.';
        }

        const tenure = Number(formData.tenure_months);
        if (![36, 60].includes(tenure)) errs.tenure_months = 'Select 36 or 60 months.';

        if (formData.purpose.trim().length < 5) {
          errs.purpose = 'Enter loan purpose (at least 5 characters).';
        }

        const annualInc = Number(formData.annual_income);
        if (!formData.annual_income.trim() || !Number.isFinite(annualInc) || annualInc <= 0) {
          errs.annual_income = 'Enter positive annual gross income.';
        }

        if (!HOME_OWNERSHIP_OPTIONS.includes(formData.home_ownership)) {
          errs.home_ownership = 'Select home ownership status.';
        }

        if (formData.applicant_dob.trim() && !/^\d{4}-\d{2}-\d{2}$/.test(formData.applicant_dob.trim())) {
          errs.applicant_dob = 'Use YYYY-MM-DD date format.';
        }

        if (formData.application_type && formData.application_type !== 'Individual') {
          errs.application_type = 'Only Individual is supported by the trained Stage 2 model.';
        }

        if (formData.fico_range_low.trim()) {
          const fico = Number(formData.fico_range_low);
          if (!Number.isInteger(fico) || fico < 300 || fico > 850) {
            errs.fico_range_low = 'FICO score must be an integer between 300 and 850.';
          }
        }

        if (formData.sub_grade.trim()) {
          const sg = formData.sub_grade.trim().toUpperCase();
          if (!SUB_GRADE_OPTIONS.includes(sg)) {
            errs.sub_grade = 'Sub-grade must be between A1 and G5.';
          }
        }

        const positiveOptional = [
          ['int_rate', 'Interest rate must be greater than 0.'],
          ['installment', 'Installment must be greater than 0.'],
        ];
        positiveOptional.forEach(([k, msg]) => {
          if (formData[k].trim()) {
            const v = Number(formData[k]);
            if (!Number.isFinite(v) || v <= 0) errs[k] = msg;
          }
        });

        const nonNegativeOptional = [
          'monthly_income',
          'monthly_expenses',
          'existing_obligations',
          'dti_percent',
          'credit_age_years',
          'open_accounts',
          'total_accounts',
          'revolving_balance',
          'revolving_util',
          'pub_rec',
          'delinq_2yrs',
          'inq_last_6mths',
          'mort_acc',
          'total_rev_hi_lim',
        ];
        nonNegativeOptional.forEach((k) => {
          if (formData[k].trim()) {
            const v = Number(formData[k]);
            if (!Number.isFinite(v) || v < 0) errs[k] = 'Must be 0 or greater.';
          }
        });

        return errs;
      };

      const buildApiPayload = () => {
        const optStr = (v) => {
          const s = String(v ?? '').trim();
          return s ? s : undefined;
        };
        const optNum = (v) => {
          const s = String(v ?? '').trim();
          return s === '' ? undefined : Number(s);
        };
        const payload = {
          applicant_name: formData.applicant_name.trim(),
          applicant_dob: optStr(formData.applicant_dob),
          applicant_email: formData.applicant_email.trim(),
          applicant_phone: optStr(formData.applicant_phone),
          residential_address: optStr(formData.residential_address),
          state_code: formData.state_code.trim().toUpperCase(),
          employment_status: optStr(formData.employment_status),
          employer: optStr(formData.employer),
          employment_length: optStr(formData.employment_length),
          occupation: optStr(formData.occupation),
          requested_amount: Number(formData.requested_amount),
          loan_type: formData.loan_type,
          tenure_months: Number(formData.tenure_months),
          purpose: formData.purpose.trim(),
          application_type: optStr(formData.application_type),
          int_rate: optNum(formData.int_rate),
          installment: optNum(formData.installment),
          annual_income: Number(formData.annual_income),
          monthly_income: optNum(formData.monthly_income),
          monthly_expenses: optNum(formData.monthly_expenses),
          existing_obligations: optNum(formData.existing_obligations),
          dti_percent: optNum(formData.dti_percent),
          home_ownership: formData.home_ownership,
          income_verification_status: formData.income_verification_status || 'Not Verified',
          fico_range_low: optNum(formData.fico_range_low),
          sub_grade: optStr(formData.sub_grade)?.toUpperCase(),
          credit_age_years: optNum(formData.credit_age_years),
          open_accounts: optNum(formData.open_accounts),
          total_accounts: optNum(formData.total_accounts),
          revolving_balance: optNum(formData.revolving_balance),
          revolving_util: optNum(formData.revolving_util),
          pub_rec: optNum(formData.pub_rec),
          delinq_2yrs: formData.delinq_2yrs.trim() === '' ? 0 : Number(formData.delinq_2yrs),
          inq_last_6mths: formData.inq_last_6mths.trim() === '' ? 0 : Number(formData.inq_last_6mths),
          mort_acc: optNum(formData.mort_acc),
          total_rev_hi_lim: optNum(formData.total_rev_hi_lim),
          intake_source: intakeSource,
          intake_filename: intakeFilename || undefined,
        };
        Object.keys(payload).forEach((k) => {
          if (payload[k] === undefined) delete payload[k];
        });
        return payload;
      };

      const renderFieldError = (key) =>
        fieldErrors[key]
          ? `<span class="intake-field-error" role="alert">${escapeHtml(fieldErrors[key])}</span>`
          : '';

      const invalidClass = (key) => (fieldErrors[key] ? ' is-invalid' : '');

      const render = () => {
        if (isDisposed) return;

        if (!perms.canSubmitApplication) {
          const dest = perms.role === 'Admin' ? '/workspace/audit' : '/workspace/applications';
          navigate(dest);
          return;
        }

        if (createdApplication) {
          outlet.innerHTML = `
            <div class="intake-page">
              <a href="#/workspace/applications" class="dossier-breadcrumb" data-route="/workspace/applications">
                ${renderIcon('arrowLeft')}
                <span>Back to Applications Registry</span>
              </a>

              <section class="ws-panel intake-success-card" aria-live="polite">
                <span class="ws-page-header__eyebrow">PERSISTED IN MYSQL 8</span>
                <h1 class="ws-page-header__title" style="margin-top: 0.25rem;">Application ${escapeHtml(createdApplication.id)} Created</h1>
                <p style="margin-top: 0.4rem; font-size: 0.9rem; color: var(--color-text-secondary);">
                  <strong>${escapeHtml(createdApplication.applicantName)}</strong> • ${escapeHtml(createdApplication.loanType)} • $${Number(createdApplication.requestedAmount).toLocaleString('en-US')} (${escapeHtml(createdApplication.tenure)}) • Status: <strong>${escapeHtml(createdApplication.status)}</strong>
                </p>

                ${
                  flashFeedback
                    ? `<div class="inline-feedback inline-feedback--${flashFeedback.type}" style="margin-top: 0.85rem;">${escapeHtml(flashFeedback.text)}</div>`
                    : ''
                }

                <div class="cluster" style="margin-top: 1.15rem; gap: 0.65rem; flex-wrap: wrap;">
                  <button type="button" class="btn btn--primary btn--sm" id="openCreatedDossierBtn">
                    Open Application Dossier
                  </button>
                  <button type="button" class="btn btn--outline btn--sm" id="downloadCompletedXlsxBtn">
                    Download Completed Application — Excel
                  </button>
                  <button type="button" class="btn btn--outline btn--sm" id="downloadCompletedPdfBtn">
                    Download Printable Application — PDF
                  </button>
                  <button type="button" class="btn btn--ghost btn--sm" id="createAnotherAppBtn">
                    Create Another Application
                  </button>
                </div>
              </section>
            </div>
          `;

          outlet.querySelectorAll('[data-route]').forEach((el) => {
            el.addEventListener('click', (e) => {
              e.preventDefault();
              navigate(el.getAttribute('data-route'));
            });
          });
          outlet.querySelector('#openCreatedDossierBtn')?.addEventListener('click', () => {
            navigate(`/workspace/applications/${encodeURIComponent(createdApplication.id)}`);
          });
          outlet.querySelector('#downloadCompletedXlsxBtn')?.addEventListener('click', async () => {
            const res = await downloadCompletedApplicationAsync(createdApplication.id, 'xlsx');
            flashFeedback = res.ok
              ? { type: 'success', text: `Downloaded Meridian_Credit_${createdApplication.id}.xlsx from MySQL 8.` }
              : { type: 'error', text: res.error || 'Excel export failed.' };
            render();
          });
          outlet.querySelector('#downloadCompletedPdfBtn')?.addEventListener('click', async () => {
            const res = await downloadCompletedApplicationAsync(createdApplication.id, 'pdf');
            flashFeedback = res.ok
              ? { type: 'success', text: `Downloaded Meridian_Credit_${createdApplication.id}.pdf from MySQL 8.` }
              : { type: 'error', text: res.error || 'PDF export failed.' };
            render();
          });
          outlet.querySelector('#createAnotherAppBtn')?.addEventListener('click', () => {
            createdApplication = null;
            formData = emptyFormState();
            uploadPreview = null;
            intakeSource = 'manual';
            intakeFilename = null;
            fieldErrors = {};
            flashFeedback = null;
            render();
          });
          return;
        }

        const missingReqFromPreview = uploadPreview?.missing_required_fields || [];
        const previewErrList = Object.values(uploadPreview?.field_errors || {});
        const previewWarnings = uploadPreview?.warnings || [];

        outlet.innerHTML = `
          <div class="intake-page">
            <a href="#/workspace/applications" class="dossier-breadcrumb" data-route="/workspace/applications">
              ${renderIcon('arrowLeft')}
              <span>Back to Applications Registry</span>
            </a>

            <div class="ws-page-header">
              <div>
                <span class="ws-page-header__eyebrow">LOAN OFFICER INTAKE • MYSQL 8</span>
                <h1 class="ws-page-header__title">New Loan Application</h1>
                <p class="ws-page-header__desc">
                  Enter applicant details manually or upload a completed Meridian Credit Excel application template.
                </p>
              </div>
              <div class="cluster" style="gap: 0.5rem; flex-wrap: wrap;">
                <button type="button" class="btn btn--outline btn--sm" id="downloadBlankXlsxBtn" ${!backendActive ? 'disabled' : ''}>
                  Download Blank Loan Application Form (.xlsx)
                </button>
                <button type="button" class="btn btn--ghost btn--sm" id="downloadBlankPdfBtn" ${!backendActive ? 'disabled' : ''}>
                  Blank Printable Form (PDF)
                </button>
              </div>
            </div>

            ${
              !backendActive
                ? `<div class="inline-feedback inline-feedback--error" style="margin-bottom: 1rem;">Live FastAPI + MySQL 8 backend is required to save applications and process templates.</div>`
                : ''
            }

            ${
              flashFeedback
                ? `<div class="inline-feedback inline-feedback--${flashFeedback.type}" role="alert" style="margin-bottom: 1rem;">${escapeHtml(flashFeedback.text)}</div>`
                : ''
            }

            <div class="intake-method-bar">
              <div class="ws-segmented" role="tablist" aria-label="Application intake method">
                <button
                  type="button"
                  role="tab"
                  class="ws-segmented__btn${activeMethod === 'manual' ? ' is-active' : ''}"
                  data-intake-method="manual"
                  aria-selected="${activeMethod === 'manual'}"
                >
                  Method A — Manual Entry
                </button>
                <button
                  type="button"
                  role="tab"
                  class="ws-segmented__btn${activeMethod === 'upload' ? ' is-active' : ''}"
                  data-intake-method="upload"
                  aria-selected="${activeMethod === 'upload'}"
                >
                  Method B — Upload Completed Excel (.xlsx)
                </button>
              </div>
            </div>

            ${
              activeMethod === 'upload'
                ? `
                  <section class="ws-panel intake-upload-panel" aria-labelledby="upload-heading">
                    <div class="ws-panel__header">
                      <div>
                        <h2 id="upload-heading" class="ws-panel__title">Upload Completed Loan Application</h2>
                        <p class="ws-panel__subtitle">
                          Upload a completed Meridian Credit structured <code>.xlsx</code> template (<code>MC-APP-TEMPLATE-V1</code>, max 5 MB). Values are extracted for review and correction before saving.
                        </p>
                      </div>
                    </div>

                    <div class="intake-dropzone" id="excelDropzone">
                      <input type="file" id="excelUploadInput" accept=".xlsx" hidden>
                      <div class="intake-dropzone__content">
                        <strong>Select completed .xlsx application template</strong>
                        <span>Formulas, macros, and non-.xlsx files are blocked. Missing fields are never fabricated.</span>
                      </div>
                      <button type="button" class="btn btn--primary btn--sm" id="chooseExcelFileBtn" ${isUploading || !backendActive ? 'disabled' : ''}>
                        ${isUploading ? 'Validating & Extracting...' : 'Upload Completed Loan Application'}
                      </button>
                    </div>
                  </section>
                `
                : ''
            }

            ${
              uploadPreview
                ? `
                  <section class="ws-panel intake-review-banner" aria-live="polite">
                    <div class="cluster cluster--between" style="flex-wrap: wrap; gap: 0.5rem;">
                      <div>
                        <strong style="color: var(--color-text-primary);">Extracted Form Review: ${escapeHtml(uploadPreview.filename)}</strong>
                        <span class="app-count-badge" style="margin-left: 0.4rem;">${escapeHtml(uploadPreview.template_version)}</span>
                      </div>
                      <span class="app-count-badge">
                        ${uploadPreview.stage2_ready ? 'All 24 Stage 2 Features Present' : `Stage 2 Missing: ${uploadPreview.missing_stage2_fields.length}`}
                      </span>
                    </div>

                    ${
                      previewErrList.length > 0
                        ? `<div class="inline-feedback inline-feedback--error" style="margin-top: 0.65rem;"><strong>Invalid values found:</strong> ${previewErrList.map(escapeHtml).join(' • ')}</div>`
                        : ''
                    }
                    ${
                      missingReqFromPreview.length > 0
                        ? `<div class="missing-alert" style="margin-top: 0.65rem;"><strong>Missing required fields:</strong> <code>${missingReqFromPreview.map(escapeHtml).join(', ')}</code></div>`
                        : ''
                    }
                    ${
                      previewWarnings.length > 0
                        ? `<div class="missing-alert" style="margin-top: 0.65rem;">${previewWarnings.map(escapeHtml).join('<br>')}</div>`
                        : ''
                    }
                    <p style="margin-top: 0.6rem; font-size: 0.8rem; color: var(--color-text-secondary);">
                      Review and correct any extracted fields below, then click <strong>Confirm &amp; Submit Application</strong> to persist in MySQL 8.
                    </p>
                  </section>
                `
                : ''
            }

            <form id="newLoanIntakeForm" class="intake-form" novalidate>
              <!-- SECTION A: APPLICANT INFORMATION -->
              <section class="ws-panel">
                <div class="ws-panel__header">
                  <div>
                    <h2 class="ws-panel__title">A. Applicant Information</h2>
                    <p class="ws-panel__subtitle">Fields marked with <span class="req-star">*</span> are required to save an application.</p>
                  </div>
                </div>
                <div class="intake-grid">
                  <div>
                    <label for="inName" class="app-filter-label">Full Name <span class="req-star">*</span></label>
                    <input id="inName" name="applicant_name" class="app-input${invalidClass('applicant_name')}" type="text" required minlength="2" value="${escapeHtml(formData.applicant_name)}" placeholder="e.g. Priya Subramanian">
                    ${renderFieldError('applicant_name')}
                  </div>
                  <div>
                    <label for="inDob" class="app-filter-label">Date of Birth <span class="opt-tag">(Optional)</span></label>
                    <input id="inDob" name="applicant_dob" class="app-input${invalidClass('applicant_dob')}" type="date" value="${escapeHtml(formData.applicant_dob)}">
                    ${renderFieldError('applicant_dob')}
                  </div>
                  <div>
                    <label for="inEmail" class="app-filter-label">Email Address <span class="req-star">*</span></label>
                    <input id="inEmail" name="applicant_email" class="app-input${invalidClass('applicant_email')}" type="email" required value="${escapeHtml(formData.applicant_email)}" placeholder="applicant@example.com">
                    ${renderFieldError('applicant_email')}
                  </div>
                  <div>
                    <label for="inPhone" class="app-filter-label">Phone <span class="opt-tag">(Optional)</span></label>
                    <input id="inPhone" name="applicant_phone" class="app-input" type="text" maxlength="32" value="${escapeHtml(formData.applicant_phone)}" placeholder="+1-415-555-0192">
                  </div>
                  <div class="intake-grid__span2">
                    <label for="inAddress" class="app-filter-label">Residential Address <span class="opt-tag">(Optional)</span></label>
                    <input id="inAddress" name="residential_address" class="app-input" type="text" maxlength="255" value="${escapeHtml(formData.residential_address)}" placeholder="Street, City, ZIP">
                  </div>
                  <div>
                    <label for="inState" class="app-filter-label">State (2-Letter US) <span class="req-star">*</span></label>
                    <input id="inState" name="state_code" class="app-input${invalidClass('state_code')}" type="text" required maxlength="2" value="${escapeHtml(formData.state_code)}" placeholder="CA">
                    ${renderFieldError('state_code')}
                  </div>
                  <div>
                    <label for="inEmpStatus" class="app-filter-label">Employment Status <span class="opt-tag">(Optional)</span></label>
                    <select id="inEmpStatus" name="employment_status" class="app-select">
                      <option value="">-- Select --</option>
                      ${EMPLOYMENT_STATUS_OPTIONS.map((v) => `<option value="${v}" ${formData.employment_status === v ? 'selected' : ''}>${v}</option>`).join('')}
                    </select>
                  </div>
                  <div>
                    <label for="inEmployer" class="app-filter-label">Employer <span class="opt-tag">(Optional)</span></label>
                    <input id="inEmployer" name="employer" class="app-input" type="text" maxlength="160" value="${escapeHtml(formData.employer)}" placeholder="Current employer">
                  </div>
                  <div>
                    <label for="inEmpLen" class="app-filter-label">Employment Length <span class="opt-tag">(Stage 1/2)</span></label>
                    <select id="inEmpLen" name="employment_length" class="app-select">
                      <option value="">-- Unset --</option>
                      ${STAGE1_EMPLOYMENT_OPTIONS.map((v) => `<option value="${v}" ${formData.employment_length === v ? 'selected' : ''}>${v}</option>`).join('')}
                    </select>
                  </div>
                  <div>
                    <label for="inOcc" class="app-filter-label">Occupation <span class="opt-tag">(Optional)</span></label>
                    <input id="inOcc" name="occupation" class="app-input" type="text" maxlength="120" value="${escapeHtml(formData.occupation)}" placeholder="e.g. Systems Architect">
                  </div>
                </div>
              </section>

              <!-- SECTION B: LOAN INFORMATION -->
              <section class="ws-panel">
                <div class="ws-panel__header">
                  <div>
                    <h2 class="ws-panel__title">B. Loan Information</h2>
                    <p class="ws-panel__subtitle">Interest rate, installment, and Individual application type are required for Stage 2 Repayment Risk.</p>
                  </div>
                </div>
                <div class="intake-grid">
                  <div>
                    <label for="inAmount" class="app-filter-label">Requested Loan Amount (USD) <span class="req-star">*</span></label>
                    <input id="inAmount" name="requested_amount" class="app-input${invalidClass('requested_amount')}" type="number" min="100" step="100" required value="${escapeHtml(formData.requested_amount)}" placeholder="e.g. 18000">
                    ${renderFieldError('requested_amount')}
                  </div>
                  <div>
                    <label for="inLoanType" class="app-filter-label">Loan Type <span class="req-star">*</span></label>
                    <select id="inLoanType" name="loan_type" class="app-select${invalidClass('loan_type')}" required>
                      ${LOAN_TYPES.map((t) => `<option value="${t}" ${formData.loan_type === t ? 'selected' : ''}>${t}</option>`).join('')}
                    </select>
                    ${renderFieldError('loan_type')}
                  </div>
                  <div>
                    <label for="inTenure" class="app-filter-label">Loan Tenure <span class="req-star">*</span></label>
                    <select id="inTenure" name="tenure_months" class="app-select${invalidClass('tenure_months')}" required>
                      <option value="36" ${String(formData.tenure_months) === '36' ? 'selected' : ''}>36 months</option>
                      <option value="60" ${String(formData.tenure_months) === '60' ? 'selected' : ''}>60 months</option>
                    </select>
                    ${renderFieldError('tenure_months')}
                  </div>
                  <div>
                    <label for="inAppType" class="app-filter-label">Application Type <span class="opt-tag">(Stage 2)</span></label>
                    <select id="inAppType" name="application_type" class="app-select${invalidClass('application_type')}">
                      <option value="">-- Unset --</option>
                      <option value="Individual" ${formData.application_type === 'Individual' ? 'selected' : ''}>Individual</option>
                    </select>
                    ${renderFieldError('application_type')}
                  </div>
                  <div>
                    <label for="inIntRate" class="app-filter-label">Interest Rate (%) <span class="opt-tag">(Stage 2)</span></label>
                    <input id="inIntRate" name="int_rate" class="app-input${invalidClass('int_rate')}" type="number" min="0.01" step="0.01" value="${escapeHtml(formData.int_rate)}" placeholder="e.g. 11.49">
                    ${renderFieldError('int_rate')}
                  </div>
                  <div>
                    <label for="inInstallment" class="app-filter-label">Scheduled Installment (USD) <span class="opt-tag">(Stage 2)</span></label>
                    <input id="inInstallment" name="installment" class="app-input${invalidClass('installment')}" type="number" min="0.01" step="0.01" value="${escapeHtml(formData.installment)}" placeholder="e.g. 593.50">
                    ${renderFieldError('installment')}
                  </div>
                  <div class="intake-grid__span2">
                    <label for="inPurpose" class="app-filter-label">Loan Purpose <span class="req-star">*</span></label>
                    <input id="inPurpose" name="purpose" class="app-input${invalidClass('purpose')}" type="text" required minlength="5" value="${escapeHtml(formData.purpose)}" placeholder="Describe intended use of loan funds (min 5 chars)">
                    ${renderFieldError('purpose')}
                  </div>
                </div>
              </section>

              <!-- SECTION C: FINANCIAL INFORMATION -->
              <section class="ws-panel">
                <div class="ws-panel__header">
                  <div>
                    <h2 class="ws-panel__title">C. Financial Information</h2>
                    <p class="ws-panel__subtitle">Leave unavailable optional fields blank — Meridian Credit never fabricates financial values.</p>
                  </div>
                </div>
                <div class="intake-grid">
                  <div>
                    <label for="inAnnualInc" class="app-filter-label">Annual Gross Income (USD) <span class="req-star">*</span></label>
                    <input id="inAnnualInc" name="annual_income" class="app-input${invalidClass('annual_income')}" type="number" min="1" step="100" required value="${escapeHtml(formData.annual_income)}" placeholder="e.g. 96000">
                    ${renderFieldError('annual_income')}
                  </div>
                  <div>
                    <label for="inMonthlyInc" class="app-filter-label">Monthly Income (USD) <span class="opt-tag">(Optional)</span></label>
                    <input id="inMonthlyInc" name="monthly_income" class="app-input${invalidClass('monthly_income')}" type="number" min="0" step="0.01" value="${escapeHtml(formData.monthly_income)}" placeholder="Derived from annual/12 if blank">
                    ${renderFieldError('monthly_income')}
                  </div>
                  <div>
                    <label for="inExpenses" class="app-filter-label">Monthly Expenses (USD) <span class="opt-tag">(Optional)</span></label>
                    <input id="inExpenses" name="monthly_expenses" class="app-input${invalidClass('monthly_expenses')}" type="number" min="0" step="0.01" value="${escapeHtml(formData.monthly_expenses)}" placeholder="e.g. 2800">
                    ${renderFieldError('monthly_expenses')}
                  </div>
                  <div>
                    <label for="inObligations" class="app-filter-label">Existing Monthly Obligations <span class="opt-tag">(Optional)</span></label>
                    <input id="inObligations" name="existing_obligations" class="app-input${invalidClass('existing_obligations')}" type="number" min="0" step="0.01" value="${escapeHtml(formData.existing_obligations)}" placeholder="e.g. 450">
                    ${renderFieldError('existing_obligations')}
                  </div>
                  <div>
                    <label for="inDti" class="app-filter-label">Debt-to-Income (DTI %) <span class="opt-tag">(Stage 2)</span></label>
                    <input id="inDti" name="dti_percent" class="app-input${invalidClass('dti_percent')}" type="number" min="0" max="999" step="0.1" value="${escapeHtml(formData.dti_percent)}" placeholder="e.g. 16.5">
                    ${renderFieldError('dti_percent')}
                  </div>
                  <div>
                    <label for="inHome" class="app-filter-label">Home Ownership <span class="req-star">*</span></label>
                    <select id="inHome" name="home_ownership" class="app-select${invalidClass('home_ownership')}" required>
                      <option value="">-- Select --</option>
                      ${HOME_OWNERSHIP_OPTIONS.map((h) => `<option value="${h}" ${formData.home_ownership === h ? 'selected' : ''}>${h}</option>`).join('')}
                    </select>
                    ${renderFieldError('home_ownership')}
                  </div>
                  <div>
                    <label for="inIncomeVer" class="app-filter-label">Income Verification <span class="req-star">*</span></label>
                    <select id="inIncomeVer" name="income_verification_status" class="app-select" required>
                      ${VERIFICATION_OPTIONS.map((v) => `<option value="${v}" ${formData.income_verification_status === v ? 'selected' : ''}>${v}</option>`).join('')}
                    </select>
                  </div>
                </div>
              </section>

              <!-- SECTION D: ADDITIONAL STAGE 2 CREDIT INFORMATION -->
              <section class="ws-panel">
                <div class="ws-panel__header">
                  <div>
                    <h2 class="ws-panel__title">D. Credit Bureau &amp; Stage 2 Credit Information</h2>
                    <p class="ws-panel__subtitle">Exact 24-feature Render Stage 2 contract fields (FICO lower bound, sub-grade, bureau history). Stage 2 runs only when all required fields are present.</p>
                  </div>
                </div>
                <div class="intake-grid">
                  <div>
                    <label for="inFico" class="app-filter-label">FICO Lower Bound (300–850) <span class="opt-tag">(Stage 2)</span></label>
                    <input id="inFico" name="fico_range_low" class="app-input${invalidClass('fico_range_low')}" type="number" min="300" max="850" step="1" value="${escapeHtml(formData.fico_range_low)}" placeholder="e.g. 735">
                    ${renderFieldError('fico_range_low')}
                  </div>
                  <div>
                    <label for="inSubGrade" class="app-filter-label">Credit Sub-Grade (A1–G5) <span class="opt-tag">(Stage 2)</span></label>
                    <select id="inSubGrade" name="sub_grade" class="app-select${invalidClass('sub_grade')}">
                      <option value="">-- Unset --</option>
                      ${SUB_GRADE_OPTIONS.map((sg) => `<option value="${sg}" ${formData.sub_grade.toUpperCase() === sg ? 'selected' : ''}>${sg}</option>`).join('')}
                    </select>
                    ${renderFieldError('sub_grade')}
                  </div>
                  <div>
                    <label for="inCreditAge" class="app-filter-label">Credit History Age (Years) <span class="opt-tag">(Stage 2)</span></label>
                    <input id="inCreditAge" name="credit_age_years" class="app-input${invalidClass('credit_age_years')}" type="number" min="0" step="0.1" value="${escapeHtml(formData.credit_age_years)}" placeholder="e.g. 10.5">
                    ${renderFieldError('credit_age_years')}
                  </div>
                  <div>
                    <label for="inOpenAcc" class="app-filter-label">Open Credit Lines <span class="opt-tag">(Stage 2)</span></label>
                    <input id="inOpenAcc" name="open_accounts" class="app-input${invalidClass('open_accounts')}" type="number" min="0" step="1" value="${escapeHtml(formData.open_accounts)}" placeholder="e.g. 9">
                    ${renderFieldError('open_accounts')}
                  </div>
                  <div>
                    <label for="inTotalAcc" class="app-filter-label">Total Credit Lines <span class="opt-tag">(Stage 2)</span></label>
                    <input id="inTotalAcc" name="total_accounts" class="app-input${invalidClass('total_accounts')}" type="number" min="0" step="1" value="${escapeHtml(formData.total_accounts)}" placeholder="e.g. 20">
                    ${renderFieldError('total_accounts')}
                  </div>
                  <div>
                    <label for="inRevolBal" class="app-filter-label">Revolving Balance (USD) <span class="opt-tag">(Stage 2)</span></label>
                    <input id="inRevolBal" name="revolving_balance" class="app-input${invalidClass('revolving_balance')}" type="number" min="0" step="0.01" value="${escapeHtml(formData.revolving_balance)}" placeholder="e.g. 8400">
                    ${renderFieldError('revolving_balance')}
                  </div>
                  <div>
                    <label for="inRevolUtil" class="app-filter-label">Revolving Utilization (%) <span class="opt-tag">(Optional)</span></label>
                    <input id="inRevolUtil" name="revolving_util" class="app-input${invalidClass('revolving_util')}" type="number" min="0" step="0.1" value="${escapeHtml(formData.revolving_util)}" placeholder="e.g. 21.5">
                    ${renderFieldError('revolving_util')}
                  </div>
                  <div>
                    <label for="inPubRec" class="app-filter-label">Public Records <span class="opt-tag">(Stage 2)</span></label>
                    <input id="inPubRec" name="pub_rec" class="app-input${invalidClass('pub_rec')}" type="number" min="0" step="1" value="${escapeHtml(formData.pub_rec)}" placeholder="e.g. 0">
                    ${renderFieldError('pub_rec')}
                  </div>
                  <div>
                    <label for="inDelinq" class="app-filter-label">Delinquencies (2 Yrs) <span class="opt-tag">(Optional)</span></label>
                    <input id="inDelinq" name="delinq_2yrs" class="app-input${invalidClass('delinq_2yrs')}" type="number" min="0" step="1" value="${escapeHtml(formData.delinq_2yrs)}" placeholder="0">
                    ${renderFieldError('delinq_2yrs')}
                  </div>
                  <div>
                    <label for="inInq" class="app-filter-label">Recent Inquiries (6 Mos) <span class="opt-tag">(Optional)</span></label>
                    <input id="inInq" name="inq_last_6mths" class="app-input${invalidClass('inq_last_6mths')}" type="number" min="0" step="1" value="${escapeHtml(formData.inq_last_6mths)}" placeholder="0">
                    ${renderFieldError('inq_last_6mths')}
                  </div>
                  <div>
                    <label for="inMortAcc" class="app-filter-label">Mortgage Accounts <span class="opt-tag">(Optional)</span></label>
                    <input id="inMortAcc" name="mort_acc" class="app-input${invalidClass('mort_acc')}" type="number" min="0" step="1" value="${escapeHtml(formData.mort_acc)}" placeholder="e.g. 2">
                    ${renderFieldError('mort_acc')}
                  </div>
                  <div>
                    <label for="inTotalRevHi" class="app-filter-label">Total Revolving Credit Limit <span class="opt-tag">(Optional)</span></label>
                    <input id="inTotalRevHi" name="total_rev_hi_lim" class="app-input${invalidClass('total_rev_hi_lim')}" type="number" min="0" step="0.01" value="${escapeHtml(formData.total_rev_hi_lim)}" placeholder="e.g. 40000">
                    ${renderFieldError('total_rev_hi_lim')}
                  </div>
                </div>
              </section>

              <div class="intake-submit-bar">
                <button type="button" class="btn btn--outline btn--sm" id="resetIntakeFormBtn" ${isSubmitting ? 'disabled' : ''}>
                  Clear Form
                </button>
                <button type="submit" class="btn btn--primary" id="confirmSubmitAppBtn" ${isSubmitting || !backendActive ? 'disabled' : ''}>
                  ${isSubmitting ? 'Saving to MySQL 8...' : uploadPreview ? 'Confirm & Submit Extracted Application' : 'Submit Loan Application'}
                </button>
              </div>
            </form>
          </div>
        `;

        outlet.querySelectorAll('[data-route]').forEach((el) => {
          el.addEventListener('click', (e) => {
            e.preventDefault();
            navigate(el.getAttribute('data-route'));
          });
        });

        outlet.querySelectorAll('[data-intake-method]').forEach((btn) => {
          btn.addEventListener('click', () => {
            captureFormInputs();
            activeMethod = btn.getAttribute('data-intake-method');
            render();
          });
        });

        outlet.querySelector('#downloadBlankXlsxBtn')?.addEventListener('click', async () => {
          const res = await downloadBlankApplicationTemplateAsync('xlsx');
          flashFeedback = res.ok
            ? { type: 'success', text: 'Downloaded blank Excel template (Meridian_Credit_Blank_Loan_Application.xlsx).' }
            : { type: 'error', text: res.error || 'Could not download Excel template.' };
          render();
        });

        outlet.querySelector('#downloadBlankPdfBtn')?.addEventListener('click', async () => {
          const res = await downloadBlankApplicationTemplateAsync('pdf');
          flashFeedback = res.ok
            ? { type: 'success', text: 'Downloaded blank printable PDF form (Meridian_Credit_Blank_Loan_Application.pdf).' }
            : { type: 'error', text: res.error || 'Could not download PDF template.' };
          render();
        });

        const fileInput = outlet.querySelector('#excelUploadInput');
        outlet.querySelector('#chooseExcelFileBtn')?.addEventListener('click', () => {
          fileInput?.click();
        });

        fileInput?.addEventListener('change', async () => {
          const file = fileInput.files?.[0];
          if (!file) return;
          isUploading = true;
          flashFeedback = null;
          render();

          const res = await uploadCompletedExcelForPreviewAsync(file);
          if (isDisposed) return;
          isUploading = false;

          if (!res.ok) {
            uploadPreview = null;
            flashFeedback = { type: 'error', text: res.error || 'Could not extract Excel file.' };
            render();
            return;
          }

          uploadPreview = res.preview;
          intakeSource = 'excel_upload';
          intakeFilename = res.preview.filename;
          const nextForm = emptyFormState();
          const ext = res.preview.extracted || {};
          Object.keys(nextForm).forEach((k) => {
            if (ext[k] !== null && ext[k] !== undefined) {
              nextForm[k] = String(ext[k]);
            }
          });
          formData = nextForm;
          fieldErrors = { ...(res.preview.field_errors || {}) };
          (res.preview.missing_required_fields || []).forEach((k) => {
            if (!fieldErrors[k]) fieldErrors[k] = 'Required field missing in uploaded spreadsheet.';
          });
          flashFeedback = {
            type: res.preview.valid_for_submission ? 'success' : 'info',
            text: res.preview.valid_for_submission
              ? `Extracted "${res.preview.filename}". Review values below and click Confirm & Submit.`
              : `Extracted "${res.preview.filename}" with items needing review. Correct highlighted fields before submitting.`,
          };
          render();
        });

        outlet.querySelector('#resetIntakeFormBtn')?.addEventListener('click', () => {
          formData = emptyFormState();
          uploadPreview = null;
          intakeSource = 'manual';
          intakeFilename = null;
          fieldErrors = {};
          flashFeedback = null;
          render();
        });

        outlet.querySelector('#newLoanIntakeForm')?.addEventListener('submit', async (ev) => {
          ev.preventDefault();
          if (isSubmitting) return;
          captureFormInputs();
          fieldErrors = validateFormBeforeSubmit();
          if (Object.keys(fieldErrors).length > 0) {
            flashFeedback = {
              type: 'error',
              text: `Please correct ${Object.keys(fieldErrors).length} highlighted field(s) before submitting.`,
            };
            render();
            return;
          }

          isSubmitting = true;
          flashFeedback = null;
          render();

          const payload = buildApiPayload();
          const res = await createApplicationAsync(payload);
          if (isDisposed) return;
          isSubmitting = false;

          if (!res.ok) {
            flashFeedback = { type: 'error', text: res.error || 'Could not create loan application.' };
            render();
            return;
          }

          createdApplication = res.application;
          flashFeedback = null;
          render();
        });
      };

      render();
      return () => {
        isDisposed = true;
      };
    }
  );
}
