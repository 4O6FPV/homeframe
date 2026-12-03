/**
 * Music mode — up next: the session's queue after the current track. A row
 * plays from there when tapped; its buttons move it up or down or remove it,
 * and its grip reorders it by drag. Up/down are the reliable path (keyboard,
 * a stiff finger, a screen reader); the drag is the quick one.
 *
 * On a phone (`menu`) the row is the title's: the grip, the row, and one ⋯
 * whose menu holds play now, play next, move up, move down and remove. Three
 * buttons beside a 390 px row left its title "T.." (2026-11-28). The drag
 * scrolls the list when the finger nears its top or bottom edge.
 */

import { el, icon as iconEl } from '../../core/dom.js';
import { isolate } from '../../core/format.js';
import { ICONS } from '../../core/icons.js';
import { clock } from '../../core/music-mode.js';
import { emptyNote, iconButton, row as listRow, textButton } from './parts.js';
import { t } from '../../core/i18n.js';

/** How far a finger must travel before a press on the grip is a drag. */
const DRAG_START_PX = 6;

/** How near the scroller's edge (px) a dragging finger scrolls it. */
const EDGE_PX = 56;

/* The rows built with the screen: more than the pane shows on the largest
 * glass. The rest of the window (up to ~180 rows, each a cover and four
 * icons) is built after, ROWS_PER_SLICE at a time in idle time, starting
 * once the screen's entrance is over (LATER_MS). Built all at once, a long
 * queue was a 220-325 ms task inside the tap that opened music mode (and on
 * every track change), and the screen's first frame waited for it (kitchen
 * Pi 5, 2026-11-27/28). */
export const FIRST_ROWS = 14;
const ROWS_PER_SLICE = 16;
const LATER_MS = 450;
const idle = (fn) => (typeof globalThis.requestIdleCallback === 'function'
  ? globalThis.requestIdleCallback(fn, { timeout: 250 })
  : setTimeout(fn, 16));
const cancelIdle = (id) => (typeof globalThis.cancelIdleCallback === 'function'
  ? globalThis.cancelIdleCallback(id)
  : clearTimeout(id));

/** A row's height before anything is laid out (the CSS's 56 px main part, its gap), per unit of scale. */
const ROW_EST_PX = 58;

/**
 * How many rows can be in view at most, before a layout says: the glass's
 * height in rows, at most FIRST_ROWS. The pane is shorter than the glass, so
 * this never builds a row too few; `fit()` measures the pane once it is laid
 * out (music mode built ahead, ./screen.js) and fills it exactly.
 */
export function rowsInView({ height = 0, scale = 1, zoom = 1 } = {}) {
  const row = ROW_EST_PX * (scale > 0 ? scale : 1) * (zoom > 0 ? zoom : 1);
  if (!(height > 0)) return FIRST_ROWS;
  return Math.max(1, Math.min(FIRST_ROWS, Math.ceil(height / row) + 1));
}

/**
 * `readOnly`: a guest's screen ("queue only", #67): the rows are read, never
 * played, moved or removed, and there is no Clear. `badges`: a host's screen
 * shows who added a guest's song (the server sends `added_by` only when the
 * admin chose it).
 */
