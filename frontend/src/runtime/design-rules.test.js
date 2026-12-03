/**
 * The stylesheet's contrast contracts, held by computation — #132/#134.
 *
 * jsdom cannot resolve `color-mix()` or container queries, so these tests do
 * two things instead:
 *
 *  1. Pin the *rule structure*: the pale domain hues are never small-text ink
 *     (the `--tile-hue-ink` recipe is used where the audit measured failures),
 *     the weather low lost its double de-emphasis, the camera scrim holds its
 *     dense zone under the label, the poster fade is a class the global
 *     `[hidden]` rule cannot kill, display numbers stay capped.
 *
 *  2. Re-implement the `color-mix(in srgb, …)` interpolation and the WCAG
 *     ratio in plain arithmetic, extract the actual hex values and mix
 *     percentage from the stylesheet, and verify every domain hue clears
 *     4.5:1 as ink — on the card and on the tinted mode chip, in both
 *     themes. If someone retunes the mix to a failing value, this fails.
 */

import { readFileSync, readdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';

import { readRuntimeCss, runtimeCssSegments } from '../../tools/runtime-css.mjs';
import { resolveWindowTokens } from '../../tools/runtime-css.mjs';

const here = dirname(fileURLToPath(import.meta.url));
const css = resolveWindowTokens(readRuntimeCss());
/** The stylesheet with comments stripped, for "rule must not exist" checks. */
const bare = css.replace(/\/\*[\s\S]*?\*\//g, '');

/**
 * Every rule in a stylesheet as `{selector, body}`, at-rules unwrapped.
 *
 * A census needs the rules, not a substring match: "does the sheet contain
 * this text" cannot tell a declaration from a comment, or say which selector
 * carries it. Shared by the FOREVER animation census and the tile contract's
 * anchoring ratchet.
 */
function rulesOf(text) {
  const rules = [];
  const stack = [];
  let start = 0;
  for (let i = 0; i < text.length; i += 1) {
    const ch = text[i];
    if (ch === '{') {
      const selector = text.slice(start, i).trim();
      stack.push({ selector, open: i + 1, container: selector.startsWith('@') });
      start = i + 1;
    } else if (ch === '}') {
      const top = stack.pop();
      if (top && !top.container) {
        rules.push({ selector: top.selector, body: text.slice(top.open, i) });
      }
      start = i + 1;
    } else if (ch === ';') {
      start = i + 1;
    }
  }
  return rules;
}

/** The declaration block for a selector, comments stripped. */
function block(selector) {
  const start = css.indexOf(selector);
  expect(start, `selector not found: ${selector}`).toBeGreaterThan(-1);
  const open = css.indexOf('{', start);
  const close = css.indexOf('}', open);
  return css.slice(open + 1, close).replace(/\/\*[\s\S]*?\*\//g, '');
}

// --- color-mix(in srgb) and WCAG contrast, re-implemented -------------------

function hex(colour) {
  const value = colour.replace('#', '');
  return [0, 2, 4].map((i) => parseInt(value.slice(i, i + 2), 16));
}

/** color-mix(in srgb, a P%, b) — linear interpolation of gamma-encoded sRGB. */
function mix(a, b, percent) {
  const p = percent / 100;
  return a.map((chan, i) => chan * p + b[i] * (1 - p));
}

function luminance([r, g, b]) {
  const lin = (chan) => {
    const c = chan / 255;
    return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
}

function ratio(fg, bg) {
  const [hi, lo] = [luminance(fg), luminance(bg)].sort((a, b) => b - a);
  return (hi + 0.05) / (lo + 0.05);
}

// The theme tokens the mixes resolve against — the v2 artifact palette
// (tokens.palette.light/dark: --ink and --card), pinned per theme.
const LIGHT = { text: hex('#11161c'), card: hex('#fbfcfd') };
const DARK = { text: hex('#eaeef4'), card: hex('#131920') };
// The Bloom face (2026-08-19): plum paper, one rose signal. Every contrast pin
// below that runs per theme runs for it too — a face is a third set of
// answers to the same questions, not an exemption from them.
const BLOOM = { text: hex('#f2ecf3'), card: hex('#19101b') };

/** The declaration block that *contains* a marker declaration. */
function blockContaining(marker) {
  const at = css.indexOf(marker);
  expect(at, `marker not found: ${marker}`).toBeGreaterThan(-1);
  const open = css.lastIndexOf('{', at);
  const close = css.indexOf('}', at);
  return css.slice(open + 1, close).replace(/\/\*[\s\S]*?\*\//g, '');
}

/** All `--name: value` custom properties in a block, as a map. */
function varsOf(text) {
  return Object.fromEntries(
    [...text.matchAll(/(--[\w-]+):\s*([^;]+);/g)].map((m) => [m[1], m[2].trim()]),
  );
}

// The two theme token sets. The light set is the :root palette block (found
// by its own artifact value so a reshuffle cannot silently point this at the
// wrong block); the dark set is the [data-theme='dark'] override.
const LIGHT_TOKENS = varsOf(blockContaining('--hue-light: #b97706'));
const DARK_TOKENS = varsOf(blockContaining('--hue-light: #f5a524'));
const BLOOM_TOKENS = varsOf(blockContaining('--hue-light: #f5b844'));
LIGHT.tokens = LIGHT_TOKENS;
DARK.tokens = DARK_TOKENS;
BLOOM.tokens = BLOOM_TOKENS;

/** A theme token resolved to a hex — via a var() fallback where present. */
function tokenHex(name, tokens) {
  const value = tokens[name] ?? LIGHT_TOKENS[name];
  expect(value, `token undefined: ${name}`).toBeTruthy();
  const literal = value.match(/#[0-9a-fA-F]{6}/);
  expect(literal, `token has no hex to check: ${name}: ${value}`).not.toBeNull();
  return literal[0];
}

/** Every var()-mapped --tile-hue in the domain map, resolved per theme. */
const TILE_HUE_VARS = [
  ...new Set([...css.matchAll(/--tile-hue:\s*var\((--[\w-]+)\)/g)].map((m) => m[1])),
];

/** The domain map must never regress to shared single-theme hex literals. */
const TILE_HUE_LITERALS = [...bare.matchAll(/--tile-hue:\s*#[0-9a-fA-F]+/g)];

/** The ink recipe's own percentage, read from the stylesheet. */
const INK_PERCENT = Number(
  css.match(/--tile-hue-ink:[^;]*?(\d+)%, var\(--hd-text\)\)/)?.[1],
);

describe('the themed domain hues (v2)', () => {
  it('declares the six artifact hues, per theme, in every theme block', () => {
    // tokens.palette: the light theme must carry the light set and the dark
    // theme the dark set — the audited blocker was one shared set (the dark
    // values) leaking into the light theme.
    const SPEC = {
      light: { '--hue-light': '#b97706', '--hue-cover': '#6d5ce0', '--hue-presence': '#14907a',
        '--hue-camera': '#b4402c', '--hue-climate': '#d95f2b', '--hue-media': '#2f6feb' },
      dark: { '--hue-light': '#f5a524', '--hue-cover': '#8f7ff5', '--hue-presence': '#22c8a0',
        '--hue-camera': '#e0574b', '--hue-climate': '#ff7a45', '--hue-media': '#5b8def' },
    };
    for (const [name, value] of Object.entries(SPEC.light)) expect(LIGHT_TOKENS[name]).toBe(value);
    for (const [name, value] of Object.entries(SPEC.dark)) expect(DARK_TOKENS[name]).toBe(value);
    // The pre-JS media block and the attribute block must agree.
    const preJs = varsOf(blockContaining('--hue-light: #f5a524'));
    for (const [name, value] of Object.entries(SPEC.dark)) expect(preJs[name]).toBe(value);
  });

  it('maps every tile domain through a var(), never a shared hex literal', () => {
    expect(TILE_HUE_LITERALS, 'hex literals back in the domain map').toHaveLength(0);
    expect(TILE_HUE_VARS.length).toBeGreaterThanOrEqual(8);
    for (const name of TILE_HUE_VARS) {
      // Every mapped token must resolve in every theme and face.
      tokenHex(name, LIGHT_TOKENS);
      tokenHex(name, DARK_TOKENS);
      tokenHex(name, BLOOM_TOKENS);
    }
  });

  it('the Bloom face carries its own six hues, the rose as default accent, and its face', () => {
    for (const name of ['--hue-light', '--hue-cover', '--hue-presence', '--hue-camera', '--hue-climate', '--hue-media']) {
      expect(BLOOM_TOKENS[name], name).toMatch(/^#[0-9a-f]{6}$/);
    }
    expect(BLOOM_TOKENS['--hd-accent']).toBe('var(--hd-accent-dark, #ee95d1)');
    expect(BLOOM_TOKENS['--hd-font-family']).toContain("'Geist'");
    // Its code is in its text face too: Geist Mono is not one of Bloom's two (#53).
    expect(BLOOM_TOKENS['--hd-mono']).toBe('var(--hd-font-family)');
    // The bloom is on the ground and nowhere else.
    // The bloom is also every theme's gradient-field ground (themes: data-th-surface='gradient').
    expect(block(":root:is([data-face='bloom'], [data-th-surface='gradient']) .hd-canvas")).toContain('radial-gradient');
    expect(bare.match(/data-face='bloom'\][^{]*\.hd-tile[^{]*\{[^}]*radial-gradient/)).toBeNull();
  });

  it('defines the semantic pair and the artifact accent as resting defaults', () => {
    expect(tokenHex('--hd-ok', LIGHT_TOKENS)).toBe('#2f7d5b');
    expect(tokenHex('--hd-ok', DARK_TOKENS)).toBe('#58c295');
    expect(tokenHex('--hd-alert', LIGHT_TOKENS)).toBe('#b4402c');
    expect(tokenHex('--hd-alert', DARK_TOKENS)).toBe('#e58272');
    // The accent is the artifact amber even before any house setting arrives:
    // the settings var may override, but the stylesheet fallback is the design.
    expect(LIGHT_TOKENS['--hd-accent']).toBe('var(--hd-accent-day, #c97a10)');
    expect(DARK_TOKENS['--hd-accent']).toBe('var(--hd-accent-dark, #eda63f)');
    // And the soft wash derives from the accent rather than restating a hue.
    expect(LIGHT_TOKENS['--hd-accent-soft']).toContain('var(--hd-accent)');
    expect(DARK_TOKENS['--hd-accent-soft']).toContain('var(--hd-accent)');
  });
});

describe("the lit icon circle is the artifact's pair (#152)", () => {
  /* An icon glyph is a *graphic* — WCAG SC 1.4.11, 3:1 — not text. The 4.5:1
   * ink recipe the small type needs was borrowed for it, which is how the
   * circle ended up at a 26% wash with the glyph mixed 88% toward the text
   * color instead of the artifact's 15% wash under the hue at full strength.
   *
   * The two are coupled, and that is the whole reason this could not be
   * half-fixed: pure hue on a 26% wash measures 2.66 at worst and fails. */
  const lit = blockContaining('--tile-hue) 15%, transparent');
  const washPercent = Number(lit.match(/--tile-hue\) (\d+)%, transparent\)/)?.[1]);
  const glyphPercent = Number(lit.match(/color:[^;]*--tile-hue\) (\d+)%/)?.[1]);

  it('washes the circle at the artifact 15%, not the borrowed 26%', () => {
    expect(washPercent).toBe(15);
  });

  it('leaves the glyph all but pure hue', () => {
    // One step short of the artifact's `var(--hue)`, and the reason is ours
    // rather than the artifact's — see the rule's own comment.
    expect(glyphPercent).toBeGreaterThanOrEqual(90);
  });

  it('clears 3:1 for every hue in both themes, which is the bar a graphic has', () => {
    for (const name of TILE_HUE_VARS) {
      for (const theme of [LIGHT, DARK, BLOOM]) {
        const hue = hex(tokenHex(name, theme.tokens));
        const glyph = mix(hue, theme.text, glyphPercent);
        expect(ratio(glyph, mix(hue, theme.card, washPercent)),
          `${name} glyph on its own circle`).toBeGreaterThanOrEqual(3);
      }
    }
  });

  it('would fail at the old 26% wash, which is why both knobs had to move', () => {
    // The coupling, asserted rather than described: a future tweak that raises
    // the wash back without also dropping the glyph mix is caught here.
    const worst = Math.min(...TILE_HUE_VARS.flatMap((name) =>
      [LIGHT, DARK].map((theme) => {
        const hue = hex(tokenHex(name, theme.tokens));
        return ratio(mix(hue, theme.text, glyphPercent), mix(hue, theme.card, 26));
      })));
    expect(worst).toBeLessThan(3.05);
  });
});

describe('the hue-as-ink recipe (#132)', () => {
  it('exists, and mixes toward the theme text colour', () => {
    expect(INK_PERCENT).toBeGreaterThan(0);
    expect(css).toMatch(/--tile-hue-ink:\s*color-mix\(in srgb, var\(--tile-hue[^;]*?\d+%, var\(--hd-text\)\)/);
  });

  it('clears 4.5:1 for every mapped domain hue, on the card, in both themes', () => {
    for (const name of TILE_HUE_VARS) {
      for (const theme of [LIGHT, DARK, BLOOM]) {
        const hue = tokenHex(name, theme.tokens);
        const ink = mix(hex(hue), theme.text, INK_PERCENT);
        expect(
          ratio(ink, theme.card),
          `${name} (${hue}) as ink at ${INK_PERCENT}% fails on the card`,
        ).toBeGreaterThanOrEqual(4.5);
      }
    }
  });

  it('clears 4.5:1 on the tinted mode chip (30% hue over the surface)', () => {
    // The thermostat's "Heat" chip was the worst measured case: 90% hue on a
    // 30%-hue wash sat at 2.33:1.
    for (const name of TILE_HUE_VARS) {
      for (const theme of [LIGHT, DARK, BLOOM]) {
        const hue = tokenHex(name, theme.tokens);
        const ink = mix(hex(hue), theme.text, INK_PERCENT);
        const chip = mix(hex(hue), theme.card, 30);
        expect(
          ratio(ink, chip),
          `${name} (${hue}) as ink fails on its own 30% chip`,
        ).toBeGreaterThanOrEqual(4.5);
      }
    }
  });

  it('is the ink wherever the audit measured a pale-hue failure', () => {
    // Blinds value (4.07:1), thermostat mode chip (2.33:1), calendar Today
    // title (3.28:1), group roster state — each named in #132.
    expect(block('.hd-tile.is-on .hd-tile__value')).toContain('var(--tile-hue-ink)');
    expect(block('.hd-thermostat__mode.is-current')).toContain('var(--tile-hue-ink)');
    expect(block(".hd-cal__day.is-today .hd-cal__day-title")).toContain('var(--tile-hue-ink)');
    expect(block(".hd-cal__cell.is-today .hd-cal__cell-day")).toContain('var(--tile-hue-ink)');
  });

  it('the presence teal and thermostat action inks use the same recipe', () => {
    const inkMix = (rule) =>
      rule.match(/color-mix\(in srgb, var\((--[\w-]+)\) (\d+)%, var\(--hd-text\)\)/);

    const where = block('.hd-people__person.is-home .hd-people__where');
    const teal = inkMix(where);
    expect(teal, 'presence ink is not a themed mix toward the text color').not.toBeNull();
    for (const theme of [LIGHT, DARK, BLOOM]) {
      const hue = tokenHex(teal[1], theme.tokens);
      expect(ratio(mix(hex(hue), theme.text, Number(teal[2])), theme.card))
        .toBeGreaterThanOrEqual(4.5);
    }

    for (const action of ['heating', 'cooling', 'drying', 'fan']) {
      const rule = block(`.hd-thermostat__action[data-action='${action}']`);
      const match = inkMix(rule);
      expect(match, `${action} is raw hue ink`).not.toBeNull();
      for (const theme of [LIGHT, DARK, BLOOM]) {
        const hue = tokenHex(match[1], theme.tokens);
        expect(ratio(mix(hex(hue), theme.text, Number(match[2])), theme.card))
          .toBeGreaterThanOrEqual(4.5);
      }
    }
  });
});

describe('the weather forecast low (#132)', () => {
  it('lost the opacity stacked on already-dim ink', () => {
    // 0.62 over the dim color composited to ~2.65:1; the dim ink alone is
    // the de-emphasis and measures ~5.2:1 on the card.
    expect(block('.hd-weather__period-low')).not.toContain('opacity');
    expect(ratio(hex(tokenHex('--hd-text-dim', LIGHT_TOKENS)), LIGHT.card)).toBeGreaterThanOrEqual(4.5);
    expect(ratio(hex(tokenHex('--hd-text-dim', DARK_TOKENS)), DARK.card)).toBeGreaterThanOrEqual(4.5);
  });
});

describe('words over a photograph (#100)', () => {
  // On a light theme the window's ink (--hd-win-fg) turns dark, and it put dark
  // recipe titles on a dark scrim. Words over a picture wear the theme's ink on
  // photos instead: light in every theme (backend themes/derive.py on_photo).
  // Each at the start of its line: `.hd-recipecard--waiting .hd-recipecard__body {` comes first.
  const OVER_PHOTOS = [
    '.hd-recipecard__body {', '.hd-recipecard__meta {', '.hd-recipe__hero {', '.hd-recipe__back {',
    '.hd-recipe__meta {', '.hd-meals__hero {', '.hd-meals__hero .hd-meals__eyebrow {', '.hd-meals__herometa {',
    '.hd-win__camcell {', '.hd-ph__cam {', '.hd-musicstart__art {', '.hd-camera__badge {',
  ].map((sel) => `\n${sel}`);

  it('set them in the ink on photos, not the window ink', () => {
    for (const sel of OVER_PHOTOS) expect(block(sel), sel).toMatch(/(^|[^-])color: var\(--hd-ink-on-photo(-dim)?\)/);
  });

  it('keep the scrim at .72 or more where the words are, which carries the quiet ink at AA over white', () => {
    // The card fades only in its top padding (30px; the stop is 26px down).
    expect(block('\n.hd-recipecard__body {')).toContain('padding: calc(30px * var(--hd-scale))');
    expect(block('\n.hd-recipecard__body {')).toContain('rgba(6, 9, 13, 0.72) calc(100% - 26px * var(--hd-scale))');
    // The heads carry a scrim on the block of words itself, as tall as they
    // are and fading in the 24px above them, not a share of a head whose
    // height varies (a two-line title in a short head sat on .41).
    for (const sel of ['\n.hd-recipe__titles::before {', '\n.hd-meals__herotext::before {']) {
      const rule = block(sel);
      expect(rule, sel).toContain('inset: calc(-24px * var(--hd-scale))');
      expect(rule, sel).toContain('rgba(6, 9, 13, 0.72) 0%,');
      expect(rule, sel).toContain('rgba(6, 9, 13, 0.72) calc(100% - 24px * var(--hd-scale))');
    }
    const ground = mix([6, 9, 13], [255, 255, 255], 72);
    const vars = {};
    for (const m of css.matchAll(/(--hd-ink-on-photo(?:-dim)?): ([^;]+);/g)) vars[m[1]] ??= m[2];
    expect(vars['--hd-ink-on-photo']).toBe('#ffffff');
    const dim = Number(/rgba\(255, 255, 255, ([\d.]+)\)/.exec(vars['--hd-ink-on-photo-dim'])[1]);
    expect(ratio(hex('#ffffff'), ground)).toBeGreaterThanOrEqual(7);
    expect(ratio(mix([255, 255, 255], ground, dim * 100), ground)).toBeGreaterThanOrEqual(4.5);
  });
});

describe('the camera name scrim (#133)', () => {
  it('holds a dense zone through the label band, and that zone carries AA over white', () => {
    const header = block('.hd-tile--camera .hd-tile__header');
    const hold = header.match(/rgba\(0, 0, 0, (0\.\d+)\) (\d+)%/);
    expect(hold).not.toBeNull();
    const alpha = Number(hold[1]);
    // The label was measured occupying 30-69% of the header span; the dense
    // stop must sit at or below it in the gradient, at ≥0.55 alpha.
    expect(Number(hold[2])).toBeGreaterThanOrEqual(69);
    expect(alpha).toBeGreaterThanOrEqual(0.55);
    // White text over an all-white frame seen through that alpha:
    const throughScrim = [255 * (1 - alpha), 255 * (1 - alpha), 255 * (1 - alpha)];
    expect(ratio([255, 255, 255], throughScrim)).toBeGreaterThanOrEqual(4.5);
  });
});

describe('the poster cross-fade (#133)', () => {
  it('fades with a class, not the [hidden] attribute the global rule kills', () => {
    expect(css).toContain('.hd-camera__still.is-faded');
    expect(block('.hd-camera__still.is-faded')).toContain('opacity: 0');
    expect(bare).not.toMatch(/\.hd-camera__still\[hidden\]/);
  });
});

describe('capped display numbers (#133/#134, v2 stat scale)', () => {
  it('the light tile grew no poster percent back — the state line owns it', () => {
    // The 40px corner number is gone for good; brightness reads "On · 70%"
    // in the value line, the artifact's own lights tile.
    expect(bare).not.toMatch(/\.hd-light__percent/);
    // The cq units the light fill relies on only resolve because the tile is
    // a *named size container* — `container-type: normal` silently breaks
    // them (see runtime.css).
    expect(css).toMatch(/\.hd-tile--light,\n\.hd-tile--sensor \{ container: hd-tile hd-tile-v1 \/ size; \}/);
  });

  it('no automatic display-size promotion for numeric states', () => {
    // The tall-tile composition may restyle a number (weight, tracking) but
    // must not re-grow it: the artifact's stat tiles keep their value at the
    // shared line size, and the 40px --hd-font-xl promotion is banned.
    const numberRule = block(".hd-tile[data-value='number'] .hd-tile__value");
    expect(numberRule).not.toMatch(/font-size/);
  });

  it('the authored prominent sensor caps at the artifact’s measured 26px scale', () => {
    const prominent = block('.hd-tile--sensor.is-prominent .hd-sensor__value');
    expect(prominent).toMatch(/min\(calc\(26px \* var\(--hd-scale\)\)/);
    // And no stat value anywhere reaches for the 40px token again.
    for (const selector of ['.hd-gauge__readout', '.hd-traffic__duration', '.hd-timer__countdown']) {
      expect(block(selector)).not.toContain('--hd-font-xl');
    }
  });

  it('the ambient clock is capped against the viewport', () => {
    // The drifting block declares no size container, so the cap is vh/vw —
    // 132px*scale uncapped could outgrow the block and drift the overflow
    // around the screen.
    expect(block('.hd-ambient__time')).toMatch(/font-size:\s*min\(.*vh.*vw\)/);
  });
});

describe('the rest screen tokens (#134)', () => {
  it('the light rest palette exists only behind the appearance opt-in', () => {
    /* User-directed (2026-07-30): the resting screen is dark by default in
     * every theme. The artifact's light tokens survive as `auto` (follow the
     * theme) and `light` (forced) — gated on the layer's data-appearance,
     * never on the theme alone. */
    /* Scoped to the *layer* rather than to `.hd-ambient`, and that widening is
     * itself the fix for a second bug: the panel has four idle modes and this
     * set was reachable from one of them, so the clock saver and the photo
     * frame hardcoded their own colors and silently ignored `idle_appearance`
     * altogether. `data-appearance` is stamped on the screensaver layer, so
     * every face inside it flips together. */
    const light = block(
      ":root[data-theme='light'] [data-appearance='auto'],\n" +
        "[data-appearance='light']",
    );
    expect(light).toContain('--scr-bg: #dde1e6');
    expect(light).toContain('--scr-ink: #11161c');
    expect(light).toContain('--scr-dim: #6a7480');
    expect(light).toContain('--scr-card: #ffffff');
    // The ungated theme-only selector must not come back: it is what made the
    // idle screen bright by default, which was overruled on sight.
    expect(css).not.toMatch(/:root\[data-theme='light'\] \.hd-ambient\s*\{/);
    expect(css).not.toMatch(/:root\[data-theme='light'\]\s*\{[^}]*--scr-bg/);
  });

  it('every idle face is on the set, not just the ambient one', () => {
    /* The audit's finding: two of the four idle modes could not comply even in
     * principle, because the tokens were scoped to the third. The clock saver
     * painted #000/#d8dee8/#8b95a5 and the photo frame's corner clock
     * #000/#f2f5f9, so a household that had chosen a light resting screen got
     * one on one face and a black one on the others. */
    expect(block('.hd-screensaver--clock')).toContain('var(--scr-bg)');
    expect(block('.hd-screensaver__clock')).toContain('var(--scr-ink)');
    expect(block('.hd-screensaver__date')).toContain('var(--scr-dim)');
    expect(block('.hd-photoframe__clock')).toContain('var(--scr-ink)');
    expect(block('.hd-photoframe__date')).toContain('var(--scr-mid)');
  });

  it('the status strip clock is capped, so a short row cannot slice it', () => {
    /* The Living Room tablet's grid row is 48 x 1.5 = 72px, the strip spends
     * 20px of it on padding, and an uncapped 44px x 1.5 clock does not fit in
     * what is left — it spilled and the strip clipped it through the middle.
     * The desk survives the same authoring only because its row is 97px. */
    expect(block('.hd-summary__clock')).toMatch(/font-size:\s*min\(/);
  });

  it('the centred column is not accidentally scoped to one hardware tier', () => {
    /* A stray `[data-tier='low']` prefix survived an edit here once, and it is
     * invisible to every other check: the CSS is valid, the declarations are
     * right, and the rule applies only on hardware nobody in this house has.
     *
     * Anchored on the selector at the start of its own line rather than on a
     * declaration inside it — a marker declaration is a value somebody will
     * retune, and then this fails for the wrong reason. */
    expect(css).toMatch(/\n\.hd-ambient__wrap \{/);
  });

  it('the ambient inks are tokens, not hard-coded dark values', () => {
    expect(block('.hd-ambient__wrap')).toContain('var(--scr-ink)');
    expect(block('.hd-ambient__date')).toContain('var(--scr-dim)');
    /* The bordered agenda card is gone with the two-column composition — the
     * artifact's resting face has no card on it — so the surface these tokens
     * have to cover is now the pills and the exception chips. */
    expect(block('.hd-ambient__person')).toContain('var(--scr-line)');
    expect(block('.hd-ambient__exline')).toContain('var(--scr-line)');
    expect(block('.hd-ambient__tapnote')).toContain('var(--scr-dim)');
  });

  it('the light alert colours clear AA on the light rest ground', () => {
    const ground = hex('#dde1e6');
    expect(ratio(hex('#8a4e10'), ground)).toBeGreaterThanOrEqual(4.5);
    expect(ratio(hex('#a03a26'), ground)).toBeGreaterThanOrEqual(4.5);
  });
});

describe('the delight pass (#113)', () => {
  /** The body of a @keyframes block, nested braces and all. */
  function keyframes(name) {
    const match = css.match(new RegExp(`@keyframes ${name}\\s*\\{([\\s\\S]*?)\\n\\}`));
    expect(match, `@keyframes not found: ${name}`).not.toBeNull();
    return match[1].replace(/\/\*[\s\S]*?\*\//g, '');
  }
  const propertiesOf = (text) => [...text.matchAll(/([a-z-]+)\s*:/g)].map((m) => m[1]);

  it('every #113 keyframe animates only what the compositor owns', () => {
    // The hard constraint of the pass: transform and opacity, nothing that
    // lays out or paints per frame on a Pi.
    for (const name of ['hd-ring-in', 'hd-chip-in', 'hd-glyph-in', 'hd-dock-out']) {
      for (const property of propertiesOf(keyframes(name))) {
        expect(['opacity', 'transform'], `${name} animates ${property}`).toContain(property);
      }
    }
  });

  it('the on-wash is its own layer, faded by opacity, absent on low', () => {
    const wash = block('.hd-tile::before');
    expect(wash).toContain('radial-gradient');
    expect(wash).toMatch(/transition:\s*opacity var\(--hd-motion-slow\)/);
    expect(block('.hd-tile.is-on::before')).toContain('opacity: 1');
    // The gradient left the is-on background — it cannot fade from there.
    expect(block('.hd-tile.is-on {')).not.toContain('radial-gradient');
    expect(block("[data-tier='high'] .hd-tile.is-on {")).not.toContain('radial-gradient');
    // Low tier: no wash layer at all, not a frozen one — its on-state is the
    // flat ground, and a multi-stop gradient is per-pixel work it cannot pay.
    expect(bare).toMatch(/\[data-tier='low'\] \.hd-tile::before \{[^}]*content: none/);
    // The layer only works because the tile is its own stacking context.
    expect(bare).toMatch(/\.hd-tile \{[^}]*isolation: isolate/);
  });

  it('the camera ring arrives once, as opacity on its own layer', () => {
    const ring = block(".hd-tile--camera[data-activity]::after");
    expect(ring).toContain('animation: hd-ring-in');
    // The shadow itself stays static — it paints once into the layer.
    expect(keyframes('hd-ring-in')).not.toContain('box-shadow');
    expect(bare).toMatch(
      /\[data-tier='low'\] \.hd-tile--camera\[data-activity\]::after,\n\[data-tier='low'\] \.hd-tile--camera\[data-activity\] \.hd-camera__activity \{ animation: none; \}/,
    );
  });

  it('the glyph swap is silenced where motion was declined', () => {
    expect(block('.hd-tile__icon[data-swap] svg')).toContain('hd-glyph-in');
    expect(bare).toMatch(/\[data-tier='low'\] \.hd-tile__icon\[data-swap\] svg \{ animation: none; \}/);
  });

  it('the progress lines move by transform, never width', () => {
    for (const selector of ['.hd-dock__bar i {', '.hd-media__progress i {']) {
      const rule = block(selector);
      expect(rule).not.toMatch(/transition:[^;]*width/);
      expect(rule).toContain('transform-origin: left');
      expect(rule).toContain('transform: scaleX(0)');
    }
    // The dock's line is one Web Animation of transform per timeline
    // (core/progress.js, 2026-11-26): a CSS transition on it as well would
    // be restarted by every write the fallback loop makes, the speed-up and
    // slow-down that commit removed. So: no transition at all.
    expect(block('.hd-dock__bar i {')).not.toMatch(/transition\s*:/);
    // The tile's strip still glides by transition, and the low tier steps.
    expect(block('.hd-media__progress i {')).toMatch(/transition:\s*transform 1s linear/);
    expect(bare).toMatch(/\[data-tier='low'\] \.hd-media__progress i \{ transition: none; \}/);
  });

  it('the dock has an exit, and the low tier keeps its cut', () => {
    expect(block('.hd-dock.is-leaving')).toContain('hd-dock-out');
    // The pre-existing low-tier rule silences every dock animation, exit
    // included; it must survive.
    expect(bare).toMatch(/\[data-tier='low'\] \.hd-dock \{ animation: none;/);
  });

  it('the camera wait shimmer sweeps on the compositor, and the low tier keeps its cut', () => {
    /* This one ran as a background-position animation — a repaint every frame,
     * for as long as a camera negotiates or is down, which in an outage is
     * hours of a Pi repainting a gradient nobody can distinguish from the
     * transform version. The #113 constraint applies to every infinite
     * animation, not only the ones that shipped with the pass. */
    for (const property of propertiesOf(keyframes('hd-camera-wait'))) {
      expect(['opacity', 'transform'], `hd-camera-wait animates ${property}`).toContain(property);
    }
    // The pseudo-element's gradient is static — sized by the box, never by a
    // background-size it would have to re-rasterise per frame.
    const shimmer = block('.hd-tile--camera.is-waiting .hd-camera__frame::before');
    expect(shimmer).not.toContain('background-size');
    // The disables survive: low tier and declined motion both keep still.
    expect(bare).toContain(
      "[data-tier='low'] .hd-tile--camera.is-waiting .hd-camera__frame::before { animation: none; }",
    );
  });

  it('the weather range bar transitions no layout property', () => {
    /* It declared `transition: bottom …, height …` — the two properties that
     * relayout the column — and could never fire it: every forecast repaint
     * builds fresh spans with their extents already set. The declaration is
     * gone rather than converted, because scaleY would squash the 3px end
     * caps, and the panel's own rule is that reported facts paint instantly. */
    const fill = block('.hd-weather__range-fill');
    expect(fill).not.toContain('transition');
  });
});

describe('the glance strip: the head stands down by rung, the pad by axis (D1)', () => {
  it('the head is hidden by the rung, never by a measurement', () => {
    /* A measured stand-down hid the head on one side of the dock edge and
     * not the other; the rung is a property of the box the packer drew and
     * is identical in both states by construction. */
    expect(bare).toMatch(
      /\.hd-tile--glance\[data-rung='strip'\] \.hd-glance__head \{[^}]*display: none/,
    );
    // `display: none`, not `[hidden]`: `[hidden]` is the widget's intent.
    expect(bare).not.toMatch(/\.hd-tile--glance\[data-rung='strip'\] \.hd-glance__head \{[^}]*hidden/);
  });

  it("the tablet's one-row strip yields its frame, and only the tablet's", () => {
    /* The one card whose resting frame is worth more than the gap between
     * its box and one chip's touch floor: 79px of floor in 68px of content
     * with the bar up and 82 with it gone. By rung, so it yields in both
     * states; by device, because the floor is the device's. Not on the
     * `strip` rung alone — that rung runs to 9em and would take
     * `kitchen/house` h_doors from 1.125em of margin to 0.625. */
    expect(bare).toMatch(
      /\.hd-canvas\[data-held='tablet'\] \.hd-tile--glance\[data-rung='strip'\] \{[^}]*padding-block: calc\(6px \* var\(--hd-scale\)\)/,
    );
    // And no unscoped `strip` rule pads the frame for every device.
    expect(bare).not.toMatch(/\n\.hd-tile--glance\[data-rung='strip'\] \{/);
  });

  it('the phone glance card pads 7 inline and 8 block, and no longer both at 7', () => {
    // One pixel per side on the block axis is what took `phone/away` off the
    // 9em cliff: 8.313em -> 8.188em, margin 0.688 -> 0.813. The inline axis
    // keeps the artifact's measured inset literally.
    const pad = blockContaining(".hd-canvas[data-held='phone'] .hd-tile--glance");
    expect(pad).toContain('padding-inline: calc(7px * var(--hd-scale))');
    expect(pad).toContain('padding-block: calc(8px * var(--hd-scale))');
    expect(pad).not.toMatch(/(^|[^-])padding:\s*calc\(7px/);
  });
});

describe('the search field is a control, so it meets the floor', () => {
  /* The one control somebody aims at repeatedly while looking at a keyboard
   * rather than at the field — and for that reason it was written as a raw
   * 56px, which is above the walls' 52 and under the desk's 74 and the
   * tablet's 79. The matrix measured it at 662x56 and 1025x56, the only V5
   * failure on `desk/media` and `livingroom/music`. */
  it('takes the scaled 56 or the panel floor, whichever is larger', () => {
    const field = block('.hd-search__field {');
    expect(field).toContain('block-size: max(calc(56px * var(--hd-scale)), var(--hd-touch-min))');
    // A floor is a floor: `clamp()`'s lower bound loses to its upper one, and
    // the server writes --hd-touch-min in absolute pixels.
    expect(field).not.toMatch(/clamp\(/);
    // And the raw, unscaled height is gone rather than sitting beside it.
    expect(field).not.toMatch(/(^|[^-])height:\s*56px/);
  });
});

describe('camera tiles respect the floor and the aspect (v2)', () => {
  // jsdom cannot compute layout, so these pin the rule structure: the
  // classifier itself is unit-tested in camera.test.js with fed dimensions.

  it('event chips stand on the touch floor, not a 36px pseudo-floor', () => {
    // Measured at ~38px on the bedroom glass — the panel's only sub-floor
    // interactives, twenty of them on the 2am tab.
    expect(block('.hd-camera__event {')).toContain('min-height: var(--hd-touch-min)');
    expect(bare).not.toMatch(/\.hd-camera__event\s*\{[^}]*36px/);
  });

  it('the event thumbnail grows with the chip instead of swimming in it', () => {
    const thumb = block('.hd-camera__event-thumb');
    expect(thumb).toContain('height: var(--hd-touch-min)');
    expect(thumb).toContain('width: calc(var(--hd-touch-min) * 4 / 3)');
  });

  it('a letterboxed tile shows the whole frame; a wide tile still fills', () => {
    // The class is stamped by camera.js when the frame's box drops below the
    // CONTAIN_BELOW_ASPECT enter threshold (with hysteresis up to
    // COVER_ABOVE_ASPECT, so a knife-edge box cannot flip modes on a
    // subpixel relayout) — a driveway camera must
    // not crop out the driveway.
    const letterboxed = block('.hd-tile--camera.is-letterbox .hd-camera__video');
    expect(letterboxed).toContain('object-fit: contain');
    // The default stays cover, and the expanded view keeps its own contain.
    expect(block('.hd-tile--camera .hd-camera__video')).toContain('object-fit: cover');
    expect(block('.hd-tile--camera.is-expanded .hd-camera__video')).toContain(
      'object-fit: contain',
    );
  });
});

describe('the glance layer survives being awake (v2)', () => {
  it('the chrome clock is display type: 40-48px reference, weight ~250, tabular', () => {
    const clock = block('.hd-summary__clock');
    // Inside a `min()` now — the reference size is still the thing being
    // pinned here; the cap beside it is the tablet fix and has its own test.
    const size = clock.match(/calc\((\d+)px \* var\(--hd-scale\)\)/);
    expect(size, 'clock is not scale-aware px type').not.toBeNull();
    expect(Number(size[1])).toBeGreaterThanOrEqual(40);
    expect(Number(size[1])).toBeLessThanOrEqual(48);
    expect(clock).toMatch(/font-weight:\s*250/);
    expect(clock).toContain('font-variant-numeric: tabular-nums');
    // Left edge, every phase: the clock (and its context span) anchor the
    // strip's start; the live cluster's auto margin keeps the chips on the
    // right edge they always had — the artifact's `.exc { margin-left: auto }`.
    expect(block('.hd-summary__live')).toContain('margin-left: auto');
  });

  it('the strip is the clockchrome card, with a date/weather context span', () => {
    // chrome.status_strip_clockchrome: the strip is a card — surface, 1px
    // line, 14px radius — with a dim context span beside the clock.
    const strip = block('.hd-summary {');
    expect(strip).toContain('background: var(--hd-surface)');
    expect(strip).toContain('border: 1px solid var(--hd-border)');
    expect(strip).toContain('border-radius: var(--hd-radius-sm)');
    const context = block('.hd-summary__context {');
    expect(context).toContain('var(--hd-text-dim)');
  });

  it('exception chips carry 3-metre type: 18-20px reference at weight ~650', () => {
    // The one layer that must interrupt from across a room rendered at the
    // board's 15px — ~2.6mm at the kitchen's PPI, arm's-length type doing the
    // 3-metre job.
    const chip = block('.hd-summary__chip {');
    const size = chip.match(/font-size:\s*calc\((\d+)px \* var\(--hd-scale\)(?: \* var\(--hd-text-scale, 1\))?\)/);
    expect(size, 'chip text is not scale-aware px type').not.toBeNull();
    expect(Number(size[1])).toBeGreaterThanOrEqual(18);
    expect(Number(size[1])).toBeLessThanOrEqual(20);
    expect(chip).toMatch(/font-weight:\s*650/);
  });

  it('a narrow strip trades the display clock for room the chips need', () => {
    // The desk's 627px strip held a 213px clock and clipped its one exception
    // chip mid-word. The em threshold is content-guarding (like the tile
    // ones); the rule must sit AFTER the base clock rule or the
    // equal-specificity cascade silently ignores it.
    const narrow = css.indexOf('@container hd-summary (max-width: 34em)');
    expect(narrow).toBeGreaterThan(css.indexOf('.hd-summary__clock {'));
    const rule = css.slice(narrow, css.indexOf('}', css.indexOf('{', css.indexOf('{', narrow) + 1)));
    // Larger text (runtime/text-size.js) multiplies it.
    expect(rule).toContain('font-size: calc(24px * var(--hd-scale) * var(--hd-text-scale, 1))');
  });

  it('the clock sits outside the live region', () => {
    // Structure, not aria: the clock and the live wrapper are siblings, so
    // the minute tick can never become a screen-reader announcement.
    expect(css).toContain('.hd-summary__live');
  });
});

describe('the resting tile anatomy is the icon-top column (v2)', () => {
  // tile_anatomy.container: flex-direction column, gap 8px — glyph above name
  // above value (hero markup ic → b → val). The icon-left row this replaces
  // put the identity in a corner and left the middle of every card empty.

  it('the base header stacks icon over labels at the artifact gap', () => {
    const header = block('\n.hd-tile__header {');
    expect(header).toContain('flex-direction: column');
    expect(header).toMatch(/gap:\s*calc\(8px \* var\(--hd-scale\)\)/);
    expect(header).toContain('align-items: flex-start');
  });

  it('the has-controls header keeps the column start-aligned', () => {
    // `align-items: center` was the row's vertical centering; in a column it
    // becomes horizontal centering and turns every lock tile into the button
    // composition.
    expect(block('.hd-tile--has-controls .hd-tile__header')).not.toContain('align-items: center');
  });

  it('the camera header stays a one-line scrim band, not a column', () => {
    // The camera tile has its own grammar (scene, scrim, ring, chip); its
    // header is an overlay across the footage and must not stack.
    const camera = block('.hd-tile--camera .hd-tile__header');
    expect(camera).toContain('flex-direction: row');
  });

  it("the instrument's hold hint is pinned to the corner and never a target", () => {
    // The D face is three gestures and no chrome; the hint is the doorway
    // *named*, not a button — a press on it must fall through to the card.
    const hint = block('.hd-tile__hint {');
    expect(hint).toContain('position: absolute');
    expect(hint).toContain('pointer-events: none');
  });

  it('an empty press-card body stands down instead of taking half the card', () => {
    // The lock renders no button row (icon-first), but its `.hd-domain`
    // wrapper still existed with `flex: 1`, so the header got half the card
    // and the bottom half was a hollow — the kitchen's House tab had four of
    // them in a row. `:empty` is what lets the header take the tall column.
    expect(block('.hd-domain:empty')).toContain('display: none');
  });

  it('a sensor body with nothing showing stands down too', () => {
    // Not `:empty` — the big value, the companion and the sparkline nodes are
    // there, all hidden — but empty, and it took half the Range card.
    expect(block('.hd-sensor:not(:has(> :not([hidden])))')).toContain('display: none');
  });

  it('a tall glance packs icon-chips from the top instead of stretching columns', () => {
    // Two answers have been tried here. Stretched flex rows made six hollow
    // columns; the press-card promotion (icon top, labels at the foot,
    // space-between) put a void INSIDE every item instead — the D grammar's
    // chip hugs what it says and the card's spare height stays under the
    // chips, not in them (the bedroom's Locks strip, photographed both ways).
    expect(block('.hd-tile--glance { container: hd-tile hd-glance-tile')).toContain('hd-glance-tile / size');
    const tall = css.match(/@container hd-glance-tile \(min-height: 12em\) \{([\s\S]*?)\n\}/);
    expect(tall).not.toBeNull();
    expect(tall[1]).toContain('align-content: flex-start');
    expect(tall[1]).not.toContain('justify-content: space-between');
    expect(tall[1]).not.toContain('flex-direction: column');
    expect(tall[1]).toMatch(/44px \* var\(--hd-scale\)/);
  });

  it('the tall promotion is still a column — the second density survives', () => {
    // Both densities are column now; the tall one keeps the bigger icon and
    // the display-size value via the container query.
    const tall = css.match(/@container hd-tile-v1 \(min-height: 10em\) \{([\s\S]*?)\n\}/);
    expect(tall).not.toBeNull();
    expect(tall[1]).toContain('flex-direction: column');
  });
});

describe('text fits whole or falls back deliberately (v2)', () => {
  it('the thermostat mode label lost its ellipsis; icon-only is the fallback', () => {
    // "Heat" and "Heat cool" both rendering "H…" is a state word you can no
    // longer tell apart. The word fits whole or the chip drops to its icon.
    expect(block('.hd-thermostat__mode-label')).not.toContain('text-overflow');
    expect(css).toContain(
      '.hd-thermostat__mode.is-icon-only .hd-thermostat__mode-label { display: none; }',
    );
  });

  it('short cards keep the two-line name unless a body control row needs the room', () => {
    // "Garage door" must never render "Gara…" over empty card space. The
    // one-line clamp survives only for the card that actually crowded: a
    // visible control row in the body, and not a press card.
    const shortCard = css.match(/@container hd-tile-v1 \(max-height: 9em\) \{([\s\S]*?)\n\}/);
    expect(shortCard).not.toBeNull();
    const inside = shortCard[1].replace(/\/\*[\s\S]*?\*\//g, '');
    // No blanket clamp on every tile name…
    expect(inside).not.toMatch(/\.hd-tile \.hd-tile__name \{[^}]*line-clamp:\s*1/);
    // …only on the body-controls card, press cards excluded.
    expect(inside).toMatch(
      /\.hd-tile--body-controls:not\(\.is-pressable\) \.hd-tile__name \{[^}]*line-clamp:\s*1/,
    );
  });
});

describe('air between antagonistic verbs (v2 touch)', () => {
  /** The base px of a `calc(Npx * var(--hd-scale))` gap declaration. */
  const gapOf = (selector) => {
    const match = block(selector).match(/gap:\s*calc\((\d+)px \* var\(--hd-scale\)\)/);
    expect(match, `${selector} has no scaled gap`).not.toBeNull();
    return Number(match[1]);
  };

  it('the group sheet\'s travel row separates opposite motor commands by 8-10px of glass', () => {
    // Open all / Stop / Close all moved behind the hold with the D face; the
    // air rule travels with them — a wet-finger miss must land on Stop, and
    // the buttons keep the touch floor.
    const gap = gapOf('.hd-detail__travel');
    expect(gap).toBeGreaterThanOrEqual(8);
    expect(gap).toBeLessThanOrEqual(10);
    expect(block('.hd-detail__travel .hd-btn')).toContain('min-height: var(--hd-touch-min)');
  });

  it('the single-cover strip carries the same air', () => {
    const gap = gapOf('.hd-cover__buttons');
    expect(gap).toBeGreaterThanOrEqual(8);
    expect(gap).toBeLessThanOrEqual(10);
  });

  it('Stop wears an alert ring, not a neutral hairline', () => {
    // interactions.blinds_quick_cluster.v2: the neutral hairline it replaces
    // vanished at wall distance. The single-cover strip keeps the original 2px
    // recipe; the group sheet's Stop carries the alert in its own ring.
    const ring = /box-shadow:\s*inset 0 0 0 calc\(2px \* var\(--hd-scale\)\) var\(--hd-alert\)/;
    expect(block('.hd-cover__buttons .hd-iconbtn--stop')).toMatch(ring);
    expect(block('.hd-btn--stop {')).toContain('var(--hd-alert)');
  });
});

describe('the display figure', () => {
  /* One rule sizes every display number on the glass, and the numbers in it
   * are tokens rather than literals. The three tests below are the three
   * ways that claim rots: the rule stops being the shape it promises, the
   * floor drifts away from the invariant it was copied from, and a widget
   * quietly grows a second cq-sized figure of its own. */

  it('is one rule: a floor, a ceiling and a container term, in that order', () => {
    expect(block('.hd-figure {')).toMatch(
      /max\(\s*var\(--hd-figure-floor\),\s*min\(var\(--hd-figure\), var\(--hd-figure-fit/,
    );
    // The fallback is the ceiling, never a cq term: a consumer with no size
    // container must not resolve against whatever ancestor happens to be one.
    expect(block('.hd-figure {')).toContain('var(--hd-figure-fit, var(--hd-figure))');
  });

  it('floors at V14’s own number, and the token cannot drift from the invariant', () => {
    // `weather-readings.css:137`'s literal `10px` is the failure this test
    // exists for: a floor copied by hand from a rule that then moved. It is
    // the token now, and so is the weather label's, and the figure's floor
    // is an alias of the same declaration rather than a second copy of 11.
    const root = blockContaining('--hd-text-floor');
    const vars = varsOf(root);
    // Larger text raises the floor with the type (V14's floor is the standard step's).
    expect(vars['--hd-text-floor']).toBe('calc(11px * var(--hd-scale) * var(--hd-text-scale))');
    expect(vars['--hd-figure-floor']).toBe('var(--hd-text-floor)');
  });

  it('every weather type ladder is wrapped in the floor (D25)', () => {
    /* The label was 10.5 x scale — under the floor on every profile in the
     * house — and the held degree mark was a hand-copied literal 10. Both
     * are `max(<ladder>, var(--hd-text-floor))` now, which is the same
     * shape `--hd-touch-min` gives a control's size ladder: a ladder
     * wrapped in its floor cannot fall under it. */
    expect(block('.hd-weather__k {'))
      .toContain('font-size: max(calc(10.5px * var(--hd-scale) * var(--hd-text-scale, 1)), var(--hd-text-floor))');
    expect(bare).toContain(
      ".hd-canvas[data-held] .hd-weather__big small { font-size: max(0.42em, var(--hd-text-floor)); }",
    );
    // And no hand-copied floor is left beside them.
    expect(bare).not.toMatch(/\.hd-weather__big small \{ font-size: max\(0\.42em, 10px\)/);
  });

  it('is the only rule that routes a container term into a font-size', () => {
    /* The contract is "one rule", so exactly one declaration in the whole
     * sheet may read the container term, and it is `.hd-figure`'s. A widget
     * that wants a different cap sets `--hd-figure-fit`; it never writes a
     * second font-size. */
    const readers = rulesOf(bare)
      .filter((rule) => /font-size:[^;}]*var\(--hd-figure-fit/.test(rule.body))
      .map((rule) => rule.selector.replace(/\s+/g, ' ').trim());
    expect(readers).toEqual(['.hd-figure']);
  });

  it('the dial\u2019s readout is sized by the contract, not by its own declaration', () => {
    const readout = block('.hd-gauge__readout');
    expect(readout).not.toContain('font-size');
    expect(readout).toContain('--hd-figure: calc(26px * var(--hd-scale))');
    expect(readout).toContain('--hd-figure-fit: 30cqh');
    // The box that 30cqh is asking. Without it the term would resolve
    // against whatever ancestor happens to be a container — the tile — and
    // the cap would be the right value asked of the wrong box.
    expect(block('\n.hd-gauge {')).toContain('container-type: size');
  });

  it('the cq ledger shrinks: every other cq-sized figure is named, with its reason', () => {
    /* A census, not a substring match. Every rule whose own `font-size`
     * carries a `cq` unit is a widget that has NOT adopted the contract yet
     * and still hand-rolls its cap. The list is hard-coded so that adopting
     * one is a deletion here, and so that a NEW cq font-size — on a widget
     * nobody meant to exempt — fails this test rather than passing unseen.
     * A later batch empties it. */
    const NOT_ADOPTED = [
      // sensor, three variants: the plain reading, the prominent stat tile
      // and the prominent tile with a sparkline under it. Never painted on
      // any board page (both fixture sensors are offline), so adopting here
      // would ship unmeasured.
      '.hd-sensor__value',
      '.hd-tile--sensor.is-prominent .hd-sensor__value',
      '.hd-tile--sensor.is-prominent.has-spark .hd-sensor__value',
      // thermostat, two: its floor would fix two of the five sub-floor texts
      // `V14 text-floor phone-home/living` names and leave three, forcing
      // that surviving reason to be reworded. It adopts in the batch that
      // can delete the whole entry.
      '.hd-thermostat__target',
      '.hd-thermostat__current',
      // clock, two: the tile's own and the night face's. No clock tile is on
      // any board page, so a change here would ship unmeasured.
      '.hd-clock__time',
      ":root[data-night='true'] .hd-clock__time",
      // weather, two: the figure and its dense variant. `--hd-figure-lost`
      // is wrong for this box — it composes a degree mark and a second
      // reading, not a number over a one-line caption.
      '.hd-weather__big',
      '.hd-weather.is-dense .hd-weather__big',
      // Two page headlines rather than tile figures: they cap against the
      // page's width, not a tile's height, and neither sits in a tile.
      '.hd-musicstart__title',
      '.hd-recipe__name',
      // Music mode's stand-in art on a phone: the letter is a share of the art
      // square it sits in (the art is the container, min(100cqw, 100cqh)),
      // art rather than a tile figure, and capped at 64px.
      ".hd-mm[data-layout='phone'] .hd-mm__art > .hd-mm__blank",
    ];
    const sized = rulesOf(bare)
      .filter((rule) => {
        const declaration = rule.body.match(/font-size:\s*([^;}]+)/);
        return declaration && /\d(?:\.\d+)?cq[hwibm]/.test(declaration[1]);
      })
      .map((rule) => rule.selector.replace(/\s+/g, ' ').trim());
    expect([...sized].sort()).toEqual([...NOT_ADOPTED].sort());
  });

  it('every adopted consumer is named, and each one declares both terms', () => {
    /* The counterpart ledger: who HAS adopted. `--hd-figure-fit` is required
     * of every consumer — `var(--hd-figure)` is the way to say "declared
     * uncapped" out loud — so a consumer that sets a ceiling and forgets the
     * fit is a consumer whose cap silently became its ceiling. */
    const ADOPTED = [
      // the group control and the fan share the instrument's ceiling …
      '.hd-tile--group, .hd-tile--fan',
      // … and a taller card raises it, by rung, for those two widgets only
      ":is(.hd-tile--group, .hd-tile--fan):is([data-rung='tall'], [data-rung='hero'])",
      // the group caps against its own slot, minus the gap and the caption
      '.hd-tile--group',
      // the fan is declared uncapped: a size container collapses its foot
      '.hd-tile--fan',
      // the dial's readout, capped at 30cqh of .hd-gauge
      '.hd-gauge__readout',
      // tonight's dinner on the Meals card: 40px at most, 5cqw of the card,
      // and never under 22px — a dish's name is read from across a kitchen
      '.hd-meals__heroname',
    ];
    const consumers = rulesOf(bare)
      .filter((rule) => /--hd-figure(?:-fit)?:/.test(rule.body))
      .map((rule) => rule.selector.replace(/\s+/g, ' ').trim())
      .filter((selector) => selector !== ':root');
    expect([...new Set(consumers)].sort()).toEqual([...ADOPTED].sort());
  });
});

describe('the instrument face (the D grammar)', () => {
  it('the track is chunky enough to read across a room and drag at arm\'s length', () => {
    const track = block('.hd-group__track {');
    expect(track).toMatch(/height: calc\(44px \* var\(--hd-scale\)\)/);
    expect(track).toContain('overflow: hidden');
    /* And it yields, down to the reading it already becomes on a one-row
     * card, and no further. With `flex: none` the figure was the only
     * shrinkable item in the column, and the figure's children are
     * `overflow: visible`, so what got crushed was painted over the track
     * instead of clipped. */
    expect(track).toContain('flex: 0 1 auto');
    expect(track).toMatch(/min-height: calc\(14px \* var\(--hd-scale\)\)/);
  });

  it('the fill shows a baseline at zero and never lags the finger', () => {
    expect(block('.hd-group__fill {')).toMatch(/min-width: calc\(4px/);
    expect(block('.hd-tile.is-adjusting .hd-group__fill')).toContain('transition: none');
  });

  it('the figure counts in tabular digits, and steps up with the card', () => {
    /* Rewritten, not extended. The property protected here — a taller card
     * earns display size — is unchanged; its SUBJECT moved from a font-size
     * declaration on `.hd-inst__big` to a `--hd-figure` token on the two
     * instrument widgets, so that a rung may choose the ceiling and never
     * the fit, and so that the step can never reach the gauge. The old
     * literal must be gone, or both would be live and the later one would
     * silently win. */
    expect(block('.hd-inst__big {')).toContain('tabular-nums');
    expect(bare).not.toContain(".hd-tile:is([data-rung='tall'],[data-rung='hero']) .hd-inst__big");
    expect(block('.hd-inst__big {')).not.toContain('font-size');
    expect(bare).toMatch(
      /:is\(\.hd-tile--group, \.hd-tile--fan\):is\(\[data-rung='tall'\], \[data-rung='hero'\]\) \{\s*--hd-figure: calc\(84px \* var\(--hd-scale\)\);/,
    );
    expect(bare).toMatch(/\.hd-tile--group,\s*\.hd-tile--fan \{ --hd-figure: calc\(52px \* var\(--hd-scale\)\); \}/);
  });

  it('the figure box floors, clips, and yields the track before itself', () => {
    const slot = block('.hd-group__figure {');
    // A size container contributes no intrinsic height, so the basis has to
    // be zero-with-grow or the slot collapses and the widget renders blank.
    expect(slot).toContain('container-type: size');
    expect(slot).toContain('flex: 1 1 0');
    // Clipped, so a caption that one day wraps is CUT — which V1 can see,
    // this box being its first clipping ancestor — instead of painted over
    // the drag track, which nothing could see.
    expect(slot).toContain('overflow: clip');
    for (const term of ['--hd-figure-floor', '--hd-figure-want', '14px * var(--hd-scale)']) {
      expect(slot, `the slot's min-height owes ${term}`).toContain(term);
    }
    // A body in deficit must overflow DOWNWARD, where `scrollHeight -
    // clientHeight` can see it; flex-end lays it out above the box instead.
    expect(block('\n.hd-group {')).not.toContain('justify-content');
    /* The fan is declared uncapped and gets NO size container: rendered, the
     * container collapses .hd-fan__figure to height 0 and the number drops
     * to the 11px floor with 36px of content outside a zero-height box — a
     * silent total failure that V14 passes, because 11px IS the floor. */
    expect(bare).toContain('.hd-tile--fan { --hd-figure-fit: var(--hd-figure); }');
    expect(block('.hd-fan__figure {')).not.toContain('container-type');
  });

  it('the strip rung declares the face the ladder used to discover', () => {
    /* A composition a widget can declare at a rung must never be a measured
     * shed step: a measurement moves with the band, and the bedroom's Blinds
     * card stood on `minimal` with the bar up and `tight` with it gone. */
    expect(bare).toContain(".hd-tile--group[data-rung='strip'] .hd-group__figure");
    expect(block(".hd-tile--group[data-rung='strip'] .hd-tile__header"))
      .toContain('flex-direction: row');
    expect(bare).toMatch(
      /\.hd-tile--group\[data-rung='strip'\] \{[^}]*--hd-tile-icon: var\(--hd-touch-min\)/,
    );
    expect(bare).toContain(".hd-tile--fan[data-rung='strip'] .hd-fan__figure");
  });

  it('the hold hint stands down on a one-row card, and stays a chip everywhere else', () => {
    // Both of the whole matrix's V4 failures were this chip drawn across the
    // tile's own name: 99×4px on b_blinds, 50×3px on b_fan.
    const stand = bare.match(
      /\.hd-tile--group\[data-rung='strip'\] \.hd-tile__hint,[\s\S]*?\}/,
    )[0];
    expect(stand).toContain(".hd-tile--fan[data-rung='strip'] .hd-tile__hint");
    expect(stand).toContain(".hd-tile--thermostat[data-rung='strip'] .hd-tile__hint");
    expect(stand).toContain('display: none');
    // The chip itself is untouched: still the quiet doorway, still inert.
    const hint = block('.hd-tile__hint {');
    expect(hint).toContain('pointer-events: none');
    expect(hint).toContain('border-radius: var(--hd-radius-chip)');
    expect(hint).toContain('var(--hd-text-dim)');
  });

  it('the per-member furniture is gone from the face — it lives behind the hold', () => {
    // Owner: "I don't need to see the status of every blind — too busy."
    expect(bare).not.toContain('.hd-group__rosterrow');
    expect(bare).not.toContain('.hd-group__members');
    expect(bare).not.toContain('.hd-group__quick');
  });
});

describe('the overflow guard', () => {
  // The invariant: nothing a widget renders may paint below the card it was
  // placed in. Twenty tiles across three panels were breaking it. Three things
  // hold it up and all three are load-bearing — the shed pass in
  // src/core/fit.js chooses what to give up, and these two stop whatever it
  // misses from becoming a sliced row on a wall.

  it('a card clips its own contents', () => {
    // The seatbelt. Without it a widget that outgrows its card paints over the
    // board — over its neighbors, over the dock, over the tab bar.
    expect(blockContaining('isolation: isolate')).toContain('overflow: hidden');
  });

  it("a card's own children may shrink rather than push past its edge", () => {
    // The flex default is `min-height: auto`, which makes a card as tall as its
    // tallest content and moves the overflow one level up instead of resolving
    // it. Every region inside a tile was restating this one widget at a time;
    // stating it once is what makes a widget written tomorrow safe by default.
    expect(block('.hd-tile > *')).toContain('min-height: 0');
  });

  it('what the fit pass sheds is hidden, and cannot be un-hidden by a widget rule', () => {
    // A guard, not a style: it has to beat every `display:` a widget sets on
    // the same node, including the ones declared later in this file and the
    // ones inside container queries.
    const shed = block('.hd-shed');
    expect(shed).toContain('display: none');
    expect(shed).toContain('!important');
  });

  it('the tile name and value hold the artifact\'s step at every card size', () => {
    /* Measured on the prototype itself: cards from 206px to 705px wide, on
     * three devices, every one of them 13.5px name and 12.5px value. It does
     * not scale with the card at all.
     *
     * Ours was `clamp(13.5px, 8.5cqw, 26px)` on the argument that the design
     * is the proportion rather than the pixel. 8.5cqw passes the cap at a
     * 306px card, so every card on both walls and most of the desk rendered at
     * roughly double the artifact — which is a large part of why the boards
     * read as a scaled-up version of the design. It survived because it was a
     * deliberate, documented departure, and nothing here pinned it.
     */
    // `blockContaining`, not `block`: `.hd-tile__value {` first appears in
    // `.hd-tile.is-unavailable .hd-tile__value` several hundred lines earlier,
    // and a first-occurrence match would have asserted against the italic rule.
    expect(block('.hd-tile__name {')).toContain('font-size: var(--hd-font-name);');
    // Measured off the prototype: name 1.25 and no tracking, value 1.3 —
    // against the body's inherited 1.55, which made every name 24% taller
    // than the design's with its letters pulled together.
    expect(block('.hd-tile__name {')).toContain('line-height: 1.25;');
    expect(block('.hd-tile__name {')).not.toContain('letter-spacing');
    expect(blockContaining('/* 12.5px, at every card size')).toContain('line-height: 1.3;');
    expect(blockContaining('/* 12.5px, at every card size'))
      .toContain('font-size: var(--hd-font-sm);');
    for (const rule of ['.hd-tile__name {', '.hd-tile__value {']) {
      expect(block(rule)).not.toMatch(/\d+cqw/);
    }
  });

  it('the icon circle is the artifact\'s 44px, which is also the touch floor', () => {
    expect(block('.hd-tile {')).toContain('--hd-tile-icon:');
    expect(block('.hd-tile__icon {')).toContain('width: var(--hd-tile-icon)');
    // 44 x scale is exactly `--hd-touch-min`, so the recorded deviation that
    // raised this floor to 54 for the group tile's tappable circle still
    // holds — and the group tile keeps the artifact's larger 54.
    expect(bare).toContain('--hd-tile-icon: calc(44px * var(--hd-scale))');
    expect(block('.hd-tile--group {')).toContain('--hd-tile-icon: calc(54px * var(--hd-scale))');
  });

  it('the forecast is five columns across, and turns sideways only when it must', () => {
    // The artifact's `.wxstrip`: a row of day columns, each with the range bar
    // running *up* it. This was a column of rows for a while — defensible on
    // its own terms, and not the thing that was signed off.
    const strip = block('.hd-weather__forecast {');
    expect(strip).toContain('display: flex');
    expect(strip).not.toContain('flex-direction: column');
    // `flex: none`, so the strip takes what it needs and the reading takes the
    // rest. The other way round is a forecast whose numbers fall out of the
    // bottom of a short card.
    expect(strip).toContain('flex: none');

    // A day is its natural height or it is not on the card. Compressed past
    // its own line height is the crop it was avoiding — and the strip reports
    // no overflow at all, because every column is clipping itself.
    expect(block('.hd-weather__period {')).toContain('flex: 1 1 0');

    // The narrow fallback exists, and it is a container query rather than a
    // config flag: whether five columns fit is a fact about the box that was
    // drawn, not something a board author should have to restate.
    expect(css).toContain('@container hd-weather-tile (max-width: 15em)');
    expect(css).toContain('.hd-tile--weather { container: hd-tile hd-weather-tile / size; }');
  });

  it('an unloadable forecast leaves a shorter card, not a hole', () => {
    // The strip is `flex: none`, so an empty one collapses and the now-block —
    // bottom-aligned so its two figures share a baseline just above the days —
    // sinks to the card's bottom edge with everything above it empty.
    expect(bare).toContain('.hd-weather__forecast:empty { display: none; }');
    expect(bare).toContain('.hd-weather__forecast:empty) .hd-weather__current');
  });

  it('the weather card sheds something that is actually on it', () => {
    // `is-dense` is the fit pass's first move — the one it tries before
    // dropping a day. It spent a while pointing at `__temp`, `__condition`,
    // `__hero` and `__glyph`, none of which the card has emitted since it
    // became two labeled columns, so the cheapest rung on the ladder changed
    // the card's height by exactly zero and the pass went straight to
    // shedding Thursday.
    const dense = css.slice(css.indexOf('.hd-weather.is-dense'));
    for (const gone of ['__temp', '__condition', '__hero', '__reading']) {
      expect(css).not.toContain(`.hd-weather${gone}`);
    }
    expect(dense).toContain('.hd-weather.is-dense .hd-weather__big');
    expect(dense).toContain('.hd-weather.is-dense .hd-weather__sub');
  });

  it('a scene chip yields its touch floor to the band it was drawn in', () => {
    // The one place where two guarantees genuinely cannot both hold: a 52px
    // capsule does not fit a 39px row. The visible one wins, because a capsule
    // with its rounded ends sliced flat reads as a rendering fault.
    expect(block('.hd-scene__name')).toBeTruthy();
    expect(css).toContain('min-height: min(var(--hd-touch-min), 100%)');
  });
});

describe('the thermostat primary controls (v2 touch)', () => {
  it('grow toward the artifact’s 78px on wide tiles, floored at the touch minimum', () => {
    // Inside the wide-tile container query: scale-aware 78px, clamped so the
    // floor is --hd-touch-min and the cap is a fraction of the container.
    expect(css).toMatch(
      /\.hd-thermostat > \.hd-iconbtn \{[^}]*width:\s*clamp\(var\(--hd-touch-min\), calc\(78px \* var\(--hd-scale\)\)/,
    );
    expect(css).toMatch(
      /\.hd-thermostat > \.hd-iconbtn \{[^}]*height:\s*clamp\(var\(--hd-touch-min\), calc\(78px \* var\(--hd-scale\)\)/,
    );
  });
});

describe('container thresholds: content-guarding stays em, composition is a rung', () => {
  it('no instrument composes on a pixel container query', () => {
    // Retired deliberately in batch 3; the reason is answered in the commit
    // and in widgets/group.css. The container name itself is gone.
    expect(bare).not.toContain('hd-inst-tile');
    expect(bare).not.toContain('@container hd-thermostat (max-height');
    expect(bare).toContain(".hd-tile[data-rung='strip'] .hd-group__track");
    expect(bare).toContain(".hd-tile--thermostat:is([data-rung='strip'],[data-rung='card'])");
    // The aside keeps its own container: it asks about a sub-box, and giving
    // the partition a word for that would make rungOf answer about something
    // other than the tile root (widgets/base.js:285-292).
    expect(bare).toContain('@container hd-thermostat-aside (min-width: 240px)');
  });

  it('the content-guarding tile thresholds stay em, deliberately', () => {
    // The opposite call, on purpose: these compare a box against its own
    // contents (icon, name, value), which grow with the tile font — em is the
    // scale-aware unit *there*. Pinned so a blanket em-to-px sweep cannot
    // silently flatten them.
    expect(css).toContain('@container hd-tile-v1 (min-height: 10em)');
    expect(css).toContain('@container hd-tile-v1 (max-height: 9em)');
  });
});

describe('honest edge states (v2)', () => {
  it('an unavailable icon wears the night screen desaturation', () => {
    // The drained glyph is what says "offline" before any text resolves —
    // the same treatment the night screen applies to every tile.
    expect(block('.hd-tile.is-unavailable .hd-tile__icon')).toMatch(/filter:\s*saturate\(/);
  });

  it('the unavailable value line stays dim ink', () => {
    // "offline" is written into .hd-tile__value, whose base rule carries the
    // dim color; the unavailable state must not promote it.
    expect(block('\n.hd-tile__value {')).toContain('var(--hd-text-dim)');
    expect(block('.hd-tile.is-unavailable .hd-tile__value')).not.toContain('--hd-text)');
  });
});

describe('no drop shadows (v2 tokens.shadows)', () => {
  it('every box-shadow is an inset, a hard ring, or none', () => {
    // "no drop shadows anywhere — depth is done with borders, washes and
    // inset rings." A hard ring is `0 0 0 <spread>` with no blur.
    // A theme whose chrome is 'raised' or 'paper' (ADMIN-UX-PLAN §16.4) is a
    // card with depth by definition: its rules, and only those, may cast one.
    const flat = bare.replace(/[^{}]*\[data-th-chrome='(?:raised|paper)'\][^{}]*\{[^}]*\}/g, '');
    const decls = [...flat.matchAll(/box-shadow:\s*([^;]+);/g)].map((m) => m[1].trim());
    expect(decls.length).toBeGreaterThan(5);
    for (const decl of decls) {
      if (decl.startsWith('none')) continue;
      const layers = [];
      let depth = 0;
      let current = '';
      for (const ch of decl) {
        if (ch === '(') depth += 1;
        if (ch === ')') depth -= 1;
        if (ch === ',' && depth === 0) {
          layers.push(current.trim());
          current = '';
        } else current += ch;
      }
      layers.push(current.trim());
      for (const layer of layers) {
        expect(
          layer.startsWith('inset') || /^0 0 0 /.test(layer),
          `drop shadow survives: ${layer}`,
        ).toBe(true);
      }
    }
  });
});

describe('the camera card in the hand takes the frame every other card has (D24)', () => {
  it('pads the block axis on a phone, and only on a phone', () => {
    /* The only zero-padding tile in the system, and 0.19em from a cliff:
     * `phone-home/house` h_cam and `phone-home/kitchen` k_cam measured
     * 9.188em in BOTH dock states, just over the 9em boundary. Twelve pixels
     * per side puts them at 7.688em with 1.31 of margin, and it is also the
     * design answer — a picture framed like every other card in the scroll. */
    expect(block('.hd-tile--camera {')).toContain('padding: 0');
    expect(bare).toContain(
      ".hd-canvas[data-held='phone'] .hd-tile--camera { padding-block: calc(12px * var(--hd-scale)); }",
    );
    // The walls must render byte-identically: the scope is the device.
    expect(bare).not.toMatch(/\.hd-tile--camera\[data-rung[^}]*padding/);
  });
});

describe('the motion tokens are the artifact’s (v2)', () => {
  it('one gentle curve, 140ms fast, and the .97 tile press', () => {
    expect(bare).toContain('--hd-ease: cubic-bezier(0.2, 0.7, 0.3, 1)');
    expect(bare).toContain('--hd-motion-fast: 140ms');
    expect(bare).toContain('--hd-motion-slow: 420ms');
    expect(block('.hd-tile:active,\n.hd-tile.is-pressed')).toContain('scale(0.97)');
    // The glyph bloom runs the artifact's 260ms from scale(.8).
    expect(block('.hd-tile__icon[data-swap] svg')).toContain('260ms');
    expect(bare).toMatch(/@keyframes hd-glyph-in \{\n\s*from \{ opacity: 0; transform: scale\(0\.8\); \}/);
  });
});

describe('chrome speaks the accent and the semantic tones (v2)', () => {
  it('the dock play button is the transport’s quiet fill, and the slab stays dead', () => {
    /* This used to assert the OLD `.hd-dock__play { background: var(--hd-accent) }`
     * slab block — a rule the transport's two-class selectors outranked in
     * every daytime paint, so the check was green while examining a rule that
     * never won. Worse, the slab was the anchor the night sheet overrode at
     * (0,3,0): at 2am the play button alone reverted to darkened accent while
     * its four siblings stayed gray. Both the slab and its night override are
     * retired; what must hold now is the selector that actually wins. */
    expect(bare).toMatch(
      /\.hd-dock__transport \.hd-dock__play \{[^}]*background: color-mix\(in srgb, var\(--hd-text\) 8%, transparent\)/,
    );
    // The slab must not return, by day…
    expect(bare).not.toMatch(/\.hd-dock__play \{[^}]*background: var\(--hd-accent\)/);
    // …or by night: no night-scoped rule may single the play button out of
    // the transport again.
    expect(bare).not.toMatch(/data-night[^{}]*\.hd-dock__play/);
    // The accent's remaining seat on the bar is the progress line — a
    // measure, not a light — and the magenta #d158d1 stays gone with it.
    expect(block('.hd-dock__bar i {')).toContain('background: var(--hd-accent)');
    expect(bare).not.toContain('#d158d1');
  });

  it('the selected tab is the accent-filled pill, computable in both themes (#79)', () => {
    // chrome.tabs_room_switcher.selected: "selected pill filled accent with
    // near-black #16110a text". The invisible-tab bug class (#79) was a
    // current tab whose fill matched its idle neighbors; the pin is that the
    // fill token RESOLVES in both themes and lands visibly apart from the
    // idle surface, with AA ink on top.
    const tab = block('.hd-tabs__tab.is-current');
    expect(tab).toContain('background: var(--hd-accent)');
    expect(tab).toContain('border-color: var(--hd-accent)');
    expect(tab).toContain('color: var(--hd-accent-ink)');
    // The false justification must stay dead: the approved artifact contains
    // no .tabs2 room switcher, only the accent-filled .roomswitch.
    expect(tab).not.toContain('.tabs2');
    for (const theme of [LIGHT, DARK, BLOOM]) {
      const accent = hex(tokenHex('--hd-accent', theme.tokens));
      const ink = hex(tokenHex('--hd-accent-ink', theme.tokens));
      // AA on the fill…
      expect(ratio(ink, accent)).toBeGreaterThanOrEqual(4.5);
      // …and the fill itself is unmistakably not the idle pill's surface.
      const surface = hex(tokenHex('--hd-surface', theme.tokens));
      expect(
        ratio(accent, surface),
        'the current tab fill is indistinguishable from an idle tab',
      ).toBeGreaterThanOrEqual(1.5);
    }
    // Tier low deletes shadows, so the distinction must never live in one:
    // the fill survives every tier by construction, but the idle override
    // must not creep to the current tab.
    expect(bare).not.toMatch(/\[data-tier='low'\] \.hd-tabs__tab\.is-current \{[^}]*background/);
  });

  it('the exception chip is the alert voice, not the accent’s amber', () => {
    const chip = block('.hd-summary__chip--alert {');
    expect(chip).toContain('var(--hd-alert)');
    expect(chip).not.toContain('--hd-accent');
    // The chip ink (92% alert toward the text — the raw token misses the
    // floor by 0.01 on its own light wash) clears AA on the 14% wash.
    const percent = Number(chip.match(/var\(--hd-alert\) (\d+)%, var\(--hd-text\)/)[1]);
    for (const theme of [LIGHT, DARK, BLOOM]) {
      const alert = hex(tokenHex('--hd-alert', theme.tokens));
      const ink = mix(alert, theme.text, percent);
      expect(ratio(ink, mix(alert, theme.card, 14))).toBeGreaterThanOrEqual(4.5);
    }
  });

  it('pressed room chips answer in the ok green with AA ink', () => {
    const chip = block(".hd-roomchip[aria-pressed='true']");
    expect(chip).toContain('border-color: var(--hd-ok)');
    expect(chip).toMatch(/color:\s*color-mix\(in srgb, var\(--hd-ok\) (\d+)%, var\(--hd-text\)\)/);
    const percent = Number(chip.match(/var\(--hd-ok\) (\d+)%, var\(--hd-text\)/)[1]);
    for (const theme of [LIGHT, DARK, BLOOM]) {
      const ok = hex(tokenHex('--hd-ok', theme.tokens));
      // The wash is 10% ok over surface-2, exactly as the rule composes it.
      const wash = mix(ok, hex(tokenHex('--hd-surface-2', theme.tokens)), 10);
      expect(ratio(mix(ok, theme.text, percent), wash)).toBeGreaterThanOrEqual(4.5);
    }
  });
});

describe('the evening phase wears its treatment (v2 boards.phase_system)', () => {
  // theme.js stamps data-phase='evening'; before this block nothing consumed
  // it and evening was indistinguishable from generic dark. The artifact:
  // paper mixed 88% toward #d95f2b, content saturate(.85) brightness(.92).

  it('warms the ground with the artifact’s ember mix', () => {
    const evening = block(":root[data-phase='evening'] {");
    expect(evening).toMatch(/--hd-bg:\s*color-mix\(in srgb, #0b0e13 88%, #d95f2b\)/);
  });

  it('dims and desaturates the tiles, cameras excepted', () => {
    expect(block(":root[data-phase='evening'] .hd-tile {"))
      .toMatch(/filter:\s*saturate\(0\.85\) brightness\(0\.92\)/);
    // The driveway stays the driveway — and the expanded camera must never
    // sit inside a filtered ancestor (filter creates a containing block for
    // position:fixed).
    expect(block(":root[data-phase='evening'] .hd-tile--camera"))
      .toContain('filter: none');
  });

  it('is scoped on the phase alone, never gated behind the theme attribute', () => {
    // The night block's own lesson: a panel pinned to the light theme must
    // still reach its phase treatment when the phase flips.
    expect(bare).not.toMatch(/\[data-theme='dark'\]\[data-phase='evening'\]/);
    expect(bare).not.toMatch(/\[data-phase='evening'\]\[data-theme/);
  });
});

describe('touch targets and state hues (#132/#135)', () => {
  it('a labels block that is itself the button clears the touch minimum', () => {
    expect(block(".hd-tile__labels[role='button']")).toContain('min-height: var(--hd-touch-min)');
  });

  it('the alarm domain has a hue, and triggered escalates', () => {
    expect(css).toMatch(/\.hd-tile\[data-domain='alarm_control_panel'\][\s\S]{0,200}--tile-hue/);
    expect(css).toContain(".hd-tile[data-domain='alarm_control_panel'][data-state='triggered']");
  });
});

describe('lock hue semantics: unlocked shouts, locked rests (v2)', () => {
  // tile_anatomy.glyph_bloom: the artifact's lock "swaps --hue to
  // var(--alert) when unlocked" — locked rests calm, the UNSECURED state is
  // the one that wears the alert voice. The earlier mapping was inverted
  // (red secured, green open) and this pins the correction in both themes:
  // the tokens are the per-theme --hd-ok/--hd-alert pair, whose values are
  // themselves pinned per theme above.
  const lockRest = /\.hd-tile\[data-domain='lock'\],\s*\.hd-detail\[data-domain='lock'\]\s*\{\s*--tile-hue:\s*var\(--hd-ok\)/;
  const lockOpen = /\[data-domain='lock'\]\[data-state='unlocked'\][\s\S]{0,200}?--tile-hue:\s*var\(--hd-alert\)/;

  it('a locked lock rests in the ok voice', () => {
    expect(css).toMatch(lockRest);
  });

  it('unlocked, unlocking, open and jammed all wear the alert voice', () => {
    expect(css).toMatch(lockOpen);
    for (const state of ['unlocked', 'unlocking', 'open', 'jammed']) {
      expect(css).toContain(`.hd-tile[data-domain='lock'][data-state='${state}']`);
    }
  });

  it('the alarm follows: armed rests ok, disarmed and triggered alert', () => {
    expect(css).toMatch(
      /\[data-domain='alarm_control_panel'\]\s*\{\s*--tile-hue:\s*var\(--hd-ok\)/,
    );
    expect(css).toMatch(
      /\[data-domain='alarm_control_panel'\]\[data-state='disarmed'\]\s*\{\s*--tile-hue:\s*var\(--hd-alert\)/,
    );
    expect(css).toMatch(
      /\[data-domain='alarm_control_panel'\]\[data-state='triggered'\]\s*\{\s*--tile-hue:\s*var\(--hd-alert\)/,
    );
  });

  it('resolves in both themes: the ok/alert pair is defined per theme', () => {
    // Both themes must be able to speak both voices, or a theme flip would
    // silently mute the semantics this suite pins.
    expect(tokenHex('--hd-ok', LIGHT.tokens)).toBe('#2f7d5b');
    expect(tokenHex('--hd-ok', DARK.tokens)).toBe('#58c295');
    expect(tokenHex('--hd-alert', LIGHT.tokens)).toBe('#b4402c');
    expect(tokenHex('--hd-alert', DARK.tokens)).toBe('#e58272');
  });
});

describe('the expanded camera owns the viewport (v2 containment chain)', () => {
  // A finished `fill: both` entrance keeps its element's computed transform
  // at an identity matrix, and ANY transformed ancestor is the containing
  // block for a `position: fixed` descendant — the audited blocker: the
  // fullscreen camera measured exactly its grid cell. The guarantee is the
  // cleanup, and these pins are the regression fence around it.

  it('the renderer has a settled class that disowns the card entrance', () => {
    expect(block('.hd-widget--settled')).toContain('animation: none');
  });

  it('while an overlay owns the screen, no wrapper may keep an entrance', () => {
    expect(bare).toMatch(
      /\.hd-root\[data-overlay\] \.hd-surface,\s*\.hd-root\[data-overlay\] \.hd-widget\s*\{\s*animation:\s*none;/,
    );
    expect(bare).toMatch(
      /\.hd-root\[data-overlay\] \.hd-canvas\s*\{\s*transform:\s*none;/,
    );
  });

  it('the canvas carries a keyboard transform only while genuinely lifted', () => {
    // `translateY(0)` is still an identity matrix and still a containing
    // block; the transform must be scoped to the lift class, and the base
    // .hd-canvas blocks must declare no transform of their own.
    expect(bare).toMatch(/:root\.hd-kbd-lifted \.hd-canvas\s*\{\s*transform:/);
    for (const match of bare.matchAll(/(^|\}|,)\s*\.hd-canvas\s*\{([^}]*)\}/g)) {
      expect(match[2]).not.toMatch(/[^-]transform:/);
    }
  });

  it('no ancestor rule reintroduces filter or perspective on the chain', () => {
    // filter/perspective/will-change:transform make containing blocks the
    // same way; the wrapper chain (canvas → surface → widget) must stay
    // clean of all three.
    for (const selector of ['.hd-canvas {', '.hd-surface {', '.hd-widget {']) {
      const start = bare.indexOf(selector);
      const body = bare.slice(start, bare.indexOf('}', start));
      expect(body).not.toContain('filter:');
      expect(body).not.toContain('perspective');
      expect(body).not.toContain('will-change');
    }
  });
});

describe('detections speak the alert voice (v2 camera chips)', () => {
  it('the default camera signal is the alert token, not the accent', () => {
    // camera_tile.chip_one_shot: chip ground and ring are var(--alert) for
    // every detection kind — rank is priority, never hue. Accent-dressed
    // motion chips read as UI chrome.
    expect(block(".hd-tile--camera[data-activity]")).toContain(
      '--camera-signal: var(--hd-alert)',
    );
    expect(bare).not.toMatch(/--camera-signal:\s*var\(--hd-accent\)/);
  });
});

describe('the night saver face (v2 tokens.night_screen)', () => {
  it('the sleeping clock wears the warm night ink, never a white', () => {
    const time = block('.hd-night__time');
    expect(time).toContain('var(--hd-night-ink, #b9ab95)');
    expect(time).not.toMatch(/#fff|255,\s*255,\s*255/);
  });

  it('the night buttons are warm outlined pills', () => {
    const btn = block('.hd-night__btn');
    expect(btn).toMatch(/border-radius: (999px|var\(--hd-radius-pill, 999px\))/);
    expect(btn).toContain('var(--hd-night-ink, #b9ab95)');
    expect(btn).not.toMatch(/rgba\(255,\s*255,\s*255/);
  });
});

describe('the Play… chip rides the idle screens (v2 chrome.dock)', () => {
  it('is lifted over the same savers the dock is', () => {
    // Ambient is not in this list: `.hd-has-idle .hd-dockwrap` hides the
    // whole dockwrap whenever the ambient face is up (it draws its own
    // now-playing line), so an ambient row in the lift block is unreachable
    // — asserting it here would pin dead weight into the sheet.
    for (const saver of ['clock', 'photos']) {
      expect(bare).toContain(`.hd-root[data-rest='${saver}'] .hd-dock__start`);
    }
    expect(bare).not.toContain(".hd-root[data-saver='ambient'] .hd-dock__start");
  });
});

describe('detail screens scale from the viewport, not raw px (USER-REPORTED)', () => {
  it('the ring floor is viewport-bounded — a scaled floor must not beat the cap', () => {
    // At desk scale 2.2 the bare 300px*scale floor resolved to 660px on a
    // 1080-high panel, defeating the 46vh cap beside it.
    const ring = block('.hd-ring {');
    expect(ring).toMatch(/min-width:\s*min\(calc\(300px \* var\(--hd-scale\)\),\s*46vh\)/);
    expect(ring).toMatch(/min-height:\s*min\(calc\(300px \* var\(--hd-scale\)\),\s*46vh\)/);
  });

  it('the colour wheel is viewport-bounded', () => {
    const wheel = block('.hd-wheel {');
    expect(wheel).toMatch(/width:\s*min\(calc\(340px \* var\(--hd-scale\)\),\s*\d+vh\)/);
  });

  it('the detail body scrolls rather than clipping controls below the fold', () => {
    expect(block('.hd-detail__body')).toContain('overflow-y: auto');
  });
});

describe('media faces fit-or-shed, never clip (USER-REPORTED)', () => {
  it('the media tile is a size container so its faces can answer the box', () => {
    expect(bare).toMatch(/\.hd-tile--media\s*\{\s*container:\s*hd-tile hd-media-tile \/ size/);
    // With the seatbelt: nothing paints past the card while a rung is missed.
    expect(block('.hd-media {')).toContain('overflow: hidden');
  });

  it('has shed rungs, and the transport is never one of them', () => {
    const rules = [...bare.matchAll(/@container hd-media-tile[^{]*\{([\s\S]*?)\n\}/g)];
    expect(rules.length).toBeGreaterThanOrEqual(2);
    for (const [, body] of rules) {
      // The transport is the face's contract; no height may shed it.
      expect(body).not.toContain('.hd-media__transport');
      expect(body).not.toContain('.hd-media__playpause');
    }
    // The chip rows do shed.
    expect(bare).toMatch(/@container hd-media-tile[\s\S]*?\.hd-media__favs[\s\S]*?display:\s*none/);
  });
});

describe('the prominent sensor number is capped by its own body (USER-REPORTED)', () => {
  it('the body is a size container and the value is capped in cq units', () => {
    // The kitchen Car card's 45%: capped against the whole tile, the number
    // ignored what the header, status and secondary had already spent.
    expect(bare).toMatch(
      /\.hd-tile--sensor\.is-prominent \.hd-sensor\s*\{\s*container:\s*hd-sensor-body \/ size/,
    );
    // Sized by the artifact's measured stat scale (26px * scale, v2 wave)
    // and still capped in cq units against the body it truly has.
    expect(bare).toMatch(
      /\.hd-tile--sensor\.is-prominent \.hd-sensor__value\s*\{[^}]*min\(calc\(26px \* var\(--hd-scale\)\),\s*\d+cqh,\s*\d+cqw\)/,
    );
  });
});

describe('a tap is a tap, not the start of a zoom gesture', () => {
  /* USER-REPORTED on the kitchen wall: "I can't tap any of the media on the
   * media tab (works on tablet) — if I tap anywhere on the screen the screen
   * like shrinks and comes back like even in dead space."
   *
   * One cause, two symptoms, and neither is our markup — `elementFromPoint`
   * on the panel returned the real buttons, so nothing was swallowing taps.
   * `touch-action` computed `auto`, so Chromium waited ~300ms after each tap
   * for a possible second one (the tap that "doesn't register") and treated
   * the second as a zoom (the screen "shrinking and coming back"). The tablet
   * was fine only because Fully Kiosk disables zoom itself.
   *
   * The guard is deliberately NOT "user-scalable=no": index.html records a
   * decision to keep zoom for WCAG 1.4.4, an AA criterion NFR-9 commits to.
   * `manipulation` keeps pinch — so that promise holds — and drops only the
   * double-tap gesture. Both halves are asserted here so a future edit cannot
   * quietly trade the accessibility promise for the fix. */
  it('declares touch-action: manipulation on the root surfaces', () => {
    const rootRule = css.match(/\bhtml,\s*body\s*\{[^}]*\}/);
    expect(rootRule, 'the html, body rule should exist').not.toBeNull();
    expect(rootRule[0], 'a tap must not be held open waiting for a double-tap')
      .toMatch(/touch-action:\s*manipulation/);

    const canvasRule = css.match(/^\.hd-canvas \{[^}]*\}/m);
    expect(canvasRule, 'the .hd-canvas rule should exist').not.toBeNull();
    expect(canvasRule[0], 'touch-action does not inherit — say it here too')
      .toMatch(/touch-action:\s*manipulation/);
  });

  it('keeps pinch zoom available, per WCAG 1.4.4', () => {
    const html = readFileSync(join(here, '..', '..', 'runtime', 'index.html'), 'utf8');
    const viewport = html.match(/<meta name="viewport"[^>]*>/)?.[0] ?? '';
    expect(viewport, 'the viewport meta should exist').not.toBe('');
    expect(viewport, 'blocking zoom fails WCAG 1.4.4, which NFR-9 commits to')
      .not.toMatch(/user-scalable\s*=\s*no/);
    expect(viewport, 'and a maximum-scale of 1 blocks it just as effectively')
      .not.toMatch(/maximum-scale\s*=\s*1\b/);
  });
});

describe('a card that is made of controls does not press as a card', () => {
  /* USER-REPORTED: "click around in dead space on media and the media container
   * shouldn't shrink in and 'bounce'."
   *
   * It did. `.hd-tile:active` scales every card 0.97, and the music page — a
   * tile containing SEVENTY buttons — never opted out. Measured on the kitchen
   * wall while tapping empty space inside it: 806x928 -> 782x900, a 24px shrink
   * and a 28px drift, springing back over ~600ms. 782/806 = 0.970 exactly.
   *
   * The stylesheet already draws this distinction and explains it — "scaling the
   * whole card because you pressed one button inside it says the card was
   * pressed, which it was not" — and `base.js` applies the class for tiles it
   * builds. Page widgets build their own root and were simply missed.
   *
   * Checked in the source rather than through a render because these roots are
   * static class strings, and the failure mode is somebody adding a fourth page
   * widget and forgetting, which a source check catches and a render test of the
   * existing three does not.
   */
  const PAGE_WIDGET_ROOTS = [
    ['src/pages/music.js', 'hd-musiccard'],
    ['src/pages/recipes.js', 'hd-recipeshost'],
    ['src/widgets/media-center.js', 'hd-mc'],
  ];

  it('opts every page widget out of the card press', () => {
    for (const [file, marker] of PAGE_WIDGET_ROOTS) {
      const source = readFileSync(join(here, '..', '..', file), 'utf8');
      const line = source.split('\n').find((l) => l.includes(marker) && l.includes('hd-tile'));
      expect(line, `${file}: no root class line containing ${marker}`).toBeTruthy();
      expect(line, `${file}: a page widget is a container of controls and must not scale under a finger`)
        .toMatch(/hd-tile--has-controls/);
    }
  });

  it('still lets the stylesheet press an ordinary tile', () => {
    /* The self-test. If `.hd-tile:active` had been removed outright instead,
     * the check above would pass while every card lost its feedback. */
    expect(css, 'an ordinary tile should still acknowledge a press')
      .toMatch(/\.hd-tile:active,\s*\n?\s*\.hd-tile\.is-pressed\s*\{\s*transform:\s*scale/);
    expect(css, 'and a card whose body owns the controls should not')
      .toMatch(/\.hd-tile--has-controls:active\s*\{\s*transform:\s*none/);
  });
});

describe('held profiles get the phone-fit contracts; walls are untouched', () => {
  /* The phone audit's three CSS findings, pinned so they cannot quietly
   * unwind. Every rule is scoped to `data-held` — the attribute the renderer
   * publishes from the same `scrolls()` predicate that lets a board scroll —
   * because a wall must render byte-identically to the day before this
   * shipped. The un-scoped base blocks are asserted bare on purpose: the
   * regression this guards against is somebody "simplifying" a held rule into
   * the shared one.
   */

  it('the held room rail scrolls; the wall rail stays a plain flex row', () => {
    const rail = block('.hd-canvas[data-held] .hd-tabs {');
    expect(rail).toMatch(/overflow-x:\s*auto/);
    expect(rail).toMatch(/scroll-snap-type:\s*x proximity/);
    expect(rail, 'the affordance is the cut-off pill, not a scrollbar')
      .toMatch(/scrollbar-width:\s*none/);

    const pill = block(".hd-canvas[data-held] .hd-tabs__tab {");
    expect(pill, 'a pill that can shrink is a pill that can vanish').toMatch(/flex:\s*none/);

    expect(block('.hd-tabs {'), 'the wall rail must not become a scroller')
      .not.toMatch(/overflow/);
  });

  it('nothing reserves room for the dock: the boards it pushed up are retired', () => {
    /* The reservation — `has-dock-reserve`, `--hd-dock-reserve`, the canvas
     * padding and the toast lift keyed on it — made room under grid boards for
     * the bar. Every screen shows a window board now, and a window hides the
     * bar (it is its own now playing), so a rule keyed on the reservation is a
     * rule nothing can switch on. */
    expect(bare).not.toContain('has-dock-reserve');
    expect(bare).not.toContain('--hd-dock-reserve');
    expect(bare).not.toMatch(/\.hd-root\.has-dock \.hd-(?:canvas|toasts)/);
  });

  it('no pill: a dismissed bar leaves nothing on the glass', () => {
    /* There was a handle here — one touch-min tall, its pill drawn in
     * `::before` — because a 16px target floating over the last row was
     * measured closing six blinds on the kitchen from a 3px miss. D1 removes
     * the target instead of sizing it: the way back is the status strip's
     * playing chip, already a control in the chrome row, and a dismissed bar
     * reserves nothing at all. A handle anywhere in the sheet means a stale
     * build or a revert. */
    expect(bare).not.toContain('.hd-dock__handle');
    expect(block(".hd-summary__chip[data-dock='folded'] .hd-summary__chip-go"))
      .toMatch(/transform:\s*rotate\(-90deg\)/);
  });

  it('the bar keeps a progress line and the title yields', () => {
    // Desk, long track name: the line collapsed to a 6px dot while the title
    // kept its 150px floor; phone: the title ran 69px under the transport.
    expect(block('.hd-dock__bar {')).toMatch(/min-width:\s*calc\(120px/);
    expect(block('.hd-dock__text {')).toMatch(/min-width:\s*0/);
    expect(bare).toMatch(/\.hd-dock__open \{[^}]*overflow:\s*hidden/);
    expect(block('.hd-dock__dismiss {')).toMatch(/min-width:\s*var\(--hd-touch-min\)/);
    expect(block('.hd-dock__room {')).toMatch(/min-height:\s*var\(--hd-touch-min\)/);
    // The cascade: rooms, then volume, then prev/next — pause never falls off.
    expect(bare).toMatch(/@media \(max-width: 1300px\) \{\s*\.hd-dock__rooms \{ display: none; \}/);
    expect(bare).toMatch(/@media \(max-width: 900px\) \{\s*\.hd-dock__vol \{ display: none; \}/);
    expect(bare).toMatch(/@media \(max-width: 620px\) \{\s*\.hd-dock__prev,\s*\.hd-dock__next \{ display: none; \}/);
    // The dead query for controls that no longer exist is gone with them.
    expect(bare).not.toContain('.hd-dock__voldown');
  });

  it('the volume is a touch-min target drawing a slim track', () => {
    // 24px*scale was a 35px target on the desk against its 74px floor, the
    // one control in the bar under it. The box is the floor; the track is a
    // picture in ::before, the collapsed handle's own trick.
    expect(block('.hd-dock__vol {')).toMatch(/height:\s*var\(--hd-touch-min\)/);
    expect(block('.hd-dock__vol {')).not.toMatch(/height:\s*calc\(24px/);
    expect(block('.hd-dock__vol::before')).toMatch(/height:\s*calc\(24px/);
    expect(block('.hd-dock__vol .hd-slider__fill')).toMatch(/height:\s*calc\(24px/);
  });

  it('a thermostat button never outgrows its dial', () => {
    // The wide rung capped the +/- pair by the tile's width alone; on a wide,
    // short card (the desk House page with the dock up) they grew past the
    // ring. Height caps them too.
    expect(bare).toMatch(/\.hd-thermostat > \.hd-iconbtn \{[^}]*min\(22cqw,\s*34cqh\)/);
  });

  it('the phone rung tightens toward the artifact without breaking the touch floor', () => {
    const rung = block(".hd-canvas[data-held='phone'] {");
    expect(rung).toMatch(/--hd-tile-pad:\s*calc\(11px/);
    const chip = block(".hd-canvas[data-held='phone'] .hd-glance__item");
    expect(chip, 'a glance chip is a target; tighter, never smaller than a finger')
      .toMatch(/min-height:\s*max\(.*var\(--hd-touch-min\)/);
  });

  it('the phone rung is scoped by device class, not by width', () => {
    // `data-tight` is derived from width and deliberately excludes phones;
    // a bare `[data-held]` here would hand the tablet the phone's compromises.
    expect(bare).not.toMatch(/\[data-held\]\s+\.hd-tile\s*\{/);
    expect(bare).toMatch(/\[data-held='phone'\]/);
  });

  it('the type floors (meridiem, degree mark) are held-only; walls keep the bare em', () => {
    // The floors first shipped unscoped, commented as a wall no-op — walls
    // "clear the floor already". False on the 800x480 small-5in profile: the
    // strip clock is vh-capped, so its 0.38em meridiem computes 7.66px and
    // the unscoped floor printed 10 — a wall-render change nobody asked for.
    // A held rule lives under `data-held`, without exceptions for rules that
    // look harmless on the walls somebody happened to measure.
    expect(block('.hd-summary__clock-suffix {')).toContain('font-size: 0.38em');
    expect(bare).toContain(
      '.hd-canvas[data-held] .hd-summary__clock-suffix { font-size: max(0.38em, 10px); }',
    );
    expect(block('.hd-weather__big small {')).toContain('font-size: 0.42em');
    // The weather mark's held floor is the token now (D25) — same rule, same
    // scope, and the literal 10 replaced by the number V14 actually reads.
    // The strip's meridiem above keeps its literal: that is batch 5's.
    expect(bare).toContain(
      '.hd-canvas[data-held] .hd-weather__big small { font-size: max(0.42em, var(--hd-text-floor)); }',
    );
  });

  it('the light drag hint follows the gesture, not the tile (RUNTIME-FIX #9)', () => {
    // Gated on `.has-drag`, which the widget stamps only when drag-to-dim is
    // armed — so a `drag_to_dim: false` face shows no hint. A wall's default
    // light is armed and stamped, so its hint is byte-identical; the change
    // shows only where drag is off, which on the walls' boards is nowhere.
    expect(bare).toMatch(/\.hd-tile--light\.has-drag \.hd-light__body::after \{/);
    expect(bare, 'the unconditional hint must be gone')
      .not.toMatch(/\.hd-tile--light \.hd-light__body::after \{/);
  });

  it('an opted-in held light claims only the horizontal axis (RUNTIME-FIX #2)', () => {
    expect(bare).toMatch(/\.hd-canvas\[data-held\] \.hd-tile--light\.has-drag \{ touch-action: pan-x/);
    // The wall light's touch-action is untouched: no bare rule sets it.
    expect(bare).not.toMatch(/\.hd-tile--light \{[^}]*touch-action/);
  });

  it('glance names may take a second line before the ellipsis, held and wall alike', () => {
    // RUNTIME-FIX #7 gave the held boards the two-line clamp; the desk then
    // clipped "Front Gate" to "Front …" with a spare line of touch height
    // under it, so the wall earns the same wrap. Held keeps its 11px step.
    const held = block('.hd-canvas[data-held] .hd-glance__n {');
    expect(held).toMatch(/font-size: calc\(11px/);
    expect(held).toMatch(/-webkit-line-clamp: 2/);
    expect(block('.hd-glance__n {')).toMatch(/font-size: calc\(12px/);
    expect(block('.hd-glance__n {')).toMatch(/-webkit-line-clamp: 2/);
  });

  it('a held scene name may break a single long word; the wall keeps its ellipsis (RUNTIME-FIX #8)', () => {
    expect(bare).toMatch(/\.hd-canvas\[data-held\] \.hd-scene__name \{ overflow-wrap: anywhere/);
    // The base scene name is unchanged: nowrap ellipsis until the narrow query.
    expect(block('.hd-scene__name {')).toMatch(/white-space: nowrap/);
  });

  it('a narrow held strip keeps the weather; a narrow wall drops the whole context (RUNTIME-FIX #6)', () => {
    const narrow = css.slice(css.indexOf('@container hd-summary (max-width: 34em)'));
    // The wall's narrow strip still hides the context entirely.
    expect(narrow).toMatch(/\.hd-summary__context \{ display: none; \}/);
    // The held strip re-shows it and drops only the date, keeping conditions.
    expect(narrow).toMatch(/\.hd-canvas\[data-held\] \.hd-summary__context \{ display: inline/);
    expect(narrow).toMatch(
      /\.hd-canvas\[data-held\] \.hd-summary__context-date,\s*\.hd-canvas\[data-held\] \.hd-summary__context-sep \{ display: none/,
    );
  });

  it('the people avatar band is held-scoped and keyed on the RUNG (RUNTIME-FIX #5, D2)', () => {
    expect(bare).toContain('.hd-people__count { display: none; }');
    // `[data-rung='strip']`, not `.is-band`: the class was stamped by the fit
    // ladder, so the same card wore faces on one side of the dock edge and
    // pills on the other. The rung is the box the packer drew.
    expect(bare).toMatch(
      /\.hd-canvas\[data-held\] \.hd-tile--people\[data-rung='strip'\] \.hd-people \{/,
    );
    expect(bare).not.toContain('is-band');
  });

  it('the roster scrolls at EVERY rung, because that exemption is what keeps it standing', () => {
    /* `installFit` exempts a region whose computed overflow scrolls. The
     * band at the held strip rung set `overflow: hidden` on both axes, which
     * turned the exemption off exactly where the box is tightest: the pass
     * measured a 46px band in a 37px box, ran out of ladder and hid the
     * body, and `phone-home/house` drew a People card reading "Home" and
     * nothing else. Every rule in the table printed green, because V16
     * stops examining a tile whose body is shed. V23 catches it on a live
     * board now; this catches it in the sheet, before the board is built.
     *
     * One axis is enough — the band runs inline, the column runs block — so
     * the rule is that neither rule may clip BOTH. */
    const band = block(".hd-canvas[data-held] .hd-tile--people[data-rung='strip'] .hd-people {");
    expect(band, 'the band is a horizontal list, so it scrolls on the inline axis')
      .toMatch(/overflow: auto hidden/);
    expect(block('\n.hd-people {')).toContain('overflow: hidden auto');
    // Belt and braces, and the half a stylesheet cannot revoke: the widget
    // declares no measured regions of its own.
    expect(readFileSync(join(here, '..', 'widgets', 'people.js'), 'utf8'))
      .toContain('root._fitPlan = () => ({ regions: [], steps: [] });');
  });

  it('every class a fit ladder toggles is a class the sheet styles', () => {
    /* A rung that changes nothing is worse than no rung: the ladder spends
     * it, measures no improvement, and goes straight to the next thing —
     * which is always something a person can see. The map is how this was
     * found. Its plan toggled `is-dense` on `.hd-map`, D2 deleted the only
     * block that styled it (a 38px pill, under every panel's touch floor),
     * and the map's one try-before-shedding step became a no-op in the same
     * commit that made its rows 6px taller. Nothing complained: no fixture
     * map is long enough to reach the step, so the matrix could not see it
     * either.
     *
     * Census reported, not just the failures: a pattern that matched
     * nothing would pass for the wrong reason. */
    const widgets = readdirSync(join(here, '..', 'widgets'), { recursive: true })
      .filter((name) => name.endsWith('.js') && !name.endsWith('.test.js'));
    const toggled = new Set();
    const steps = [];
    for (const name of widgets) {
      const source = readFileSync(join(here, '..', 'widgets', name), 'utf8');
      /* A fit STEP, not any toggle in the file: `apply: (shed) => …
       * classList.toggle('x', shed)` is the shape a rung has, and matching
       * every `classList.toggle` in a widget would sweep in `is-missing`
       * and `is-night`, which are state, not rungs. */
      for (const [, cls] of source.matchAll(/apply:\s*\(shed\)\s*=>[^\n]*classList\.toggle\('([a-z][\w-]*)'/g)) {
        toggled.add(cls);
        steps.push(`${name}:${cls}`);
      }
    }
    // Two as of 2026-09-26: weather and calendar, both `is-dense`. The map's
    // was the third and it is gone. A count of zero means the pattern
    // stopped matching, not that the ladders stopped toggling.
    expect(steps, 'no fit ladder toggles anything — the pattern stopped matching')
      .not.toEqual([]);
    const unstyled = [...toggled].filter((cls) => !bare.includes(`.${cls}`));
    expect(unstyled, 'a ladder rung that toggles a class nobody styles is a rung spent on nothing')
      .toEqual([]);
  });

  it('the roster promotes to a grid on the RUNG, never on a live height (D14/D15)', () => {
    /* The first cut was `@container hd-people-tile (min-height: 10em)` — the
     * tile's CURRENT height, which is precisely what the dock band moves on
     * a board that fits. A roster straddling the threshold would wear a pill
     * list with the music bar up and a portrait grid with it gone, and
     * nothing would name it: V19 compares the rung, the shed count, the fold
     * counts and the `[hidden]` list, and flex→grid with the same children
     * changes none of them. `data-rung` is stamped from the box the packer
     * drew, before the ladder runs, so it is the same on both sides by
     * construction. */
    for (const rung of ['card', 'tall', 'hero']) {
      expect(bare, `the ${rung} rung promotes`)
        .toContain(`.hd-tile--people[data-rung='${rung}'] .hd-people`);
    }
    expect(bare).not.toContain('@container hd-people-tile (min-height');
    // Named one by one rather than `:not([data-rung='strip'])`: an unlaid
    // tile carries no rung, and "I could not measure" must not read as
    // "promote".
    expect(bare).not.toContain(".hd-tile--people:not([data-rung='strip'])");
  });

  it('the held roster gate is gone with the roster; a held face still cannot drag', () => {
    // The D face has no roster to gate (the members live behind the hold on
    // every profile), so the second container name would be dead weight — and
    // a stale `hd-grp-held` query coming back would mean someone reintroduced
    // per-member furniture on the face.
    expect(bare).not.toContain('hd-grp-held');
  });

  it('the phone dark-mode legibility fixes are held-scoped; walls keep the base', () => {
    // Unavailable value dragged under the 3:1 floor by the 0.55 tile dimming —
    // lifted to 0.7 for held only; the 8% card edge raised to 16% (~3:1),
    // sparing the lit-hue and alert borders; the read-only contract label
    // un-dimmed. A wall carries no data-held, so its bytes are unchanged.
    expect(bare).toMatch(/\.hd-canvas\[data-held\] \.hd-tile\.is-unavailable \{ opacity: 0\.75; \}/);
    expect(bare).toMatch(/\.hd-canvas\[data-held\] \.hd-tile:not\(\.is-on\):not\(\.is-error\) \{/);
    expect(bare).toMatch(/\.hd-canvas\[data-held\] \.hd-tile--camera \{\s*box-shadow: inset 0 0 0 1px/);
    expect(bare).toMatch(/\.hd-canvas\[data-held\] \.hd-glance__kind \{ opacity: 1; \}/);
    // The walls keep the base dimming and the base 0.7 kind opacity, byte for
    // byte. `\n` anchors the standalone base rule past the earlier compound
    // `[data-held='phone'] .hd-glance__kind` selector.
    expect(block('.hd-tile.is-unavailable {')).toContain('opacity: 0.55');
    expect(block('\n.hd-glance__kind {')).toContain('opacity: 0.7');
  });
});

describe('the wall extends the same legibility polish (non-held), at distance', () => {
  /* The owner asked for the phone's dark-mode fixes on the walls too: a wall
   * reads from across a room, off the same near-black ground, so a faint edge
   * and a dim label are harder there, not easier. These mirror the held rules
   * with a `:not([data-held])` prefix — the two device classes cannot collide,
   * and the base rules the sibling test pins stay untouched (a wall now
   * overrides the base the way the phone already does). The border and camera
   * hairline are additionally `:not([data-background])`, so a board running a
   * photo keeps its deliberate 14%-ink glass edge. */

  it('a plain wall raises the flat 8% card edge to the phone-matching 16%', () => {
    expect(bare).toMatch(
      /\.hd-canvas:not\(\[data-held\]\):not\(\[data-background\]\) \.hd-tile:not\(\.is-on\):not\(\.is-error\) \{\s*border-color: color-mix\(in srgb, var\(--hd-text\) 16%/,
    );
    // The base 8% and the glass 14% are both left intact: the base is the
    // reference the sibling test pins, and the glass value is tuned to survive
    // over a picture (the case a background removes).
    expect(bare).toContain('border: 1px solid color-mix(in srgb, var(--hd-text) 8%, transparent);');
    expect(block('[data-background] .hd-tile {')).toContain('var(--hd-text) 14%');
  });

  it('a plain wall draws the camera edge the black letterbox loses', () => {
    expect(bare).toMatch(
      /\.hd-canvas:not\(\[data-held\]\):not\(\[data-background\]\) \.hd-tile--camera \{\s*box-shadow: inset 0 0 0 1px/,
    );
  });

  it('a wall un-dims the dead-tile word and the read-only label, at every ground', () => {
    // Not background-scoped: the tile dimming hides its own text over glass too.
    expect(bare).toMatch(
      /\.hd-canvas:not\(\[data-held\]\) \.hd-tile\.is-unavailable \{ opacity: 0\.75; \}/,
    );
    expect(bare).toMatch(/\.hd-canvas:not\(\[data-held\]\) \.hd-glance__kind \{ opacity: 1; \}/);
    // And the un-dim never demotes a wall to a bare `[data-held] .hd-tile {`
    // rule — the phone-rung guard that the device class, not the width, scopes.
    expect(bare).not.toMatch(/\[data-held\]\s+\.hd-tile\s*\{/);
  });
});

describe('the group hold-sheet flourish is compositor-only and reduced-motion-safe', () => {
  /* The FLOURISH/MOTION pass additions, held-scoped to the group hold-sheet:
   * a member row eases its turn-on wash the way the board tiles carry a light
   * coming on, and the member name gains the press dip every other tappable
   * surface already had. Both are paint/transform only — no layout property may
   * ride them — and both stand down on the low tier and when motion is
   * declined. Pinned here so a later edit cannot quietly drop a guard. */

  it('a member row eases only paint, and stills it on the low tier and reduced motion', () => {
    const member = block('.hd-member {');
    // 220ms base — inside the 150-300ms band the pass is held to.
    expect(member).toMatch(/transition:\s*background-color var\(--hd-motion-base\)/);
    expect(member).toMatch(/border-color var\(--hd-motion-base\)/);
    // The design-rules ban: no layout-animating property, no will-change.
    expect(member).not.toMatch(
      /transition:[^;]*(height|width|top|left|right|bottom|margin|padding|inset|flex)/,
    );
    expect(member).not.toContain('will-change');
    expect(bare).toContain("[data-tier='low'] .hd-member { transition: none; }");
    expect(bare).toMatch(
      /@media \(prefers-reduced-motion: reduce\) \{ \.hd-member \{ transition: none; \} \}/,
    );
  });

  it('the member name presses like every other control, and stills on request', () => {
    // The one tappable surface in the sheet that had no press feedback; now it
    // rides the shared stragglers block — transform only.
    expect(block('.hd-member__name {')).toMatch(/transition:\s*transform var\(--hd-motion-fast\)/);
    expect(bare).toMatch(/\.hd-member__name:active \{ transform: scale\(0\.97\); \}/);
    expect(bare).toContain("[data-tier='low'] .hd-member__name:active { transform: none; }");
    // And it is in the stragglers' reduced-motion block, not merely somewhere.
    const rmBlock = bare.match(
      /@media \(prefers-reduced-motion: reduce\) \{\s*\.hd-tile:active[\s\S]*?\n\}/,
    );
    expect(rmBlock, 'the stragglers reduced-motion block').not.toBeNull();
    expect(rmBlock[0]).toContain('.hd-member__name:active { transform: none; }');
  });
});

describe('one composition per density: header top, value or control at the foot (Hallmark pass)', () => {
  /* The owner, looking at the live walls: "the widgets a lot of time don't
   * seem to use space well or cramp things or don't have good alignment." A
   * gallery row at one height had Toggle, Lock, Fan and Entity wearing the
   * tall press-card column (icon top-left, labels at the foot) while Sensor
   * pinned its labels to the top, Button centered itself, and the inputs,
   * timer chips, template value, commute and navigation all floated their
   * one control or figure mid-card. These pin the rule: the middle of a card
   * is honest negative space or a control surface, never where the thing
   * you read or press drifts to. */

  /* Foot-anchoring is an auto margin on the first visible child, never
   * `justify-content: flex-end`: a body squeezed to zero by its header lays a
   * flex-end column out above its own box, where scrollHeight cannot see it
   * and the fit pass reads "nothing laid out" — the short Power card lost its
   * figure entirely. An auto margin collapses under pressure and the overflow
   * runs downward, where the ladder measures it. */
  const anchoredByAutoMargin = (selector) => {
    expect(bare, `${selector} first visible child takes the slack`).toContain(`${selector} > :not([hidden]) { margin-top: auto; }`);
    expect(bare, `${selector} later siblings do not`).toContain(`${selector} > :not([hidden]) ~ :not([hidden]) { margin-top: 0; }`);
  };
  const neverFlexEnd = (selector) => {
    expect(block(selector), `${selector} must not foot-anchor by flex-end`).not.toContain('justify-content: flex-end');
    expect(block(selector)).not.toContain('align-items: flex-end');
    expect(block(selector)).not.toContain('align-content: flex-end');
  };

  it('the prominent sensor is a stat tile: figure at the foot-left, not a grid centre', () => {
    const body = block('\n.hd-sensor {');
    expect(body).toContain('flex-direction: column');
    expect(body).toContain('align-items: flex-start');
    expect(body).not.toContain('place-items: center');
    neverFlexEnd('\n.hd-sensor {');
    anchoredByAutoMargin('.hd-sensor');
    // With a sparkline the figure keeps its corner and the line runs full width.
    const spark = block('.hd-tile--sensor.has-spark .hd-sensor:has(> :not([hidden]))');
    expect(spark).toContain('align-items: stretch');
    expect(spark).not.toContain('justify-content: center');
    // A display figure on the foot gets descender room — both faces' type has
    // a content area taller than its line box, and the overhang was measured
    // overflow that folded a 232px card to its minimal row.
    expect(block('.hd-sensor__value,\n.hd-traffic__duration,\n.hd-timer__countdown')).toMatch(/padding-bottom:\s*0\.1\d?em/);
  });

  it('the button tile no longer centres itself out of the row', () => {
    const tall = css.match(/@container hd-tile-v1 \(min-height: 10em\) \{([\s\S]*?)\n\}/);
    expect(tall).not.toBeNull();
    const bareTall = tall[1].replace(/\/\*[\s\S]*?\*\//g, '');
    expect(bareTall).not.toContain('.hd-tile--button .hd-tile__header');
    expect(bareTall).not.toContain('justify-content: center');
  });

  it('select, text and date/time fields sit at the foot of the card', () => {
    const inputs = block('\n.hd-textinput,\n.hd-datetime,\n.hd-selectwrap {');
    expect(inputs).toContain('flex-direction: column');
    expect(inputs).not.toContain('align-items: center');
    neverFlexEnd('\n.hd-textinput,\n.hd-datetime,\n.hd-selectwrap {');
    // Grouped: one rule anchors all three wrappers' first visible child.
    expect(bare).toContain('.hd-textinput > :not([hidden]),\n.hd-datetime > :not([hidden]),\n.hd-selectwrap > :not([hidden]) { margin-top: auto; }');
    expect(bare).toContain('.hd-selectwrap > :not([hidden]) ~ :not([hidden]) { margin-top: 0; }');
    const chips = block('\n.hd-selectchips {');
    // Natural height inside its anchored wrapper; the row never foot-aligns its
    // own wrap (a squeezed flex-end wrap overflows upward, unmeasured).
    expect(chips).toContain('flex: none');
    expect(chips).not.toContain('align-content: flex-end');
    expect(chips).toMatch(/gap:\s*var\(--hd-tile-gap\)/);
    // The drawn dropdown arrow follows the field to the foot.
    // The drawn dropdown arrow follows the field to the foot — and only draws
    // while the dropdown is the control (the chips face used to wear it too).
    const arrow = block('.hd-selectwrap:has(> .hd-select:not([hidden]))::after');
    expect(arrow).toMatch(/bottom:\s*calc\(var\(--hd-touch-min\) \/ 2\)/);
    expect(bare).not.toMatch(/\n\.hd-selectwrap::after/);
  });

  it('the timer count and its duration chips sit at the foot, and the chips never clip', () => {
    const body = block('\n.hd-timer {');
    expect(body).toContain('flex-direction: column');
    neverFlexEnd('\n.hd-timer {');
    /* The anchor is a class, not a hidden-vocabulary selector: the chips and
     * the transport moved to the tile's own foot slot, which anchors itself
     * (`tile/base.css`), so the body holds the count alone and the count
     * takes the slack above it. */
    expect(bare).toContain('.hd-timer__countdown { margin-top: auto; }');
    expect(bare).not.toContain('.hd-timer > :not([hidden])');
    const quick = block('\n.hd-timer__quick {');
    expect(quick).not.toContain('align-content: flex-end');
    expect(quick).toContain('flex: none');
    // One row, folded by width. A wrapped row's height is content-determined
    // and therefore band-sensitive; a single row in a fixed-height foot is
    // not.
    expect(quick).toContain('flex-wrap: nowrap');
    // The clip that hid the spill from the fit ladder is gone.
    expect(quick).not.toContain('overflow: hidden');
    expect(quick).toMatch(/gap:\s*var\(--hd-tile-gap\)/);
  });

  it('template and commute values are stats at the foot', () => {
    expect(block('\n.hd-template {')).toContain('flex-direction: column');
    neverFlexEnd('\n.hd-template {');
    expect(block('.hd-template__output { margin-top')).toContain('margin-top: auto');
    neverFlexEnd('\n.hd-traffic {');
    expect(block('.hd-traffic__duration { margin-top')).toContain('margin-top: auto');
  });

  it('the navigation tile is a press card: circle top-left, label at the foot, name scale', () => {
    // The NAME is the sheet's; the TYPE is `createTile`'s inline stamp. The
    // shorthand set both and its type lost, so it said less than it looked.
    expect(block('\n.hd-tile--nav {')).toContain('container-name: hd-tile hd-nav-tile');
    const body = block('\n.hd-nav__body {');
    expect(body).toContain('flex-direction: column');
    expect(body).toContain('justify-content: space-between');
    expect(body).toContain('align-items: flex-start');
    const icon = block('\n.hd-nav__icon {');
    // The circle is the tile icon's size, capped at the card's own content
    // width: the nav tile has no fit ladder to step it down, so a sliver of a
    // card (the gallery's narrow column) must not spill it past the edge.
    expect(icon).toContain('width: min(var(--hd-tile-icon), 100cqw)');
    expect(icon).toContain('border-radius: 50%');
    expect(block('\n.hd-nav__label {')).toContain('font-size: var(--hd-font-name)');
    // Tall earns the second density; short folds to a row instead of clipping.
    expect(bare).toMatch(/@container hd-nav-tile \(min-height: 10em\)[\s\S]*?64px \* var\(--hd-scale\)/);
    expect(bare).toMatch(/@container hd-nav-tile \(max-height: 7em\)[\s\S]*?flex-direction: row/);
  });

  it('the media idle and off faces put their chips and turn-on at the foot, and no ghost glyph returns', () => {
    const idle = block('.hd-tile--media.is-off .hd-media,\n.hd-tile--media.is-idle .hd-media {');
    expect(idle).not.toContain('justify-content: center');
    expect(idle).not.toContain('justify-content: flex-end');
    expect(bare).toContain('.hd-tile--media.is-idle .hd-media > :not([hidden]) { margin-top: auto; }');
    expect(bare).toContain('.hd-tile--media.is-idle .hd-media > :not([hidden]) ~ :not([hidden]) { margin-top: 0; }');
    // The `is-blank` dock (the empty-art speaker centered in the void) is retired:
    // empty is "Nothing playing" on the state line (widgets/tier1.js).
    expect(bare).not.toMatch(/\.hd-tile--media\.is-idle\.is-blank \.hd-media__dock\s*\{[^}]*display:\s*flex/);
  });

  it('strip buttons are equal, at the floor, and their labels never wrap', () => {
    expect(block('.hd-domain__buttons > *')).toMatch(/flex:\s*1 1 0/);
    expect(block('.hd-domain__buttons > *')).toContain('min-width: 0');
    expect(block('\n.hd-domain__buttons .hd-btn {')).toContain('white-space: nowrap');
    // Narrow cards go icon-first (the recorded decision) rather than ellipsising a verb.
    expect(bare).toMatch(/@container hd-tile-v1 \(max-width: 20em\)[\s\S]*?\.hd-domain__buttons \.hd-btn > span \{ display: none; \}/);
  });

  it('logbook rows share one left edge and a tabular time column', () => {
    expect(block('\n.hd-logbook__when {')).toContain('font-variant-numeric: tabular-nums');
    expect(block('\n.hd-logbook__entry {')).toContain('align-items: baseline');
    expect(block('.hd-logbook__what')).toContain('min-width: 0');
  });

  it('every tile control has the eight states: the four read off trackPress attributes exist', () => {
    // default / hover / focus-visible / active were there; disabled, loading
    // (aria-busy), success and error (data-result) are read off what
    // widgets/base.js trackPress writes, on every control in the tile family.
    for (const control of ['.hd-btn', '.hd-iconbtn', '.hd-timer__preset', '.hd-media__turnon', '.hd-input', '.hd-select']) {
      expect(bare, `${control} disabled`).toContain(`${control}:disabled`);
      expect(bare, `${control} loading`).toContain(`${control}[aria-busy='true']`);
      expect(bare, `${control} success`).toContain(`${control}[data-result='ok']`);
      expect(bare, `${control} error`).toContain(`${control}[data-result='error']`);
    }
    // Hover only where a pointer can hover — the glass never does.
    expect(bare).toMatch(/@media \(hover: hover\) \{[\s\S]*?\.hd-btn:not\(:disabled\)/);
    // A busy control takes no second tap.
    expect(block(".hd-btn[aria-busy='true']")).toContain('pointer-events: none');
    // Success is the ok token, error the alert token — the semantic pair, no new hex.
    expect(block(".hd-btn[data-result='ok']")).toContain('var(--hd-ok)');
    expect(block(".hd-btn[data-result='error']")).toContain('var(--hd-alert)');
    expect(block('.hd-media__turnon:focus-visible')).toContain('outline: 2px solid var(--hd-accent)');
  });
});

describe('the composite family after the Hallmark pass (2026-08-19)', () => {
  it('the weather head line is one line, and the strip wraps so the ladder can shed by width', () => {
    // `flex-direction: row` on a block did nothing; the head stacked "Home"
    // over "Partly cloudy" and pushed OUTSIDE into the header on a one-row card.
    expect(block('.hd-tile--weather .hd-tile__labels {')).toContain('display: flex');
    // Columns carry a floor and the strip wraps past it: the sixth day that
    // does not fit becomes height the fit ladder can see and shed.
    expect(block('.hd-weather__forecast {')).toContain('flex-wrap: wrap');
    expect(block('.hd-weather__period {')).toMatch(/min-width: calc\(56px/);
    // Never under the type floor: 12px×scale for the weekday and the low.
    expect(block('.hd-weather__period-label {')).toMatch(/font-size: calc\(12px/);
    expect(block('.hd-weather__period-low {')).toMatch(/font-size: calc\(12px/);
    // The readings are never squeezed under the strip; the block above clips
    // and the pass measures the spill.
    expect(block('\n.hd-weather__now {')).toContain('flex: none');
    expect(block('.hd-weather__current {')).toContain('justify-content: flex-end');
  });

  it('people and map rows are one pill, from the top, with the footnote at the foot', () => {
    const pill = block('.hd-people__person,\n.hd-map__person {');
    expect(pill).toMatch(/border-radius: (999px|var\(--hd-radius-pill, 999px\))/);
    // The 46px pill is the artifact's; the panel's own floor is what it
    // stands on, because a row that opens a person is a control (D19).
    expect(pill).toContain('min-block-size: var(--hd-people-row)');
    expect(bare).toContain('--hd-people-row: max(calc(46px * var(--hd-scale)), var(--hd-touch-min))');
    expect(block('\n.hd-people {')).toContain('justify-content: flex-start');
    // The people list scrolls now (D16), so its counter is gone; the map
    // still sheds rows and still counts them at its foot.
    expect(block('.hd-map__more {')).toContain('margin-top: auto');
    expect(bare).not.toContain('hd-people__more');
    // A wide, short card stands them side by side; the query is on aspect.
    expect(css).toContain('@container hd-people-tile (min-aspect-ratio: 2/1)');
    expect(css).toContain('@container hd-map-tile (min-aspect-ratio: 2/1)');
    // No scroller on a wall for the MAP: it still sheds rows to the ladder
    // and counts them. The people list is the one that changed (D16): an
    // item count is a property of the data, so it must not move with the
    // band, and a scrolling region is also one the fit pass will not shed.
    expect(block('.hd-map__list {')).not.toMatch(/overflow(-y)?: auto/);
    expect(block('\n.hd-people {')).toContain('overflow: hidden auto');
    expect(block('.hd-autolist__list {')).not.toMatch(/overflow(-y)?: auto/);
  });

  it('list rows share the tile\'s left edge and right-align their state', () => {
    // The roster pulls out by the 6px its rows pad, so the dot sits under the
    // header icon; the auto-list does the same; the state rides the right edge.
    expect(block('.hd-autolist__list {')).toMatch(/margin: 0 calc\(-6px/);
    expect(block('.hd-autolist__state {')).toContain('tabular-nums');
    expect(block('.hd-autolist__state {')).toContain('margin-inline-start: auto');
    expect(block('.hd-cal__overflow {')).toContain('margin: auto 0 0');
    expect(block('.hd-cal__empty {')).toContain('margin: auto 0 0');
    expect(block('.hd-alerts__quiet {')).toContain('margin: auto 0 0');
  });

  it('the family\'s chips and rows carry the eight states', () => {
    for (const control of ['.hd-glance__item', '.hd-scene', '.hd-camera__event', '.hd-alerts__item', '.hd-autolist__item', '.hd-map__person', '.hd-cal__event', '.hd-floorplan__element', '.hd-room-pill']) {
      expect(bare, `${control} focus`).toContain(`${control}:focus-visible`);
      expect(bare, `${control} active`).toContain(`${control}:active`);
      expect(bare, `${control} hover`).toMatch(new RegExp(`@media \\(hover: hover\\) \\{[^}]*${control.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}[^{]*:hover`));
    }
    expect(bare).toContain(".hd-glance__item[aria-busy='true']");
    expect(bare).toContain('.hd-glance__item.is-error');
    expect(bare).toContain(".hd-glance__item[aria-disabled='true']");
    expect(bare).toContain(".hd-scene[aria-busy='true']");
    expect(bare).toContain('.hd-scene.is-done');
    expect(bare).toContain('.hd-scene.is-error');
  });
});

describe('the hold sheets share one frame for the wall (the sheet-*.png audit)', () => {
  /* The generic entity sheet was a 760px column pinned to the top-centre of a
   * 1920px wall. Every sheet now rides `.hd-detail__split`: two columns on
   * wide glass (the thing, its context) inside a ~1500px centered frame, one
   * column thing-first below 1100px or in a hand. Pinned so the frame cannot
   * quietly shrink back to a strip. */
  it('the frame is a centred grid that uses the wall, not a 760px strip', () => {
    const split = block('.hd-detail__split {');
    expect(split).toContain('display: grid');
    expect(split).toMatch(/max-width:\s*calc\(1500px \* var\(--hd-scale\)\)/);
    expect(bare).not.toMatch(/\.hd-entity\s*\{[^}]*max-width:\s*min\(760px/);
  });

  it('two columns from 1100px on glass that is not a phone, one column otherwise', () => {
    expect(css).toMatch(
      /@media \(min-width: 1100px\) \{\s*\.hd-detail:not\(\[data-held='phone'\]\) \.hd-detail__split \{[^}]*grid-template-columns:\s*minmax\(0, 6fr\) minmax\(0, 5fr\)/,
    );
    // The one row is the body's height, so a context column can scroll inside
    // itself rather than pushing the dial off the panel.
    expect(css).toMatch(
      /\.hd-detail:not\(\[data-held='phone'\]\) \.hd-detail__split \{[^}]*grid-template-rows:\s*minmax\(0, 1fr\)/,
    );
  });

  it('the header is one row at the touch floor with the state as a chip', () => {
    expect(block('.hd-detail__header {')).toContain('min-height: var(--hd-touch-min)');
    const chip = block('.hd-detail__sub {');
    expect(chip).toMatch(/border-radius: (999px|var\(--hd-radius-pill, 999px\))/);
    expect(chip).toContain('font-variant-numeric: tabular-nums');
  });

  it('the sheet’s controls stand at the artifact’s sizes: 60px tracks, 78px .pri', () => {
    expect(block('.hd-entity .hd-controls .hd-slider--horizontal {'))
      .toMatch(/height:\s*max\(calc\(60px \* var\(--hd-scale\)\), var\(--hd-touch-min\)\)/);
    const pri = block('.hd-btn--pri {');
    expect(pri).toMatch(/width:\s*max\(calc\(78px \* var\(--hd-scale\)\), var\(--hd-touch-min\)\)/);
    expect(pri).toContain('color: var(--hd-accent-ink)');
    // The dial's rim is the track made round: 11% of the diameter, the
    // artifact's 78% hole.
    expect(block('.hd-ring {')).toMatch(/--ring-thickness:\s*11%/);
    // A media room's volume bar stands on the touch floor (it was 36px).
    expect(block('.hd-room__volume {')).toContain('height: var(--hd-touch-min)');
  });

  it('history bands carry their words and a legend, and the fold hides when empty', () => {
    expect(bare).toContain('.hd-history__labels {');
    expect(bare).toContain('.hd-history__legend {');
    expect(block('.hd-entity__details > summary[data-count]::after'))
      .toContain('content: attr(data-count)');
  });
});

describe('the rest gate (the kitchen at rest, 2026-09-15)', () => {
  /* MEASURED: four weather-glyph animations ran under the opaque ambient face
   * at 60fps on the main thread (BeginMainFrame/Commit ~180/s, the renderer
   * 20-28% of a core and the GPU 13% for seven hours), the dock's progress
   * line glided, the strip's clock repainted on the minute — all for a
   * picture nobody could see, and all keeping the swapchain rotating, which
   * is what let the resting clock's stale minute come back. The gate hangs
   * off `data-saver`, stamped on the mount for every face; `hd-has-idle` is
   * ambient-only and must stay so (the dock rides the clock and photo savers,
   * pinned above). */

  /** A selector's own declaration block, from the comment-free sheet. The
   *  selector must be followed by `,` or `{`, so `.hd-canvas` finds the
   *  visibility rule and not the `.hd-canvas *` one. */
  function rule(selector) {
    const escaped = selector.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    const match = bare.match(new RegExp(`${escaped}\\s*[,{]`));
    expect(match, `selector not found: ${selector}`).not.toBeNull();
    const open = bare.indexOf('{', match.index);
    return bare.slice(open + 1, bare.indexOf('}', open));
  }

  it('hides the board and the backdrop under every opaque face, keeping their boxes', () => {
    expect(rule(".hd-root[data-saver]:not([data-rest='window']) .hd-canvas")).toContain('visibility: hidden');
    expect(rule(".hd-root[data-saver]:not([data-rest='window']) .hd-backdrop")).toContain('visibility: hidden');
  });

  it('keeps the board on the glass under the window face, which is a clear pane over it', () => {
    // Hidden, the window panels rested on a bare dark ground (recorded,
    // staging, 2026-10-28): the window IS the resting screen.
    expect(rule('.hd-root[data-saver] .hd-canvas')).not.toContain('visibility');
    expect(rule('.hd-screensaver--window')).toContain('background: transparent');
  });

  it('silences transitions under the canvas, and does not pause its entrances', () => {
    // A state batch under the saver would otherwise glide a value or a ring
    // for a second — a commit a frame for nobody. But `hd-card-in` must run
    // to its end invisibly, so the renderer can stamp the card settled on
    // animationend; paused, a board remounted under the saver would replay
    // every entrance at wake.
    const everything = rule('.hd-root[data-saver] .hd-canvas *');
    expect(everything).toContain('transition: none');
    expect(everything).not.toContain('animation-play-state');
    expect(everything).not.toMatch(/animation\s*:/);
  });

  it('pauses the weather glyphs by name, and the dock line has no CSS motion to silence', () => {
    expect(rule('.hd-root[data-saver] .hd-wx *')).toContain('animation-play-state: paused');
    // The dock's line is driven from script (core/progress.js) and stands
    // still at rest because nowplaying.js pauses the driver (pinned in
    // nowplaying.test.js, "stands still while the panel rests"); the sheet
    // must not give it a transition or an animation of its own to run.
    expect(rule('.hd-dock__bar i')).not.toMatch(/(?:transition|animation)\s*:/);
  });

  it('the forecast glyphs are still — four 18px suns are not worth a core', () => {
    expect(rule('.hd-weather__period-icon .hd-wx *')).toContain('animation: none');
  });

  it('the people row is styled under the class the markup uses', () => {
    // ambient.js renders `.hd-ambient__people`; the sheet styled `__who`,
    // so the chips laid out unstyled on every wall.
    expect(rule('.hd-ambient__people')).toContain('display: flex');
    expect(bare).not.toContain('.hd-ambient__who');
  });

  it('the drift glides over six seconds', () => {
    // ±24px over 6s is ~12px/s at the peak of the ease — below what the eye
    // catches from across a kitchen; the same hop over 3s was a twitch.
    expect(rule('.hd-ambient__wrap')).toMatch(/transition: transform 6s/);
  });

  /* The census. Every rule in the sheet whose animation runs forever is
   * either on a saver face (it IS the resting picture) or named in a
   * `[data-saver]` pause rule. A future `infinite` that escapes both is a
   * main-thread frame a second under the saver, and this fails on it.
   * `rulesOf` is at module scope — the tile contract's anchoring ratchet
   * censuses the same rule list. */
  const FOREVER = /(?:animation(?:-name)?\s*:[^;]*\binfinite\b|animation-iteration-count\s*:\s*infinite)/;
  const SAVER_FACE = /\.hd-(?:screensaver|ambient|night|photoframe)\b/;
  const GATE = '.hd-root[data-saver]';

  it('every infinite animation is on a saver face or paused by the gate', () => {
    const rules = rulesOf(bare);
    const forever = rules.filter((r) => FOREVER.test(r.body));
    // The census as measured; a smaller count means the parser lost rules.
    expect(forever.length).toBeGreaterThanOrEqual(7);

    const paused = rules
      .filter((r) => r.selector.includes(GATE) && /animation-play-state\s*:\s*paused/.test(r.body))
      .flatMap((r) => r.selector.split(',').map((s) => s.trim()))
      .filter((s) => s.startsWith(GATE))
      .map((s) => s.slice(GATE.length).trim());

    /* `.hd-wx *` covers `.hd-wx__rays`: a BEM element lives inside its block,
     * which is the one structural fact a stylesheet test can lean on. */
    /* So does `.hd-edgelight` for `.hd-edgelight[data-state='listening']`: the
     * same element in one more state. The pause still wins there, because the
     * gate's prefix (two classes' worth) outweighs the one attribute the state
     * rule adds, so its `animation` shorthand cannot reset the play state. */
    const covered = (selector) => paused.some((p) => {
      if (p === selector) return true;
      // A pseudo-element is another box: its animation is its own.
      const rest = selector.slice(p.length);
      if (selector.startsWith(p) && /^(?:\[|:)/.test(rest) && !/[ >+~]|::/.test(rest)) return true;
      if (!p.endsWith(' *')) return false;
      const scope = p.slice(0, -2);
      return selector.startsWith(scope) && /^(?:__| |\.|:|\[|>)/.test(selector.slice(scope.length));
    });

    for (const r of forever) {
      for (const selector of r.selector.split(',').map((s) => s.trim())) {
        expect(
          SAVER_FACE.test(selector) || covered(selector),
          `${selector} runs forever under the saver — pause it under ${GATE}`,
        ).toBe(true);
      }
    }
  });
});

/* The tile contract (2026-09-25), the half of it the stylesheet owns.
 *
 * Five mechanisms replace seventeen; these are the pins that keep the
 * stylesheet's share of them true while the batches migrate the widgets one
 * at a time. Nothing here re-cuts a rule: A1 is pixel-neutral by
 * construction, and the matrix's dump diff proves it.
 */
describe('the tile contract: one container, one foot, one hidden vocabulary', () => {
  /* Every rule whose selector is the bare `.hd-tile`, wherever it was
   * written. Not `block('.hd-tile {')`: that helper returns the FIRST
   * occurrence in the concatenated sheet, which is `tile/design-language.css`
   * (imported one line ahead of `tile/base.css`) — so a pin written through
   * it would read a block that has nothing to do with the contract and would
   * pass or fail for the wrong reason. */
  const tileRootRules = rulesOf(bare)
    .filter((r) => r.selector.split(',').map((s) => s.trim()).includes('.hd-tile'));

  it('every createTile root is a named size container, and the type is the tile\'s, not the sheet\'s', () => {
    // The NAME belongs to the sheet, because the prominent sensor swaps its
    // own at update time and an inline name would beat it. The TYPE belongs
    // to `createTile`, because a `container-type` here would also reach the
    // five hand-rolled roots (navigation, energy, media-center, music,
    // recipes) that never came through it — and a newly size-contained box
    // changes what their `cqw` caps resolve against and contributes nothing
    // to a `minmax()` row that is only `min-height` tall. Batch 2 brings
    // those roots in; this split is what is neutral until then.
    expect(tileRootRules.length).toBeGreaterThan(0);
    expect(tileRootRules.some((r) => /container-name:\s*hd-tile\b/.test(r.body))).toBe(true);
    expect(tileRootRules.filter((r) => /container-type/.test(r.body))).toEqual([]);
  });

  it('no tile opts out of containment', () => {
    // The exemption list is empty, and this records the census that says it
    // can be: the only `position: fixed` under a tile is the camera ROOT
    // itself (runtime/css/widgets/camera.css) — containment binds
    // descendants, so a fixed root traps nothing, and no descendant of any
    // tile is fixed or sticky (`.hd-detail` is mounted on document.body,
    // outside the canvas). A widget that needs out must be argued for here.
    const rules = rulesOf(bare).filter((r) => /\.hd-tile/.test(r.selector));
    const optOuts = rules
      .filter((r) => /container-type\s*:\s*normal|container\s*:\s*none/.test(r.body))
      .map((r) => r.selector);
    expect(optOuts).toEqual([]);
  });

  it('every container-relative type ladder on a migrated root is bounded at both ends', () => {
    /* C1 re-pointed two live `cqw` ladders at a different container.
     * `.hd-recipe__name`'s `2.6cqw` used to resolve against whatever the
     * nearest size container was; `hd-recipewin` is declared now, so it
     * resolves against the recipes CARD — and on a narrow card that is a
     * much smaller number. The same is true of `.hd-musicstart__title`.
     *
     * The pixel cannot be pinned here: the recipes detail face needs a
     * recipe, and the fixture backend answers its browse call with 503, so
     * an assertion on the rendered size would be a test that never runs.
     * The invariant can be. A `cqw` inside a `clamp()`/`min()` with an
     * absolute bound cannot move type by an unbounded amount however the
     * container is re-pointed, which is the only property that made the
     * re-targeting safe. Both ladders already have it; this is what keeps
     * the next one from shipping without.
     *
     * Census reported: a pattern that matched nothing would pass. */
    const pageCss = runtimeCssSegments()
      .filter((segment) => segment.file.includes('/pages/'))
      .map((segment) => segment.text).join('\n')
      .replace(/\/\*[\s\S]*?\*\//g, '');
    const ladders = [...pageCss.matchAll(/[^;{}]*\b[\d.]+cq[wh]\b[^;{}]*/g)].map((m) => m[0].trim());
    expect(ladders.length, 'no container-relative ladder found — the pattern stopped matching')
      .toBeGreaterThanOrEqual(2);
    const unbounded = ladders.filter((one) => !/\b(clamp|min)\(/.test(one));
    expect(unbounded, 'a cqw that re-points with its container must be bounded by an absolute size')
      .toEqual([]);
  });

  it('no sheet argues with createTile about the container TYPE — only the name is the sheet\'s', () => {
    /* The census above filters on `.hd-tile` IN THE SELECTOR, so the five
     * roots C1 migrated were never examined: `.hd-musiccard`,
     * `.hd-recipeshost`, `.hd-mc`, `.hd-tile--nav` and `.hd-tile--energy`
     * are tile roots whose own class is what the sheet names them by.
     * `.hd-musiccard` asked for `container: hd-musicwin / inline-size` and
     * had been silently overruled since C1, because `createTile` sets
     * `container-type: size` INLINE and an inline declaration beats every
     * stylesheet. A rule that asserts what the cascade has already thrown
     * away is worse than no rule: the comment above it explained a
     * protection the card did not have.
     *
     * The split, stated once: the TYPE is the tile's and comes from
     * `createTile`; the NAME is the sheet's and comes from nowhere else.
     * That is also why the shorthand is banned rather than discouraged — it
     * sets both, its type loses, and its name is the half nothing else
     * supplies. */
    const roots = ['.hd-musiccard', '.hd-recipeshost', '.hd-mc', '.hd-tile--nav', '.hd-tile--energy'];
    const named = [];
    for (const root of roots) {
      const declared = rulesOf(bare)
        .filter((r) => r.selector.split(',').some((one) => one.trim() === root))
        .map((r) => r.body)
        .join('\n');
      expect(declared, `${root} must not set a container TYPE`)
        .not.toMatch(/container-type\s*:|container\s*:\s*[^;]*\//);
      if (/container-name\s*:/.test(declared)) named.push(root);
    }
    // The census: two of the five carry a name, and a `cqw` ladder depends on
    // each. A drop to zero means this stopped matching, not that the names
    // went away.
    expect(named).toEqual(['.hd-musiccard', '.hd-recipeshost', '.hd-tile--nav']);
  });

  it('the foot slot has a fixed per-rung height', () => {
    // Fixed, and reserved whenever the slot exists: that is what "siblings
    // align by construction" means. No `:empty { display: none }` — a foot
    // that collapses when empty aligns nothing, and a widget with nothing to
    // put there simply never asks `createTile` for one.
    const foot = block('.hd-tile__foot {');
    expect(foot).toContain('height: var(--hd-tile-foot)');
    expect(foot).toContain('margin-top: auto');
    expect(tileRootRules.some((r) => /--hd-tile-foot/.test(r.body))).toBe(true);
    for (const rung of ['strip', 'tall', 'hero']) {
      expect(bare).toMatch(new RegExp(`\\.hd-tile\\[data-rung='${rung}'\\][^{]*\\{[^}]*--hd-tile-foot:\\s*var\\(--hd-control-`));
    }
    // The promise changed in batch 3: the foot holds a CONTROL row, so it is
    // never shorter than the touch floor. Every --hd-control-* is
    // max(var(--hd-touch-min), …) — parts/tokens.css:24-27.
    expect(tileRootRules.some((r) => /--hd-tile-foot:\s*var\(--hd-control-/.test(r.body))).toBe(true);
  });

  it('a widget that puts a control in the slot sizes the slot from that control', () => {
    /* The ladder above is the general floor; it is not a promise that every
     * control fits. The timer puts the instrument PRIMARIES in its foot, and
     * those are taller than `--hd-control-md` on every profile — 64px against
     * 52px on a wall. Shipped without this, a running timer overflowed its
     * own foot by 6px, the pass could not converge (`onMinimal` hides the
     * body, never the foot) and the kitchen's card stood at `minimal` with
     * its countdown at 0x0. A slot shorter than the control it holds is not
     * a slot.
     *
     * The two expressions are held EQUAL here rather than merely compatible,
     * because the failure mode is drift: whoever changes the primaries' box
     * has to change the slot in the same edit. */
    const primaries = block('.hd-inst__pris .hd-iconbtn {');
    expect(primaries).toContain('clamp(var(--hd-touch-min), calc(64px * var(--hd-scale)), calc(78px * var(--hd-scale)))');
    // clamp(A, B, C) IS max(A, min(B, C)), and 64px*s never exceeds 78px*s.
    const timerFoot = rulesOf(bare).filter(
      (r) => r.selector.split(',').map((x) => x.trim()).includes('.hd-tile--timer[data-rung]'),
    );
    expect(timerFoot.length).toBe(1);
    expect(timerFoot[0].body.replace(/\s+/g, ' ')).toContain(
      '--hd-tile-foot: max(var(--hd-touch-min), calc(64px * var(--hd-scale)))',
    );
  });

  /* The anchoring ratchet.
   *
   * `[hidden]` is widget intent and `.hd-shed` is fit outcome, and a
   * selector that anchors a foot or stands a container down has to name
   * BOTH — a card the fit pass touched otherwise loses its anchoring, which
   * is how the media idle face came unstuck on the bedroom wall.
   *
   * These are the offenders as they stand today, each retired by a named
   * batch. Rewriting one here would move the media idle face on live boards,
   * so the list is a ratchet instead: a fixed selector must be struck off,
   * and a NEW offender fails this test.
   */
  const LEGACY_ANCHORS = [
    '.hd-datetime > :not([hidden])',                        // inputs, batch 4
    '.hd-selectwrap > :not([hidden])',                      // inputs, batch 4
    '.hd-selectwrap:has(> .hd-select:not([hidden]))::after', // inputs, batch 4
    '.hd-sensor > :not([hidden])',                          // sensor, batch 4
    '.hd-sensor:not(:has(> :not([hidden])))',               // sensor, batch 4
    '.hd-textinput > :not([hidden])',                       // inputs, batch 4
    '.hd-tile--media.is-idle .hd-media > :not([hidden])',   // media, batch 1b (D3)
    '.hd-tile--media.is-off .hd-media > :not([hidden])',    // media, batch 1b (D3)
    '.hd-tile--sensor.has-spark .hd-sensor:has(> :not([hidden]))', // sensor, batch 4
  ];

  it('foot anchoring and stand-downs name both hidden vocabularies', () => {
    const offenders = new Set();
    for (const r of rulesOf(bare)) {
      const anchors = /margin-top\s*:\s*auto/.test(r.body);
      for (const selector of r.selector.split(',').map((x) => x.trim())) {
        if (!selector.includes(':not([hidden])')) continue;
        // An anchor (it decides where the foot sits) or a stand-down (it
        // decides whether the container shows at all).
        if (!anchors && !selector.includes(':has(')) continue;
        if (selector.includes(':not(.hd-shed)')) continue;
        offenders.add(selector);
      }
    }
    expect([...offenders].sort()).toEqual(LEGACY_ANCHORS);
    // A parser that lost rules would report an empty list and pass.
    expect(LEGACY_ANCHORS.length).toBeGreaterThanOrEqual(7);
  });

  /* The widget half of the sheet, comment-stripped, with its denominator
   * named.
   *
   * `/css/widgets/` ALONE is not the widget half: the fan's rules, the
   * timer's foot and the thermostat's live in `/css/detail/`, so a census
   * filtered on `widgets/` excluded three of the four instruments this
   * contract is about and would have passed a `data-shape` rule written in
   * any of them. The tile ladder (`/css/tile/`) and the chrome are out of
   * scope on purpose: they MAY stamp and read these attributes. */
  const widgetCssCensus = () => {
    const segments = runtimeCssSegments().filter(
      (segment) => segment.file.includes('/css/widgets/') || segment.file.includes('/css/detail/'),
    );
    const text = segments.map((segment) => segment.text).join('')
      .replace(/\/\*[\s\S]*?\*\//g, '');
    return { segments, text };
  };

  it('the widget census covers the widgets it claims to', () => {
    // A filter that matched nothing would pass both guards below in silence.
    const { segments, text } = widgetCssCensus();
    expect(segments.length).toBeGreaterThan(40);
    // One rule from each of the two directories, so neither half can drop out.
    expect(text).toContain(".hd-tile--group[data-rung='strip']");   // widgets/group.css
    expect(text).toContain(".hd-tile--fan[data-rung='strip']");     // detail/thermostat.css
  });

  it('no widget rule selects on the pad tier', () => {
    // `data-pad` is the density algebra's word (wall|mid|small) and belongs
    // to the tile ladder and the chrome, never to a widget: composition is a
    // function of the RUNG. `data-tight` is still written and still read by
    // tile/tight.css until batch 4 re-cuts those rules.
    expect(widgetCssCensus().text).not.toContain('[data-pad');
  });

  it('no widget rule selects on the shape bit', () => {
    /* `data-shape` is w/h >= 2 (core/rung.js:34) and the band moves h, so it
     * is NOT dock-invariant. Re-derived from batch 3's run: on
     * bedroom/bedroom b_lights, b_stat, b_weather and b_media all go
     * 2.064 -> 1.871 and b_fan 2.136 -> 1.921; on desk/house dh_stat goes
     * 2.026 -> 1.544; on desk/cameras all six cameras go 2.054 -> 1.609; on
     * livingroom/cameras all four go 2.208 -> 1.940 and on livingroom/home
     * t_camera 2.221 -> 1.950. Seventeen live tiles change shape when the
     * music stops. Composition keyed on it is a face flip by construction.
     * Contract §4 names it for people, map and thermostat; batch 3's
     * thermostat rung is keyed on the HEIGHT rung instead, and whoever
     * adopts it next owes a shape-margin invariant first.
     *
     * The two VALUES the partition writes, not the bare attribute name: the
     * `Level` part already draws `[data-part='level'][data-shape='track']`,
     * which is a different vocabulary on a different subject, and a widget
     * that consumes that part must not trip a guard about the rung. */
    const { text } = widgetCssCensus();
    for (const value of ["[data-shape='squat'", "[data-shape='square'", '[data-shape=squat', '[data-shape=square']) {
      expect(text).not.toContain(value);
    }
  });
});

/* D1 — the band, and the census that keeps the saver quiet.
 *
 * The reservation is two registered custom properties with one owner (the
 * reserve in `runtime/index.js`) and one transition, on the canvas, so the
 * board makes room by moving rather than by jumping. These pins are the
 * stylesheet's half: registered, transitioned, and stilled everywhere the
 * panel says motion is off.
 */
describe('the canvas moves for the keyboard alone, and stops where the panel says motion stops', () => {
  it('the canvas transitions the keyboard lift and nothing else', () => {
    /* The board's own `.hd-canvas` block, by file. Not `block('.hd-canvas
     * {')`: that helper takes the first occurrence of the string in the
     * concatenated sheet, which is bloom's `:root[data-face='bloom']
     * .hd-canvas {` — a different rule entirely. */
    const file = runtimeCssSegments().find((segment) => segment.file.endsWith('board/canvas.css')).text;
    const start = file.indexOf('\n.hd-canvas {');
    const canvas = file.slice(start, file.indexOf('\n}', start));
    expect(canvas).toMatch(/transition:\s*transform 220ms cubic-bezier\(0\.16, 1, 0\.3, 1\)/);
    // The band it used to glide is gone with the reservation.
    expect(bare).not.toMatch(/--hd-dock-h(?![a-z])/);
    expect(bare).not.toContain('@property --hd-dock-gap');
    // And keyboard.css does not declare one: two `transition`s on one
    // element is the second one winning silently.
    const keyboard = runtimeCssSegments().find((segment) => segment.file.endsWith('chrome/keyboard.css'));
    expect(keyboard.text).not.toMatch(/\.hd-canvas\s*\{[^}]*transition/);
  });

  it('the canvas is instant on the low tier, under reduced motion, and under the saver', () => {
    expect(bare).toContain("[data-tier='low'] .hd-canvas { transition: none");
    expect(bare).toContain('.hd-root[data-saver] .hd-canvas { transition: none !important');
    // The two blankets that already existed, pinned rather than duplicated.
    // The low tier's by property (tokens/tiers.css says why: a duration on every element taxed each restyle).
    expect(bare).toMatch(/\[data-tier='low'\] \*\s*\{[^}]*transition-property:\s*none\s*!important/);
    expect(bare).toMatch(/prefers-reduced-motion: reduce\)\s*\{[^}]*transition-duration:\s*0\.01ms\s*!important/);
  });

  /* The D6 transition census.
   *
   * The saver's gate is `.hd-root[data-saver] .hd-canvas *`, which is
   * DESCENDANTS of the board. Everything that floats outside it — the
   * canvas itself, the bar, the toasts, the detail screen, the keyboard —
   * escapes, and each escapee is a compositor commit per frame behind a
   * resting screen. The canvas's own transition had escaped since the
   * keyboard lift landed.
   *
   * A file-based split is rejected: motion.css mixes inside and outside
   * rules in one file. The leftmost compound is what says where a rule
   * lives, so OUTSIDE_ROOTS is the list of chrome roots — and a NEW chrome
   * root has to be added to it or its rules are invisible here.
   */
  const OUTSIDE_ROOTS = /^\.hd-(?:canvas|root|dock|dockwrap|toasts?|status|detail|backdrop|kbd|reactive|transport|member)(?:__|--|\b)/;
  /* The generic controls, which the leftmost compound CANNOT classify: a
   * widget builds them inside the canvas (already stilled by `.hd-canvas *`)
   * and the detail screen and the bar build them outside it —
   * detail/controls.js:124 and group.js:355 (`hd-btn`), detail/light.js:264
   * (`hd-input`), nowplaying.js:337/:430 (`hd-iconbtn`). Classifying them by
   * their name would have called them board rules and let the detail
   * screen's copies transition behind a resting screen, so they are named. */
  const GENERIC_CONTROLS = /^\.hd-(?:btn|iconbtn|input|select|tabs__tab)(?:__|--|\b)/;
  const SAVER_FACE = /\.hd-(?:screensaver|ambient|night|photoframe)\b/;
  /* Two gates, because the saver's attribute lands on the MOUNT POINT
   * (screensaver.js:480 → `<main class="hd-root">`) and half the chrome is
   * a sibling of it on `document.body`. `.hd-root[data-saver] X` reaches
   * only what is inside the board; `body:has(.hd-root[data-saver]) X`
   * reaches the document. Both count as gated here; the reachability test
   * below is what says whether a given spelling can match anything. */
  const GATES = ['.hd-root[data-saver]', 'body:has(.hd-root[data-saver])'];

  /** Every selector the saver gate stills, with its gate prefix stripped. */
  const gatedSelectors = (rules) => rules
    .filter((r) => GATES.some((g) => r.selector.includes(g)) && /transition:\s*none/.test(r.body))
    .flatMap((r) => r.selector.split(',').map((s) => s.trim()))
    .map((s) => {
      const gate = GATES.find((g) => s.startsWith(g));
      return gate ? s.slice(gate.length).trim() : null;
    })
    .filter(Boolean);

  it('every transition outside the board is stilled by the saver gate', () => {
    const rules = rulesOf(bare);
    const paused = gatedSelectors(rules);
    /* The FOREVER census's own helper, lifted here verbatim: an exact match,
     * or a ` *` scope that covers a BEM element of the same block. */
    /* So does `.hd-edgelight` for `.hd-edgelight[data-state='listening']`: the
     * same element in one more state. The pause still wins there, because the
     * gate's prefix (two classes' worth) outweighs the one attribute the state
     * rule adds, so its `animation` shorthand cannot reset the play state. */
    const covered = (selector) => paused.some((p) => {
      if (p === selector) return true;
      // A pseudo-element is another box: its animation is its own.
      const rest = selector.slice(p.length);
      if (selector.startsWith(p) && /^(?:\[|:)/.test(rest) && !/[ >+~]|::/.test(rest)) return true;
      if (!p.endsWith(' *')) return false;
      const scope = p.slice(0, -2);
      return selector.startsWith(scope) && /^(?:__| |\.|:|\[|>)/.test(selector.slice(scope.length));
    });

    const escapees = [];
    let examined = 0;
    for (const r of rules) {
      const declared = r.body.match(/transition(?:-property|-duration)?\s*:\s*([^;]+)/);
      if (!declared) continue;
      if (/^(?:none|0s|0ms|0\.01ms)\b/.test(declared[1].trim())) continue;
      for (const selector of r.selector.split(',').map((x) => x.trim())) {
        const leftmost = selector.split(/[ >+~]/)[0];
        if (!OUTSIDE_ROOTS.test(leftmost) && !GENERIC_CONTROLS.test(leftmost)) continue;
        examined += 1;
        if (SAVER_FACE.test(selector) || covered(selector)) continue;
        escapees.push(selector);
      }
    }
    expect([...new Set(escapees)].sort(), 'transitions outside the board that the saver never stills')
      .toEqual([]);
    // A parser that lost rules, or a root list that stopped matching, would
    // report nothing and pass.
    expect(examined, `the census examined ${examined} rules outside the board`)
      .toBeGreaterThanOrEqual(5);
  });

  /* The other half of D6, and the one the first spelling needed.
   *
   * The census above compares selector TEXT: a gate rule whose selector can
   * never match a real tree still reads as coverage. Seven of the eight
   * escapees shipped that way — `.hd-root[data-saver] .hd-detail__back`
   * cannot reach a detail screen that `document.body` owns. So build the
   * chrome where the code actually mounts it and require every gate
   * selector to hit something. A dead gate now fails here instead of
   * passing there.
   *
   * The tree below is a transcription, not an invention: every node names
   * the line that creates it.
   */
  const SAVER_TREE = `
    <main class="hd-root" data-saver="night">           <!-- index.html:21 -->
      <div class="hd-backdrop"></div>
      <div class="hd-canvas" data-held>                 <!-- renderer.js mount -->
        <div class="hd-surface"><div class="hd-tile">
          <button class="hd-btn"></button>              <!-- widget controls -->
          <input class="hd-input" />
          <select class="hd-select"></select>
          <button class="hd-tabs__tab"></button>        <!-- system.js:592 -->
          <!-- The shared parts, which any widget may compose (src/parts/).
               They are transcriptions like everything else here: the ring's
               sweep is an SVG circle classed hd-dial__fill (parts/ring.js:85).
               A part gated under the saver but absent from this tree would
               pass the census while stilling nothing on the glass. -->
          <div class="hd-dial" data-part="ring"><svg><circle class="hd-dial__fill"></circle></svg></div>
        </div></div>
      </div>
      <div class="hd-dockwrap"><div class="hd-dock">    <!-- index.js:429 -->
        <button class="hd-iconbtn hd-dock__play"></button>
        <div class="hd-dock__bar"><i></i></div>
      </div></div>
      <div class="hd-status"></div>
      <div class="hd-toasts"></div>
    </main>
    <div class="hd-detail">                             <!-- screen.js:255, on BODY -->
      <button class="hd-btn hd-detail__back"></button>
      <div class="hd-member"><span class="hd-member__dot"></span>
        <span class="hd-member__name"></span></div>
      <button class="hd-transport__btn"></button>
      <input class="hd-fxfilter hd-input" />
    </div>
    <div class="hd-kbd">                                <!-- keyboard.js:201, on BODY -->
      <button class="hd-kbd__key"></button>
    </div>`;

  it('every saver gate selector can match the tree the runtime actually builds', () => {
    const rules = rulesOf(bare);
    const gated = rules
      .filter((r) => GATES.some((g) => r.selector.includes(g)) && /transition:\s*none/.test(r.body))
      .flatMap((r) => r.selector.split(',').map((x) => x.trim()))
      .filter((x) => GATES.some((g) => x.startsWith(g)));

    const saved = document.body.innerHTML;
    try {
      document.body.innerHTML = SAVER_TREE;
      const dead = gated.filter((sel) => document.querySelector(sel) === null);
      expect(dead, 'saver gate selectors that cannot match the runtime tree').toEqual([]);
      // And the fixture is not vacuously empty.
      expect(gated.length, 'gated selectors censused for reachability')
        .toBeGreaterThanOrEqual(12);
    } finally {
      document.body.innerHTML = saved;
    }
  });
});
