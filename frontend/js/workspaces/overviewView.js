/**
 * Meridian Credit — Employee Overview Dashboard (#/workspace/overview)
 *
 * Includes:
 *  - Portfolio summary KPI cards (4 in a single row)
 *  - Repayment Risk Overview chart (Bar chart with Risk Bands / Weekly Intake toggle)
 *  - Application Status Distribution chart (Donut chart)
 *  - Recent Applications operational table (live search, status filter, inspect modal)
 *  - Pending Review Queue & Quick Actions (queue jump, demo CSV export, section links)
 */

import { navigate } from '../core/router.js';
import { isBackendModeActive } from '../core/config.js';
import { apiRequest } from '../core/api.js';
import { getState } from '../core/store.js';
import { getCanonicalRoleKey } from '../services/authService.js';
import { renderIcon } from '../components/brand.js';
import {
  DEMO_PORTFOLIO_KPIS,
  DEMO_REPAYMENT_RISK_SERIES,
  DEMO_STATUS_DISTRIBUTION,
  DEMO_RECENT_APPLICATIONS,
  DEMO_PENDING_QUEUE,
} from '../data/workspaceDemoData.js';
import {
  getAllApplications,
  hydrateApplicationsFromBackend,
} from '../services/applicationsStore.js';
import { exportBackendReportsCsv } from '../services/reportsService.js';
import { mountWorkspaceShell } from './workspaceShell.js';

const CHART_FONT = {
  family: "'Inter', 'Segoe UI', Arial, sans-serif",
  size: 12,
};

function formatCurrency(amount) {
  return `$${Number(amount).toLocaleString('en-US')}`;
}

function getStatusPillClass(status) {
  if (status === 'Approved') return 'ws-status-pill--approved';
  if (status === 'Under Review' || status === 'Ready for Decision Review' || status === 'Under Officer Review') {
    return 'ws-status-pill--review';
  }
  if (status === 'Declined' || status === 'Rejected') return 'ws-status-pill--declined';
  return 'ws-status-pill--pending';
}

