/**
 * The kitchen's pages are loaded on demand (./kitchen.js): what the board
 * registers stands in until the chunk is in, then is the page itself.
 */
import { describe, expect, it, vi } from 'vitest';

const boardCtx = () => ({
  dashboard: { pages: [{ id: 'recipes', widgets: [{ id: 'w1', type: 'recipes' }] }] },
  pageId: 'recipes',
  widgetId: 'w1',
  api: { recipeSearch: vi.fn().mockResolvedValue({ items: [] }), recipe: vi.fn() },
});

describe('the kitchen pages, on demand', () => {
  it('keeps the registry entry the page had, for the board and the palette', async () => {
    const { recipesWidget, mealsWidget } = await import('./kitchen.js');
    const real = await import('./kitchen-pages.js');
    for (const [stand, page] of [[recipesWidget, real.recipesWidget], [mealsWidget, real.mealsWidget]]) {
      for (const key of ['type', 'displayName', 'category', 'description', 'defaultSize', 'minSize', 'configSchema']) {
        expect(stand[key]).toEqual(page[key]);
      }
    }
  });

  it('draws the page frame first, then becomes the page once it is in', async () => {
    vi.resetModules();
    const { kitchen, recipesWidget } = await import('./kitchen.js');
    expect(kitchen.loaded).toBeNull();
    const host = document.createElement('div');
    const standIn = recipesWidget.render(boardCtx());
    host.append(standIn);
    expect(standIn.classList.contains('hd-recipeshost')).toBe(true);
    expect(standIn.dataset.ownPage).toBe('true');
    await kitchen.load();
    await Promise.resolve();
    const page = host.firstElementChild;
    expect(page).not.toBe(standIn);
    expect(page.classList.contains('hd-recipeshost')).toBe(true);
    expect(page.querySelector('input')).toBeTruthy();
    expect(standIn._face).toBe(page._face);
    // Once it is in, the board draws the page itself, at once.
    const again = recipesWidget.render(boardCtx());
    expect(again.querySelector('input')).toBeTruthy();
  });

  it('a stand-in let go before the chunk came is never swapped', async () => {
    vi.resetModules();
    const { kitchen, mealsWidget } = await import('./kitchen.js');
    const host = document.createElement('div');
    const standIn = mealsWidget.render({ ...boardCtx(), api: {} });
    host.append(standIn);
    standIn._destroy();
    await kitchen.load();
    await Promise.resolve();
    expect(host.firstElementChild).toBe(standIn);
  });
});
