import { beforeEach, describe, expect, it, vi } from 'vitest';
import widget, { describePresence, initialsFor, sinceText, whoIsHome } from './people.js';
import { _resetPeople, loadPeople } from '../core/people.js';
import { readRuntimeCss } from '../../tools/runtime-css.mjs';

const NOW = Date.parse('2026-07-26T20:00:00Z');

describe('initialsFor', () => {
  it.each([
    ['Alex Emerson', 'AE'],
    ['Sam', 'SA'],
    ['Mary Jane Watson', 'MW'],
    ['  spaced  out  ', 'SO'],
    ['', '?'],
    [null, '?'],
  ])('%s -> %s', (name, expected) => {
    expect(initialsFor(name)).toBe(expected);
  });
});

describe('describePresence', () => {
  it('reads home as home', () => {
    expect(describePresence({ state: 'home' })).toMatchObject({ label: 'Home', home: true });
  });

  it('reads not_home as away', () => {
    expect(describePresence({ state: 'not_home' })).toMatchObject({ label: 'Away', away: true });
  });

  it('shows a zone by name rather than flattening it to away', () => {
    // "Work" is strictly more useful than "not home", and the whole reason
    // someone glances at this tile.
    expect(describePresence({ state: 'Work' })).toMatchObject({ label: 'Work', away: true });
    expect(describePresence({ state: 'the_office' }).label).toBe('the office');
  });

  it('handles an unavailable or missing person', () => {
    expect(describePresence(null).label).toBe('Unknown');
    expect(describePresence({ state: 'unavailable' }).label).toBe('Unknown');
  });
});

describe('sinceText', () => {
  it.each([
    ['2026-07-26T19:59:40Z', 'just now'],
    ['2026-07-26T19:30:00Z', '30m'],
    ['2026-07-26T17:00:00Z', '3h'],
    ['2026-07-24T20:00:00Z', '2d'],
  ])('%s -> %s', (when, expected) => {
    expect(sinceText(when, NOW)).toBe(expected);
  });

  it('says nothing rather than NaN for a missing or bad timestamp', () => {
    expect(sinceText(null, NOW)).toBe('');
    expect(sinceText('not a date', NOW)).toBe('');
  });
});

