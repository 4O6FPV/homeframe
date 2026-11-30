/**
 * The recipe book, as a kitchen uses it.
 *
 * The defect that started this page was not visual: the Recipes tab was a
 * cross-origin iframe, so the on-screen keyboard could not reach the search
 * box and typing silently did nothing. So the first thing asserted here is
 * that the field is ours — a real input in our own document that our own
 * keyboard writes into.
 */

import { beforeEach, describe, expect, it, vi } from 'vitest';

import {
  createRecipesFace, OPEN_WAIT_MS, pictureAt, recipeMeta, recipesWidget, revealWhenReady, SEARCH_DEBOUNCE_MS,
} from './recipes.js';

const summary = (over = {}) => ({
  slug: 'zuppa-toscana',
  name: 'Instant Pot Zuppa Toscana',
  time: '45 min',
  servings: '6',
  image: '/api/mealie/image/zuppa-toscana',
  ...over,
});

const full = (over = {}) => ({
  ...summary(),
  ingredients: ['1 lb Italian sausage', '4 cups chicken stock'],
  steps: [{ title: 'Brown the sausage', text: 'Sauté until no pink remains.' },
    { title: '', text: 'Add the stock and the potatoes.' }],
  ...over,
});

function mount({ items = [summary()], recipe = full(), search, open } = {}) {
  const ctx = {
    api: {
      recipeSearch: search ?? vi.fn().mockResolvedValue({ items }),
      recipe: open ?? vi.fn().mockResolvedValue(recipe),
    },
  };
  const face = createRecipesFace(ctx);
  document.body.append(face.root);
  return { face, ctx };
}

beforeEach(() => {
  document.body.replaceChildren();
  vi.useRealTimers();
});

describe('the search field belongs to us', () => {
  it('is a real input in this document, not a frame we cannot type into', async () => {
    const { face } = mount();
    await face._loaded;
    expect(face._field.tagName).toBe('INPUT');
    expect(face.root.querySelector('iframe')).toBeNull();
  });

  it('offers the on-screen keyboard, which is the whole reason this page exists', () => {
    const { face } = mount();
    expect(face.root.querySelector('.hd-search__keys')).not.toBeNull();
  });

  it('raises the keyboard when the field is touched, not only from the button', () => {
    /* On a wall there is no hardware keyboard to fall back to, so a field that
     * only responds to a small icon is a field most people cannot type in. */
    const { face } = mount();
    face._field.dispatchEvent(new Event('focus'));
    expect(document.querySelector('.hd-kbd')).not.toBeNull();
  });

  it('types at the caret rather than only at the end', async () => {
    /* The shared `openKeyboardFor` splices at the caret; the version this page
     * had first appended, so moving back to fix a typo typed the correction on
     * the end of the word. */
    const { face } = mount();
    face._field.value = 'sup';
    face._field.dispatchEvent(new Event('focus'));
    face._field.setSelectionRange(1, 1);
    const key = [...document.querySelectorAll('.hd-kbd__key')]
      .find((b) => b.textContent.trim() === 'o');
    // A MouseEvent named 'pointerdown', the way the keyboard's own tests press
    // a key: jsdom has no PointerEvent constructor.
    key.dispatchEvent(new MouseEvent('pointerdown', { bubbles: true, cancelable: true }));
    expect(face._field.value).toBe('soup');
  });
});

