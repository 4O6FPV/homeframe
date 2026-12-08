import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import { runtimeCssFiles } from '../../tools/runtime-css.mjs';
import { clockDial, levelViz, setDialTime } from './window-viz.js';

const read = (tail) => readFileSync(runtimeCssFiles().find((file) => file.endsWith(tail)), 'utf8');
const bare = (css) => css.replace(/\/\*[\s\S]*?\*\//g, '');

describe('the window theme layer (runtime/css/themes/window.css)', () => {
  const root = read('/tokens/root.css');
  const layer = bare(read('/themes/window.css'));

  it('remixes every translucent window token from its re-pointed base', () => {
    const bases = new Set([...layer.matchAll(/--hd-win-([a-z0-9-]+?):\s*(?:var\(--h[du]e?-|color-mix\(in srgb, var\(--hd-(?!win))/g)].map((m) => m[1]));
    expect(bases.has('fg')).toBe(true);
    expect(bases.has('sheet')).toBe(true);
    const missing = [];
    for (const m of root.matchAll(/^\s*--hd-win-([a-z0-9-]+)-a([0-9_]+):/gm)) {
      const [, base, alpha] = m;
      if (!bases.has(base)) continue;
      const pct = alpha.replace('_', '.');
      if (!layer.includes(`--hd-win-${base}-a${alpha}: color-mix(in srgb, var(--hd-win-${base}) ${pct}%, transparent);`)) {
        missing.push(`--hd-win-${base}-a${alpha}`);
      }
    }
    expect(missing).toEqual([]);
  });

  it('never reaches a window with no theme: every rule is keyed on a data-th axis or draws only the hidden figures', () => {
    const selectors = [...layer.matchAll(/(^|})\s*([^{}@]+)\{/g)].map((m) => m[2].trim()).filter(Boolean);
    const loose = selectors.filter((sel) => sel.split(/,(?![^(]*\))/).some((one) => {
      const s = one.trim();
      return !s.startsWith(':root[data-th-') && !/^\.hd-win__(dial|viz|ring|gauge)/.test(s);
    }));
    expect(loose).toEqual([]);
    expect(bare(read('/pages/window.css'))).toContain('.hd-win__dial, .hd-win__viz { display: none; }');
  });

  it('keeps glass to the glass chrome and off the low tier', () => {
    for (const m of layer.matchAll(/([^{}]+)\{[^}]*backdrop-filter/g)) {
      expect(m[1]).toContain("[data-th-chrome='glass']:not([data-tier='low'])");
    }
  });
});

describe('the drawn figures (pages/window-viz.js)', () => {
  it('a dial has sixty ticks, four numerals and two hands turned by custom properties', () => {
    const dial = clockDial();
    expect(dial.querySelectorAll('.hd-win__dial-tick, .hd-win__dial-minute')).toHaveLength(60);
    expect([...dial.querySelectorAll('.hd-win__dial-num')].map((t) => t.textContent)).toEqual(['12', '3', '6', '9']);
    const host = document.createElement('div');
    setDialTime(host, new Date(2026, 10, 29, 7, 30));
    expect(host.style.getPropertyValue('--hd-win-hour')).toBe('0.63turn');
    expect(host.style.getPropertyValue('--hd-win-minute')).toBe('0.5turn');
  });

  it('a level figure carries a ring and an eleven-tick gauge with one needle', () => {
    const viz = levelViz();
    expect(viz.querySelector('.hd-win__ring-arc')).not.toBeNull();
    expect(viz.querySelectorAll('.hd-win__gauge-tick')).toHaveLength(11);
    expect(viz.querySelectorAll('.hd-win__gauge-needle')).toHaveLength(1);
  });
});

describe('window motion: minimal and reduced motion never move anything large', () => {
  const theme = bare(read('/themes/window.css'));
  const page = bare(read('/pages/window.css'));

  it('the minimal theme fades every sheet, card, note and track pill in, and drops the leave slide', () => {
    for (const part of ['sheet', 'attn', 'note', 'greet', 'track']) {
      expect(theme).toMatch(new RegExp(`data-th-motion='minimal'\\] \\.hd-win__${part}[^{]*\\{[^}]*animation-name: hd-win-fade`));
    }
    expect(theme).toMatch(/minimal'\] \.hd-win__track\.is-leaving \{ animation: none; \}/);
  });

  it('reduced motion is a CSS rule, not only the JS check in window-open.js', () => {
    const block = page.slice(page.indexOf('@media (prefers-reduced-motion: reduce)'));
    expect(block).toMatch(/\.hd-win__arrive,\s*\.hd-win__attn, \.hd-win__note, \.hd-win__greet, \.hd-win__track \{ animation: none; \}/);
    expect(block).toContain('.hd-win__overlay.is-page > .hd-win__sheet { transition: none; }');
  });
});
