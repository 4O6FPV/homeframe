/**
 * The window's small pieces, built in one place (component-names.test.js):
 * the pill buttons its sheets and cards end with, a row of them, and the
 * close button every sheet carries.
 */

import { el, icon as iconEl, NAME } from '../core/dom.js';
import { ICONS } from '../core/icons.js';
import { formatTime } from '../core/format.js';
import { formatLocale } from '../core/i18n.js';

/* Text that is (usually) a name, isolated from what is around it (dir=auto);
 * one whose caller isolated a name inside its own words ("{room} · 2 lights",
 * core/format.js isolate) keeps the window's direction, or a right-to-left
 * name first would turn the whole line around. */
const nameAttrs = (text) => (String(text ?? '').includes('\u2068') ? {} : NAME);

/** A pill button: text, an icon, or both; `solid` is the one primary. Its
 * text is often a name (a room, a scene, a speaker): isolated (nameAttrs). */
export function chip(text, onClick, { solid = false, iconName = null, label = null } = {}) {
  // Seen at once when pressed: pressFeedback (below), for every control in the window.
  return el('button', {
    class: ['hd-win__chip', solid ? 'is-solid' : null, iconName && !text ? 'is-round' : null],
    attrs: { type: 'button', 'data-control': '', ...(label ? { 'aria-label': label } : {}) },
    children: [...(iconName ? [iconEl(ICONS[iconName] ?? ICONS.sensor)] : []), ...(text ? [el('span', { text, attrs: nameAttrs(text) })] : [])],
    on: { click: onClick },
  });
}

/** A wrapping row of chips. */
export function chips(children, extraClass = null) {
  return el('div', { class: ['hd-win__chips', extraClass], children: children.filter(Boolean) });
}

/**
 * The level a sheet's slider stands at, in words ("40%") — Sleep sounds' and
 * each of Volume's rows: one readout, so the two sheets read alike.
 */
export function levelReadout(text = '') {
  return el('span', { class: 'hd-sleep__level', text });
}

/** A sheet's one line of what is so ("Nothing playing", where a level lives). */
export function sheetNote(text = '') {
  return el('p', { class: 'hd-sleep__now', text });
}

export function closeButton(onClick, label = 'Close') {
  return el('button', {
    class: 'hd-win__close',
    attrs: { type: 'button', 'aria-label': label, 'data-control': '' },
    children: [iconEl(ICONS.close)],
    on: { click: onClick },
  });
}

/** A titled block inside a sheet: the room sheet's lights, a light's colour, a TV's remote. */
export function section({ title, icon = null, domain = null, children = [], extraClass = null }) {
  return el('section', {
    class: ['hd-win__section', domain ? `hd-win__section--${domain}` : null, extraClass],
    children: [
      el('h2', {
        class: 'hd-win__section-title',
        children: [...(icon ? [iconEl(ICONS[icon] ?? ICONS.sensor)] : []), el('span', { text: title ?? '', attrs: nameAttrs(title) })],
      }),
      ...children.filter(Boolean),
    ],
  });
}

/**
 * The sheet over the picture: a dimmed backdrop (a tap on it closes), the
 * frosted sheet, its close, and a Back when the sheet was opened from
 * another. `split` lays two sections side by side. The window's navigation
 * stack (window-nav.js) makes the same frame a page (`is-page`: the whole
 * glass, in from the side) and hides Back at the bottom of the stack.
 */
export function sheetFrame({ children, onClose, onBack = null, split = false, extraClass = null, label = null }) {
  const body = el('div', {
    class: ['hd-win__sheet', split ? 'is-split' : null, extraClass],
    children: [
      ...(onBack ? [el('button', {
        class: 'hd-win__back',
        attrs: { type: 'button', 'aria-label': 'Back', 'data-control': '' },
        children: [iconEl(ICONS.chevronLeft), el('span', { text: 'Back' })],
        on: { click: onBack },
      })] : []),
      closeButton(onClose),
      ...children,
    ],
  });
  markScroll(body);
  labelSheet(body, label);
  return { overlay: overlayFrame([body], onClose), body };
}

