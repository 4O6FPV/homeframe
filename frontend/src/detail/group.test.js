/**
 * Group detail.
 *
 * The design claim being defended: the daily case (dim the kitchen) costs
 * nothing extra, and the once-a-month case (that one pendant) costs exactly one
 * tap. Most of these tests are really about the bulk call being *one* call, and
 * about the master dial showing a number that does not lurch when touched.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { levelOf, masterLevel, openGroupDetail } from './group.js';
import { closeAllDetails, closeDetail, isDetailOpen } from './screen.js';

function lightOn(brightness) {
  return { state: 'on', attributes: { brightness } };
}

function ctxWith(states, overrides = {}) {
  return {
    states,
    actions: {},
    callService: vi.fn(() => Promise.resolve()),
    notify: vi.fn(),
    ...overrides,
  };
}

beforeEach(() => {
  document.body.replaceChildren();
});

afterEach(() => {
  closeAllDetails();
});

describe('reading a level', () => {
  it('reads a light as a percentage of 255', () => {
    expect(levelOf(lightOn(255), 'light')).toBe(100);
    expect(levelOf(lightOn(128), 'light')).toBe(50);
  });

  it('reads a light that is on with no brightness as full', () => {
    // A non-dimmable bulb reports no brightness. Zero would say it is off.
    expect(levelOf({ state: 'on', attributes: {} }, 'light')).toBe(100);
  });

  it('reads a cover by its position', () => {
    expect(levelOf({ state: 'open', attributes: { current_position: 40 } }, 'cover')).toBe(40);
  });

  it('reads a cover with no position from its state', () => {
    expect(levelOf({ state: 'open', attributes: {} }, 'cover')).toBe(100);
    expect(levelOf({ state: 'closed', attributes: {} }, 'cover')).toBe(0);
  });

  it('has nothing to say about something unavailable', () => {
    expect(levelOf({ state: 'unavailable', attributes: {} }, 'light')).toBeNull();
    expect(levelOf(null, 'light')).toBeNull();
  });
});

describe('the master level', () => {
  it('averages every member, zeros included — the number the card shows', () => {
    // The dial and the card face read the same average now that the drag is
    // relative: one of four lights at full is 25%, and dragging moves that 25
    // wherever it truly is rather than lurching to a lit-only mean.
    expect(masterLevel([80, 60, 0, 45])).toBe(46);
    expect(masterLevel([100, 0, 0, 0])).toBe(25);
  });

  it('is zero when nothing is on', () => {
    expect(masterLevel([0, 0, 0])).toBe(0);
    expect(masterLevel([])).toBe(0);
  });

  it('ignores members with no level at all', () => {
    expect(masterLevel([60, null, 40])).toBe(50);
  });
});

describe('the screen', () => {
  const ENTITIES = ['light.a', 'light.b', 'light.c'];
  const STATES = {
    'light.a': lightOn(204),
    'light.b': lightOn(153),
    'light.c': { state: 'off', attributes: {} },
  };

  function open(overrides = {}) {
    const ctx = ctxWith(STATES, overrides);
    openGroupDetail({ name: 'Kitchen lights', entityIds: ENTITIES, domain: 'light' }, ctx);
    return ctx;
  }

  it('shows the master above and every member below', () => {
    open();
    expect(isDetailOpen()).toBe(true);
    expect(document.querySelectorAll('.hd-member')).toHaveLength(3);
    expect(document.querySelector('.hd-detail h2').textContent).toBe('Kitchen lights');
  });

  it('says how many are on rather than just how many there are', () => {
    open();
    expect(document.querySelector('.hd-detail__sub').textContent).toContain('2 on');
  });

  it('names each member and its own level', () => {
    open();
    const rows = [...document.querySelectorAll('.hd-member')];
    expect(rows[0].textContent).toContain('80%');
    expect(rows[2].textContent).toContain('Off');
    expect(rows[2].classList.contains('is-on')).toBe(false);
  });

  it('moves the group relatively: everyone travels, nobody is flattened', () => {
    // Members at 80/60/0 average 47; one keyboard step asks for 48. Every
    // lit light moves +1 — 81 and 61, the dark one left dark — rather than all three being forced to
    // the same value. Distinct landings mean distinct calls, batched by
    // brightness, not one per member out of principle.
    const ctx = open();
    const ring = document.querySelector('.hd-ring');
    ring.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true }));

    const calls = ctx.callService.mock.calls;
    expect(calls.every(([domain]) => domain === 'light')).toBe(true);
    const byEntity = {};
    for (const [, service, payload] of calls) {
      for (const id of payload.target.entity_id) byEntity[id] = { service, payload };
    }
    expect(Object.keys(byEntity).sort()).toEqual(['light.a', 'light.b']);
    expect(byEntity['light.a'].service).toBe('turn_on');
    expect(byEntity['light.a'].payload.serviceData.brightness)
      .toBeGreaterThan(204);
    // The off light stays off: a dimmer never lights what is dark (2026-11-04).
    expect(byEntity['light.c']).toBeUndefined();
  });

  it('turns the group off from the centre when anything is on', () => {
    const ctx = open();
    document.querySelector('.hd-detail__ringtap').click();
    expect(ctx.callService).toHaveBeenCalledWith('light', 'turn_off', expect.anything());
  });

  it('turns the group on from the centre when nothing is', () => {
    const ctx = ctxWith({ 'light.a': { state: 'off', attributes: {} } });
    openGroupDetail({ name: 'Kitchen', entityIds: ['light.a'], domain: 'light' }, ctx);
    document.querySelector('.hd-detail__ringtap').click();
    expect(ctx.callService).toHaveBeenCalledWith('light', 'turn_on', expect.anything());
  });

  it('sets one member without touching the others', () => {
    const ctx = open();
    const slider = document.querySelectorAll('.hd-member__slider')[1];
    slider.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true }));

    expect(ctx.callService).toHaveBeenCalledTimes(1);
    expect(ctx.callService.mock.calls[0][2].target.entity_id).toBe('light.b');
  });

  it('toggles a member on tap and drills in on hold — the tile grammar', () => {
    // Tap used to be the drill-in, which made this row the one control in the
    // house where touching a light's name did not touch the light.
    const onOpenMember = vi.fn();
    const ctx = ctxWith(STATES);
    openGroupDetail(
      { name: 'Kitchen', entityIds: ENTITIES, domain: 'light', onOpenMember },
      ctx,
    );
    const name = document.querySelector('.hd-member__name');

    // A tap: down and up in place. light.a is on, so it turns off.
    name.dispatchEvent(new MouseEvent('pointerdown', { button: 0, clientX: 5, clientY: 5 }));
    name.dispatchEvent(new MouseEvent('pointerup', { clientX: 5, clientY: 5 }));
    expect(onOpenMember).not.toHaveBeenCalled();
    expect(ctx.callService).toHaveBeenCalledWith('light', 'turn_off',
      expect.objectContaining({ target: { entity_id: 'light.a' } }));
    // And the row acknowledges without claiming a brightness it can't know.
    expect(document.querySelector('.hd-member').classList.contains('is-on')).toBe(false);
    expect(document.querySelector('.hd-member__state').textContent).toBe('Off');

    // A hold: down, wait past the threshold — the member's own screen.
    vi.useFakeTimers();
    try {
      name.dispatchEvent(new MouseEvent('pointerdown', { button: 0, clientX: 5, clientY: 5 }));
      vi.advanceTimersByTime(600);
      name.dispatchEvent(new MouseEvent('pointerup', { clientX: 5, clientY: 5 }));
    } finally {
      vi.useRealTimers();
    }
    expect(onOpenMember).toHaveBeenCalledWith('light.a', expect.anything());
  });

  it('disables the slider for a member that cannot be reached', () => {
    const ctx = ctxWith({ 'light.a': { state: 'unavailable', attributes: {} } });
    openGroupDetail({ name: 'K', entityIds: ['light.a'], domain: 'light' }, ctx);
    expect(document.querySelector('.hd-member').classList.contains('is-unavailable')).toBe(true);
    expect(document.querySelector('.hd-member__slider').getAttribute('aria-disabled')).toBe('true');
  });

  it('draws a lock group as a readout rather than a dimmer', () => {
    // A group with no level must not look draggable.
    const ctx = ctxWith({ 'lock.a': { state: 'unlocked', attributes: {} } });
    openGroupDetail({ name: 'Locks', entityIds: ['lock.a'], domain: 'lock' }, ctx);
    expect(document.querySelector('.hd-ring').classList.contains('is-static')).toBe(true);
  });

  it('takes its colour from the domain, not from a copy of the hex', () => {
    open();
    expect(document.querySelector('.hd-detail').dataset.domain).toBe('light');
  });

  it('reports a failed call rather than swallowing it', async () => {
    const ctx = ctxWith(STATES, {
      callService: vi.fn(() => Promise.reject(new Error('offline'))),
    });
    openGroupDetail({ name: 'K', entityIds: ENTITIES, domain: 'light' }, ctx);
    document.querySelector('.hd-detail__ringtap').click();
    await Promise.resolve();
    await Promise.resolve();
    expect(ctx.notify).toHaveBeenCalledWith('offline', 'error');
  });
});

describe('getting out again (FR-R-5)', () => {
  function open() {
    openGroupDetail(
      { name: 'K', entityIds: ['light.a'], domain: 'light' },
      ctxWith({ 'light.a': lightOn(255) }),
    );
  }

  it('closes on the back button', () => {
    open();
    document.querySelector('.hd-detail__back').click();
    expect(isDetailOpen()).toBe(false);
  });

  it('closes on Escape', () => {
    open();
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
    expect(isDetailOpen()).toBe(false);
  });

  it('closes when the backdrop is pressed', () => {
    open();
    const root = document.querySelector('.hd-detail');
    root.dispatchEvent(new MouseEvent('pointerdown', { bubbles: true }));
    expect(isDetailOpen()).toBe(false);
  });

  it('does not close when something inside it is pressed', () => {
    open();
    document.querySelector('.hd-ring').dispatchEvent(
      new MouseEvent('pointerdown', { bubbles: true }),
    );
    expect(isDetailOpen()).toBe(true);
  });

  it('opens with the way out focused, not the dimmer', () => {
    // A panel that opens with a brightness ring focused is one stray keypress
    // from a dark room.
    open();
    expect(document.activeElement).toBe(document.querySelector('.hd-detail__back'));
  });

  it('replaces itself rather than stacking', () => {
    open();
    open();
    expect(document.querySelectorAll('.hd-detail')).toHaveLength(1);
  });

  it('stops listening for Escape once it is gone', () => {
    open();
    closeDetail();
    expect(() =>
      document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' })),
    ).not.toThrow();
    expect(isDetailOpen()).toBe(false);
  });
});

describe('the master dial on a group of blinds', () => {
  /**
   * Reported as "the slider on our blinds page... doesn't work. Up down works but
   * not like a global % across them all". Two things were wrong, and the second was
   * hidden behind the first.
   *
   * The dial sent nothing at all (see `ring.test.js` — a `stream: false` control
   * flushed a rate limiter that was never given a value). And when it did send, it
   * sent one raw `set_cover_position` to every cover, ignoring each blind's travel
   * limit — so "80%" meant 80% of full travel rather than 80% of what that blind
   * is allowed to do, which is the whole reason the limit exists.
   */
  const covers = ['cover.big', 'cover.left', 'cover.right'];

  function ctxFor() {
    return {
      states: Object.fromEntries(
        covers.map((id) => [id, { state: 'open', attributes: { current_position: 50 } }]),
      ),
      callService: vi.fn(() => Promise.resolve()),
      notify: vi.fn(),
    };
  }

  const dial = () => document.querySelector('.hd-ring');

  it('drives every blind through one set of calls', () => {
    const ctx = ctxFor();
    openGroupDetail({ name: 'Blinds', entityIds: covers, domain: 'cover' }, ctx);

    // Straight to the dial's commit, which is what release calls.
    dial().dispatchEvent(Object.assign(new KeyboardEvent('keydown', { key: 'End', bubbles: true })));

    expect(ctx.callService).toHaveBeenCalled();
    const [domain, service, options] = ctx.callService.mock.calls[0];
    expect(domain).toBe('cover');
    expect(service).toBe('set_cover_position');
    // Every blind reached, in as few calls as their limits allow.
    const targeted = ctx.callService.mock.calls.flatMap(([, , o]) => o.target.entity_id);
    expect([...targeted].sort()).toEqual([...covers].sort());
    expect(options.serviceData).toHaveProperty('position');
  });

  it('says how many are open, not how many are on', () => {
    // A blind is never "on", and "tap to turn off" is not what tapping a group of
    // blinds does — it closes them.
    const ctx = ctxFor();
    openGroupDetail({ name: 'Blinds', entityIds: covers, domain: 'cover' }, ctx);
    const caption = document.querySelector('.hd-ring__caption')?.textContent ?? '';
    expect(caption).toContain('open');
    expect(caption).not.toContain('turn off');
  });

  it('describes each blind as open, not as a bare number', () => {
    const ctx = ctxFor();
    openGroupDetail({ name: 'Blinds', entityIds: covers, domain: 'cover' }, ctx);
    const rows = [...document.querySelectorAll('.hd-member__state')].map((n) => n.textContent);
    expect(rows.every((text) => text === '50% open')).toBe(true);
  });

  it('leaves a group of lights saying Off and a plain percent', () => {
    // The ambiguity is a property of covers. A dimmer at 0 is off, and "0% open"
    // about a light would be the same failure pointing the other way.
    const ctx = {
      states: { 'light.a': { state: 'off', attributes: {} } },
      callService: vi.fn(() => Promise.resolve()),
    };
    openGroupDetail({ name: 'Kitchen', entityIds: ['light.a'], domain: 'light' }, ctx);
    expect(document.querySelector('.hd-member__state').textContent).toBe('Off');
  });
});

