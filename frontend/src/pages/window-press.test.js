// The window's press states and page layout, as CSS (runtime/css/pages/window.css):
// what uiqa measured on the walls and the bedside tablet (2026-11-26).
import { describe, expect, it, vi } from 'vitest';

const ruleFor = (css, selectorPart) => {
  const m = [...css.matchAll(/([^{}]+)\{([^}]*)\}/g)].find((r) => r[1].includes(selectorPart));
  return m ? m[2] : null;
};

describe('press states the eye can see (UI-STANDARDS RESP-1, TCH-3)', () => {
  it('Back, Close, the menu and the tiles have a state layer on the touch, not a filter on near-black', async () => {
    const { readRuntimeCss, resolveWindowTokens } = await import('../../tools/runtime-css.mjs');
    const css = resolveWindowTokens(readRuntimeCss());
    for (const sel of ['.hd-win__back.is-pressed', '.hd-win__close.is-pressed', '.hd-win__more.is-pressed']) {
      const body = ruleFor(css, sel);
      expect(body, sel).toMatch(/background-color:\s*rgba\(255, 255, 255, \.3\d\)/);
      expect(body, sel).toMatch(/filter:\s*none/);
    }
    // A tile had only :active, which a touch gets late; its pressed class now shows.
    const tile = ruleFor(css, '.hd-win__tile.is-pressed');
    expect(tile).toMatch(/background-color/);
    expect(tile).toMatch(/transition:\s*none/);
  });
});

describe('pages are laid out for their content (UI-QUALITY §6, one layout system)', () => {
  it('the house menu columns fit the names, and a page title sits at its left edge', async () => {
    const { readRuntimeCss, resolveWindowTokens } = await import('../../tools/runtime-css.mjs');
    const css = resolveWindowTokens(readRuntimeCss());
    expect(css).toContain('.hd-win__house { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(13.5em, 100%), 1fr));');
    expect(css).toContain('.hd-win__overlay.is-page > .hd-win__sheet.is-entity > .hd-win__section { justify-self: start; }');
    expect(css).toContain('.hd-win__section:has(> .hd-win__house) { max-width: none; }');
  });
});

describe('the low tier keeps what is on the glass on layers (desk Pi 3, 2026-11-27)', () => {
  it('the photo, the window parts and the open overlay, never a parked one', async () => {
    const { readRuntimeCss, resolveWindowTokens } = await import('../../tools/runtime-css.mjs');
    const css = resolveWindowTokens(readRuntimeCss());
    expect(css).toContain(":root[data-tier='low'] .hd-win__overlay:not(.is-parked) { will-change: transform; }");
    expect(css).toContain(":root[data-tier='low'] .hd-backdrop,");
    expect(css).not.toMatch(/\[data-tier='low'\] \.hd-win__overlay \{[^}]*will-change/);
  });
});

describe('rows and plain buttons show the press too (uiqa crawl 2026-11-27)', () => {
  it('a row that opens something wears a state layer; any window button brightens', async () => {
    const { readRuntimeCss, resolveWindowTokens } = await import('../../tools/runtime-css.mjs');
    const css = resolveWindowTokens(readRuntimeCss());
    expect(ruleFor(css, '.hd-win__row-open.is-pressed')).toMatch(/background-color:\s*rgba\(255, 255, 255, \.16\)/);
    expect(css).toContain('.hd-win :is(button, input, textarea, [data-control]).is-pressed:not(.hd-win__chip)');
  });
});

describe('the press at night (the night tile outranked the pressed one)', () => {
  it('night has its own pressed tile, camera tile and solid chip', async () => {
    const { readRuntimeCss, resolveWindowTokens } = await import('../../tools/runtime-css.mjs');
    const css = resolveWindowTokens(readRuntimeCss());
    expect(ruleFor(css, '.hd-win.is-night .hd-win__tile.is-pressed')).toMatch(/background-color:\s*rgba\(255, 190, 120, \.22\)/);
    expect(ruleFor(css, '.hd-win.is-night .hd-win__tile--camera.is-pressed')).toMatch(/filter:\s*brightness\(\.7\)/);
    expect(ruleFor(css, '.hd-win.is-night .hd-win__chip.is-solid.is-pressed')).toMatch(/background/);
  });
});

