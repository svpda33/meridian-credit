/**
 * Meridian Credit — Landing Page View (#/)
 * Reproduces the Master Reference architectural building hero, pink blush backdrop,
 * top navigation, typography, and CTA proportions, with concise functional anchor sections.
 */

import { navigate } from '../core/router.js';
import { renderMeridianLogo, renderIcon } from '../components/brand.js';

export function mountLandingView(root) {
  const cleanups = [];

  root.innerHTML = `
    <header class="landing-nav" id="landingNav">
      <div class="container landing-nav__inner">
        <a href="#/" class="landing-nav__brand" data-route="/" aria-label="Meridian Credit Home">
          ${renderMeridianLogo()}
        </a>

        <nav class="landing-nav__links" aria-label="Primary navigation">
          <a href="#hero" class="landing-nav__link is-active" data-scroll-to="hero">Home</a>
          <a href="#about" class="landing-nav__link" data-scroll-to="about">About</a>
          <a href="#features" class="landing-nav__link" data-scroll-to="features">Features</a>
          <a href="#contact" class="landing-nav__link" data-scroll-to="contact">Contact</a>
        </nav>

        <div class="landing-nav__actions">
          <a href="#/get-started" class="btn btn--primary btn--pill btn--sm landing-nav__cta-desktop" data-route="/get-started">
            Get Started
          </a>
          <button
            type="button"
            class="landing-nav__mobile-btn"
            id="landingMobileOpen"
            aria-label="Open menu"
            aria-expanded="false"
            aria-controls="landingDrawer"
          >
            ${renderIcon('menu')}
          </button>
        </div>
      </div>
    </header>

    <div class="drawer-backdrop" id="landingDrawerBackdrop" aria-hidden="true"></div>
    <aside class="mobile-drawer" id="landingDrawer" aria-label="Mobile menu" aria-hidden="true">
      <div class="cluster cluster--between" style="padding-bottom: var(--space-4); border-bottom: 1px solid var(--color-border);">
        ${renderMeridianLogo()}
        <button type="button" class="btn btn--ghost" style="padding: 0.4rem; min-height: 36px;" id="landingMobileClose" aria-label="Close menu">
          ${renderIcon('close')}
        </button>
      </div>
      <nav class="drawer-nav" aria-label="Mobile links">
        <a href="#hero" class="drawer-nav__link" data-scroll-to="hero">Home</a>
        <a href="#about" class="drawer-nav__link" data-scroll-to="about">About</a>
        <a href="#features" class="drawer-nav__link" data-scroll-to="features">Features</a>
        <a href="#contact" class="drawer-nav__link" data-scroll-to="contact">Contact</a>
      </nav>
      <div style="margin-top: auto;">
        <a href="#/get-started" class="btn btn--primary btn--pill btn--block" data-route="/get-started">Get Started</a>
      </div>
    </aside>

    <main id="main-content">
      <!-- HERO: Seamless Architectural Building Composition (Balanced Proportion) -->
      <section id="hero" class="landing-hero" aria-labelledby="landing-hero-title">
        <div class="container landing-hero__container">
          <div class="landing-hero__content">
            <span class="landing-hero__eyebrow">SMARTER CREDIT DECISIONS</span>
            <h1 id="landing-hero-title" class="landing-hero__title">
              Build a Trustworthy<br>Financial Future
            </h1>
            <p class="landing-hero__subtitle">
              AI-powered loan risk assessment for faster, fairer and more transparent decisions.
            </p>
            <div class="landing-hero__cta">
              <a href="#/get-started" class="btn btn--primary btn--pill btn--lg" data-route="/get-started">
                Explore Platform
              </a>
              <a href="#about" class="btn btn--outline btn--pill btn--lg" data-scroll-to="about">
                Learn More
              </a>
            </div>
          </div>
        </div>
      </section>

      <!-- CONCISE ABOUT & FEATURES BAND -->
      <section id="about" class="landing-band" aria-labelledby="about-heading">
        <div class="container">
          <div class="landing-band__header">
            <span class="landing-band__eyebrow">About Meridian Credit</span>
            <h2 id="about-heading" class="landing-band__title">Two-Stage Credit Decision Support</h2>
            <p class="landing-band__desc">
              Separates historical acceptance screening from post-origination repayment risk with mandatory human underwriting.
            </p>
          </div>

          <div id="features" class="grid grid--3">
            <article class="landing-pillar-card">
              <div class="landing-pillar-card__meta">
                <span class="landing-pillar-card__tag">Stage 1</span>
                <span class="landing-pillar-card__tech">Model: Random Forest</span>
              </div>
              <h3 class="landing-pillar-card__title">Application Eligibility Screening</h3>
              <p class="landing-pillar-card__desc">
                Evaluates application-time information to identify eligibility concerns and potential risk before loan approval.
              </p>
              <div class="landing-pillar-card__stat">0.9463 ROC-AUC • 67.5% FP reduction • 0.80 threshold</div>
            </article>

            <article class="landing-pillar-card">
              <div class="landing-pillar-card__meta">
                <span class="landing-pillar-card__tag">Stage 2</span>
                <span class="landing-pillar-card__tech">Model: LightGBM</span>
              </div>
              <h3 class="landing-pillar-card__title">Repayment Risk Assessment</h3>
              <p class="landing-pillar-card__desc">
                Evaluates credit and loan characteristics to estimate repayment risk and identify potential default exposure.
              </p>
              <div class="landing-pillar-card__stat">60.21% Default Recall • 105,045 holdout loans • 0.30 threshold</div>
            </article>

            <article class="landing-pillar-card">
              <div class="landing-pillar-card__meta">
                <span class="landing-pillar-card__tag">Human Governance</span>
              </div>
              <h3 class="landing-pillar-card__title">Manager Review &amp; Auditability</h3>
              <p class="landing-pillar-card__desc">
                Every model prediction is paired with role-based permissions, explainable risk evidence, and mandatory manager sign-off.
              </p>
              <div class="landing-pillar-card__stat">Decision support only — never auto-decides</div>
            </article>
          </div>
        </div>
      </section>

      <!-- CONCISE CONTACT & ACCESS BAND -->
      <section id="contact" class="landing-band landing-band--white" aria-labelledby="contact-heading">
        <div class="container">
          <div class="landing-contact-card">
            <div class="stack stack--sm" style="max-width: 560px;">
              <span class="landing-band__eyebrow">Contact &amp; Access</span>
              <h2 id="contact-heading" class="landing-band__title">Ready to review applications?</h2>
              <p class="landing-band__desc">
                Sign in with your Meridian Credit credentials to access the Portfolio Dashboard, Stage 1 &amp; Stage 2 assessments, and Decision Review workflows.
              </p>
            </div>
            <div class="cluster">
              <a href="#/login" class="btn btn--primary btn--pill btn--lg" data-route="/login">Sign In to Platform</a>
            </div>
          </div>
        </div>
      </section>
    </main>

    <footer class="landing-footer">
      <div class="container landing-footer__inner">
        <span>&copy; 2026 Meridian Credit — Loan Eligibility &amp; Repayment Risk Decision Support Prototype.</span>
        <span>Academic decision-support system; ML predictions do not automatically approve or reject loans.</span>
      </div>
    </footer>
  `;

  // Sticky navbar elevation on scroll
  const nav = root.querySelector('#landingNav');
  const onScroll = () => {
    if (nav) nav.classList.toggle('is-scrolled', window.scrollY > 18);
  };
  window.addEventListener('scroll', onScroll, { passive: true });
  onScroll();
  cleanups.push(() => window.removeEventListener('scroll', onScroll));

  // Mobile drawer controls
  const drawer = root.querySelector('#landingDrawer');
  const backdrop = root.querySelector('#landingDrawerBackdrop');
  const openBtn = root.querySelector('#landingMobileOpen');
  const closeBtn = root.querySelector('#landingMobileClose');

  const setDrawer = (open) => {
    if (!drawer || !backdrop || !openBtn) return;
    drawer.classList.toggle('is-open', open);
    backdrop.classList.toggle('is-open', open);
    drawer.setAttribute('aria-hidden', String(!open));
    backdrop.setAttribute('aria-hidden', String(!open));
    openBtn.setAttribute('aria-expanded', String(open));
    document.body.style.overflow = open ? 'hidden' : '';
    if (open && closeBtn) closeBtn.focus();
  };

  const onOpen = () => setDrawer(true);
  const onClose = () => {
    setDrawer(false);
    openBtn?.focus();
  };
  const onKeyDown = (e) => {
    if (e.key === 'Escape' && drawer?.classList.contains('is-open')) {
      onClose();
    }
  };

  openBtn?.addEventListener('click', onOpen);
  closeBtn?.addEventListener('click', onClose);
  backdrop?.addEventListener('click', onClose);
  document.addEventListener('keydown', onKeyDown);

  cleanups.push(() => {
    openBtn?.removeEventListener('click', onOpen);
    closeBtn?.removeEventListener('click', onClose);
    backdrop?.removeEventListener('click', onClose);
    document.removeEventListener('keydown', onKeyDown);
    document.body.style.overflow = '';
  });

  // Delegated smooth scroll & route clicks
  const onClick = (e) => {
    const scrollEl = e.target.closest('[data-scroll-to]');
    if (scrollEl) {
      e.preventDefault();
      const id = scrollEl.getAttribute('data-scroll-to');
      setDrawer(false);
      const target = root.querySelector(`#${id}`);
      if (target) {
        const offset = id === 'hero' ? 0 : (nav?.offsetHeight || 76);
        const top = target.getBoundingClientRect().top + window.scrollY - offset;
        window.scrollTo({ top: Math.max(0, top), behavior: 'smooth' });
      }
      return;
    }

    const routeEl = e.target.closest('[data-route]');
    if (routeEl) {
      e.preventDefault();
      setDrawer(false);
      navigate(routeEl.getAttribute('data-route'));
    }
  };
  root.addEventListener('click', onClick);
  cleanups.push(() => root.removeEventListener('click', onClick));

  return () => cleanups.forEach((fn) => fn());
}