describe('a blind with a travel limit reads the same everywhere', () => {
  /**
   * Caught on the panel, not in a test: driving the master dial to one global
   * position and then reading the members gave "12% open | 26% open | 40% open |
   * 45% open | 43% open | 49% open" — six different numbers for a single command,
   * on the screen whose entire job is to explain what the group just did.
   *
   * The sheet read `current_position` raw while the card and the tile both read it
   * through each cover's travel limit. So a blind that can only travel to 60% and
   * is fully open at its limit is "100% open" on the card and "60% open" in the
   * sheet, and neither is wrong on its own terms — which is worse than one of them
   * being wrong, because there is nothing to notice.
   */
  it('reports a limited blind against its own range, not the raw one', async () => {
    // The limits come from the server and are cached; the loader takes an injected
    // fetcher so a test can supply them without a network.
    const { _resetCoverLimits, loadCoverLimits } = await import('../core/covers.js');
    _resetCoverLimits();
    await loadCoverLimits(() =>
      Promise.resolve({
        ok: true,
        json: () => Promise.resolve({ per_entity: { 'cover.limited': { min: 0, max: 60 } } }),
      }),
    );

    // At its maximum, so the sheet should call it open rather than 60% open.
    const state = { state: 'open', attributes: { current_position: 60 } };
    expect(levelOf(state, 'cover', 'cover.limited')).toBe(100);

    // Halfway through its own travel.
    expect(levelOf({ state: 'open', attributes: { current_position: 30 } }, 'cover', 'cover.limited'))
      .toBe(50);

    _resetCoverLimits();
  });

  it('falls back to the raw position for a cover with no limit', () => {
    expect(levelOf({ state: 'open', attributes: { current_position: 42 } }, 'cover', 'cover.plain'))
      .toBe(42);
  });
});