function initDashboardCharts(container, chartData = {}) {
  const ChartLib = window.Chart;
  const instances = [];
  const cleanups = [];

  const riskCanvas = container.querySelector('#wsRiskChart');
  const statusCanvas = container.querySelector('#wsStatusChart');

  if (!ChartLib) return () => {};

  const riskSeries = chartData.riskSeries || DEMO_REPAYMENT_RISK_SERIES;
  const statusDist = chartData.statusDist || DEMO_STATUS_DISTRIBUTION;
  const suffix = chartData.isLive
    ? (chartData.isSnapshot ? 'illustrative snapshot' : 'assigned live')
    : 'demo';

  const tooltipStyle = {
    backgroundColor: '#29222a',
    titleColor: '#ffffff',
    bodyColor: '#f3e9ed',
    padding: 10,
    cornerRadius: 6,
    titleFont: { ...CHART_FONT, weight: '600' },
    bodyFont: CHART_FONT,
  };

  // 1. Weekly Application Intake Bar Chart
  if (riskCanvas) {
    const intake = riskSeries.weeklyIntake;

    const riskChart = new ChartLib(riskCanvas, {
      type: 'bar',
      data: {
        labels: intake.labels,
        datasets: [
          {
            label: 'Applications',
            data: intake.values,
            backgroundColor: '#8b1b41',
            borderRadius: 4,
            maxBarThickness: 40,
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
              label: (ctx) => ` ${ctx.parsed.y} applications (${suffix})`,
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
            ticks: { color: '#8a808c', font: CHART_FONT, precision: 0 },
          },
        },
      },
    });
    instances.push(riskChart);
  }

  // 2. Application Status Distribution Donut Chart
  if (statusCanvas) {
    const statusChart = new ChartLib(statusCanvas, {
      type: 'doughnut',
      data: {
        labels: statusDist.labels,
        datasets: [
          {
            data: statusDist.values,
            backgroundColor: ['#2e7d5b', '#d48b28', '#8b1b41', '#6e6570', '#d8c5cd'],
            borderColor: '#ffffff',
            borderWidth: 2,
            hoverOffset: 5,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        cutout: '62%',
        plugins: {
          legend: {
            position: 'bottom',
            labels: {
              color: '#6e6570',
              font: { ...CHART_FONT, size: 11 },
              padding: 12,
              usePointStyle: true,
              pointStyle: 'rectRounded',
            },
          },
          tooltip: {
            ...tooltipStyle,
            callbacks: {
              label: (ctx) => ` ${ctx.label}: ${ctx.parsed} (${suffix})`,
            },
          },
        },
      },
    });
    instances.push(statusChart);
  }

  return () => {
    cleanups.forEach((fn) => fn());
    instances.forEach((chart) => {
      try {
        chart.destroy();
      } catch {
        // Ignore teardown issues
      }
    });
  };
}

function exportDemoCsv(rows) {
  const headers = [
    'Application ID',
    'Applicant',
    'State',
    'Purpose',
    'Loan Amount USD',
    'DTI',
    'Stage 1 Proxy Prob',
    'Stage 2 Default Risk',
    'Status',
    'Submitted',
  ];
  const lines = [
    headers.join(','),
    ...rows.map((r) =>
      [
        r.id,
        `"${r.applicant}"`,
        r.state,
        `"${r.purpose}"`,
        r.amount,
        r.dti,
        r.stage1Prob,
        r.stage2Risk,
        `"${r.status}"`,
        `"${r.submitted}"`,
      ].join(',')
    ),
  ];

  const blob = new Blob([lines.join('\n')], { type: 'text/csv;charset=utf-8;' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = 'meridian_credit_demo_overview.csv';
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}

function buildOverviewViewModel(snapshotRes, liveApps, backendActive, loadError = null, roleKey = 'manager') {
  if (!backendActive) {
    return {
      isLive: false,
      kpis: DEMO_PORTFOLIO_KPIS,
      riskSeries: DEMO_REPAYMENT_RISK_SERIES,
      statusDist: DEMO_STATUS_DISTRIBUTION,
      recentRows: DEMO_RECENT_APPLICATIONS,
      pendingQueue: DEMO_PENDING_QUEUE,
      pendingOpenLabel: '26 Open',
      snapshotNotice: 'Sample dataset active. Model scores are decision support only.',
      statusFootLabel: '148 sample applications',
    };
  }

  const isOfficer = roleKey === 'loan_officer';
  const snapPresent = !isOfficer && Boolean(snapshotRes?.present && snapshotRes?.payload);
  const payload = snapPresent ? snapshotRes.payload : {};

  const kpis = snapPresent && Array.isArray(payload.kpis)
    ? payload.kpis
    : isOfficer
      ? [
          {
            label: 'Assigned Applications',
            value: String(liveApps.length),
            tag: 'My Queue',
            meta: 'Active applications assigned to you',
          },
          {
            label: 'In Review / Verification',
            value: String(liveApps.filter((a) => ['Submitted', 'Under Review', 'Verification Pending'].includes(a.status)).length),
            tag: 'Active',
            meta: 'Pending profile or document verification',
          },
          {
            label: 'Ready for Decision Review',
            value: String(liveApps.filter((a) => a.status === 'Ready for Decision Review').length),
            tag: 'Submitted',
            meta: 'Prepared for Manager underwriting',
          },
          {
            label: 'Assigned Volume',
            value: formatCurrency(liveApps.reduce((s, a) => s + Number(a.requestedAmount || 0), 0)),
            tag: 'Total',
            meta: 'Requested principal in assigned scope',
          },
        ]
      : [
          { label: 'Active Applications (Live)', value: String(liveApps.length), tag: 'MySQL', meta: 'Overview snapshot not seeded' },
          { label: 'Pending Review', value: String(liveApps.filter((a) => ['Submitted', 'Under Review', 'Ready for Decision Review', 'Escalated for Manager Review'].includes(a.status)).length), tag: 'Queue', meta: 'Interactive MySQL applications' },
          { label: 'Stage 2 Risk Flag Rate', value: 'N/A', tag: '>= 0.30', meta: 'Illustrative snapshot missing' },
          { label: 'Requested Volume', value: formatCurrency(liveApps.reduce((s, a) => s + Number(a.requestedAmount || 0), 0)), tag: 'Live', meta: 'Sum of active MySQL records' },
        ];

  const computeLiveRiskBands = (apps) => {
    const counts = [0, 0, 0, 0, 0];
    let scored = 0;
    for (const app of apps || []) {
      const prob = app.financial?.stage2DefaultProb ?? app.stage2Prediction?.probability;
      if (prob == null || Number.isNaN(Number(prob))) continue;
      const p = Number(prob);
      scored += 1;
      if (p < 0.1) counts[0] += 1;
      else if (p < 0.2) counts[1] += 1;
      else if (p < 0.3) counts[2] += 1;
      else if (p < 0.45) counts[3] += 1;
      else counts[4] += 1;
    }
    return { counts, scored };
  };

  const computeLiveIntake = (apps) => {
    const byDate = new Map();
    for (const app of apps || []) {
      const iso = String(app.submittedAt || app.submissionDate || app.createdAt || '').slice(0, 10);
      if (!iso) continue;
      byDate.set(iso, (byDate.get(iso) || 0) + 1);
    }
    const sorted = Array.from(byDate.entries()).sort((a, b) => a[0].localeCompare(b[0])).slice(-7);
    if (sorted.length === 0) {
      return { labels: ['No intake'], values: [0] };
    }
    return {
      labels: sorted.map(([iso]) => {
        const d = new Date(`${iso}T00:00:00`);
        return Number.isNaN(d.getTime())
          ? iso
          : d.toLocaleDateString('en-GB', { day: '2-digit', month: 'short' });
      }),
      values: sorted.map(([, cnt]) => cnt),
    };
  };

  const computeLiveStatusDist = (apps) => {
    const counts = new Map();
    for (const app of apps || []) {
      const st = app.status || 'Submitted';
      counts.set(st, (counts.get(st) || 0) + 1);
    }
    const entries = Array.from(counts.entries());
    if (entries.length === 0) {
      return { labels: ['No applications'], values: [0] };
    }
    return {
      labels: entries.map(([k]) => k),
      values: entries.map(([, v]) => v),
    };
  };

  const liveRisk = computeLiveRiskBands(liveApps);
  const liveIntake = computeLiveIntake(liveApps);
  const liveStatus = computeLiveStatusDist(liveApps);

  const riskSeries = {
    riskBands: {
      ...DEMO_REPAYMENT_RISK_SERIES.riskBands,
      subtitle: snapPresent
        ? DEMO_REPAYMENT_RISK_SERIES.riskBands.subtitle
        : `${liveRisk.scored} of ${liveApps.length} assigned applications scored by Stage 2 (0.30 review threshold).`,
      labels: snapPresent && payload?.repayment_risk_bands?.labels
        ? payload.repayment_risk_bands.labels
        : DEMO_REPAYMENT_RISK_SERIES.riskBands.labels,
      values: snapPresent && payload?.repayment_risk_bands?.values
        ? payload.repayment_risk_bands.values
        : liveRisk.counts,
    },
    weeklyIntake: {
      ...DEMO_REPAYMENT_RISK_SERIES.weeklyIntake,
      subtitle: snapPresent
        ? DEMO_REPAYMENT_RISK_SERIES.weeklyIntake.subtitle
        : `Submission volume across your ${liveApps.length} assigned applications in MySQL 8.`,
      labels: snapPresent && payload?.weekly_intake?.labels
        ? payload.weekly_intake.labels
        : liveIntake.labels,
      values: snapPresent && payload?.weekly_intake?.values
        ? payload.weekly_intake.values
        : liveIntake.values,
      footerNote: snapPresent
        ? DEMO_REPAYMENT_RISK_SERIES.weeklyIntake.footerNote
        : 'Live MySQL 8 submission dates for your assigned applications.',
    },
  };

  const statusDist = {
    ...DEMO_STATUS_DISTRIBUTION,
    subtitle: snapPresent
      ? DEMO_STATUS_DISTRIBUTION.subtitle
      : `Live status breakdown across your ${liveApps.length} assigned applications.`,
    labels: snapPresent && payload?.status_distribution?.labels
      ? payload.status_distribution.labels
      : liveStatus.labels,
    values: snapPresent && payload?.status_distribution?.values
      ? payload.status_distribution.values
      : liveStatus.values,
  };

  const recentRows = (liveApps || []).slice(0, 10).map((app) => {
    const s1 = app.financial?.stage1ProxyProb ?? app.stage1Prediction?.probability;
    const s2 = app.financial?.stage2DefaultProb ?? app.stage2Prediction?.probability;
    const dtiVal = app.financial?.dtiPercent ?? app.financials?.dti;
    const s2Flag = Boolean(app.financial?.stage2RiskFlag ?? app.stage2Prediction?.flagged);
    return {
      id: app.id,
      applicant: app.applicantName,
      state: app.state || '--',
      purpose: app.purpose || 'Loan',
      amount: app.requestedAmount || 0,
      dti: dtiVal != null ? `${Number(dtiVal).toFixed(1)}%` : '--',
      stage1Prob: s1 != null ? `${(Number(s1) * 100).toFixed(1)}%` : 'Pending',
      stage1Verdict: app.financial?.stage1ProxyLabel || app.stage1Prediction?.verdict || (s1 != null ? 'Stored' : 'Not Run'),
      stage2Risk: s2 != null ? `${(Number(s2) * 100).toFixed(1)}%` : 'Unavailable',
      stage2Flag: s2Flag,
      status: app.status,
      submitted: app.submittedAt ? String(app.submittedAt).slice(0, 10) : (app.submissionDate || '--'),
      note: app.officerSummary || 'Live MySQL application record. Open full dossier for complete evidence.',
    };
  });

  const queueStatuses = new Set([
    'Submitted',
    'Under Review',
    'Verification Pending',
    'Ready for Decision Review',
    'Escalated for Manager Review',
  ]);
  const openQueueApps = (liveApps || []).filter((a) => queueStatuses.has(a.status));
  const pendingQueue = openQueueApps.slice(0, 6).map((app) => {
    const s2 = app.financial?.stage2DefaultProb ?? app.stage2Prediction?.probability;
    return {
      id: app.id,
      applicant: app.applicantName,
      amount: formatCurrency(app.requestedAmount || 0),
      risk: s2 != null ? `Stage 2: ${(Number(s2) * 100).toFixed(1)}%` : app.status,
      reason: app.status,
    };
  });

  let snapshotNotice = `<strong>Live MySQL 8:</strong> ${liveApps.length} interactive applications; summary KPIs show the isolated ${snapshotRes?.record_count || 0}-record illustrative snapshot.`;
  if (loadError) {
    snapshotNotice = `<strong>Backend Unavailable:</strong> ${loadError}`;
  } else if (!snapPresent) {
    snapshotNotice = `Showing ${liveApps.length} live MySQL applications (overview snapshot not seeded).`;
  }

  return {
    isLive: true,
    isSnapshot: snapPresent,
    kpis,
    riskSeries,
    statusDist,
    recentRows,
    pendingQueue,
    pendingOpenLabel: `${openQueueApps.length} Open`,
    snapshotNotice,
    statusFootLabel: snapPresent
      ? `${snapshotRes.record_count} illustrative snapshot records`
      : `${liveApps.length} assigned applications`,
  };
}

export function mountOverviewDashboard(root) {
  return mountWorkspaceShell(
    root,
    { activeNavId: 'overview', pageLabel: 'Overview Dashboard' },
    (outlet) => {
      const auth = getState().auth;
      const roleKey = getCanonicalRoleKey(auth);
      if (roleKey === 'admin') {
        navigate('/workspace/audit');
        return () => {};
      }
      const isOfficer = roleKey === 'loan_officer';
      const backendActive = isBackendModeActive();
      let cleanups = [];
      let isDisposed = false;

      const renderOverview = (model) => {
        cleanups.forEach((fn) => fn());
        cleanups = [];

        const exportLabel = model.isLive ? 'Export Live CSV' : 'Export Demo CSV';
        const filterStatuses = model.isLive
          ? ['Submitted', 'Under Review', 'Verification Pending', 'Ready for Decision Review', 'Escalated for Manager Review', 'Approved', 'Rejected', 'Returned for Additional Information']
          : ['Pending', 'Under Review', 'Approved', 'Declined'];

        outlet.innerHTML = `
          <div class="ws-page-header">
            <div>
              <span class="ws-page-header__eyebrow">${isOfficer ? 'ASSIGNED PORTFOLIO' : 'OVERVIEW'}</span>
              <h1 class="ws-page-header__title">${isOfficer ? 'Loan Officer Overview' : 'Portfolio Overview'}</h1>
            </div>
            <div class="cluster">
              ${
                isOfficer
                  ? `
                    <a href="#/workspace/applications/new" class="btn btn--primary btn--sm" data-route="/workspace/applications/new">
                      + New Loan Application
                    </a>
                  `
                  : `
                    <button type="button" class="btn btn--outline btn--sm" id="wsExportCsvBtn">
                      ${renderIcon('download')}
                      <span>${exportLabel}</span>
                    </button>
                    <a href="#/workspace/decision-review" class="btn btn--primary btn--sm" data-route="/workspace/decision-review">
                      Open Review Queue
                    </a>
                  `
              }
            </div>
          </div>

          <div class="ws-demo-banner" role="note">
            <span>${model.snapshotNotice}</span>
          </div>

          <!-- 1. PORTFOLIO SUMMARY KPI CARDS -->
          <section class="ws-kpi-grid" aria-label="Portfolio summary cards">
            ${model.kpis
              .map(
                (kpi) => `
              <article class="ws-kpi-card">
                <div class="ws-kpi-card__top">
                  <span class="ws-kpi-card__label">${kpi.label}</span>
                  <span class="ws-kpi-card__tag">${kpi.tag}</span>
                </div>
                <div class="ws-kpi-card__value">${kpi.value}</div>
                <div class="ws-kpi-card__meta${kpi.accent ? ' ws-kpi-card__meta--accent' : ''}">${kpi.meta}</div>
              </article>
            `
              )
              .join('')}
          </section>

          <!-- 2. WEEKLY APPLICATION INTAKE & APPLICATION STATUS DISTRIBUTION -->
          <section class="ws-charts-grid" aria-label="Portfolio analytics">
            <article class="ws-panel">
              <div class="ws-panel__header">
                <div>
                  <h2 class="ws-panel__title" id="wsRiskTitle">${model.riskSeries.weeklyIntake.title}</h2>
                  <p class="ws-panel__subtitle" id="wsRiskSubtitle">${model.riskSeries.weeklyIntake.subtitle}</p>
                </div>
              </div>
              <div class="ws-chart-wrap">
                <canvas id="wsRiskChart" aria-label="Weekly application intake bar chart"></canvas>
              </div>
              <div class="ws-panel__foot">
                <span id="wsRiskFootNote">${model.riskSeries.weeklyIntake.footerNote}</span>
                <span>${model.isLive ? (model.isSnapshot ? 'Illustrative Snapshot (MySQL)' : 'Live Assigned Scope (MySQL)') : 'Illustrative Demo'}</span>
              </div>
            </article>

            <article class="ws-panel">
              <div class="ws-panel__header">
                <div>
                  <h2 class="ws-panel__title">Application Status Distribution</h2>
                  <p class="ws-panel__subtitle">${model.statusDist.subtitle}</p>
                </div>
              </div>
              <div class="ws-chart-wrap">
                <canvas id="wsStatusChart" aria-label="Application status distribution donut chart"></canvas>
              </div>
              <div class="ws-panel__foot">
                <span>${model.statusFootLabel}</span>
                <span>Human-reviewed workflow</span>
              </div>
            </article>
          </section>

          <!-- 3. RECENT APPLICATIONS TABLE + PENDING QUEUE & QUICK ACTIONS -->
          <section class="ws-ops-grid" aria-label="Recent applications and underwriter queue">
            <article class="ws-panel" id="wsRecentTablePanel">
              <div class="ws-panel__header">
                <div>
                  <h2 class="ws-panel__title">Applications</h2>
                </div>
                <div class="ws-table-controls">
                  <label for="wsTableSearch" class="sr-only">Search applications</label>
                  <input type="search" id="wsTableSearch" class="ws-search-input" placeholder="Search ID, applicant, purpose...">
                  <label for="wsStatusFilter" class="sr-only">Filter by status</label>
                  <select id="wsStatusFilter" class="ws-filter-select">
                    <option value="all">All Statuses</option>
                    ${filterStatuses.map((s) => `<option value="${s}">${s}</option>`).join('')}
                  </select>
                </div>
              </div>

              <div class="ws-table-wrap">
                <table class="ws-table">
                  <thead>
                    <tr>
                      <th>Application ID</th>
                      <th>Applicant</th>
                      <th>Loan Amount</th>
                      <th>Stage 1 Proxy</th>
                      <th>Stage 2 Risk</th>
                      <th>Status</th>
                      <th>Action</th>
                    </tr>
                  </thead>
                  <tbody id="wsRecentTbody"></tbody>
                </table>
              </div>

              <div class="ws-panel__foot">
                <span id="wsTableCountLabel">Showing 0 of 0 applications</span>
                <a href="#/workspace/applications" style="color: var(--color-primary); font-weight: 600;" data-route="/workspace/applications">View all applications &rarr;</a>
              </div>
            </article>

            <div class="ws-side-stack">
              <!-- PENDING REVIEW QUEUE -->
              <article class="ws-panel">
                <div class="ws-panel__header">
                  <div>
                    <h2 class="ws-panel__title">Pending Review</h2>
                  </div>
                  <span class="ws-risk-tag">${model.pendingOpenLabel}</span>
                </div>

                <div class="ws-queue-list">
                  ${
                    model.pendingQueue.length === 0
                      ? '<p style="font-size: 0.85rem; color: var(--color-text-muted); padding: 0.5rem 0;">No pending queue records in current dataset.</p>'
                      : model.pendingQueue
                          .map(
                            (item) => `
                        <div class="ws-queue-item">
                          <div class="ws-queue-item__info">
                            <div class="ws-queue-item__top">
                              <span>${item.applicant}</span>
                              <span class="ws-risk-tag">${item.risk}</span>
                            </div>
                            <span class="ws-queue-item__sub">${item.id} • ${item.amount} • ${item.reason}</span>
                          </div>
                          <button type="button" class="ws-row-action" data-inspect-id="${item.id}">Inspect</button>
                        </div>
                      `
                          )
                          .join('')
                  }
                </div>
              </article>

              <!-- QUICK ACTIONS -->
              <article class="ws-panel">
                <div class="ws-panel__header">
                  <div>
                    <h2 class="ws-panel__title">Quick Actions</h2>
                  </div>
                </div>
                <div class="ws-quick-actions">
                  <button type="button" class="btn btn--primary btn--sm btn--block" id="wsActionPendingBtn">
                    Filter Under-Review Applications
                  </button>
                  ${
                    isOfficer
                      ? `
                        <a href="#/workspace/applications/new" class="btn btn--outline btn--sm btn--block" data-route="/workspace/applications/new">
                          + New Loan Application
                        </a>
                        <a href="#/workspace/reports" class="btn btn--outline btn--sm btn--block" data-route="/workspace/reports">
                          Open Scoped Reports
                        </a>
                      `
                      : `
                        <button type="button" class="btn btn--outline btn--sm btn--block" id="wsActionExportBtn">
                          ${renderIcon('download')}
                          <span>${model.isLive ? 'Download Live Portfolio CSV' : 'Download Demo Portfolio CSV'}</span>
                        </button>
                        <a href="#/workspace/audit" class="btn btn--outline btn--sm btn--block" data-route="/workspace/audit">
                          Open Audit Logs
                        </a>
                      `
                  }
                </div>
              </article>
            </div>
          </section>

          <!-- READ-ONLY APPLICATION SNAPSHOT MODAL MOUNT -->
          <div id="wsModalMount"></div>
        `;

        // Initialize Chart.js charts
        cleanups.push(initDashboardCharts(outlet, model));

        // Table rendering & live search/status filter
        const tbody = outlet.querySelector('#wsRecentTbody');
        const countLabel = outlet.querySelector('#wsTableCountLabel');
        const searchInput = outlet.querySelector('#wsTableSearch');
        const statusSelect = outlet.querySelector('#wsStatusFilter');
        const modalMount = outlet.querySelector('#wsModalMount');

        const renderTable = () => {
          const q = (searchInput?.value || '').trim().toLowerCase();
          const statusVal = statusSelect?.value || 'all';

          const filtered = model.recentRows.filter((row) => {
            const matchesStatus = statusVal === 'all' || row.status === statusVal;
            const matchesQuery =
              !q ||
              row.id.toLowerCase().includes(q) ||
              row.applicant.toLowerCase().includes(q) ||
              row.purpose.toLowerCase().includes(q);
            return matchesStatus && matchesQuery;
          });

          if (countLabel) {
            countLabel.textContent = `Showing ${filtered.length} of ${model.recentRows.length} ${model.isLive ? 'live' : 'sample'} applications`;
          }

          if (!tbody) return;
          if (filtered.length === 0) {
            tbody.innerHTML = `
              <tr>
                <td colspan="7" style="text-align: center; padding: 1.5rem; color: var(--color-text-muted);">
                  No ${model.isLive ? 'live' : 'sample'} applications match your current filter.
                </td>
              </tr>
            `;
            return;
          }

          tbody.innerHTML = filtered
            .map(
              (row) => `
              <tr>
                <td class="ws-id-cell">${row.id}</td>
                <td>
                  <div style="font-weight: 600;">${row.applicant}</div>
                  <div style="font-size: 0.72rem; color: var(--color-text-muted);">${row.purpose} • ${row.state}</div>
                </td>
                <td>${formatCurrency(row.amount)}</td>
                <td>${row.stage1Prob}</td>
                <td style="${row.stage2Flag ? 'color: var(--color-primary); font-weight: 700;' : ''}">${row.stage2Risk}</td>
                <td><span class="ws-status-pill ${getStatusPillClass(row.status)}">${row.status}</span></td>
                <td>
                  <button type="button" class="ws-row-action" data-inspect-id="${row.id}">Inspect</button>
                </td>
              </tr>
            `
            )
            .join('');
        };

        renderTable();
        searchInput?.addEventListener('input', renderTable);
        statusSelect?.addEventListener('change', renderTable);
        cleanups.push(() => {
          searchInput?.removeEventListener('input', renderTable);
          statusSelect?.removeEventListener('change', renderTable);
        });

        // Read-only Application Snapshot Modal
        const closeModal = () => {
          if (modalMount) modalMount.innerHTML = '';
        };

        const openSnapshotModal = (appId) => {
          const record = model.recentRows.find((r) => r.id === appId) || model.pendingQueue.find((q) => q.id === appId);
          if (!record || !modalMount) return;

          modalMount.innerHTML = `
            <div class="ws-modal-backdrop" id="wsModalBackdrop" role="dialog" aria-modal="true" aria-labelledby="wsModalTitle">
              <div class="ws-modal">
                <div class="cluster cluster--between">
                  <div>
                    <span class="ws-page-header__eyebrow" style="margin-bottom: 2px;">${model.isLive ? 'LIVE APPLICATION SNAPSHOT' : 'SAMPLE APPLICATION SNAPSHOT'}</span>
                    <h2 id="wsModalTitle" style="font-size: 1.25rem;">${record.applicant} (${record.id})</h2>
                  </div>
                  <button type="button" class="ws-icon-btn" id="wsModalCloseBtn" aria-label="Close snapshot">
                    ${renderIcon('close')}
                  </button>
                </div>

                <div class="ws-modal__grid">
                  <div class="ws-modal__cell">
                    <span class="ws-modal__label">Requested Principal</span>
                    <span class="ws-modal__val">${typeof record.amount === 'number' ? formatCurrency(record.amount) : record.amount}</span>
                  </div>
                  <div class="ws-modal__cell">
                    <span class="ws-modal__label">Debt-to-Income (DTI)</span>
                    <span class="ws-modal__val">${record.dti || '--'}</span>
                  </div>
                  <div class="ws-modal__cell">
                    <span class="ws-modal__label">Stage 1 Eligibility Proxy (0.80)</span>
                    <span class="ws-modal__val">${record.stage1Prob || '--'} • ${record.stage1Verdict || 'N/A'}</span>
                  </div>
                  <div class="ws-modal__cell">
                    <span class="ws-modal__label">Stage 2 Repayment Risk (0.30)</span>
                    <span class="ws-modal__val" style="${record.stage2Flag ? 'color: var(--color-primary);' : ''}">${record.stage2Risk || record.risk || '--'} ${record.stage2Flag ? '• Flagged' : ''}</span>
                  </div>
                </div>

                <div class="ws-demo-banner">
                  <span><strong>${model.isLive ? 'Underwriter Context:' : 'Underwriter Note (Demo):'}</strong> ${record.note || record.reason || 'Open application details for full history.'}</span>
                </div>

                <div class="cluster cluster--between">
                  <button type="button" class="btn btn--outline btn--sm" id="wsModalCancelBtn">Close</button>
                  <div class="cluster">
                    ${
                      model.isLive
                        ? `<a href="#/workspace/applications/${encodeURIComponent(record.id)}" class="btn btn--outline btn--sm" data-route="/workspace/applications/${encodeURIComponent(record.id)}">Open Dossier</a>`
                        : ''
                    }
                    <button type="button" class="btn btn--primary btn--sm" id="wsModalReviewBtn">Go to Decision Review</button>
                  </div>
                </div>
              </div>
            </div>
          `;

          modalMount.querySelector('#wsModalCloseBtn')?.addEventListener('click', closeModal);
          modalMount.querySelector('#wsModalCancelBtn')?.addEventListener('click', closeModal);
          modalMount.querySelector('#wsModalReviewBtn')?.addEventListener('click', () => {
            closeModal();
            navigate(isOfficer ? `/workspace/applications/${row.id}` : '/workspace/decision-review');
          });
          modalMount.querySelector('#wsModalBackdrop')?.addEventListener('click', (ev) => {
            if (ev.target.id === 'wsModalBackdrop') closeModal();
          });
        };

        const onEscapeModal = (ev) => {
          if (ev.key === 'Escape' && modalMount?.innerHTML) {
            closeModal();
          }
        };
        document.addEventListener('keydown', onEscapeModal);
        cleanups.push(() => document.removeEventListener('keydown', onEscapeModal));

        const onOutletClick = (e) => {
          const inspectBtn = e.target.closest('[data-inspect-id]');
          if (inspectBtn) {
            openSnapshotModal(inspectBtn.getAttribute('data-inspect-id'));
          }
        };
        outlet.addEventListener('click', onOutletClick);
        cleanups.push(() => outlet.removeEventListener('click', onOutletClick));

        const onExport = async () => {
          if (model.isLive) {
            await exportBackendReportsCsv('applications');
            return;
          }
          exportDemoCsv(model.recentRows);
        };
        const exportTopBtn = outlet.querySelector('#wsExportCsvBtn');
        const exportSideBtn = outlet.querySelector('#wsActionExportBtn');
        exportTopBtn?.addEventListener('click', onExport);
        exportSideBtn?.addEventListener('click', onExport);

        const filterPendingBtn = outlet.querySelector('#wsActionPendingBtn');
        const onFilterPending = () => {
          if (statusSelect) {
            statusSelect.value = 'Under Review';
            renderTable();
          }
          outlet.querySelector('#wsRecentTablePanel')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
        };
        filterPendingBtn?.addEventListener('click', onFilterPending);

        cleanups.push(() => {
          exportTopBtn?.removeEventListener('click', onExport);
          exportSideBtn?.removeEventListener('click', onExport);
          filterPendingBtn?.removeEventListener('click', onFilterPending);
        });
      };

      if (!backendActive) {
        renderOverview(buildOverviewViewModel(null, [], false));
      } else {
        outlet.innerHTML = `<div class="ws-demo-banner"><span>Loading live MySQL 8 portfolio overview...</span></div>`;
        Promise.all([
          apiRequest('/api/v1/overview/snapshot', { useBackendAuth: true }),
          hydrateApplicationsFromBackend(),
        ])
          .then(([snapshotApiRes, hydrateRes]) => {
            if (isDisposed) return;
            const liveApps = Array.isArray(hydrateRes?.items) ? hydrateRes.items : getAllApplications();
            const snapshotData = snapshotApiRes?.ok ? snapshotApiRes.data : null;
            const errMsg = !snapshotApiRes?.ok
              ? snapshotApiRes?.error || 'Failed to load overview snapshot'
              : !hydrateRes?.ok
                ? hydrateRes?.error || null
                : null;
            renderOverview(buildOverviewViewModel(snapshotData, liveApps, true, errMsg, roleKey));
          })
          .catch((err) => {
            if (isDisposed) return;
            renderOverview(buildOverviewViewModel(null, [], true, err?.message || 'Failed to load overview snapshot', roleKey));
          });
      }

      return () => {
        isDisposed = true;
        cleanups.forEach((fn) => fn());
      };
    }
  );
}
