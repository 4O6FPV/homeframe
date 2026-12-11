/**
 * The week's meals, as a kitchen uses them.
 *
 * Tonight's dinner leads and opens the recipe view the Recipes page already
 * has; every day of the week is present; the planner puts a recipe in a
 * day's slot (searched for, or suggested at random), replaces one, or clears
 * it; and the shopping button sends the board's list along. The clock is
 * pinned to a Monday at five in the afternoon, 2 November 2026.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import {
  addDays,
  createMealsFace,
  dayName,
  dinnerLine,
  isoDay,
  mealsWidget,
  plannedSlugs,
  rangeLabel,
  shoppingSummary,
} from './meals.js';
import { installMeals } from './window-meals.js';
import { readRuntimeCss } from '../../tools/runtime-css.mjs';

const recipe = (slug, name, over = {}) => ({
  id: `id-${slug}`, slug, name, image: `/api/mealie/image/id-${slug}`, time: '30 min', servings: '4', ...over,
});

const meal = (id, date, slot, r) => ({ id, date, slot, title: r.name, note: '', recipe: r });

function weekFrom(start, mealsByDay = {}) {
  const days = Array.from({ length: 7 }, (_, i) => {
    const date = addDays(start, i);
    return { date, meals: mealsByDay[date] ?? [] };
  });
  return { available: true, slots: ['breakfast', 'lunch', 'dinner', 'side'], start, end: addDays(start, 6), days };
}

const CHILI = recipe('chili', 'Chili');
const TACOS = recipe('tacos', 'Tacos');
const SOUP = recipe('soup', 'Soup');

function mount({ week, config = {}, api = {} } = {}) {
  const ctx = {
    config,
    api: {
      mealWeek: vi.fn().mockResolvedValue(week ?? weekFrom('2026-11-02', {
        '2026-11-02': [meal('m1', '2026-11-02', 'dinner', CHILI)],
        '2026-11-04': [meal('m2', '2026-11-04', 'dinner', TACOS)],
      })),
      recipe: vi.fn().mockResolvedValue({ ...CHILI, ingredients: ['2 onions'], steps: [{ title: '', text: 'Cook.' }] }),
      recipeSearch: vi.fn().mockResolvedValue({ items: [SOUP, CHILI] }),
      planMeal: vi.fn().mockResolvedValue({ ok: true }),
      clearMeal: vi.fn().mockResolvedValue({ ok: true }),
      suggestMeal: vi.fn().mockResolvedValue({ recipe: SOUP }),
      shopForMeals: vi.fn().mockResolvedValue({ target: 'home_assistant', recipes: 2, added: ['Onion', 'Beef'], already: ['Tortillas'] }),
      ...api,
    },
  };
  const face = createMealsFace(ctx);
  document.body.append(face.root);
  return { face, ctx };
}

const flush = () => new Promise((resolve) => setTimeout(resolve, 0));
const button = (root, text) => [...root.querySelectorAll('button')].find((b) => b.textContent.trim() === text);

beforeEach(() => {
  document.body.replaceChildren();
  vi.useFakeTimers({ toFake: ['Date'] });
  vi.setSystemTime(new Date(2026, 10, 2, 17, 0));
});

afterEach(() => {
  vi.useRealTimers();
});

describe('the words', () => {
  it('counts days in local time, across a month', () => {
    expect(isoDay(new Date(2026, 10, 2, 23, 30))).toBe('2026-11-02');
    expect(addDays('2026-10-30', 3)).toBe('2026-11-02');
    expect(addDays('2026-11-02', -1)).toBe('2026-11-01');
  });

  it('calls days what a person calls them', () => {
    expect(dayName('2026-11-02', '2026-11-02')).toBe('Today');
    expect(dayName('2026-11-03', '2026-11-02')).toBe('Tomorrow');
    expect(dayName('2026-11-05', '2026-11-02')).toMatch(/Thu/);
  });

  it('labels a week inside a month and across one', () => {
    expect(rangeLabel('2026-11-02', '2026-11-08')).toMatch(/^Nov 2 – 8$/);
    expect(rangeLabel('2026-10-30', '2026-11-05')).toMatch(/^Oct 30 – Nov 5$/);
  });

  it('says tonight in the morning and dinner in the evening, and nothing late at night', () => {
    const dinner = { title: 'Chili' };
    expect(dinnerLine(dinner, { morning: true })).toBe('Tonight: Chili');
    expect(dinnerLine(dinner, { now: new Date(2026, 10, 2, 17, 0) })).toBe('Dinner: Chili');
    expect(dinnerLine(dinner, { now: new Date(2026, 10, 2, 22, 0) })).toBe('');
    expect(dinnerLine(dinner, { now: new Date(2026, 10, 2, 11, 0) })).toBe('');
    expect(dinnerLine(null, { morning: true })).toBe('');
  });

  it('says what the shopping button did', () => {
    expect(shoppingSummary({ recipes: 2, added: ['a', 'b'], already: ['c'] }))
      .toBe('Added 2 items to the shopping list · 1 already there');
    expect(shoppingSummary({ recipes: 1, added: ['a'], already: [], target: 'mealie' }))
      .toBe('Added 1 item to the Mealie list');
    expect(shoppingSummary({ recipes: 2, added: [], already: ['c'] })).toBe('Everything is already on the list');
    expect(shoppingSummary({ recipes: 0, added: [], already: [] })).toMatch(/Nothing planned/);
  });

  it('knows which recipes are already planned', () => {
    const week = weekFrom('2026-11-02', { '2026-11-02': [meal('m1', '2026-11-02', 'dinner', CHILI)] });
    expect(plannedSlugs(week)).toEqual(['chili']);
  });
});

describe('the recipe book from the meal plan', () => {
  it('opens the whole book on "Recipes", and Back returns to the week', async () => {
    const { face, ctx } = mount();
    await face._loaded;
    button(face.root, 'Recipes').click();
    await flush();
    const book = face.root.querySelector('.hd-meals__book');
    expect(book.hidden).toBe(false);
    expect(face.root.querySelector('.hd-meals__week').hidden).toBe(true);
    expect(ctx.api.recipeSearch).toHaveBeenCalledWith('');
    expect(book.querySelectorAll('.hd-recipecard')).toHaveLength(2);
    book.querySelector('.hd-recipes__leave').click();
    expect(book.hidden).toBe(true);
    expect(face.root.querySelector('.hd-meals__week').hidden).toBe(false);
    face.destroy();
  });
});

describe('the week view', () => {
  it('asks for the week from today and shows every day', async () => {
    const { face, ctx } = mount();
    await face._loaded;
    expect(ctx.api.mealWeek).toHaveBeenCalledWith('2026-11-02', 7);
    expect(face.root.querySelectorAll('.hd-meals__day')).toHaveLength(7);
    expect(face.root.querySelector('.hd-meals__day.is-today').dataset.date).toBe('2026-11-02');
  });

  it("leads with tonight's dinner as a photograph", async () => {
    const { face } = mount();
    await face._loaded;
    const hero = face.root.querySelector('.hd-meals__hero');
    expect(hero.textContent).toContain('Tonight');
    expect(hero.textContent).toContain('Chili');
    expect(hero.querySelector('img').getAttribute('src')).toBe('/api/mealie/image/id-chili?w=900');
  });

  it("names tonight's button by what it shows, and lets a dish name break (#153)", async () => {
    const { face } = mount();
    await face._loaded;
    const hero = face.root.querySelector('.hd-meals__hero');
    // No label of its own: the name is the visible words (WCAG 2.5.3).
    expect(hero.hasAttribute('aria-label')).toBe(false);
    expect(hero.textContent).toContain('Chili');
    // Nor does a planned meal's row; a day's add button leads with its visible words.
    for (const row of face.root.querySelectorAll('.hd-meals__mealopen')) expect(row.hasAttribute('aria-label')).toBe(false);
    for (const add of face.root.querySelectorAll('.hd-meals__add')) {
      expect(add.getAttribute('aria-label').startsWith(add.textContent.trim())).toBe(true);
    }
    const css = readRuntimeCss();
    const rule = css.match(/\.hd-meals__mealname \{[^}]*\}/)[0];
    expect(rule).toContain('overflow-wrap: anywhere');
  });

  it("opens tonight's dinner in the recipe view, with Back to the week", async () => {
    const { face, ctx } = mount();
    await face._loaded;
    face.root.querySelector('.hd-meals__hero').click();
    await flush();
    expect(ctx.api.recipe).toHaveBeenCalledWith('chili');
    const detail = face.root.querySelector('.hd-recipe');
    expect(detail.hidden).toBe(false);
    expect(detail.querySelector('.hd-recipe__ingredient').textContent).toBe('2 onions');
    const back = detail.querySelector('.hd-recipe__back');
    expect(back.textContent).toContain('Meals');
    back.click();
    expect(face.root.querySelector('.hd-meals__week').hidden).toBe(false);
  });

  it('opens any planned meal from its day', async () => {
    const { face, ctx } = mount();
    await face._loaded;
    face.root.querySelector('[data-date="2026-11-04"] .hd-meals__mealopen').click();
    await flush();
    expect(ctx.api.recipe).toHaveBeenCalledWith('tacos');
  });

  it('offers to plan tonight when nothing is planned', async () => {
    const { face } = mount({ week: weekFrom('2026-11-02') });
    await face._loaded;
    const hero = face.root.querySelector('.hd-meals__hero');
    expect(hero.textContent).toContain('Nothing planned for dinner');
    expect(button(hero, 'Plan tonight')).toBeTruthy();
    expect(button(hero, 'Surprise me')).toBeTruthy();
  });

  it('says how to connect Mealie in a house without it', async () => {
    const { face } = mount({ api: { mealWeek: vi.fn().mockResolvedValue({ available: false }) } });
    await face._loaded;
    expect(face.root.querySelector('.hd-meals__note').textContent).toMatch(/Connect Mealie/);
    expect(face.root.querySelectorAll('.hd-meals__day')).toHaveLength(0);
  });

  it('steps a week forward', async () => {
    const { face, ctx } = mount({ api: { mealWeek: vi.fn((start) => Promise.resolve(weekFrom(start))) } });
    await face._loaded;
    face.root.querySelector('[aria-label="Next week"]').click();
    await flush();
    expect(ctx.api.mealWeek).toHaveBeenLastCalledWith('2026-11-09', 7);
    // Tonight is not in that week, so it does not lead.
    expect(face.root.querySelector('.hd-meals__tonight').hidden).toBe(true);
  });
});

describe('the planner', () => {
  it("plans a searched-for recipe into an empty day's dinner", async () => {
    const { face, ctx } = mount();
    await face._loaded;
    face.root.querySelector('[data-date="2026-11-03"] .hd-meals__add').click();
    const planner = face.root.querySelector('.hd-meals__planner');
    expect(planner.hidden).toBe(false);
    expect(planner.querySelector('.hd-meals__plantitle').textContent).toBe('Dinner · Tomorrow');
    expect(planner.querySelector('.hd-meals__clear').hidden).toBe(true);
    await flush();
    expect(ctx.api.recipeSearch).toHaveBeenCalledWith('', { limit: 30 });
    planner.querySelector('.hd-meals__result[data-slug="soup"]').click();
    await flush();
    expect(ctx.api.planMeal).toHaveBeenCalledWith({
      date: '2026-11-03', slot: 'dinner', recipeId: 'id-soup', replace: '',
    });
    expect(ctx.api.mealWeek).toHaveBeenCalledTimes(2);
    expect(face.root.querySelector('.hd-meals__week').hidden).toBe(false);
  });

  it('types into its search with the shared keyboard', async () => {
    const { face } = mount();
    await face._loaded;
    face.root.querySelector('[data-date="2026-11-03"] .hd-meals__add').click();
    face._field.dispatchEvent(new Event('focus'));
    expect(document.querySelector('.hd-kbd')).not.toBeNull();
  });

  it('can plan a different meal than dinner', async () => {
    const { face, ctx } = mount();
    await face._loaded;
    face.root.querySelector('[data-date="2026-11-03"] .hd-meals__add').click();
    button(face.root.querySelector('.hd-meals__slots'), 'Lunch').click();
    expect(face.root.querySelector('.hd-meals__plantitle').textContent).toBe('Lunch · Tomorrow');
    await flush();
    face.root.querySelector('.hd-meals__result[data-slug="soup"]').click();
    await flush();
    expect(ctx.api.planMeal.mock.calls[0][0].slot).toBe('lunch');
  });

  it('replaces a planned dinner rather than adding a second', async () => {
    const { face, ctx } = mount();
    await face._loaded;
    face.root.querySelector('[data-date="2026-11-04"] .hd-meals__change').click();
    await flush();
    face.root.querySelector('.hd-meals__result[data-slug="soup"]').click();
    await flush();
    expect(ctx.api.planMeal).toHaveBeenCalledWith({
      date: '2026-11-04', slot: 'dinner', recipeId: 'id-soup', replace: 'm2',
    });
  });

  it('clears a slot', async () => {
    const { face, ctx } = mount();
    await face._loaded;
    face.root.querySelector('[data-date="2026-11-04"] .hd-meals__change').click();
    const clear = face.root.querySelector('.hd-meals__clear');
    expect(clear.hidden).toBe(false);
    clear.click();
    await flush();
    expect(ctx.api.clearMeal).toHaveBeenCalledWith('m2');
    expect(ctx.api.mealWeek).toHaveBeenCalledTimes(2);
  });

  it('suggests something not already planned, and uses it when asked', async () => {
    const { face, ctx } = mount();
    await face._loaded;
    face.root.querySelector('[data-date="2026-11-03"] .hd-meals__add').click();
    button(face.root.querySelector('.hd-meals__planner'), 'Surprise me').click();
    await flush();
    expect(ctx.api.suggestMeal).toHaveBeenCalledWith(['chili', 'tacos']);
    const suggested = face.root.querySelector('.hd-meals__suggested');
    expect(suggested.textContent).toContain('Soup');
    button(suggested, 'Use this').click();
    await flush();
    expect(ctx.api.planMeal).toHaveBeenCalledWith({
      date: '2026-11-03', slot: 'dinner', recipeId: 'id-soup', replace: '',
    });
  });

  it('says so when Mealie will not take the plan', async () => {
    const { face } = mount({ api: { planMeal: vi.fn().mockRejectedValue(new Error('Could not reach Mealie')) } });
    await face._loaded;
    face.root.querySelector('[data-date="2026-11-03"] .hd-meals__add').click();
    await flush();
    face.root.querySelector('.hd-meals__result[data-slug="soup"]').click();
    await flush();
    expect(face.root.querySelector('.hd-meals__note').textContent).toBe('Could not reach Mealie');
  });
});

describe('the shopping', () => {
  it("opens the review for the week, today and the board's list (groceries-sheet.test.js)", async () => {
    const groceryReview = vi.fn().mockResolvedValue({ available: true, lists: [], list: '', recipes: 0, aisles: [], items: [] });
    const { face } = mount({ config: { todo: 'todo.groceries' }, api: { groceryReview } });
    await face._loaded;
    face.root.querySelector('.hd-meals__shop').click();
    await flush();
    await flush();
    expect(groceryReview).toHaveBeenCalledWith({
      start: '2026-11-02', days: 7, today: '2026-11-02', entityId: 'todo.groceries', list: '',
    });
    expect(face.root.querySelector('.hd-groc')).not.toBeNull();
  });
});

describe('the window glance hook', () => {
  it("puts tonight's dinner in the morning brief and the evening", async () => {
    const painted = [];
    const w = {
      config: {},
      live: { api: { mealTonight: vi.fn().mockResolvedValue({ dinner: { title: 'Chili' } }) }, states: {} },
      paintLines: () => painted.push(1),
    };
    installMeals(w);
    await w.refreshMeals();
    expect(w.live.api.mealTonight).toHaveBeenCalledWith('2026-11-02');
    expect(painted).toHaveLength(1);
    expect(w.mealLines(true)).toEqual(['Tonight: Chili']);
    expect(w.mealLines(false)).toEqual(['Dinner: Chili']);
  });

  it('stays out of the way when turned off or when Mealie is not there', async () => {
    const off = { config: { meals: false }, live: { api: { mealTonight: vi.fn() } } };
    installMeals(off);
    await off.refreshMeals();
    expect(off.live.api.mealTonight).not.toHaveBeenCalled();
    const down = {
      config: {},
      live: { api: { mealTonight: vi.fn().mockRejectedValue(new Error('down')) } },
    };
    installMeals(down);
    await down.refreshMeals();
    expect(down.mealLines(true)).toEqual([]);
  });
});

describe('the widget', () => {
  it('is a page widget like Recipes', () => {
    expect(mealsWidget.type).toBe('meals');
    expect(mealsWidget.category).toBe('system');
  });
});
