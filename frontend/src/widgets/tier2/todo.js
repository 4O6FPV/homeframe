/**
 * To-do / shopping (FR-W-8) — a parity widget, split out of `tier2.js`.
 */

import { NAME, el, setText } from '../../core/dom.js';
import { formatTime, friendlyName, isUnavailable } from '../../core/format.js';
import { formatDate, t } from '../../core/i18n.js';
import { openKeyboardFor } from '../../core/keyboard.js';
import { openControlSheet } from '../../core/sheet.js';
import { handOn, handedOnWords, shareText } from '../../pages/groceries-share.js';
import { createTile, updateTile } from '../base.js';
import { detailsButton, hasDetails, taskDetails, taskFields } from './todo-details.js';

/** "3 items" — the compact face's whole answer. A todo entity's state *is*
 *  the count of items still needing action, so the face costs no fetch. */
export function todoCountText(state) {
  const count = Number(state?.state);
  if (!Number.isFinite(count)) return t('todo.face.list');
  return t('todo.face.count', { count });
}

export const todoWidget = {
  type: 'todo',
  displayName: 'To-do list',
  category: 'entity',
  defaultSize: { w: 3, h: 2 },
  minSize: { w: 2, h: 1 },
  supportedDomains: ['todo'],
  configSchema: [
    { key: 'entity_id', type: 'entity', label: 'List', required: true, domains: ['todo'] },
    { key: 'name', type: 'text', label: 'Title' },
    { key: 'allow_add', type: 'boolean', label: 'Allow adding items', default: true },
    { key: 'hide_completed', type: 'boolean', label: 'Hide completed', default: false },
  ],

  /* The board face is the artifact's compact tile and nothing more: icon,
   * name, "3 items". The list itself is the depth — tap or hold opens it in
   * the sheet, where it scrolls. The old face embedded the whole list and an
   * add form on the card, which at board size was a cropped list: rows
   * clipped mid-checkbox advertising taps they could not honor, exactly the
   * disease the artifact's tile grammar exists to make impossible. */
  render(ctx) {
    const { root, refs } = createTile(ctx, { extraClass: 'hd-tile--todo' });
    root._openList = () => openTodoSheet(root._ctx ?? ctx);
    root._refs = { ...refs, ownsValue: true };
    this.update(root, ctx);
    return root;
  },

  update(root, ctx) {
    const refs = root._refs;
    if (!refs) return;
    updateTile(root, refs, {
      ...ctx,
      openListSheet: root._openList,
      // Tap and hold both open the list — a todo has nothing to toggle, and
      // the generic tap default would fire `todo.toggle` into the void. Only
      // an action the author actually set may override (the null-filled shape
      // the server sends must not).
      actions: {
        tap: { action: 'list-sheet' },
        hold: { action: 'list-sheet' },
        ...Object.fromEntries(
          Object.entries(ctx.actions ?? {}).filter(([, action]) => action != null),
        ),
      },
    });
    setText(refs.nameNode, ctx.config?.name || friendlyName(ctx.state, ctx.config,
      ctx.config?.entity_id ?? ''));
    setText(refs.valueNode, isUnavailable(ctx.state) ? t('todo.face.unavailable') : todoCountText(ctx.state));
    // Something still to do lights the tile the way an open blind lights its
    // card; an empty list rests quiet.
    root.classList.toggle('is-on', Number(ctx.state?.state) > 0);
  },
};

/** The list, in the sheet — fetched fresh on open, scrolling, with the add
 *  form at the foot. The depth surface the compact tile promises. */
export function openTodoSheet(ctx) {
  const face = todoListFace(ctx);
  if (!face) return undefined;
  return openControlSheet({ title: face.title, children: [face.root] });
}

/** The list itself, to host anywhere: the old sheet above, the window's house
 *  menu (pages/window.js). The input brings up the on-screen keyboard; a wall
 *  has no other, so nothing could be added from one before (2026-10-28). */