describe('the tile', () => {
  function ctx(overrides = {}) {
    return {
      config: { entity_ids: ['person.alex', 'person.sam'], name: 'Family' },
      states: {
        'person.alex': {
          entity_id: 'person.alex',
          state: 'home',
          attributes: { friendly_name: 'Alex' },
          last_changed: '2026-07-26T18:00:00Z',
        },
        'person.sam': {
          entity_id: 'person.sam',
          state: 'Work',
          attributes: { friendly_name: 'Sam' },
        },
      },
      actions: {},
      callService: vi.fn(),
      ...overrides,
    };
  }

  it('names who is home rather than saying someone is', () => {
    const root = widget.render(ctx());
    expect(root.textContent).toContain('Alex');
    expect(root.textContent).toContain('Sam');
    /* The artifact's line, not a count. "1 of 2 home" is the one thing you can
     * work out for yourself from the two rows underneath it; who is home is
     * the question somebody walks over with — and the rows are the part that
     * gets shed when the card is short. The count survives as the short form
     * for a card too narrow to hold the sentence. */
    expect(root.querySelector('.hd-tile__value').textContent).toBe('Alex is home · Sam at Work');
    expect(root.querySelector('.hd-tile__value').dataset.short).toBe('1 of 2 home');
  });

  it('shows a zone name for whoever is out', () => {
    expect(widget.render(ctx()).textContent).toContain('Work');
  });

  it('falls back to initials when no picture is set', () => {
    // A gray silhouette for everyone tells you nothing.
    const root = widget.render(ctx());
    expect(root.querySelector('.hd-people__avatar--initials').getAttribute('data-initials')).toBe('AL');
  });

  it('uses the entity picture when there is one, through the backend proxy', () => {
    // HA's `entity_picture` is relative to the HASS host, and loading it
    // against the panel's own origin was a silent 404 — a blank circle where
    // the face belonged. The proxy fetches it with HA's own credentials.
    const c = ctx();
    c.states['person.alex'].attributes.entity_picture = '/api/image/serve/abc';
    const root = widget.render(c);
    expect(root.querySelector('img.hd-people__avatar').getAttribute('src'))
      .toBe('/api/ha/picture?entity_id=person.alex&v='
        + encodeURIComponent('/api/image/serve/abc'));
  });

  it('refuses a javascript: picture (FR-SEC-6)', () => {
    const c = ctx();
    c.states['person.alex'].attributes.entity_picture = 'javascript:alert(1)';
    const root = widget.render(c);
    expect(root.querySelector('img.hd-people__avatar')).toBeNull();
    expect(root.querySelector('.hd-people__avatar--initials')).not.toBeNull();
  });

  it('can show only the people who are in', () => {
    const c = ctx();
    c.config.home_only = true;
    const root = widget.render(c);
    expect(root.textContent).toContain('Alex');
    expect(root.querySelectorAll('.hd-people__person')).toHaveLength(1);
  });

  it('says so when no people are configured', () => {
    expect(widget.render(ctx({ config: { entity_ids: [] } })).textContent)
      .toContain('No people configured');
  });

  it('is on when anyone is home', () => {
    expect(widget.render(ctx()).classList.contains('is-on')).toBe(true);
  });

  it('does not tear painted avatars down when nothing it shows has changed', () => {
    /* Person entities tick on every GPS/battery attribute report, and the
     * roster used to replaceChildren on each one — a fresh <img> per person,
     * blank for a frame while its (cached, async) load landed, several times
     * an hour. Same signature guard every comparable roster carries. */
    const root = widget.render(ctx());
    const before = root.querySelector('.hd-people__person');
    const avatar = root.querySelector('.hd-people__avatar');

    const again = ctx();
    again.states['person.alex'].attributes.battery = 71; // a GPS-app tick
    widget.update(root, again);

    expect(root.querySelector('.hd-people__person')).toBe(before);
    expect(root.querySelector('.hd-people__avatar')).toBe(avatar);
  });

  it('keeps the relative since text ticking without a rebuild', () => {
    // "5m" must not freeze at "5m" because the rows stopped rebuilding.
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-07-26T19:00:00Z'));
    const root = widget.render(ctx());
    const row = root.querySelector('.hd-people__person');
    expect(row.textContent).toContain('1h');

    vi.setSystemTime(new Date('2026-07-26T21:00:00Z'));
    widget.update(root, ctx());

    expect(root.querySelector('.hd-people__person')).toBe(row); // no rebuild…
    expect(row.textContent).toContain('3h'); // …but the clock moved
    vi.useRealTimers();
  });

  it('rebuilds when somebody actually moves', () => {
    const root = widget.render(ctx());
    const before = root.querySelector('.hd-people__person');

    const moved = ctx();
    moved.states['person.sam'].state = 'home';
    widget.update(root, moved);

    expect(root.querySelector('.hd-people__person')).not.toBe(before);
    expect(root.querySelectorAll('.is-home')).toHaveLength(2);
  });

  it('home_only membership changes rebuild the roster', () => {
    // Filtering can change who is shown without changing any per-person field
    // — the shown ids themselves have to carry that into the signature.
    const c = ctx();
    c.config.home_only = true;
    const root = widget.render(c);
    expect(root.querySelectorAll('.hd-people__person')).toHaveLength(1);

    const left = ctx();
    left.config.home_only = true;
    left.states['person.alex'].state = 'not_home';
    widget.update(root, left);
    expect(root.querySelectorAll('.hd-people__person')).toHaveLength(0);
  });
});

