import { describe, expect, it } from 'vitest';

import { readRuntimeCss } from '../../tools/runtime-css.mjs';
import { TRANSFORMS, applyRotation } from './rotation.js';

describe('the page turned in the browser', () => {
  it('names every turn and mirror on the document', () => {
    for (const name of TRANSFORMS.filter((t) => t !== 'normal')) {
      expect(applyRotation(name)).toBe(name);
      expect(document.documentElement.dataset.rotate).toBe(name);
    }
  });

  it('takes the attribute away for no turn, null or a name from nowhere', () => {
    for (const none of ['normal', null, undefined, 'sideways', 90]) {
      applyRotation('90');
      expect(applyRotation(none)).toBe(null);
      expect(document.documentElement.dataset.rotate).toBeUndefined();
    }
  });

  it('has a rule for every turn, and the window measures the turned glass', () => {
    const css = readRuntimeCss();
    for (const name of TRANSFORMS.filter((t) => t !== 'normal')) {
      expect(css).toContain(`:root[data-rotate='${name}'] body { transform:`);
    }
    const swapped = css.slice(0, css.indexOf('{ --hd-win-h: 100vw; }'));
    const lastRule = swapped.slice(swapped.lastIndexOf('}') + 1);
    for (const quarter of ['90', '270', 'flipped-90', 'flipped-270']) {
      expect(lastRule).toContain(`:root[data-rotate='${quarter}']`);
    }
  });
});
