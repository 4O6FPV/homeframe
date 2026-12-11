/**
 * Recipes — the kitchen's own, not a website in a box.
 *
 * The Recipes tab was an `iframe` pointing at Mealie's web interface, and it
 * failed on a wall for a reason styling cannot reach: the frame is
 * cross-origin, so the runtime can neither see what has focus inside it nor
 * deliver a keystroke to it. Typing had to be smuggled in through the panel's
 * screen agent over DevTools, and when the agent was not running the on-screen
 * keyboard simply did not come up — which is how this surfaced.
 *
 * Reading Mealie's API instead makes the input ours, so the keyboard works;
 * makes the type ours, so the page matches the rest of the house; and means
 * nobody logs into a website on a kitchen wall.
 *
 * Two screens, because a kitchen only ever needs two. **Find** is a search box
 * over a grid of what you have. **Read** is one recipe: what goes in on the
 * left, what to do on the right, and the steps scroll. Browsing categories,
 * editing and meal plans are real Mealie features and all things you do
 * sitting down — this is for standing up with flour on your hands.
 *
 * Read is also where you cook: the method is cook mode (pages/cook.js), steps
 * ticked off as they are done and the recipe's own times as timer buttons,
 * kept by the server so every screen in the kitchen is the same cook.
 */

import { createTile } from '../widgets/base.js';
import { refreshGlass } from '../core/glass.js';
import { NAME, el, icon as iconEl, setText } from '../core/dom.js';
import { isolate } from '../core/format.js';
import { ICONS } from '../core/icons.js';
import { revealWhenDecoded } from '../core/picture-bg.js';
import { hasNativeKeyboard, openKeyboardFor } from '../core/keyboard.js';
import { searchBox } from '../core/searchbox.js';
import { cookMethod } from './cook.js';
import { ownsPage } from './music/model.js';
import { RECIPES_WIDGET } from './kitchen.js';
import { t } from '../core/i18n.js';
import { openGroceryReview } from './groceries-sheet.js';
import { groceriesWords } from './groceries-words.js';

/**
 * A recipe picture at the size it is drawn. Pictures are stored at import size
 * (1200x1800 seen) and a card draws ~400 px: asked with `w`, the server shrinks
 * and keeps a copy (api/mealie.py), and the Pi decodes a tenth of the pixels.
 */
export function pictureAt(url, cssWidth) {
  if (!url) return url;
  const ratio = (typeof window !== 'undefined' && window.devicePixelRatio) || 1;
  const width = Math.min(1536, Math.ceil(cssWidth * ratio));
  return `${url}${url.includes('?') ? '&' : '?'}w=${width}`;
}

/** Long enough that a word is finished, short enough to feel live. */
export const SEARCH_DEBOUNCE_MS = 350;

/** Cards whose pictures load at once: a 1920 wall's first screenful and a row
 *  over (four rows of five at the window sheet's zoom). */
export const EAGER_CARDS = 24;

/**
 * "45 min · serves 4" — whichever of the two Mealie actually knows.
 *
 * Both are free text in Mealie ("about 40 minutes", "4-6"), so they are
 * printed as given rather than parsed. A recipe that hedges should keep
 * hedging; rounding somebody's "about" into a number invents a precision the
 * recipe did not claim.
 */
export function recipeMeta(recipe) {
  return [recipe?.time && isolate(recipe.time), recipe?.servings && `serves ${recipe.servings}`]
    .filter(Boolean)
    .join(' · ');
}

/**
 * One recipe, open, drawn into `detail`: ingredients beside the steps, and the
 * steps scroll. Exported so the week's meal plan (pages/meals.js) opens a
 * planned dinner in the very same view rather than a second copy of it;
 * `backLabel` names where Back goes ("Recipes", "Meals").
 */