export function todoListFace(ctx) {
  const entityId = ctx.config?.entity_id;
  if (!entityId) return null;
  const title = ctx.config?.name
    || friendlyName(ctx.state, ctx.config, entityId);

  const list = el('ul', { class: 'hd-todo__list' });
  const input = el('input', {
    class: 'hd-todo__input',
    attrs: { type: 'text', placeholder: t('todo.add.placeholder'), 'aria-label': t('todo.add.label'), ...NAME },
  });
  // Add waits for something to add: pressed with an empty box it did nothing at all.
  const addButton = el('button', { class: 'hd-btn', attrs: { type: 'submit', disabled: '' }, text: t('todo.add') });
  input.addEventListener('input', () => { addButton.disabled = !input.value.trim(); });
  const addRow = el('form', {
    class: 'hd-todo__add',
    children: [input, addButton],
  });

  // `aisles`: the house's aisle order, when this list is grouped (it has had a
  // meal's ingredients, or grouping is on for it); null and it is a plain list.
  const state = { items: [], aisles: null, loading: true, editing: null };
  // Due date, priority, sub-task (#239): offered only where this list keeps one.
  const fields = taskFields(ctx.state);
  const openDetails = hasDetails(fields) ? (item) => { state.editing = item; paint(); } : null;
  const editor = el('div', { class: 'hd-todo__editor' });
  const paint = () => {
    // One task's details, in place of the list, until saved or put away.
    const editing = state.editing;
    editor.hidden = !editing;
    list.hidden = Boolean(editing);
    addRow.hidden = Boolean(editing) || ctx.config?.allow_add === false;
    if (toolRow) toolRow.hidden = Boolean(editing);
    if (editing) {
      editor.replaceChildren(taskDetails({
        item: editing,
        items: state.items,
        fields,
        entityId,
        api: ctx.api,
        onDone: (changed) => {
          state.editing = null;
          paint();
          if (changed) load();
        },
      }));
      return;
    }
    editor.replaceChildren();
    const hideCompleted = ctx.config?.hide_completed === true;
    const visible = hideCompleted
      ? state.items.filter((item) => item.status !== 'completed')
      : state.items;
    list.classList.toggle('is-grouped', Boolean(state.aisles));
    const rows = state.aisles
      ? groupByAisle(visible, state.aisles).flatMap((group) => [
        el('li', {
          class: 'hd-todo__aisle',
          attrs: { 'data-aisle': group.aisle },
          children: [el('h3', { text: t(`aisle.${group.aisle}`) })],
        }),
        ...group.items.map((item) => buildItem(item, ctx, load, state.aisles, false, openDetails)),
      ])
      : withSubtasks(visible).map(({ item, sub }) => buildItem(item, ctx, load, null, sub, openDetails));
    list.replaceChildren(
      ...(state.loading
        ? [el('li', { class: 'hd-todo__empty', text: t('todo.loading') })]
        : visible.length
          ? rows
          : [el('li', { class: 'hd-todo__empty', text: t('todo.empty') })]),
    );
  };
  const load = async () => {
    try {
      if (ctx.api.getTodoList) {
        const body = await ctx.api.getTodoList(entityId);
        state.items = body?.items ?? [];
        state.aisles = Array.isArray(body?.aisles) && body.aisles.length ? body.aisles : null;
      } else {
        state.items = await ctx.api.getTodoItems(entityId);
        state.aisles = null;
      }
    } catch {
      state.items = [];
    } finally {
      state.loading = false;
      paint();
    }
  };

  addRow.addEventListener('submit', async (event) => {
    event.preventDefault();
    event.stopPropagation();
    const text = input.value.trim();
    if (!text) return;
    input.value = '';
    // Optimistic: the item appears immediately, and `load` reconciles.
    state.items = [...state.items, { summary: text, status: 'needs_action' }];
    paint();
    try {
      await ctx.api.addTodoItem(entityId, text);
    } catch (error) {
      ctx.notify?.(error?.message ?? t('todo.error.add'), 'error');
    }
    load();
  });

  input.addEventListener('focus', () => openKeyboardFor(input, { label: title }));
  const tools = [shareButton(ctx, entityId, title), sortButton(ctx, entityId, load)].filter(Boolean);
  const toolRow = tools.length ? el('div', { class: 'hd-todo__tools', children: tools }) : null;
  paint();
  load();
  return {
    title,
    root: el('div', {
      class: 'hd-todo',
      children: [list, editor, addRow, toolRow].filter(Boolean),
    }),
    reload: load,
  };
}