let sheetIds = 0;

/** A sheet is a modal dialog (window-focus.js holds its focus): a screen
 * reader reads the sheet, not the board under it. It is named by what it is
 * for (`label`: a room's page, the room's lights, a speaker's music), which a
 * sheet of several sections must say, as its first section's title names only
 * that section ("Lights" for a room's whole page); a sheet with one titled
 * section is named by that title, which is what it is for. */
function labelSheet(body, label = null) {
  body.setAttribute('role', 'dialog');
  body.setAttribute('aria-modal', 'true');
  if (label) {
    body.setAttribute('aria-label', label);
    return;
  }
  const title = body.querySelector('.hd-win__section-title');
  if (!title) return;
  title.id ||= `hd-win-sheet-title-${++sheetIds}`;
  body.setAttribute('aria-labelledby', title.id);
}

/** Whether a sheet has more below than shows: `has-more`, and `at-end` once it is scrolled there. */
export function markScroll(body) {
  const check = () => {
    const more = body.scrollHeight > body.clientHeight + 2;
    body.classList.toggle('has-more', more);
    body.classList.toggle('at-end', more && body.scrollTop + body.clientHeight >= body.scrollHeight - 4);
  };
  body.addEventListener('scroll', check, { passive: true });
  /* Decided by layout, not by the clock: re-asked at 400 and 1500 ms, a sheet
   * whose list arrived in between showed its "more below" fade pop in late.
   * A ResizeObserver answers after layout and before paint, on the sheet's own
   * box and on each of its children (what loads late grows a child, not the
   * sheet); a MutationObserver puts each new child under watch. */
  const RO = globalThis.ResizeObserver;
  if (typeof RO !== 'function') {
    // No observer (an old engine, jsdom): on the glass, and once what loads late is in.
    globalThis.requestAnimationFrame?.(() => globalThis.requestAnimationFrame(check));
    for (const ms of [400, 1500]) setTimeout(check, ms);
    return;
  }
  let seen = false;
  const sizes = new RO(() => {
    if (body.isConnected) seen = true;
    else if (seen) {
      // Taken off the glass: nothing more to decide.
      sizes.disconnect();
      kids?.disconnect();
      return;
    }
    check();
  });
  sizes.observe(body);
  for (const child of body.children) sizes.observe(child);
  const MO = globalThis.MutationObserver;
  const kids = typeof MO === 'function'
    ? new MO((records) => {
      for (const record of records) {
        for (const node of record.addedNodes) if (node instanceof Element) sizes.observe(node);
      }
      // A child gone shrinks the content without resizing anything still watched.
      if (records.some((record) => record.removedNodes.length)) check();
    })
    : null;
  kids?.observe(body, { childList: true });
}

/** A small uppercase caption above a group: "Play on", "Mode", "White". */
export function label(text, extraClass = null) {
  // A room's or a routine's name too (window-house.js, window-chores.js).
  return el('div', { class: ['hd-win__label', extraClass], text, attrs: nameAttrs(text) });
}

export function rows(children) {
  return el('div', { class: 'hd-win__rows', children });
}

/** A row in a sheet: a light, a blind, a lock. `extra` names its kind (--light, --solo). */
export function row(children, extra = []) {
  return el('div', { class: ['hd-win__row', ...extra], children });
}

/** A row's name as a button that opens what it names: a light's own sheet, an event. */
export function rowOpen(children, onClick, ariaLabel = null) {
  return el('button', {
    class: 'hd-win__row-open',
    attrs: { type: 'button', 'data-control': '', ...(ariaLabel ? { 'aria-label': ariaLabel } : {}) },
    children,
    on: { click: onClick },
  });
}

/** A row's name (a light, a chore, an event): isolated (nameAttrs), as it is usually a name. */
export function rowName(text = '') {
  return el('span', { class: 'hd-win__row-name', text, attrs: nameAttrs(text) });
}

export function rowLevel() {
  return el('span', { class: 'hd-win__row-level' });
}

