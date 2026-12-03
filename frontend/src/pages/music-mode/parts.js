/**
 * Music mode's small pieces, built in one place (component-names.test.js,
 * docs/UI-QUALITY.md "one component set"): the round icon button, the text
 * button, a cover, a list row, the empty line and the percent readout. The
 * queue, search, playlists, rooms and the player all build these here, so a
 * row or a button behaves the same in every pane.
 */

import { NAME, el, icon as iconEl, wordGap } from '../../core/dom.js';
import { ICONS } from '../../core/icons.js';
import { coverAt } from '../../core/music-mode.js';
import { revealWhenDecoded } from '../../core/picture-bg.js';

/** A round icon button on the touch floor. */
export function iconButton(name, label, onClick, { size = 22, className = '' } = {}) {
  const button = el('button', {
    class: ['hd-mm__btn', className],
    attrs: { type: 'button', 'aria-label': label, title: label },
    children: [iconEl(ICONS[name], { size })],
    on: { click: (event) => { event.stopPropagation(); onClick(event); } },
  });
  button._icon = name;
  return button;
}

/** Swap a button's glyph, only when it changed. */
export function setGlyph(button, name, size = 22) {
  if (button._icon === name) return;
  button._icon = name;
  button.replaceChildren(iconEl(ICONS[name], { size }));
}

/**
 * A text button: a verb in words. `className` adds a role (`is-primary`, or a
 * placement class). Like the icon button, the tap stops here, so a button
 * inside a row never also counts as a tap on the row. A way back ("← Now
 * playing") draws its arrow apart, unread, so a right-to-left page turns it
 * to point the way back there (runtime/css/rtl.css).
 */
export function textButton(text, onClick, className = '') {
  const back = typeof text === 'string' && text.startsWith('← ');
  return el('button', {
    class: ['hd-mm__textbtn', className],
    attrs: { type: 'button' },
    ...(back
      ? { children: [el('span', { class: 'hd-mm__back-arrow', attrs: { 'aria-hidden': 'true' }, text: '←' }), wordGap(), el('span', { text: text.slice(2) })] }
      : { text }),
    on: { click: (event) => { event.stopPropagation(); onClick(event); } },
  });
}

/** The same deterministic stand-in the music face draws for a missing cover. */
export function blankCover(title, className) {
  const text = String(title ?? '').trim();
  let hash = 0;
  for (let i = 0; i < text.length; i += 1) hash = (hash * 31 + text.charCodeAt(i)) % 360;
  return el('div', {
    class: [className, 'hd-mm__blank'],
    style: { '--art-hue': String(hash) },
    children: text ? [el('span', { text: [...text][0].toUpperCase() })] : [iconEl(ICONS.music, { size: 28 })],
  });
}

/** A cover image at `width`, falling back to the stand-in when it fails. */
export function coverImage(image, title, width, className) {
  const src = coverAt(image, width);
  if (!src) return blankCover(title, className);
  const img = el('img', {
    class: className,
    attrs: { src, alt: '', decoding: 'async', loading: 'lazy' },
  });
  img.addEventListener('error', () => img.replaceWith(blankCover(title, className)));
  // Whole once decoded, never drawn in (core/picture-bg.js).
  return revealWhenDecoded(img);
}

/**
 * A list row — a queue item, a search result, a playlist or one of its
 * tracks: the whole main part is one button (cover, title, a dim second
 * line), with the row's own buttons beside it.
 *
 * `label` is the main button's spoken name, `onOpen` its tap; `round` draws
 * the cover as a circle (an artist). `lead` goes before the main part (the
 * queue's grip), `after` after the buttons (a result's verb bar). `className`
 * and `dataset` land on the `li`.
 */
