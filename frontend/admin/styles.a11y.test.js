import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

const css = (name) => readFileSync(join(import.meta.dirname, 'styles', name), 'utf8')
  .replace(/\/\*[\s\S]*?\*\//g, '');
const base = css('base.css');

describe('the admin under a device accessibility setting', () => {
  it('has a high-contrast token set built from the existing tokens', () => {
    const block = base.slice(base.indexOf('@media (prefers-contrast: more)'));
    expect(block).toMatch(/--color-rule:\s*color-mix/);
    expect(block).toMatch(/--color-ink-2:\s*var\(--color-ink\)/);
    expect(block).toMatch(/--color-focus:\s*var\(--color-ink\)/);
    expect(block).toMatch(/--ring:\s*0 0 0 3px/);
  });

  it('draws focus, borders and the selected state with system colors when colors are forced', () => {
    const block = base.slice(base.indexOf('@media (forced-colors: active)'));
    expect(block).toContain('outline: 3px solid Highlight');
    expect(block).toMatch(/\.hda-btn[\s\S]*border: 1px solid CanvasText/);
    expect(block).toContain("[aria-current='page'] { outline: 2px solid Highlight; }");
    expect(block).toMatch(/aria-pressed='true'[\s\S]*background: Highlight/);
    expect(block).toMatch(/\.hda-switch::before/);
  });

  it('removes entrance movement under reduced motion, keeping only a short fade', () => {
    const block = base.slice(base.indexOf('@media (prefers-reduced-motion: reduce)'));
    expect(block).toMatch(/\.hda-dialog[^{]*\.hda-sheet[^{]*\{\s*animation-name: hda-fade-in !important/);
    expect(base).toMatch(/@keyframes hda-fade-in \{ from \{ opacity: 0; \} \}/);
  });
});
