/** Custom tiles in the admin's language (#269): a manifest's `translations` over its own words. */

import { afterEach, describe, expect, it, vi } from 'vitest';

import { customTilesApi, localizeTile, type TileVersion } from './customTiles';
import { setLocale } from '../../src/core/i18n.js';

const tile: TileVersion = {
  id: 'light-switch', name: 'Light switch', version: '2.1.0', api: 2,
  description: 'A large on/off switch.', author: 'Homeframe', license: 'MIT',
  entities: [
    { slot: 'lamp', label: 'The light or plug to switch', domains: ['light'], attributes: [], actions: [], optional: false },
    { slot: 'extra', label: 'Another', domains: ['sensor'], attributes: [], actions: [], optional: true },
  ],
  translations: { ar: { name: 'مفتاح الإضاءة', labels: { lamp: 'المصباح' } } },
  hash: 'abc', bytes: 10,
};

afterEach(() => {
  vi.unstubAllGlobals();
  setLocale('en-US');
});

describe('localizeTile', () => {
  it('takes the language tag whole, then its language, and keeps English for what is not given', () => {
    for (const tag of ['ar', 'ar-EG']) {
      const out = localizeTile(tile, tag);
      expect(out.name).toBe('مفتاح الإضاءة');
      expect(out.description).toBe('A large on/off switch.');
      expect(out.entities.map((slot) => slot.label)).toEqual(['المصباح', 'Another']);
    }
  });

  it('leaves a tile alone in a language it does not speak, or with no translations', () => {
    expect(localizeTile(tile, 'en-US')).toBe(tile);
    const bare = { ...tile, translations: undefined };
    expect(localizeTile(bare, 'ar')).toBe(bare);
  });

  it('localizes the listing, its tile names included, in the admin language', async () => {
    setLocale('ar');
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({
      enabled: true, api_versions: [2], limits: {}, problems: [],
      tiles: [{ id: 'light-switch', name: 'Light switch', versions: [tile] }],
    }), { status: 200, headers: { 'Content-Type': 'application/json' } })));
    const listing = await customTilesApi.customTiles();
    expect(listing.tiles[0]?.name).toBe('مفتاح الإضاءة');
    expect(listing.tiles[0]?.versions[0]?.entities[0]?.label).toBe('المصباح');
  });
});
