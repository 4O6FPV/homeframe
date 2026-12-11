/**
 * Meals to groceries: the review sheet.
 *
 * "Add ingredients to the list" on a recipe, or "Add this week's ingredients"
 * on the meal plan, opens this before anything is written: every ingredient
 * the server found (the same thing from several recipes already one line, its
 * amounts summed), under its aisle, ticked unless the house always has it or
 * it is on the list already. Untick what is in the cupboard, move an item to
 * the aisle your store keeps it in (remembered), pick the list when the house
 * has several (remembered), then add.
 *
 * The sheet is its own layer inside the page that opened it, so it works the
 * same in the window's Meals and Recipes pages on a wall, a tablet and a phone.
 */

import { NAME, el, setText } from '../core/dom.js';
import { t } from '../core/i18n.js';
import { groupByAisle } from '../widgets/tier2/todo.js';
import { groceriesWords } from './groceries-words.js';

/** The aisle's name in the screen's language. */
export const aisleName = (aisle) => t(`aisle.${aisle}`);

/**
 * @param {object} ctx the page's context (`api`, `notify`)
 * @param {HTMLElement} host the page the sheet lies over
 * @param {object} request `{ recipe }` for one recipe, or `{ start, days, today }` for a week;
 *   `entityId` is the list the screen's board shows
 * @param {object} [options]
 * @param {(text: string, result: object) => void} [options.onAdded]
 */