/** A person's round photo (or initial): the quiet row's faces and the People rows. */
export function faceCircle(children = []) {
  return el('span', { class: 'hd-win__facecircle', children });
}

/** The on/off pill; `is-on` is the caller's to set. Its hit area is a full finger (CSS). */
export function switchButton(ariaLabel, onClick) {
  return el('button', {
    class: 'hd-win__switch',
    attrs: { type: 'button', 'aria-label': ariaLabel, 'data-control': '' },
    on: { click: onClick },
  });
}

/** The dimmed layer every sheet and card sits on; a tap on the layer itself closes. */
export function overlayFrame(children, onClose, extraClass = null) {
  const overlay = el('div', {
    class: ['hd-win__overlay', extraClass],
    children,
    // A page (window-nav.js) has no outside to tap: its margin is not a way out.
    on: { click: (event) => { if (event.target === overlay && !overlay.classList.contains('is-page')) onClose(); } },
  });
  return overlay;
}

/**
 * A switch that answers the finger, not the round trip.
 *
 * Measured on the desk: Home Assistant's confirmation reached the glass
 * 560–680 ms after the tap, and a switch that sat still that long read as a
 * missed tap. `press(to)` shows the new state at once; `shown(real)` keeps
 * showing it until HA agrees or `ms` passes, then follows HA — so a refusal
 * still reverts, a little later, instead of lying.
 */
export function optimistic(ms = 4000) {
  let pending = null;
  return {
    press(to) {
      pending = { to, until: Date.now() + ms };
    },
    shown(real) {
      if (pending && Date.now() < pending.until && real !== pending.to) return pending.to;
      pending = null;
      return real;
    },
  };
}

/**
 * A chip that asks by being pressed twice: the first tap turns it into the
 * question ("Tap again to close"), the second within four seconds acts. The
 * window's way of confirming — the classic dialog was a different design
 * cutting in over the photo.
 */
export function confirmChip(text, armedText, onConfirm, opts = {}) {
  let armed = null;
  const node = chip(text, () => {
    if (armed) {
      clearTimeout(armed);
      armed = null;
      node.classList.remove('is-armed');
      node.querySelector('span').textContent = text;
      onConfirm();
      return;
    }
    node.querySelector('span').textContent = armedText;
    node.classList.add('is-armed');
    armed = setTimeout(() => {
      armed = null;
      node.classList.remove('is-armed');
      node.querySelector('span').textContent = text;
    }, 4000);
  }, opts);
  return node;
}

/** A short line at the top of the glass, in the window's language, that leaves by itself. */
export function note(text, tone = 'info') {
  return el('div', { class: ['hd-win__note', `is-${tone}`], attrs: { role: 'status' }, text });
}

/** Home Assistant's mode words, as a person says them. */
export const HVAC_WORDS = { off: 'Off', heat: 'Heat', cool: 'Cool', heat_cool: 'Heat & cool', auto: 'Auto', dry: 'Dry', fan_only: 'Fan' };
const STATE_WORDS = {
  on: 'On', off: 'Off', home: 'Home', not_home: 'Away', open: 'Open', closed: 'Closed', opening: 'Opening',
  closing: 'Closing', locked: 'Locked', unlocked: 'Unlocked', locking: 'Locking', unlocking: 'Unlocking',
  jammed: 'Jammed', idle: 'Idle', playing: 'Playing', paused: 'Paused', standby: 'Standby', heating: 'Heating',
  cooling: 'Cooling', preheating: 'Warming up', drying: 'Drying', fan: 'Fan', defrosting: 'Defrosting',
  ...HVAC_WORDS,
};

/**
 * A state in words for a person: "Away", "Heat & cool", "—" for one Home
 * Assistant cannot read. The window showed "unavailable · closed", "heat_cool"
 * and "not_home" where a state had no words of its own (review, 2026-10-29).
 */
