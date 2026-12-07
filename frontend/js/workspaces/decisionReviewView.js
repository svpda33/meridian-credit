/**
 * Meridian Credit — Stage 3 Decision Review Queue (#/workspace/decision-review)
 *
 * Strictly separates:
 *  - Default active queue: 'Ready for Decision Review' ONLY
 *  - Secondary queue view: 'Escalated for Manager Review'
 *  - History tab: 'Completed & Returned Decisions' + cross-application demo audit log
 */

import { navigate } from '../core/router.js';
import { isBackendModeActive } from '../core/config.js';
import { getState, saveDemoAuthSession } from '../core/store.js';
import { LOAN_OFFICERS, LOAN_TYPES, DEMO_ROLES } from '../data/applicationsDemoData.js';
import { getAvailableOfficers, getVerificationSummary } from '../services/applicationsStore.js';
import {
  getReadyDecisionQueue,
  getEscalatedReviewQueue,
  getCompletedAndReturnedApplications,
  getDecisionAuditLog,
  hydrateDecisionQueuesAsync,
  computeDecisionPriority,
  getDecisionPermissions,
  resetDecisionDemoState,
} from '../services/decisionService.js';
import { mountWorkspaceShell } from './workspaceShell.js';

function formatCurrency(amount) {
  return `$${Number(amount).toLocaleString('en-US')}`;
}

function formatPct(val) {
  if (val === null || val === undefined) return '—';
  return `${(Number(val) * 100).toFixed(1)}%`;
}