describe('finding a recipe', () => {
  it('loads the library on open, before anybody types', async () => {
    const { face, ctx } = mount();
    await face._loaded;
    expect(ctx.api.recipeSearch).toHaveBeenCalledWith('');
    expect(face.root.querySelectorAll('.hd-recipecard')).toHaveLength(1);
  });

  it('waits for the word to finish rather than searching per keystroke', async () => {
    vi.useFakeTimers();
    const { face, ctx } = mount();
    face._field.value = 'z';
    face._field.dispatchEvent(new Event('input'));
    face._field.value = 'zup';
    face._field.dispatchEvent(new Event('input'));
    expect(ctx.api.recipeSearch).toHaveBeenCalledTimes(1); // the open call only
    vi.advanceTimersByTime(SEARCH_DEBOUNCE_MS + 1);
    expect(ctx.api.recipeSearch).toHaveBeenLastCalledWith('zup');
    vi.useRealTimers();
  });

  it('never lets an older search paint over a newer one', async () => {
    /* Type "chicken", then "soup". If "chicken" resolves last — which it does
     * whenever the first query is the slower one — the grid shows chicken
     * while the box says soup. The run counter is the only thing standing
     * between a kitchen and that. */
    let releaseFirst;
    const search = vi.fn()
      .mockResolvedValueOnce({ items: [] })                                   // open
      .mockImplementationOnce(() => new Promise((r) => { releaseFirst = r; })) // chicken
      .mockResolvedValueOnce({ items: [summary({ name: 'Soup', slug: 'soup' })] });
    const { face } = mount({ search });
    await face._loaded;

    const firstQuery = face._state.run;
    face._field.value = 'chicken';
    face._field.dispatchEvent(new Event('input'));
    await new Promise((r) => setTimeout(r, SEARCH_DEBOUNCE_MS + 5));
    face._field.value = 'soup';
    face._field.dispatchEvent(new Event('input'));
    await new Promise((r) => setTimeout(r, SEARCH_DEBOUNCE_MS + 5));
    expect(face._state.run).toBeGreaterThan(firstQuery + 1);

    releaseFirst({ items: [summary({ name: 'Chicken', slug: 'chicken' })] });
    await new Promise((r) => setTimeout(r, 0));

    const names = [...face.root.querySelectorAll('.hd-recipecard__name')].map((n) => n.textContent);
    expect(names).toEqual(['Soup']);
  });

  it('says what it searched for when nothing matched', async () => {
    const { face } = mount({ search: vi.fn().mockResolvedValue({ items: [] }) });
    await face._loaded;
    face._field.value = 'aubergine';
    face._field.dispatchEvent(new Event('input'));
    await new Promise((r) => setTimeout(r, SEARCH_DEBOUNCE_MS + 20));
    expect(face.root.querySelector('.hd-recipes__empty').textContent).toContain('aubergine');
  });

  it('reports a book it cannot reach instead of showing an empty kitchen', async () => {
    const { face } = mount({ search: vi.fn().mockRejectedValue(new Error('Mealie is not set up')) });
    await face._loaded;
    expect(face.root.querySelector('.hd-search__note').textContent).toBe('Mealie is not set up');
  });
});