describe('scenes in the group screen (#122)', () => {
  // Presets live where the lights are worked, not as board cards: a 7in
  // panel's rows are too dear for buttons used a few times a day.
  const ctx = (calls) => ({
    states: {
      'scene.office_bright': { attributes: { friendly_name: 'Office bright' } },
      'light.desk': { state: 'on', attributes: {} },
    },
    callService: (domain, service, data) => {
      calls.push([domain, service, data.target.entity_id]);
      return Promise.resolve();
    },
  });

  it('renders the authored scenes and fires them on tap', () => {
    const calls = [];
    const screen = openGroupDetail(
      { name: 'Office lights', entityIds: ['light.desk'], domain: 'light',
        scenes: ['scene.office_bright'] },
      ctx(calls),
    );
    const button = screen.root.querySelector('.hd-member--scene');
    expect(button.textContent).toContain('Office bright');
    button.click();
    expect(calls).toContainEqual(['scene', 'turn_on', 'scene.office_bright']);
    // The scene IS the outcome; the screen goes with it.
    expect(document.querySelector('.hd-detail')).toBeNull();
  });

  it('no scenes, no section — boards without presets are untouched', () => {
    const screen = openGroupDetail(
      { name: 'Office lights', entityIds: ['light.desk'], domain: 'light' },
      ctx([]),
    );
    expect(screen.root.querySelector('.hd-member--scene')).toBeNull();
    expect(screen.root.textContent).not.toContain('Scenes');
  });

  it('garbage in the list is skipped rather than rendered', () => {
    const screen = openGroupDetail(
      { name: 'L', entityIds: ['light.desk'], domain: 'light',
        scenes: ['not-an-entity', 'scene.office_bright'] },
      ctx([]),
    );
    expect(screen.root.querySelectorAll('.hd-member--scene')).toHaveLength(1);
  });
});

