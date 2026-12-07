/**
 * Meridian Credit — Stage 4 Reports & Analytics (#/workspace/reports)
 *
 * Banking-style analytics workspace containing:
 *  1. Global Filters (Date Range, Status, Loan Type, Assigned Officer) & CSV Exports
 *  2. Portfolio Overview (5 grounded KPIs + calculation basis disclosures)
 *  3. Application Trends (Daily / Monthly toggle chart, Status donut, Loan-Type breakdown)
 *  4. Credit Risk Analytics (Stage 1 proxy vs Stage 2 risk bands + Model-vs-Manager matrix)
 *  5. Operational Performance (Pipeline summary & Loan Officer workload/progress table)
 *
 * Strictly preserves approved Stage 1-3 screens and reuses the #8b1b41 design system.
 */

import { navigate } from '../core/router.js';
import { isBackendModeActive } from '../core/config.js';
import { getState, saveDemoAuthSession } from '../core/store.js';
import { getCanonicalRoleKey } from '../services/authService.js';
import { renderIcon } from '../components/brand.js';
import { DEMO_ROLES, LOAN_TYPES } from '../data/applicationsDemoData.js';
import {
  getAvailableOfficers,
  hydrateApplicationsFromBackend,
} from '../services/applicationsStore.js';
import {
  ACADEMIC_EVALUATION_SUMMARY,
  REPORT_STATUS_OPTIONS,
  getReportsSnapshot,
  exportBackendReportsCsv,
  generateFilteredApplicationsCsv,
  generateOfficerPerformanceCsv,
} from '../services/reportsService.js';
import {
  fetchIntegrityReportAsync,
  exportIntegrityReportCsvAsync,
} from '../services/integrityService.js';
import { mountWorkspaceShell } from './workspaceShell.js';

const CHART_FONT = {
  family: "'Inter', 'Segoe UI', Arial, sans-serif",
  size: 11,
};

const REPORT_PREVIEW_ROLES = DEMO_ROLES;

