/**
 * No admin class an ad blocker hides.
 *
 * The admin's classes were `ad-…`, and EasyList hides `.ad-main` and `.ad-tabs`
 * (with `ad-btn`, `ad-row`…): behind uBlock the admin was its header and footer
 * on an empty page, nothing in the console to say why (2026-10-29). The prefix
 * is `hda-` now; this keeps `ad-` from coming back.
 */
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

const here = dirname(fileURLToPath(import.meta.url));

function* sources(dir) {
  for (const name of readdirSync(dir)) {
    if (name === 'node_modules' || name.endsWith('.test.js') || name.endsWith('.test.tsx')) continue;
    const path = join(dir, name);
    if (statSync(path).isDirectory()) yield* sources(path);
    else if (/\.(tsx?|css|html)$/.test(name)) yield path;
  }
}

describe('admin class names', () => {
  it('never start with ad-, which ad blockers hide', () => {
    const found = [];
    for (const path of sources(here)) {
      for (const match of readFileSync(path, 'utf8').matchAll(/(?<![A-Za-z0-9_-])ad-[a-z][a-z0-9_-]*/g)) {
        found.push(`${path.slice(here.length + 1)}: ${match[0]}`);
      }
    }
    expect(found).toEqual([]);
  });
});