/** "Sort by aisle" (#136): what is already on the list, put in the order it is
 *  shopped, for every app that shows the list (the admin's button, the same
 *  server call: `POST /api/groceries/sort`). Some kinds of list keep their own
 *  order and cannot be sorted: the server says so (409) and nothing moves. */
function sortButton(ctx, entityId, reload) {
  if (!ctx.api?.grocerySort) return null;
  const button = el('button', {
    class: 'hd-btn hd-todo__sort',
    attrs: { type: 'button' },
    text: t('groceries.sort'),
  });
  button.addEventListener('pointerdown', (event) => event.stopPropagation());
  button.addEventListener('click', async (event) => {
    event.stopPropagation();
    button.disabled = true;
    try {
      ctx.notify?.(sortedWords(await ctx.api.grocerySort(entityId)), 'info');
      reload();
    } catch (error) {
      ctx.notify?.(t(error?.status === 409 ? 'groceries.sort.cannot' : 'groceries.sort.error'), 'error');
    } finally {
      button.disabled = false;
    }
  });
  return button;
}

/** What to say once a list is sorted: how many, already in order, or empty. */
export function sortedWords(body) {
  if (!body?.count) return t('groceries.share.empty');
  return body.moved
    ? t('groceries.sort.done', { count: body.count })
    : t('groceries.sort.already');
}

/** "Share list" (#136): what is still to buy, as text by aisle, to the
 *  device's share sheet or the clipboard (pages/groceries-share.js). */
function shareButton(ctx, entityId, title) {
  if (!ctx.api?.groceryShare) return null;
  const button = el('button', {
    class: 'hd-btn hd-todo__share',
    attrs: { type: 'button' },
    text: t('groceries.share'),
  });
  button.addEventListener('pointerdown', (event) => event.stopPropagation());
  button.addEventListener('click', async (event) => {
    event.stopPropagation();
    button.disabled = true;
    try {
      const text = shareText(await ctx.api.groceryShare(entityId));
      if (!text) {
        ctx.notify?.(t('groceries.share.empty'), 'info');
        return;
      }
      const result = await handOn(text, title);
      const words = handedOnWords(result);
      if (words) ctx.notify?.(words, result === 'failed' ? 'error' : 'info');
    } catch {
      ctx.notify?.(t('groceries.share.error'), 'error');
    } finally {
      button.disabled = false;
    }
  });
  return button;
}

/** Items under their aisles, in the house's order; an empty aisle is left out.
 *  An item with no aisle, or one the order does not know, is "other". */
export function groupByAisle(items, order) {
  const known = new Set(order);
  const aisleOf = (item) => (known.has(item.aisle) ? item.aisle : 'other');
  const aisles = known.has('other') ? order : [...order, 'other'];
  return aisles
    .map((aisle) => ({ aisle, items: items.filter((item) => aisleOf(item) === aisle) }))
    .filter((group) => group.items.length);
}

/** Each sub-task right under its parent task (a task manager's, #239): the
 *  parents in the list's order, then theirs. A sub-task whose parent is not
 *  shown (ticked off and hidden, or not on the list) stands on its own. */
export function withSubtasks(items) {
  const shown = new Set(items.map((item) => item.uid).filter(Boolean));
  const under = new Map();
  for (const item of items) {
    if (item.parent && shown.has(item.parent) && item.parent !== item.uid) {
      if (!under.has(item.parent)) under.set(item.parent, []);
      under.get(item.parent).push(item);
    }
  }
  const out = [];
  const placed = new Set();
  const place = (item, sub) => {
    if (placed.has(item)) return;
    placed.add(item);
    out.push({ item, sub });
    // One level deep on the glass: a sub-task's own sub-tasks sit beside it.
    for (const child of under.get(item.uid) ?? []) place(child, true);
  };
  for (const item of items) {
    const nested = item.parent && shown.has(item.parent) && item.parent !== item.uid;
    if (!nested) place(item, false);
  }
  for (const item of items) place(item, true); // a loop of parents: still shown
  return out;
}

/** When a task is due, in words: "Overdue", "Due today", "Due tomorrow 3:00 PM",
 *  "Due Dec 14". '' when it has no due date (the service keeps none). */
