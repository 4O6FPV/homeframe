import { describe, expect, it } from 'vitest';
import { readRuntimeCss } from '../../tools/runtime-css.mjs';
import { resolveWindowTokens } from '../../tools/runtime-css.mjs';

describe('nothing white at night', () => {
  const css = resolveWindowTokens(readRuntimeCss());
  const rule = (selector) => {
    const at = css.indexOf(`${selector} {`);
    return at === -1 ? '' : css.slice(at, css.indexOf('}', at));
  };
  it('the intercom buttons, the playing bar and a phone\'s camera stills go dim and warm', () => {
    expect(rule('html.hd-win-night .hd-intercom__btn.is-hangup')).toMatch(/background: #7a1a14/);
    expect(rule('html.hd-win-night .hd-intercom__btn.is-answer')).toMatch(/background: #2c5233/);
    expect(rule('.hd-win.is-night .hd-win__np-progress i')).toMatch(/rgba\(255, 190, 120/);
    expect(rule('.hd-win.is-night .hd-ph__cam img')).toMatch(/brightness\(\.6\)/);
  });
  it('an alert pill at night says so without lighting the room', () => {
    expect(rule('.hd-win.is-night .hd-win__pill.is-attention')).toMatch(/rgba\(255, 170, 80, \.5\)/);
  });
});

describe('a tile says what it can and an ellipsis for the rest', () => {
  it('the value is no wider than its tile, so its ellipsis comes', () => {
    const css = resolveWindowTokens(readRuntimeCss());
    const at = css.indexOf('.hd-win__tile-value {');
    const rule = css.slice(at, css.indexOf('}', at));
    expect(rule).toMatch(/max-width: 100%/);
    expect(rule).toMatch(/text-overflow: ellipsis/);
  });
});

describe('the alert pill answers the finger', () => {
  it('has a pressed look, day and night', () => {
    const css = resolveWindowTokens(readRuntimeCss());
    expect(css).toMatch(/\.hd-win__pill\.is-attention\.is-pressed \{ background-color: #d99a3d/);
    expect(css).toMatch(/\.hd-win\.is-night \.hd-win__pill\.is-attention\.is-pressed \{/);
  });
});

describe('a panel over a hosted face is solid', () => {
  it('the wide sheet names a solid surface and the "play on" picker and music mode\'s sheets use it', () => {
    const css = readRuntimeCss();
    const rule = (selector) => {
      const at = css.indexOf(selector);
      return at === -1 ? '' : css.slice(at, css.indexOf('}', at));
    };
    // The palette rule for hosted faces, not the first rule with that selector.
    const at = css.indexOf('--hd-surface: var(--hd-win-fg-a6)');
    expect(css.slice(css.lastIndexOf('{', at), css.indexOf('}', at))).toMatch(/--hd-surface-solid: var\(--hd-win-sheet\)/);
    for (const selector of ['.hd-mc__picker {', '.hd-mm__sheetbox {', '.hd-mm__confirmbox {']) {
      expect(rule(selector), selector).toMatch(/background: var\(--hd-surface-solid, var\(--hd-surface\)\)/);
    }
  });
});
