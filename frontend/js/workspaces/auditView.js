/**
 * Meridian Credit — Audit Trail & Live MySQL 8 Database Activity (#/workspace/audit)
 *
 * Role permissions (3 primary roles):
 *  - Admin        : Audit Logs + Live MySQL Database Overview + Read-Only 9-Entity Record Explorer + User/Role Governance
 *  - Manager      : Authorized Audit Logs access (Database Overview & User Management restricted to Admin)
 *  - Loan Officer : No access
 */

import { navigate } from '../core/router.js';
import { getState } from '../core/store.js';
import { isBackendModeActive } from '../core/config.js';
import { getCanonicalRoleKey } from '../services/authService.js';
import {
  DATABASE_EXPLORER_ENTITIES,
  createUserAdmin,
  fetchAuditLogs,
  fetchDatabaseExplorer,
  fetchDatabaseOverview,
  fetchUsersAdmin,
  toggleUserActiveAdmin,
} from '../services/auditService.js';
import {
  fetchIntegrityRulesAsync,
  updateIntegrityRuleAsync,
} from '../services/integrityService.js';
import { mountWorkspaceShell } from './workspaceShell.js';

function escapeHtml(str) {
  return String(str ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function formatDiffText(prevObj, nextObj) {
  const parts = [];
  if (prevObj && typeof prevObj === 'object') {
    parts.push(`Prev: ${JSON.stringify(prevObj)}`);
  }
  if (nextObj && typeof nextObj === 'object') {
    parts.push(`New: ${JSON.stringify(nextObj)}`);
  }
  return parts.join(' | ');
}

export function mountAuditView(root) {
  return mountWorkspaceShell(
    root,
    { activeNavId: 'audit', pageLabel: 'Audit & Database Activity' },
    (outlet) => {
      const auth = getState().auth;
      const roleKey = getCanonicalRoleKey(auth);
      const canViewLiveDb = roleKey === 'admin';
      const isAdmin = roleKey === 'admin';
      const backendActive = isBackendModeActive();

      if (roleKey === 'loan_officer') {
        navigate('/workspace/applications');
        return () => {};
      }

      const viewState = {
        activeTab: canViewLiveDb && backendActive ? 'db_overview' : 'audit_logs',
        eventType: 'all',
        entityId: '',
        explorerEntity: 'applications',
        explorerPage: 1,
        feedback: null,
      };

      const render = async () => {
        outlet.innerHTML = `
          <div class="ws-page-header">
            <div>
              <span class="ws-page-header__eyebrow">${isAdmin ? 'SYSTEM GOVERNANCE & TELEMETRY' : 'AUDIT LOGS'}</span>
              <div class="cluster">
                <h1 class="ws-page-header__title">${isAdmin ? 'System Governance & MySQL Activity' : 'Audit Logs'}</h1>
                <span class="app-count-badge">${backendActive ? 'Live FastAPI + MySQL 8' : 'Session Demo Mode'}</span>
              </div>
              <p class="ws-page-header__desc">
                ${
                  isAdmin
                    ? 'MySQL 8 telemetry, read-only record inspection, security audit ledger, user administration, and integrity rule configuration.'
                    : 'Chronological security and underwriting audit ledger.'
                }
              </p>
            </div>
            <div class="cluster">
              <button type="button" class="btn btn--outline btn--sm" id="audRefreshBtn">Refresh Live Data</button>
            </div>
          </div>

          ${
            isAdmin
              ? `
                <div class="dr-tabs" role="tablist" aria-label="System Governance sections">
                  <button type="button" class="dr-tab${viewState.activeTab === 'db_overview' ? ' is-active' : ''}" data-aud-tab="db_overview">
                    Live MySQL 8 Overview
                  </button>
                  <button type="button" class="dr-tab${viewState.activeTab === 'explorer' ? ' is-active' : ''}" data-aud-tab="explorer">
                    Record Explorer
                  </button>
                  <button type="button" class="dr-tab${viewState.activeTab === 'audit_logs' ? ' is-active' : ''}" data-aud-tab="audit_logs">
                    Audit Logs
                  </button>
                  <button type="button" class="dr-tab${viewState.activeTab === 'users' ? ' is-active' : ''}" data-aud-tab="users">
                    User &amp; Role Management
                  </button>
                  <button type="button" class="dr-tab${viewState.activeTab === 'integrity_rules' ? ' is-active' : ''}" data-aud-tab="integrity_rules">
                    Integrity Rules
                  </button>
                </div>
              `
              : ''
          }

          ${
            viewState.feedback
              ? `<div class="inline-feedback inline-feedback--${viewState.feedback.type}" role="status">${escapeHtml(viewState.feedback.text)}</div>`
              : ''
          }

          <div id="audTabMount">
            <article class="ws-panel"><p style="color:var(--color-text-muted); font-size:0.875rem;">Loading data…</p></article>
          </div>
        `;

        const mount = outlet.querySelector('#audTabMount');

        if (viewState.activeTab === 'db_overview' && canViewLiveDb) {
          const res = await fetchDatabaseOverview();
          if (!res.ok) {
            mount.innerHTML = `
              <section class="ws-panel">
                <div class="missing-alert" role="alert">
                  <strong>MySQL 8 Database Overview Unavailable:</strong> ${escapeHtml(res.error)}
                </div>
              </section>
            `;
          } else {
            const d = res.data;
            const c = d.counts;
            const statusEntries = Object.entries(c.applicationsByStatus || {});
            mount.innerHTML = `
              <section class="aud-kpi-grid" aria-label="Live MySQL 8 metadata">
                <article class="rep-kpi-card rep-kpi-card--accent">
                  <span class="ws-kpi-card__label">Connection Status</span>
                  <div class="rep-kpi-card__value" style="font-size:1.05rem;">${escapeHtml(d.connectionStatus)}</div>
                  <div class="rep-kpi-card__sub">Latency: ${d.queryLatencyMs} ms • DB: <code>${escapeHtml(d.databaseName)}</code></div>
                </article>
                <article class="rep-kpi-card">
                  <span class="ws-kpi-card__label">MySQL Server Version</span>
                  <div class="rep-kpi-card__value" style="font-size:1.15rem;">${escapeHtml(d.mysqlVersion)}</div>
                  <div class="rep-kpi-card__sub">Checked UTC: ${escapeHtml(d.checkedAtUtc)}</div>
                </article>
                <article class="rep-kpi-card">
                  <span class="ws-kpi-card__label">Users &amp; Applications</span>
                  <div class="rep-kpi-card__value">${c.totalUsers} / ${c.totalApplications}</div>
                  <div class="rep-kpi-card__sub">Registered users / Active loan apps</div>
                </article>
                <article class="rep-kpi-card">
                  <span class="ws-kpi-card__label">Docs / Decisions / Predictions</span>
                  <div class="rep-kpi-card__value">${c.totalUploadedDocumentFiles} / ${c.totalManagerDecisions} / ${c.totalPredictionRecords}</div>
                  <div class="rep-kpi-card__sub">${c.totalChecklistDocuments} checklist docs • ${c.totalAuditLogs} audit rows</div>
                </article>
              </section>

              <section class="ws-panel" aria-label="Applications by status in MySQL 8">
                <div class="ws-panel__header">
                  <div>
                    <h2 class="ws-panel__title">Live Applications by Status (MySQL Query)</h2>
                    <p class="ws-panel__subtitle">Real-time <code>GROUP BY status</code> counts from <code>loan_applications</code>.</p>
                  </div>
                </div>
                <div class="aud-status-chip-row">
                  ${
                    statusEntries.length === 0
                      ? '<span style="color:var(--color-text-muted); font-size:0.82rem;">No applications in database.</span>'
                      : statusEntries
                          .map(([st, cnt]) => `<span class="app-count-badge">${escapeHtml(st)}: ${cnt}</span>`)
                          .join('')
                  }
                </div>
              </section>

              <section class="ws-panel" aria-label="Recent database change activity">
                <div class="ws-panel__header">
                  <div>
                    <h2 class="ws-panel__title">Recent Database Activity &amp; Field-Level Diffs</h2>
                    <p class="ws-panel__subtitle">Live chronological <code>audit_logs</code> entries showing actor, operation, before/after state, and UTC timestamp.</p>
                  </div>
                </div>
                <div class="ws-table-wrap">
                  <table class="rep-matrix-table">
                    <thead>
                      <tr>
                        <th>Operation</th>
                        <th>Timestamp (UTC)</th>
                        <th>Actor &amp; Role</th>
                        <th>Entity &amp; Record</th>
                        <th>Summary</th>
                        <th>Before / After State</th>
                      </tr>
                    </thead>
                    <tbody>
                      ${
                        d.recentActivity.length === 0
                          ? '<tr><td colspan="6" style="text-align:center; padding:1.5rem; color:var(--color-text-muted);">No database activity logged yet.</td></tr>'
                          : d.recentActivity
                              .map((ev) => {
                                const diffTxt = formatDiffText(ev.previousValue, ev.newValue);
                                return `
                                  <tr>
                                    <td><span class="aud-op-pill aud-op-pill--${escapeHtml(ev.operationType)}">${escapeHtml(ev.operationType)}</span></td>
                                    <td style="white-space:nowrap; font-size:0.74rem;">${escapeHtml(ev.createdAt)}</td>
                                    <td style="font-size:0.76rem;"><strong>${escapeHtml(ev.actorEmail)}</strong><div style="color:var(--color-text-muted);">${escapeHtml(ev.actorRole)}</div></td>
                                    <td style="font-size:0.76rem;"><code>${escapeHtml(ev.entityType)}</code><div style="font-weight:600;">${escapeHtml(ev.entityId)}</div></td>
                                    <td style="font-size:0.78rem;">${escapeHtml(ev.summary)}</td>
                                    <td>${diffTxt ? `<div class="aud-diff-box">${escapeHtml(diffTxt)}</div>` : '<span style="color:var(--color-text-muted);">—</span>'}</td>
                                  </tr>
                                `;
                              })
                              .join('')
                      }
                    </tbody>
                  </table>
                </div>
              </section>
            `;
          }
        } else if (viewState.activeTab === 'explorer' && canViewLiveDb) {
          const res = await fetchDatabaseExplorer(viewState.explorerEntity, viewState.explorerPage, 15);
          const pillsHtml = DATABASE_EXPLORER_ENTITIES.map(
            (ent) =>
              `<button type="button" class="rep-preset-btn${ent.id === viewState.explorerEntity ? ' is-active' : ''}" data-exp-entity="${ent.id}">${escapeHtml(ent.label)}</button>`
          ).join('');

          if (!res.ok) {
            mount.innerHTML = `
              <section class="ws-panel">
                <div class="aud-entity-pills">${pillsHtml}</div>
                <div class="missing-alert" role="alert">${escapeHtml(res.error)}</div>
              </section>
            `;
          } else {
            const exp = res.data;
            const totalPages = Math.max(1, Math.ceil(exp.total / exp.pageSize));
            mount.innerHTML = `
              <section class="ws-panel" aria-label="Read-only database record explorer">
                <div class="ws-panel__header">
                  <div>
                    <h2 class="ws-panel__title">Read-Only Database Record Explorer</h2>
                    <p class="ws-panel__subtitle">Parameterized read-only inspection across 9 MySQL 8 entities. Password hashes, tokens, and secrets are strictly redacted.</p>
                  </div>
                  <span class="app-count-badge">${exp.total} rows in ${escapeHtml(exp.entity)}</span>
                </div>

                <div class="aud-entity-pills">${pillsHtml}</div>

                <div class="ws-table-wrap">
                  <table class="rep-matrix-table">
                    <thead>
                      <tr>${exp.columns.map((col) => `<th>${escapeHtml(col)}</th>`).join('')}</tr>
                    </thead>
                    <tbody>
                      ${
                        exp.rows.length === 0
                          ? `<tr><td colspan="${exp.columns.length}" style="text-align:center; padding:1.5rem; color:var(--color-text-muted);">No records found.</td></tr>`
                          : exp.rows
                              .map(
                                (r) =>
                                  `<tr>${exp.columns.map((col) => `<td>${escapeHtml(r[col])}</td>`).join('')}</tr>`
                              )
                              .join('')
                      }
                    </tbody>
                  </table>
                </div>

                <div class="app-pagination">
                  <span>Page ${exp.page} of ${totalPages} (${exp.total} total records)</span>
                  <div class="app-pagination__controls">
                    <button type="button" class="app-page-btn" data-exp-page="${exp.page - 1}" ${exp.page <= 1 ? 'disabled' : ''}>Prev</button>
                    <button type="button" class="app-page-btn" data-exp-page="${exp.page + 1}" ${exp.page >= totalPages ? 'disabled' : ''}>Next</button>
                  </div>
                </div>
              </section>
            `;
          }
        } else if (viewState.activeTab === 'users' && isAdmin) {
          const usersRes = await fetchUsersAdmin();
          if (!usersRes.ok) {
            mount.innerHTML = `<section class="ws-panel"><div class="missing-alert">${escapeHtml(usersRes.error)}</div></section>`;
          } else {
            const users = usersRes.data?.items || [];
            mount.innerHTML = `
              <section class="ws-panel" aria-label="Admin user management">
                <div class="ws-panel__header">
                  <div>
                    <h2 class="ws-panel__title">Institution User &amp; Role Administration</h2>
                    <p class="ws-panel__subtitle">Provision accounts and manage institution role assignments.</p>
                  </div>
                </div>

                <form id="audCreateUserForm" class="aud-user-form">
                  <div class="app-filter-field">
                    <label for="newUName" class="app-filter-label">Full Name</label>
                    <input type="text" id="newUName" class="app-input" required placeholder="Jane Doe">
                  </div>
                  <div class="app-filter-field">
                    <label for="newUEmail" class="app-filter-label">Email</label>
                    <input type="email" id="newUEmail" class="app-input" required placeholder="user@meridiancredit.io">
                  </div>
                  <div class="app-filter-field">
                    <label for="newURole" class="app-filter-label">Role</label>
                    <select id="newURole" class="app-select">
                      <option value="loan_officer">Loan Officer</option>
                      <option value="manager">Manager</option>
                      <option value="admin">Admin</option>
                    </select>
                  </div>
                  <div class="app-filter-field">
                    <label for="newUPass" class="app-filter-label">Password (12+ chars)</label>
                    <input type="password" id="newUPass" class="app-input" minlength="12" required placeholder="Strong passphrase">
                  </div>
                  <button type="submit" class="btn btn--primary btn--sm" style="height:38px;">Create User</button>
                </form>

                <div class="ws-table-wrap">
                  <table class="rep-matrix-table">
                    <thead>
                      <tr>
                        <th>ID</th>
                        <th>Full Name</th>
                        <th>Email</th>
                        <th>Role</th>
                        <th>Status</th>
                        <th>Action</th>
                      </tr>
                    </thead>
                    <tbody>
                      ${users
                        .map(
                          (u) => `
                          <tr>
                            <td>${u.userId}</td>
                            <td style="font-weight:600;">${escapeHtml(u.fullName)}</td>
                            <td>${escapeHtml(u.email)}</td>
                            <td><span class="app-count-badge">${escapeHtml(u.roleDisplayName)}</span></td>
                            <td>${u.isActive ? 'Active' : 'Inactive'}</td>
                            <td>
                              <button type="button" class="ws-row-action" data-toggle-user="${u.userId}" data-next-active="${String(!u.isActive)}">
                                ${u.isActive ? 'Deactivate' : 'Activate'}
                              </button>
                            </td>
                          </tr>
                        `
                        )
                        .join('')}
                    </tbody>
                  </table>
                </div>
              </section>
            `;
          }
        } else if (viewState.activeTab === 'integrity_rules' && isAdmin) {
          const rulesRes = await fetchIntegrityRulesAsync();
          if (!rulesRes.ok) {
            mount.innerHTML = `<section class="ws-panel"><div class="missing-alert">${escapeHtml(rulesRes.error)}</div></section>`;
          } else {
            const rules = rulesRes.items || [];
            mount.innerHTML = `
              <section class="ws-panel" aria-label="Integrity rule configuration">
                <div class="ws-panel__header">
                  <div>
                    <h2 class="ws-panel__title">Integrity Rule &amp; Lookback Window Configuration</h2>
                    <p class="ws-panel__subtitle">Enable or disable deterministic screening rules and adjust rolling lookback windows (days).</p>
                  </div>
                  <span class="app-count-badge">${rules.length} Rules</span>
                </div>

                <div class="ws-table-wrap">
                  <table class="rep-matrix-table">
                    <thead>
                      <tr>
                        <th>Rule ID</th>
                        <th>Category</th>
                        <th>Severity</th>
                        <th>Status</th>
                        <th>Lookback Window (Days)</th>
                        <th>Action</th>
                      </tr>
                    </thead>
                    <tbody>
                      ${rules
                        .map(
                          (r) => `
                          <tr data-rule-row="${escapeHtml(r.rule_id)}">
                            <td><code>${escapeHtml(r.rule_id)}</code></td>
                            <td>${escapeHtml(r.category)}</td>
                            <td><span class="app-count-badge">${escapeHtml(r.severity)}</span></td>
                            <td>
                              <select class="doc-status-select" data-rule-enabled="${escapeHtml(r.rule_id)}" aria-label="Enabled state for ${escapeHtml(r.rule_id)}">
                                <option value="true" ${r.is_enabled ? 'selected' : ''}>Enabled</option>
                                <option value="false" ${!r.is_enabled ? 'selected' : ''}>Disabled</option>
                              </select>
                            </td>
                            <td>
                              <input
                                type="number"
                                class="app-input"
                                style="width: 96px; height: 32px;"
                                min="1"
                                max="365"
                                value="${r.window_days != null ? escapeHtml(r.window_days) : 30}"
                                data-rule-window="${escapeHtml(r.rule_id)}"
                                aria-label="Lookback days for ${escapeHtml(r.rule_id)}"
                              >
                            </td>
                            <td>
                              <button type="button" class="ws-row-action" data-save-rule="${escapeHtml(r.rule_id)}">Save</button>
                            </td>
                          </tr>
                        `
                        )
                        .join('')}
                    </tbody>
                  </table>
                </div>
              </section>
            `;
          }
        } else {
          // Audit Logs tab
          const logRes = await fetchAuditLogs({
            eventType: viewState.eventType,
            entityId: viewState.entityId,
            limit: 100,
          });
          const items = logRes.data?.items || [];
          mount.innerHTML = `
            <section class="ws-panel" aria-label="Audit Trail Table">
              <div class="ws-panel__header">
                <div>
                  <h2 class="ws-panel__title">System &amp; Underwriting Audit Trail</h2>
                  <p class="ws-panel__subtitle">${
                    backendActive
                      ? 'Append-only MySQL 8 audit_logs entries.'
                      : 'Session-only audit preview (connect FastAPI + MySQL 8 for persistent immutable ledger).'
                  }</p>
                </div>
              </div>

              <div class="app-filters aud-log-filters">
                <div class="app-filter-field">
                  <label for="audEntitySearch" class="app-filter-label">Filter by Application / Entity ID</label>
                  <input type="search" id="audEntitySearch" class="app-input" value="${escapeHtml(viewState.entityId)}" placeholder="e.g. MC-2026-1047">
                </div>
                <div class="app-filter-field">
                  <label for="audEventSelect" class="app-filter-label">Event Type</label>
                  <select id="audEventSelect" class="app-select">
                    <option value="all">All Event Types</option>
                    <option value="APPLICATION_CREATED" ${viewState.eventType === 'APPLICATION_CREATED' ? 'selected' : ''}>Application Created</option>
                    <option value="FINANCIAL_PROFILE_UPDATED" ${viewState.eventType === 'FINANCIAL_PROFILE_UPDATED' ? 'selected' : ''}>Financial Updated</option>
                    <option value="OFFICER_ASSIGNED" ${viewState.eventType === 'OFFICER_ASSIGNED' ? 'selected' : ''}>Officer Assigned</option>
                    <option value="DOCUMENT_VERIFICATION_UPDATED" ${viewState.eventType === 'DOCUMENT_VERIFICATION_UPDATED' ? 'selected' : ''}>Document Verification</option>
                    <option value="DECISION_APPROVED" ${viewState.eventType === 'DECISION_APPROVED' ? 'selected' : ''}>Decision Approved</option>
                    <option value="DECISION_REJECTED" ${viewState.eventType === 'DECISION_REJECTED' ? 'selected' : ''}>Decision Rejected</option>
                    <option value="DECISION_RETURNED" ${viewState.eventType === 'DECISION_RETURNED' ? 'selected' : ''}>Decision Returned</option>
                    <option value="AUTH_LOGIN_SUCCESS" ${viewState.eventType === 'AUTH_LOGIN_SUCCESS' ? 'selected' : ''}>Login Success</option>
                  </select>
                </div>
                <button type="button" class="btn btn--outline btn--sm" id="audApplyFilterBtn" style="height:38px;">Filter</button>
              </div>

              <div class="ws-table-wrap">
                <table class="rep-matrix-table">
                  <thead>
                    <tr>
                      <th>Event</th>
                      <th>Entity</th>
                      <th>Actor &amp; Role</th>
                      <th>Summary &amp; Diff</th>
                      <th>Timestamp</th>
                    </tr>
                  </thead>
                  <tbody>
                    ${
                      items.length === 0
                        ? '<tr><td colspan="5" style="text-align:center; padding:1.5rem; color:var(--color-text-muted);">No audit records match the active filter.</td></tr>'
                        : items
                            .map((ev) => {
                              const diff = formatDiffText(ev.previousState, ev.newState);
                              return `
                                <tr>
                                  <td><span class="app-count-badge">${escapeHtml(ev.eventType)}</span></td>
                                  <td><strong>${escapeHtml(ev.entityId)}</strong><div style="font-size:0.72rem; color:var(--color-text-muted);">${escapeHtml(ev.entityType)}</div></td>
                                  <td style="font-size:0.77rem;"><strong>${escapeHtml(ev.actorEmail || 'system')}</strong><div style="color:var(--color-text-muted);">${escapeHtml(ev.actorRole || 'system')}</div></td>
                                  <td>
                                    <div>${escapeHtml(ev.summary)}</div>
                                    ${diff ? `<div class="aud-diff-box" style="margin-top:4px;">${escapeHtml(diff)}</div>` : ''}
                                  </td>
                                  <td style="white-space:nowrap; font-size:0.74rem; color:var(--color-text-secondary);">${escapeHtml(ev.createdAt)}</td>
                                </tr>
                              `;
                            })
                            .join('')
                    }
                  </tbody>
                </table>
              </div>
            </section>
          `;
        }
      };

      const onOutletClick = async (e) => {
        const tabBtn = e.target.closest('[data-aud-tab]');
        if (tabBtn) {
          viewState.activeTab = tabBtn.getAttribute('data-aud-tab');
          viewState.feedback = null;
          render();
          return;
        }
        if (e.target.closest('#audRefreshBtn')) {
          viewState.feedback = null;
          render();
          return;
        }
        const entBtn = e.target.closest('[data-exp-entity]');
        if (entBtn) {
          viewState.explorerEntity = entBtn.getAttribute('data-exp-entity');
          viewState.explorerPage = 1;
          render();
          return;
        }
        const pageBtn = e.target.closest('[data-exp-page]');
        if (pageBtn && !pageBtn.disabled) {
          viewState.explorerPage = Number(pageBtn.getAttribute('data-exp-page')) || 1;
          render();
          return;
        }
        if (e.target.closest('#audApplyFilterBtn')) {
          viewState.entityId = outlet.querySelector('#audEntitySearch')?.value || '';
          viewState.eventType = outlet.querySelector('#audEventSelect')?.value || 'all';
          render();
          return;
        }
        const toggleBtn = e.target.closest('[data-toggle-user]');
        if (toggleBtn) {
          const uid = Number(toggleBtn.getAttribute('data-toggle-user'));
          const nextActive = toggleBtn.getAttribute('data-next-active') === 'true';
          const res = await toggleUserActiveAdmin(uid, nextActive);
          viewState.feedback = res.ok
            ? { type: 'success', text: `Updated user #${uid} active status to ${nextActive}.` }
            : { type: 'error', text: res.error || 'Failed updating user.' };
          render();
          return;
        }
        const saveRuleBtn = e.target.closest('[data-save-rule]');
        if (saveRuleBtn) {
          const ruleId = saveRuleBtn.getAttribute('data-save-rule');
          const enabledVal = outlet.querySelector(`[data-rule-enabled="${ruleId}"]`)?.value === 'true';
          const windowDays = Number(outlet.querySelector(`[data-rule-window="${ruleId}"]`)?.value || 30);
          const res = await updateIntegrityRuleAsync(ruleId, {
            is_enabled: enabledVal,
            window_days: windowDays,
          });
          viewState.feedback = res.ok
            ? { type: 'success', text: `Updated integrity rule ${ruleId} (enabled=${enabledVal}, window=${windowDays}d).` }
            : { type: 'error', text: res.error || 'Failed updating integrity rule.' };
          render();
        }
      };

      const onOutletSubmit = async (e) => {
        if (e.target.id === 'audCreateUserForm') {
          e.preventDefault();
          const res = await createUserAdmin({
            full_name: outlet.querySelector('#newUName')?.value.trim(),
            email: outlet.querySelector('#newUEmail')?.value.trim(),
            role_key: outlet.querySelector('#newURole')?.value,
            password: outlet.querySelector('#newUPass')?.value,
          });
          viewState.feedback = res.ok
            ? { type: 'success', text: `Created user ${res.data.user.email} (${res.data.user.role}).` }
            : { type: 'error', text: res.error || 'Failed creating user.' };
          render();
        }
      };

      outlet.addEventListener('click', onOutletClick);
      outlet.addEventListener('submit', onOutletSubmit);
      render();

      return () => {
        outlet.removeEventListener('click', onOutletClick);
        outlet.removeEventListener('submit', onOutletSubmit);
      };
    }
  );
}
