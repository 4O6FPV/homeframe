/**
 * Meals — the week's meal plan, from Mealie, on a wall or a phone.
 *
 * The question a kitchen asks at five o'clock is "what is for dinner", so
 * tonight's dinner leads the page as a photograph; the week follows as seven
 * days, every day present, because an empty day is exactly what somebody
 * planning is looking for. A planned meal opens in the recipe view the
 * Recipes page already has (`fillRecipe`), not a second copy of it.
 *
 * Planning happens here too, standing up: a day's "Add" (or a meal's own
 * change button) opens the planner — which meal, a search over the recipe
 * book, a random suggestion to accept or skip, and Clear. Everything is
 * written back to Mealie by the server (backend api/mealplan.py); the screen
 * holds no Mealie token.
 *
 * The whole recipe book is one button away too ("Recipes", beside the week's
 * arrows): the meal plan is where people look for recipes, and the Recipes
 * page in the More menu was not where anybody thought to look.
 *
 * And the week's shopping: one button puts the ingredients of what is still
 * to come onto the shopping list — the board's Home Assistant list, or
 * Mealie's own when the house shops from Mealie — skipping what is already
 * on it, so pressing it twice is harmless.
 */

import { createTile } from '../widgets/base.js';
import { NAME, el, icon as iconEl, setText } from '../core/dom.js';
import { isolate } from '../core/format.js';
import { ICONS } from '../core/icons.js';
import { revealWhenDecoded } from '../core/picture-bg.js';
import { ownsPage } from './music/model.js';
import { MEALS_WIDGET } from './kitchen.js';
import {
  createRecipesFace, fillRecipe, pictureAt, recipeDetailNode, recipeMeta, recipeSearchBox, revealWhenReady, SEARCH_DEBOUNCE_MS,
} from './recipes.js';
import { formatLocale, t } from '../core/i18n.js';
import './meals-words.js';
import { dinnerLine, isoDay } from './meals-day.js';

// The glance's two (pages/window-meals.js) live in ./meals-day.js: this page is
// loaded on demand (pages/kitchen.js) and the glance is on every window.
export { dinnerLine, isoDay };

/** The meals a planner offers, in the order a day eats them. */
export const MEAL_SLOTS = ['breakfast', 'lunch', 'dinner', 'side'];

/** "2026-11-02" as a local date at midnight (not UTC's, which is yesterday out west). */
export function fromIso(iso) {
  const [y, m, d] = String(iso).split('-').map(Number);
  return new Date(y, (m || 1) - 1, d || 1);
}

export function addDays(iso, days) {
  const date = fromIso(iso);
  date.setDate(date.getDate() + days);
  return isoDay(date);
}

/** "Today", "Tomorrow", else the weekday — what a person calls a day this week. */
export function dayName(iso, today) {
  if (iso === today) return t('meals.day.today');
  if (iso === addDays(today, 1)) return t('meals.day.tomorrow');
  if (iso === addDays(today, -1)) return t('meals.day.yesterday');
  return fromIso(iso).toLocaleDateString(formatLocale(), { weekday: 'long' });
}

export function slotName(slot) {
  const word = String(slot || 'dinner');
  return MEAL_SLOTS.includes(word) ? t(`meals.slot.${word}`) : word.charAt(0).toUpperCase() + word.slice(1);
}

/** "Nov 2 – 8", or "Oct 30 – Nov 5" across a month. */
export function rangeLabel(start, end) {
  const a = fromIso(start);
  const b = fromIso(end);
  const month = (d) => d.toLocaleDateString(formatLocale(), { month: 'short' });
  return a.getMonth() === b.getMonth()
    ? `${month(a)} ${a.getDate()} – ${b.getDate()}`
    : `${month(a)} ${a.getDate()} – ${month(b)} ${b.getDate()}`;
}

/** The day's planned dinner in a week answer, or null. */
export function dinnerOn(week, iso) {
  const day = week?.days?.find((d) => d.date === iso);
  return day?.meals?.find((m) => m.slot === 'dinner') ?? null;
}

