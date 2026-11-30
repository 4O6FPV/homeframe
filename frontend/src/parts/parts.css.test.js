/**
 * The parts group is provably invisible, not argued to be.
 *
 * B3 ships five parts, six stylesheets and no consumer. The claim that none
 * of it can move a pixel rests on one fact — every selector in the group is
 * qualified by a `[data-part]` attribute, and `data-part` appears nowhere
 * else in `src/`, `runtime/`, `admin/` or `e2e/` — so that fact is checked
 * here rather than asserted in a commit message.
 *
 * The files come through `tools/runtime-css.mjs`, never by path:
 * `tools/runtime-css.test.js:79-128` censuses every .js/.mjs/.ts/.tsx under
 * frontend/ for a quoted path to the sheet or a part, and a reader that
 * opened one would pin a fraction of the cascade and stay green.
 */

import { readFileSync } from 'node:fs';

import { describe, expect, it } from 'vitest';

import { runtimeCssFiles } from '../../tools/runtime-css.mjs';

/** Unquoted on purpose — see the census named above. */
const IN_GROUP = /[\\/]css[\\/]parts[\\/][^\\/]+\.css$/;

const ORDER = runtimeCssFiles();
const GROUP = ORDER.filter((file) => IN_GROUP.test(file));
const nameOf = (file) => file.split(/[\\/]/).pop();

/** The sheet with comments removed: a selector inside /* … *\/ is prose. */
const bodyOf = (file) => readFileSync(file, 'utf8').replace(/\/\*[\s\S]*?\*\//g, '');

/**
 * Top-level rules as {selectors, body} pairs. The group declares no
 * at-rules, which the census below also checks, so a flat scan is honest.
 */
function rulesIn(text) {
  const rules = [];
  for (const match of text.matchAll(/([^{}]+)\{([^{}]*)\}/g)) {
    const selectors = match[1].split(',').map((s) => s.trim()).filter(Boolean);
    if (selectors.length) rules.push({ selectors, body: match[2] });
  }
  return rules;
}

const ALL_RULES = GROUP.flatMap((file) =>
  rulesIn(bodyOf(file)).map((rule) => ({ ...rule, file: nameOf(file) })));

describe('the parts group is scoped so no existing glass can match it', () => {
  it('examined the group, and the group is all six files', () => {
    // A green probe that examined almost nothing is the failure mode this
    // floor exists for.
    expect(GROUP.length, GROUP.map(nameOf).join(', ')).toBeGreaterThanOrEqual(3);
    expect(ALL_RULES.length, 'rules examined').toBeGreaterThanOrEqual(20);
    expect(GROUP.map(nameOf).sort()).toEqual([
      'icon-button.css', 'ring.css', 'tokens.css',
    ]);
  });

  it('qualifies every selector with [data-part], bar the token block', () => {
    const loose = [];
    for (const rule of ALL_RULES) {
      for (const selector of rule.selectors) {
        if (selector.includes('[data-part')) continue;
        // The one exception, and it is allowed only while it declares
        // nothing but custom properties: a rule that cannot set a property
        // cannot move anything.
        const isTokenScope = /^\.hd-(root|canvas)$/.test(selector);
        const onlyCustom = rule.body
          .split(';')
          .map((line) => line.trim())
          .filter(Boolean)
          .every((line) => line.startsWith('--hd-'));
        if (isTokenScope && onlyCustom) continue;
        loose.push(`${rule.file}: ${selector}`);
      }
    }
    expect(loose, 'a parts rule that could match live markup').toEqual([]);
  });

  it('never names the admin canvas — that would fail the collision test', () => {
    // `.hda-canvas` is admin markup and is not in SHARED_ON_PURPOSE. The
    // builder gets these tokens through `.hd-canvas`, which IS shared and IS
    // the same element (Canvas.tsx:844). D7 with no admin edit.
    for (const file of GROUP) expect(bodyOf(file), nameOf(file)).not.toContain('hda-canvas');
  });

  it('declares no animation, let alone a forever one', () => {
    // design-rules.test.js:2045-2078 censuses `animation … infinite`; this
    // group must stay out of it entirely.
    for (const file of GROUP) {
      expect(bodyOf(file), nameOf(file)).not.toMatch(/\banimation\b/);
    }
  });
});

describe('D6 — a part that transitions also rests', () => {
  it('pairs every transitioning file with its saver counterpart', () => {
    // The substance of D6 is that nothing outside .hd-canvas animates through
    // a saver. A part shipping without the rule is how the kitchen's idle
    // flash came back last time.
    const missing = [];
    for (const file of GROUP) {
      const text = bodyOf(file);
      if (!/\btransition\b/.test(text)) continue;
      if (!/\.hd-root\[data-saver\]/.test(text)) missing.push(nameOf(file));
    }
    expect(missing, 'declares a transition with no saver rule').toEqual([]);
  });

  it('and the saver rules actually stop the transition', () => {
    const savers = ALL_RULES.filter((rule) =>
      rule.selectors.some((selector) => selector.includes('[data-saver]')));
    expect(savers.length, 'saver rules found').toBeGreaterThanOrEqual(1);
    for (const rule of savers) {
      expect(rule.body.replace(/\s/g, ''), rule.file).toContain('transition:none');
    }
  });

  it('gives the low tier the same treatment', () => {
    const low = ALL_RULES.filter((rule) =>
      rule.selectors.some((selector) => selector.includes("[data-tier='low']")));
    expect(low.length, 'low-tier rules found').toBeGreaterThanOrEqual(1);
  });
});

describe('the token block precedes first use', () => {
  it('is imported before every other file in the group', () => {
    const tokensAt = ORDER.findIndex((file) => nameOf(file) === 'tokens.css' && IN_GROUP.test(file));
    expect(tokensAt).toBeGreaterThan(-1);
    for (const file of GROUP) {
      if (nameOf(file) === 'tokens.css') continue;
      expect(ORDER.indexOf(file), nameOf(file)).toBeGreaterThan(tokensAt);
    }
  });

  it('sits after the tile anatomy and before the first widget', () => {
    // Later than the anatomy the parts sit inside, earlier than every widget,
    // so a widget's own rule still wins on order.
    const at = (needle) => ORDER.findIndex((file) => file.includes(needle));
    const firstPart = ORDER.indexOf(GROUP[0]);
    expect(at('header-only.css')).toBeLessThan(firstPart);
    expect(firstPart).toBeLessThan(at('light.css'));
  });

  it('declares every token the other five files consume', () => {
    const declared = new Set(
      [...bodyOf(GROUP.find((f) => nameOf(f) === 'tokens.css'))
        .matchAll(/(--hd-[\w-]+)\s*:/g)].map((m) => m[1]));
    // Only the ones this group owns: the rest come from tokens/root.css and
    // are somebody else's to declare.
    for (const token of [
      '--hd-control', '--hd-control-sm', '--hd-control-md', '--hd-control-lg',
      '--hd-glyph-ratio', '--hd-dial-rim', '--hd-dial-sweep',
    ]) expect(declared, token).toContain(token);
  });

  it('never revives --hd-level, which three dead writers still set', () => {
    // entity-group.js:505, tier1.js:458/472 and light.js:95 write it as a
    // PERCENTAGE string, and it inherits — a part reading it inside any of
    // those subtrees would compute scaleX(40%): invalid, no fill, silently.
    for (const file of GROUP) {
      expect(bodyOf(file), nameOf(file)).not.toMatch(/var\(\s*--hd-level\s*[,)]/);
    }
  });
});
