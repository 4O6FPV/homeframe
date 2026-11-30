/* The dark palette exists twice in runtime.css by necessity: once as the
 * pre-JS default (`@media (prefers-color-scheme: dark) :root:not([data-theme])`)
 * and once for the controller's stamp (`:root[data-theme='dark']`). CSS offers
 * no way to share declarations across those two selectors without a
 * preprocessor, so the duplication stays — and this test is the missing link
 * between the copies: an edit to one block that forgets the other now fails
 * here instead of shipping a first-paint that disagrees with the settled
 * theme (a divergence nobody sees in review, because each block reads fine
 * alone).
 */
import { describe, expect, it } from 'vitest';

import { readRuntimeCss } from '../tools/runtime-css.mjs';

const css = readRuntimeCss();

/** Declarations of a block, as a comparable `prop: value` map (comments stripped). */
function declarations(block) {
  const out = {};
  for (const line of block.replace(/\/\*[\s\S]*?\*\//g, '').split(';')) {
    const idx = line.indexOf(':');
    if (idx === -1) continue;
    const prop = line.slice(0, idx).trim();
    if (!prop.startsWith('--')) continue;
    out[prop] = line.slice(idx + 1).replace(/\s+/g, ' ').trim();
  }
  return out;
}

function blockAfter(marker) {
  const start = css.indexOf(marker);
  expect(start, `selector ${marker} present`).toBeGreaterThan(-1);
  const open = css.indexOf('{', start);
  const close = css.indexOf('}', open);
  return css.slice(open + 1, close);
}

describe('dark palette twins', () => {
  it('the media-query default and the data-theme block declare identical tokens', () => {
    const preJs = declarations(blockAfter(':root:not([data-theme])'));
    const stamped = declarations(blockAfter(":root[data-theme='dark']"));
    expect(Object.keys(preJs).length).toBeGreaterThan(10);
    expect(stamped).toEqual(preJs);
  });
});
