import { describe, expect, it, beforeEach } from 'vitest';
import { applyWorld, seasonOf, variantsFor, worldCss } from './world.js';

const THEME = {
  id: 'linen',
  attrs: { world: 'linen', chrome: 'glass', surface: 'texture', motion: 'calm', layout: 'grid', status: 'dot' },
  base: { '--hd-font-family': "'Plus Jakarta Sans', system-ui, sans-serif", '--hd-radius': 'calc(12px * var(--hd-scale))', '--hd-motion-base': '240ms' },
  stages: {
    day: { '--hd-bg': '#e6dfd3', '--hd-text': '#2b2118' },
    evening: { '--hd-bg': '#d8cbb8' },
    night: { '--hd-bg': '#1a140f', '--hd-text': '#a99a88' },
    resting: { '--hd-bg': '#e6dfd3' },
  },
  seasons: null,
  devices: { tv: { type_scale: 1.25 } },
};

describe('world', () => {
  beforeEach(() => {
    document.head.innerHTML = '';
    for (const a of [...document.documentElement.getAttributeNames()]) document.documentElement.removeAttribute(a);
  });

  it('writes the stages under the phase selectors and the axes as attributes', () => {
    applyWorld(THEME, { doc: document });
    const css = document.getElementById('hd-world').textContent;
    expect(css).toContain("[data-th-world='linen']");
    expect(css).toContain("[data-phase='evening'] { --hd-bg: #d8cbb8; }");
    expect(css).toContain('--hd-night-ink: #a99a88');
    const root = document.documentElement;
    expect(root.dataset.thChrome).toBe('glass');
    expect(root.dataset.thSurface).toBe('texture');
    expect(root.dataset.thDevice).toBe('wall');
  });

  it('keeps a theme’s own night ink over its night text, and the sheets axis', () => {
    const own = { ...THEME, attrs: { ...THEME.attrs, sheets: 'window' }, base: { ...THEME.base, '--hd-night-ink': '#b9ab95' } };
    applyWorld(own, { doc: document });
    const css = document.getElementById('hd-world').textContent;
    expect(css).toContain('--hd-night-ink: #b9ab95');
    expect(css).not.toContain('--hd-night-ink: #a99a88');
    expect(css.match(/--hd-night-ink/g)).toHaveLength(1);
    expect(document.documentElement.dataset.thSheets).toBe('window');
  });

  it('makes the low tier swaps itself and follows a tier learned later', async () => {
    applyWorld(THEME, { doc: document });
    document.documentElement.dataset.tier = 'low';
    await new Promise((r) => setTimeout(r, 0));
    const root = document.documentElement;
    expect(root.dataset.thChrome).toBe('flat');
    expect(root.dataset.thSurface).toBe('solid');
    expect(root.dataset.thMotion).toBe('minimal');
  });

  it('drops anything that is not a safe value', () => {
    const evil = { ...THEME, base: { '--hd-bg': 'red; } body { display:none', '--x-evil': '#fff', '--hd-ok': 'url(http://x)' } };
    const css = worldCss(evil);
    expect(css).not.toContain('display:none');
    expect(css).not.toContain('--x-evil');
    expect(css).not.toContain('url(');
  });

  it('drops an unbalanced quote and an unsafe night ink', () => {
    const evil = {
      ...THEME,
      base: { ...THEME.base, '--hd-font-family': "'Geist, sans-serif" },
      stages: { ...THEME.stages, night: { '--hd-text': 'red; } body { display:none' } },
    };
    const css = worldCss(evil);
    expect(css).not.toContain("'Geist");
    expect(css).not.toContain('display:none');
    expect(css).toContain('--hd-night-ink: #b9ab95;');
    expect(worldCss(THEME)).toContain('--hd-night-ink: #a99a88;');
  });

  it('takes itself off, and null leaves the stylesheet look', () => {
    const off = applyWorld(THEME, { doc: document });
    off();
    expect(document.getElementById('hd-world')).toBeNull();
    expect(document.documentElement.dataset.thWorld).toBeUndefined();
    applyWorld(null, { doc: document });
    expect(document.getElementById('hd-world')).toBeNull();
  });

  it('replaces the house accents and the face from before themes', () => {
    const root = document.documentElement;
    root.style.setProperty('--hd-accent-day', '#123456');
    root.dataset.face = 'bloom';
    applyWorld(THEME, { doc: document });
    expect(root.style.getPropertyValue('--hd-accent-day')).toBe('');
    expect(root.dataset.face).toBeUndefined();
  });

  it('turns with the year, both hemispheres', () => {
    expect(seasonOf(new Date(2026, 10, 29))).toBe('autumn');
    expect(seasonOf(new Date(2026, 0, 5))).toBe('winter');
    expect(seasonOf(new Date(2026, 3, 5))).toBe('spring');
    expect(seasonOf(new Date(2026, 6, 5))).toBe('summer');
    expect(seasonOf(new Date(2026, 6, 5), 'south')).toBe('winter');
  });

  it('applies the season patch over the stage', () => {
    const t = { ...THEME, seasons: { winter: { stages: { day: { '--hd-accent': '#34698c' } } } } };
    expect(worldCss(t, { season: 'winter' })).toContain('--hd-accent: #34698c');
  });

  it('maps device classes', () => {
    expect(variantsFor(THEME.attrs, { deviceClass: 'tv' }).device).toBe('tv');
    expect(variantsFor(THEME.attrs, { deviceClass: 'tablet' }).device).toBe('wall');
    expect(worldCss(THEME, { deviceClass: 'tv' })).toContain('--th-type-scale: 1.25');
  });
});
