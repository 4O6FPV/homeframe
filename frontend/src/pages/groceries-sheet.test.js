/**
 * Meals to groceries: the review sheet, and the list grouped by aisle.
 *
 * The sheet shows what the server would add under its aisles, ticked unless
 * the house always has it or it is on the list already; only what stays
 * ticked is sent, with the aisle and the list somebody chose. A list that has
 * had ingredients reads under aisle headings; any other list is as it was.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { openGroceryReview } from './groceries-sheet.js';
import { createMealsFace } from './meals.js';
import { fillRecipe } from './recipes.js';
import { groupByAisle, todoListFace } from '../widgets/tier2/todo.js';

const AISLES = ['produce', 'bakery', 'meat_fish', 'dairy', 'pantry', 'frozen', 'drinks', 'household', 'other'];
const item = (key, text, aisle, over = {}) => ({ key, name: text, text, amount: '', aisle, staple: false, already: false, checked: true, ...over });
const REVIEW = {
  available: true,
  target: 'home_assistant',
  lists: [{ id: 'todo.shopping_list', name: 'Shopping list' }, { id: 'todo.family', name: 'Family' }],
  list: 'todo.shopping_list',
  recipes: 2,
  aisles: AISLES,
  items: [
    item('onion', 'Onion (3)', 'produce'),
    item('tortilla', '8 tortillas', 'bakery', { already: true, checked: false }),
    item('stock', 'Stock (1 1/2 cups)', 'pantry'),
    item('salt', 'Salt', 'pantry', { staple: true, checked: false }),
  ],
};

const flush = () => new Promise((resolve) => setTimeout(resolve, 0));

function open(request = { start: '2026-11-02', days: 7, today: '2026-11-02', entityId: 'todo.shopping_list' }, api = {}) {
  const ctx = {
    api: {
      groceryReview: vi.fn().mockResolvedValue(REVIEW),
      groceryAdd: vi.fn().mockResolvedValue({ target: 'home_assistant', list: 'todo.shopping_list', added: ['Onion (3)'], failed: 0 }),
      ...api,
    },
    notify: vi.fn(),
  };
  const onAdded = vi.fn();
  const sheet = openGroceryReview(ctx, document.body, request, { onAdded });
  return { ctx, sheet, onAdded };
}

beforeEach(() => document.body.replaceChildren());
afterEach(() => vi.useRealTimers());

describe('the review sheet', () => {
  it('shows each ingredient under its aisle, staples and what is there already unticked', async () => {
    const { sheet, ctx } = open();
    await sheet.loaded;
    expect(ctx.api.groceryReview).toHaveBeenCalledWith(expect.objectContaining({ start: '2026-11-02', days: 7, list: '' }));
    expect([...sheet.root.querySelectorAll('.hd-groc__aislehead')].map((n) => n.textContent)).toEqual(['Produce', 'Bakery', 'Pantry']);
    const ticked = Object.fromEntries([...sheet.root.querySelectorAll('.hd-groc__row')].map((row) => [row.dataset.key, row.querySelector('input').checked]));
    expect(ticked).toEqual({ onion: true, tortilla: false, stock: true, salt: false });
    expect(sheet.root.querySelector('[data-key="salt"] .hd-groc__note').textContent).toBe('Always have');
    expect(sheet.root.querySelector('[data-key="tortilla"] .hd-groc__note').textContent).toBe('Already on the list');
    expect(sheet.root.querySelector('.hd-groc__meta').textContent).toBe('From 2 recipes');
    expect(sheet.root.querySelector('.hd-groc__add').textContent).toBe('Add 2 items');
    expect(sheet.root.getAttribute('role')).toBe('dialog');
  });

  it('sends only what stays ticked, with a changed aisle, and says what happened', async () => {
    const { sheet, ctx, onAdded } = open();
    await sheet.loaded;
    const stock = sheet.root.querySelector('[data-key="stock"] input');
    stock.checked = false;
    stock.dispatchEvent(new Event('change'));
    const move = sheet.root.querySelector('[data-key="onion"] select');
    move.value = 'frozen';
    move.dispatchEvent(new Event('change'));
    // The row moved under its new aisle, still ticked.
    expect([...sheet.root.querySelectorAll('.hd-groc__aislehead')].map((n) => n.dataset.aisle)).toEqual(['bakery', 'pantry', 'frozen']);
    expect(sheet.root.querySelector('.hd-groc__add').textContent).toBe('Add 1 item');
    sheet.root.querySelector('.hd-groc__add').click();
    await flush();
    expect(ctx.api.groceryAdd).toHaveBeenCalledWith({
      list: 'todo.shopping_list', entityId: 'todo.shopping_list',
      items: [{ text: 'Onion (3)', key: 'onion', aisle: 'frozen' }],
    });
    expect(onAdded).toHaveBeenCalledWith('Added 1 item to Shopping list', expect.anything());
    expect(document.querySelector('.hd-groc')).toBeNull();
  });

  it('offers the list when there is more than one, and reviews again for the one picked', async () => {
    const { sheet, ctx } = open();
    await sheet.loaded;
    const pick = sheet.root.querySelector('.hd-groc__list');
    expect(sheet.root.querySelector('.hd-groc__listrow').hidden).toBe(false);
    ctx.api.groceryReview.mockResolvedValue({ ...REVIEW, list: 'todo.family' });
    pick.value = 'todo.family';
    pick.dispatchEvent(new Event('change'));
    await flush();
    expect(ctx.api.groceryReview).toHaveBeenLastCalledWith(expect.objectContaining({ list: 'todo.family' }));
    sheet.root.querySelector('.hd-groc__add').click();
    await flush();
    expect(ctx.api.groceryAdd.mock.calls[0][0].list).toBe('todo.family');
  });

  it('hides the list choice for a house with one list', async () => {
    const { sheet } = open(undefined, { groceryReview: vi.fn().mockResolvedValue({ ...REVIEW, lists: REVIEW.lists.slice(0, 1) }) });
    await sheet.loaded;
    expect(sheet.root.querySelector('.hd-groc__listrow').hidden).toBe(true);
  });

  it('says so when nothing is planned, and adds nothing', async () => {
    const { sheet } = open(undefined, { groceryReview: vi.fn().mockResolvedValue({ ...REVIEW, recipes: 0, items: [] }) });
    await sheet.loaded;
    expect(sheet.root.querySelector('.hd-groc__status').textContent).toMatch(/Nothing planned/);
    expect(sheet.root.querySelector('.hd-groc__add').disabled).toBe(true);
  });

  it('keeps the sheet and says why when adding fails', async () => {
    const { sheet, onAdded } = open(undefined, { groceryAdd: vi.fn().mockRejectedValue(new Error('Home Assistant is not connected')) });
    await sheet.loaded;
    sheet.root.querySelector('.hd-groc__add').click();
    await flush();
    expect(sheet.root.querySelector('.hd-groc__status').textContent).toBe('Home Assistant is not connected');
    expect(onAdded).not.toHaveBeenCalled();
    sheet.root.querySelector('.hd-groc__cancel').click();
    expect(document.querySelector('.hd-groc')).toBeNull();
  });
});

describe('where it opens from', () => {
  it("the meal plan's button reviews the week for the board's list", async () => {
    vi.useFakeTimers({ toFake: ['Date'] });
    vi.setSystemTime(new Date(2026, 10, 2, 17, 0));
    const ctx = {
      config: { todo: 'todo.groceries' },
      api: {
        mealWeek: vi.fn().mockResolvedValue({ available: true, slots: ['dinner'], start: '2026-11-02', end: '2026-11-08', days: Array.from({ length: 7 }, (_, i) => ({ date: `2026-11-0${2 + i}`, meals: [] })) }),
        groceryReview: vi.fn().mockResolvedValue(REVIEW),
        groceryAdd: vi.fn().mockResolvedValue({ added: ['Onion (3)', 'Stock (1 1/2 cups)'], failed: 0 }),
      },
    };
    const face = createMealsFace(ctx);
    document.body.append(face.root);
    await face._loaded;
    const shop = face.root.querySelector('.hd-meals__shop');
    expect(shop.textContent).toBe('Add this week’s ingredients');
    shop.click();
    await flush();
    await flush();
    expect(ctx.api.groceryReview).toHaveBeenCalledWith({ start: '2026-11-02', days: 7, today: '2026-11-02', entityId: 'todo.groceries', list: '' });
    face.root.querySelector('.hd-groc__add').click();
    await flush();
    expect(face.root.querySelector('.hd-meals__note').textContent).toBe('Added 2 items to Shopping list');
  });

  it('a recipe has the button under its ingredients, for that recipe', async () => {
    const detail = document.createElement('div');
    document.body.append(detail);
    const ctx = {
      config: {},
      api: {
        recipe: vi.fn().mockResolvedValue({ slug: 'chili', name: 'Chili', ingredients: ['2 onions'], steps: [] }),
        cookState: vi.fn().mockResolvedValue({}),
        groceryReview: vi.fn().mockResolvedValue(REVIEW),
        groceryAdd: vi.fn().mockResolvedValue({ added: ['Onion (3)'], failed: 0 }),
      },
    };
    await fillRecipe(detail, ctx, { slug: 'chili' }, { onBack: () => {} });
    const shop = detail.querySelector('.hd-recipe__shopbtn');
    expect(shop.textContent).toBe('Add ingredients to the list');
    shop.click();
    await flush();
    await flush();
    expect(ctx.api.groceryReview).toHaveBeenCalledWith(expect.objectContaining({ recipe: 'chili' }));
    detail.querySelector('.hd-groc__add').click();
    await flush();
    expect(detail.querySelector('.hd-recipe__shopnote').textContent).toBe('Added 1 item to Shopping list');
  });
});

describe('the list by aisle', () => {
  const listCtx = (body) => ({
    config: { entity_id: 'todo.shopping_list', name: 'Shopping list' },
    api: {
      getTodoList: vi.fn().mockResolvedValue(body),
      getTodoItems: vi.fn(),
      groceryMove: vi.fn().mockResolvedValue({ ok: true }),
      updateTodoItem: vi.fn().mockResolvedValue({}),
    },
    notify: vi.fn(),
  });

  it('groups in the order given and leaves empty aisles out', () => {
    const groups = groupByAisle([{ summary: 'Milk', aisle: 'dairy' }, { summary: 'Leek', aisle: 'produce' }, { summary: 'Thing' }], ['dairy', 'produce', 'other']);
    expect(groups.map((g) => [g.aisle, g.items.map((i) => i.summary)])).toEqual([['dairy', ['Milk']], ['produce', ['Leek']], ['other', ['Thing']]]);
  });

  it('shows aisle headings on a list that has had ingredients', async () => {
    const ctx = listCtx({ items: [
      { summary: 'Soap', status: 'needs_action', aisle: 'household' },
      { summary: 'Onion (3)', status: 'needs_action', aisle: 'produce' },
      { summary: 'Milk', status: 'completed', aisle: 'dairy' },
    ], aisles: AISLES });
    const face = todoListFace(ctx);
    document.body.append(face.root);
    await flush();
    const rows = [...face.root.querySelectorAll('.hd-todo__list > li')].map((li) => (li.classList.contains('hd-todo__aisle') ? `# ${li.textContent}` : li.querySelector('.hd-todo__summary').textContent));
    expect(rows).toEqual(['# Produce', 'Onion (3)', '# Dairy', 'Milk', '# Household', 'Soap']);
    // Moving an item is remembered by the server, and the list is read again.
    const move = face.root.querySelector('.hd-todo__item select');
    expect(move.getAttribute('aria-label')).toBe('Aisle for Onion (3)');
    move.value = 'frozen';
    move.dispatchEvent(new Event('change'));
    await flush();
    expect(ctx.api.groceryMove).toHaveBeenCalledWith('todo.shopping_list', 'Onion (3)', 'frozen');
    expect(ctx.api.getTodoList).toHaveBeenCalledTimes(2);
  });

  it('leaves any other list exactly as it was', async () => {
    const face = todoListFace(listCtx({ items: [{ summary: 'Soap', status: 'needs_action' }, { summary: 'Onion', status: 'needs_action' }] }));
    document.body.append(face.root);
    await flush();
    expect(face.root.querySelector('.hd-todo__aisle')).toBeNull();
    expect(face.root.querySelector('.hd-todo__move')).toBeNull();
    expect([...face.root.querySelectorAll('.hd-todo__summary')].map((n) => n.textContent)).toEqual(['Soap', 'Onion']);
  });
});