/** What the shopping button did, in words. */
export function shoppingSummary(result) {
  const added = result?.added?.length ?? 0;
  const already = result?.already?.length ?? 0;
  if (!result?.recipes) return t('meals.shop.nothingPlanned');
  if (!added && !already) return t('meals.shop.noIngredients');
  if (!added) return t('meals.shop.allThere');
  const head = t(result.target === 'mealie' ? 'meals.shop.addedMealie' : 'meals.shop.added', { count: added });
  return already ? `${head} · ${t('meals.shop.already', { count: already })}` : head;
}

/** Every recipe slug planned in a week, for "suggest something else". */
export function plannedSlugs(week) {
  return (week?.days ?? []).flatMap((d) => d.meals ?? [])
    .map((m) => m.recipe?.slug).filter(Boolean);
}

export function createMealsFace(ctx) {
  const config = ctx.config ?? {};
  const now = () => new Date();
  const state = {
    offset: 0,
    week: null,
    run: 0,
    destroyed: false,
    timer: null,
    // The planner's subject: { date, slot, meal } while it is open.
    planning: null,
    suggestion: null,
  };

  const note = el('p', { class: 'hd-meals__note', attrs: { role: 'status' } });
  const say = (text) => setText(note, text);

  /* --- the week ------------------------------------------------------------ */

  const range = el('span', { class: 'hd-meals__range' });
  const navButton = (iconName, label, delta) => el('button', {
    class: 'hd-iconbtn hd-meals__nav',
    attrs: { type: 'button', 'aria-label': label },
    children: [iconEl(ICONS[iconName], { size: 22 })],
    on: { click: () => { state.offset += delta; load(); } },
  });
  const shopButton = el('button', {
    class: 'hd-btn hd-meals__shop',
    attrs: { type: 'button' },
    children: [iconEl(ICONS.checkboxMarked, { size: 20 }), el('span', { text: t('meals.shop.button') })],
    on: { click: () => shop() },
  });
  // The recipe book, searched and cooked from, without leaving the meal plan.
  const recipesButton = el('button', {
    class: 'hd-btn hd-meals__recipes',
    attrs: { type: 'button' },
    children: [iconEl(ICONS.search, { size: 20 }), el('span', { text: 'Recipes' })],
    on: { click: () => openBook() },
  });
  const head = el('div', {
    class: 'hd-meals__head',
    children: [
      el('div', {
        class: 'hd-meals__titles',
        children: [el('span', { class: 'hd-meals__eyebrow', text: t('meals.title') }), range],
      }),
      el('div', {
        class: 'hd-meals__tools',
        children: [recipesButton, navButton('chevronLeft', t('meals.week.previous'), -7), navButton('chevronRight', t('meals.week.next'), 7), shopButton],
      }),
    ],
  });
  const tonight = el('div', { class: 'hd-meals__tonight' });
  const days = el('div', { class: 'hd-meals__days' });
  const weekView = el('div', { class: 'hd-meals__week', children: [head, note, tonight, days] });

  const planner = el('div', { class: 'hd-meals__planner' });
  planner.hidden = true;
  const detail = recipeDetailNode();
  // The Recipes page itself, built the first time somebody asks for it.
  const book = el('div', { class: 'hd-meals__book' });
  book.hidden = true;
  let recipesFace = null;

  const root = el('div', { class: 'hd-meals', children: [weekView, planner, detail, book] });

  // A recipe on its way in (pages/recipes.js revealWhenReady): the week stays until it is.
  let pendingRecipe = () => {};
  const show = (which) => {
    if (which !== 'recipe') pendingRecipe();
    weekView.hidden = which !== 'week';
    planner.hidden = which !== 'plan';
    detail.hidden = which !== 'recipe';
    book.hidden = which !== 'book';
    if (which !== 'recipe') detail.replaceChildren();
    if (which !== 'plan') state.planning = null;
  };

  const openRecipe = (meal) => {
    if (!meal?.recipe?.slug) return;
    pendingRecipe();
    const opened = { cancelled: false };
    const cancel = revealWhenReady(() => show('recipe'), (ready) => fillRecipe(detail, ctx, meal.recipe, {
      onBack: () => show('week'),
      backLabel: t('meals.name'),
      alive: () => !state.destroyed && !opened.cancelled,
      ready,
    }));
    pendingRecipe = () => {
      opened.cancelled = true;
      cancel();
    };
  };

  const openBook = () => {
    if (!recipesFace) {
      recipesFace = createRecipesFace(ctx, { onLeave: () => show('week'), leaveLabel: t('meals.name') });
      book.append(recipesFace.root);
    }
    show('book');
  };

  // The week's own pictures load with it, not lazily: a page built ahead in
  // idle time is detached, and a lazy image there waits for the glass, so a
  // reopened week popped its thumbnails in after the sheet had risen
  // (2026-11-02). A week is under thirty small ones; the planner's search
  // results, thirty a query, stay lazy.
  const thumb = (recipe, cls, { lazy = false } = {}) => {
    const art = el('span', { class: cls });
    if (recipe?.image) {
      const img = el('img', { attrs: { src: pictureAt(recipe.image, 320), alt: '', ...(lazy ? { loading: 'lazy' } : {}), decoding: 'async' } });
      img.addEventListener('error', () => img.remove());
      art.append(revealWhenDecoded(img));
    }
    return art;
  };

  /** Tonight, as a photograph — or the two ways to decide it when it is not planned. */
  const paintTonight = (today) => {
    const inWeek = state.week?.days?.some((d) => d.date === today);
    tonight.hidden = !inWeek;
    if (!inWeek) return tonight.replaceChildren();
    const dinner = dinnerOn(state.week, today);
    if (!dinner) {
      tonight.replaceChildren(el('div', {
        class: 'hd-meals__hero is-empty',
        children: [
          el('span', { class: 'hd-meals__eyebrow', text: 'Tonight' }),
          el('b', { class: ['hd-meals__heroname', 'hd-figure'], text: t('meals.tonight.empty') }),
          el('div', {
            class: 'hd-meals__heroactions',
            children: [
              el('button', {
                class: 'hd-btn hd-btn--primary', attrs: { type: 'button' }, text: t('meals.tonight.plan'),
                on: { click: () => openPlanner({ date: today, slot: 'dinner' }) },
              }),
              el('button', {
                class: 'hd-btn', attrs: { type: 'button' }, text: t('meals.surprise'),
                on: { click: () => openPlanner({ date: today, slot: 'dinner' }, { suggest: true }) },
              }),
            ],
          }),
        ],
      }));
      return undefined;
    }
    const hero = el('button', {
      class: ['hd-meals__hero', dinner.recipe?.image ? null : 'is-blank'],
      // No aria-label: the button is named by what it shows ("Tonight", the
      // dish, its time), so the name holds the visible label (WCAG 2.5.3, #153).
      attrs: { type: 'button', 'data-slug': dinner.recipe?.slug ?? '' },
      children: [
        dinner.recipe?.image
          ? el('img', { class: 'hd-meals__heroimg', attrs: { src: pictureAt(dinner.recipe.image, 900), alt: '', decoding: 'async' } })
          : null,
        // The words in one block, so the scrim under them is as tall as they
        // are (pages/meals.css .hd-meals__herotext::before).
        el('span', {
          class: 'hd-meals__herotext',
          children: [
            el('span', { class: 'hd-meals__eyebrow', text: 'Tonight' }),
            el('b', { class: ['hd-meals__heroname', 'hd-figure'], text: dinner.title, attrs: { ...NAME } }),
            recipeMeta(dinner.recipe) ? el('span', { class: 'hd-meals__herometa', text: recipeMeta(dinner.recipe) }) : null,
          ].filter(Boolean),
        }),
      ].filter(Boolean),
      on: { click: () => (dinner.recipe ? openRecipe(dinner) : openPlanner({ date: today, slot: 'dinner', meal: dinner })) },
    });
    hero.querySelector('img')?.addEventListener('error', () => hero.classList.add('is-blank'));
    revealWhenDecoded(hero.querySelector('img'));
    tonight.replaceChildren(hero);
    return undefined;
  };

  /** One planned meal: the row opens its recipe, the small button changes it. */
  const mealRow = (meal) => el('div', {
    class: 'hd-meals__meal',
    attrs: { 'data-slot': meal.slot, 'data-id': meal.id },
    children: [
      el('button', {
        class: 'hd-meals__mealopen',
        // Named by what it shows (the slot, the dish): WCAG 2.5.3, #153.
        attrs: { type: 'button' },
        children: [
          thumb(meal.recipe, 'hd-meals__thumb'),
          el('span', {
            class: 'hd-meals__mealtext',
            children: [
              el('small', { class: 'hd-meals__slot', text: slotName(meal.slot) }),
              el('span', { class: 'hd-meals__mealname', text: meal.title, attrs: { ...NAME } }),
            ],
          }),
        ],
        on: { click: () => (meal.recipe ? openRecipe(meal) : openPlanner({ date: meal.date, slot: meal.slot, meal })) },
      }),
      el('button', {
        class: 'hd-iconbtn hd-meals__change',
        attrs: { type: 'button', 'aria-label': t('meals.meal.change', { slot: slotName(meal.slot).toLowerCase() }) },
        children: [iconEl(ICONS.dotsVertical, { size: 20 })],
        on: { click: () => openPlanner({ date: meal.date, slot: meal.slot, meal }) },
      }),
    ],
  });

  /** A day's "Plan dinner" (or "Add"): named by its visible words first, then the day (WCAG 2.5.3, #153). */
  const addButton = (day, today) => {
    const planned = Boolean(day.meals?.some((m) => m.slot === 'dinner'));
    const word = planned ? t('meals.day.add') : t('meals.day.planDinner');
    return el('button', {
      class: 'hd-meals__add',
      attrs: { type: 'button', 'aria-label': t('meals.day.addLabel', { word, day: dayName(day.date, today) }) },
      children: [iconEl(ICONS.food, { size: 18 }), el('span', { text: word })],
      on: { click: () => openPlanner({ date: day.date, slot: planned ? 'side' : 'dinner' }) },
    });
  };

  const paintWeek = () => {
    const today = isoDay(now());
    const week = state.week;
    setText(range, week ? rangeLabel(week.start, week.end) : '');
    paintTonight(today);
    days.replaceChildren(...(week?.days ?? []).map((day) => el('section', {
      class: ['hd-meals__day', day.date === today ? 'is-today' : null, day.date < today ? 'is-past' : null],
      attrs: { 'data-date': day.date },
      children: [
        el('h3', {
          class: 'hd-meals__dayname',
          children: [
            el('span', { text: dayName(day.date, today) }),
            el('small', { text: fromIso(day.date).toLocaleDateString(formatLocale(), { month: 'short', day: 'numeric' }) }),
          ],
        }),
        ...(day.meals ?? []).map(mealRow),
        addButton(day, today),
      ],
    })));
  };

  const startDay = () => addDays(isoDay(now()), state.offset);

  async function load() {
    const run = (state.run += 1);
    if (!state.week) say(t('meals.loading'));
    try {
      const body = await ctx.api.mealWeek(startDay(), 7);
      if (run !== state.run || state.destroyed) return;
      if (body?.available === false) {
        state.week = null;
        days.replaceChildren();
        tonight.hidden = true;
        say(t('meals.connect'));
        return;
      }
      say('');
      // The same week read again (a kept page refreshes on every open) paints
      // nothing: repainting it rebuilt every day and its pictures under the
      // rising sheet (kitchen Pi 5, 2026-11-02).
      if (state.week && JSON.stringify(state.week) === JSON.stringify(body)) return;
      state.week = body;
      paintWeek();
    } catch (error) {
      if (run !== state.run || state.destroyed) return;
      say(error?.message ?? t('meals.error.load'));
    }
  }

  async function shop() {
    if (!state.week) return;
    shopButton.disabled = true;
    say(t('meals.shop.adding'));
    try {
      const result = await ctx.api.shopForMeals({
        start: state.week.start,
        days: state.week.days.length,
        today: isoDay(now()),
        entityId: typeof config.todo === 'string' ? config.todo : config.todo?.entity,
      });
      if (!state.destroyed) say(shoppingSummary(result));
    } catch (error) {
      if (!state.destroyed) say(error?.message ?? t('meals.error.shop'));
    } finally {
      shopButton.disabled = false;
    }
  }

  /* --- the planner ----------------------------------------------------------- */

  // The Recipes page's own search row and keyboard, not a copy of them.
  const { row: searchRow, field, note: searchNote } = recipeSearchBox();
  const planTitle = el('b', { class: 'hd-meals__plantitle' });
  const slotChips = el('div', { class: 'hd-meals__slots', attrs: { role: 'group', 'aria-label': t('meals.planner.which') } });
  const suggestion = el('div', { class: 'hd-meals__suggestion' });
  const results = el('div', { class: 'hd-meals__results' });
  const clearButton = el('button', {
    class: 'hd-btn hd-meals__clear', attrs: { type: 'button' }, text: 'Clear',
    on: { click: () => clearMeal() },
  });
  const surpriseButton = el('button', {
    class: 'hd-btn', attrs: { type: 'button' }, text: t('meals.surprise'),
    on: { click: () => suggest() },
  });
  planner.append(
    el('div', {
      class: 'hd-meals__planhead',
      children: [
        el('button', {
          class: 'hd-meals__back',
          attrs: { type: 'button', 'aria-label': t('meals.planner.back') },
          children: [iconEl(ICONS.chevronLeft, { size: 22 }), el('span', { text: t('meals.name') })],
          on: { click: () => show('week') },
        }),
        planTitle,
      ],
    }),
    slotChips,
    el('div', { class: 'hd-meals__planactions', children: [surpriseButton, clearButton] }),
    suggestion,
    searchRow,
    searchNote,
    results,
  );

  const paintPlanner = () => {
    const p = state.planning;
    if (!p) return;
    const today = isoDay(now());
    setText(planTitle, `${slotName(p.slot)} · ${dayName(p.date, today)}`);
    clearButton.hidden = !p.meal;
    slotChips.replaceChildren(...MEAL_SLOTS.map((slot) => el('button', {
      class: ['hd-meals__slotchip', slot === p.slot ? 'is-on' : null],
      attrs: { type: 'button', 'aria-pressed': slot === p.slot ? 'true' : 'false' },
      text: slotName(slot),
      on: { click: () => { p.slot = slot; paintPlanner(); } },
    })));
  };

  const resultRow = (recipe) => el('button', {
    class: 'hd-meals__result',
    attrs: { type: 'button', 'data-slug': recipe.slug },
    children: [
      thumb(recipe, 'hd-meals__thumb', { lazy: true }),
      el('span', {
        class: 'hd-meals__mealtext',
        children: [
          el('span', { class: 'hd-meals__mealname', text: recipe.name, attrs: { ...NAME } }),
          recipeMeta(recipe) ? el('small', { class: 'hd-meals__slot', text: recipeMeta(recipe) }) : null,
        ].filter(Boolean),
      }),
    ],
    on: { click: () => choose(recipe) },
  });

  const searchRun = { run: 0 };
  async function search(query) {
    const run = (searchRun.run += 1);
    setText(searchNote, query ? t('meals.planner.searching') : t('meals.planner.loadingRecipes'));
    try {
      const body = await ctx.api.recipeSearch(query, { limit: 30 });
      if (run !== searchRun.run || state.destroyed) return;
      const items = body?.items ?? [];
      setText(searchNote, items.length ? '' : query ? t('meals.planner.noMatch', { query: isolate(query) }) : t('meals.planner.noRecipes'));
      results.replaceChildren(...items.map(resultRow));
    } catch (error) {
      if (run !== searchRun.run || state.destroyed) return;
      setText(searchNote, error?.message ?? t('meals.error.recipes'));
    }
  }
  field.addEventListener('input', () => {
    clearTimeout(state.timer);
    state.timer = setTimeout(() => search(field.value.trim()), SEARCH_DEBOUNCE_MS);
  });

  async function suggest() {
    suggestion.replaceChildren(el('p', { class: 'hd-meals__note', text: t('meals.planner.picking') }));
    try {
      const body = await ctx.api.suggestMeal(plannedSlugs(state.week));
      if (state.destroyed || !state.planning) return;
      const recipe = body?.recipe;
      state.suggestion = recipe ?? null;
      if (!recipe) {
        suggestion.replaceChildren(el('p', { class: 'hd-meals__note', text: t('meals.planner.empty') }));
        return;
      }
      suggestion.replaceChildren(el('div', {
        class: 'hd-meals__suggested',
        children: [
          resultRow(recipe),
          el('div', {
            class: 'hd-meals__planactions',
            children: [
              el('button', {
                class: 'hd-btn hd-btn--primary', attrs: { type: 'button' }, text: t('meals.planner.use'),
                on: { click: () => choose(recipe) },
              }),
              el('button', { class: 'hd-btn', attrs: { type: 'button' }, text: t('meals.planner.another'), on: { click: () => suggest() } }),
            ],
          }),
        ],
      }));
    } catch (error) {
      if (!state.destroyed) suggestion.replaceChildren(el('p', { class: 'hd-meals__note', text: error?.message ?? t('meals.error.pick') }));
    }
  }

  function openPlanner(target, { suggest: surprise = false } = {}) {
    state.planning = { ...target };
    state.suggestion = null;
    suggestion.replaceChildren();
    field.value = '';
    show('plan');
    paintPlanner();
    search('');
    if (surprise) suggest();
  }

  async function choose(recipe) {
    const p = state.planning;
    if (!p) return;
    say(t('meals.planner.planning', { name: isolate(recipe.name) }));
    show('week');
    try {
      await ctx.api.planMeal({
        date: p.date,
        slot: p.slot,
        recipeId: recipe.id,
        // Choosing for the slot the meal was already in replaces it; moving it
        // to another slot of the same day adds to that one and keeps this.
        replace: p.meal && p.meal.slot === p.slot ? p.meal.id : '',
      });
      if (!state.destroyed) say('');
    } catch (error) {
      if (!state.destroyed) say(error?.message ?? t('meals.error.save'));
      return;
    }
    await load();
  }

  async function clearMeal() {
    const p = state.planning;
    if (!p?.meal) return;
    show('week');
    try {
      await ctx.api.clearMeal(p.meal.id);
    } catch (error) {
      if (!state.destroyed) say(error?.message ?? t('meals.error.clear'));
      return;
    }
    await load();
  }

  const loaded = load();

  /* Kept between opens by the window (pages/window-keep.js): opened again it
   * comes back to this week as it was left, not a half-open planner or a
   * recipe from last night, and `refresh` reads the plan under what it shows. */
  const home = () => {
    clearTimeout(state.timer);
    searchRun.run += 1;
    // Back to this week; another week left on screen stands until the refresh answers.
    state.offset = 0;
    show('week');
    // A note about something done last time ("Added 4 items…") is not news now.
    if (state.week) say('');
  };

  /* The page's Back steps out of what is open inside the plan first (a recipe
   * in the book, the book, a recipe, the planner), one level a press, to the
   * week; only from the week does it leave Meals. True when it stepped. */
  const back = () => {
    if (!book.hidden) {
      if (recipesFace?.back?.()) return true;
      show('week');
      return true;
    }
    if (!detail.hidden || !planner.hidden) {
      show('week');
      return true;
    }
    return false;
  };

  return {
    root,
    update: () => {},
    refresh: load,
    home,
    back,
    destroy: () => {
      state.destroyed = true;
      clearTimeout(state.timer);
      state.run += 1;
      searchRun.run += 1;
      recipesFace?.destroy();
    },
    _state: state,
    _field: field,
    _loaded: loaded,
    _search: (query) => search(query),
    _openBook: () => openBook(),
  };
}

export const mealsWidget = {
  // Its registry entry is in ./kitchen.js, which stands in until this page is loaded.
  ...MEALS_WIDGET,

  render(ctx) {
    const face = createMealsFace(ctx);
    // The same page-widget frame as Recipes and Music: no card of its own when
    // it is alone on a page, and a container of controls that must not sink.
    const { root } = createTile(ctx, {
      subject: 'none',
      header: false,
      extraClass: ['hd-tile--has-controls', 'hd-mealshost'],
      body: face.root,
    });
    root.dataset.ownPage = ownsPage(ctx.dashboard, ctx.pageId, ctx.widgetId) ? 'true' : 'false';
    root._fitPlan = () => ({ regions: [], steps: [] });
    root._face = face;
    root._destroy = () => face.destroy();
    return root;
  },

  update() {},
};

export default mealsWidget;
