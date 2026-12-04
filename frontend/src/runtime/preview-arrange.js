/**
 * Arrange mode's live preview (#121, admin/components/BoardArrange.tsx): the
 * board editor frames this board's draft in a device (`?draft=1&arrange=draft`)
 * and posts the arrangement being edited, unsaved, as it changes. The board is
 * drawn again with it at once, through the mount gate like any remount, so
 * the preview is the real face at the real shape, not a picture of one.
 *
 * Shut on a wall: the pin is honored only on a draft load (an admin's session,
 * runtime/preview-pins.js; a load with `?token=` never pins), and only the page
 * that framed this one (same origin, `window.parent`) is heard. A draft load
 * caches nothing (core/connection.js), so an arrangement posted here never
 * becomes what this browser paints first on an ordinary load.
 *
 * The message is `{ type: 'homeframe:preview', arrange }` (an arrangement, or
 * null for none). On start this page posts `{ type: 'homeframe:preview-ready' }`
 * so the editor can send the arrangement it has.
 */

import { PREVIEW_MESSAGE, READY_MESSAGE } from './preview-theme.js';

export function startArrangePreview({ pins, apply, win = typeof window !== 'undefined' ? window : null } = {}) {
  if (!pins?.arrange || !pins?.draft || !win) return null;
  const framed = win.parent && win.parent !== win;
  if (!framed) return null;
  const onMessage = (event) => {
    if (event.source !== win.parent || event.origin !== win.location.origin) return;
    const data = event.data;
    if (!data || typeof data !== 'object' || data.type !== PREVIEW_MESSAGE || !('arrange' in data)) return;
    const layer = data.arrange && typeof data.arrange === 'object' && !Array.isArray(data.arrange) ? data.arrange : null;
    apply(layer);
  };
  win.addEventListener('message', onMessage);
  win.parent.postMessage({ type: READY_MESSAGE }, win.location.origin);
  return () => win.removeEventListener('message', onMessage);
}

/**
 * The board drawn again with an arrangement: the connection's board takes it
 * (so a later remount, a hello after a reconnect, keeps it) and the renderer
 * mounts it through the gate. Nothing to draw yet: it waits for the hello.
 */
export function arrangeRemount(rt, pageId = null) {
  let wanted;
  const draw = () => {
    const { connection, renderer, mountGate } = rt;
    if (!connection.dashboard || wanted === undefined) return;
    connection.dashboard = { ...connection.dashboard, arrange: wanted };
    mountGate.run('preview-arrange', () => {
      renderer.mount(connection.dashboard, connection.profile, connection.states, renderer.pageId ?? pageId);
    });
  };
  rt.connection.on('hello', () => {
    if (wanted !== undefined && rt.connection.dashboard?.arrange !== wanted) draw();
  });
  return (layer) => {
    wanted = layer;
    draw();
  };
}