export async function fillRecipe(detail, ctx, summary, { onBack, backLabel = 'Recipes', alive = () => true, ready = () => {} } = {}) {
  const showBrowse = onBack;
  detail.replaceChildren(el('p', { class: 'hd-recipes__empty', text: 'Opening…' }));
  let recipe;
  try {
    recipe = await ctx.api.recipe(summary.slug);
  } catch (error) {
    detail.replaceChildren(
      el('p', { class: 'hd-recipes__empty', text: error?.message ?? 'Could not open that' }),
      el('button', {
        class: 'hd-btn', attrs: { type: 'button' }, text: 'Back',
        on: { click: showBrowse },
      }),
    );
    ready();
    return;
  }
  if (!alive()) return;

  /* The head is the photograph, with the title on it.
   *
   * A recipe you have just chosen from a wall of pictures should still look
   * like the one you chose — a page that opens on a line of text makes you
   * check you tapped the right thing. The scrim is what keeps the title
   * readable over a bright photograph, and the whole banner collapses to a
   * plain surface when a recipe has no picture, rather than leaving a gap.
   */
  const hero = el('div', {
    class: ['hd-recipe__hero', recipe.image ? null : 'is-blank'],
    children: [
      recipe.image
        ? el('img', {
          class: 'hd-recipe__heroimg',
          attrs: { src: pictureAt(recipe.image, 900), alt: '', decoding: 'async' },
        })
        : null,
      el('button', {
        class: 'hd-recipe__back',
        attrs: { type: 'button', 'aria-label': `Back to ${backLabel.toLowerCase()}` },
        children: [iconEl(ICONS.chevronLeft, { size: 22 }),
          el('span', { text: backLabel })],
        on: { click: showBrowse },
      }),
      el('div', {
        class: 'hd-recipe__titles',
        children: [
          el('b', { class: 'hd-recipe__name', text: recipe.name, attrs: { ...NAME } }),
          recipeMeta(recipe)
            ? el('span', { class: 'hd-recipe__meta', text: recipeMeta(recipe) })
            : null,
        ].filter(Boolean),
      }),
    ].filter(Boolean),
  });
  /* The method is cook mode (pages/cook.js): steps to tick off and times to
   * start, shared with every other screen through the server. Numbered,
   * because a method is a sequence and losing your place is the actual failure
   * mode when your hands are busy. */
  const method = cookMethod(ctx, { ...recipe, slug: recipe.slug || summary.slug }, { alive });

  if (recipe.image) {
    hero.querySelector('.hd-recipe__heroimg')
      .addEventListener('error', () => hero.classList.add('is-blank'));
  }

  /* Its ingredients onto the shopping list, reviewed first (groceries-sheet.js):
   * the same sheet the meal plan's week opens, for this one recipe. */
  const shopNote = el('p', { class: 'hd-recipe__shopnote', attrs: { role: 'status' } });
  const shopWords = el('span', { text: t('groceries.open.recipe') });
  // Said again once this screen's language has its words (English is here already).
  groceriesWords().then(() => setText(shopWords, t('groceries.open.recipe')));
  const shopRow = el('div', {
    class: 'hd-recipe__shop',
    children: [
      el('button', {
        class: 'hd-btn hd-recipe__shopbtn',
        attrs: { type: 'button' },
        children: [iconEl(ICONS.checkboxMarked, { size: 20 }), shopWords],
        on: {
          click: () => {
            setText(shopNote, '');
            openGroceryReview(ctx, detail, {
              recipe: recipe.slug || summary.slug,
              entityId: typeof ctx.config?.todo === 'string' ? ctx.config.todo : ctx.config?.todo?.entity,
            }, { onAdded: (text) => setText(shopNote, text) });
          },
        },
      }),
      shopNote,
    ],
  });

  detail.replaceChildren(
    hero,
    el('div', {
      class: 'hd-recipe__body',
      children: [
        el('section', {
          class: 'hd-recipe__ingredients',
          children: [
            el('h3', { class: 'hd-recipe__label', text: 'Ingredients' }),
            recipe.ingredients?.length
              ? el('ul', {
                class: 'hd-recipe__list',
                children: recipe.ingredients.map((line) =>
                  el('li', { class: 'hd-recipe__ingredient', text: line, attrs: { ...NAME } })),
              })
              : el('span', { class: 'hd-recipe__none', text: 'None listed' }),
            recipe.ingredients?.length && ctx.api.groceryReview ? shopRow : null,
          ].filter(Boolean),
        }),
        method.root,
      ],
    }),
  );
  // Shown with its photograph decoded, not a frame of empty hero then the
  // picture (revealWhenReady still shows it at OPEN_WAIT_MS whatever happens).
  const heroImg = hero.querySelector('.hd-recipe__heroimg');
  // Past OPEN_WAIT_MS the recipe shows without it: the photograph then stays
  // clear until decoded and appears whole, never drawn in over the scrim
  // (GLITCH IMG-POP, the living room tablet's slow Mealie, 2026-11-28).
  if (heroImg) revealWhenDecoded(heroImg);
  if (heroImg && typeof heroImg.decode === 'function') heroImg.decode().then(ready, ready);
  else ready();
}