export function openGroceryReview(ctx, host, request, { onAdded = null } = {}) {
  const state = { review: null, checked: new Map(), aisles: new Map(), busy: false, closed: false };
  const status = el('p', { class: 'hd-groc__status', attrs: { role: 'status' } });
  const meta = el('span', { class: 'hd-groc__meta' });
  const listPick = el('select', { class: 'hd-select hd-groc__list' });
  const listLabel = el('span', { text: t('groceries.list') });
  const listRow = el('label', { class: 'hd-groc__listrow', children: [listLabel, listPick] });
  listRow.hidden = true;
  const rows = el('div', { class: 'hd-groc__rows' });
  const addButton = el('button', { class: 'hd-btn hd-btn--primary hd-groc__add', attrs: { type: 'button', disabled: '' } });
  const cancel = el('button', { class: 'hd-btn hd-groc__cancel', attrs: { type: 'button' }, text: t('groceries.cancel') });
  const title = el('h2', { class: 'hd-groc__title', text: t('groceries.title') });
  const card = el('div', {
    class: 'hd-groc__card',
    children: [
      el('div', { class: 'hd-groc__head', children: [title, meta] }),
      listRow, status, rows,
      el('div', { class: 'hd-groc__foot', children: [cancel, addButton] }),
    ],
  });
  const root = el('div', { class: 'hd-groc', attrs: { role: 'dialog', 'aria-modal': 'true', 'aria-label': t('groceries.title') }, children: [card] });

  const close = () => {
    if (state.closed) return;
    state.closed = true;
    root.remove();
  };
  // Outside the card is "not now"; inside, a press must not reach the page under it.
  root.addEventListener('click', (event) => { if (event.target === root) close(); });
  root.addEventListener('pointerdown', (event) => event.stopPropagation());
  root.addEventListener('keydown', (event) => { if (event.key === 'Escape') close(); });
  cancel.addEventListener('click', close);

  const isChecked = (item) => state.checked.get(item.key) ?? item.checked;
  const aisleOf = (item) => state.aisles.get(item.key) ?? item.aisle;
  const kept = () => (state.review?.items ?? []).filter(isChecked);
  const paintAdd = () => {
    const count = kept().length;
    setText(addButton, state.busy ? t('groceries.adding') : t('groceries.add', { count }));
    addButton.disabled = state.busy || !count || !state.review?.list;
  };

  function row(item, order) {
    const box = el('input', { class: 'hd-todo__check hd-groc__check', attrs: { type: 'checkbox' } });
    box.checked = isChecked(item);
    box.addEventListener('change', () => { state.checked.set(item.key, box.checked); paintAdd(); });
    const note = item.already ? t('groceries.already') : item.staple ? t('groceries.staple') : '';
    const move = el('select', {
      class: 'hd-select hd-groc__aisle',
      attrs: { 'aria-label': t('aisle.move', { item: item.name }) },
      children: order.map((aisle) => el('option', { attrs: { value: aisle }, text: aisleName(aisle) })),
    });
    move.value = aisleOf(item);
    move.addEventListener('change', () => { state.aisles.set(item.key, move.value); paint(); });
    return el('div', {
      class: 'hd-groc__row',
      attrs: { 'data-key': item.key },
      children: [
        el('label', {
          class: 'hd-groc__pick',
          children: [
            box,
            el('span', {
              class: 'hd-groc__text',
              children: [
                el('span', { class: 'hd-groc__name', text: item.text, attrs: { ...NAME } }),
                note ? el('small', { class: 'hd-groc__note', text: note }) : null,
              ].filter(Boolean),
            }),
          ],
        }),
        move,
      ],
    });
  }

  function paint() {
    const review = state.review;
    if (!review) return;
    const items = review.items.map((item) => ({ ...item, aisle: aisleOf(item) }));
    setText(meta, review.recipes ? t('groceries.from', { count: review.recipes }) : '');
    const lists = review.lists ?? [];
    listRow.hidden = lists.length < 2;
    listPick.replaceChildren(...lists.map((list) => el('option', { attrs: { value: list.id }, text: list.name })));
    listPick.value = review.list;
    setText(status, !review.recipes ? t('groceries.none.planned')
      : !items.length ? t('groceries.none.ingredients')
        : !review.list ? t('groceries.none.list') : '');
    rows.replaceChildren(...groupByAisle(items, review.aisles).flatMap((group) => [
      el('h3', { class: 'hd-groc__aislehead', text: aisleName(group.aisle), attrs: { 'data-aisle': group.aisle } }),
      ...group.items.map((item) => row(item, review.aisles)),
    ]));
    paintAdd();
  }

  async function load(list = '') {
    setText(status, t('groceries.loading'));
    try {
      const review = await ctx.api.groceryReview({ ...request, list });
      if (state.closed) return;
      if (!review?.available) throw new Error(t('groceries.error.review'));
      state.review = review;
      paint();
    } catch (error) {
      if (!state.closed) setText(status, error?.message ?? t('groceries.error.review'));
    }
  }
  listPick.addEventListener('change', () => load(listPick.value));

  addButton.addEventListener('click', async () => {
    const review = state.review;
    if (!review || state.busy) return;
    state.busy = true;
    paintAdd();
    try {
      const result = await ctx.api.groceryAdd({
        list: review.list,
        entityId: request.entityId ?? null,
        items: kept().map((item) => ({ text: item.text, key: item.key, aisle: aisleOf(item) })),
      });
      const name = review.lists?.find((list) => list.id === review.list)?.name ?? '';
      const words = { count: result.added?.length ?? 0, list: name, failed: result.failed ?? 0 };
      const text = t(result.failed ? 'groceries.added.some' : 'groceries.added', words);
      close();
      if (onAdded) onAdded(text, result);
      else ctx.notify?.(text, 'info');
    } catch (error) {
      state.busy = false;
      paintAdd();
      setText(status, error?.message ?? t('groceries.error.add'));
    }
  });

  paintAdd();
  host.append(root);
  const loaded = groceriesWords().then(() => {
    // The words may have arrived after the frame was built.
    setText(title, t('groceries.title'));
    setText(cancel, t('groceries.cancel'));
    setText(listLabel, t('groceries.list'));
    root.setAttribute('aria-label', t('groceries.title'));
    return load();
  });
  return { root, close, loaded };
}
