/**
 * Where this page is served from, for every URL the runtime builds.
 *
 * A screen opens the server directly, so a server path is the browser's path
 * and this is a no-op. The admin's previews (a board in a device frame) can be
 * opened inside Home Assistant, through its ingress, where the same server sits
 * under a prefix of Home Assistant's: the server names it in the page
 * (`<meta name="hf-base">`, backend auth/ingress.py) and every server path goes
 * through `withBase`. The admin has its own copy (frontend/admin/lib/base.ts).
 */

/** The prefix this page is served under: "" when opened directly. */
export function basePath() {
  if (typeof document === 'undefined') return '';
  return document.querySelector('meta[name="hf-base"]')?.getAttribute('content') ?? '';
}

/** A server path as the browser must ask for it; anything else unchanged. */
export function withBase(path) {
  if (typeof path !== 'string' || !path.startsWith('/') || path.startsWith('//')) return path;
  const base = basePath();
  return base && !path.startsWith(`${base}/`) ? `${base}${path}` : path;
}

/** A WebSocket URL for a server path on this page's own host. */
export function wsUrl(path, win = window) {
  const scheme = win.location.protocol === 'https:' ? 'wss:' : 'ws:';
  return `${scheme}//${win.location.host}${withBase(path)}`;
}