describe('the column beside the dial', () => {
  const ctx = () => ({
    states: {
      'scene.office_bright': { attributes: { friendly_name: 'Office bright' } },
      'light.desk': { state: 'on', attributes: { brightness: 128 } },
      'light.wall': { state: 'on', attributes: { brightness: 255, effect: 'Ocean' } },
      'light.solid': { state: 'on', attributes: { brightness: 255, effect: 'Solid' } },
    },
    callService: () => Promise.resolve(),
  });

  it('holds every section inside one height-owning stack', () => {
    // The regression this pins: an anonymous wrapper between the split and the
    // sections took the scroll constraints out of the flex chain, and the last
    // member clipped below the fold with no way to reach it.
    const screen = openGroupDetail(
      { name: 'Office lights', entityIds: ['light.desk', 'light.wall'], domain: 'light',
        scenes: ['scene.office_bright'] },
      ctx(),
    );
    const stack = screen.root.querySelector('.hd-detail__stack');
    expect(stack).not.toBeNull();
    expect(stack.querySelectorAll('.hd-detail__section')).toHaveLength(2);
    // The members list is the stack's last section, the one CSS lets scroll.
    const sections = stack.querySelectorAll('.hd-detail__section');
    expect(sections[1].querySelector('.hd-members:not(.hd-members--scenes)')).not.toBeNull();
  });

  it('says when a member is running an effect', () => {
    const screen = openGroupDetail(
      { name: 'L', entityIds: ['light.desk', 'light.wall'], domain: 'light' },
      ctx(),
    );
    const rows = [...screen.root.querySelectorAll('.hd-member:not(.hd-member--scene)')];
    // "On · " leads (the v2 row grammar), the effect trails.
    const wall = rows.find((row) => row.dataset.entity === 'light.wall');
    expect(wall.querySelector('.hd-member__state').textContent).toBe('On · 100% · Ocean');
    const desk = rows.find((row) => row.dataset.entity === 'light.desk');
    expect(desk.querySelector('.hd-member__state').textContent).toBe('On · 50%');
  });

  it('treats Solid/None/Off as no effect at all', () => {
    // WLED reports "Solid" when nothing is running; naming it would claim an
    // effect on every plain white light in the house.
    const screen = openGroupDetail(
      { name: 'L', entityIds: ['light.solid'], domain: 'light' },
      ctx(),
    );
    expect(screen.root.querySelector('.hd-member__state').textContent).toBe('On · 100%');
  });
});