export function stateWords(state) {
  const s = typeof state === 'object' && state !== null ? state.state : state;
  if (s === undefined || s === null || s === '' || s === 'unavailable' || s === 'unknown') return '—';
  const raw = String(s);
  if (STATE_WORDS[raw]) return STATE_WORDS[raw];
  // A number keeps its unit; any other word reads as words.
  if (typeof state === 'object' && Number.isFinite(Number(raw))) {
    const unit = state.attributes?.unit_of_measurement;
    return unit ? `${raw} ${unit}` : raw;
  }
  const spaced = raw.replace(/_/g, ' ');
  return spaced.charAt(0).toUpperCase() + spaced.slice(1);
}

/**
 * A board line's state in words, or '' to leave the line out: a sensor that
 * says nothing useful ("None", gone) is not a line, a timestamp is a time
 * ("Sun 1 AM", not "2026-11-29T06:00:00+00:00"), a number keeps its unit, a
 * word reads as words ("Dryer None" and the ISO string were on every board:
 * UI sign-off, edge house).
 */
const NOTHING = new Set(['', 'unavailable', 'unknown', 'none', 'null', 'nan', 'undefined']);
const ISO_TIME = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/;
export function lineWords(state, now = new Date()) {
  if (!state || state.state === null || state.state === undefined) return '';
  const raw = String(state.state).trim();
  if (NOTHING.has(raw.toLowerCase())) return '';
  if (state.attributes?.device_class === 'timestamp' || ISO_TIME.test(raw)) {
    const when = new Date(raw);
    if (Number.isNaN(when.getTime())) return '';
    const sameDay = when.toDateString() === now.toDateString();
    const day = sameDay ? '' : `${when.toLocaleDateString(formatLocale(), { weekday: 'short' })} `;
    return `${day}${formatTime(when)}`;
  }
  return stateWords(state);
}

/** A number that is really there: null, '' and NaN are not 0°. */
export function hasNumber(value) {
  return value !== null && value !== undefined && value !== '' && Number.isFinite(Number(value));
}

/**
 * Every press in the window is seen at once and for a moment after: a scene, a
 * timer, a colour, a remote key otherwise showed nothing until Home Assistant
 * (or the TV) answered half a second later, and read as a missed tap
 * (uicrawl, 2026-10-29). Delegated, so sheets built later are covered.
 */
