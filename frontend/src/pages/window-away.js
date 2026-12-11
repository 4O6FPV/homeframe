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

/** The words, on the control and in the note a press gets: the pill's own. */
export const awayWords = () => t('house.away');
/** The same in two words, for a control with no room for the sentence (a small tile). */
export const awayWordsShort = () => t('house.away.short');

/** Whether a board tile's action goes through Home Assistant. */
export function tileNeedsHouse(tile) {
  // Pets fed (#157) is the chores' own record: Homeframe's, not Home Assistant's.
  if (!tile || tile.kind === 'page' || tile.kind === 'pets') return false;
  // A camera by its Frigate name is read by Homeframe itself, not through Home Assistant.
  if (tile.kind === 'camera' && tile.camera) return false;
  return needsHouse([...(Array.isArray(tile.entities) ? tile.entities : []), tile.entity]);
}

/** The reason's line: hidden until Home Assistant is away. The caller places it. */
export function awayReason(extraClass = null) {
  return el('span', { class: ['hd-win__away', extraClass], attrs: { hidden: '' } });
}

let reasonIds = 0;
/** What a finger drags rather than presses: held still while away (a click still says why). */
const DRAGGED = '.hd-slider, [role="slider"], input[type="range"]';

/**
 * One control, or a card or sheet of them, that follows Home Assistant.
 *
 * `paint()` puts the state on: `is-house-away` on the node, the reason shown,
 * and `aria-disabled` on the controls (put back as it was when Home Assistant
 * returns). Never the `disabled` attribute: a press must still be heard, to be
 * answered with the reason.
 *
 * A card (`own: false`) stops the presses of everything in it and says the
 * reason; its controls are described by the reason's line. `skip` is a
 * selector (or a test of the pressed node) for what stays live in it (a
 * sheet's Back and Close); `needs` may be a function, asked at each paint. A single
 * button (`own: true`) asks `blocked()` in its own click handler instead,
 * where it holds on every browser (listeners on the pressed node itself run
 * in the order they were added on an old WebKit, capture or not). `short`
 * shows the two-word form, with the sentence as the control's description.
 */
export function houseGate(node, { reason = null, needs = true, own = false, say = null, skip = null, short = false } = {}) {
  let shown = false;
  let holding = false;
  const spared = (target) => Boolean(skip && target instanceof Element && (typeof skip === 'function' ? skip(target) : target.closest(skip)));
  const controls = () => (own ? [node]
    : [...node.querySelectorAll('button, [data-control], [role="button"], [role="slider"], input')].filter((c) => !spared(c)));
  if (!own) {
    node.addEventListener('click', (event) => {
      if (!shown || spared(event.target)) return;
      event.preventDefault();
      event.stopPropagation();
      say?.(awayWords());
    }, true);
    node.addEventListener('pointerdown', (event) => {
      if (!shown || !(event.target instanceof Element) || !event.target.closest(DRAGGED)) return;
      event.stopPropagation();
    }, true);
  }
  const hold = (control) => {
    if (control._houseWas) return;
    control._houseWas = {
      disabled: control.getAttribute('aria-disabled'),
      described: control.getAttribute('aria-describedby'),
      description: control.getAttribute('aria-description'),
    };
    control.setAttribute('aria-disabled', 'true');
    // A lone button holds the reason in its own name; a card's controls point at it.
    if (!own && reason && !control._houseWas.described) control.setAttribute('aria-describedby', reason.id);
    if (own && short && !control._houseWas.description) control.setAttribute('aria-description', awayWords());
  };
  const release = (control) => {
    const was = control._houseWas;
    if (!was) return;
    control._houseWas = null;
    if (was.disabled === null) control.removeAttribute('aria-disabled');
    else control.setAttribute('aria-disabled', was.disabled);
    if (!was.described && !own) control.removeAttribute('aria-describedby');
    if (own && short && !was.description) control.removeAttribute('aria-description');
  };
  function paint(away = haAway()) {
    const on = Boolean(away && (typeof needs === 'function' ? needs() : needs));
    // The words again each time: the screen's language can change where it stands.
    if (on && reason) setText(reason, short ? awayWordsShort() : awayWords());
    if (on !== shown) {
      shown = on;
      node.classList.toggle('is-house-away', on);
      if (reason) {
        reason.hidden = !on;
        if (!own && !reason.id) reason.id = `hd-away-${++reasonIds}`;
      }
    }
    // Every time while away: a row a sheet built since is held too.
    if (on) {
      holding = true;
      controls().forEach(hold);
    } else if (holding) {
      holding = false;
      for (const control of own ? [node] : node.querySelectorAll('[aria-disabled]')) release(control);
    }
  }
  return { paint, blocked: () => shown };
}

/**
 * A sheet whose controls are all Home Assistant's (a light, a room, the
 * doors): the reason at its top, everything in it held but Back and Close.
 */
export function sheetGate(overlay, say) {
  const body = overlay.querySelector('.hd-win__sheet') ?? overlay;
  const skip = '.hd-win__back, .hd-win__close';
  const why = awayReason('hd-win__away--sheet');
  const first = [...body.children].find((child) => !child.matches(skip)) ?? null;
  body.insertBefore(why, first);
  return houseGate(body, { reason: why, say, skip });
}

/**
 * A line at the top of a sheet that mostly works without Home Assistant (Watch:
 * searching and requesting are Homeframe's own, playing on a TV is not): it
 * says what will not work, and holds nothing. `paint()` shows and hides it.
 */
export function sheetNotice(overlay, words) {
  const body = overlay.querySelector('.hd-win__sheet') ?? overlay;
  const why = awayReason('hd-win__away--sheet');
  why.setAttribute('role', 'status');
  const first = [...body.children].find((child) => !child.matches('.hd-win__back, .hd-win__close')) ?? null;
  body.insertBefore(why, first);
  return {
    paint(away = haAway()) {
      if (away) setText(why, words());
      why.hidden = !away;
    },
  };
}
