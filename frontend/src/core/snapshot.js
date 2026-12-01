/**
 * A camera's still, with how old it really is (UI-STANDARDS ERR-4, ERR-9).
 *
 * The service worker (backend pages/sw.js) answers a snapshot it could not
 * fetch within 3 s from its cache, and that copy can be weeks old: on
 * 2026-11-26 the walls' caches held Front door, Patio and the rest from
 * 29 Oct (desk) and 3 Nov (kitchen), and a slow fetch put "Patio 2026-11-23"
 * on the bedroom wall's Cameras page as if it were live. The worker now says
 * so (`X-Homeframe-Stale: <when it was taken>`); this reads it, and the tile
 * or cell wears a "Stale · Nov 23" line instead of passing it off as now.
 */

import { formatTime } from './format.js';
import { formatLocale } from './i18n.js';

/** A still older than this is labelled. */
export const STALE_AFTER_MS = 2 * 60 * 1000;
/** A still older than this is never shown as the camera's picture (the worker's cap too). */
export const MAX_STALE_MS = 10 * 60 * 1000;
export const STALE_HEADER = 'X-Homeframe-Stale';
/** What the placeholder says when there is no picture recent enough to show. */
export const NO_PICTURE = 'Camera not responding';

/** "Stale · 4:02 PM" today, "Stale · Nov 23" before. Pure. */
export function staleLabel(takenMs, now = Date.now()) {
  const taken = new Date(takenMs);
  if (Number.isNaN(taken.getTime())) return 'Stale';
  const today = new Date(now);
  const sameDay = taken.toDateString() === today.toDateString();
  const when = sameDay
    // The house's clock format (core/format.js): the kitchen, whose browser
    // writes 24-hour times, said "Stale · 19:30" beside a 7:30 PM clock.
    ? formatTime(taken)
    : taken.toLocaleDateString(formatLocale(), { month: 'short', day: 'numeric' });
  return `Stale · ${when}`;
}

/** When the response says its picture was taken, if it is a stale copy; else null. */
export function staleSince(response, now = Date.now()) {
  const said = response?.headers?.get?.(STALE_HEADER);
  if (!said) return null;
  const at = Date.parse(said);
  if (!Number.isFinite(at)) return null;
  return now - at > STALE_AFTER_MS ? at : null;
}

/**
 * Fetches `url` and hands back an object URL for it and its staleness:
 * `{ src, stale }` (`stale` null, or the time it was taken). Rejects when
 * there is no picture at all.
 */
export async function loadSnapshot(url, { fetchFn = globalThis.fetch, now = Date.now, timeoutMs = SNAPSHOT_TIMEOUT_MS } = {}) {
  // Never for ever: without a service worker (the tablet over http, a Pi
  // without the secure-origin flag) a half-open fetch never settled, no
  // "Stale" label came, and every refresh added another hung request to the
  // six a host is allowed, until the page's own reads queued behind them.
  const controller = typeof AbortController === 'function' ? new AbortController() : null;
  const timer = controller ? setTimeout(() => controller.abort(), timeoutMs) : null;
  try {
    const response = await fetchFn(url, { credentials: 'same-origin', signal: controller?.signal });
    if (!response.ok) throw new Error(`snapshot ${response.status}`);
    const blob = await response.blob();
    return { src: URL.createObjectURL(blob), stale: staleSince(response, now()) };
  } finally {
    clearTimeout(timer);
  }
}

/** How long a camera still may take before it counts as no picture. */
export const SNAPSHOT_TIMEOUT_MS = 8000;

/**
 * Puts (or takes off) the "Stale · …" line on a tile or a camera cell.
 * `stale`: null (fresh: the line goes), the time the picture was taken, or
 * 'unavailable' (no picture recent enough: "Camera not responding").
 */
export function markStale(node, stale, now = Date.now()) {
  if (!node) return;
  let badge = node.querySelector(':scope > .hd-win__stale');
  if (stale === null || stale === undefined || stale === false) {
    badge?.remove();
    node.classList.remove('is-stale', 'is-unavailable');
    return;
  }
  if (!badge) {
    badge = node.ownerDocument.createElement('span');
    badge.className = 'hd-win__stale';
    node.appendChild(badge);
  }
  const unavailable = stale === 'unavailable';
  badge.textContent = unavailable ? NO_PICTURE : staleLabel(stale, now);
  node.classList.add('is-stale');
  node.classList.toggle('is-unavailable', unavailable);
}

/**
 * No picture came back. What was on the node stays, labelled with when it was
 * taken, while that is recent (`shownAt` within MAX_STALE_MS); past that it
 * goes, and the node is the "Camera not responding" placeholder. Returns true
 * when the picture was taken off (the caller frees its object URL).
 */
export function markNoPicture(node, shownAt, now = Date.now()) {
  if (!node) return false;
  if (Number.isFinite(shownAt) && now - shownAt <= MAX_STALE_MS) {
    markStale(node, now - shownAt > STALE_AFTER_MS ? shownAt : null, now);
    return false;
  }
  node.style.backgroundImage = '';
  markStale(node, 'unavailable', now);
  return true;
}

/* Stills this panel holds decoded, by snapshot URL (a tile's, a grid cell's).
 * A camera sheet shows the very picture that was there behind its live layer,
 * painted in the sheet's first frame. Given the bare URL instead, the <img>
 * fetched it again through the service worker and it landed ~300 ms after the
 * sheet rose: three or four frames of an empty box under the title (kitchen
 * Pi 5, uiqa crawl 2026-11-27). Whoever revokes an object URL releases it. */
