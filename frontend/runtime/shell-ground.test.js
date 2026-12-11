/* What the browser paints before runtime.css has come is the shell's
 * `color-scheme` meta and nothing else: the sheet blocks rendering, and the
 * boot script waits behind it. With "light" in it a Raspberry Pi showed a
 * white page between its dark Starting page and the board for as long as the
 * sheet took on slow Wi-Fi (#217; measured in tools/pilab/nav-check.sh).
 *
 * It may be dark only because the page never leaves the choice to it once it
 * runs: the boot script (backend pages/wall-boot.js) and core/theme.js both
 * set `color-scheme` on the root element, light themes included. These tests
 * hold the three together.
 */
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

const read = (path) => readFileSync(fileURLToPath(new URL(path, import.meta.url)), 'utf8');
/** The shell with its comments cut out, by position: no pattern to get around. */
const uncommented = (html) => {
  let out = '';
  let at = 0;
  for (;;) {
    const open = html.indexOf('<!--', at);
    if (open === -1) return out + html.slice(at);
    out += html.slice(at, open);
    const close = html.indexOf('-->', open + 4);
    if (close === -1) return out;
    at = close + 3;
  }
};
const shell = uncommented(read('./index.html'));

describe('the shell before its style sheet', () => {
  it('declares a dark color scheme only, so the unpainted page is dark', () => {
    const metas = [...shell.matchAll(/<meta\s+name="color-scheme"\s+content="([^"]*)"/g)];
    expect(metas.map((m) => m[1])).toEqual(['dark']);
  });

  it('declares it before the style sheet that blocks the first paint', () => {
    const meta = shell.indexOf('name="color-scheme"');
    const sheet = shell.indexOf('rel="stylesheet"');
    expect(meta).toBeGreaterThan(-1);
    expect(sheet).toBeGreaterThan(meta);
  });

  it('is overridden for every theme once the page runs', () => {
    // The two places that stamp the theme also stamp the scheme, light or
    // dark: a light theme's form controls and scrollbars never see the meta.
    expect(read('../src/core/theme.js')).toContain("root.style.colorScheme = palette === 'light' ? 'light' : 'dark';");
    expect(read('../../backend/homeframe/pages/wall-boot.js')).toContain(
      "r.style.colorScheme = look.theme === 'light' ? 'light' : 'dark';",
    );
  });
});