describe('one visible pressed layer for every other control (uiqa crawl 2026-11-27)', () => {
  it('a tint and an inset ring, day and night, in the window and on full screens', async () => {
    const { readRuntimeCss, resolveWindowTokens } = await import('../../tools/runtime-css.mjs');
    const css = resolveWindowTokens(readRuntimeCss());
    const day = ruleFor(css, '.hd-win :is(button, input, textarea, [data-control]).is-pressed');
    expect(day).toMatch(/box-shadow:\s*inset 0 0 0 100vmax rgba\(255, 255, 255, \.14\)/);
    expect(day).toMatch(/outline: 2px solid/);
    expect(day).not.toMatch(/brightness/);
    expect(ruleFor(css, '.hd-win.is-night :is(button, input, textarea, [data-control]).is-pressed')).toMatch(/rgba\(255, 190, 120, \.16\)/);
    expect(ruleFor(css, '.hd-detail :is(button, input, textarea, [data-control]).is-pressed')).toMatch(/inset 0 0 0 100vmax/);
  });
});

describe('a press that opened something lets go once it is covered (uiqa crawl 2026-11-27)', () => {
  it('drops is-pressed on the next frame when the control went under an inert layer', async () => {
    const { pressFeedback } = await import('./window-parts.js');
    const root = document.createElement('div');
    const under = document.createElement('div');
    const tile = document.createElement('button');
    under.append(tile);
    root.append(under);
    document.body.append(root);
    pressFeedback(root);
    let frame = null;
    const raf = globalThis.requestAnimationFrame;
    globalThis.requestAnimationFrame = (fn) => { frame = fn; return 1; };
    try {
      tile.addEventListener('click', () => under.setAttribute('inert', ''));
      tile.click();
      expect(tile.classList.contains('is-pressed')).toBe(true);
      frame();
      expect(tile.classList.contains('is-pressed')).toBe(false);
      // A press that opened nothing stays for its moment.
      under.removeAttribute('inert');
      const other = document.createElement('button');
      root.append(other);
      other.click();
      frame();
      expect(other.classList.contains('is-pressed')).toBe(true);
    } finally {
      globalThis.requestAnimationFrame = raf;
      root.remove();
    }
  });
});

describe('a press under a screen still fading in lets go once the screen is opaque (Pi 5 traces 2026-11-28)', () => {
  it('waits out the entrance instead of repainting the covered sheet before its first frame', async () => {
    vi.useFakeTimers();
    const { pressFeedback } = await import('./window-parts.js');
    const root = document.createElement('div');
    const under = document.createElement('div');
    const chip = document.createElement('button');
    under.append(chip);
    root.append(under);
    document.body.append(root);
    pressFeedback(root);
    let frame = null;
    const raf = globalThis.requestAnimationFrame;
    globalThis.requestAnimationFrame = (fn) => { frame = fn; return 1; };
    const html = document.documentElement;
    try {
      chip.addEventListener('click', () => {
        under.classList.add('is-suspended');
        under.setAttribute('inert', '');
        html.classList.add('hd-detail-entering');
      });
      chip.click();
      frame();
      expect(chip.classList.contains('is-pressed')).toBe(true);
      vi.advanceTimersByTime(450);
      expect(chip.classList.contains('is-pressed')).toBe(false);
    } finally {
      globalThis.requestAnimationFrame = raf;
      html.classList.remove('hd-detail-entering');
      root.remove();
      vi.useRealTimers();
    }
  });
});

describe('a recipe card presses on its photograph', () => {
  it('dims the art while pressed', async () => {
    const { readRuntimeCss, resolveWindowTokens } = await import('../../tools/runtime-css.mjs');
    expect(ruleFor(resolveWindowTokens(readRuntimeCss()), '.hd-recipecard.is-pressed .hd-recipecard__art')).toMatch(/opacity:\s*\.62/);
  });
});

describe('a page slides in over what it covers (z-order, uiqa crawl 2026-11-27)', () => {
  it('what is under is beneath; a page going back stays on top while it fades', async () => {
    const { readRuntimeCss, resolveWindowTokens } = await import('../../tools/runtime-css.mjs');
    const css = resolveWindowTokens(readRuntimeCss());
    expect(ruleFor(css, '.hd-win__overlay.is-under')).toMatch(/z-index:\s*4/);
    expect(css).toContain('.hd-win__overlay.is-page.is-leaving { z-index: 6; }');
  });
});

