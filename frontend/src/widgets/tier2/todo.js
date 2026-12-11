/**
 * To-do / shopping (FR-W-8) — a parity widget, split out of `tier2.js`.
 */

import { NAME, el, setText } from '../../core/dom.js';
import { friendlyName, isUnavailable } from '../../core/format.js';
import { t } from '../../core/i18n.js';
import { openKeyboardFor } from '../../core/keyboard.js';
import { openControlSheet } from '../../core/sheet.js';
import { createTile, updateTile } from '../base.js';

/** "3 items" — the compact face's whole answer. A todo entity's state *is*
 *  the count of items still needing action, so the face costs no fetch. */
export function todoCountText(state) {
  const count = Number(state?.state);
  if (!Number.isFinite(count)) return 'List';
  return count === 0 ? 'All done' : count === 1 ? '1 item' : `${count} items`;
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
    setText(refs.valueNode, isUnavailable(ctx.state) ? 'Unavailable' : todoCountText(ctx.state));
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
    attrs: { type: 'text', placeholder: 'Add an item…', 'aria-label': 'New item', ...NAME },
  });
  // Add waits for something to add: pressed with an empty box it did nothing at all.
  const addButton = el('button', { class: 'hd-btn', attrs: { type: 'submit', disabled: '' }, text: 'Add' });
  input.addEventListener('input', () => { addButton.disabled = !input.value.trim(); });
  const addRow = el('form', {
    class: 'hd-todo__add',
    children: [input, addButton],
  });
  addRow.hidden = ctx.config?.allow_add === false;

  // `aisles`: the house's aisle order, when this list is grouped (it has had a
  // meal's ingredients, or grouping is on for it); null and it is a plain list.
  const state = { items: [], aisles: null, loading: true };
  const paint = () => {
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
        ...group.items.map((item) => buildItem(item, ctx, load, state.aisles)),
      ])
      : visible.map((item) => buildItem(item, ctx, load));
    list.replaceChildren(
      ...(state.loading
        ? [el('li', { class: 'hd-todo__empty', text: 'Loading…' })]
        : visible.length
          ? rows
          : [el('li', { class: 'hd-todo__empty', text: 'Nothing on the list' })]),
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
      ctx.notify?.(error?.message ?? 'Could not add item', 'error');
    }
    load();
  });

  input.addEventListener('focus', () => openKeyboardFor(input, { label: title }));
  paint();
  load();
  return { title, root: el('div', { class: 'hd-todo', children: [list, addRow] }), reload: load };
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

function buildItem(item, ctx, reload, aisles = null) {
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
      ctx.notify?.(error?.message ?? 'Could not update item', 'error');
    }
    reload();
  });

  return el('li', {
    class: ['hd-todo__item', completed ? 'is-done' : null],
    children: [
      checkbox,
      el('span', { class: 'hd-todo__summary', text: item.summary ?? '', attrs: { ...NAME } }),
      aisles ? aisleMove(item, ctx, reload, aisles) : null,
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
