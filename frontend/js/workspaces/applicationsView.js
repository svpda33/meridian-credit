/**
 * Meridian Credit — Applications Registry View (#/workspace/applications)
 *
 * Operational banking registry featuring:
 *  - Total application count & clearly labelled demonstration dataset notice
 *  - Client-side Demo Role Preview switcher (Manager, Loan Officer, Admin, Auditor)
 *  - Multi-field search + filters (Status, Assigned Officer, Loan Type, Date Window)
 *  - Interactive column sorting & pagination
 *  - Clean navigation into dedicated Application Details view (#/workspace/applications/:id)
 */

import { navigate } from '../core/router.js';
import { isBackendModeActive } from '../core/config.js';
import { getState, saveDemoAuthSession } from '../core/store.js';
import { getCanonicalRoleKey } from '../services/authService.js';
import {
  LOAN_OFFICERS,
  LOAN_TYPES,
  WORKFLOW_STATUSES,
  DEMO_ROLES,
} from '../data/applicationsDemoData.js';
import {
  createApplicationAsync,
  getAllApplications,
  getAvailableOfficers,
  getRolePermissions,
  getVerificationSummary,
  hydrateApplicationsFromBackend,
  resetDemoApplications,
} from '../services/applicationsStore.js';
import { mountWorkspaceShell } from './workspaceShell.js';

const REFERENCE_DATE = new Date('2026-12-04T23:59:59');

function formatCurrency(amount) {
  return `$${Number(amount).toLocaleString('en-US')}`;
}

function formatDate(isoDate) {
  const d = new Date(`${isoDate}T00:00:00`);
  if (Number.isNaN(d.getTime())) return isoDate;
  return d.toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' });
}

export function getWorkflowStatusClass(status) {
  switch (status) {
    case 'Approved':
      return 'app-status--ready';
    case 'Rejected':
      return 'app-status--escalated';
    case 'Returned for Additional Information':
      return 'app-status--verification-pending';
    case 'Under Review':
      return 'app-status--under-review';
    case 'Verification Pending':
      return 'app-status--verification-pending';
    case 'Ready for Decision Review':
      return 'app-status--ready';
    case 'Escalated for Manager Review':
      return 'app-status--escalated';
    default:
      return 'app-status--submitted';
  }
}

function withinDateWindow(isoDate, windowDays) {
  if (windowDays === 'all') return true;
  const days = Number(windowDays);
  const date = new Date(`${isoDate}T00:00:00`);
  const diffDays = (REFERENCE_DATE.getTime() - date.getTime()) / (1000 * 60 * 60 * 24);
  return diffDays >= 0 && diffDays <= days;
}