export function row({
  title, sub = '', image, label, onOpen = null, round = false,
  acts = [], lead = null, after = null, className = null, dataset, badge = '',
}) {
  const children = [
    coverImage(image, title, 96, ['hd-mm__thumb', round ? 'is-round' : null]),
    el('span', {
      class: 'hd-mm__rowtext',
      children: [
        el('b', { text: title, attrs: { ...NAME } }),
        sub ? el('small', { text: sub }) : null,
        // Who added it, for the hosts (a guest's song, #67).
        badge ? el('small', { class: 'hd-mm__badge', text: badge, attrs: { dir: 'auto' } }) : null,
      ],
    }),
  ];
  /* A row nothing happens on (a guest's view of the queue) is not a button:
   * a press that does nothing is no answer at all. */
  const main = onOpen
    ? el('button', {
        class: 'hd-mm__rowmain',
        attrs: { type: 'button', 'aria-label': label },
        children,
        on: { click: () => onOpen() },
      })
    : el('div', { class: 'hd-mm__rowmain is-static', children });
  return el('li', {
    class: ['hd-mm__row', className],
    dataset,
    children: [lead, main, el('span', { class: 'hd-mm__rowacts', children: acts }), after],
  });
}

/** The quiet line a list says when it has nothing to show. */
export function emptyNote(text = '', className = null) {
  return el('p', { class: ['hd-mm__empty', className], text });
}

/** A level as words beside its slider ("40%"). */
export function percentReadout() {
  return el('span', { class: 'hd-mm__pct' });
}

/**
 * A menu of verbs that rises from the foot of the screen (the phone's row and
 * head menus): a title naming what it is about, a button per verb, Cancel
 * last. A destructive verb (`danger`) stands apart from the rest (TCH-2). It
 * lives inside music mode's own root, so it needs no second overlay layer, and
 * closes on Cancel, a tap on the scrim and Escape. A verb's tap closes it,
 * then acts.
 *
 * `open({ title, actions: [{ key, label, act, danger, disabled }], from })`;
 * `from` gets the focus back when it closes. `onToggle(open)` is told, so
 * what is under it can be made inert while it is up.
 */
export function createActionSheet({ onToggle = () => {} } = {}) {
  const title = el('h3', { class: 'hd-mm__sheettitle', attrs: { id: 'hd-mm-sheet-title', ...NAME } });
  const list = el('div', { class: 'hd-mm__sheetacts' });
  const cancel = el('button', {
    class: 'hd-mm__sheetbtn hd-mm__sheetcancel',
    attrs: { type: 'button' },
    text: 'Cancel',
    on: { click: (event) => { event.stopPropagation(); close(); } },
  });
  const box = el('div', { class: 'hd-mm__sheetbox', children: [title, list, cancel] });
  const root = el('div', {
    class: 'hd-mm__sheet',
    attrs: { role: 'dialog', 'aria-modal': 'true', 'aria-labelledby': 'hd-mm-sheet-title', hidden: '' },
    children: [box],
    on: {
      click: (event) => { if (event.target === root) close(); },
      keydown: (event) => {
        // Escape closes the menu, not the screen under it.
        if (event.key === 'Escape') {
          event.stopPropagation();
          event.preventDefault();
          close();
        }
      },
    },
  });
  let from = null;

  function open({ title: text, actions, from: origin = null }) {
    from = origin;
    title.textContent = text;
    list.replaceChildren(...actions.filter(Boolean).map((action) => el('button', {
      class: ['hd-mm__sheetbtn', action.danger ? 'is-danger' : null],
      attrs: { type: 'button', 'data-act': action.key, ...(action.disabled ? { disabled: '' } : {}) },
      text: action.label,
      on: { click: (event) => { event.stopPropagation(); close(); action.act(); } },
    })));
    root.hidden = false;
    onToggle(true);
    (list.querySelector('button:not([disabled])') ?? cancel).focus({ preventScroll: true });
  }

  function close() {
    if (root.hidden) return;
    root.hidden = true;
    onToggle(false);
    if (from?.isConnected) from.focus({ preventScroll: true });
    from = null;
  }

  return { root, open, close, get isOpen() { return !root.hidden; } };
}