describe('photographs uploaded in the builder', () => {
  function photoCtx(states) {
    return {
      config: { entity_ids: Object.keys(states), name: 'Family' },
      states,
      actions: {},
      callService: vi.fn(),
    };
  }

  beforeEach(() => {
    _resetPeople();
  });

  it('prefers our photo over Home Assistant\'s picture', async () => {
    // Ours is the only one with a focal point. HA has nowhere to record that
    // the face is a third of the way down a full-length portrait.
    await loadPeople(() =>
      Promise.resolve({
        ok: true,
        json: () => Promise.resolve({
          people: [{
            id: 'person_alex', entity_id: 'person.alex', name: 'Alex',
            has_photo: true, photo_url: '/api/people/person_alex/photo?v=3',
            crop: { focal_x: 0.4, focal_y: 0.2, zoom: 1.5 },
          }],
        }),
      }),
    );

    const root = widget.render(photoCtx({
      'person.alex': {
        state: 'home',
        attributes: { friendly_name: 'Alex', entity_picture: '/ha/alex.png' },
      },
    }));

    const img = root.querySelector('img.hd-people__avatar');
    expect(img.getAttribute('src')).toContain('/api/people/person_alex/photo');
    expect(img.style.objectPosition).toBe('40% 20%');
    expect(img.style.transform).toBe('scale(1.5)');
  });

  it('falls back to initials when nobody has a photograph', async () => {
    await loadPeople(() => Promise.resolve({ ok: true, json: () => Promise.resolve({ people: [] }) }));
    const root = widget.render(photoCtx({
      'person.alex': { state: 'home', attributes: { friendly_name: 'Alex Doe' } },
    }));
    expect(root.querySelector('.hd-people__avatar--initials')?.getAttribute('data-initials')).toBe('AD');
  });

  it('renders before the photographs arrive and redraws when they do', async () => {
    // A dashboard that waits on a decoration is a dashboard that is blank for
    // a second on every boot.
    let resolve;
    const pending = new Promise((r) => { resolve = r; });
    const loading = loadPeople(() => pending);

    const root = widget.render(photoCtx({
      'person.alex': { state: 'home', attributes: { friendly_name: 'Alex' } },
    }));
    document.body.append(root);
    expect(root.querySelector('.hd-people__avatar--initials')).not.toBeNull();

    resolve({
      ok: true,
      json: () => Promise.resolve({
        people: [{
          id: 'person_alex', entity_id: 'person.alex', name: 'Alex',
          has_photo: true, photo_url: '/api/people/person_alex/photo?v=1',
          crop: { focal_x: 0.5, focal_y: 0.3, zoom: 1 },
        }],
      }),
    });
    await loading;

    expect(root.querySelector('img.hd-people__avatar')).not.toBeNull();
    root.remove();
  });

  it('stops listening once the tile leaves the page', async () => {
    const root = widget.render(photoCtx({
      'person.alex': { state: 'home', attributes: { friendly_name: 'Alex' } },
    }));
    // The renderer calls `_destroy` when a tile is torn down; a subscription
    // that outlives its tile re-renders a detached node on every page change.
    expect(typeof root._destroy).toBe('function');
    expect(() => root._destroy()).not.toThrow();
  });
});