function escapeHtml(str) {
  return String(str ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

export function getPriorityPillClass(level) {
  if (level === 'High') return 'dr-pill--priority-high';
  if (level === 'Elevated') return 'dr-pill--priority-elevated';
  return 'dr-pill--priority-standard';
}

export function getDecisionOutcomePillClass(outcome) {
  if (outcome === 'Approved') return 'dr-pill--approved';
  if (outcome === 'Rejected') return 'dr-pill--rejected';
  return 'dr-pill--returned';
}

export function mountDecisionReviewView(root) {
  return mountWorkspaceShell(
    root,
    { activeNavId: 'decision-review', pageLabel: 'Decision Review Queue' },
    (outlet) => {
      const cleanups = [];
      let isDisposed = false;
      cleanups.push(() => {
        isDisposed = true;
      });
      const backendActive = isBackendModeActive();
      let liveQueues = null;
      let loadError = null;
      const viewState = {
        activeTab: 'ready', // 'ready' | 'escalated' | 'completed'
        search: '',
        priority: 'all',
        riskBand: 'all',
        loanType: 'all',
        officer: 'all',
        sortField: 'priority',
        sortDir: 'desc',
        page: 1,
        pageSize: 6,
      };

      const auth = getState().auth;
      const perms = getDecisionPermissions(auth);
      if (!perms.isManager) {
        const dest = perms.role === 'Admin' ? '/workspace/audit' : '/workspace/applications';
        navigate(dest);
        return () => {};
      }

      outlet.innerHTML = `
        <div class="ws-page-header">
          <div>
            <span class="ws-page-header__eyebrow">MANAGER DECISION REVIEW</span>
            <div class="cluster">
              <h1 class="ws-page-header__title">Decision Review Queue</h1>
              <span class="app-count-badge" id="drReadyBadge">0 Ready for Decision Review</span>
            </div>
            <p class="ws-page-header__desc">
              Review ready dossiers, model support signals, integrity findings, and Manager decisions.
            </p>
          </div>
          <div class="cluster">
            ${
              !backendActive && perms.isManager
                ? `<button type="button" class="btn btn--outline btn--sm" id="drResetDemoBtn">Reset Demo Changes</button>`
                : ''
            }
          </div>
        </div>

        <div class="ws-demo-banner" role="note" id="drNoticeBanner">
          <span>
            Model scores are decision support only. Final decisions require explicit written rationale.
          </span>
        </div>

        <!-- Queue Panel -->
        <section class="ws-panel" aria-label="Decision review queues">
          <!-- Strict Queue Separation Tabs -->
          <div class="dr-tabs" role="tablist" aria-label="Decision review queue views">
            <button
              type="button"
              class="dr-tab is-active"
              role="tab"
              aria-selected="true"
              data-dr-tab="ready"
              id="drTabReady"
            >
              <span>Ready for Decision Review</span>
              <span class="dr-tab__count" id="drCountReady">0</span>
            </button>
            <button
              type="button"
              class="dr-tab"
              role="tab"
              aria-selected="false"
              data-dr-tab="escalated"
              id="drTabEscalated"
            >
              <span>Escalated for Manager Review</span>
              <span class="dr-tab__count" id="drCountEscalated">0</span>
            </button>
            <button
              type="button"
              class="dr-tab"
              role="tab"
              aria-selected="false"
              data-dr-tab="completed"
              id="drTabCompleted"
            >
              <span>Completed &amp; Returned</span>
              <span class="dr-tab__count" id="drCountCompleted">0</span>
            </button>
          </div>

          <!-- Search & Operational Filters -->
          <div class="dr-filters">
            <div class="app-filter-field">
              <label for="drSearch" class="app-filter-label">Search</label>
              <input
                type="search"
                id="drSearch"
                class="app-input"
                placeholder="ID, applicant, officer, state, loan type..."
              >
            </div>

            <div class="app-filter-field">
              <label for="drPriority" class="app-filter-label">Priority</label>
              <select id="drPriority" class="app-select">
                <option value="all">All Priorities</option>
                <option value="High">High</option>
                <option value="Elevated">Elevated</option>
                <option value="Standard">Standard</option>
              </select>
            </div>

            <div class="app-filter-field">
              <label for="drRiskBand" class="app-filter-label">Stage 2 Risk</label>
              <select id="drRiskBand" class="app-select">
                <option value="all">All Risk Bands</option>
                <option value="flagged">Flagged (≥ 30%)</option>
                <option value="below">Below Watch (&lt; 30%)</option>
              </select>
            </div>

            <div class="app-filter-field">
              <label for="drLoanType" class="app-filter-label">Loan Type</label>
              <select id="drLoanType" class="app-select">
                <option value="all">All Loan Types</option>
                ${LOAN_TYPES.map((t) => `<option value="${t}">${t}</option>`).join('')}
              </select>
            </div>

            <div class="app-filter-field">
              <label for="drOfficer" class="app-filter-label">Assigned Officer</label>
              <select id="drOfficer" class="app-select">
                <option value="all">All Officers</option>
                ${LOAN_OFFICERS.map((o) => `<option value="${o}">${o}</option>`).join('')}
              </select>
            </div>

            <div class="app-filter-field">
              <button type="button" class="btn btn--outline btn--sm" id="drClearFiltersBtn" style="height: 38px;">
                Clear
              </button>
            </div>
          </div>

          <div class="ws-table-wrap">
            <table class="ws-table dr-queue-table" aria-label="Decision Review Applications Table">
              <thead>
                <tr>
                  <th>
                    <button type="button" class="app-sort-btn" data-sort="id">
                      <span>Application ID</span>
                      <span data-sort-ind="id"></span>
                    </button>
                  </th>
                  <th>
                    <button type="button" class="app-sort-btn" data-sort="applicantName">
                      <span>Applicant</span>
                      <span data-sort-ind="applicantName"></span>
                    </button>
                  </th>
                  <th>Loan Type</th>
                  <th>
                    <button type="button" class="app-sort-btn" data-sort="requestedAmount">
                      <span>Amount</span>
                      <span data-sort-ind="requestedAmount"></span>
                    </button>
                  </th>
                  <th>
                    <button type="button" class="app-sort-btn" data-sort="stage2DefaultProb">
                      <span>Stage 2 Risk</span>
                      <span data-sort-ind="stage2DefaultProb"></span>
                    </button>
                  </th>
                  <th>Officer</th>
                  <th>
                    <button type="button" class="app-sort-btn" data-sort="priority">
                      <span id="drColSevenLabel">Priority</span>
                      <span data-sort-ind="priority"></span>
                    </button>
                  </th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody id="drTbody"></tbody>
            </table>
          </div>

          <div class="app-pagination">
            <div class="cluster">
              <span id="drPageSummary">Showing 0 applications</span>
              <label for="drPageSize" class="sr-only">Rows per page</label>
              <select id="drPageSize" class="doc-status-select" aria-label="Rows per page">
                <option value="6" selected>6 / page</option>
                <option value="10">10 / page</option>
                <option value="20">20 / page</option>
              </select>
            </div>
            <div class="app-pagination__controls" id="drPaginationControls"></div>
          </div>
        </section>

        <!-- Cross-Application Decision Audit Log Preview -->
        <section class="ws-panel" aria-labelledby="sec-dr-audit">
          <div class="ws-panel__header">
            <div>
              <h2 id="sec-dr-audit" class="ws-panel__title">Decision Audit Trail</h2>
            </div>
            <span class="app-count-badge" id="drAuditCountBadge">0 Audit Entries</span>
          </div>

          <div class="dr-audit-disclosure" role="note">
            ${
              backendActive
                ? 'Append-only decision audit records stored in MySQL 8.'
                : 'Session audit log (browser sessionStorage; non-immutable demo).'
            }
          </div>

          <div id="drAuditTrailContainer"></div>
        </section>
      `;

      const readyBadge = outlet.querySelector('#drReadyBadge');
      const countReadyEl = outlet.querySelector('#drCountReady');
      const countEscEl = outlet.querySelector('#drCountEscalated');
      const countCompEl = outlet.querySelector('#drCountCompleted');
      const colSevenLabel = outlet.querySelector('#drColSevenLabel');
      const searchEl = outlet.querySelector('#drSearch');
      const priorityEl = outlet.querySelector('#drPriority');
      const riskBandEl = outlet.querySelector('#drRiskBand');
      const loanTypeEl = outlet.querySelector('#drLoanType');
      const officerEl = outlet.querySelector('#drOfficer');
      const pageSizeEl = outlet.querySelector('#drPageSize');
      const tbody = outlet.querySelector('#drTbody');
      const summaryEl = outlet.querySelector('#drPageSummary');
      const paginationEl = outlet.querySelector('#drPaginationControls');
      const auditCountBadge = outlet.querySelector('#drAuditCountBadge');
      const auditContainer = outlet.querySelector('#drAuditTrailContainer');

      const updateSortIndicators = () => {
        outlet.querySelectorAll('.app-sort-btn').forEach((btn) => {
          const field = btn.getAttribute('data-sort');
          const active = field === viewState.sortField;
          btn.classList.toggle('is-sorted', active);
          const ind = btn.querySelector(`[data-sort-ind="${field}"]`);
          if (ind) {
            ind.textContent = active ? (viewState.sortDir === 'asc' ? '▲' : '▼') : '';
          }
        });
      };

      const renderAuditTrail = () => {
        const rawEntries =
          backendActive && liveQueues && Array.isArray(liveQueues.audit)
            ? liveQueues.audit.map((ev) => ({
                timestamp: ev.created_at || ev.timestamp || '',
                applicationId: ev.entity_id || ev.applicationId || '',
                applicantName: ev.actor_email || ev.applicantName || '',
                outcome: ev.outcome || ev.event_type || 'Audit Event',
                previousStatus: ev.old_state_json?.status || ev.previousStatus || '—',
                newStatus: ev.new_state_json?.status || ev.newStatus || '—',
                actor: ev.actor_email || ev.actor || 'System',
                role: ev.actor_role || ev.role || 'system',
                reasonCode: ev.event_type || ev.reasonCode || '',
                rationale: ev.summary || ev.rationale || '',
              }))
            : getDecisionAuditLog();
        const entries = rawEntries;
        if (auditCountBadge) {
          auditCountBadge.textContent = `${entries.length} Audit ${entries.length === 1 ? 'Entry' : 'Entries'}`;
        }
        if (!auditContainer) return;

        if (entries.length === 0) {
          auditContainer.innerHTML = `
            <p style="font-size: 0.8125rem; color: var(--color-text-muted);">
              No lending decisions have been recorded in this session yet. Open an application from the Decision Review Queue to record an Approval, Rejection, or Return for Additional Information.
            </p>
          `;
          return;
        }

        auditContainer.innerHTML = `
          <div class="ws-table-wrap">
            <table class="dr-policy-table" aria-label="Decision Review Audit Log">
              <thead>
                <tr>
                  <th>Timestamp</th>
                  <th>Application</th>
                  <th>Decision</th>
                  <th>Status Transition</th>
                  <th>Actor &amp; Role</th>
                  <th>Rationale</th>
                </tr>
              </thead>
              <tbody>
                ${entries
                  .map(
                    (ev) => `
                    <tr>
                      <td style="white-space: nowrap; font-size: 0.75rem; color: var(--color-text-secondary);">${escapeHtml(ev.timestamp)}</td>
                      <td style="white-space: nowrap;">
                        <a href="#/workspace/decision-review/${ev.applicationId}" class="app-id-link" data-route="/workspace/decision-review/${ev.applicationId}">
                          ${escapeHtml(ev.applicationId)}
                        </a>
                        <div style="font-size: 0.72rem; color: var(--color-text-muted);">${escapeHtml(ev.applicantName)}</div>
                      </td>
                      <td>
                        <span class="dr-pill ${getDecisionOutcomePillClass(ev.outcome)}">${escapeHtml(ev.outcome)}</span>
                      </td>
                      <td style="font-size: 0.75rem; color: var(--color-text-secondary);">
                        ${escapeHtml(ev.previousStatus)} → <strong>${escapeHtml(ev.newStatus)}</strong>
                      </td>
                      <td style="white-space: nowrap; font-size: 0.76rem;">
                        <strong>${escapeHtml(ev.actor)}</strong>
                        <div style="font-size: 0.7rem; color: var(--color-text-muted);">${escapeHtml(ev.role)}</div>
                      </td>
                      <td style="font-size: 0.77rem; color: var(--color-text-secondary); max-width: 320px;">
                        <div><strong>${escapeHtml(ev.reasonCode)}</strong></div>
                        <div>${escapeHtml(ev.rationale)}</div>
                      </td>
                    </tr>
                  `
                  )
                  .join('')}
              </tbody>
            </table>
          </div>
        `;
      };

      const renderQueue = () => {
        const readyList = backendActive && liveQueues ? liveQueues.ready : getReadyDecisionQueue();
        const escalatedList = backendActive && liveQueues ? liveQueues.escalated : getEscalatedReviewQueue();
        const completedList =
          backendActive && liveQueues ? liveQueues.completed : getCompletedAndReturnedApplications();

        if (readyBadge) {
          readyBadge.textContent = `${readyList.length} Ready for Decision Review`;
        }
        if (countReadyEl) countReadyEl.textContent = String(readyList.length);
        if (countEscEl) countEscEl.textContent = String(escalatedList.length);
        if (countCompEl) countCompEl.textContent = String(completedList.length);

        outlet.querySelectorAll('[data-dr-tab]').forEach((tabBtn) => {
          const isCurrent = tabBtn.getAttribute('data-dr-tab') === viewState.activeTab;
          tabBtn.classList.toggle('is-active', isCurrent);
          tabBtn.setAttribute('aria-selected', String(isCurrent));
        });

        if (colSevenLabel) {
          colSevenLabel.textContent = viewState.activeTab === 'completed' ? 'Outcome' : 'Priority';
        }

        const sourceList =
          viewState.activeTab === 'ready'
            ? readyList
            : viewState.activeTab === 'escalated'
              ? escalatedList
              : completedList;

        const enriched = sourceList.map((app) => ({
          app,
          priority: computeDecisionPriority(app),
          ver: getVerificationSummary(app),
          latestDecision: Array.isArray(app.decisions) && app.decisions.length > 0 ? app.decisions[0] : null,
        }));

        const q = viewState.search.trim().toLowerCase();
        const filtered = enriched.filter(({ app, priority }) => {
          if (viewState.priority !== 'all' && priority.level !== viewState.priority) return false;
          if (viewState.riskBand === 'flagged' && !app.financial?.stage2RiskFlag) return false;
          if (viewState.riskBand === 'below' && app.financial?.stage2RiskFlag) return false;
          if (viewState.loanType !== 'all' && app.loanType !== viewState.loanType) return false;
          if (viewState.officer !== 'all' && app.assignedOfficer !== viewState.officer) return false;
          if (q) {
            const hay = [
              app.id,
              app.applicantName,
              app.state,
              app.loanType,
              app.assignedOfficer,
              app.status,
              priority.level,
            ]
              .join(' ')
              .toLowerCase();
            if (!hay.includes(q)) return false;
          }
          return true;
        });

        filtered.sort((a, b) => {
          const f = viewState.sortField;
          let cmp = 0;
          if (f === 'priority') {
            cmp = a.priority.score - b.priority.score;
            if (cmp === 0) {
              cmp = (a.app.financial?.stage2DefaultProb || 0) - (b.app.financial?.stage2DefaultProb || 0);
            }
          } else if (f === 'requestedAmount') {
            cmp = a.app.requestedAmount - b.app.requestedAmount;
          } else if (f === 'stage2DefaultProb') {
            cmp = (a.app.financial?.stage2DefaultProb || 0) - (b.app.financial?.stage2DefaultProb || 0);
          } else {
            cmp = String(a.app[f] || '').localeCompare(String(b.app[f] || ''));
          }
          return viewState.sortDir === 'asc' ? cmp : -cmp;
        });

        const totalFiltered = filtered.length;
        const totalPages = Math.max(1, Math.ceil(totalFiltered / viewState.pageSize));
        if (viewState.page > totalPages) viewState.page = totalPages;

        const startIdx = (viewState.page - 1) * viewState.pageSize;
        const pageRows = filtered.slice(startIdx, startIdx + viewState.pageSize);

        updateSortIndicators();

        if (summaryEl) {
          const tabTitle =
            viewState.activeTab === 'ready'
              ? 'Ready for Decision Review'
              : viewState.activeTab === 'escalated'
                ? 'Escalated for Manager Review'
                : 'Completed & Returned';
          if (totalFiltered === 0) {
            summaryEl.textContent = `Showing 0 records in ${tabTitle}`;
          } else {
            summaryEl.textContent = `Showing ${startIdx + 1}–${startIdx + pageRows.length} of ${totalFiltered} in ${tabTitle}`;
          }
        }

        if (pageRows.length === 0) {
          const emptyMsg =
            viewState.activeTab === 'completed'
              ? 'No applications have recorded decisions yet in this session.'
              : 'No applications match the active search or filter criteria in this queue.';
          tbody.innerHTML = `
            <tr>
              <td colspan="8" style="text-align: center; padding: 2rem; color: var(--color-text-muted);">
                ${emptyMsg}
              </td>
            </tr>
          `;
        } else {
          tbody.innerHTML = pageRows
            .map(({ app, priority, ver, latestDecision }) => {
              const flagged = Boolean(app.financial?.stage2RiskFlag);
              const colSevenHtml =
                viewState.activeTab === 'completed' && latestDecision
                  ? `
                    <span class="dr-pill ${getDecisionOutcomePillClass(latestDecision.outcome)}">
                      ${escapeHtml(latestDecision.outcome)}
                    </span>
                    <div style="font-size: 0.7rem; color: var(--color-text-muted); margin-top: 2px;">
                      ${escapeHtml(latestDecision.actor)} • ${escapeHtml(latestDecision.timestamp)}
                    </div>
                  `
                  : `
                    <span class="dr-pill ${getPriorityPillClass(priority.level)}" title="${escapeHtml(priority.reasons.join('; '))}">
                      ${priority.level}
                    </span>
                    <div style="font-size: 0.7rem; color: var(--color-text-muted); margin-top: 2px;">
                      Docs ${ver.verified}/${ver.total}${ver.missingRequired.length > 0 ? ' • Missing' : ''}
                    </div>
                  `;

              return `
                <tr>
                  <td>
                    <a href="#/workspace/decision-review/${app.id}" class="app-id-link" data-route="/workspace/decision-review/${app.id}">
                      ${escapeHtml(app.id)}
                    </a>
                  </td>
                  <td>
                    <div style="font-weight: 600;">${escapeHtml(app.applicantName)}</div>
                    <div style="font-size: 0.71rem; color: var(--color-text-muted);">
                      ${escapeHtml(app.state)} • FICO ${app.financial?.ficoRangeLow ?? '—'} • DTI ${app.financial?.dtiPercent ?? '—'}%
                    </div>
                  </td>
                  <td>${escapeHtml(app.loanType)}</td>
                  <td><strong>${formatCurrency(app.requestedAmount)}</strong></td>
                  <td>
                    <span style="font-weight: 700; ${flagged ? 'color: var(--color-primary);' : ''}">
                      ${formatPct(app.financial?.stage2DefaultProb)}
                    </span>
                    <div style="font-size: 0.69rem; color: var(--color-text-muted);">
                      ${flagged ? 'Demo Flag ≥ 30%' : 'Demo < 30%'}
                    </div>
                  </td>
                  <td>${escapeHtml(app.assignedOfficer)}</td>
                  <td>${colSevenHtml}</td>
                  <td>
                    <a
                      href="#/workspace/decision-review/${app.id}"
                      class="ws-row-action"
                      data-route="/workspace/decision-review/${app.id}"
                    >
                      ${perms.isManager && viewState.activeTab !== 'completed' ? 'Review' : 'Inspect'}
                    </a>
                  </td>
                </tr>
              `;
            })
            .join('');
        }

        const pageButtons = [];
        for (let p = 1; p <= totalPages; p += 1) {
          pageButtons.push(
            `<button type="button" class="app-page-btn${p === viewState.page ? ' is-active' : ''}" data-page="${p}" aria-label="Page ${p}">${p}</button>`
          );
        }
        paginationEl.innerHTML = `
          <button type="button" class="app-page-btn" data-page="${viewState.page - 1}" ${viewState.page <= 1 ? 'disabled' : ''}>Prev</button>
          ${pageButtons.join('')}
          <button type="button" class="app-page-btn" data-page="${viewState.page + 1}" ${viewState.page >= totalPages ? 'disabled' : ''}>Next</button>
        `;

        renderAuditTrail();
      };

      renderQueue();

      if (backendActive) {
        if (tbody) {
          tbody.innerHTML = `
            <tr>
              <td colspan="8" style="text-align: center; padding: 1.5rem; color: var(--color-text-muted);">
                Loading authoritative Decision Review queues from MySQL 8...
              </td>
            </tr>
          `;
        }
        hydrateDecisionQueuesAsync().then((res) => {
          if (isDisposed) return;
          if (!res.ok) {
            loadError = res.error || 'Could not load Decision Review queues.';
            const noticeBanner = outlet.querySelector('#drNoticeBanner');
            if (noticeBanner) {
              noticeBanner.innerHTML = `<span><strong>Backend Load Error:</strong> ${escapeHtml(loadError)}</span>`;
            }
          } else {
            liveQueues = res;
            if (officerEl) {
              const liveOfficers = getAvailableOfficers();
              officerEl.innerHTML = [
                '<option value="all">All Officers</option>',
                ...liveOfficers.map((o) => `<option value="${escapeHtml(o.fullName)}">${escapeHtml(o.fullName)}</option>`),
                '<option value="Unassigned">Unassigned</option>',
              ].join('');
            }
          }
          renderQueue();
        });
      }

      // Filter listeners
      const onSearch = () => {
        viewState.search = searchEl.value;
        viewState.page = 1;
        renderQueue();
      };
      const onFilterChange = () => {
        viewState.priority = priorityEl.value;
        viewState.riskBand = riskBandEl.value;
        viewState.loanType = loanTypeEl.value;
        viewState.officer = officerEl.value;
        viewState.page = 1;
        renderQueue();
      };
      const onPageSize = () => {
        viewState.pageSize = Number(pageSizeEl.value) || 6;
        viewState.page = 1;
        renderQueue();
      };

      searchEl?.addEventListener('input', onSearch);
      priorityEl?.addEventListener('change', onFilterChange);
      riskBandEl?.addEventListener('change', onFilterChange);
      loanTypeEl?.addEventListener('change', onFilterChange);
      officerEl?.addEventListener('change', onFilterChange);
      pageSizeEl?.addEventListener('change', onPageSize);

      const clearBtn = outlet.querySelector('#drClearFiltersBtn');
      const onClear = () => {
        viewState.search = '';
        viewState.priority = 'all';
        viewState.riskBand = 'all';
        viewState.loanType = 'all';
        viewState.officer = 'all';
        viewState.page = 1;
        if (searchEl) searchEl.value = '';
        if (priorityEl) priorityEl.value = 'all';
        if (riskBandEl) riskBandEl.value = 'all';
        if (loanTypeEl) loanTypeEl.value = 'all';
        if (officerEl) officerEl.value = 'all';
        renderQueue();
      };
      clearBtn?.addEventListener('click', onClear);

      const resetBtn = outlet.querySelector('#drResetDemoBtn');
      const onResetDemo = () => {
        resetDecisionDemoState();
        viewState.page = 1;
        renderQueue();
      };
      resetBtn?.addEventListener('click', onResetDemo);

      const roleSwitch = outlet.querySelector('#drRoleSwitch');
      const onRoleSwitch = () => {
        const chosen = DEMO_ROLES.find((r) => r.id === roleSwitch.value);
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
        navigate('/workspace/decision-review');
      };
      roleSwitch?.addEventListener('change', onRoleSwitch);

      const onOutletClick = (e) => {
        const tabBtn = e.target.closest('[data-dr-tab]');
        if (tabBtn) {
          viewState.activeTab = tabBtn.getAttribute('data-dr-tab');
          viewState.page = 1;
          renderQueue();
          return;
        }

        const sortBtn = e.target.closest('[data-sort]');
        if (sortBtn) {
          const field = sortBtn.getAttribute('data-sort');
          if (viewState.sortField === field) {
            viewState.sortDir = viewState.sortDir === 'asc' ? 'desc' : 'asc';
          } else {
            viewState.sortField = field;
            viewState.sortDir = field === 'applicantName' || field === 'id' ? 'asc' : 'desc';
          }
          viewState.page = 1;
          renderQueue();
          return;
        }

        const pageBtn = e.target.closest('[data-page]');
        if (pageBtn && !pageBtn.disabled) {
          const nextPage = Number(pageBtn.getAttribute('data-page'));
          if (!Number.isNaN(nextPage) && nextPage >= 1) {
            viewState.page = nextPage;
            renderQueue();
          }
        }
      };
      outlet.addEventListener('click', onOutletClick);

      cleanups.push(() => {
        searchEl?.removeEventListener('input', onSearch);
        priorityEl?.removeEventListener('change', onFilterChange);
        riskBandEl?.removeEventListener('change', onFilterChange);
        loanTypeEl?.removeEventListener('change', onFilterChange);
        officerEl?.removeEventListener('change', onFilterChange);
        pageSizeEl?.removeEventListener('change', onPageSize);
        clearBtn?.removeEventListener('click', onClear);
        resetBtn?.removeEventListener('click', onResetDemo);
        roleSwitch?.removeEventListener('change', onRoleSwitch);
        outlet.removeEventListener('click', onOutletClick);
      });

      return () => cleanups.forEach((fn) => fn());
    }
  );
}
