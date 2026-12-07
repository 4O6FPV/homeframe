/**
 * Home Assistant away, said on the controls that need it (#151).
 *
 * A press with Home Assistant down was answered, but only after the press: the
 * tile looked as ready as ever until somebody tried it. A control that needs
 * Home Assistant now says so before: grayed, marked disabled for a screen
 * reader, with the reason in words on it, and a press says the same words.
 * It comes back by itself when Home Assistant does.
 *
 * "Away" is core/health.js `haAway`: what the server reports, after the same
 * wait as the pill, so a restart of a few seconds grays nothing. What needs
 * Home Assistant is decided from the entities a control names (`needsHouse`):
 * Homeframe's own calendars, lists and weather do not, and neither does a
 * control that names none (a page, a camera Homeframe reads itself).
 */

import { el, setText } from '../core/dom.js';
import { haAway, needsHouse } from '../core/health.js';
import { t } from '../core/i18n.js';

/** The words, on the control and in the note a press gets. */
export const awayWords = () => t('house.away');

/** Whether a board tile's action goes through Home Assistant. */
export function tileNeedsHouse(tile) {
  if (!tile || tile.kind === 'page') return false;
  // A camera by its Frigate name is read by Homeframe itself, not through Home Assistant.
  if (tile.kind === 'camera' && tile.camera) return false;
  return needsHouse([...(Array.isArray(tile.entities) ? tile.entities : []), tile.entity]);
}

/** The reason's line: hidden until Home Assistant is away. The caller places it. */
export function awayReason() {
  return el('span', { class: 'hd-win__away', attrs: { hidden: '' } });
}

let reasonIds = 0;

/**
 * One control, or a card of them, that follows Home Assistant.
 *
 * `paint()` puts the state on: `is-house-away` on the node, the reason shown,
 * and `aria-disabled` on the controls (put back as it was when Home Assistant
 * returns). Never the `disabled` attribute: a press must still be heard, to be
 * answered with the reason.
 *
 * A card (`own: false`) stops the presses of everything in it and says the
 * reason; its controls are described by the reason's line. A single button
 * (`own: true`) asks `blocked()` in its own click handler instead, where it
 * holds on every browser (listeners on the pressed node itself run in the
 * order they were added on an old WebKit, capture or not).
 */
export function houseGate(node, { reason = null, needs = true, own = false, say = null } = {}) {
  let shown = false;
  const controls = () => (own ? [node] : [...node.querySelectorAll('button, [data-control], [role="button"]')]);
  if (!own) {
    node.addEventListener('click', (event) => {
      if (!shown) return;
      event.preventDefault();
      event.stopPropagation();
      say?.(awayWords());
    }, true);
  }
  function paint(away = haAway()) {
    const on = Boolean(needs && away);
    // The words again each time: the screen's language can change where it stands.
    if (on && reason) setText(reason, awayWords());
    if (on === shown) return;
    shown = on;
    node.classList.toggle('is-house-away', on);
    if (reason) {
      reason.hidden = !on;
      if (!own && !reason.id) reason.id = `hd-away-${++reasonIds}`;
    }
    for (const control of controls()) {
      if (on) {
        control._houseWas = { disabled: control.getAttribute('aria-disabled'), described: control.getAttribute('aria-describedby') };
        control.setAttribute('aria-disabled', 'true');
        // A lone button holds the reason in its own name; a card's controls point at it.
        if (!own && reason && !control._houseWas.described) control.setAttribute('aria-describedby', reason.id);
      } else if (control._houseWas) {
        const was = control._houseWas;
        control._houseWas = null;
        if (was.disabled === null) control.removeAttribute('aria-disabled');
        else control.setAttribute('aria-disabled', was.disabled);
        if (!was.described) control.removeAttribute('aria-describedby');
      }
    }
  }
  return { paint, blocked: () => shown };
}