describe('a wide, short people card shows who — not just how many', () => {
  /* USER-REPORTED: "it shows 1 of 2 home instead of who and our profile
   * images." The portraits and names were always rendered; what happened is
   * that a 4x1 card on the bedroom wall is 137px tall, its header took 107 of
   * them, and the fit ladder correctly shed a roster that could not fit in the
   * remaining 30. The card kept the count and dropped the answer.
   *
   * The fix is two CSS rules under one container query, so what this can
   * usefully assert in jsdom is the contract they depend on: the tile has to
   * be a *named size container* for the query to match at all, and the roster
   * has to be built with the portraits in it for there to be anything to show.
   * The geometry itself is a real-browser question — jsdom computes no layout
   * — and is checked by e2e/grid-probe.mjs against the panel.
   */
  it('is a size container, which is what lets the short form exist', () => {
    // Drop `container: hd-people-tile / size` from runtime.css and the query
    // silently never matches: the card looks exactly as broken as before, with
    // nothing anywhere saying why.
    const css = readRuntimeCss();
    expect(css).toMatch(/\.hd-tile--people\s*\{\s*container:\s*hd-tile hd-people-tile\s*\/\s*size/);
    expect(css).toContain('@container hd-people-tile (max-height: 9em)');
  });

  it('the short form stands the header down so the faces have room', () => {
    // The header was 107px of a 137px card. Without these the list turns
    // sideways, still does not fit, and still sheds.
    const css = readRuntimeCss();
    const short = css.slice(css.indexOf('@container hd-people-tile (max-height: 9em)'));
    expect(short).toContain('.hd-tile--people .hd-tile__icon { display: none; }');
    expect(short).toContain('.hd-tile--people .hd-tile__value { display: none; }');
    expect(short).toMatch(/\.hd-people \{[^}]*flex-direction: row/);
  });
});

describe('the roster scrolls, its rows are touchable, and it fills the card (D16/D19)', () => {
  function ctx(overrides = {}) {
    return {
      config: { entity_ids: ['person.alex', 'person.sam'], name: 'Family' },
      states: {
        'person.alex': { entity_id: 'person.alex', state: 'home',
          attributes: { friendly_name: 'Alex' } },
        'person.sam': { entity_id: 'person.sam', state: 'Work',
          attributes: { friendly_name: 'Sam' } },
      },
      actions: {},
      callService: vi.fn(),
      ...overrides,
    };
  }

  /* Rewritten, not widened. The mechanism these used to name — a dense rung,
   * a one-row avatar band, a "+N more people" counter — is deleted, and a
   * test kept alive by loosening its tolerance after the thing it named has
   * gone is worse than no test. What replaces it is the contract: the list
   * scrolls, so the card never decides how many people there are; the rows
   * stand on the panel's floor; and the card is finished at its foot. */

  it('has nothing for the ladder to take, and says so in the widget', () => {
    const root = widget.render(ctx());
    /* An empty plan, not an absent one. With no plan `installFit` measures
     * `.hd-people` and exempts it only if its COMPUTED overflow scrolls —
     * which is a fact about whichever rung rules happen to be matching, and
     * one of them (the held strip band) clipped instead. The pass then found
     * a band it could not fit, no rung between `tight` and the end of the
     * ladder, and hid the body: the phone's House board drew a People card
     * reading "Home" and nothing else, in both dock states, and every rule
     * in the matrix printed green because a shed body leaves V16's census.
     * `regions: []` is the widget stating the thing a stylesheet cannot
     * revoke — this list is a scroller, so its length is never the reason to
     * give something up. */
    const plan = root._fitPlan();
    expect(plan.regions).toEqual([]);
    expect(plan.steps).toEqual([]);
    // No "+N more people": the list scrolls, so nobody is counted away.
    expect(root.querySelector('.hd-people__more')).toBeNull();
    root.remove();
  });

  it('keeps every face, and the list holds the faces and the band line', () => {
    const root = widget.render(ctx());
    const list = root.querySelector('.hd-people');
    expect([...list.children].map((n) => n.className.split(' ')[0]))
      .toEqual(['hd-people__person', 'hd-people__person', 'hd-people__count']);
    expect(root.querySelector('.hd-people__count').textContent).toBe('1 of 2 home');
    root.remove();
  });

  it('the one-row band is the rung\'s decision, not a measurement', () => {
    /* RUNTIME-FIX #5's card, kept — a 46px content box in the hand cannot
     * hold one row that meets the 44px floor plus anything else, and "cant
     * see pictures of who is home" is answered by faces. What changed is
     * who decides: the ladder measured, so the same card wore faces on one
     * side of the dock edge and pills on the other. */
    const css = readRuntimeCss();
    expect(css).not.toContain('is-band');
    expect(css).toContain('.hd-people__count { display: none; }');
    expect(css).toMatch(
      /\.hd-canvas\[data-held\] \.hd-tile--people\[data-rung='strip'\] \.hd-people \{/,
    );
    expect(css).toMatch(
      /\.hd-canvas\[data-held\] \.hd-tile--people\[data-rung='strip'\] \.hd-people__detail \{ display: none/,
    );
    // The count is the list's last child, so it is what V16 measures: it
    // stretches to the body's foot rather than floating in the middle.
    expect(css).toMatch(
      /\.hd-canvas\[data-held\] \.hd-tile--people\[data-rung='strip'\] \.hd-people__count \{[^}]*align-self: stretch/,
    );
  });

  it('the row stands on the panel floor and fills the body, capped at twice it', () => {
    const css = readRuntimeCss();
    // A row is a control — tapping it opens that person — so 46px is the
    // design's number and the panel's minimum is the floor under it.
    expect(css).toContain('--hd-people-row: max(calc(46px * var(--hd-scale)), var(--hd-touch-min))');
    expect(css).toMatch(/\.hd-people__person,\s*\n\.hd-map__person \{[^}]*min-block-size: var\(--hd-people-row\)/);
    expect(css).toMatch(/\.hd-people__person \{[^}]*flex: 1 1 auto[^}]*max-block-size: calc\(2 \* var\(--hd-people-row\)\)/);
    // And the 38px dense pill, which was under every floor, is gone.
    expect(css).not.toContain('.hd-people.is-dense');
  });

  it('the list scrolls rather than folding by height', () => {
    // An item count is a property of the data, so it must be identical in
    // both dock states; a measured fold made the household shorter when a
    // speaker started. `installFit` exempts a region that scrolls, which is
    // also what keeps the roster from being shed.
    const css = readRuntimeCss();
    expect(css).toMatch(/\.hd-people \{[^}]*overflow: hidden auto/);
  });

  it('above the cap the roster promotes to a portrait grid, by width', () => {
    const css = readRuntimeCss();
    const grid = css.slice(css.indexOf('@container hd-people-tile (min-height: 10em)'));
    expect(grid.slice(0, 50)).toContain('min-height: 10em');
    // The column count is a function of WIDTH (D15), so it cannot differ
    // across the dock edge; the rows are 1fr over the floor, so the last one
    // always reaches the body's foot.
    expect(grid).toMatch(/grid-template-columns: repeat\(auto-fit, minmax\(/);
    expect(grid).toContain('grid-auto-rows: minmax(var(--hd-people-row), 1fr)');
    // And the band it replaces is gone entirely.
    expect(css).not.toContain('is-band');
  });
});


describe('whoIsHome', () => {
  const nameOf = (id) => ({ 'person.alex': 'Alex', 'person.sam': 'Sam',
    'person.jo': 'Jo', 'person.kit': 'Kit' })[id] ?? id;
  const at = (state) => ({ state, attributes: {}, last_changed: '2026-08-01T09:00:00Z' });

  it('names one person and places the other', () => {
    expect(whoIsHome(['person.alex', 'person.sam'],
      { 'person.alex': at('home'), 'person.sam': at('Work') }, nameOf))
      .toBe('Alex is home · Sam at Work');
  });

  it('agrees with itself when two are in', () => {
    expect(whoIsHome(['person.alex', 'person.sam'],
      { 'person.alex': at('home'), 'person.sam': at('home') }, nameOf))
      .toBe('Alex and Sam are home');
  });

  it('lists three the house’s way (core/i18n.js formatList)', () => {
    expect(whoIsHome(['person.alex', 'person.sam', 'person.jo'],
      { 'person.alex': at('home'), 'person.sam': at('home'), 'person.jo': at('home') }, nameOf))
      .toBe('Alex, Sam and Jo are home');
  });

  it('counts rather than lists once more than one is out', () => {
    // Naming three absences is a list, and a list belongs in the rows.
    expect(whoIsHome(['person.alex', 'person.sam', 'person.jo', 'person.kit'],
      { 'person.alex': at('home'), 'person.sam': at('Work'),
        'person.jo': at('School'), 'person.kit': at('not_home') }, nameOf))
      .toBe('Alex is home · 3 out');
  });

  it('says so plainly when the house is empty', () => {
    expect(whoIsHome(['person.alex'], { 'person.alex': at('not_home') }, nameOf))
      .toBe('Nobody home');
  });

  it('does not pretend a board with no people has an answer', () => {
    expect(whoIsHome([], {}, nameOf)).toBe('No people configured');
  });
});

describe('a person chip is a way in (the D grammar)', () => {
  class TestPointerEvent extends MouseEvent {
    constructor(type, init = {}) { super(type, init); this.pointerId = init.pointerId ?? 1; }
  }
  const press = (node) => {
    for (const type of ['pointerdown', 'pointerup']) {
      node.dispatchEvent(new TestPointerEvent(type, { bubbles: true, cancelable: true, clientX: 5, clientY: 5 }));
    }
  };
  const ctxFor = () => ({
    config: { entity_ids: ['person.alex'] },
    states: { 'person.alex': { entity_id: 'person.alex', state: 'home',
      attributes: { friendly_name: 'Alex' }, last_changed: new Date().toISOString() } },
    actions: {},
    callService: vi.fn().mockResolvedValue({}),
    openMoreInfo: vi.fn(),
  });

  it('renders each person as a real button', () => {
    const root = widget.render(ctxFor());
    const row = root.querySelector('.hd-people__person');
    expect(row.tagName).toBe('BUTTON');
    expect(row.getAttribute('aria-label')).toContain('Alex — Home');
  });

  it('tap opens the person, titled with their own name', () => {
    const ctx = ctxFor();
    const root = widget.render(ctx);
    document.body.append(root);
    press(root.querySelector('.hd-people__person'));
    expect(ctx.openMoreInfo).toHaveBeenCalledWith('person.alex', {
      config: { name: 'Alex' },
    });
    root.remove();
  });
});


describe('right-to-left names stay isolated (bidi)', () => {
  const FSI = '⁨';
  const PDI = '⁩';
  const at = (state) => ({ state, attributes: {}, last_changed: '2026-08-01T09:00:00Z' });

  it('whoIsHome wraps an RTL name and an RTL zone, and leaves Latin ones alone', () => {
    const nameOf = (id) => ({ 'person.a': 'שירה (אורחת)', 'person.b': 'Sam' })[id];
    const line = whoIsHome(['person.a', 'person.b'],
      { 'person.a': at('home'), 'person.b': at('بيت_الجدة') }, nameOf);
    expect(line).toBe(`${FSI}שירה (אורחת)${PDI} is home · Sam at ${FSI}بيت الجدة${PDI}`);
  });

  it('the person row draws the name in a dir=auto element and isolates it in the label', () => {
    const root = widget.render({
      config: { entity_ids: ['person.sara'] },
      states: { 'person.sara': { entity_id: 'person.sara', state: 'home',
        attributes: { friendly_name: 'سارة 2' }, last_changed: new Date().toISOString() } },
      actions: {},
      callService: vi.fn().mockResolvedValue({}),
    });
    const name = root.querySelector('.hd-people__name');
    expect(name.textContent).toBe('سارة 2');
    expect(name.getAttribute('dir')).toBe('auto');
    expect(root.querySelector('.hd-people__person').getAttribute('aria-label'))
      .toContain(`${FSI}سارة 2${PDI} — Home`);
  });
});
