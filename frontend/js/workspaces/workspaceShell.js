/**
 * Authenticated Employee Workspace Shell
 *
 * Provides the persistent institutional layout across all employee workspace sections:
 *  - White left sidebar (Meridian branding, 5 navigation items, profile summary, Sign Out)
 *  - Clean top bar (mobile drawer toggle, horizontal navigation tabs, notifications popover, profile menu)
 *  - Main workspace outlet for section content
 */

import { navigate } from '../core/router.js';
import { isBackendModeActive } from '../core/config.js';
import { apiRequest } from '../core/api.js';
import { getState } from '../core/store.js';
import { getCanonicalRoleKey, logoutSession } from '../services/authService.js';
import { renderMeridianLogo, renderIcon } from '../components/brand.js';
import { WORKSPACE_NAV_ITEMS, DEMO_NOTIFICATIONS } from '../data/workspaceDemoData.js';

function getVisibleNavItems(auth) {
  const roleKey = getCanonicalRoleKey(auth);
  if (roleKey === 'admin') {
    return [
      {
        id: 'audit',
        label: 'System Governance',
        route: '/workspace/audit',
        icon: 'clipboardList',
      },
    ];
  }
  if (roleKey === 'loan_officer') {
    const allowedIds = new Set(['overview', 'applications', 'reports']);
    const base = WORKSPACE_NAV_ITEMS.filter((item) => allowedIds.has(item.id));
    const appIdx = base.findIndex((item) => item.id === 'applications');
    const newAppNav = {
      id: 'new-application',
      label: 'New Application',
      route: '/workspace/applications/new',
      icon: 'filePlus',
    };
    if (appIdx >= 0) {
      base.splice(appIdx + 1, 0, newAppNav);
    } else {
      base.push(newAppNav);
    }
    return base;
  }
  return WORKSPACE_NAV_ITEMS;
}

function getInitials(name = 'Employee') {
  return name
    .trim()
    .split(/\s+/)
    .slice(0, 2)
    .map((p) => p[0]?.toUpperCase() || '')
    .join('') || 'MC';
}