const held = new Map();
// By camera, not by the fifteen-second tick (`t=`, pages/window-common.js
// snapshotFor): a camera opened from the grid half a minute after the grid
// came asked for the next tick's URL, missed, and rose empty all the same.
// The poster is only what shows until the live picture draws.
const camKey = (url) => String(url).replace(/[?&]t=[^&]*$/, '');

// Object URLs this registry owns (handed over with `adopt`): revoked when a
// newer picture of the same camera supersedes them. The rest belong to whoever
// made them (a tile revokes its own).
const owned = new Set();

// When each held still was taken, so a node painted from it says how old it is
// in the same frame (the "Stale" line landed a fetch later, over a drawn tile).
const heldTaken = new Map();

/** `src` (an object URL, decoded) is the latest picture at snapshot `url`.
 *  `adopt`: the registry owns it from now on and frees it once superseded. */
export function holdStill(url, src, { adopt = false, taken = Date.now() } = {}) {
  if (!url || !src) return;
  const key = camKey(url);
  const prev = held.get(key);
  held.set(key, src);
  heldTaken.set(key, Number.isFinite(taken) ? taken : Date.now());
  if (adopt) owned.add(src);
  if (prev && prev !== src && owned.has(prev)) {
    owned.delete(prev);
    // Later, not now: an <img> or a background asked for it a moment ago may
    // still be loading it. A picture already drawn keeps its decoded copy.
    setTimeout(() => URL.revokeObjectURL?.(prev), 5000);
  }
}

/** Hand `src` to the registry if it is the camera's current still (true), so
 *  its maker need not revoke it; false: not held, the maker frees it. */
export function adoptStill(src) {
  for (const s of held.values()) {
    if (s === src) {
      owned.add(src);
      return true;
    }
  }
  return false;
}

/* The camera's last still from the service worker's own cache (backend
 * pages/sw.js keeps one per camera), so a page just loaded — after a deploy,
 * a reload, a night — shows a picture at once instead of an empty cell while
 * the camera answers (~300-600 ms). Only a recent one (MAX_STALE_MS), and
 * said to be old past STALE_AFTER_MS, like any other copy. Null when there is
 * none. Held (and owned) by the registry. */
export async function cachedStill(url, { now = Date.now } = {}) {
  try {
    const cache = await globalThis.caches?.open?.('hd-pictures');
    if (!cache) return null;
    const at = new URL(url, globalThis.location?.href);
    const hit = await cache.match(at.origin + at.pathname);
    if (!hit) return null;
    const taken = Date.parse(hit.headers.get('date') || '');
    if (!Number.isFinite(taken) || now() - taken > MAX_STALE_MS) return null;
    const src = URL.createObjectURL(await hit.blob());
    holdStill(url, src, { adopt: true, taken });
    return { src, stale: now() - taken > STALE_AFTER_MS ? taken : null };
  } catch {
    return null;
  }
}

/** How long a newer still takes to cross-fade over the one shown. */
export const STILL_FADE_MS = 300;

/**
 * Put a decoded still on `node` (a camera tile or cell, as its background).
 * Over a picture already there it cross-fades (opacity, composited: a layer
 * under the node's own content, window.css `.hd-still-fade`), then becomes
 * the background; with nothing shown yet it fades in over the placeholder.
 * `instant`: no fade (a picture the panel already holds, on a node being built).
 */
export function paintStill(node, src, { instant = false } = {}) {
  if (!node) return;
  const doc = node.ownerDocument;
  const reduced = doc.documentElement.dataset.tier === 'low'
    || globalThis.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches;
  node.querySelectorAll(':scope > .hd-still-fade').forEach((layer) => layer.remove());
  if (instant || reduced || typeof globalThis.requestAnimationFrame !== 'function') {
    node.style.backgroundImage = `url("${src}")`;
    return;
  }
  const layer = doc.createElement('i');
  layer.className = 'hd-still-fade';
  layer.setAttribute('aria-hidden', 'true');
  layer.style.backgroundImage = `url("${src}")`;
  node.prepend(layer);
  const done = () => {
    if (layer.parentNode !== node) return;
    node.style.backgroundImage = `url("${src}")`;
    layer.remove();
  };
  // Shown at 0 for a frame, then to 1: the transition needs a start.
  globalThis.requestAnimationFrame(() => {
    layer.classList.add('is-in');
    setTimeout(done, STILL_FADE_MS + 50);
  });
}

/**
 * When the held still of snapshot `url` was taken, as markStale takes it: the
 * time when it is older than STALE_AFTER_MS, else null (fresh, or not held).
 */
export function heldStillStale(url, now = Date.now()) {
  const taken = url ? heldTaken.get(camKey(url)) : undefined;
  return Number.isFinite(taken) && now - taken > STALE_AFTER_MS ? taken : null;
}

/** When the held still of snapshot `url` was taken, or NaN. */
export function heldStillTaken(url) {
  const taken = url ? heldTaken.get(camKey(url)) : undefined;
  return Number.isFinite(taken) ? taken : NaN;
}

/** The decoded object URL held for the camera of snapshot `url`, or null. */
export function heldStill(url) {
  return (url && held.get(camKey(url))) || null;
}

/** `src` is about to be revoked: no longer offered. */
export function releaseStill(src) {
  for (const [url, s] of held) {
    if (s === src) {
      held.delete(url);
      heldTaken.delete(url);
    }
  }
  owned.delete(src);
}