describe('reading one recipe', () => {
  it('shows what goes in and what to do, with the method numbered by the list', async () => {
    const { face } = mount();
    await face._loaded;
    face.root.querySelector('.hd-recipecard').click();
    await new Promise((r) => setTimeout(r, 0));

    expect(face.root.querySelector('.hd-recipe__name').textContent)
      .toBe('Instant Pot Zuppa Toscana');
    expect([...face.root.querySelectorAll('.hd-recipe__ingredient')]).toHaveLength(2);
    const steps = face.root.querySelector('.hd-recipe__steps ol');
    // An <ol>, so the numbers come from the list. A step that carries its own
    // title must not end up numbered twice.
    expect(steps.tagName).toBe('OL');
    expect(steps.children).toHaveLength(2);
    expect(steps.textContent).not.toMatch(/^1\.\s/);
  });

  it('scrolls the method rather than the page', async () => {
    const { face } = mount();
    await face._loaded;
    face.root.querySelector('.hd-recipecard').click();
    await new Promise((r) => setTimeout(r, 0));
    // The class the stylesheet gives `overflow-y: auto`. Asserted here because
    // jsdom cannot see the computed value and the whole point of the page is
    // that a long method is readable with your hands busy.
    expect(face.root.querySelector('.hd-recipe__steps')).not.toBeNull();
  });

  it('comes back to the grid, and the grid is still there', async () => {
    const { face } = mount();
    await face._loaded;
    face.root.querySelector('.hd-recipecard').click();
    await new Promise((r) => setTimeout(r, 0));
    face.root.querySelector('.hd-recipe__back').click();
    expect(face.root.querySelector('.hd-recipes__browse').hidden).toBe(false);
    expect(face.root.querySelectorAll('.hd-recipecard')).toHaveLength(1);
  });

  it('leaving a recipe redraws the whole glass (a Pi 5 keeps it on otherwise)', async () => {
    document.documentElement.dataset.tier = 'high';
    const { face } = mount();
    await face._loaded;
    face.root.querySelector('.hd-recipecard').click();
    await new Promise((r) => setTimeout(r, OPEN_WAIT_MS + 20));
    expect(face.root.querySelector('.hd-recipes__detail, .hd-recipe')?.hidden ?? false).toBe(false);
    face.root.querySelector('.hd-recipe__back').click();
    expect(document.querySelector('.hd-glass-refresh')).not.toBeNull();
    delete document.documentElement.dataset.tier;
  });

  it('Back comes to the place in the book the recipe was opened from', async () => {
    const { face } = mount({ items: Array.from({ length: 12 }, (_, i) => summary({ slug: `r${i}`, name: `Recipe ${i}` })) });
    const sheet = document.createElement('div');
    sheet.style.overflowY = 'auto';
    face.root.replaceWith(sheet);
    sheet.append(face.root);
    Object.defineProperty(sheet, 'scrollHeight', { configurable: true, get: () => 2000 });
    Object.defineProperty(sheet, 'clientHeight', { configurable: true, get: () => 600 });
    await face._loaded;
    sheet.scrollTop = 400;
    face.root.querySelectorAll('.hd-recipecard')[5].click();
    await new Promise((r) => setTimeout(r, OPEN_WAIT_MS + 20));
    sheet.scrollTop = 0;
    face.root.querySelector('.hd-recipe__back').click();
    expect(sheet.scrollTop).toBe(400);
  });

  it('offers a way back when the recipe itself will not open', async () => {
    const { face } = mount({ open: vi.fn().mockRejectedValue(new Error('gone')) });
    await face._loaded;
    face.root.querySelector('.hd-recipecard').click();
    await new Promise((r) => setTimeout(r, 0));
    expect(face.root.querySelector('.hd-recipe').textContent).toContain('gone');
    face.root.querySelector('.hd-recipe button').click();
    expect(face.root.querySelector('.hd-recipes__browse').hidden).toBe(false);
  });

  it('does not paint a recipe into a page that has been torn down', async () => {
    let release;
    const open = vi.fn().mockImplementation(() => new Promise((r) => { release = r; }));
    const { face } = mount({ open });
    await face._loaded;
    face.root.querySelector('.hd-recipecard').click();
    face.destroy();
    release(full());
    await new Promise((r) => setTimeout(r, 0));
    expect(face.root.querySelector('.hd-recipe__name')).toBeNull();
  });
});

describe('what a card says under the picture', () => {
  it('prints time and servings as Mealie has them, hedges included', () => {
    expect(recipeMeta({ time: 'about 40 minutes', servings: '4-6' }))
      .toBe('about 40 minutes · serves 4-6');
  });

  it('says only what it knows', () => {
    expect(recipeMeta({ time: '20 min' })).toBe('20 min');
    expect(recipeMeta({ servings: '2' })).toBe('serves 2');
    expect(recipeMeta({})).toBe('');
  });
});

describe('the widget on a board', () => {
  it('draws no card around itself when it is the whole page', () => {
    const ctx = {
      dashboard: { pages: [{ id: 'recipes', widgets: [{ id: 'w1', type: 'recipes' }] }] },
      pageId: 'recipes',
      widgetId: 'w1',
      api: { recipeSearch: vi.fn().mockResolvedValue({ items: [] }), recipe: vi.fn() },
    };
    const root = recipesWidget.render(ctx);
    expect(root.dataset.ownPage).toBe('true');
  });

  it('keeps its chrome when it shares a page', () => {
    const ctx = {
      dashboard: {
        pages: [{ id: 'kitchen', widgets: [{ id: 'w1', type: 'recipes' },
          { id: 'w2', type: 'clock' }] }],
      },
      pageId: 'kitchen',
      widgetId: 'w1',
      api: { recipeSearch: vi.fn().mockResolvedValue({ items: [] }), recipe: vi.fn() },
    };
    expect(recipesWidget.render(ctx).dataset.ownPage).toBe('false');
  });
});

