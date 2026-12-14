/**
 * A custom tile on the window (#42, docs/CUSTOM-TILES.md): the card, the
 * sandboxed frame inside it, and the plain card that takes its place where
 * the tile does not run or was stopped.
 *
 * The frame is the boundary: `sandbox="allow-scripts"` and nothing more, so
 * the tile's document has an opaque origin (no cookies, no storage, no way
 * into this page), and the document it loads carries a policy with no network
 * at all (backend/homeframe/tiles/frame.py). Nothing the tile wrote is ever
 * put into this page: the board draws the card and its label, the tile draws
 * inside its own frame, and the two talk through core/custom-tiles.js, which
 * checks every message.
 */

import { BUDGET, canSandbox, crashGuard, createBridge, messageFrom, tilesOffHere } from '../core/custom-tiles.js';
import { withBase } from '../core/base.js';
import { el, NAME } from '../core/dom.js';
import { t as tr } from '../core/i18n.js';
import { postJson } from '../runtime/api.js';
import { glyph } from './window-common.js';

const SIZED = new Set(['s', 'l']);
/** One report per tile and reason for each page load: a screen says it once. */
const reported = new Set();

function storageOf() {
  try {
    return globalThis.localStorage ?? null;
  } catch {
    return null;
  }
}

/** The board's colors, for the tile to draw in: read off the card, never chosen by the tile. */
function themeOf(node, label) {
  try {
    const style = getComputedStyle(node);
    return {
      text: style.color,
      muted: getComputedStyle(label).color,
      accent: style.getPropertyValue('--hd-win-warm').trim() || style.color,
    };
  } catch {
    return {};
  }
}

/**
 * One custom tile, shaped like the row's other tiles (pages/window-tiles.js)
 * so the arrangement's order, size and rules apply to it as to any tile.
 *
 * @param {object} tile  `{ kind: 'custom', custom, label, placement, size? }`
 * @param {object} w     the face's shared state (pages/window.js)
 */
