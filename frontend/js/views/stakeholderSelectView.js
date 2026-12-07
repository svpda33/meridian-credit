/**
 * Meridian Credit — Stakeholder Selection Screen (#/get-started)
 *
 * Compact institutional role entry for local demonstration:
 *   Landing Page -> Get Started -> Stakeholder Selection -> Selected Workspace
 *
 * Security:
 *  - In FastAPI + MySQL 8 mode, invokes backend-controlled `POST /api/v1/auth/demo-entry`
 *    (strictly guarded by `ALLOW_DEMO_SEED=true` and non-production environment).
 *  - Issues a genuine revocable MySQL UserSession, HttpOnly refresh cookie, signed HS256 JWT,
 *    and records `AUTH_DEMO_ROLE_ENTRY` in `audit_logs`.
 *  - Never alters permissions client-side and never exposes passwords or secrets.
 */

import { navigate } from '../core/router.js';
import { isBackendModeActive } from '../core/config.js';
import { saveDemoAuthSession } from '../core/store.js';
import {
  enterDemoStakeholderWithBackend,
  fetchDemoStakeholders,
} from '../services/authService.js';
import { renderMeridianSymbol, renderIcon } from '../components/brand.js';

const DEFAULT_STAKEHOLDERS = [
  {
    role_key: 'admin',
    role_label: 'System Admin',
    email: 'admin@meridiancredit.io',
    full_name: 'Kiran Deshmukh',
    demo_role: 'System Admin',
  },
  {
    role_key: 'loan_officer',
    role_label: 'Loan Officer',
    email: 'ananya.rao@meridiancredit.io',
    full_name: 'Ananya Rao',
    demo_role: 'Loan Officer',
  },
  {
    role_key: 'manager',
    role_label: 'Credit Manager',
    email: 'manager@meridiancredit.io',
    full_name: 'Shiva Prasad',
    demo_role: 'Credit Manager',
  },
];

function getLandingWorkspaceForRole(roleKey) {
  if (roleKey === 'admin') return '/workspace/audit';
  if (roleKey === 'loan_officer') return '/workspace/applications';
  return '/workspace/overview';
}

export function mountStakeholderSelectView(root) {
  let isDisposed = false;
  let isBusy = false;
  let errorMsg = '';
  let demoEnabled = true;
  let stakeholders = [...DEFAULT_STAKEHOLDERS];
  const backendActive = isBackendModeActive();

  const render = () => {
    if (isDisposed) return;

    root.innerHTML = `
      <div class="portal-shell">
        <header class="portal-topbar">
          <div class="portal-topbar__stripe" aria-hidden="true"></div>
          <div class="portal-topbar__main">
            <div class="container portal-topbar__inner">
              <div class="portal-topbar__brand-group">
                <a href="#/" class="portal-topbar__ribbon" data-route="/" aria-label="Meridian Credit Home">
                  ${renderMeridianSymbol('portal-topbar__symbol')}
                  <span class="portal-topbar__brand-name">MERIDIAN CREDIT</span>
                </a>
                <span class="portal-topbar__divider" aria-hidden="true"></span>
                <span class="portal-topbar__portal-label">
                  <strong>stakeholder</strong> <span>WORKSPACE</span>
                </span>
              </div>

              <nav class="portal-topbar__nav" aria-label="Portal navigation">
                <a href="#/" class="portal-topbar__back-btn" data-route="/">
                  ${renderIcon('arrowLeft')}
                  <span>Back to Home</span>
                </a>
              </nav>
            </div>
          </div>
        </header>

        <main id="main-content" class="stakeholder-main">
          <section class="stakeholder-card" aria-labelledby="stakeholder-heading">
            <div class="stakeholder-card__header">
              <span class="login-card__eyebrow">MERIDIAN CREDIT</span>
              <h1 id="stakeholder-heading" class="stakeholder-card__title">Select Stakeholder</h1>
              <p class="stakeholder-card__subtitle">
                Choose a workspace role to begin.
              </p>
            </div>

            ${
              errorMsg
                ? `<div class="inline-feedback inline-feedback--error" role="alert" style="margin-bottom: 0.9rem;">${errorMsg}</div>`
                : ''
            }

            ${
              !demoEnabled
                ? `
                  <div class="inline-feedback inline-feedback--error" role="alert">
                    Direct stakeholder demo entry is disabled by server configuration.
                  </div>
                `
                : `
                  <div class="stakeholder-list" role="list">
                    ${stakeholders
                      .map(
                        (item) => `
                          <button
                            type="button"
                            class="stakeholder-option"
                            data-stakeholder-role="${item.role_key}"
                            ${isBusy ? 'disabled' : ''}
                          >
                            <span class="stakeholder-option__main">
                              <span class="stakeholder-option__role">${item.role_label}</span>
                              <span class="stakeholder-option__identity">${item.email}</span>
                            </span>
                            <span class="stakeholder-option__arrow" aria-hidden="true">→</span>
                          </button>
                        `
                      )
                      .join('')}
                  </div>
                `
            }

            <div class="stakeholder-card__footer">
              <div>
                ${
                  backendActive
                    ? 'Authenticated via FastAPI JWT &amp; MySQL 8 session audit.'
                    : 'Local preview mode • Start FastAPI backend for MySQL 8 persistence.'
                }
              </div>
              <div style="margin-top: 0.45rem;">
                <a href="#/login" data-route="/login" style="color: var(--color-primary); font-weight: 600; text-decoration: none;">
                  Sign in with Email &amp; Password &rarr;
                </a>
              </div>
            </div>
          </section>
        </main>
      </div>
    `;

    root.querySelectorAll('[data-route]').forEach((el) => {
      el.addEventListener('click', (e) => {
        e.preventDefault();
        navigate(el.getAttribute('data-route'));
      });
    });

    root.querySelectorAll('[data-stakeholder-role]').forEach((btn) => {
      btn.addEventListener('click', async () => {
        if (isBusy) return;
        const roleKey = btn.getAttribute('data-stakeholder-role');
        isBusy = true;
        errorMsg = '';
        btn.classList.add('is-loading');
        root.querySelectorAll('[data-stakeholder-role]').forEach((b) => {
          b.disabled = true;
        });

        if (backendActive) {
          const result = await enterDemoStakeholderWithBackend(roleKey);
          if (isDisposed) return;
          if (!result.ok) {
            isBusy = false;
            errorMsg = result.error || 'Could not start stakeholder session.';
            render();
            return;
          }
          navigate(getLandingWorkspaceForRole(roleKey));
          return;
        }

        const chosen = DEFAULT_STAKEHOLDERS.find((s) => s.role_key === roleKey);
        if (chosen) {
          saveDemoAuthSession({
            authenticated: true,
            user: { email: chosen.email, name: chosen.full_name },
            role: chosen.demo_role,
          });
          navigate(getLandingWorkspaceForRole(roleKey));
        }
      });
    });
  };

  render();

  if (backendActive) {
    fetchDemoStakeholders().then((res) => {
      if (isDisposed) return;
      if (res.ok) {
        demoEnabled = res.enabled;
        if (!demoEnabled) {
          navigate('/login');
          return;
        }
        if (res.stakeholders.length > 0) {
          stakeholders = res.stakeholders;
        }
      } else {
        errorMsg = res.error || 'Unable to reach FastAPI authentication service.';
      }
      render();
    });
  }

  return () => {
    isDisposed = true;
  };
}
