// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';

const { opened } = vi.hoisted(() => ({ opened: [] }));
vi.mock('./entity.js', () => ({
  openEntityDetail: (id, ctx, options) => {
    opened.push([id, options]);
    return { id };
  },
}));
vi.mock('./light.js', () => ({ openLightDetail: (id) => ({ light: id }) }));
vi.mock('./media.js', () => ({ openMediaDetail: (id) => ({ media: id }) }));

import { entityDetail, openMoreInfo } from './more-info.js';

afterEach(() => {
  opened.length = 0;
});

describe('more info opens the screen for what it is (issue 75)', () => {
  it('a light or a speaker opens its own screen at once, without the generic one', () => {
    expect(openMoreInfo('light.desk', {})).toEqual({ light: 'light.desk' });
    expect(openMoreInfo('media_player.kitchen', {})).toEqual({ media: 'media_player.kitchen' });
    expect(openMoreInfo('', {})).toBeNull();
    expect(entityDetail.loaded).toBeNull();
  });

  it('anything else waits for the generic screen once, the card busy, and opens the last hold', async () => {
    const card = document.createElement('div');
    expect(openMoreInfo('lock.front', {}, { origin: card })).toBeNull();
    expect(card.getAttribute('aria-busy')).toBe('true');
    expect(openMoreInfo('cover.blinds', {}, { origin: card })).toBeNull();
    await entityDetail.load();
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(opened.map(([id]) => id)).toEqual(['cover.blinds']);
    expect(card.hasAttribute('aria-busy')).toBe(false);
    // Loaded: the same synchronous open it always was.
    expect(openMoreInfo('lock.front', {})).toEqual({ id: 'lock.front' });
  });
});