export function mountWorkspaceShell(root, { activeNavId, pageLabel }, mountBodyFn) {
  const cleanups = [];
  let isDisposed = false;
  cleanups.push(() => {
    isDisposed = true;
  });

  const auth = getState().auth;
  const backendActive = isBackendModeActive();
  const canonicalRole = getCanonicalRoleKey(auth);
  const visibleNavItems = getVisibleNavItems(auth);
  const userName = auth.user?.name || 'Shiva Prasad';
  const userEmail = auth.user?.email || 'manager@meridiancredit.io';
  const userRole = auth.role || 'Credit Manager';
  const initials = getInitials(userName);
  const homeRoute =
    canonicalRole === 'admin'
      ? '/workspace/audit'
      : canonicalRole === 'loan_officer'
        ? '/workspace/applications'
        : '/workspace/overview';

  let notifications = backendActive ? [] : DEMO_NOTIFICATIONS.map((n) => ({ ...n }));

  root.innerHTML = `
    <div class="ws-shell">
      <div class="drawer-backdrop" id="wsDrawerBackdrop" aria-hidden="true"></div>

      <!-- WHITE INSTITUTIONAL LEFT SIDEBAR -->
      <aside class="ws-sidebar" id="wsSidebar" aria-label="Workspace navigation">
        <div class="ws-sidebar__brand">
          <a href="#${homeRoute}" data-route="${homeRoute}" aria-label="Meridian Credit Home">
            ${renderMeridianLogo()}
          </a>
          <button type="button" class="ws-sidebar__close" id="wsSidebarClose" aria-label="Close sidebar">
            ${renderIcon('close')}
          </button>
        </div>

        <div class="ws-sidebar__context">
          <span class="ws-sidebar__platform">Loan Risk Platform</span>
          <span class="ws-sidebar__snapshot">${backendActive ? 'Live MySQL 8 • FastAPI' : 'Demo Snapshot • 04 Dec 2026'}</span>
        </div>

        <nav class="ws-sidebar__nav" aria-label="Employee workspace sections">
          ${visibleNavItems.map((item) => {
            const active = item.id === activeNavId;
            return `
              <a
                href="#${item.route}"
                class="ws-nav-item${active ? ' is-active' : ''}"
                data-route="${item.route}"
                ${active ? 'aria-current="page"' : ''}
              >
                <span class="ws-nav-item__left">
                  <span class="ws-nav-item__icon">${renderIcon(item.icon)}</span>
                  <span>${item.label}</span>
                </span>
                ${!backendActive && item.badge ? `<span class="ws-nav-item__count">${item.badge}</span>` : ''}
              </a>
            `;
          }).join('')}
        </nav>

        <div class="ws-sidebar__footer">
          <div class="ws-user-mini">
            <span class="ws-avatar" aria-hidden="true">${initials}</span>
            <div class="ws-user-mini__meta">
              <span class="ws-user-mini__name">${userName}</span>
              <span class="ws-user-mini__role">${userRole} • ${backendActive ? 'Verified' : 'Demo'}</span>
            </div>
          </div>
          <button type="button" class="ws-signout-btn" data-sign-out>
            ${renderIcon('logOut')}
            <span>Sign Out</span>
          </button>
        </div>
      </aside>

      <!-- MAIN WORKSPACE COLUMN -->
      <div class="ws-main-col">
        <!-- TOP NAVIGATION BAR -->
        <header class="ws-topbar">
          <div class="ws-topbar__left">
            <button
              type="button"
              class="ws-mobile-toggle"
              id="wsMobileToggle"
              aria-label="Open navigation menu"
              aria-expanded="false"
              aria-controls="wsSidebar"
            >
              ${renderIcon('menu')}
            </button>

            <nav class="ws-top-tabs" aria-label="Workspace quick tabs">
              ${visibleNavItems.map((item) => {
                const active = item.id === activeNavId;
                return `
                  <a
                    href="#${item.route}"
                    class="ws-top-tab${active ? ' is-active' : ''}"
                    data-route="${item.route}"
                    ${active ? 'aria-current="page"' : ''}
                  >
                    ${item.label}
                  </a>
                `;
              }).join('')}
            </nav>

            <span class="sr-only">Current section: ${pageLabel}</span>
          </div>

          <div class="ws-topbar__right">
            <span
              class="ws-demo-pill"
              title="${backendActive ? 'Authenticated session backed by FastAPI and local MySQL 8' : 'Portfolio data shown is demonstration data pending MySQL integration'}"
            >
              ${backendActive ? 'Live MySQL 8' : 'Demo Data'}
            </span>

            <!-- Notifications Bell Popover -->
            <div class="ws-popover-wrap" data-popover>
              <button
                type="button"
                class="ws-icon-btn"
                id="wsNotifBtn"
                aria-label="Notifications"
                aria-expanded="false"
                aria-haspopup="true"
              >
                ${renderIcon('bell')}
                <span class="ws-notif-badge" id="wsNotifCount">3</span>
              </button>

              <div class="ws-popover" id="wsNotifMenu" hidden role="region" aria-label="Notifications">
                <div class="ws-popover__head">
                  <span class="ws-popover__title">Notifications</span>
                  <button type="button" class="ws-popover__action" id="wsMarkReadBtn">Mark all read</button>
                </div>
                <div class="ws-notif-list" id="wsNotifList"></div>
              </div>
            </div>

            <!-- Employee Profile Popover -->
            <div class="ws-popover-wrap" data-popover>
              <button
                type="button"
                class="ws-profile-btn"
                id="wsProfileBtn"
                aria-label="Employee profile menu"
                aria-expanded="false"
                aria-haspopup="true"
              >
                <span class="ws-avatar" style="width: 30px; height: 30px; font-size: 0.74rem;" aria-hidden="true">${initials}</span>
                <span class="ws-profile-btn__name">${userName}</span>
              </button>

              <div class="ws-popover ws-popover--sm" id="wsProfileMenu" hidden role="region" aria-label="Employee profile">
                <div class="ws-popover__head">
                  <div style="display: flex; flex-direction: column;">
                    <span class="ws-popover__title">${userName}</span>
                    <span style="font-size: 0.72rem; color: var(--color-text-muted);">${userEmail}</span>
                  </div>
                </div>
                <div class="ws-profile-menu">
                  <div class="ws-profile-menu__note">
                    ${
                      backendActive
                        ? `<strong>Verified Server Session (${userRole}):</strong> Authenticated via FastAPI JWT and server-enforced MySQL 8 RBAC.`
                        : `<strong>Demo Session (${userRole}):</strong> Frontend session state is for Stage 1 workspace navigation only and does not represent server-enforced production authorization.`
                    }
                  </div>
                  <button type="button" class="ws-signout-btn" data-sign-out>
                    ${renderIcon('logOut')}
                    <span>Sign Out</span>
                  </button>
                </div>
              </div>
            </div>
          </div>
        </header>

        <!-- SECTION CONTENT OUTLET -->
        <main id="main-content" class="ws-content" data-workspace-outlet></main>
      </div>
    </div>
  `;

  window.scrollTo({ top: 0, behavior: 'instant' });

  // Render notifications list
  const notifList = root.querySelector('#wsNotifList');
  const notifCount = root.querySelector('#wsNotifCount');
  const renderNotifications = () => {
    const unreadTotal = notifications.filter((n) => n.unread).length;
    if (notifCount) {
      notifCount.textContent = String(unreadTotal);
      notifCount.hidden = unreadTotal === 0;
    }
    if (notifList) {
      notifList.innerHTML = notifications
        .map(
          (n) => `
          <div class="ws-notif-item${n.unread ? ' is-unread' : ''}">
            <span class="ws-notif-item__title">${n.title}</span>
            <span class="ws-notif-item__body">${n.body}</span>
            <span class="ws-notif-item__time">${n.time}</span>
          </div>
        `
        )
        .join('');
    }
  };
  renderNotifications();

  if (backendActive) {
    apiRequest('/api/v1/notifications?limit=25', { useBackendAuth: true })
      .then((res) => {
        const items = res?.data?.items;
        if (isDisposed || !res?.ok || !Array.isArray(items)) return;
        notifications = items.map((n) => ({
          id: n.notification_id,
          title: n.title,
          body: n.body,
          time: n.created_at ? new Date(n.created_at).toLocaleString() : 'Recent',
          unread: Boolean(n.unread),
        }));
        renderNotifications();
      })
      .catch(() => {
        // Leave notifications empty quietly if unreachable
      });
  }

  // Popover controls (Notifications + Profile)
  const notifBtn = root.querySelector('#wsNotifBtn');
  const notifMenu = root.querySelector('#wsNotifMenu');
  const profileBtn = root.querySelector('#wsProfileBtn');
  const profileMenu = root.querySelector('#wsProfileMenu');
  const markReadBtn = root.querySelector('#wsMarkReadBtn');

  const closePopovers = () => {
    [
      [notifBtn, notifMenu],
      [profileBtn, profileMenu],
    ].forEach(([btn, menu]) => {
      if (menu) menu.hidden = true;
      if (btn) btn.setAttribute('aria-expanded', 'false');
    });
  };

  const togglePopover = (btn, menu) => (e) => {
    e.stopPropagation();
    const willOpen = menu.hidden;
    closePopovers();
    menu.hidden = !willOpen;
    btn.setAttribute('aria-expanded', String(willOpen));
  };

  const onNotifToggle = togglePopover(notifBtn, notifMenu);
  const onProfileToggle = togglePopover(profileBtn, profileMenu);
  notifBtn?.addEventListener('click', onNotifToggle);
  profileBtn?.addEventListener('click', onProfileToggle);

  const onMarkRead = async () => {
    notifications = notifications.map((n) => ({ ...n, unread: false }));
    renderNotifications();
    if (backendActive) {
      try {
        await apiRequest('/api/v1/notifications/read-all', {
          method: 'POST',
          useBackendAuth: true,
        });
      } catch {
        // Best-effort sync
      }
    }
  };
  markReadBtn?.addEventListener('click', onMarkRead);

  // Mobile sidebar drawer controls
  const sidebar = root.querySelector('#wsSidebar');
  const backdrop = root.querySelector('#wsDrawerBackdrop');
  const openBtn = root.querySelector('#wsMobileToggle');
  const closeBtn = root.querySelector('#wsSidebarClose');

  const setSidebarOpen = (open) => {
    sidebar?.classList.toggle('is-open', open);
    backdrop?.classList.toggle('is-open', open);
    backdrop?.setAttribute('aria-hidden', String(!open));
    openBtn?.setAttribute('aria-expanded', String(open));
    document.body.style.overflow = open ? 'hidden' : '';
    if (open && closeBtn) closeBtn.focus();
  };

  const onOpenSidebar = () => setSidebarOpen(true);
  const onCloseSidebar = () => {
    setSidebarOpen(false);
    openBtn?.focus();
  };

  openBtn?.addEventListener('click', onOpenSidebar);
  closeBtn?.addEventListener('click', onCloseSidebar);
  backdrop?.addEventListener('click', onCloseSidebar);

  // Outside click & Escape key
  const onDocClick = (e) => {
    if (!e.target.closest('[data-popover]')) {
      closePopovers();
    }
  };
  const onKeyDown = (e) => {
    if (e.key === 'Escape') {
      closePopovers();
      if (sidebar?.classList.contains('is-open')) {
        onCloseSidebar();
      }
    }
  };
  document.addEventListener('click', onDocClick);
  document.addEventListener('keydown', onKeyDown);

  // Delegated route links & Sign Out
  const onRootClick = async (e) => {
    const signOutEl = e.target.closest('[data-sign-out]');
    if (signOutEl) {
      e.preventDefault();
      closePopovers();
      setSidebarOpen(false);
      await logoutSession();
      navigate('/get-started');
      return;
    }

    const routeEl = e.target.closest('[data-route]');
    if (routeEl) {
      e.preventDefault();
      closePopovers();
      setSidebarOpen(false);
      navigate(routeEl.getAttribute('data-route'));
    }
  };
  root.addEventListener('click', onRootClick);

  cleanups.push(() => {
    document.body.style.overflow = '';
    notifBtn?.removeEventListener('click', onNotifToggle);
    profileBtn?.removeEventListener('click', onProfileToggle);
    markReadBtn?.removeEventListener('click', onMarkRead);
    openBtn?.removeEventListener('click', onOpenSidebar);
    closeBtn?.removeEventListener('click', onCloseSidebar);
    backdrop?.removeEventListener('click', onCloseSidebar);
    document.removeEventListener('click', onDocClick);
    document.removeEventListener('keydown', onKeyDown);
    root.removeEventListener('click', onRootClick);
  });

  // Mount section body inside outlet
  const outlet = root.querySelector('[data-workspace-outlet]');
  if (outlet && typeof mountBodyFn === 'function') {
    const bodyCleanup = mountBodyFn(outlet);
    if (typeof bodyCleanup === 'function') {
      cleanups.push(bodyCleanup);
    }
  }

  return () => cleanups.forEach((fn) => fn());
}
