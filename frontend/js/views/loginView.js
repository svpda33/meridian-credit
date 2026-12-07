/**
 * Meridian Credit — Employee Portal Login Page View (#/login)
 * Axis Bank Internet Banking-inspired institutional layout (reversed L↔R):
 *  - Full-width burgundy-accented banking header bar
 *  - Left: Editorial Credit Operations showcase + quick info pill bar + contained analyst photo
 *  - Right: Prominent floating white Employee Portal login card
 * Preserves existing validation, password visibility toggle, lock-ring loader, and routing.
 */

import { navigate } from '../core/router.js';
import { isBackendModeActive } from '../core/config.js';
import { saveDemoAuthSession } from '../core/store.js';
import { getCanonicalRoleKey, loginWithBackend } from '../services/authService.js';
import { renderMeridianSymbol, renderIcon } from '../components/brand.js';
import { renderInlineLockLoader, renderLockLoaderCard } from '../components/lockLoader.js';

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export function mountLoginView(root) {
  let isAuthenticating = false;
  let authTimer = null;

  root.innerHTML = `
    <div class="portal-shell">
      <!-- TOP INSTITUTIONAL BANKING HEADER BAR (Burgundy Ribbon + White Nav Strip) -->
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
                <strong>employee</strong> <span>CREDIT PORTAL</span>
              </span>
            </div>

            <nav class="portal-topbar__nav" aria-label="Portal navigation">
              <a href="#/" class="portal-topbar__link" data-route="/">Home</a>
              <a href="#/" class="portal-topbar__link" data-home-section="about">About</a>
              <a href="#/" class="portal-topbar__link" data-home-section="features">Features</a>
              <a href="#/" class="portal-topbar__link" data-home-section="contact">Contact</a>
              <a href="#/" class="portal-topbar__back-btn" data-route="/">
                ${renderIcon('arrowLeft')}
                <span>Back to Home</span>
              </a>
            </nav>
          </div>
        </div>
      </header>

      <!-- MAIN TWO-COLUMN CONTENT (LEFT: SHOWCASE & PHOTO | RIGHT: FLOATING WHITE LOGIN CARD) -->
      <main id="main-content" class="portal-main">
        <div class="container portal-grid">
          <!-- LEFT COLUMN: CREDIT OPERATIONS SHOWCASE -->
          <section class="portal-showcase" aria-label="Meridian Credit Operations overview">
            <div class="portal-showcase__header">
              <span class="portal-showcase__welcome">Welcome to Meridian Credit</span>
              <h1 class="portal-showcase__heading">
                Intelligent Credit.<br>
                <span class="portal-showcase__heading-accent">Responsible Decisions.</span>
              </h1>
              <p class="portal-showcase__desc">
                Two-stage credit risk assessment with mandatory human review.
              </p>

              <!-- Crisp White Horizontal Utility Bar (Axis Bank Pill Bar Inspired) -->
              <div class="portal-pillbar" role="navigation" aria-label="Credit framework highlights">
                <a href="#/" class="portal-pillbar__item" data-home-section="features">
                  <span class="portal-pillbar__dot"></span>
                  <span>Eligibility Screening</span>
                </a>
                <span class="portal-pillbar__sep" aria-hidden="true"></span>
                <a href="#/" class="portal-pillbar__item" data-home-section="features">
                  <span class="portal-pillbar__dot"></span>
                  <span>Repayment Risk</span>
                </a>
                <span class="portal-pillbar__sep" aria-hidden="true"></span>
                <a href="#/" class="portal-pillbar__item" data-home-section="about">
                  <span class="portal-pillbar__dot"></span>
                  <span>Human Governance</span>
                </a>
              </div>
            </div>

            <figure class="portal-showcase__figure">
              <div class="portal-showcase__frame">
                <img
                  src="./assets/images/credit-analyst-workstation.jpg"
                  alt="Banking credit analyst reviewing loan applications and financial underwriting tables at a dual-monitor workstation"
                  class="portal-showcase__img"
                  loading="eager"
                  decoding="async"
                >
              </div>
              <figcaption class="portal-showcase__caption">
                <span class="login-media__tag">CREDIT OPERATIONS</span>
                <span class="login-media__text">
                  Structured underwriting intelligence with mandatory human review.
                </span>
              </figcaption>
            </figure>
          </section>

          <!-- RIGHT COLUMN: PROMINENT FLOATING WHITE EMPLOYEE LOGIN CARD -->
          <section class="portal-auth-col" aria-labelledby="login-heading">
            <div class="login-card">
              <div class="login-card__header">
                <span class="login-card__eyebrow">EMPLOYEE PORTAL</span>
                <h2 id="login-heading" class="login-card__title">Welcome back</h2>
                <p class="login-card__subtitle">
                  Sign in to access your credit operations workspace.
                </p>
              </div>

              <div id="loginFeedback" hidden></div>

              <form id="loginForm" class="login-form" novalidate>
                <div class="field">
                  <label for="loginEmail" class="login-field-label">Email address</label>
                  <div class="input-box">
                    <span class="input-box__icon">${renderIcon('user')}</span>
                    <input
                      type="email"
                      id="loginEmail"
                      name="email"
                      class="input-control"
                      placeholder="name@meridiancredit.io"
                      autocomplete="username"
                      required
                    >
                  </div>
                  <span class="field-error" id="loginEmailError" role="alert"></span>
                </div>

                <div class="field">
                  <label for="loginPassword" class="login-field-label">Password</label>
                  <div class="input-box">
                    <span class="input-box__icon">${renderIcon('lock')}</span>
                    <input
                      type="password"
                      id="loginPassword"
                      name="password"
                      class="input-control input-control--has-toggle"
                      placeholder="Enter your password"
                      autocomplete="current-password"
                      required
                    >
                    <button
                      type="button"
                      id="togglePasswordBtn"
                      class="input-box__toggle"
                      aria-label="Show password"
                      aria-pressed="false"
                    >
                      ${renderIcon('eye')}
                    </button>
                  </div>
                  <span class="field-error" id="loginPasswordError" role="alert"></span>
                </div>

                <!-- Lock-Style Loading Card Container (shown during active authentication) -->
                <div id="loginLoaderMount" hidden></div>

                <button type="submit" id="loginSubmitBtn" class="btn btn--primary btn--lg btn--block">
                  ${renderIcon('lock')}
                  <span>Sign In</span>
                </button>
              </form>

              <div class="login-admin-note">
                Authorized employees only. Need access? Contact your administrator.
              </div>
            </div>

            <p class="login-demo-hint">
              ${
                isBackendModeActive()
                  ? 'Live FastAPI + MySQL 8 authentication active: sign in with a seeded or administrator-provisioned user account.'
                  : 'Demo sign-in: enter any valid email (e.g. <code>manager@meridiancredit.io</code>) and a 6+ character password to test authentication.'
              }
            </p>
          </section>
        </div>
      </main>

      <footer class="portal-footer">
        <div class="container portal-footer__inner">
          <span>&copy; 2026 Meridian Credit</span>
          <span>Decision-Support Prototype • Human Underwriting Required</span>
        </div>
      </footer>
    </div>
  `;

  window.scrollTo({ top: 0, behavior: 'instant' });

  const form = root.querySelector('#loginForm');
  const emailInput = root.querySelector('#loginEmail');
  const passwordInput = root.querySelector('#loginPassword');
  const emailError = root.querySelector('#loginEmailError');
  const passwordError = root.querySelector('#loginPasswordError');
  const toggleBtn = root.querySelector('#togglePasswordBtn');
  const submitBtn = root.querySelector('#loginSubmitBtn');
  const feedbackEl = root.querySelector('#loginFeedback');
  const loaderMount = root.querySelector('#loginLoaderMount');

  const defaultButtonHtml = submitBtn.innerHTML;

  const setFeedback = (type, message) => {
    if (!message) {
      feedbackEl.hidden = true;
      feedbackEl.innerHTML = '';
      return;
    }
    feedbackEl.hidden = false;
    feedbackEl.innerHTML = `<div class="alert alert--${type}" role="alert">${message}</div>`;
  };

  const clearFieldErrors = () => {
    emailInput.classList.remove('is-invalid');
    passwordInput.classList.remove('is-invalid');
    emailError.textContent = '';
    passwordError.textContent = '';
  };

  const validate = () => {
    clearFieldErrors();
    let valid = true;
    const email = emailInput.value.trim();
    const password = passwordInput.value;

    if (!email) {
      emailInput.classList.add('is-invalid');
      emailError.textContent = 'Please enter your email address.';
      valid = false;
    } else if (!EMAIL_PATTERN.test(email)) {
      emailInput.classList.add('is-invalid');
      emailError.textContent = 'Please enter a valid email address.';
      valid = false;
    }

    if (!password) {
      passwordInput.classList.add('is-invalid');
      passwordError.textContent = 'Please enter your password.';
      valid = false;
    } else if (password.length < 6) {
      passwordInput.classList.add('is-invalid');
      passwordError.textContent = 'Password must be at least 6 characters.';
      valid = false;
    }

    return valid;
  };

  const setLoadingState = (loading) => {
    isAuthenticating = loading;
    emailInput.disabled = loading;
    passwordInput.disabled = loading;
    toggleBtn.disabled = loading;
    submitBtn.disabled = loading;

    if (loading) {
      loaderMount.hidden = false;
      loaderMount.innerHTML = renderLockLoaderCard('Authenticating...');
      submitBtn.innerHTML = renderInlineLockLoader('Authenticating...');
      submitBtn.setAttribute('aria-busy', 'true');
    } else {
      loaderMount.hidden = true;
      loaderMount.innerHTML = '';
      submitBtn.innerHTML = defaultButtonHtml;
      submitBtn.removeAttribute('aria-busy');
    }
  };

  // Password visibility toggle
  const onTogglePassword = () => {
    const showing = passwordInput.type === 'text';
    passwordInput.type = showing ? 'password' : 'text';
    toggleBtn.innerHTML = renderIcon(showing ? 'eye' : 'eyeOff');
    toggleBtn.setAttribute('aria-label', showing ? 'Show password' : 'Hide password');
    toggleBtn.setAttribute('aria-pressed', String(!showing));
  };
  toggleBtn.addEventListener('click', onTogglePassword);

  // Clear validation state on typing
  const onInput = () => {
    clearFieldErrors();
    setFeedback(null, '');
  };
  emailInput.addEventListener('input', onInput);
  passwordInput.addEventListener('input', onInput);

  // Async submit with Lock-Style Loading Animation & duplicate-submit protection
  const onSubmit = async (e) => {
    e.preventDefault();
    if (isAuthenticating) return;
    setFeedback(null, '');

    if (!validate()) {
      setFeedback('error', 'Please review the highlighted fields and try again.');
      return;
    }

    const email = emailInput.value.trim();
    const password = passwordInput.value;
    setLoadingState(true);

    if (isBackendModeActive()) {
      try {
        const result = await loginWithBackend(email, password);
        setLoadingState(false);
        if (!result?.ok) {
          setFeedback(
            'error',
            result?.error || 'Invalid credentials or backend server unreachable.'
          );
          return;
        }
        const canonicalRole = getCanonicalRoleKey(result.session);
        navigate(canonicalRole === 'admin' ? '/workspace/audit' : '/workspace/overview');
      } catch (err) {
        setLoadingState(false);
        setFeedback(
          'error',
          err?.message || 'Unable to authenticate with the Meridian Credit server. Verify your credentials and backend status.'
        );
      }
      return;
    }

    authTimer = window.setTimeout(() => {
      setLoadingState(false);

      if (email.toLowerCase() === 'denied@meridiancredit.io') {
        setFeedback('error', 'Invalid credentials. Please verify your email and password or contact your administrator.');
        return;
      }

      saveDemoAuthSession({
        authenticated: true,
        user: { email, name: 'Shiva Prasad' },
        role: 'Credit Manager',
      });

      navigate('/workspace/overview');
    }, 1400);
  };
  form.addEventListener('submit', onSubmit);

  // Route navigation & home section deep-links
  const onRootClick = (e) => {
    const homeSec = e.target.closest('[data-home-section]');
    if (homeSec) {
      e.preventDefault();
      if (isAuthenticating) return;
      const sectionId = homeSec.getAttribute('data-home-section');
      navigate('/');
      window.setTimeout(() => {
        const target = document.getElementById(sectionId);
        if (target) {
          target.scrollIntoView({ behavior: 'smooth', block: 'start' });
        }
      }, 80);
      return;
    }

    const routeEl = e.target.closest('[data-route]');
    if (!routeEl) return;
    e.preventDefault();
    if (isAuthenticating) return;
    navigate(routeEl.getAttribute('data-route'));
  };
  root.addEventListener('click', onRootClick);

  return () => {
    if (authTimer !== null) window.clearTimeout(authTimer);
    toggleBtn.removeEventListener('click', onTogglePassword);
    emailInput.removeEventListener('input', onInput);
    passwordInput.removeEventListener('input', onInput);
    form.removeEventListener('submit', onSubmit);
    root.removeEventListener('click', onRootClick);
  };
}