export function createQueue({ controller, menu = null, firstRows = () => FIRST_ROWS, readOnly = false, badges = true }) {
  const list = el('ol', { class: 'hd-mm__queue', attrs: { 'aria-label': 'Up next' } });
  const empty = emptyNote(readOnly ? t('music.guest.emptyQueue') : 'Nothing queued. Search to add something.');
  const clear = textButton('Clear up next', () => controller.clearQueue());
  const more = emptyNote('', 'hd-mm__more');
  const root = el('div', { class: 'hd-mm__queuebox', children: [list, more, empty, clear] });
  let signature = '';
  let drag = null;
  /** The rest of the rows still to build: { timer, idle }. */
  let rest = null;

  function stopRest() {
    if (!rest) return;
    clearTimeout(rest.timer);
    if (rest.idle) cancelIdle(rest.idle);
    rest = null;
  }

  function rowFor(item, position, upcoming) {
    const title = item.title ?? item.name ?? '';
    const sub = [isolate(item.artist), item.duration ? clock(item.duration) : ''].filter(Boolean).join(' · ');
    const badge = badges && item.added_by ? t('music.guest.addedBy', { name: item.added_by }) : '';
    if (readOnly) {
      return listRow({
        title, sub, image: item.image, badge,
        className: item.pending ? 'is-pending' : null,
        dataset: { id: item.id, position },
      });
    }
    const grip = el('span', {
      class: 'hd-mm__grip',
      attrs: { 'aria-hidden': 'true' },
      children: [iconEl(ICONS.grip, { size: 20 })],
    });
    let acts;
    if (menu) {
      const more = iconButton('dotsVertical', `More for ${isolate(title)}`, () => menu.open({
        title,
        from: more,
        actions: [
          { key: 'play', label: 'Play now', act: () => controller.playIndex(item.id) },
          upcoming.first !== position && { key: 'next', label: 'Play next', act: () => controller.move(item.id, upcoming.first) },
          { key: 'up', label: 'Move up', act: () => controller.move(item.id, position - 1), disabled: upcoming.first === position },
          { key: 'down', label: 'Move down', act: () => controller.move(item.id, position + 1), disabled: upcoming.last === position },
          { key: 'remove', label: 'Remove from up next', act: () => controller.remove(item.id), danger: true },
        ],
      }), { className: 'hd-mm__rowmore' });
      acts = [more];
    } else {
      const up = iconButton('chevronUp', `Move ${isolate(title)} up`, () => controller.move(item.id, position - 1));
      const down = iconButton('chevronDown', `Move ${isolate(title)} down`, () => controller.move(item.id, position + 1));
      const remove = iconButton('close', `Remove ${isolate(title)}`, () => controller.remove(item.id), { className: 'hd-mm__remove' });
      up.disabled = upcoming.first === position;
      down.disabled = upcoming.last === position;
      acts = [up, down, remove];
    }
    const row = listRow({
      title,
      sub,
      image: item.image,
      badge,
      label: `Play ${isolate(title)} now`,
      onOpen: () => controller.playIndex(item.id),
      lead: grip,
      acts,
      className: item.pending ? 'is-pending' : null,
      dataset: { id: item.id, position },
    });
    grip.addEventListener('pointerdown', (event) => startDrag(event, row, item, position));
    return row;
  }

  function startDrag(event, row, item, position) {
    event.preventDefault();
    event.stopPropagation();
    const scroller = scrollerOf(list);
    drag = { id: event.pointerId, row, item, from: position, y0: event.clientY, moved: false, to: position,
      scroller, top0: scroller?.scrollTop ?? 0, y: event.clientY, raf: 0 };
    row.setPointerCapture?.(event.pointerId);
    row.addEventListener('pointermove', onDragMove);
    row.addEventListener('pointerup', onDragEnd);
    row.addEventListener('pointercancel', onDragEnd);
  }

  function onDragMove(event) {
    if (!drag || drag.id !== event.pointerId) return;
    drag.y = event.clientY;
    if (!drag.moved && Math.abs(event.clientY - drag.y0) < DRAG_START_PX) return;
    drag.moved = true;
    drag.row.classList.add('is-dragging');
    follow();
    // Near an edge of the list's scroller, the list scrolls under the finger.
    if (drag.scroller && !drag.raf) drag.raf = requestAnimationFrame(edgeScroll);
  }

  function edgeScroll() {
    if (!drag) return;
    drag.raf = 0;
    const box = drag.scroller.getBoundingClientRect();
    const step = drag.y < box.top + EDGE_PX ? -10 : drag.y > box.bottom - EDGE_PX ? 10 : 0;
    if (!step) return;
    const before = drag.scroller.scrollTop;
    drag.scroller.scrollTop += step;
    if (drag.scroller.scrollTop !== before) {
      follow();
      drag.raf = requestAnimationFrame(edgeScroll);
    }
  }

  /** The dragged row under the finger, and the slot it would land in. */
  function follow() {
    const dy = drag.y - drag.y0 + ((drag.scroller?.scrollTop ?? 0) - drag.top0);
    drag.row.style.transform = `translateY(${dy}px)`;
    const y = drag.y;
    // The slot under the finger: the row whose middle the finger has passed.
    const rows = [...list.children].filter((node) => node !== drag.row && node.dataset.upcoming === 'true');
    let to = drag.from;
    for (const other of rows) {
      const rect = other.getBoundingClientRect();
      const middle = rect.top + rect.height / 2;
      const pos = Number(other.dataset.position);
      if (pos > drag.from && y > middle) to = Math.max(to, pos);
      if (pos < drag.from && y < middle) to = Math.min(to, pos);
    }
    drag.to = to;
  }

  function onDragEnd(event) {
    if (!drag || drag.id !== event.pointerId) return;
    const { row, item, from, to, moved, raf } = drag;
    if (raf) cancelAnimationFrame(raf);
    drag = null;
    row.removeEventListener('pointermove', onDragMove);
    row.removeEventListener('pointerup', onDragEnd);
    row.removeEventListener('pointercancel', onDragEnd);
    row.classList.remove('is-dragging');
    row.style.transform = '';
    if (moved && to !== from) controller.move(item.id, to);
  }

  function scrollerOf(node) {
    for (let p = node.parentElement; p; p = p.parentElement) {
      const overflow = globalThis.getComputedStyle?.(p).overflowY ?? '';
      if (/(auto|scroll)/.test(overflow)) return p;
    }
    return null;
  }

  function paint(session) {
    const { index, items, offset = 0, total = items.length } = session.queue;
    // Beyond the window the server sent (up to 200 items): said, not drawn.
    const beyond = Math.max(0, total - offset - items.length);
    more.textContent = beyond ? `and ${beyond} more` : '';
    more.hidden = !beyond;
    const next = `${index}|${items.map((item) => `${item.id}:${item.pending ? 1 : 0}:${item.added_by ?? ''}`).join(',')}`;
    if (next === signature || drag) return;
    signature = next;
    stopRest();
    const start = Math.max(0, index + 1);
    const upcoming = { first: start, last: items.length - 1 };
    const build = (from, to) => {
      const rows = [];
      for (let position = from; position < to; position += 1) {
        const row = rowFor(items[position], position, upcoming);
        row.dataset.upcoming = 'true';
        rows.push(row);
      }
      return rows;
    };
    const now = Math.min(items.length, start + Math.max(1, Number(firstRows()) || FIRST_ROWS));
    list.replaceChildren(...build(start, now));
    const count = Math.max(0, items.length - start);
    empty.hidden = count > 0;
    clear.hidden = count === 0 || readOnly;
    if (now >= items.length) return;
    // The rest, after the entrance and a slice at a time; a newer paint
    // (stopRest) drops it, and a drag in progress waits it out.
    let at = now;
    const slice = (force = false) => {
      if (!rest) return;
      rest.idle = 0;
      if (drag && !force) {
        rest.idle = idle(() => slice());
        return;
      }
      watchScroll();
      grow(ROWS_PER_SLICE);
      if (rest) rest.idle = idle(() => slice());
    };
    /** `count` more rows at the end now (appended below what is seen: nothing in view moves). */
    const grow = (count) => {
      if (!rest || count <= 0) return;
      const to = Math.min(items.length, at + count);
      list.append(...build(at, to));
      at = to;
      if (at >= items.length) stopRest();
    };
    rest = { timer: setTimeout(() => { if (rest) rest.idle = idle(() => slice()); }, LATER_MS), idle: 0, slice, grow };
  }

  /* Scrolled toward the end of what is built, the next rows are built at
   * once rather than when idle time comes: a quick flick never reaches an
   * end that is not the queue's. Passive, and only while rows are waiting. */
  let scroller = null;
  const onScroll = () => {
    if (!rest || drag || !scroller) return;
    const last = list.lastElementChild;
    if (!last) return;
    const box = scroller.getBoundingClientRect();
    if (last.getBoundingClientRect().top - box.bottom <= box.height) rest.grow(ROWS_PER_SLICE);
  };
  function watchScroll() {
    if (scroller || !list.isConnected) return;
    scroller = scrollerOf(list);
    scroller?.addEventListener('scroll', onScroll, { passive: true });
  }
  function unwatchScroll() {
    scroller?.removeEventListener('scroll', onScroll, { passive: true });
    scroller = null;
  }

  /**
   * Up next filled to the pane it is laid out in, plus one row: called once
   * there is a layout to read (music mode built ahead, before it is shown),
   * never inside a tap. Rows past the pane's bottom wait for idle time or a
   * scroll toward them.
   */
  function fit() {
    if (!rest || !list.isConnected) return;
    watchScroll();
    const box = scroller ?? scrollerOf(list);
    const last = list.lastElementChild;
    if (!box || !last) return;
    const bottom = box.getBoundingClientRect().bottom;
    const rect = last.getBoundingClientRect();
    if (!(rect.height > 0)) return;
    const missing = Math.ceil((bottom - rect.bottom) / rect.height) + 1;
    if (missing > 0) rest.grow(missing);
  }

  return {
    root,
    paint,
    count: () => list.children.length,
    /** Builds the rows still waiting, now (a test; the screen read whole). */
    flush: () => {
      while (rest) {
        clearTimeout(rest.timer);
        if (rest.idle) cancelIdle(rest.idle);
        rest.slice(true);
      }
    },
    fit,
    destroy: () => {
      stopRest();
      unwatchScroll();
    },
  };
}