/** How long a tapped recipe may take to arrive while the grid it was tapped on
 *  stays (with the card pressed) before "Opening…" shows instead. */
export const OPEN_WAIT_MS = 350;

/**
 * `show()` the recipe once `fill(ready)` says it is in,
 * or after OPEN_WAIT_MS. Swapped at once, the page showed "Opening…" on an
 * empty card for a frame or more and then the recipe: a blank frame between
 * two full ones (uiqa crawl, kitchen Pi 5, 2026-11-27). Returns a cancel.
 */
export function revealWhenReady(show, fill) {
  let done = false;
  const reveal = () => {
    if (done) return;
    done = true;
    clearTimeout(slow);
    show();
  };
  const slow = setTimeout(reveal, OPEN_WAIT_MS);
  fill(reveal);
  return () => {
    done = true;
    clearTimeout(slow);
  };
}

/**
 * The recipe search row, with the wall's keyboard: the Recipes page and the
 * meal planner (pages/meals.js) search the same book the same way, so they
 * build the same row from here rather than two near-copies of it.
 */
export function recipeSearchBox() {
  const keys = el('button', {
    class: 'hd-search__keys',
    attrs: { type: 'button', 'aria-label': 'Show the on-screen keyboard' },
    children: [iconEl(ICONS.keyboard, { size: 20 })],
  });
  // A phone or the tablet has its own keyboard; the button is for the walls.
  keys.hidden = hasNativeKeyboard();
  /* Our keyboard, because the input is finally ours.
   *
   * The iframe version had to route keys through the panel's screen agent over
   * DevTools and silently did nothing when the agent was down — which is how
   * this whole thing surfaced. This is a plain text field in our own document.
   */
  const { row: searchRow, field, note } = searchBox({
    placeholder: 'Search recipes',
    label: 'Search recipes',
    extras: [keys],
  });
  /* `openKeyboardFor`, not a hand-rolled `openKeyboard`. The shared one splices
   * at the caret, moves the caret, fires `input`, handles a selection under
   * Backspace and lifts the field clear of the keyboard — all of which my own
   * version got wrong in the direction of "types only at the end". A second
   * implementation of typing is exactly the kind of near-copy the component
   * guard exists to prevent, one layer up. */
  const raiseKeyboard = () => openKeyboardFor(field, { label: 'Search recipes' });
  // Touching the field is the obvious way to ask for a keyboard, and on a wall
  // it is the only one — there is no hardware keyboard to fall back to. The
  // button focuses rather than raising directly, so both routes go through one
  // path and a field that is already focused does not build the board twice.
  field.addEventListener('focus', raiseKeyboard);
  keys.addEventListener('click', () => {
    if (document.activeElement === field) raiseKeyboard();
    else field.focus();
  });
  return { row: searchRow, field, note };
}

/** The container `fillRecipe` draws into, hidden until a recipe is opened. */
export function recipeDetailNode() {
  const detail = el('div', { class: 'hd-recipe' });
  detail.hidden = true;
  // A recipe is read while cooking, hands busy: the panel stays awake on it
  // (core/activity.js AWAKE_IDLE_MS) rather than resting and closing it.
  detail.dataset.hdAwake = '';
  return detail;
}