describe('a phone sheet keeps its way out on the glass while it scrolls', () => {
  it('Back and Close stick to the sheet top on a phone', async () => {
    const { readRuntimeCss, resolveWindowTokens } = await import('../../tools/runtime-css.mjs');
    const css = resolveWindowTokens(readRuntimeCss());
    expect(css).toMatch(/\.hd-win--phone \.hd-win__sheet > \.hd-win__back,\s*\.hd-win--phone \.hd-win__sheet > \.hd-win__close \{\s*position: sticky;/);
  });
});

describe('a covered page keeps dimming the photo (no step of brightness at the end of a push)', () => {
  it('only its contents are hidden', async () => {
    const { readRuntimeCss, resolveWindowTokens } = await import('../../tools/runtime-css.mjs');
    const css = resolveWindowTokens(readRuntimeCss());
    expect(css).toContain('.hd-win__overlay.is-covered > * { visibility: hidden; }');
    expect(css).not.toContain('.hd-win__overlay.is-covered { visibility: hidden; }');
  });
});

describe('a phone camera card presses on the touch', () => {
  it('dims while pressed', async () => {
    const { readRuntimeCss, resolveWindowTokens } = await import('../../tools/runtime-css.mjs');
    expect(ruleFor(resolveWindowTokens(readRuntimeCss()), '.hd-ph__cam.is-pressed')).toMatch(/brightness\(\.72\)/);
  });
});

describe('found by the crawl gate (tools/uiqa/crawl, 2026-11-27)', () => {
  it('a phone sheet is one flex column, and its sticky Back and Close still show their press', async () => {
    const { readRuntimeCss, resolveWindowTokens } = await import('../../tools/runtime-css.mjs');
    const css = resolveWindowTokens(readRuntimeCss());
    expect(css).toContain('.hd-win--phone .hd-win__sheet { display: flex; flex-direction: column; }');
    expect(css).toMatch(/\.hd-win--phone \.hd-win__sheet > \.hd-win__back\.is-pressed,\s*\.hd-win--phone \.hd-win__sheet > \.hd-win__close\.is-pressed \{ background-color: #4b4458; \}/);
  });

  it('the shopping list ticks are the touch floor on the glass', async () => {
    const { readRuntimeCss, resolveWindowTokens } = await import('../../tools/runtime-css.mjs');
    expect(resolveWindowTokens(readRuntimeCss())).toContain('.hd-win__hosted.hd-todo .hd-todo__check { width: calc(var(--hd-touch-min, 48px) / 1.6);');
  });
});

describe('a press never stays lit (audit M2)', () => {
  const pointer = (type, target, init = {}) =>
    target.dispatchEvent(new MouseEvent(type, { bubbles: true, cancelable: true, ...init }));

  async function setup() {
    const { pressFeedback } = await import('./window-parts.js');
    const root = document.createElement('div');
    const a = document.createElement('button');
    const b = document.createElement('button');
    root.append(a, b);
    document.body.append(root);
    pressFeedback(root);
    return { root, a, b };
  }

  it('a new touch takes the last one off when its release never came', async () => {
    const { root, a, b } = await setup();
    pointer('pointerdown', a);
    expect(a.classList.contains('is-pressed')).toBe(true);
    // The release was swallowed somewhere; the next touch is elsewhere.
    pointer('pointerdown', b);
    expect(a.classList.contains('is-pressed')).toBe(false);
    expect(b.classList.contains('is-pressed')).toBe(true);
    root.remove();
  });

  it('a lost capture lets go', async () => {
    const { root, a } = await setup();
    pointer('pointerdown', a);
    pointer('lostpointercapture', a);
    expect(a.classList.contains('is-pressed')).toBe(false);
    root.remove();
  });

  it('a hold that hears nothing lets go after two seconds', async () => {
    vi.useFakeTimers();
    try {
      const { root, a } = await setup();
      pointer('pointerdown', a);
      vi.advanceTimersByTime(1900);
      expect(a.classList.contains('is-pressed')).toBe(true);
      vi.advanceTimersByTime(200);
      expect(a.classList.contains('is-pressed')).toBe(false);
      root.remove();
    } finally {
      vi.useRealTimers();
    }
  });
});

describe('the sheet\'s "more below" is decided on layout (audit L8)', () => {
  it('asks again when a child resizes, with no late timer', async () => {
    const observers = [];
    const RO = globalThis.ResizeObserver;
    globalThis.ResizeObserver = class {
      constructor(cb) { this.cb = cb; this.targets = []; observers.push(this); }
      observe(t) { this.targets.push(t); }
      unobserve() {}
      disconnect() { this.targets = []; }
    };
    const timeout = vi.spyOn(globalThis, 'setTimeout');
    try {
      const { markScroll } = await import('./window-parts.js');
      const body = document.createElement('div');
      const list = document.createElement('div');
      body.append(list);
      document.body.append(body);
      let content = 100;
      Object.defineProperty(body, 'clientHeight', { get: () => 300 });
      Object.defineProperty(body, 'scrollHeight', { get: () => content });
      markScroll(body);
      expect(timeout).not.toHaveBeenCalled();
      const [ro] = observers;
      expect(ro.targets).toContain(body);
      expect(ro.targets).toContain(list);
      ro.cb([]);
      expect(body.classList.contains('has-more')).toBe(false);
      // The library arrived: the list grew.
      content = 900;
      ro.cb([]);
      expect(body.classList.contains('has-more')).toBe(true);
      // A child added later is watched too.
      const late = document.createElement('div');
      body.append(late);
      await Promise.resolve();
      expect(ro.targets).toContain(late);
      body.remove();
    } finally {
      globalThis.ResizeObserver = RO;
      timeout.mockRestore();
    }
  });
});

describe('the press on the media stage (crawl PRESS, living room tablet stage, 2026-11-28)', () => {
  it('its chips and its close keep a pressed look over the stage\'s own surfaces', async () => {
    const { readRuntimeCss, resolveWindowTokens } = await import('../../tools/runtime-css.mjs');
    const css = resolveWindowTokens(readRuntimeCss());
    const pressed = ruleFor(css, '.hd-win__stage :is(.hd-win__chip, .hd-win__close).is-pressed');
    expect(pressed).toMatch(/background-color:\s*#4b4459/);
    // Heavier than the stage's surface rule, so order can never undo it again.
    expect(css.indexOf('.hd-win__stage :is(.hd-win__chip, .hd-win__close).is-pressed'))
      .toBeGreaterThan(css.indexOf('.hd-win__stage .hd-win__chip, .hd-win__stage .hd-win__dpad-key'));
    expect(ruleFor(css, '.hd-win__stage .hd-win__chip.is-solid.is-pressed')).toMatch(/background-color:\s*#fff/);
  });
});

describe('a tap lets its focus go before its handlers run (desk Pi 3 traces 2026-11-28)', () => {
  it('a finger tap blurs the control first; a key click and a field keep their focus', async () => {
    const { pressFeedback } = await import('./window-parts.js');
    const root = document.createElement('div');
    const button = document.createElement('button');
    const field = document.createElement('input');
    root.append(button, field);
    document.body.append(root);
    pressFeedback(root);
    const raf = globalThis.requestAnimationFrame;
    globalThis.requestAnimationFrame = () => 1;
    try {
      let focusedInHandler = null;
      button.addEventListener('click', () => { focusedInHandler = document.activeElement === button; });
      button.focus();
      button.dispatchEvent(new MouseEvent('click', { bubbles: true, detail: 1 }));
      expect(focusedInHandler).toBe(false);
      // A key's click (detail 0): its focus stays where the keys left it.
      button.focus();
      button.dispatchEvent(new MouseEvent('click', { bubbles: true, detail: 0 }));
      expect(focusedInHandler).toBe(true);
      field.focus();
      field.dispatchEvent(new MouseEvent('click', { bubbles: true, detail: 1 }));
      expect(document.activeElement).toBe(field);
    } finally {
      globalThis.requestAnimationFrame = raf;
      root.remove();
    }
  });
});

describe('what the desk Pi 3 cannot afford per frame or per restyle (desk traces 2026-11-28)', () => {
  it('kills motion by property, never a duration on every element', async () => {
    const { readRuntimeCss, resolveWindowTokens } = await import('../../tools/runtime-css.mjs');
    const rule = [...resolveWindowTokens(readRuntimeCss()).matchAll(/([^{}]+)\{([^}]*)\}/g)]
      .find((r) => r[1].replace(/\/\*[\s\S]*?\*\//g, '').trim() === "[data-tier='low'] *")?.[2]
      ?.replace(/\/\*[\s\S]*?\*\//g, '') ?? '';
    expect(rule).toContain('transition-property: none !important');
    expect(rule).toContain('animation-name: none !important');
    expect(rule).not.toMatch(/transition-duration|animation:/);
  });

  it('parks kept sheets hidden whole, and filters nothing the size of the glass in the evening', async () => {
    const { readRuntimeCss, resolveWindowTokens } = await import('../../tools/runtime-css.mjs');
    const css = resolveWindowTokens(readRuntimeCss());
    expect(css).toContain(":root[data-tier='low'] .hd-win__overlay.is-parked { content-visibility: hidden; }");
    expect(css).toContain(":root[data-tier='low'][data-phase='evening'] .hd-tile { filter: none; }");
  });
});

describe('a title with no break in it (crawl FIT, phone, edge house, 2026-11-28)', () => {
  it('breaks inside the word instead of running the sheet sideways', async () => {
    const { readRuntimeCss, resolveWindowTokens } = await import('../../tools/runtime-css.mjs');
    const body = ruleFor(resolveWindowTokens(readRuntimeCss()), '.hd-win__section-title > span');
    expect(body).toMatch(/min-width:\s*0/);
    expect(body).toMatch(/overflow-wrap:\s*anywhere/);
  });
});
