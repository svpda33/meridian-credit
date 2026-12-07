/**
 * Meridian Credit — Compact Application Integrity Panel Component
 * Shared by Application Details (#/workspace/applications/:id) and Manager Decision Dossier
 * (#/workspace/decision-review/:id). Displays transparent deterministic status, findings,
 * evidence references, reviewer comments, resolution history, and role-aware actions.
 */

import {
  markIntegrityFalsePositiveAsync,
  reopenIntegrityFindingAsync,
  resolveIntegrityFindingAsync,
  reviewIntegrityFindingAsync,
  runApplicationIntegrityCheckAsync,
} from '../services/integrityService.js';

function escapeHtml(str) {
  return String(str ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function formatTs(iso) {
  if (!iso) return 'Not yet scanned';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString('en-GB', {
    day: '2-digit',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  });
}

function severityPillClass(sev) {
  if (sev === 'High') return 'int-pill int-pill--high';
  if (sev === 'Medium') return 'int-pill int-pill--medium';
  if (sev === 'Low') return 'int-pill int-pill--low';
  return 'int-pill int-pill--info';
}

function statusPillClass(st) {
  if (st === 'Resolved' || st === 'False Positive') return 'int-pill int-pill--resolved';
  if (st === 'Under Review') return 'int-pill int-pill--medium';
  if (st === 'Unable to Verify') return 'int-pill int-pill--info';
  return 'int-pill int-pill--open';
}

function overallBadgeClass(st) {
  if (st === 'Review Required') return 'int-pill int-pill--high';
  if (st === 'No Issue Detected') return 'int-pill int-pill--resolved';
  return 'int-pill int-pill--info';
}

function formatEvidenceList(ev) {
  if (!ev || typeof ev !== 'object') return 'No evidence payload recorded.';
  return Object.entries(ev)
    .map(([k, v]) => {
      const display = Array.isArray(v)
        ? v.map((item) => (typeof item === 'object' ? JSON.stringify(item) : String(item))).join(', ')
        : typeof v === 'object' && v !== null
          ? JSON.stringify(v)
          : String(v);
      return `<div><strong>${escapeHtml(k)}:</strong> <code>${escapeHtml(display)}</code></div>`;
    })
    .join('');
}

export function renderIntegrityPanelMarkup({
  integrityData,
  loading = false,
  error = null,
  activeAction = null, // { findingId, mode: 'review'|'resolve'|'false_positive'|'reopen' }
  canRunCheck = false,
  canReview = false,
  canReopen = false,
  compactHeading = 'Application Integrity',
}) {
  const status = integrityData?.overallStatus || 'Check Not Performed';
  const counts = integrityData?.counts || {
    total: 0,
    open: 0,
    resolved: 0,
    bySeverity: { High: 0, Medium: 0, Low: 0, Informational: 0 },
  };
  const bySev = counts.bySeverity || { High: 0, Medium: 0, Low: 0, Informational: 0 };
  const findings = integrityData?.findings || [];
  const unavailableChecks = integrityData?.unavailableChecks || [];

  return `
    <section class="ws-panel" id="sec-integrity" aria-labelledby="sec-integrity-title">
      <div class="ws-panel__header">
        <div>
          <h2 id="sec-integrity-title" class="ws-panel__title">${escapeHtml(compactHeading)}</h2>
          <p class="ws-panel__subtitle">
            Deterministic consistency &amp; duplication screening (anomalies require human verification — never treated as proven fraud).
          </p>
        </div>
        <div class="cluster" style="gap: 0.5rem;">
          <span class="${overallBadgeClass(status)}" id="integrityOverallBadge">${escapeHtml(status)}</span>
          ${
            canRunCheck
              ? `<button type="button" class="btn btn--primary btn--sm" id="runIntegrityCheckBtn" ${loading ? 'disabled' : ''}>
                  ${loading ? 'Running 17 Integrity Rules...' : 'Run Integrity Check (17 Rules)'}
                </button>`
              : ''
          }
        </div>
      </div>

      ${error ? `<div class="inline-feedback inline-feedback--error" role="alert" style="margin-bottom: 0.75rem;">${escapeHtml(error)}</div>` : ''}

      <div class="int-summary-strip">
        <div class="int-summary-cell">
          <span class="int-summary-cell__label">Open Findings</span>
          <span class="int-summary-cell__value" id="intOpenCount">${counts.open}</span>
        </div>
        <div class="int-summary-cell">
          <span class="int-summary-cell__label">Resolved / FP</span>
          <span class="int-summary-cell__value" id="intResolvedCount">${counts.resolved}</span>
        </div>
        <div class="int-summary-cell">
          <span class="int-summary-cell__label">Open by Severity</span>
          <span class="int-summary-cell__value" style="font-size: 0.82rem;">
            H:${bySev.High} • M:${bySev.Medium} • L:${bySev.Low} • I:${bySev.Informational}
          </span>
        </div>
        <div class="int-summary-cell">
          <span class="int-summary-cell__label">Last Scan</span>
          <span class="int-summary-cell__value" style="font-size: 0.82rem;">${escapeHtml(formatTs(integrityData?.lastScanAt))}</span>
        </div>
      </div>

      ${
        unavailableChecks.length > 0
          ? `<div class="int-unavailable-note" role="note">
              <strong>Unavailable Checks:</strong> ${unavailableChecks.map(escapeHtml).join(' ')}
            </div>`
          : ''
      }

      ${
        !integrityData?.checkPerformed
          ? `<p style="margin-top: 0.75rem; font-size: 0.84rem; color: var(--color-text-secondary);">
              Check not yet performed for this application. Run an integrity check to evaluate duplicate records, SHA-256 documents, financial consistency, employment alignment, and submission patterns.
            </p>`
          : findings.length === 0
            ? `<p style="margin-top: 0.75rem; font-size: 0.84rem; color: var(--color-text-secondary);">
                No integrity issues detected across ${integrityData.rulesEvaluated || 0} evaluated rules.
              </p>`
            : `
              <div class="int-findings-list">
                ${findings
                  .map((f) => {
                    const isOpen = f.status === 'Open' || f.status === 'Under Review' || f.status === 'Unable to Verify';
                    const isResolved = f.status === 'Resolved' || f.status === 'False Positive';
                    const isEditingThis = activeAction && String(activeAction.findingId) === String(f.findingId);
                    return `
                      <article class="int-finding-card" data-finding-code="${escapeHtml(f.findingCode)}">
                        <div class="int-finding-card__head">
                          <div class="cluster" style="gap: 0.4rem; flex-wrap: wrap;">
                            <span class="${severityPillClass(f.severity)}">${escapeHtml(f.severity)}</span>
                            <span class="${statusPillClass(f.status)}">${escapeHtml(f.status)}</span>
                            <span class="app-count-badge">${escapeHtml(f.findingCode)}</span>
                            <span style="font-size: 0.74rem; color: var(--color-text-muted);">${escapeHtml(f.category)} • ${escapeHtml(f.classification)}</span>
                          </div>
                          <span style="font-size: 0.73rem; color: var(--color-text-muted);">Rule: <code>${escapeHtml(f.ruleId)}</code></span>
                        </div>

                        <h3 class="int-finding-card__title">${escapeHtml(f.title)}</h3>
                        <p class="int-finding-card__desc">${escapeHtml(f.explanation)}</p>

                        ${
                          f.reviewerComments
                            ? `<div class="int-finding-meta"><strong>Reviewer Comment:</strong> ${escapeHtml(f.reviewerComments)}</div>`
                            : ''
                        }
                        ${
                          f.resolutionReason
                            ? `<div class="int-finding-meta"><strong>Resolution Reason (${escapeHtml(f.resolvedByName || 'Reviewer')}):</strong> ${escapeHtml(f.resolutionReason)}</div>`
                            : ''
                        }

                        <div class="int-finding-card__actions">
                          <details class="int-evidence-details">
                            <summary>View Evidence</summary>
                            <div class="int-evidence-box">
                              ${formatEvidenceList(f.evidence)}
                              ${
                                f.reviews && f.reviews.length > 0
                                  ? `<div style="margin-top: 0.45rem; padding-top: 0.45rem; border-top: 1px solid var(--color-border-subtle);">
                                      <strong>Review History (${f.reviews.length}):</strong>
                                      ${f.reviews
                                        .map(
                                          (r) =>
                                            `<div style="font-size: 0.74rem; margin-top: 0.2rem;">• [${escapeHtml(r.action)}] ${escapeHtml(r.actorName)} (${escapeHtml(r.actorRole)}) — ${escapeHtml(r.resolutionReason || r.comment || r.newStatus)} (${escapeHtml(formatTs(r.createdAt))})</div>`
                                        )
                                        .join('')}
                                    </div>`
                                  : ''
                              }
                            </div>
                          </details>

                          <div class="cluster" style="gap: 0.4rem; flex-wrap: wrap;">
                            ${
                              canReview && isOpen
                                ? `
                                  <button type="button" class="btn btn--outline btn--sm" data-int-action="review" data-finding-id="${f.findingId}">Review / Comment</button>
                                  <button type="button" class="btn btn--primary btn--sm" data-int-action="resolve" data-finding-id="${f.findingId}">Resolve</button>
                                  <button type="button" class="btn btn--ghost btn--sm" data-int-action="false_positive" data-finding-id="${f.findingId}">False Positive</button>
                                `
                                : ''
                            }
                            ${
                              canReopen && isResolved
                                ? `<button type="button" class="btn btn--outline btn--sm" data-int-action="reopen" data-finding-id="${f.findingId}">Reopen Finding</button>`
                                : ''
                            }
                          </div>
                        </div>

                        ${
                          isEditingThis
                            ? `
                              <form class="int-action-form" data-int-submit-form data-finding-id="${f.findingId}" data-mode="${activeAction.mode}">
                                ${
                                  activeAction.mode === 'review'
                                    ? `
                                      <label class="app-filter-label">Review Status</label>
                                      <select class="app-select" name="review_status">
                                        <option value="Under Review">Under Review</option>
                                        <option value="Unable to Verify">Unable to Verify</option>
                                      </select>
                                      <label class="app-filter-label">Reviewer Comment (min 4 chars)</label>
                                      <textarea class="app-textarea" name="comment" required minlength="4" placeholder="Document verification findings or follow-up needed..."></textarea>
                                    `
                                    : `
                                      <label class="app-filter-label">
                                        ${
                                          activeAction.mode === 'resolve'
                                            ? 'Resolution Reason (min 8 chars)'
                                            : activeAction.mode === 'false_positive'
                                              ? 'False Positive Justification (min 8 chars)'
                                              : 'Reopen Reason (min 8 chars)'
                                        }
                                      </label>
                                      <textarea class="app-textarea" name="resolution_reason" required minlength="8" placeholder="Provide clear documented justification..."></textarea>
                                    `
                                }
                                <div class="cluster" style="gap: 0.5rem;">
                                  <button type="submit" class="btn btn--primary btn--sm">Save</button>
                                  <button type="button" class="btn btn--ghost btn--sm" data-int-cancel>Cancel</button>
                                </div>
                              </form>
                            `
                            : ''
                        }
                      </article>
                    `;
                  })
                  .join('')}
              </div>
            `
      }
    </section>
  `;
}

export function bindIntegrityPanelEvents({
  container,
  appCode,
  state, // { data, loading, error, activeAction }
  onUpdate,
  onFeedback,
}) {
  container.querySelector('#runIntegrityCheckBtn')?.addEventListener('click', async () => {
    if (state.loading) return;
    state.loading = true;
    state.error = null;
    onUpdate();

    const res = await runApplicationIntegrityCheckAsync(appCode);
    state.loading = false;
    if (!res.ok) {
      state.error = res.error;
      onFeedback?.({ type: 'error', text: res.error });
    } else {
      state.data = res.data;
      state.activeAction = null;
      onFeedback?.({
        type: 'success',
        text: `Integrity check completed: ${res.data.overallStatus} (${res.data.counts.open} open finding(s)).`,
      });
    }
    onUpdate();
  });

  container.querySelectorAll('[data-int-action]').forEach((btn) => {
    btn.addEventListener('click', () => {
      state.activeAction = {
        findingId: btn.getAttribute('data-finding-id'),
        mode: btn.getAttribute('data-int-action'),
      };
      state.error = null;
      onUpdate();
    });
  });

  container.querySelectorAll('[data-int-cancel]').forEach((btn) => {
    btn.addEventListener('click', () => {
      state.activeAction = null;
      onUpdate();
    });
  });

  container.querySelectorAll('[data-int-submit-form]').forEach((form) => {
    form.addEventListener('submit', async (ev) => {
      ev.preventDefault();
      const findingId = form.getAttribute('data-finding-id');
      const mode = form.getAttribute('data-mode');

      let res;
      if (mode === 'review') {
        const statusVal = form.querySelector('[name="review_status"]')?.value;
        const comment = form.querySelector('[name="comment"]')?.value?.trim() || '';
        res = await reviewIntegrityFindingAsync(findingId, {
          status: statusVal,
          comment,
          assign_to_me: true,
        });
      } else {
        const reason = form.querySelector('[name="resolution_reason"]')?.value?.trim() || '';
        if (mode === 'resolve') {
          res = await resolveIntegrityFindingAsync(findingId, { resolution_reason: reason });
        } else if (mode === 'false_positive') {
          res = await markIntegrityFalsePositiveAsync(findingId, { resolution_reason: reason });
        } else {
          res = await reopenIntegrityFindingAsync(findingId, { resolution_reason: reason });
        }
      }

      if (!res.ok) {
        state.error = res.error;
        onFeedback?.({ type: 'error', text: res.error });
        onUpdate();
        return;
      }

      state.activeAction = null;
      state.error = null;
      // Reload fresh summary from MySQL 8
      const { fetchApplicationIntegrityAsync } = await import('../services/integrityService.js');
      const refreshed = await fetchApplicationIntegrityAsync(appCode);
      if (refreshed.ok) state.data = refreshed.data;
      onFeedback?.({ type: 'success', text: `Updated integrity finding ${res.finding.findingCode} (${res.finding.status}).` });
      onUpdate();
    });
  });
}
