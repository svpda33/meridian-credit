/**
 * Meridian Credit — SPA Entrypoint
 * Routes:
 *  - /                               : Approved Landing Page
 *  - /login, /get-started            : Approved Employee Portal Login Page
 *  - /workspace/overview             : Stage 1 — Authenticated Employee Overview Dashboard
 *  - /workspace/applications         : Stage 2 — Applications Registry
 *  - /workspace/applications/:id     : Stage 2 — Application Details Dossier & Workflow
 *  - /workspace/decision-review      : Stage 3 — Manager Decision Review Queue
 *  - /workspace/decision-review/:id  : Stage 3 — Decision Review Dossier & Workflow
 *  - /workspace/reports              : Stage 4 — Reports & Analytics
 *  - /workspace/audit                : Planned next-stage section stub (inside workspace shell)
 */

import { getState, setState } from './core/store.js';
import { registerRoute, setFallbackRoute, startRouter, getCurrentPath, navigate } from './core/router.js';
import { isBackendModeActive } from './core/config.js';
import { getCanonicalRoleKey, restoreVerifiedSession } from './services/authService.js';
import { mountLandingView } from './views/landingView.js';
import { mountLoginView } from './views/loginView.js';
import { mountStakeholderSelectView } from './views/stakeholderSelectView.js';
import { mountOverviewDashboard } from './workspaces/overviewView.js';
import { mountApplicationsView } from './workspaces/applicationsView.js';
import { mountNewApplicationView } from './workspaces/newApplicationView.js';
import { mountApplicationDetailView } from './workspaces/applicationDetailView.js';
import { mountDecisionReviewView } from './workspaces/decisionReviewView.js';
import { mountDecisionDossierView } from './workspaces/decisionDossierView.js';
import { mountReportsView } from './workspaces/reportsView.js';
import { mountAuditView } from './workspaces/auditView.js';

let activeCleanup = null;

function renderView(mountFn) {
  if (typeof activeCleanup === 'function') {
    activeCleanup();
    activeCleanup = null;
  }
  const cleanup = mountFn();
  if (typeof cleanup === 'function') {
    activeCleanup = cleanup;
  }
}

function requireDemoSession() {
  if (!getState().auth.authenticated) {
    navigate('/get-started');
    return false;
  }
  return true;
}

function requireEmployeeRole() {
  return requireDemoSession();
}

function requireLoanOfficerRole() {
  if (!requireDemoSession()) return false;
  const rk = getCanonicalRoleKey(getState().auth);
  if (rk !== 'loan_officer') {
    navigate('/workspace/applications');
    return false;
  }
  return true;
}

function requireAuditRole() {
  if (!requireDemoSession()) return false;
  const rk = getCanonicalRoleKey(getState().auth);
  if (rk === 'loan_officer') {
    navigate('/workspace/overview');
    return false;
  }
  return true;
}

async function bootstrap() {
  const root = document.querySelector('[data-app-root]');
  if (!root) return;

  if (isBackendModeActive()) {
    await restoreVerifiedSession();
  }

  registerRoute('/', {
    render: () => {
      document.title = 'Meridian Credit | Smarter Credit Decisions';
      renderView(() => mountLandingView(root));
    },
  });

  registerRoute('/login', {
    render: () => {
      document.title = 'Employee Login | Meridian Credit';
      renderView(() => mountLoginView(root));
    },
  });

  registerRoute('/get-started', {
    render: () => {
      document.title = 'Select Stakeholder | Meridian Credit';
      renderView(() => mountStakeholderSelectView(root));
    },
  });

  registerRoute('/workspace', {
    guard: requireDemoSession,
    render: () => {
      const rk = getCanonicalRoleKey(getState().auth);
      navigate(rk === 'admin' ? '/workspace/audit' : rk === 'loan_officer' ? '/workspace/applications' : '/workspace/overview');
    },
  });

  registerRoute('/workspace/overview', {
    guard: requireEmployeeRole,
    render: () => {
      document.title = 'Overview Dashboard | Meridian Credit';
      renderView(() => mountOverviewDashboard(root));
    },
  });

  registerRoute('/workspace/applications', {
    guard: requireDemoSession,
    render: () => {
      document.title = 'Applications Registry | Meridian Credit';
      renderView(() => mountApplicationsView(root));
    },
  });

  registerRoute('/workspace/applications/new', {
    guard: requireLoanOfficerRole,
    render: () => {
      document.title = 'New Loan Application | Meridian Credit';
      renderView(() => mountNewApplicationView(root));
    },
  });

  registerRoute('/workspace/applications/:id', {
    guard: requireDemoSession,
    render: (ctx) => {
      const appId = ctx?.params?.id || '';
      document.title = appId
        ? `${appId} — Application Details | Meridian Credit`
        : 'Application Details | Meridian Credit';
      renderView(() => mountApplicationDetailView(root, appId));
    },
  });

  registerRoute('/workspace/decision-review', {
    guard: requireEmployeeRole,
    render: () => {
      document.title = 'Decision Review Queue | Meridian Credit';
      renderView(() => mountDecisionReviewView(root));
    },
  });

  registerRoute('/workspace/decision-review/:id', {
    guard: requireEmployeeRole,
    render: (ctx) => {
      const appId = ctx?.params?.id || '';
      document.title = appId
        ? `${appId} — Decision Review Dossier | Meridian Credit`
        : 'Decision Review Dossier | Meridian Credit';
      renderView(() => mountDecisionDossierView(root, appId));
    },
  });

  registerRoute('/workspace/reports', {
    guard: requireEmployeeRole,
    render: () => {
      document.title = 'Reports & Analytics | Meridian Credit';
      renderView(() => mountReportsView(root));
    },
  });

  registerRoute('/workspace/audit', {
    guard: requireAuditRole,
    render: () => {
      document.title = 'Audit & MySQL Database Activity | Meridian Credit';
      renderView(() => mountAuditView(root));
    },
  });

  setFallbackRoute(() => {
    navigate('/');
  });

  startRouter(() => {
    const path = getCurrentPath();
    setState({ route: path });
    return { root, state: getState() };
  });
}

document.addEventListener('DOMContentLoaded', bootstrap);
