import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';

import { ICONS } from '../core/icons.js';

// The window names its icons by key; one ICONS does not have falls back to the
// sensor's thermometer. "tv" and "todo" did, so Watch and the shopping list wore
// a thermometer (uicrawl, 2026-10-29).
describe('every icon the window names exists', () => {
  it('in core/icons.js ICONS', () => {
    const files = ['window.js', 'window-sheets.js', 'window-house.js', 'window-calendar.js', 'window-media.js', 'window-parts.js',
      'window-open.js', 'window-rooms.js', 'window-menu.js', 'window-glance.js', 'window-tiles.js', 'window-common.js'];
    const used = new Set();
    for (const file of files) {
      const src = readFileSync(join(dirname(fileURLToPath(import.meta.url)), file), 'utf8');
      for (const m of src.matchAll(/(?:iconName: |icon: |entry\([^,]+, )'([a-zA-Z]+)'/g)) used.add(m[1]);
    }
    expect(used.size).toBeGreaterThan(10);
    expect([...used].filter((name) => !ICONS[name])).toEqual([]);
  });
});