function escapeHtml(str) {
  return String(str ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function formatCurrency(value) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return '—';
  return `$${Math.round(Number(value)).toLocaleString('en-US')}`;
}

function formatPct(value, suffix = '%') {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return '—';
  return `${Number(value).toFixed(1)}${suffix}`;
}

function formatProcessingDuration(hours) {
  if (hours === null || hours === undefined || Number.isNaN(Number(hours))) {
    return 'N/A';
  }
  if (hours < 24) {
    return `${hours.toFixed(1)} hrs`;
  }
  return `${(hours / 24).toFixed(1)} days`;
}

function triggerCsvDownload(csvText, filename) {
  const blob = new Blob([csvText], { type: 'text/csv;charset=utf-8;' });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(url);
}

function getStatusColor(status) {
  switch (status) {
    case 'Approved':
      return '#166534';
    case 'Rejected':
      return '#8b1b41';
    case 'Ready for Decision Review':
      return '#2e7d5b';
    case 'Escalated for Manager Review':
      return '#b93860';
    case 'Verification Pending':
      return '#d48b28';
    case 'Under Review':
      return '#4f46e5';
    default:
      return '#8a808c';
  }
}

export function mountReportsView(root) {
  return mountWorkspaceShell(
    root,
    { activeNavId: 'reports', pageLabel: 'Reports & Analytics' },
    (outlet) => {
      const cleanups = [];
      const initialRoleKey = getCanonicalRoleKey(getState().auth);
      if (initialRoleKey === 'admin') {
        navigate('/workspace/audit');
        return () => {};
      }
      const backendActive = isBackendModeActive();
      let chartInstances = [];
      let renderSeq = 0;

      const filters = {
        datePreset: 'all', // 'all' | '7d' | '14d' | 'custom'
        dateFrom: '',
        dateTo: '',
        status: 'all',
        loanType: 'all',
        officer: 'all',
        trendMode: 'daily', // 'daily' | 'monthly'
      };

      const integrityFilters = {
        category: '',
        severity: '',
        status: '',
      };

      const destroyAllCharts = () => {
        chartInstances.forEach((chart) => {
          try {
            chart.destroy();
          } catch {
            // Ignore already-destroyed canvas errors
          }
        });
        chartInstances = [];
      };

      const buildCharts = (snapshot) => {
        destroyAllCharts();
        const ChartLib = window.Chart;
        if (!ChartLib || !snapshot?.authorized || snapshot.meta.filteredTotal === 0) {
          return;
        }

        const tooltipStyle = {
          backgroundColor: '#29222a',
          titleColor: '#ffffff',
          bodyColor: '#f3e9ed',
          padding: 10,
          cornerRadius: 6,
          titleFont: { ...CHART_FONT, weight: '600' },
          bodyFont: CHART_FONT,
        };

        // 1. Application Trends Chart (Submission Date vs Monthly Volume)
        const trendCanvas = outlet.querySelector('#repTrendChart');
        if (trendCanvas) {
          const series =
            filters.trendMode === 'monthly'
              ? snapshot.trends.monthlySeries
              : snapshot.trends.dailySeries;

          chartInstances.push(
            new ChartLib(trendCanvas, {
              type: 'bar',
              data: {
                labels: series.map((pt) => pt.label),
                datasets: [
                  {
                    label: 'Applications',
                    data: series.map((pt) => pt.count),
                    backgroundColor: '#8b1b41',
                    borderRadius: 4,
                    maxBarThickness: 36,
                  },
                ],
              },
              options: {
                responsive: true,
                maintainAspectRatio: false,
                plugins: {
                  legend: { display: false },
                  tooltip: {
                    ...tooltipStyle,
                    callbacks: {
                      label: (ctx) => ` ${ctx.parsed.y} application${ctx.parsed.y === 1 ? '' : 's'}`,
                    },
                  },
                },
                scales: {
                  x: {
                    grid: { display: false },
                    border: { color: '#e9dce1' },
                    ticks: { color: '#6e6570', font: CHART_FONT },
                  },
                  y: {
                    beginAtZero: true,
                    grid: { color: '#f1e7eb' },
                    border: { display: false },
                    ticks: {
                      stepSize: 1,
                      precision: 0,
                      color: '#8a808c',
                      font: CHART_FONT,
                    },
                  },
                },
              },
            })
          );
        }

        // 2. Application Status Distribution Donut Chart
        const statusCanvas = outlet.querySelector('#repStatusChart');
        if (statusCanvas && snapshot.trends.statusDistribution.length > 0) {
          const items = snapshot.trends.statusDistribution;
          chartInstances.push(
            new ChartLib(statusCanvas, {
              type: 'doughnut',
              data: {
                labels: items.map((i) => i.status),
                datasets: [
                  {
                    data: items.map((i) => i.count),
                    backgroundColor: items.map((i) => getStatusColor(i.status)),
                    borderColor: '#ffffff',
                    borderWidth: 2,
                  },
                ],
              },
              options: {
                responsive: true,
                maintainAspectRatio: false,
                cutout: '60%',
                plugins: {
                  legend: {
                    position: 'bottom',
                    labels: {
                      color: '#6e6570',
                      font: { ...CHART_FONT, size: 11 },
                      padding: 10,
                      usePointStyle: true,
                      pointStyle: 'rectRounded',
                    },
                  },
                  tooltip: tooltipStyle,
                },
              },
            })
          );
        }

        // 3. Loan-Type Distribution Horizontal Bar Chart
        const loanTypeCanvas = outlet.querySelector('#repLoanTypeChart');
        if (loanTypeCanvas && snapshot.trends.loanTypeDistribution.length > 0) {
          const ltItems = snapshot.trends.loanTypeDistribution;
          chartInstances.push(
            new ChartLib(loanTypeCanvas, {
              type: 'bar',
              data: {
                labels: ltItems.map((i) => i.loanType),
                datasets: [
                  {
                    label: 'Applications',
                    data: ltItems.map((i) => i.count),
                    backgroundColor: '#a84264',
                    borderRadius: 4,
                    maxBarThickness: 24,
                  },
                ],
              },
              options: {
                indexAxis: 'y',
                responsive: true,
                maintainAspectRatio: false,
                plugins: {
                  legend: { display: false },
                  tooltip: tooltipStyle,
                },
                scales: {
                  x: {
                    beginAtZero: true,
                    grid: { color: '#f1e7eb' },
                    border: { display: false },
                    ticks: { stepSize: 1, precision: 0, color: '#8a808c', font: CHART_FONT },
                  },
                  y: {
                    grid: { display: false },
                    border: { color: '#e9dce1' },
                    ticks: { color: '#6e6570', font: CHART_FONT },
                  },
                },
              },
            })
          );
        }

        // 4. Stage 2 Repayment-Risk Band Distribution Chart
        const riskBandCanvas = outlet.querySelector('#repRiskBandChart');
        if (riskBandCanvas && snapshot.riskAnalytics.stage2.evaluatedCount > 0) {
          const bands = snapshot.riskAnalytics.riskBands;
          chartInstances.push(
            new ChartLib(riskBandCanvas, {
              type: 'bar',
              data: {
                labels: bands.map((b) => b.label),
                datasets: [
                  {
                    label: 'Applications in Band',
                    data: bands.map((b) => b.count),
                    backgroundColor: bands.map((b) => (b.isFlaggedBand ? '#8b1b41' : '#c9889e')),
                    borderRadius: 4,
                    maxBarThickness: 42,
                  },
                ],
              },
              options: {
                responsive: true,
                maintainAspectRatio: false,
                plugins: {
                  legend: { display: false },
                  tooltip: {
                    ...tooltipStyle,
                    callbacks: {
                      label: (ctx) => ` ${ctx.parsed.y} applications (stored demo risk score)`,
                    },
                  },
                },
                scales: {
                  x: {
                    grid: { display: false },
                    border: { color: '#e9dce1' },
                    ticks: { color: '#6e6570', font: CHART_FONT },
                  },
                  y: {
                    beginAtZero: true,
                    grid: { color: '#f1e7eb' },
                    border: { display: false },
                    ticks: { stepSize: 1, precision: 0, color: '#8a808c', font: CHART_FONT },
                  },
                },
              },
            })
          );
        }
      };

      const renderReports = async () => {
        const mySeq = ++renderSeq;
        const auth = getState().auth;
        if (backendActive && getAvailableOfficers().every((o) => o.userId == null)) {
          await hydrateApplicationsFromBackend();
        }
        const snapshot = await getReportsSnapshot(filters, auth);
        let integrityReport = null;
        if (backendActive && snapshot?.authorized) {
          const intRes = await fetchIntegrityReportAsync({
            date_from: filters.dateFrom || '',
            date_to: filters.dateTo || '',
            category: integrityFilters.category || '',
            severity: integrityFilters.severity || '',
            status_filter: integrityFilters.status || '',
          });
          if (intRes.ok) {
            integrityReport = intRes.data;
          }
        }
        if (mySeq !== renderSeq) return;

        destroyAllCharts();

        const perms = snapshot.permissions;

        // Strict Access Denied UI for Applicant role
        if (!snapshot.authorized) {
          outlet.innerHTML = `
            <div class="ws-page-header">
              <div>
                <span class="ws-page-header__eyebrow">REPORTS &amp; ANALYTICS</span>
                <h1 class="ws-page-header__title">Portfolio &amp; Underwriting Reports</h1>
              </div>
              ${
                backendActive
                  ? `<div class="app-role-bar__right"><span class="ws-demo-pill">Server RBAC Enforced</span></div>`
                  : `
                    <div class="app-role-bar__right">
                      <label for="repRoleSwitch" class="app-filter-label" style="white-space: nowrap;">Demo Role Preview:</label>
                      <select id="repRoleSwitch" class="app-role-select" aria-label="Switch demonstration role preview">
                        ${REPORT_PREVIEW_ROLES.map(
                          (r) => `<option value="${r.id}" ${r.id === perms.role ? 'selected' : ''}>${r.label}</option>`
                        ).join('')}
                      </select>
                    </div>
                  `
              }
            </div>

            <section class="rep-denied-panel" role="alert">
              <span class="app-count-badge" style="align-self: flex-start;">${escapeHtml(perms.role)} • Access Restricted</span>
              <h2 style="font-size: 1.25rem; color: var(--color-text-main);">Employee Reporting Access Required</h2>
              <p style="font-size: 0.9rem; line-height: 1.55; color: var(--color-text-secondary);">
                ${escapeHtml(perms.notice)}
              </p>
              <p style="font-size: 0.8rem; color: var(--color-text-muted);">
                ${
                  backendActive
                    ? 'FastAPI server RBAC denies all <code>/api/v1/reports/*</code> endpoints for applicant tokens.'
                    : 'In production, FastAPI endpoints enforce server-side authentication and deny all <code>/api/v1/reports/*</code> requests for applicant tokens.'
                }
              </p>
            </section>
          `;

          outlet.querySelector('#repRoleSwitch')?.addEventListener('change', (e) => {
            const chosen = REPORT_PREVIEW_ROLES.find((r) => r.id === e.target.value);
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
            navigate('/workspace/reports');
          });
          return;
        }

        if (snapshot.error || !snapshot.portfolio) {
          outlet.innerHTML = `
            <div class="ws-page-header">
              <div>
                <span class="ws-page-header__eyebrow">REPORTS &amp; ANALYTICS</span>
                <h1 class="ws-page-header__title">Credit &amp; Operations Reports</h1>
              </div>
            </div>
            <section class="rep-denied-panel" role="alert">
              <span class="app-count-badge" style="align-self: flex-start;">Backend Unavailable</span>
              <h2 style="font-size: 1.2rem;">Could Not Load Authoritative MySQL Reports</h2>
              <p style="font-size: 0.9rem; color: var(--color-text-secondary);">${escapeHtml(snapshot.error || 'Report snapshot returned empty.')}</p>
            </section>
          `;
          return;
        }

        const { meta, portfolio, trends, riskAnalytics, operational } = snapshot;
        const academicEval = snapshot.academicEvaluation || ACADEMIC_EVALUATION_SUMMARY;
        const isEmpty = meta.filteredTotal === 0;
        const officerLocked = perms.scope === 'assigned_only';
        const effectiveOfficerValue = officerLocked ? perms.assignedOfficerName : filters.officer;
        const availableOfficers = getAvailableOfficers();

        outlet.innerHTML = `
          <div class="ws-page-header">
            <div>
              <span class="ws-page-header__eyebrow">REPORTS &amp; ANALYTICS</span>
              <div class="cluster">
                <h1 class="ws-page-header__title">Credit &amp; Operations Reports</h1>
                <span class="app-count-badge" id="repScopeCountBadge">
                  ${meta.filteredTotal} of ${meta.scopedTotal} Scoped ${backendActive ? 'MySQL' : 'Demo'} Records
                </span>
              </div>
              <p class="ws-page-header__desc">
                Portfolio throughput, risk signals, operational workload, and model benchmarks.
              </p>
            </div>

            <div class="cluster">
              ${
                !officerLocked
                  ? `
                    <button
                      type="button"
                      class="btn btn--outline btn--sm"
                      id="repExportOfficerCsvBtn"
                      ${isEmpty ? 'disabled' : ''}
                    >
                      ${renderIcon('download')}
                      <span>Export Officer CSV</span>
                    </button>
                  `
                  : ''
              }
              <button
                type="button"
                class="btn btn--primary btn--sm"
                id="repExportAppsCsvBtn"
                ${isEmpty ? 'disabled' : ''}
              >
                ${renderIcon('download')}
                <span>Export Filtered CSV (${meta.filteredTotal})</span>
              </button>
            </div>
          </div>

          <!-- 5. GLOBAL FILTERS -->
          <section class="ws-panel rep-filters-panel" aria-label="Global report filters">
            <div class="rep-filters">
              <div class="app-filter-field">
                <label for="repDateFrom" class="app-filter-label">Submitted From</label>
                <input type="date" id="repDateFrom" class="app-input" value="${escapeHtml(filters.dateFrom)}">
              </div>

              <div class="app-filter-field">
                <label for="repDateTo" class="app-filter-label">Submitted To</label>
                <input type="date" id="repDateTo" class="app-input" value="${escapeHtml(filters.dateTo)}">
              </div>

              <div class="app-filter-field">
                <label for="repStatusFilter" class="app-filter-label">Application Status</label>
                <select id="repStatusFilter" class="app-select">
                  <option value="all">All Statuses</option>
                  ${REPORT_STATUS_OPTIONS.map(
                    (st) => `<option value="${escapeHtml(st)}" ${filters.status === st ? 'selected' : ''}>${escapeHtml(st)}</option>`
                  ).join('')}
                </select>
              </div>

              <div class="app-filter-field">
                <label for="repLoanTypeFilter" class="app-filter-label">Loan Type</label>
                <select id="repLoanTypeFilter" class="app-select">
                  <option value="all">All Loan Types</option>
                  ${LOAN_TYPES.map(
                    (lt) => `<option value="${escapeHtml(lt)}" ${filters.loanType === lt ? 'selected' : ''}>${escapeHtml(lt)}</option>`
                  ).join('')}
                </select>
              </div>

              ${
                !officerLocked
                  ? `
                    <div class="app-filter-field">
                      <label for="repOfficerFilter" class="app-filter-label">Assigned Officer</label>
                      <select id="repOfficerFilter" class="app-select">
                        <option value="all">All Officers</option>
                        ${availableOfficers
                          .map((o) => {
                            const val = backendActive && o.userId ? String(o.userId) : o.fullName;
                            return `<option value="${escapeHtml(val)}" ${String(effectiveOfficerValue) === String(val) ? 'selected' : ''}>${escapeHtml(o.fullName)}</option>`;
                          })
                          .join('')}
                      </select>
                    </div>
                  `
                  : ''
              }

              <div class="app-filter-field">
                <button type="button" class="btn btn--outline btn--sm" id="repClearFiltersBtn" style="height: 38px;">
                  Clear Filters
                </button>
              </div>
            </div>

            <div class="rep-presets">
              <div class="rep-preset-group">
                <span style="font-weight: 600;">Quick Date Windows:</span>
                <button type="button" class="rep-preset-btn${filters.datePreset === 'all' ? ' is-active' : ''}" data-date-preset="all">All Dates</button>
                <button type="button" class="rep-preset-btn${filters.datePreset === '7d' ? ' is-active' : ''}" data-date-preset="7d">Last 7 Days (28 Nov–04 Dec)</button>
                <button type="button" class="rep-preset-btn${filters.datePreset === '14d' ? ' is-active' : ''}" data-date-preset="14d">Last 14 Days (21 Nov–04 Dec)</button>
              </div>
              <span id="repCsvMatchLabel">
                ${
                  isEmpty
                    ? '0 matching records — adjust filters to export CSV.'
                    : `CSV export ready: ${meta.filteredTotal} filtered record${meta.filteredTotal === 1 ? '' : 's'}.`
                }
              </span>
            </div>
          </section>

          <!-- 1. PORTFOLIO OVERVIEW -->
          <section class="rep-section" aria-labelledby="sec-rep-portfolio">
            <div class="rep-section__head">
              <h2 id="sec-rep-portfolio" class="rep-section__title">1. Portfolio Overview</h2>
              <span class="rep-section__desc">Calculated strictly from matching filtered records (${meta.filteredTotal}).</span>
            </div>

            <div class="rep-kpi-grid">
              <article class="rep-kpi-card rep-kpi-card--accent">
                <span class="ws-kpi-card__label">Total Applications</span>
                <div class="rep-kpi-card__value" id="kpiTotalApps">${portfolio.totalApplications}</div>
                <div class="rep-kpi-card__sub">
                  ${portfolio.pendingInProgressCount} active • ${portfolio.returnedAppsCount} returned app${portfolio.returnedAppsCount === 1 ? '' : 's'}
                </div>
              </article>

              <article class="rep-kpi-card">
                <span class="ws-kpi-card__label">Total Requested Amount</span>
                <div class="rep-kpi-card__value" id="kpiTotalAmount">${formatCurrency(portfolio.totalRequestedAmount)}</div>
                <div class="rep-kpi-card__sub">
                  Avg: ${portfolio.avgRequestedAmount !== null ? formatCurrency(portfolio.avgRequestedAmount) : '—'} per application
                </div>
              </article>

              <article class="rep-kpi-card">
                <span class="ws-kpi-card__label">Approved / Rejected</span>
                <div class="rep-kpi-card__value" id="kpiApprovedRejected">${portfolio.approvedCount} / ${portfolio.rejectedCount}</div>
                <div class="rep-kpi-card__sub">
                  ${portfolio.finalizedCount} finalized Manager decision${portfolio.finalizedCount === 1 ? '' : 's'}
                </div>
              </article>

              <article class="rep-kpi-card">
                <span class="ws-kpi-card__label">Approval / Rejection Rate</span>
                <div class="rep-kpi-card__value" id="kpiRates">
                  ${
                    portfolio.finalizedCount > 0
                      ? `${formatPct(portfolio.approvalRate)} / ${formatPct(portfolio.rejectionRate)}`
                      : '—'
                  }
                </div>
                <div class="rep-kpi-card__sub">
                  ${
                    portfolio.finalizedCount > 0
                      ? `Computed over ${portfolio.finalizedCount} finalized decision${portfolio.finalizedCount === 1 ? '' : 's'}`
                      : '0 finalized Manager decisions in filter'
                  }
                </div>
              </article>

              <article class="rep-kpi-card">
                <span class="ws-kpi-card__label">Avg. Processing Time</span>
                <div class="rep-kpi-card__value" id="kpiAvgProcTime">${formatProcessingDuration(portfolio.avgProcessingHours)}</div>
                <div class="rep-kpi-card__sub">
                  ${
                    portfolio.validTimestampSampleSize > 0
                      ? `From ${portfolio.validTimestampSampleSize} valid finalized timestamp${portfolio.validTimestampSampleSize === 1 ? '' : 's'}`
                      : 'N/A — requires valid finalized timestamps'
                  }
                </div>
              </article>
            </div>
          </section>

          <!-- 2. APPLICATION TRENDS -->
          <section class="rep-section" aria-labelledby="sec-rep-trends">
            <div class="rep-section__head">
              <h2 id="sec-rep-trends" class="rep-section__title">2. Application Trends &amp; Composition</h2>
              <span class="rep-section__desc">Observed intake cadence (Nov–Dec 2026 demo window), status mix, and loan types.</span>
            </div>

            <div class="rep-grid-2">
              <!-- Time Series / Monthly Volume -->
              <article class="ws-panel">
                <div class="ws-panel__header">
                  <div>
                    <h3 class="ws-panel__title">
                      ${filters.trendMode === 'monthly' ? 'Monthly Application Volume' : 'Applications Over Time (Submission Date)'}
                    </h3>
                    <p class="ws-panel__subtitle">
                      Actual filtered submission dates only (multi-month history expands with MySQL intake).
                    </p>
                  </div>
                  <div class="ws-segmented" role="group" aria-label="Trend granularity">
                    <button
                      type="button"
                      class="ws-segmented__btn${filters.trendMode === 'daily' ? ' is-active' : ''}"
                      data-trend-mode="daily"
                    >
                      By Date
                    </button>
                    <button
                      type="button"
                      class="ws-segmented__btn${filters.trendMode === 'monthly' ? ' is-active' : ''}"
                      data-trend-mode="monthly"
                    >
                      Monthly
                    </button>
                  </div>
                </div>
                ${
                  isEmpty
                    ? `<div class="rep-empty-chart"><strong>No applications match active filters.</strong><span>Adjust date or status filters to view submission trends.</span></div>`
                    : `<div class="rep-chart-wrap"><canvas id="repTrendChart" aria-label="Applications submission trend chart"></canvas></div>`
                }
                <div class="ws-panel__foot">
                  <span>${trends.monthlySeries.map((m) => `${m.label}: ${m.count}`).join(' • ') || 'No dated submissions'}</span>
                  <span>Interactive Demo Data</span>
                </div>
              </article>

              <!-- Status Distribution -->
              <article class="ws-panel">
                <div class="ws-panel__header">
                  <div>
                    <h3 class="ws-panel__title">Application Status Distribution</h3>
                    <p class="ws-panel__subtitle">
                      Live workflow &amp; decision breakdown across ${meta.filteredTotal} filtered record${meta.filteredTotal === 1 ? '' : 's'}.
                    </p>
                  </div>
                </div>
                ${
                  isEmpty
                    ? `<div class="rep-empty-chart"><strong>No applications match active filters.</strong><span>Status distribution is empty.</span></div>`
                    : `<div class="rep-chart-wrap"><canvas id="repStatusChart" aria-label="Application status distribution chart"></canvas></div>`
                }
                <div class="ws-panel__foot">
                  <span>Returned apps (unique): ${portfolio.returnedAppsCount}</span>
                  <span>Reflects Stage 2 &amp; Stage 3 updates</span>
                </div>
              </article>
            </div>

            <!-- Loan-Type Distribution Chart + Volume Table -->
            <div class="rep-grid-2">
              <article class="ws-panel">
                <div class="ws-panel__header">
                  <div>
                    <h3 class="ws-panel__title">Loan-Type Volume Chart</h3>
                    <p class="ws-panel__subtitle">Count of filtered applications by requested credit purpose.</p>
                  </div>
                </div>
                ${
                  isEmpty
                    ? `<div class="rep-empty-chart"><strong>No applications match active filters.</strong></div>`
                    : `<div class="rep-chart-wrap"><canvas id="repLoanTypeChart" aria-label="Loan type distribution bar chart"></canvas></div>`
                }
              </article>

              <article class="ws-panel">
                <div class="ws-panel__header">
                  <div>
                    <h3 class="ws-panel__title">Loan-Type Breakdown Table</h3>
                    <p class="ws-panel__subtitle">Application count, share, and requested dollar principal.</p>
                  </div>
                </div>
                <div class="ws-table-wrap">
                  <table class="rep-matrix-table" aria-label="Loan type distribution breakdown">
                    <thead>
                      <tr>
                        <th>Loan Type</th>
                        <th class="is-num">Count</th>
                        <th class="is-num">Share</th>
                        <th class="is-num">Requested Amount</th>
                      </tr>
                    </thead>
                    <tbody>
                      ${
                        trends.loanTypeDistribution.length === 0
                          ? `<tr><td colspan="4" style="text-align:center; color: var(--color-text-muted); padding: 1.5rem;">No matching records.</td></tr>`
                          : trends.loanTypeDistribution
                              .map(
                                (row) => `
                                <tr>
                                  <td style="font-weight: 600;">${escapeHtml(row.loanType)}</td>
                                  <td class="is-num">${row.count}</td>
                                  <td class="is-num">${formatPct(row.sharePercent)}</td>
                                  <td class="is-num"><strong>${formatCurrency(row.totalAmount)}</strong></td>
                                </tr>
                              `
                              )
                              .join('')
                      }
                    </tbody>
                  </table>
                </div>
              </article>
            </div>
          </section>

          <!-- 3. CREDIT RISK ANALYTICS -->
          <section class="rep-section" aria-labelledby="sec-rep-risk">
            <div class="rep-section__head">
              <h2 id="sec-rep-risk" class="rep-section__title">3. Credit Risk Analytics (Model Support vs. Manager Decisions)</h2>
              <span class="rep-section__desc">Unavailable predictions are excluded from prediction denominators.</span>
            </div>

            <div class="rep-risk-summary-row">
              <!-- Stage 1 Screening Summary -->
              <article class="rep-model-summary">
                <div class="rep-model-summary__head">
                  <span class="rep-model-summary__label">Stage 1 Eligibility Screening (Threshold 0.80)</span>
                  <span class="dr-model-box__source">Historical Acceptance Proxy</span>
                </div>
                <div class="rep-model-summary__nums">
                  <div class="rep-stat-mini">
                    <span class="rep-stat-mini__label">Accepted Proxy (≥ 0.80)</span>
                    <span class="rep-stat-mini__val">
                      ${riskAnalytics.stage1.acceptedProxyCount}
                      <span style="font-size:0.75rem; font-weight:500; color:var(--color-text-muted);">
                        (${formatPct(riskAnalytics.stage1.acceptedProxyRate)})
                      </span>
                    </span>
                  </div>
                  <div class="rep-stat-mini">
                    <span class="rep-stat-mini__label">Rejected Proxy (&lt; 0.80)</span>
                    <span class="rep-stat-mini__val">${riskAnalytics.stage1.rejectedProxyCount}</span>
                  </div>
                  <div class="rep-stat-mini">
                    <span class="rep-stat-mini__label">Mean Proxy Score</span>
                    <span class="rep-stat-mini__val">
                      ${riskAnalytics.stage1.meanProxyProb !== null ? formatPct(riskAnalytics.stage1.meanProxyProb * 100) : 'Unavailable'}
                    </span>
                  </div>
                </div>
                <div style="font-size: 0.74rem; color: var(--color-text-secondary);">
                  Evaluated denominator: <strong>${riskAnalytics.stage1.evaluatedCount}</strong> record${riskAnalytics.stage1.evaluatedCount === 1 ? '' : 's'}${riskAnalytics.stage1.unavailableCount > 0 ? ` • ${riskAnalytics.stage1.unavailableCount} excluded (unavailable score)` : ''}. Historical proxy only — not verified eligibility.
                </div>
              </article>

              <!-- Stage 2 Repayment-Risk Summary -->
              <article class="rep-model-summary">
                <div class="rep-model-summary__head">
                  <span class="rep-model-summary__label">Stage 2 Repayment-Risk Signal (Threshold 0.30)</span>
                  <span class="dr-model-box__source">Risk Watch Model — Not Default Rate</span>
                </div>
                <div class="rep-model-summary__nums">
                  <div class="rep-stat-mini">
                    <span class="rep-stat-mini__label">Watch Flagged (≥ 0.30)</span>
                    <span class="rep-stat-mini__val" style="color: var(--color-primary);">
                      ${riskAnalytics.stage2.flaggedCount}
                      <span style="font-size:0.75rem; font-weight:500; color:var(--color-text-muted);">
                        (${formatPct(riskAnalytics.stage2.flaggedShareRate)})
                      </span>
                    </span>
                  </div>
                  <div class="rep-stat-mini">
                    <span class="rep-stat-mini__label">Below Watch (&lt; 0.30)</span>
                    <span class="rep-stat-mini__val">${riskAnalytics.stage2.belowWatchCount}</span>
                  </div>
                  <div class="rep-stat-mini">
                    <span class="rep-stat-mini__label">Mean Risk Probability</span>
                    <span class="rep-stat-mini__val">
                      ${riskAnalytics.stage2.meanRiskScore !== null ? formatPct(riskAnalytics.stage2.meanRiskScore * 100) : 'Unavailable'}
                    </span>
                  </div>
                </div>
                <div style="font-size: 0.74rem; color: var(--color-text-secondary);">
                  Evaluated denominator: <strong>${riskAnalytics.stage2.evaluatedCount}</strong> record${riskAnalytics.stage2.evaluatedCount === 1 ? '' : 's'}${riskAnalytics.stage2.unavailableCount > 0 ? ` • ${riskAnalytics.stage2.unavailableCount} excluded (unavailable score)` : ''}. Reflects % crossing 0.30 risk-watch flag — never observed default rate or model recall.
                </div>
              </article>
            </div>

            <div class="rep-grid-2">
              <!-- Risk-Band Distribution Chart -->
              <article class="ws-panel">
                <div class="ws-panel__header">
                  <div>
                    <h3 class="ws-panel__title">Stage 2 Repayment-Risk Band Distribution</h3>
                    <p class="ws-panel__subtitle">
                      Distribution across probability bands (bars ≥ 30% highlighted in #8b1b41 burgundy).
                    </p>
                  </div>
                </div>
                ${
                  riskAnalytics.stage2.evaluatedCount === 0
                    ? `<div class="rep-empty-chart"><strong>No evaluated Stage 2 risk scores in current filter.</strong></div>`
                    : `<div class="rep-chart-wrap"><canvas id="repRiskBandChart" aria-label="Stage 2 repayment risk bands bar chart"></canvas></div>`
                }
                <div class="ws-panel__foot">
                  <span>Excludes records missing Stage 2 predictions</span>
                  <span>Watch Threshold: 0.30</span>
                </div>
              </article>

              <!-- Model Signal vs Actual Manager Decision Comparison -->
              <article class="ws-panel">
                <div class="ws-panel__header">
                  <div>
                    <h3 class="ws-panel__title">Model Signal vs. Latest Manager Decision</h3>
                    <p class="ws-panel__subtitle">
                      Compares Stage 2 watch signals against the latest valid Manager decision per application.
                    </p>
                  </div>
                </div>
                <div class="ws-table-wrap">
                  <table class="rep-matrix-table" aria-label="Model prediction signal versus Manager decision matrix">
                    <thead>
                      <tr>
                        <th>Stage 2 Model Watch Signal</th>
                        <th class="is-num">Total</th>
                        <th class="is-num">Approved</th>
                        <th class="is-num">Rejected</th>
                        <th class="is-num">Returned</th>
                        <th class="is-num">No Decision</th>
                      </tr>
                    </thead>
                    <tbody>
                      ${
                        isEmpty
                          ? `<tr><td colspan="6" style="text-align:center; color: var(--color-text-muted); padding: 1.5rem;">No matching records.</td></tr>`
                          : riskAnalytics.decisionComparisonMatrix
                              .map(
                                (row) => `
                                <tr>
                                  <td style="font-weight: 600;">${escapeHtml(row.label)}</td>
                                  <td class="is-num">${row.total}</td>
                                  <td class="is-num">${row.approved}</td>
                                  <td class="is-num">${row.rejected}</td>
                                  <td class="is-num">${row.returned}</td>
                                  <td class="is-num">${row.awaitingDecision}</td>
                                </tr>
                              `
                              )
                              .join('')
                      }
                    </tbody>
                  </table>
                </div>
                <div class="ws-panel__foot">
                  <span>Uses latest valid Manager decision per application</span>
                  <span>Model signals ≠ Decisions</span>
                </div>
              </article>
            </div>
          </section>

          <!-- 4. OPERATIONAL PERFORMANCE -->
          <section class="rep-section" aria-labelledby="sec-rep-ops">
            <div class="rep-section__head">
              <h2 id="sec-rep-ops" class="rep-section__title">4. Operational Performance &amp; Officer Workload</h2>
              <span class="rep-section__desc">Derived exclusively from current assignment, verification, and recorded decision data.</span>
            </div>

            <div class="rep-ops-strip">
              <div class="rep-ops-cell">
                <span class="rep-ops-cell__label">Pending Verification Cases</span>
                <span class="rep-ops-cell__val">${operational.pendingVerificationCases}</span>
                <span class="rep-ops-cell__meta">${operational.missingRequiredDocsCases} with missing required doc(s)</span>
              </div>
              <div class="rep-ops-cell">
                <span class="rep-ops-cell__label">Decision Review Queue</span>
                <span class="rep-ops-cell__val">${operational.readyForDecisionCount}</span>
                <span class="rep-ops-cell__meta">${operational.escalatedForManagerCount} escalated for Manager review</span>
              </div>
              <div class="rep-ops-cell">
                <span class="rep-ops-cell__label">Avg. Document Verification</span>
                <span class="rep-ops-cell__val">${formatPct(operational.avgDocCompletionPercent)}</span>
                <span class="rep-ops-cell__meta">Across ${meta.filteredTotal} filtered application${meta.filteredTotal === 1 ? '' : 's'}</span>
              </div>
              <div class="rep-ops-cell">
                <span class="rep-ops-cell__label">Unassigned Applications</span>
                <span class="rep-ops-cell__val">${operational.unassignedCount}</span>
                <span class="rep-ops-cell__meta">Awaiting Manager officer assignment</span>
              </div>
            </div>

            <article class="ws-panel">
              <div class="ws-panel__header">
                <div>
                  <h3 class="ws-panel__title">Loan Officer Workload &amp; Processing Progress</h3>
                  <p class="ws-panel__subtitle">
                    Measurable pipeline metrics only — no invented SLA percentages or synthetic productivity scores.
                  </p>
                </div>
              </div>

              <div class="ws-table-wrap">
                <table class="rep-matrix-table" aria-label="Loan Officer operational workload table">
                  <thead>
                    <tr>
                      <th>Assigned Officer</th>
                      <th class="is-num">Assigned</th>
                      <th class="is-num">Requested Volume</th>
                      <th class="is-num">Pending Verif. / Missing</th>
                      <th class="is-num">In Decision Queue</th>
                      <th class="is-num">Approved / Rejected</th>
                      <th class="is-num">Rec. Notes</th>
                      <th class="is-num">Avg. Doc Completion</th>
                    </tr>
                  </thead>
                  <tbody>
                    ${
                      operational.officerPerformance.length === 0
                        ? `<tr><td colspan="8" style="text-align:center; color: var(--color-text-muted); padding: 1.5rem;">No officer workload records match the current filters.</td></tr>`
                        : operational.officerPerformance
                            .map(
                              (row) => `
                              <tr>
                                <td style="font-weight: 600;">${escapeHtml(row.officer)}</td>
                                <td class="is-num">${row.assignedCount}</td>
                                <td class="is-num">${formatCurrency(row.requestedVolume)}</td>
                                <td class="is-num">${row.pendingVerificationCount}</td>
                                <td class="is-num">${row.readyOrEscalatedCount}</td>
                                <td class="is-num">${row.approvedCount} / ${row.rejectedCount}</td>
                                <td class="is-num">${row.recommendationNotesCount}</td>
                                <td class="is-num"><strong>${formatPct(row.avgDocCompletionPercent)}</strong></td>
                              </tr>
                            `
                            )
                            .join('')
                    }
                  </tbody>
                </table>
              </div>
            </article>
          </section>

          <!-- 5. VALIDATED MODEL EVALUATION & ACADEMIC GOVERNANCE -->
          <section class="rep-section" aria-labelledby="sec-rep-eval">
            <div class="rep-section__head">
              <h2 id="sec-rep-eval" class="rep-section__title">5. Validated Model Evaluation &amp; Governance</h2>
              <span class="rep-section__desc">${escapeHtml(academicEval.sourceScope)} — separate from live portfolio metrics.</span>
            </div>

            <div class="rep-grid-2">
              ${academicEval.tasks
                .map(
                  (t) => `
                <article class="ws-panel">
                  <div class="ws-panel__header">
                    <div>
                      <h3 class="ws-panel__title">${escapeHtml(t.stage)} — ${escapeHtml(t.taskName)}</h3>
                      <p class="ws-panel__subtitle">${escapeHtml(t.algorithm)} • Threshold ${t.threshold.toFixed(2)}</p>
                    </div>
                  </div>
                  <div class="ws-table-wrap">
                    <table class="rep-matrix-table">
                      <thead>
                        <tr>
                          <th>Metric</th>
                          <th class="is-num">Value</th>
                          <th>Confusion Matrix (TN / FP / FN / TP)</th>
                        </tr>
                      </thead>
                      <tbody>
                        <tr>
                          <td>ROC-AUC / PR-AUC</td>
                          <td class="is-num"><strong>${t.rocAuc.toFixed(4)} / ${t.prAuc.toFixed(4)}</strong></td>
                          <td>TN ${t.confusion.tn.toLocaleString('en-US')} • FP ${t.confusion.fp.toLocaleString('en-US')}</td>
                        </tr>
                        <tr>
                          <td>Accuracy / F1 (+)</td>
                          <td class="is-num">${(t.accuracy * 100).toFixed(2)}% / ${t.f1Pos.toFixed(4)}</td>
                          <td>FN ${t.confusion.fn.toLocaleString('en-US')} • TP ${t.confusion.tp.toLocaleString('en-US')}</td>
                        </tr>
                        ${
                          t.selectedCost
                            ? `
                              <tr>
                                <td>Error Cost (₹7k FP / ₹1k FN)</td>
                                <td class="is-num"><strong>₹${t.selectedCost.totalCostInr.toLocaleString('en-US')}</strong></td>
                                <td>₹${t.selectedCost.costPerRecordInr.toFixed(2)}/rec (vs ₹${t.baselineRef.costInr.toLocaleString('en-US')} @ 0.50)</td>
                              </tr>
                            `
                            : ''
                        }
                      </tbody>
                    </table>
                  </div>
                  <div style="margin-top: 0.75rem;">
                    <div style="font-size: 0.74rem; font-weight: 600; color: var(--color-text-secondary); margin-bottom: 0.35rem;">
                      Top Feature Importance
                    </div>
                    <div class="aud-status-chip-row">
                      ${t.featureImportance
                        .slice(0, 6)
                        .map(
                          (fi) => `<span class="app-count-badge">${escapeHtml(fi.feature)}: ${fi.metric === 'Split count' ? fi.value : Number(fi.value).toFixed(4)}</span>`
                        )
                        .join('')}
                    </div>
                  </div>
                  <div class="ws-panel__foot">
                    <span>${escapeHtml(t.evalSplit)}</span>
                  </div>
                </article>
              `
                )
                .join('')}
            </div>

            <article class="ws-panel">
              <div class="ws-panel__header">
                <div>
                  <h3 class="ws-panel__title">Subgroup Fairness &amp; Error Disparity Audit</h3>
                  <p class="ws-panel__subtitle">${escapeHtml(academicEval.fairnessEvaluation.source)}</p>
                </div>
              </div>
              <div class="ws-table-wrap">
                <table class="rep-matrix-table" aria-label="Subgroup fairness evaluation">
                  <thead>
                    <tr>
                      <th>Attribute</th>
                      <th>Subgroup</th>
                      <th class="is-num">Test N</th>
                      <th class="is-num">False Positive Rate (FPR)</th>
                      <th class="is-num">False Negative Rate (FNR)</th>
                    </tr>
                  </thead>
                  <tbody>
                    ${academicEval.fairnessEvaluation.subgroups
                      .map(
                        (sg) => `
                        <tr>
                          <td>${escapeHtml(sg.attribute)}</td>
                          <td style="font-weight: 600;">${escapeHtml(sg.group)}</td>
                          <td class="is-num">${sg.n.toLocaleString('en-US')}</td>
                          <td class="is-num">${sg.fpr.toFixed(3)}</td>
                          <td class="is-num">${sg.fnr.toFixed(3)}</td>
                        </tr>
                      `
                      )
                      .join('')}
                  </tbody>
                </table>
              </div>
              <div class="ws-panel__foot">
                <span>${escapeHtml(academicEval.fairnessEvaluation.note)}</span>
              </div>
            </article>
          </section>

          <!-- 6. APPLICATION INTEGRITY & ANOMALY ANALYTICS -->
          ${
            backendActive && integrityReport
              ? `
                <section class="rep-section" aria-labelledby="sec-rep-integrity" id="secRepIntegrity">
                  <div class="rep-section__head">
                    <div>
                      <h2 id="sec-rep-integrity" class="rep-section__title">6. Application Integrity &amp; Anomaly Analytics</h2>
                      <span class="rep-section__desc">Deterministic MySQL 8 integrity scans, duplicate signals, and human resolution metrics.</span>
                    </div>
                    <button
                      type="button"
                      class="btn btn--outline btn--sm"
                      id="repExportIntegrityCsvBtn"
                      ${integrityReport.findings.length === 0 ? 'disabled' : ''}
                    >
                      ${renderIcon('download')}
                      <span>Export Integrity CSV (${integrityReport.findings.length})</span>
                    </button>
                  </div>

                  <div class="rep-ops-strip">
                    <div class="rep-ops-cell">
                      <span class="rep-ops-cell__label">Total Integrity Scans</span>
                      <span class="rep-ops-cell__val" id="intKpiTotalChecks">${integrityReport.summary.totalChecks}</span>
                      <span class="rep-ops-cell__meta">Persisted in MySQL 8</span>
                    </div>
                    <div class="rep-ops-cell">
                      <span class="rep-ops-cell__label">Open Findings</span>
                      <span class="rep-ops-cell__val" id="intKpiOpenFindings">${integrityReport.summary.openFindings}</span>
                      <span class="rep-ops-cell__meta">${integrityReport.summary.applicationsAwaitingReview} app${integrityReport.summary.applicationsAwaitingReview === 1 ? '' : 's'} awaiting review</span>
                    </div>
                    <div class="rep-ops-cell">
                      <span class="rep-ops-cell__label">Resolved / False Positive</span>
                      <span class="rep-ops-cell__val" id="intKpiResolved">${integrityReport.summary.resolvedFindings} / ${integrityReport.summary.falsePositives}</span>
                      <span class="rep-ops-cell__meta">Human-documented outcomes</span>
                    </div>
                    <div class="rep-ops-cell">
                      <span class="rep-ops-cell__label">Severity Mix (H / M / L / I)</span>
                      <span class="rep-ops-cell__val">${integrityReport.bySeverity.High || 0} / ${integrityReport.bySeverity.Medium || 0} / ${integrityReport.bySeverity.Low || 0} / ${integrityReport.bySeverity.Informational || 0}</span>
                      <span class="rep-ops-cell__meta">Filtered finding count: ${integrityReport.findings.length}</span>
                    </div>
                  </div>

                  <article class="ws-panel">
                    <div class="ws-panel__header" style="flex-wrap: wrap; gap: 0.75rem;">
                      <div>
                        <h3 class="ws-panel__title">Integrity Findings Ledger</h3>
                        <p class="ws-panel__subtitle">Filter by category, severity, or review status. Click any Application ID to inspect full evidence.</p>
                      </div>
                      <div class="cluster" style="gap: 0.5rem; flex-wrap: wrap;">
                        <select id="repIntCategoryFilter" class="app-select" aria-label="Filter integrity findings by category" style="min-width: 170px;">
                          <option value="">All Categories</option>
                          ${[
                            'Duplicate Application',
                            'Duplicate Document',
                            'Financial Consistency',
                            'Employment & Identity Consistency',
                            'Unusual Application Pattern',
                          ]
                            .map(
                              (c) =>
                                `<option value="${escapeHtml(c)}" ${integrityFilters.category === c ? 'selected' : ''}>${escapeHtml(c)}</option>`
                            )
                            .join('')}
                        </select>
                        <select id="repIntSeverityFilter" class="app-select" aria-label="Filter integrity findings by severity" style="min-width: 130px;">
                          <option value="">All Severities</option>
                          ${['High', 'Medium', 'Low', 'Informational']
                            .map(
                              (s) =>
                                `<option value="${escapeHtml(s)}" ${integrityFilters.severity === s ? 'selected' : ''}>${escapeHtml(s)}</option>`
                            )
                            .join('')}
                        </select>
                        <select id="repIntStatusFilter" class="app-select" aria-label="Filter integrity findings by status" style="min-width: 145px;">
                          <option value="">All Statuses</option>
                          ${['Open', 'Under Review', 'Resolved', 'False Positive', 'Unable to Verify']
                            .map(
                              (st) =>
                                `<option value="${escapeHtml(st)}" ${integrityFilters.status === st ? 'selected' : ''}>${escapeHtml(st)}</option>`
                            )
                            .join('')}
                        </select>
                      </div>
                    </div>

                    <div class="ws-table-wrap">
                      <table class="rep-matrix-table" aria-label="Application integrity findings table">
                        <thead>
                          <tr>
                            <th>Code</th>
                            <th>Application</th>
                            <th>Category</th>
                            <th>Classification</th>
                            <th>Severity</th>
                            <th>Status</th>
                            <th>Finding Summary</th>
                          </tr>
                        </thead>
                        <tbody>
                          ${
                            integrityReport.findings.length === 0
                              ? `<tr><td colspan="7" style="text-align:center; color: var(--color-text-muted); padding: 1.25rem;">No integrity findings match the selected filters.</td></tr>`
                              : integrityReport.findings
                                  .slice(0, 50)
                                  .map(
                                    (f) => `
                                    <tr>
                                      <td style="font-family: monospace; font-size: 0.78rem;">${escapeHtml(f.findingCode)}</td>
                                      <td>
                                        <a href="#/workspace/applications/${encodeURIComponent(f.applicationId)}" class="app-link" style="font-weight: 600;">
                                          ${escapeHtml(f.applicationId)}
                                        </a>
                                        <div style="font-size: 0.72rem; color: var(--color-text-muted);">${escapeHtml(f.applicantName || '')}</div>
                                      </td>
                                      <td>${escapeHtml(f.category)}</td>
                                      <td>${escapeHtml(f.classification)}</td>
                                      <td><span class="int-pill int-pill--sev-${escapeHtml(String(f.severity || '').toLowerCase())}">${escapeHtml(f.severity)}</span></td>
                                      <td><span class="int-pill int-pill--status-${escapeHtml(String(f.status || '').toLowerCase().replace(/\s+/g, '-'))}">${escapeHtml(f.status)}</span></td>
                                      <td>${escapeHtml(f.title)}</td>
                                    </tr>
                                  `
                                  )
                                  .join('')
                          }
                        </tbody>
                      </table>
                    </div>
                  </article>
                </section>
              `
              : ''
          }
        `;

        buildCharts(snapshot);

        // Bind events cleanly (re-rendered each cycle)
        const roleSwitch = outlet.querySelector('#repRoleSwitch');
        roleSwitch?.addEventListener('change', () => {
          const chosen = REPORT_PREVIEW_ROLES.find((r) => r.id === roleSwitch.value);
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
          navigate('/workspace/reports');
        });

        const dateFromEl = outlet.querySelector('#repDateFrom');
        const dateToEl = outlet.querySelector('#repDateTo');
        const statusEl = outlet.querySelector('#repStatusFilter');
        const loanTypeEl = outlet.querySelector('#repLoanTypeFilter');
        const officerEl = outlet.querySelector('#repOfficerFilter');

        dateFromEl?.addEventListener('change', () => {
          filters.dateFrom = dateFromEl.value;
          filters.datePreset = filters.dateFrom || filters.dateTo ? 'custom' : 'all';
          renderReports();
        });
        dateToEl?.addEventListener('change', () => {
          filters.dateTo = dateToEl.value;
          filters.datePreset = filters.dateFrom || filters.dateTo ? 'custom' : 'all';
          renderReports();
        });
        statusEl?.addEventListener('change', () => {
          filters.status = statusEl.value;
          renderReports();
        });
        loanTypeEl?.addEventListener('change', () => {
          filters.loanType = loanTypeEl.value;
          renderReports();
        });
        officerEl?.addEventListener('change', () => {
          if (!officerLocked) {
            filters.officer = officerEl.value;
            renderReports();
          }
        });

        outlet.querySelectorAll('[data-date-preset]').forEach((btn) => {
          btn.addEventListener('click', () => {
            const preset = btn.getAttribute('data-date-preset');
            filters.datePreset = preset;
            if (preset === '7d') {
              filters.dateFrom = '2026-11-28';
              filters.dateTo = '2026-12-04';
            } else if (preset === '14d') {
              filters.dateFrom = '2026-11-21';
              filters.dateTo = '2026-12-04';
            } else {
              filters.dateFrom = '';
              filters.dateTo = '';
            }
            renderReports();
          });
        });

        outlet.querySelector('#repClearFiltersBtn')?.addEventListener('click', () => {
          filters.datePreset = 'all';
          filters.dateFrom = '';
          filters.dateTo = '';
          filters.status = 'all';
          filters.loanType = 'all';
          filters.officer = 'all';
          renderReports();
        });

        outlet.querySelectorAll('[data-trend-mode]').forEach((btn) => {
          btn.addEventListener('click', () => {
            filters.trendMode = btn.getAttribute('data-trend-mode') || 'daily';
            renderReports();
          });
        });

        outlet.querySelector('#repExportAppsCsvBtn')?.addEventListener('click', async () => {
          if (meta.filteredTotal === 0) return;
          if (backendActive) {
            await exportBackendReportsCsv('applications', filters);
            return;
          }
          const csv = generateFilteredApplicationsCsv(snapshot);
          const stamp = new Date().toISOString().slice(0, 10);
          triggerCsvDownload(csv, `meridian_reports_applications_${stamp}.csv`);
        });

        outlet.querySelector('#repExportOfficerCsvBtn')?.addEventListener('click', async () => {
          if (meta.filteredTotal === 0) return;
          if (backendActive) {
            await exportBackendReportsCsv('officers', filters);
            return;
          }
          const csv = generateOfficerPerformanceCsv(snapshot);
          const stamp = new Date().toISOString().slice(0, 10);
          triggerCsvDownload(csv, `meridian_reports_officers_${stamp}.csv`);
        });

        outlet.querySelector('#repIntCategoryFilter')?.addEventListener('change', (e) => {
          integrityFilters.category = e.target.value;
          renderReports();
        });
        outlet.querySelector('#repIntSeverityFilter')?.addEventListener('change', (e) => {
          integrityFilters.severity = e.target.value;
          renderReports();
        });
        outlet.querySelector('#repIntStatusFilter')?.addEventListener('change', (e) => {
          integrityFilters.status = e.target.value;
          renderReports();
        });
        outlet.querySelector('#repExportIntegrityCsvBtn')?.addEventListener('click', async () => {
          if (!backendActive || !integrityReport || integrityReport.findings.length === 0) return;
          await exportIntegrityReportCsvAsync({
            date_from: filters.dateFrom || '',
            date_to: filters.dateTo || '',
            category: integrityFilters.category || '',
            severity: integrityFilters.severity || '',
            status_filter: integrityFilters.status || '',
          });
        });
      };

      renderReports();

      cleanups.push(() => {
        renderSeq += 1;
        destroyAllCharts();
      });

      return () => cleanups.forEach((fn) => fn());
    }
  );
}