export function mountApplicationsView(root) {
  return mountWorkspaceShell(
    root,
    { activeNavId: 'applications', pageLabel: 'Applications Registry' },
    (outlet) => {
      const cleanups = [];
      let isDisposed = false;
      cleanups.push(() => {
        isDisposed = true;
      });
      const backendActive = isBackendModeActive();
      const viewState = {
        search: '',
        status: 'all',
        officer: 'all',
        loanType: 'all',
        dateWindow: 'all',
        sortField: 'submissionDate',
        sortDir: 'desc',
        page: 1,
        pageSize: 6,
      };

      const auth = getState().auth;
      const roleKey = getCanonicalRoleKey(auth);
      if (roleKey === 'admin') {
        navigate('/workspace/audit');
        return () => {};
      }
      const isOfficer = roleKey === 'loan_officer';
      const perms = getRolePermissions(auth);
      const statusOptions = [
        ...WORKFLOW_STATUSES,
        'Approved',
        'Rejected',
        'Returned for Additional Information',
      ];

      outlet.innerHTML = `
        <div class="ws-page-header">
          <div>
            <span class="ws-page-header__eyebrow">${isOfficer ? 'ASSIGNED APPLICATIONS' : 'LOAN APPLICATIONS'}</span>
            <div class="cluster">
              <h1 class="ws-page-header__title">${isOfficer ? 'Assigned Applications' : 'Applications'}</h1>
              <span class="app-count-badge" id="appTotalBadge">0 ${backendActive ? 'Records' : 'Demo Records'}</span>
            </div>
            <p class="ws-page-header__desc">
              ${
                isOfficer
                  ? 'Manage your assigned loan applications, verification documents, ML checks, and integrity reviews.'
                  : 'Review institution-wide intake, officer assignments, verification progress, and decision readiness.'
              }
            </p>
          </div>
          <div class="cluster">
            ${
              backendActive && perms.canSubmitApplication
                ? `<a href="#/workspace/applications/new" class="btn btn--primary btn--sm" id="appCreateBtn" data-route="/workspace/applications/new">+ New Loan Application</a>`
                : ''
            }
            ${
              !backendActive && !perms.readOnly
                ? `<button type="button" class="btn btn--outline btn--sm" id="appResetDemoBtn">Reset Demo Changes</button>`
                : ''
            }
          </div>
        </div>

        <!-- Search, Filters & Table Panel -->
        <section class="ws-panel" aria-label="Applications table and filters">
          <div class="app-filters">
            <div class="app-filter-field">
              <label for="regSearch" class="app-filter-label">Search</label>
              <input
                type="search"
                id="regSearch"
                class="app-input"
                placeholder="ID, applicant, state, purpose..."
              >
            </div>

            <div class="app-filter-field">
              <label for="regStatus" class="app-filter-label">Status</label>
              <select id="regStatus" class="app-select">
                <option value="all">All Statuses</option>
                ${statusOptions.map((s) => `<option value="${s}">${s}</option>`).join('')}
              </select>
            </div>

            ${
              !isOfficer
                ? `
                  <div class="app-filter-field">
                    <label for="regOfficer" class="app-filter-label">Assigned Officer</label>
                    <select id="regOfficer" class="app-select">
                      <option value="all">All Officers</option>
                      ${LOAN_OFFICERS.map((o) => `<option value="${o}">${o}</option>`).join('')}
                    </select>
                  </div>
                `
                : ''
            }

            <div class="app-filter-field">
              <label for="regLoanType" class="app-filter-label">Loan Type</label>
              <select id="regLoanType" class="app-select">
                <option value="all">All Loan Types</option>
                ${LOAN_TYPES.map((t) => `<option value="${t}">${t}</option>`).join('')}
              </select>
            </div>

            <div class="app-filter-field">
              <label for="regDate" class="app-filter-label">Submitted</label>
              <select id="regDate" class="app-select">
                <option value="all">All Dates</option>
                <option value="3">Last 3 Days</option>
                <option value="7">Last 7 Days</option>
                <option value="14">Last 14 Days</option>
              </select>
            </div>

            <div class="app-filter-field">
              <button type="button" class="btn btn--outline btn--sm" id="regResetFiltersBtn" style="height: 38px;">
                Clear
              </button>
            </div>
          </div>

          <div class="ws-table-wrap">
            <table class="ws-table app-registry-table" aria-label="Loan Applications Registry">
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
                      <span>Requested Amount</span>
                      <span data-sort-ind="requestedAmount"></span>
                    </button>
                  </th>
                  <th>
                    <button type="button" class="app-sort-btn" data-sort="submissionDate">
                      <span>Submission Date</span>
                      <span data-sort-ind="submissionDate"></span>
                    </button>
                  </th>
                  <th>Assigned Officer</th>
                  <th>Application Status</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody id="regTbody"></tbody>
            </table>
          </div>

          <div class="app-pagination">
            <div class="cluster">
              <span id="regPageSummary">Showing 0 of 0 applications</span>
              <label for="regPageSize" class="sr-only">Rows per page</label>
              <select id="regPageSize" class="doc-status-select" aria-label="Rows per page">
                <option value="6" selected>6 / page</option>
                <option value="10">10 / page</option>
                <option value="20">20 / page</option>
              </select>
            </div>
            <div class="app-pagination__controls" id="regPaginationControls"></div>
          </div>
        </section>

        <div id="appCreateModalMount"></div>
        </section>
      `;

      const totalBadge = outlet.querySelector('#appTotalBadge');
      const searchEl = outlet.querySelector('#regSearch');
      const statusEl = outlet.querySelector('#regStatus');
      const officerEl = outlet.querySelector('#regOfficer');
      const loanTypeEl = outlet.querySelector('#regLoanType');
      const dateEl = outlet.querySelector('#regDate');
      const pageSizeEl = outlet.querySelector('#regPageSize');
      const tbody = outlet.querySelector('#regTbody');
      const summaryEl = outlet.querySelector('#regPageSummary');
      const paginationEl = outlet.querySelector('#regPaginationControls');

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

      const renderTable = () => {
        const all = getAllApplications();
        if (totalBadge) {
          totalBadge.textContent = `${all.length} ${backendActive ? 'MySQL' : 'Demo'} Applications`;
        }

        const q = viewState.search.trim().toLowerCase();
        const filtered = all.filter((app) => {
          if (viewState.status !== 'all' && app.status !== viewState.status) return false;
          if (viewState.officer !== 'all' && app.assignedOfficer !== viewState.officer) return false;
          if (viewState.loanType !== 'all' && app.loanType !== viewState.loanType) return false;
          if (!withinDateWindow(app.submissionDate, viewState.dateWindow)) return false;
          if (q) {
            const haystack = [
              app.id,
              app.applicantName,
              app.state,
              app.loanType,
              app.purpose,
              app.assignedOfficer,
              app.status,
            ]
              .join(' ')
              .toLowerCase();
            if (!haystack.includes(q)) return false;
          }
          return true;
        });

        filtered.sort((a, b) => {
          const field = viewState.sortField;
          let cmp = 0;
          if (field === 'requestedAmount') {
            cmp = a.requestedAmount - b.requestedAmount;
          } else {
            cmp = String(a[field] || '').localeCompare(String(b[field] || ''));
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
          if (totalFiltered === 0) {
            summaryEl.textContent = `Showing 0 of ${all.length} ${backendActive ? 'MySQL' : 'demo'} applications`;
          } else {
            summaryEl.textContent = `Showing ${startIdx + 1}–${startIdx + pageRows.length} of ${totalFiltered} matching (${all.length} total ${backendActive ? 'MySQL' : 'demo'})`;
          }
        }

        if (pageRows.length === 0) {
          tbody.innerHTML = `
            <tr>
              <td colspan="8" style="text-align: center; padding: 2rem; color: var(--color-text-muted);">
                No ${backendActive ? 'MySQL' : 'demonstration'} applications match the active search or filters.
              </td>
            </tr>
          `;
        } else {
          tbody.innerHTML = pageRows
            .map((app) => {
              const ver = getVerificationSummary(app);
              const isAssignedToMe = perms.role === 'Loan Officer' && app.assignedOfficer === auth.user?.name;
              return `
                <tr>
                  <td>
                    <a href="#/workspace/applications/${app.id}" class="app-id-link" data-route="/workspace/applications/${app.id}">
                      ${app.id}
                    </a>
                  </td>
                  <td>
                    <div style="font-weight: 600;">${app.applicantName}</div>
                    <div style="font-size: 0.72rem; color: var(--color-text-muted);">${app.state} • Docs ${ver.verified}/${ver.total}</div>
                  </td>
                  <td>${app.loanType}</td>
                  <td><strong>${formatCurrency(app.requestedAmount)}</strong></td>
                  <td>${formatDate(app.submissionDate)}</td>
                  <td>
                    ${
                      app.assignedOfficer === 'Unassigned'
                        ? `<span class="app-unassigned">Unassigned</span>`
                        : `<span>${app.assignedOfficer}${isAssignedToMe ? ' (You)' : ''}</span>`
                    }
                  </td>
                  <td>
                    <span class="app-status ${getWorkflowStatusClass(app.status)}">${app.status}</span>
                  </td>
                  <td>
                    <a
                      href="#/workspace/applications/${app.id}"
                      class="ws-row-action"
                      data-route="/workspace/applications/${app.id}"
                    >
                      ${perms.readOnly ? 'Inspect' : 'Open'}
                    </a>
                  </td>
                </tr>
              `;
            })
            .join('');
        }

        // Render pagination buttons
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
      };

      renderTable();

      if (backendActive) {
        if (tbody) {
          tbody.innerHTML = `
            <tr>
              <td colspan="8" style="text-align: center; padding: 1.5rem; color: var(--color-text-muted);">
                Loading authoritative applications from MySQL 8...
              </td>
            </tr>
          `;
        }
        hydrateApplicationsFromBackend().then((res) => {
          if (isDisposed) return;
          if (!res.ok) {
            const noticeEl = outlet.querySelector('#appRegistryNotice');
            if (noticeEl) {
              noticeEl.innerHTML = `<span><strong>Backend Load Error:</strong> ${res.error || 'Could not load applications from FastAPI.'}</span>`;
            }
          } else if (officerEl) {
            const liveOfficers = getAvailableOfficers();
            const currentVal = officerEl.value || 'all';
            officerEl.innerHTML = [
              '<option value="all">All Officers</option>',
              ...liveOfficers.map((o) => `<option value="${o.fullName}">${o.fullName}</option>`),
              '<option value="Unassigned">Unassigned</option>',
            ].join('');
            if (Array.from(officerEl.options).some((opt) => opt.value === currentVal)) {
              officerEl.value = currentVal;
            }
          }
          renderTable();
        });
      }

      // New Loan Application button routes cleanly to dedicated intake workspace (#/workspace/applications/new)
      const createBtn = outlet.querySelector('#appCreateBtn');
      const onCreateAppClick = (ev) => {
        ev.preventDefault();
        navigate('/workspace/applications/new');
      };
      createBtn?.addEventListener('click', onCreateAppClick);

      // Bind filter events
      const onSearch = () => {
        viewState.search = searchEl.value;
        viewState.page = 1;
        renderTable();
      };
      const onFilterChange = () => {
        viewState.status = statusEl.value;
        viewState.officer = officerEl.value;
        viewState.loanType = loanTypeEl.value;
        viewState.dateWindow = dateEl.value;
        viewState.page = 1;
        renderTable();
      };
      const onPageSize = () => {
        viewState.pageSize = Number(pageSizeEl.value) || 6;
        viewState.page = 1;
        renderTable();
      };

      searchEl?.addEventListener('input', onSearch);
      statusEl?.addEventListener('change', onFilterChange);
      officerEl?.addEventListener('change', onFilterChange);
      loanTypeEl?.addEventListener('change', onFilterChange);
      dateEl?.addEventListener('change', onFilterChange);
      pageSizeEl?.addEventListener('change', onPageSize);

      // Clear filters
      const resetFiltersBtn = outlet.querySelector('#regResetFiltersBtn');
      const onResetFilters = () => {
        viewState.search = '';
        viewState.status = 'all';
        viewState.officer = 'all';
        viewState.loanType = 'all';
        viewState.dateWindow = 'all';
        viewState.page = 1;
        if (searchEl) searchEl.value = '';
        if (statusEl) statusEl.value = 'all';
        if (officerEl) officerEl.value = 'all';
        if (loanTypeEl) loanTypeEl.value = 'all';
        if (dateEl) dateEl.value = 'all';
        renderTable();
      };
      resetFiltersBtn?.addEventListener('click', onResetFilters);

      // Reset demo dataset
      const resetDemoBtn = outlet.querySelector('#appResetDemoBtn');
      const onResetDemo = () => {
        resetDemoApplications();
        renderTable();
      };
      resetDemoBtn?.addEventListener('click', onResetDemo);

      // Role preview switcher (re-renders view cleanly under selected demo role)
      const roleSwitch = outlet.querySelector('#appDemoRoleSwitch');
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
        navigate('/workspace/applications');
      };
      roleSwitch?.addEventListener('change', onRoleSwitch);

      // Delegated sorting & pagination clicks
      const onOutletClick = (e) => {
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
          renderTable();
          return;
        }

        const pageBtn = e.target.closest('[data-page]');
        if (pageBtn && !pageBtn.disabled) {
          const nextPage = Number(pageBtn.getAttribute('data-page'));
          if (!Number.isNaN(nextPage) && nextPage >= 1) {
            viewState.page = nextPage;
            renderTable();
          }
        }
      };
      outlet.addEventListener('click', onOutletClick);

      cleanups.push(() => {
        searchEl?.removeEventListener('input', onSearch);
        statusEl?.removeEventListener('change', onFilterChange);
        officerEl?.removeEventListener('change', onFilterChange);
        loanTypeEl?.removeEventListener('change', onFilterChange);
        dateEl?.removeEventListener('change', onFilterChange);
        pageSizeEl?.removeEventListener('change', onPageSize);
        resetFiltersBtn?.removeEventListener('click', onResetFilters);
        resetDemoBtn?.removeEventListener('click', onResetDemo);
        roleSwitch?.removeEventListener('change', onRoleSwitch);
        createBtn?.removeEventListener('click', onCreateAppClick);
        outlet.removeEventListener('click', onOutletClick);
      });

      return () => cleanups.forEach((fn) => fn());
    }
  );
}
