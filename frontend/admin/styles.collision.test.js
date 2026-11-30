/**
 * Admin and runtime share one class namespace.
 *
 * Plain JavaScript rather than TypeScript: it reads two stylesheets off disk,
 * which needs Node's own modules, and pulling in `@types/node` for one test
 * would put Node's globals in scope for every browser file in the project.
 *
 * The builder loads `runtime.css` so its canvas can render real widgets, which
 * means every class the admin invents lives in the same global namespace as
 * every class a widget uses. Reusing a name does not error — it silently
 * applies somebody else's rules, and the symptom is always geometric and always
 * confusing.
 *
 * It has happened twice:
 *
 *   - `.hd-status` was the runtime's connection pill (`position: fixed`), and
 *     reusing it for the panel's summary strip rendered a 166×1080 lozenge down
 *     the middle of the dashboard.
 *   - `.hd-group__count` was the entity-group tile's percentage readout
 *     (`position: absolute; top: -46px`), and reusing it put the group editor's
 *     entity count forty-six pixels above its own row.
 *
 * Both took a DOM probe to find, because the markup was right and the CSS was
 * right — they just belonged to different components. So this test reads both
 * stylesheets and fails on any class defined in both.
 *
 * Shared classes are legitimate — the admin deliberately renders widgets — so
 * the ones that are genuinely shared are listed rather than guessed at. Adding
 * to that list is a decision; colliding by accident is not.
 */

import { readdirSync, readFileSync, statSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join, resolve } from 'node:path';

import { describe, expect, it } from 'vitest';

import { readRuntimeCss } from '../tools/runtime-css.mjs';

const here = dirname(fileURLToPath(import.meta.url));

/**
 * Classes both stylesheets style on purpose.
 *
 * These are widget-facing: the builder canvas renders real tiles, and the admin
 * adds its own rules on top for the editing chrome around them.
 */
const SHARED_ON_PURPOSE = new Set([
  // Widget-facing: the builder canvas renders real tiles, and `WidgetHost`
  // paints a broken one in the runtime's own voice when a widget fails.
  'hd-tile',
  'hd-tile--broken',
  'hd-widget',
  'hd-canvas',
  'hd-surface',
  // The admin's own controls are `ad-*` now (styles/primitives.css), so the
  // old shared-primitive list — `hd-btn`, `hd-input`, `hd-field`… — is gone
  // with the `!important` overrides it needed. Anything that reappears here is
  // a collision, not a share.
]);

/**
 * Every stylesheet the admin owns. `styles.css` is the entry and is now mostly
 * `@import`s — the rules live in `tokens.css` and `styles/*.css` — so reading
 * the entry alone would find almost nothing and pass by finding nothing.
 */
function adminStylesheets() {
  const out = [resolve(here, 'styles.css'), resolve(here, 'tokens.css')];
  const dir = resolve(here, 'styles');
  for (const name of readdirSync(dir)) {
    if (name.endsWith('.css')) out.push(join(dir, name));
  }
  return out;
}

function classesIn(path) {
  return classesOf(readFileSync(path, 'utf8'));
}

/**
 * The runtime's classes, from the whole sheet. Its entry is an @import index
 * now, and reading that one file would find no class at all — which the
 * non-emptiness tripwire below exists to catch, but only after the fact.
 */
function runtimeClasses() {
  return classesOf(readRuntimeCss());
}

function classesOf(css) {
  // Selector text only: a class inside a string or a comment is not a rule.
  const withoutComments = css.replace(/\/\*[\s\S]*?\*\//g, '');
  const found = new Set();
  for (const match of withoutComments.matchAll(/\.(-?[_a-zA-Z][\w-]*)/g)) {
    const name = match[1];
    // Both namespaces: the admin's sheets are `ad-*` now, and a count of only
    // `hd-*` would be zero there — which is the point of the migration, and
    // also exactly what the non-emptiness tripwire below must not mistake for
    // a broken path. An `ad-*` name can never collide with the runtime.
    if (name?.startsWith('hd-') || name?.startsWith('hda-')) found.add(name);
  }
  return found;
}

/** Every `hd-` class name appearing in admin `.tsx` markup. */
function markupClasses(dir, found = new Set()) {
  for (const name of readdirSync(dir)) {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) {
      markupClasses(path, found);
      continue;
    }
    if (!name.endsWith('.tsx') || name.endsWith('.test.tsx')) continue;
    const source = readFileSync(path, 'utf8');
    // `className="hd-x"` and the template-literal form the conditional classes
    // use — `className={`hd-x${cond ? ' is-y' : ''}`}`.
    for (const match of source.matchAll(/className=[{]?[`"]([^`"]*)/g)) {
      for (const token of match[1].split(/[\s$]+/)) {
        if (token.startsWith('hd-') || token.startsWith('hda-')) found.add(token);
      }
    }
  }
  return found;
}

describe('admin and runtime class namespaces', () => {
  it('does not reuse a runtime widget class for an admin control', () => {
    const admin = new Set(adminStylesheets().flatMap((path) => [...classesIn(path)]));
    const runtime = runtimeClasses();

    const collisions = [...admin]
      .filter((name) => runtime.has(name))
      .filter((name) => !SHARED_ON_PURPOSE.has(name))
      .sort();

    expect(
      collisions,
      'admin classes that collide with runtime widget classes — rename the admin one ' +
        '(e.g. hd-group → hd-grp) or add it to SHARED_ON_PURPOSE if it really is shared',
    ).toEqual([]);
  });

  it('does not reuse a runtime class in admin markup, even with no admin CSS', () => {
    // Stylesheet-versus-stylesheet is the *late* check. The damage is done the
    // moment admin markup uses a runtime class name, because the builder loads
    // runtime.css to render its canvas — so the runtime's rules apply whether
    // or not the admin ever wrote a rule of its own.
    //
    // Every collision so far was found this way round: the class was in the
    // markup first, and the confusing layout showed up before anybody wrote the
    // CSS that would have tripped the check above. `hd-image` (the runtime's
    // image widget), `hd-tabs` (its tab strip) and `hd-swatch` (the light
    // detail screen's colour picker) were all caught here.
    const runtime = runtimeClasses();
    const collisions = [...markupClasses(here)]
      .filter((name) => runtime.has(name))
      .filter((name) => !SHARED_ON_PURPOSE.has(name))
      .sort();

    expect(
      collisions,
      'admin components using a class the runtime already styles — rename the ' +
        'admin one, or add it to SHARED_ON_PURPOSE if the runtime styling is wanted',
    ).toEqual([]);
  });

  it('reads real stylesheets, so an empty result would be a broken test', () => {
    // Without this, a bad path makes the check above pass by finding nothing.
    const admin = new Set(adminStylesheets().flatMap((path) => [...classesIn(path)]));
    expect(admin.size).toBeGreaterThan(50);
    expect(runtimeClasses().size).toBeGreaterThan(50);

    // Same trap, one layer up: a regex that matched nothing would make the
    // markup check pass by finding no classes at all.
    // The admin's own classes are `ad-*` now; the few `hd-*` left in its
    // markup are the widget-facing ones the builder shares on purpose. The
    // tripwire counts both, so a regex that matched nothing still fails.
    const markup = markupClasses(here);
    expect(markup.size).toBeGreaterThan(50);
    expect(markup.has('hd-canvas') || markup.has('hda-btn')).toBe(true);
  });
});