export function dueText(due, now = new Date()) {
  if (typeof due !== 'string' || due.length < 10) return '';
  const dateOnly = due.length === 10;
  const [y, m, d] = due.slice(0, 10).split('-').map(Number);
  const when = dateOnly ? new Date(y, m - 1, d) : new Date(due);
  if (Number.isNaN(when.getTime())) return '';
  const day = (date) => new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime();
  const days = Math.round((day(when) - day(now)) / 86_400_000);
  const late = dateOnly ? days < 0 : when.getTime() < now.getTime();
  if (late) return t('todo.due.overdue');
  const time = dateOnly ? '' : formatTime(when);
  if (days === 0) return time ? t('todo.due.todayAt', { time }) : t('todo.due.today');
  if (days === 1) return time ? t('todo.due.tomorrowAt', { time }) : t('todo.due.tomorrow');
  return t('todo.due.on', { date: formatDate(when, { month: 'short', day: 'numeric' }) });
}

/** The line under a task: when it is due and how much it matters, only what
 *  its list has (#239), and "Waiting to sync" while the task manager the list
 *  is kept in has not taken the change yet. Null when there is nothing to say. */
export function taskMeta(item, completed) {
  const due = completed ? '' : dueText(item.due);
  const priority = ['high', 'medium', 'low'].includes(item.priority) ? t(`todo.priority.${item.priority}`) : '';
  const waiting = item.waiting === true;
  if (!due && !priority && !waiting) return null;
  return el('span', {
    class: 'hd-todo__meta',
    children: [
      due ? el('span', { class: ['hd-todo__due', due === t('todo.due.overdue') ? 'is-late' : null], text: due }) : null,
      priority ? el('span', { class: `hd-todo__priority is-${item.priority}`, text: priority }) : null,
      waiting ? el('span', { class: 'hd-todo__waiting', text: t('todo.waiting') }) : null,
    ].filter(Boolean),
  });
}

function buildItem(item, ctx, reload, aisles = null, sub = false, openDetails = null) {
  const completed = item.status === 'completed';
  const checkbox = el('input', {
    class: 'hd-todo__check',
    attrs: {
      type: 'checkbox',
      'aria-label': item.summary,
      ...(completed ? { checked: 'checked' } : {}),
    },
  });
  checkbox.checked = completed;

  checkbox.addEventListener('pointerdown', (event) => event.stopPropagation());
  checkbox.addEventListener('change', async (event) => {
    event.stopPropagation();
    try {
      await ctx.api.updateTodoItem(ctx.config.entity_id, item.summary, {
        status: checkbox.checked ? 'completed' : 'needs_action',
      });
    } catch (error) {
      checkbox.checked = completed; // revert
      ctx.notify?.(error?.message ?? t('todo.error.update'), 'error');
    }
    reload();
  });

  const summary = el('span', { class: 'hd-todo__summary', text: item.summary ?? '', attrs: { ...NAME } });
  const meta = taskMeta(item, completed);
  return el('li', {
    class: ['hd-todo__item', completed ? 'is-done' : null, sub ? 'is-sub' : null],
    attrs: sub ? { 'data-subtask': '' } : {},
    children: [
      checkbox,
      meta ? el('span', { class: 'hd-todo__body', children: [summary, meta] }) : summary,
      aisles ? aisleMove(item, ctx, reload, aisles) : null,
      openDetails && !completed ? detailsButton(item, openDetails) : null,
    ].filter(Boolean),
  });
}

/** A grouped list's item, moved to the aisle this house's store keeps it in:
 *  remembered by the server for the next time the item is added. */
function aisleMove(item, ctx, reload, aisles) {
  const move = el('select', {
    class: 'hd-select hd-todo__move',
    attrs: { 'aria-label': t('aisle.move', { item: item.summary ?? '' }) },
    children: aisles.map((aisle) => el('option', { attrs: { value: aisle }, text: t(`aisle.${aisle}`) })),
  });
  move.value = aisles.includes(item.aisle) ? item.aisle : 'other';
  move.addEventListener('pointerdown', (event) => event.stopPropagation());
  move.addEventListener('change', async (event) => {
    event.stopPropagation();
    try {
      await ctx.api.groceryMove(ctx.config.entity_id, item.summary, move.value);
    } catch (error) {
      ctx.notify?.(error?.message ?? t('aisle.error.move'), 'error');
    }
    reload();
  });
  return move;
}