describe('the member row grammar (v2)', () => {
  // Level 1's rows: a state dot (hue when on), the name, a "hold" hint pill
  // teaching the drill-in, and a state that says "On · 70%" — never a bare
  // number that could be either direction of dim.
  const ctx = () => ({
    states: {
      'light.a': { state: 'on', attributes: { brightness: 178 } },
      'light.b': { state: 'off', attributes: {} },
    },
    callService: vi.fn(() => Promise.resolve()),
  });

  it('every row opens with a state dot, lit only where the member is on', () => {
    openGroupDetail({ name: 'K', entityIds: ['light.a', 'light.b'], domain: 'light' }, ctx());
    const rows = [...document.querySelectorAll('.hd-member')];
    expect(rows.every((row) => row.querySelector('.hd-member__dot'))).toBe(true);
    expect(rows[0].classList.contains('is-on')).toBe(true);
    expect(rows[1].classList.contains('is-on')).toBe(false);
  });

  it('a lit light reads "On · 70%", not a bare percentage', () => {
    openGroupDetail({ name: 'K', entityIds: ['light.a'], domain: 'light' }, ctx());
    expect(document.querySelector('.hd-member__state').textContent).toBe('On · 70%');
  });

  it('shows the hold hint pill exactly where a deeper screen exists', () => {
    openGroupDetail(
      { name: 'K', entityIds: ['light.a'], domain: 'light', onOpenMember: vi.fn() },
      ctx(),
    );
    expect(document.querySelector('.hd-member__hint').textContent).toBe('hold');
  });

  it('offers no hint when there is nothing to drill into', () => {
    // A pill that teaches a gesture that does nothing is worse than none.
    openGroupDetail({ name: 'K', entityIds: ['light.a'], domain: 'light' }, ctx());
    expect(document.querySelector('.hd-member__hint')).toBeNull();
  });

  it('covers keep their direction words — the dot rides along', () => {
    const coverCtx = {
      states: { 'cover.a': { state: 'open', attributes: { current_position: 50 } } },
      callService: vi.fn(() => Promise.resolve()),
    };
    openGroupDetail({ name: 'Blinds', entityIds: ['cover.a'], domain: 'cover' }, coverCtx);
    expect(document.querySelector('.hd-member__state').textContent).toBe('50% open');
    expect(document.querySelector('.hd-member__dot')).not.toBeNull();
  });

  it('tells apart two members that share a friendly name (owner-reported)', () => {
    // light.living_room + light.living_room_2 both read "Living Room" from HA.
    // Two identical rows — and two identical "Living Room level" sliders — is
    // the bug the owner named; the id carries the difference.
    const ctx = ctxWith({
      'light.living_room': { state: 'on', attributes: { friendly_name: 'Living Room', brightness: 255 } },
      'light.living_room_2': { state: 'on', attributes: { friendly_name: 'Living Room', brightness: 128 } },
    });
    openGroupDetail(
      { name: 'Living Room Lights',
        entityIds: ['light.living_room', 'light.living_room_2'], domain: 'light' },
      ctx,
    );
    const names = [...document.querySelectorAll('.hd-member__name b')].map((n) => n.textContent);
    expect(names).toEqual(['Living Room', 'Living Room 2']);
    // The slider's accessible label carries the disambiguated name too.
    const labels = [...document.querySelectorAll('.hd-member__slider')]
      .map((s) => s.getAttribute('aria-label'));
    expect(labels).toEqual(['Living Room level', 'Living Room 2 level']);
  });
});

