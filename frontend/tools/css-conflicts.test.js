/**
 * The stylesheet may not grow new places where it disagrees with itself.
 *
 * `tools/css-conflicts.mjs` found a real bug on its first run — the
 * `.hd-group__member-fill` meter transitioning `height` while the widget
 * animates `width`, because a later rule at equal specificity listed it among
 * the vertical meters. That class of defect is invisible in review and silent
 * at runtime: two rules, one property, source order deciding.
 *
 * So the count is pinned. A new DEAD is always a mistake and fails outright. A
 * new FIGHT fails too, and the ones that exist today are listed by name rather
 * than counted, so clearing one cannot quietly make room for another.
 */
import { describe, expect, it } from 'vitest';

import { analyse } from './css-conflicts.mjs';

const report = analyse();

/* Every remaining fight, named.
 *
 * Empty, and staying that way is the point. The five that used to live here
 * — the minimal-tile icon size, the icon-button padding reset, the thermostat
 * readout floor, the critical-exline ink and the scene chip flex — were each
 * rewritten so the winning declaration is the only one made (each site now
 * carries a comment saying which rule owns the property). Adding an entry to
 * this list has to be a decision, not a leftover. */
const KNOWN_FIGHTS = [];

describe('the cascade does not fight itself', () => {
  it('declares no property twice in one rule', () => {
    /* The one genuinely unarguable case: the first declaration cannot ever
     * apply, so it is either a mistake or a leftover.
     *
     * `--hd-scrim` used to be a standing exception here — declared twice, once
     * theme-aware and once hardcoded black, with the black one winning purely
     * on source order. It was left listed because whichever won changed every
     * modal on the light theme, so it wanted a decision rather than a guess.
     * The decision was made ("always black"), the theme-aware declaration is
     * gone, and its two siblings `--hd-scrim-strong` and `--hd-scrim-heavy`
     * were only ever hardcoded — so all three now agree. No exceptions left. */
    expect(
      report.dead.map((entry) => `${entry.sel} { ${entry.prop} } line ${entry.line}`),
      'a property set twice in one rule is never a technique',
    ).toEqual([]);
  });

  it('adds no new place where source order decides the answer', () => {
    const seen = report.fights.map((fight) => `${fight.sel} { ${fight.prop} }`);
    expect(seen.sort()).toEqual([...KNOWN_FIGHTS].sort());
  });

  it('still knows how to find one, so a green run means something', () => {
    /* A pinned count is only worth having if the thing doing the counting still
     * works. This is the same guard board-fit carries: break it on purpose and
     * insist it notices. */
    const planted = analyse({
      css: `.a { color: red; color: blue; }
            .b { margin: 0 }
            .b { margin: 4px }`,
    });
    // `.a` is DEAD and only DEAD: one rule, so nothing raced it.
    expect(planted.dead.map((d) => d.prop)).toEqual(['color']);
    expect(planted.fights.map((f) => `${f.sel} { ${f.prop} }`)).toEqual(['.b { margin }']);
  });
});