describe('the recipes page comes through createTile (batch 2)', () => {
  const boardCtx = () => ({
    dashboard: { pages: [{ id: 'recipes', widgets: [{ id: 'w1', type: 'recipes' }] }] },
    pageId: 'recipes',
    widgetId: 'w1',
    api: { recipeSearch: vi.fn().mockResolvedValue({ items: [] }), recipe: vi.fn() },
  });

  it('is a tile the measurement can reach, with no entity treatment', () => {
    const root = recipesWidget.render(boardCtx());
    expect(root.style.getPropertyValue('container-type')).toBe('size');
    // The NAME stays in the sheet, which is what wakes `hd-recipewin`: an
    // inline `container` shorthand would orphan it again.
    expect(root.style.getPropertyValue('container-name')).toBe('');
    expect(typeof root._fit?.reflow).toBe('function');
    expect(root.getAttribute('role')).toBeNull();
    expect(root.getAttribute('aria-disabled')).toBeNull();
    expect(root.classList.contains('is-unavailable')).toBe(false);
    expect(root.classList.contains('hd-recipeshost')).toBe(true);
    root._destroy();
  });

  it('keeps the face as its only child and sheds nothing', () => {
    const root = recipesWidget.render(boardCtx());
    expect(root.querySelector('.hd-tile__header')).toBeNull();
    expect(root.children.length).toBe(1);
    expect(root._fitPlan()).toEqual({ regions: [], steps: [] });
    root._destroy();
  });
});

describe('a kept recipes page read again', () => {
  it('keeps the cards it already built, so no picture is decoded twice', async () => {
    const items = [{ slug: 'a', name: 'A', image: '/a.jpg' }, { slug: 'b', name: 'B', image: '/b.jpg' }];
    const api = { recipeSearch: vi.fn(async () => ({ items })) };
    const face = createRecipesFace({ api, config: {} });
    await face._loaded;
    const before = [...face.root.querySelectorAll('.hd-recipecard')];
    await face.refresh();
    const after = [...face.root.querySelectorAll('.hd-recipecard')];
    expect(after).toHaveLength(2);
    expect(after[0]).toBe(before[0]);
    expect(after[1]).toBe(before[1]);
    api.recipeSearch.mockResolvedValueOnce({ items: [items[1]] });
    await face.refresh();
    const third = [...face.root.querySelectorAll('.hd-recipecard')];
    expect(third).toEqual([before[1]]);
  });
});

describe('pictureAt', () => {
  it('asks for the drawn width, keeping a version tag', () => {
    expect(pictureAt('/api/mealie/image/x', 420)).toBe('/api/mealie/image/x?w=420');
    expect(pictureAt('/api/mealie/image/x?v=k', 420)).toBe('/api/mealie/image/x?v=k&w=420');
    expect(pictureAt('', 420)).toBe('');
  });
});

describe('a tapped recipe keeps the grid until it is in (no "Opening…" frame)', () => {
  it('shows the recipe when it is ready, not before', () => {
    vi.useFakeTimers();
    let ready = null;
    const shown = vi.fn();
    revealWhenReady(shown, (r) => { ready = r; });
    vi.advanceTimersByTime(OPEN_WAIT_MS - 10);
    expect(shown).not.toHaveBeenCalled();
    ready();
    expect(shown).toHaveBeenCalledTimes(1);
    vi.advanceTimersByTime(OPEN_WAIT_MS);
    expect(shown).toHaveBeenCalledTimes(1);
    vi.useRealTimers();
  });

  it('a slow recipe shows "Opening…" after OPEN_WAIT_MS; a cancel shows nothing', () => {
    vi.useFakeTimers();
    const slow = vi.fn();
    revealWhenReady(slow, () => {});
    vi.advanceTimersByTime(OPEN_WAIT_MS);
    expect(slow).toHaveBeenCalledTimes(1);
    const gone = vi.fn();
    let ready = null;
    const cancel = revealWhenReady(gone, (r) => { ready = r; });
    cancel();
    ready();
    vi.advanceTimersByTime(OPEN_WAIT_MS);
    expect(gone).not.toHaveBeenCalled();
    vi.useRealTimers();
  });
});