describe('drilling down and coming back', () => {
  it('back from a member screen returns to the group, not the dashboard', async () => {
    // Two screens deep, one press per level. Back used to tear the whole
    // stack down, landing on the board from the light's own screen.
    const { openLightDetail } = await import('./light.js');
    const ctx = ctxWith({ 'light.a': lightOn(255) });
    openGroupDetail({ name: 'Kitchen', entityIds: ['light.a'], domain: 'light' }, ctx);
    const groupRoot = document.querySelector('.hd-detail');
    expect(groupRoot.querySelector('h2').textContent).toBe('Kitchen');

    openLightDetail('light.a', ctx);
    // The group screen stands aside; the light's screen owns the display.
    expect(document.querySelectorAll('.hd-detail')).toHaveLength(1);
    expect(groupRoot.isConnected).toBe(false);

    closeDetail();
    // One level back: the group screen again, alive, not rebuilt from scratch.
    expect(document.querySelector('.hd-detail')).toBe(groupRoot);
    expect(isDetailOpen()).toBe(true);

    closeDetail();
    expect(isDetailOpen()).toBe(false);
    expect(document.querySelector('.hd-detail')).toBeNull();
  });
});

describe('dimming keeps the effect running', () => {
  it('a member slider re-asserts the light effect it found', () => {
    const ctx = ctxWith({
      'light.wall': { state: 'on', attributes: { brightness: 255, effect: 'Pacifica' } },
    });
    openGroupDetail({ name: 'L', entityIds: ['light.wall'], domain: 'light' }, ctx);
    const slider = document.querySelector('.hd-member__slider');
    slider.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true }));
    const [, service, payload] = ctx.callService.mock.calls[0];
    expect(service).toBe('turn_on');
    expect(payload.serviceData.effect).toBe('Pacifica');
  });

  it('the master dial splits per effect instead of stripping them', () => {
    const ctx = ctxWith({
      'light.plain': lightOn(255),
      'light.lava': { state: 'on', attributes: { brightness: 255, effect: 'Lava' } },
    });
    openGroupDetail(
      { name: 'L', entityIds: ['light.plain', 'light.lava'], domain: 'light' },
      ctx,
    );
    const ring = document.querySelector('.hd-ring');
    ring.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true }));
    const calls = ctx.callService.mock.calls.map(([, service, payload]) => [
      service, payload.target.entity_id, payload.serviceData.effect ?? null,
    ]);
    expect(calls).toContainEqual(['turn_on', ['light.plain'], null]);
    expect(calls).toContainEqual(['turn_on', ['light.lava'], 'Lava']);
  });
});

describe('member rows share their columns (the sheet audit)', () => {
  it('the state is its own column after the bar, outside the name button', () => {
    openGroupDetail(
      { name: 'Kitchen', entityIds: ['light.a', 'light.b'], domain: 'light', onOpenMember: () => {} },
      ctxWith({ 'light.a': lightOn(128), 'light.b': { state: 'off', attributes: {} } }),
    );
    const row = document.querySelector('.hd-member');
    const order = [...row.children].map((n) => n.className.split(' ')[0]);
    expect(order).toEqual(['hd-member__name', 'hd-slider', 'hd-member__state', 'hd-member__hint']);
    expect(row.querySelector('.hd-member__name .hd-member__state')).toBeNull();
  });

  it('no hint pill where nothing deeper exists', () => {
    openGroupDetail(
      { name: 'Kitchen', entityIds: ['light.a'], domain: 'light' },
      ctxWith({ 'light.a': lightOn(128) }),
    );
    expect(document.querySelector('.hd-member__hint')).toBeNull();
  });
});
