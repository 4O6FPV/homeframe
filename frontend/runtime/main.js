/**
 * Panel bootstrap.
 *
 * The dashboard id comes from the URL path (`/dashboards/kitchen`) rather than
 * a build-time constant, so one built bundle serves every panel — which is
 * what lets the backend cache it aggressively (§7½).
 */

import { bootRuntime, registerBuiltinWidgets } from '../src/runtime/index.js';
import { prefetchParts } from '../src/core/lazy.js';

/**
 * The service worker keeps the board up when the server is not (see
 * backend `api/service_worker.py`). Secure contexts only — https, localhost,
 * or a kiosk told to treat this origin as secure — so on a plain-http LAN
 * origin this is a no-op rather than an error.
 */
function registerServiceWorker() {
  try {
    if (!('serviceWorker' in navigator) || !window.isSecureContext) return;
    // Not inside Home Assistant (an admin preview through ingress): the worker
    // belongs to the screen's own origin, not to Home Assistant's.
    if (document.querySelector('meta[name="hf-base"]')) return;
    navigator.serviceWorker.register('/sw.js', { scope: '/' }).catch(() => {});
  } catch {
    // Never let the safety net take the panel down.
  }
}
registerServiceWorker();

/** The page this board was on before a reload, if that was recent. */
const REMEMBER_PAGE_MS = 10 * 60 * 1000;
function rememberedPage(dashboardId) {
  try {
    const saved = JSON.parse(localStorage.getItem(`hd.page.${dashboardId}`) ?? 'null');
    if (saved && typeof saved.page === 'string' && Date.now() - saved.at < REMEMBER_PAGE_MS) return saved.page;
  } catch {
    // Unreadable is the same as nothing remembered.
  }
  return null;
}

function readTarget() {
  const match = window.location.pathname.match(/\/dashboards\/([^/?#]+)/);
  const params = new URLSearchParams(window.location.search);
  const dashboardId = match ? decodeURIComponent(match[1]) : params.get('dashboard') ?? '';
  return { dashboardId, pageId: params.get('page') ?? rememberedPage(dashboardId) };
}

/** Server-injected config, when present; falls back to safe defaults. */
function readConfig() {
  const element = document.getElementById('hd-config');
  if (!element) return {};
  try {
    return JSON.parse(element.textContent ?? '{}');
  } catch {
    return {};
  }
}

/**
 * How long to wait before trying a failed boot again.
 *
 * A fatal boot error is almost always a bad bundle, and the fix for a bad bundle
 * is the next deploy — so a panel that reloads itself recovers on its own, with
 * nobody driving to it. But a bundle can be broken for hours, and a reload loop
 * at full speed is a Pi spinning on its own failure, so it backs off to a slow
 * retry and stays there.
 */
const RETRY_MS = [5_000, 15_000, 60_000, 300_000];

/**
 * What a panel shows when its own runtime could not start.
 *
 * This existed as nothing at all, and the gap cost a house: a temporal dead zone
 * reference in `bootRuntime` threw before anything mounted, so all three panels
 * sat as empty shells — a backdrop and a hidden dock, indistinguishable from a
 * board with no cards. Nothing retried, nothing logged, and the server went on
 * reporting them healthy, because the agent's heartbeat says the *machine* is up
 * and has never had anything to say about the page.
 *
 * So the screen says what happened, in the same voice as the rest of the panel:
 * plain words, no stack trace on a wall. `console.error` carries the detail,
 * which is where a fault gets found after the fact.
 */
function reportBootFailure(mountPoint, error, attempt) {
  console.error('boot_failed', error);
  const delay = RETRY_MS[Math.min(attempt, RETRY_MS.length - 1)];
  mountPoint.replaceChildren();
  const panel = document.createElement('div');
  panel.className = 'hd-bootfail';
  panel.setAttribute('role', 'alert');
  const heading = document.createElement('b');
  heading.textContent = 'This panel could not start.';
  const detail = document.createElement('span');
  detail.textContent = `Retrying in ${Math.round(delay / 1000)}s. ${error?.message ?? error}`;
  panel.append(heading, detail);
  mountPoint.appendChild(panel);
  // A reload rather than another `bootRuntime` on the same page: a boot that got
  // partway leaves listeners, timers and a socket behind, and running it again
  // over the top is how one broken panel becomes two of everything.
  window.setTimeout(() => window.location.reload(), delay);
}

/** Which attempt this is, kept across reloads so the backoff actually backs off. */
function bumpAttempt() {
  const key = 'hadash.boot.attempt';
  try {
    const next = Number(window.sessionStorage.getItem(key) ?? 0) + 1;
    window.sessionStorage.setItem(key, String(next));
    return next - 1;
  } catch {
    return 0; // storage disabled: retry at the shortest interval rather than not at all
  }
}

function clearAttempts() {
  try {
    window.sessionStorage.removeItem('hadash.boot.attempt');
  } catch {
    // Nothing to clear, and nothing that depends on clearing it.
  }
}

const { dashboardId, pageId } = readTarget();
const config = readConfig();
const mountPoint = document.getElementById('hd-root');

if (config.surface === 'send') {
  // "Send to a screen" (backend api/send.py): a phone's page of its own, not a
  // board. Fetched only here, so no screen's start-up carries it (NFR-2).
  import('../src/pages/send/index.js')
    .then(({ mountSend }) => mountSend(mountPoint))
    .catch((error) => reportBootFailure(mountPoint, error, bumpAttempt()));
} else if (!dashboardId) {
  mountPoint.textContent = 'No dashboard specified.';
} else {
  try {
    // Inside the guard: a widget module that throws while registering is exactly
    // as fatal as a boot that throws, and used to be even quieter — it happened
    // before `bootRuntime` was ever called.
    registerBuiltinWidgets();
    bootRuntime({
      mountPoint,
      dashboardId,
      pageId,
      allowedEmbedHosts: config.allowed_embed_hosts ?? [],
      // The server writes `panel_id` for a device-token load and null for a
      // session (api/runtime.py) — the marker that keeps live presence
      // switching off every wall.
      panelId: config.panel_id ?? null,
      // The build this shell was served with (api/runtime.py): a shell the
      // service worker kept (a slow network after a deploy) runs the old bundle,
      // and the first hello alone could never tell it so.
      build: config.build ?? null,
    });
    clearAttempts();
    // What most screens never show at start (music mode's screen, the kitchen's
    // pages) is not in the start-up bundle (NFR-2): fetched now, in idle time
    // after the first paint, so the first tap on it finds it in memory.
    prefetchParts();
  } catch (error) {
    reportBootFailure(mountPoint, error, bumpAttempt());
  }
}