export function customTile(tile, w) {
  const placement = tile.placement ?? {};
  const label = el('div', {
    class: 'hd-win__tile-label',
    children: [glyph('tune'), el('span', { text: tile.label ?? '', attrs: { ...NAME } })],
  });
  const body = el('div', { class: 'hd-win__custom-body' });
  const node = el('div', {
    class: ['hd-win__tile', 'hd-win__tile--custom', SIZED.has(tile.size) ? `hd-win__tile--size-${tile.size}` : null],
    attrs: { 'data-custom-tile': String(tile.custom ?? '') },
    children: [label, body],
  });
  const guard = crashGuard({ tile: placement.tile, hash: placement.hash }, storageOf());
  let frame = null;
  let channel = null;
  let bridge = null;
  let bootTimer = null;

  function report(reason) {
    const key = `${placement.tile}:${placement.hash}:${reason}`;
    if (reported.has(key)) return;
    reported.add(key);
    postJson('/api/custom-tiles/report', {
      tile: placement.tile, hash: placement.hash, board: w.live?.dashboard?.id ?? 'unknown', reason,
    }).catch(() => { /* the card already says so; the admin hears next time */ });
  }

  /** The plain card: the board's own words, never the tile's. */
  function fallback(words) {
    clearTimeout(bootTimer);
    guard.left();
    bridge?.close();
    globalThis.removeEventListener?.('message', onMessage);
    globalThis.removeEventListener?.('pagehide', onLeave);
    try {
      channel?.port1.close();
    } catch { /* already closed */ }
    frame?.remove();
    frame = null;
    channel = null;
    node.classList.add('is-fallback');
    body.replaceChildren(el('span', { class: 'hd-win__custom-note', text: words }));
  }

  function stopped(reason) {
    // A tile that stopped answering may do it again: off this screen for a while.
    if (reason === 'unresponsive' || reason === 'load') guard.keepOff();
    guard.proven();
    report(reason);
    fallback(tr('window.custom.stopped'));
  }

  function onLeave() {
    // The page is leaving by itself: not a freeze, not a crash (core/custom-tiles.js `crashGuard`).
    guard.proven();
    guard.left();
  }

  function onMessage(event) {
    // Only this tile's own frame is listened to, and only its relay's two words.
    const from = frame ? messageFrom(event.source, frame.contentWindow) : null;
    if (from === 'inside') {
      // The tile itself (or a frame it made) posting to the board's window: it
      // talks down its port and nowhere else. Stopped at the first, so a tile
      // cannot fill the board's thread with messages its budget never counts.
      if (bridge) bridge.stop('protocol');
      else stopped('protocol');
      return;
    }
    if (from !== 'relay') return;
    const data = event.data;
    if (!data || typeof data !== 'object' || data.hf !== 'frame' || data.v !== 1) return;
    if (data.type === 'violation') {
      bridge?.stop('navigation');
      if (!bridge) stopped('navigation');
    } else if (data.type === 'boot') {
      // Again when the frame loaded again (the row was swapped and put back,
      // which reloads a frame): the old port is let go, without a verdict.
      bridge?.close();
      try {
        channel?.port1.close();
      } catch { /* already closed */ }
      channel = new MessageChannel();
      bridge = createBridge({
        placement,
        port: channel.port1,
        callService: (...args) => w.tileCall(...args),
        onStop: stopped,
        onProven: () => guard.proven(),
        attached: () => node.isConnected && !document.hidden,
        context: () => ({
          size: tile.size ?? 'm',
          locale: document.documentElement.lang || 'en',
          theme: themeOf(node, label),
        }),
      });
      clearTimeout(bootTimer);
      channel.port1.onmessage = (message) => bridge?.receive(message.data);
      bridge.states(w.live?.states ?? {});
      frame.contentWindow.postMessage({ hf: 'board', v: 1, type: 'port' }, '*', [channel.port2]);
    }
  }

  function start() {
    if (!placement.runs) {
      fallback(tr(placement.why === 'missing' ? 'window.custom.missing'
        : placement.why === 'revoked' ? 'window.custom.revoked' : 'window.custom.notHere'));
      return;
    }
    if (!canSandbox() || document.documentElement.dataset.tier === 'low') {
      fallback(tr('window.custom.notHere'));
      return;
    }
    // Not in WebKit nor Android's WebView (core/custom-tiles.js `tilesOffHere`): no frame,
    // so nothing of the tile is fetched.
    if (tilesOffHere()) {
      fallback(tr('window.custom.notInBrowser'));
      return;
    }
    const verdict = guard.verdict();
    if (verdict) {
      if (verdict === 'crash') report('crash');
      fallback(tr('window.custom.stopped'));
      return;
    }
    guard.loading();
    guard.running();
    globalThis.addEventListener('message', onMessage);
    globalThis.addEventListener('pagehide', onLeave);
    frame = el('iframe', {
      class: 'hd-win__custom-frame',
      attrs: {
        // Scripts and nothing else: no same-origin, forms, popups or top navigation.
        sandbox: 'allow-scripts',
        referrerpolicy: 'no-referrer',
        title: tile.label ?? '',
        src: withBase(`/api/custom-tiles/frame/${encodeURIComponent(placement.tile)}/${encodeURIComponent(placement.hash)}`),
      },
    });
    body.replaceChildren(frame);
    // The relay must say it booted within the load budget of the card being on
    // the glass (a frame loads only once it is); then the bridge's own clock runs.
    let wasOn = false;
    const arm = () => {
      bootTimer = setTimeout(() => {
        if (channel) return;
        if (node.isConnected && wasOn) stopped('load');
        else {
          wasOn = node.isConnected;
          arm();
        }
      }, BUDGET.loadMs);
    };
    arm();
  }

  start();
  return {
    tile,
    node,
    label,
    custom: {
      paint: (states) => bridge?.states(states),
      destroy() {
        // Leaving with the board is not a failure: no report, no keeping off.
        guard.proven();
        bridge?.close();
        clearTimeout(bootTimer);
        globalThis.removeEventListener?.('message', onMessage);
        globalThis.removeEventListener?.('pagehide', onLeave);
        try {
          channel?.port1.close();
        } catch { /* already closed */ }
        frame?.remove();
        frame = null;
      },
    },
  };
}