export function pressFeedback(root, ms = 450) {
  const controlOf = (event) => {
    // A field too: it focuses (and its keyboard rises) only on the lift.
    const control = event.target instanceof Element ? event.target.closest('button, input, textarea, [data-control]') : null;
    return control && root.contains(control) ? control : null;
  };
  const press = (control, hold) => {
    control.classList.add('is-pressed');
    clearTimeout(control._pressed);
    control._pressed = hold ? null : setTimeout(() => control.classList.remove('is-pressed'), ms);
  };
  /* Seen on the finger's touch, not on its lift: a click only fires at the
   * pointerup, so a tap's first visible change came 150-190 ms after the touch
   * on the walls (uiqa, 2026-11-26) — over the 100 ms a press must answer in
   * (UI-STANDARDS RESP-1). Held while the finger is down; a drag (a scroll)
   * takes it off again, and the click, if it comes, keeps it for `ms`. */
  /* A release that never arrives (swallowed by something at document capture,
   * a finger that left the glass during a layer change, a capture lost to a
   * removed node) must not hold the light on: each new touch takes the last
   * one's off, a lost capture or a cancel takes it off, and a hold that has
   * heard nothing for HOLD_MAX_MS lets go by itself. */
  const HOLD_MAX_MS = 2000;
  let down = null;
  const release = () => {
    if (!down) return;
    clearTimeout(down.safety);
    const { control } = down;
    down = null;
    return control;
  };
  root.addEventListener('pointerdown', (event) => {
    const previous = release();
    const control = controlOf(event);
    if (previous && previous !== control) {
      clearTimeout(previous._pressed);
      previous.classList.remove('is-pressed');
    }
    if (!control || control.disabled) return;
    down = { control, id: event.pointerId, x: event.clientX, y: event.clientY };
    down.safety = setTimeout(() => {
      if (down?.control !== control) return;
      release();
      control.classList.remove('is-pressed');
    }, HOLD_MAX_MS);
    press(control, true);
  }, { capture: true, passive: true });
  const lift = (event) => {
    if (!down) return;
    // Another finger's release is not this one's (when the engine tells them apart).
    if (down.id !== undefined && event.pointerId !== undefined && event.pointerId !== down.id) return;
    const control = release();
    if (event.type === 'pointerup') press(control, false);
    else control.classList.remove('is-pressed');
  };
  root.addEventListener('pointerup', lift, { capture: true, passive: true });
  root.addEventListener('pointercancel', lift, { capture: true, passive: true });
  root.addEventListener('lostpointercapture', lift, { capture: true, passive: true });
  root.addEventListener('pointermove', (event) => {
    if (!down || (Math.abs(event.clientX - down.x) < 12 && Math.abs(event.clientY - down.y) < 12)) return;
    release().classList.remove('is-pressed');
  }, { capture: true, passive: true });
  // A click without a pointer (a key, a script): seen for a moment all the same.
  root.addEventListener('click', (event) => {
    const control = controlOf(event);
    if (!control) return;
    /* A finger's tap focused the control (a button takes focus on its press),
     * and whatever the tap opens or closes lets that focus go as its layer
     * goes inert (core/layer.js letGo). Let go there, `blur()` forced a style
     * (and layout) pass of everything the handler had just changed: Find
     * music's whole page put back (230 ms of forced layout) or taken away
     * (a 280 ms forced restyle) inside the tap's task, on the desk Pi 3
     * (CDP traces, 2026-11-28). Let go here, before any handler has changed
     * a thing, it is a pass over nothing. A key's click (detail 0) keeps its
     * focus: whoever moves with keys keeps their place. Fields keep theirs:
     * a field's focus is its keyboard (core/keyboard.js). */
    if (event.detail > 0 && !/^(INPUT|TEXTAREA)$/.test(control.tagName)) {
      const active = globalThis.document?.activeElement;
      if (active && active !== globalThis.document.body && control.contains(active)) active.blur?.();
    }
    press(control, false);
    /* A press that opened something (a sheet, a page over it) has done its
     * job: the control is under the new layer now. Held there for its 450 ms
     * it changed once more, behind the sheet, after the sheet had landed — a
     * late repaint, and every open "settled" at ~550 ms (uiqa crawl,
     * kitchen, 2026-11-27). Asked once the click's changes are laid out. */
    const raf = globalThis.requestAnimationFrame;
    if (typeof raf !== 'function') return;
    raf(() => {
      if (!control.isConnected || !control.classList.contains('is-pressed')) return;
      const r = control.getBoundingClientRect();
      const hit = r.width ? globalThis.document?.elementFromPoint?.(r.x + r.width / 2, r.y + r.height / 2) : null;
      if (control.closest('[inert]') || (hit && !control.contains(hit) && !hit.contains(control))) {
        clearTimeout(control._pressed);
        /* Under a screen still fading in (music mode over the House menu),
         * taken off now it re-rastered a full-width tile of the menu's sheet
         * on the GPU right before the screen's first frame (~17 ms, Pi 5
         * traces, 2026-11-28). The board under a screen is hidden once the
         * screen is opaque (detail/screen.js ENTER_HOLD_MS), so it comes off
         * then, where it costs nothing and is seen by no one. */
        if (control.closest('.is-suspended') && globalThis.document?.documentElement.classList.contains('hd-detail-entering')) {
          control._pressed = setTimeout(() => control.classList.remove('is-pressed'), ms);
          return;
        }
        control.classList.remove('is-pressed');
      }
    });
  }, true);
}


/** The first numeric reading among `states` (a room's temperature sensor), rounded, else null. */
export function roomReadingOf(states) {
  for (const s of states ?? []) {
    const text = String(s?.state ?? '').trim();
    const n = text === '' ? NaN : Number(text);
    if (Number.isFinite(n)) return Math.round(n);
  }
  return null;
}
