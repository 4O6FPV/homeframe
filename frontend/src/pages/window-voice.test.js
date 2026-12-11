// @vitest-environment jsdom
/**
 * What a voice request does on the window face (runtime/open-request.js,
 * backend voice/actions.py): "show the weather" and "show the shopping list"
 * open the face's own sheets, "close that" closes the open one, and with
 * nothing open it is nothing at all.
 */
import { beforeEach, describe, expect, it } from 'vitest';

import { _resetSurfaceManager } from '../core/surface-manager.js';
import { requestClose, requestOpen } from '../runtime/open-request.js';

beforeEach(() => _resetSurfaceManager());

const TOP = '.hd-win__overlay:not(.is-closing):not(.is-under)';

async function mount(config = {}) {
  const { default: widget } = await import('./window.js');
  const root = widget.render({
    states: {
      'todo.shopping_list': { state: '2', attributes: { friendly_name: 'Shopping List' } },
      'weather.home': { state: 'sunny', attributes: { temperature: 60 } },
    },
    config: { tiles: [], weather: 'weather.home', ...config },
    api: { getTodoItems: async () => [] },
    callService: () => {},
  });
  document.body.append(root);
  return root;
}

describe('a voice request on the window face', () => {
  it('opens the weather, and "close that" closes it', async () => {
    const root = await mount();
    expect(requestOpen({ type: 'open', path: 'weather' })).toBe(true);
    expect(root.querySelector(`${TOP} .hd-win__section-title`).textContent).toContain('Weather');
    requestClose();
    expect(root.querySelector(TOP)).toBeNull();
    root._destroy();
  });

  it('opens the shopping list', async () => {
    const root = await mount();
    expect(requestOpen({ type: 'open', path: 'shopping' })).toBe(true);
    expect(root.querySelector(`${TOP} .hd-win__sheet`)).not.toBeNull();
    requestClose();
    expect(root.querySelector(TOP)).toBeNull();
    root._destroy();
  });

  it('"close that" with nothing open changes nothing', async () => {
    const root = await mount();
    const before = root.innerHTML;
    expect(() => requestClose()).not.toThrow();
    expect(root.querySelector(TOP)).toBeNull();
    expect(root.innerHTML).toBe(before);
    root._destroy();
  });

  it('closes a sheet a person opened by hand too', async () => {
    const root = await mount();
    root.querySelector('.hd-win__more').click();
    expect(root.querySelector(`${TOP} .hd-win__house`)).not.toBeNull();
    requestClose();
    expect(root.querySelector(TOP)).toBeNull();
    root._destroy();
  });

  it('does not open a shopping list the board hides', async () => {
    const root = await mount({ menu_hide: ['shopping'] });
    requestOpen({ type: 'open', path: 'shopping' });
    expect(root.querySelector(TOP)).toBeNull();
    root._destroy();
  });

  it('hears nothing once the face is gone', async () => {
    const root = await mount();
    root._destroy();
    requestOpen({ type: 'open', path: 'weather' });
    requestClose();
    expect(root.querySelector(TOP)).toBeNull();
  });
});
