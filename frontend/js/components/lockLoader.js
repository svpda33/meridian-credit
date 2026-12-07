/**
 * Reusable Lock-Style Loading Animation Component
 * Reproduces the Master Reference loading indicator:
 *  - Centered white padlock icon
 *  - Smooth continuous circular ring rotating around the lock
 *  - Red/burgundy surface with concise status text (e.g., "Authenticating...")
 */

import { renderIcon } from './brand.js';

export function renderInlineLockLoader(statusText = 'Authenticating...') {
  return `
    <span class="lock-ring" aria-hidden="true">
      <span class="lock-ring__track"></span>
      <span class="lock-ring__icon">${renderIcon('lockSolid')}</span>
    </span>
    <span>${statusText}</span>
  `;
}

export function renderLockLoaderCard(statusText = 'Authenticating...') {
  return `
    <div class="lock-loader-card" role="status" aria-live="polite">
      <span class="lock-ring" aria-hidden="true">
        <span class="lock-ring__track"></span>
        <span class="lock-ring__icon">${renderIcon('lockSolid')}</span>
      </span>
      <span class="lock-loader-card__status">${statusText}</span>
    </div>
  `;
}
