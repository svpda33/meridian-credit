/**
 * Client-Side Hash Router
 * Supports public views, auth views, guarded workspaces, and parameterized detail routes (e.g. /workspace/applications/:id).
 */

const routes = [];
let fallbackHandler = null;

function compilePattern(pattern) {
  const paramNames = [];
  const regexStr = pattern
    .replace(/\/+$/, '')
    .split('/')
    .map((segment) => {
      if (segment.startsWith(':')) {
        paramNames.push(segment.slice(1));
        return '([^/]+)';
      }
      return segment.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    })
    .join('/');
  return {
    regex: new RegExp(`^${regexStr || '/'}$`),
    paramNames,
  };
}

export function registerRoute(path, config) {
  const normalized = path === '/' ? '/' : path.replace(/\/+$/, '');
  routes.push({
    pattern: normalized,
    ...compilePattern(normalized),
    ...config,
  });
}

export function setFallbackRoute(handler) {
  fallbackHandler = handler;
}

export function getCurrentPath() {
  const hash = window.location.hash.replace(/^#/, '');
  if (!hash) return '/';
  if (!hash.startsWith('/')) return null;
  return hash === '/' ? '/' : hash.replace(/\/+$/, '');
}

export function navigate(path) {
  const target = path.startsWith('/') ? path : `/${path}`;
  if (getCurrentPath() !== target) {
    window.location.hash = `#${target}`;
  } else {
    resolveRoute();
  }
}

export function resolveRoute(context = {}) {
  const path = getCurrentPath();
  // Ignore bare in-page fragment anchors (e.g. #main-content)
  if (path === null) {
    return;
  }

  for (const route of routes) {
    const match = route.regex.exec(path);
    if (match) {
      const params = {};
      route.paramNames.forEach((name, idx) => {
        params[name] = decodeURIComponent(match[idx + 1]);
      });
      const routeCtx = { ...context, params };
      if (typeof route.guard === 'function' && !route.guard(routeCtx)) {
        return;
      }
      route.render(routeCtx);
      return;
    }
  }

  if (typeof fallbackHandler === 'function') {
    fallbackHandler(path, context);
  }
}

export function startRouter(contextProvider = () => ({})) {
  window.addEventListener('hashchange', () => resolveRoute(contextProvider()));
  resolveRoute(contextProvider());
}