/**
 * `onLeave` puts a Back button before the title, for a book opened from
 * somewhere else (the meal plan's "Recipes"); `leaveLabel` names where it goes.
 */
export function createRecipesFace(ctx, { onLeave = null, leaveLabel = 'Back' } = {}) {
  const { row: searchRow, field, note } = recipeSearchBox();

  const grid = el('div', { class: 'hd-recipes__grid' });
  const detail = recipeDetailNode();

  /* The page says what it is before it says what is on it — the same opening
   * move as the music hero's eyebrow. Without it a grid of photographs on a
   * kitchen wall is just photographs, and the count is the thing that makes it
   * a library rather than a slideshow. */
  const count = el('span', { class: 'hd-recipes__count' });
  const leave = onLeave
    ? el('button', {
      class: 'hd-recipes__leave',
      attrs: { type: 'button', 'aria-label': `Back to ${leaveLabel.toLowerCase()}` },
      children: [iconEl(ICONS.chevronLeft, { size: 22 }), el('span', { text: leaveLabel })],
      on: { click: () => onLeave() },
    })
    : null;
  const head = el('div', {
    class: 'hd-recipes__head',
    children: [
      leave,
      el('div', {
        class: 'hd-recipes__titles',
        children: [
          el('span', { class: 'hd-recipes__eyebrow', text: 'The kitchen' }),
          count,
        ],
      }),
      searchRow,
    ],
  });

  const browse = el('div', {
    class: 'hd-recipes__browse',
    children: [head, note, grid],
  });

  const root = el('div', { class: 'hd-recipes', children: [browse, detail] });

  // cards: the grid's built cards by what they show (cardKey), reused by paint.
  const state = { run: 0, timer: null, query: '', destroyed: false, cards: new Map() };
  const say = (text) => setText(note, text);

  let pending = () => {};
  /* Where the book was read to: the place a recipe was opened from comes back
   * with Back. It went to the top (the phone, 400 px into the book: 0), and
   * the book had to be scrolled again for the next one (UI sign-off). The
   * scroller is whichever box scrolls the page: a phone's sheet, a wall's grid. */
  let place = null;
  const scrollerOf = (node) => {
    for (let p = node; p && p !== document.body; p = p.parentElement) {
      const cs = getComputedStyle(p);
      if (/(auto|scroll)/.test(cs.overflowY) && p.scrollHeight > p.clientHeight + 1) return p;
    }
    return document.scrollingElement;
  };

  const showBrowse = () => {
    pending();
    const left = !detail.hidden;
    detail.hidden = true;
    browse.hidden = false;
    detail.replaceChildren();
    // The recipe left the glass: every buffer of a Pi 5's swapchain gets the
    // grid whole, or the recipe stays on in the corner the grid does not
    // repaint (core/glass.js; the crawl's GHOST check at depth 3).
    if (left) refreshGlass();
    if (place) {
      const { scroller, top } = place;
      place = null;
      if (scroller?.isConnected) scroller.scrollTop = top;
    }
  };

  /** One recipe, open: the shared view (`fillRecipe`), Back to the grid. The
   *  grid stays until the recipe is in (revealWhenReady). */
  const openRecipe = (summary) => {
    pending();
    const scroller = scrollerOf(browse);
    place = scroller ? { scroller, top: scroller.scrollTop } : null;
    let filled = null;
    const opened = { cancelled: false };
    pending = revealWhenReady(() => {
      browse.hidden = true;
      detail.hidden = false;
    }, (ready) => {
      filled = fillRecipe(detail, ctx, summary, {
        onBack: showBrowse,
        alive: () => !state.destroyed && !opened.cancelled,
        ready,
      });
    });
    const cancel = pending;
    pending = () => {
      opened.cancelled = true;
      cancel();
    };
    return filled;
  };

  /**
   * One card: the photograph is the card.
   *
   * A recipe is recognized by its picture long before its name is read, which
   * is the whole argument for a photo-led tile over a row of text — at three
   * meters in a kitchen you are looking for *the orange one*. The name sits on
   * a scrim over the bottom of the image so it stays legible on a dark
   * photograph and a bright one both.
   *
   * An `<img>` rather than a background, so a picture that fails to load can
   * say so: the card falls back to a titled surface instead of a gray hole,
   * which is what a background-image gives you and cannot be detected.
   */
  const cardKey = (item) => JSON.stringify([item.slug, item.name, item.image, recipeMeta(item)]);

  const buildCard = (item, index = 0) => {
    const art = el('div', { class: 'hd-recipecard__art' });
    const card = el('button', {
      class: 'hd-recipecard',
      // Named by what it shows, the name and then the time and serves: a label of
      // the name alone left the visible meta out of it (WCAG 2.5.3).
      attrs: { type: 'button', 'data-slug': item.slug },
      children: [
        art,
        el('span', {
          class: 'hd-recipecard__body',
          children: [
            el('span', { class: 'hd-recipecard__name', text: item.name, attrs: { ...NAME } }),
            recipeMeta(item)
              ? el('span', { class: 'hd-recipecard__meta', text: recipeMeta(item) })
              : null,
          ].filter(Boolean),
        }),
      ],
      on: { click: () => openRecipe(item) },
    });
    if (item.image) {
      /* The first screenful loads at once, the rest lazily as it scrolls in.
       * The window builds this page ahead, detached (pages/window-keep.js),
       * where a lazy image waits for the glass: every card's picture popped in
       * after the sheet had risen (2026-11-02). */
      const img = el('img', {
        class: 'hd-recipecard__img',
        attrs: { src: pictureAt(item.image, 420), alt: '', ...(index < EAGER_CARDS ? {} : { loading: 'lazy' }), decoding: 'async' },
      });
      img.addEventListener('error', () => card.classList.add('is-blank'));
      // Decoded now, while the page is built ahead and off the glass: left to
      // the first paint, each picture was decoded as the sheet rose and they
      // came in one at a time (kitchen Pi 5, 2026-11-02).
      // Shown once decoded, not drawn in (core/picture-bg.js); a lazy one once it loads.
      art.append(revealWhenDecoded(img));
    } else {
      card.classList.add('is-blank');
    }
    return card;
  };

  const paint = (items) => {
    setText(count, items.length
      ? `${items.length} recipe${items.length === 1 ? '' : 's'}`
      : '');
    if (!items.length) {
      grid.replaceChildren(
        el('div', {
          class: 'hd-recipes__empty',
          children: [
            el('b', { text: state.query ? 'Nothing like that' : 'No recipes yet' }),
            el('span', {
              text: state.query
                ? `Nothing matching “${isolate(state.query)}”`
                : 'Add one in Mealie and it will show up here',
            }),
          ],
        }),
      );
      return;
    }
    // A card already built for the same recipe is kept: a kept page reads the
    // book again on every open, and rebuilding all forty nodes re-decoded every
    // picture as the sheet rose, the same pop-in the prebuild exists to avoid.
    const nodes = items.map((item, index) => {
      const key = cardKey(item);
      let card = state.cards.get(key);
      if (!card) {
        card = buildCard(item, index);
        state.cards.set(key, card);
      }
      return card;
    });
    const live = new Set(nodes);
    for (const [key, card] of state.cards) if (!live.has(card)) state.cards.delete(key);
    const kids = grid.children;
    if (kids.length === nodes.length && nodes.every((node, i) => kids[i] === node)) return;
    grid.replaceChildren(...nodes);
  };

  /* Searches overlap, and the one you typed first can land after the one you
   * typed second. The run counter is what stops a stale answer painting over
   * a fresher one — the same guard the music page needs for the same reason. */
  /* Something to look at while the book is fetched.
   *
   * USER-REPORTED: "Recipes takes quite a while to load", and separately that
   * the panel flashes. Recording the compositor's own frames caught it — the
   * ONE flash in four scenarios, at +216ms on the Recipes tab: the picture
   * dropped from 19948 bytes to 6708 and came straight back. The 6708-byte
   * frame is this page with an empty grid: a full-bleed white screen carrying
   * one line of small text, between a dense board and a dense library.
   *
   * On a 1920 wall that is not a loading state, it is a flash of white. The
   * fetch may be quick — the flash is what it looks like, not how long it took.
   * Cards of the right shape hold the page still instead, so the library fades
   * in where it was already implied. */
  const skeletons = (count = 12) =>
    Array.from({ length: count }, () =>
      el('div', {
        class: 'hd-recipecard hd-recipecard--waiting',
        attrs: { 'aria-hidden': 'true' },
        children: [
          el('div', { class: 'hd-recipecard__art' }),
          el('span', {
            class: 'hd-recipecard__body',
            children: [el('span', { class: 'hd-recipecard__name' })],
          }),
        ],
      }),
    );

  const search = async (query, { quiet = false } = {}) => {
    const run = (state.run += 1);
    state.query = query;
    // A kept page reading the book again under the grid it shows says nothing.
    if (!quiet || !grid.querySelector('.hd-recipecard:not(.hd-recipecard--waiting)')) {
      say(query ? 'Searching…' : 'Loading your recipes…');
    }
    // Only on the FIRST load. A search replacing a full grid with placeholders
    // would be the same white flash a keystroke at a time.
    if (!grid.childElementCount) grid.replaceChildren(...skeletons());
    try {
      const body = await ctx.api.recipeSearch(query);
      if (run !== state.run || state.destroyed) return;
      say('');
      paint(body?.items ?? []);
    } catch (error) {
      if (run !== state.run || state.destroyed) return;
      say(error?.message ?? 'Could not reach the recipe book');
      grid.replaceChildren();
    }
  };

  field.addEventListener('input', () => {
    clearTimeout(state.timer);
    state.timer = setTimeout(() => search(field.value.trim()), SEARCH_DEBOUNCE_MS);
  });

  const loaded = search('');

  return {
    root,
    update: () => {},
    /* Kept between opens by the window (pages/window-keep.js): back to the
     * whole book, not the recipe open last time or a half-typed search, and
     * the book read again under the grid it shows. */
    home: () => {
      clearTimeout(state.timer);
      field.value = '';
      place = null; // a new visit starts at the top of the book
      showBrowse();
    },
    refresh: () => search('', { quiet: true }),
    /* The page's Back (and Escape) steps out of an open recipe to the book
     * first: it used to leave the whole page, past the grid the recipe was
     * opened from (uiqa crawl, kitchen, 2026-11-27). True when it did. */
    back: () => {
      if (detail.hidden) return false;
      showBrowse();
      return true;
    },
    destroy: () => {
      state.destroyed = true;
      clearTimeout(state.timer);
      state.run += 1;
    },
    _state: state,
    _field: field,
    _loaded: loaded,
  };
}

