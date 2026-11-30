/**
 * Where the admin is served from, for every URL it builds.
 *
 * Opened directly, the server's paths are the browser's: `/api/status` is
 * `/api/status`. Opened inside Home Assistant (the add-on's ingress), the
 * browser sees the same server under a prefix of Home Assistant's,
 * `/api/hassio_ingress/<token>`, and a bare `/api/status` would go to Home
 * Assistant itself. The server names the prefix in the shell
 * (`<meta name="hf-base">`, backend auth/ingress.py); everything the admin
 * fetches, opens or shows goes through `withBase`.
 */

/** The prefix this page is served under: "" when opened directly. */
export function basePath(): string {
  if (typeof document === 'undefined') return '';
  return document.querySelector('meta[name="hf-base"]')?.getAttribute('content') ?? '';
}

/** A server path as the browser must ask for it. Anything that is not a
 *  rooted path (a full URL, `blob:`, `data:`, a relative path) is left alone,
 *  and so is a path already under the prefix. */
export function withBase(path: string): string;
export function withBase(path: string | null | undefined): string | undefined;
export function withBase(path: string | null | undefined): string | undefined {
  if (path == null) return undefined;
  if (!path.startsWith('/') || path.startsWith('//')) return path;
  const base = basePath();
  return base && !path.startsWith(`${base}/`) ? `${base}${path}` : path;
}

/** A WebSocket URL for a server path, on this page's own host and scheme. */
export function wsUrl(path: string): string {
  const scheme = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
  return `${scheme}//${window.location.host}${withBase(path)}`;
}
