/**
 * The Frame's widget as the runtime registers it: a host, with the Frame's
 * face (pages/frame.js: the slideshow, its transitions and its corner) loaded
 * by a dynamic import the first time a Frame draws.
 *
 * Only a Frame fetches it. Every other screen starts without a byte of it, so
 * the screens' start-up budget (NFR-2, scripts/check-bundle-budget.mjs) does
 * not carry a feature most screens never show.
 */

import { el } from '../core/dom.js';

let loading = null;
/** The face's module, fetched once. */
export function loadFrame() {
  loading ??= import('./frame.js');
  return loading;
}

const frameWidget = {
  type: 'frame',
  displayName: 'Frame',
  category: 'system',
  description: 'A display-only photo frame: the photos full screen, with a quiet corner.',
  defaultSize: { w: 24, h: 14 },
  minSize: { w: 8, h: 6 },
  configSchema: [],
  // The weather it reads can be any weather entity in view.
  watchesEverything: true,

  render(ctx) {
    // Black until the face arrives: a photo frame that flashes a theme's
    // ground before its first photo reads as broken.
    const host = el('div', { class: 'hd-frame-host' });
    host._fitPlan = () => ({ regions: [], steps: [] });
    host._destroy = () => {
      host._gone = true;
      host._face?.destroy();
    };
    // The host's own look, here rather than in a stylesheet: it shows before
    // the Frame's stylesheet has arrived.
    // Fixed, like the window's card (window.css .hd-wincard): the page's own
    // padding left an 8-pixel dark border round the photos on the CM4.
    Object.assign(host.style, { position: 'fixed', inset: '0', background: 'var(--hd-win-shadow)' });
    loadFrame().then(async ({ createFrameFace, frameStyles }) => {
      await frameStyles(document);
      if (host._gone) return;
      host._face = createFrameFace({ ...ctx, states: host._states ?? ctx.states });
      host.append(host._face.root);
    }).catch((error) => console.error('homeframe: frame face failed to load', error));
    return host;
  },

  update(host, ctx) {
    host._states = ctx.states;
    host._face?.update(ctx.states);
  },
};

export default frameWidget;