export const recipesWidget = {
  // Its registry entry is in ./kitchen.js, which stands in until this page is loaded.
  ...RECIPES_WIDGET,

  render(ctx) {
    const face = createRecipesFace(ctx);
    /* Through `createTile` (batch 2, D20), like the music page beside it: the
     * root was hand-rolled because the card has no entity, and the price was
     * the tile's whole measurement. `header: false` with the face as the body
     * leaves the DOM byte-for-byte what it was.
     *
     * Same opt-out as the music page on `hd-tile--has-controls`: a page
     * widget is a container of controls, so the CARD must not sink under a
     * finger that pressed one of them — or that pressed nothing. */
    const { root } = createTile(ctx, {
      subject: 'none',
      header: false,
      extraClass: ['hd-tile--has-controls', 'hd-recipeshost'],
      body: face.root,
    });
    // Same reason as the music page: a widget that is the whole page draws no
    // card around itself, and it decides that here rather than the stylesheet
    // asking :has() — kiosk Chromium drops :has().
    root.dataset.ownPage = ownsPage(ctx.dashboard, ctx.pageId, ctx.widgetId) ? 'true' : 'false';
    // A page-shaped card sheds nothing; the pass is here to stamp the rung.
    root._fitPlan = () => ({ regions: [], steps: [] });
    root._face = face;
    root._destroy = () => face.destroy();
    return root;
  },

  update() {},
};

export default recipesWidget;
