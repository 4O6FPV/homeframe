/**
 * The safety strip — the artifact's Locks and Doors card.
 *
 * The boards were rendering these as `entity-group`, which is one subject with
 * a roster underneath. This is a labeled row of independent things. The
 * difference is what the user saw when the board did not look like the
 * artifact while every structural check passed.
 */

import { describe, expect, it, vi } from 'vitest';

import widget, { glanceState, stripActs, tidyName } from './glance.js';

/* jsdom has no PointerEvent, and `attachGestures` listens to the pointer pair
 * rather than to `click` — a synthetic click fires nothing, which is how the
 * first version of this test "proved" a chip called no service. */
const press = (node) => {
  for (const type of ['pointerdown', 'pointerup']) {
    const event = new MouseEvent(type, { bubbles: true, cancelable: true });
    for (const [key, value] of Object.entries({ clientX: 10, clientY: 10, pointerId: 1 })) {
      Object.defineProperty(event, key, { value });
    }
    node.dispatchEvent(event);
  }
};

const state = (entityId, value, attributes = {}) => ({ entity_id: entityId, state: value, attributes });

describe('what one member says about itself', () => {
  it('a lock is locked or unlocked, in the lock tile\u2019s own colours', () => {
    // The house's instruction: "red for locked, green for unlocked" — the lock
    // tile says so (DESIGN-LANGUAGE.md § Icon-first), and the glance beside it
    // must not say the opposite. Unlocked is still the *open* state.
    expect(glanceState('lock.front', state('lock.front', 'locked')))
      .toMatchObject({ word: 'Locked', tone: 'alert', open: false });
    expect(glanceState('lock.front', state('lock.front', 'unlocked')))
      .toMatchObject({ word: 'Unlocked', tone: 'ok', open: true });
  });

  it('a door is open or closed — never on or off', () => {
    expect(glanceState('binary_sensor.front_door', state('binary_sensor.front_door', 'on')))
      .toMatchObject({ word: 'Open', tone: 'alert' });
    expect(glanceState('binary_sensor.front_door', state('binary_sensor.front_door', 'off')))
      .toMatchObject({ word: 'Closed', tone: 'presence' });
  });

  it('says so when a thing has stopped answering', () => {
    expect(glanceState('lock.front', state('lock.front', 'unavailable')).word).toBe('Unavailable');
  });
});

describe('the header carries the contract', () => {
  it('a strip with a service behind it taps to act', () => {
    expect(stripActs(['lock.front', 'cover.garage'])).toBe(true);
  });

  it('a strip of contact sensors reads only', () => {
    // The §3 rule on the face rather than discovered by pressing.
    expect(stripActs(['binary_sensor.front_door', 'binary_sensor.back_gate'])).toBe(false);
  });
});

describe('names lose the integration\'s throat-clearing', () => {
  it('drops the trailing nouns the glyph already said', () => {
    expect(tidyName('Front Door Sensor Door')).toBe('Front Door');
    expect(tidyName('Front Gate Sensor Door')).toBe('Front Gate');
    expect(tidyName('Front Door Lock')).toBe('Front Door');
  });

  it('never strips below two words', () => {
    // Greedy stripping turned "Front Door Lock" into "Front", which is not a
    // shorter name for the front door — it is a different and useless one.
    expect(tidyName('Garage Door')).toBe('Garage Door');
    expect(tidyName('Lock')).toBe('Lock');
    expect(tidyName('Door')).toBe('Door');
  });

  it('leaves a name that was already clean alone', () => {
    expect(tidyName('Front gate')).toBe('Front gate');
    expect(tidyName('Kitchen window')).toBe('Kitchen window');
  });
});

describe('the card', () => {
  const ctx = (entityIds, states, name = 'Locks') => ({
    config: { entity_ids: entityIds, name },
    state: null,
    states,
    callService: vi.fn().mockResolvedValue({}),
  });

  it('is a button per actionable member and a plain chip per report', () => {
    const root = widget.render(ctx(
      ['lock.front', 'binary_sensor.gate'],
      {
        'lock.front': state('lock.front', 'locked'),
        'binary_sensor.gate': state('binary_sensor.gate', 'on'),
      },
    ));
    const items = [...root.querySelectorAll('.hd-glance__item')];
    expect(items.map((n) => n.tagName)).toEqual(['BUTTON', 'DIV']);
    expect(items[1].getAttribute('role')).toBe('status');
  });

  it('says "tap to act" over locks and "reads only" over doors', () => {
    const locks = widget.render(ctx(['lock.front'], { 'lock.front': state('lock.front', 'locked') }));
    expect(locks.querySelector('.hd-glance__kind').textContent).toBe('tap to act');

    const doors = widget.render(ctx(['binary_sensor.gate'],
      { 'binary_sensor.gate': state('binary_sensor.gate', 'off') }, 'Doors'));
    expect(doors.querySelector('.hd-glance__kind').textContent).toBe('reads only');
  });

  it('locking one calls the service for that one only', () => {
    const c = ctx(['lock.front', 'lock.garage'], {
      'lock.front': state('lock.front', 'unlocked'),
      'lock.garage': state('lock.garage', 'locked'),
    });
    const root = widget.render(c);
    press(root.querySelector('[data-entity="lock.front"]'));
    expect(c.callService).toHaveBeenCalledWith('lock', 'lock', {
      target: { entity_id: 'lock.front' },
    });
  });

  it('a door chip calls nothing at all when pressed', () => {
    const c = ctx(['binary_sensor.gate'], { 'binary_sensor.gate': state('binary_sensor.gate', 'on') }, 'Doors');
    const root = widget.render(c);
    press(root.querySelector('[data-entity="binary_sensor.gate"]'));
    expect(c.callService).not.toHaveBeenCalled();
  });

  it('holding a door titles its detail with the chip name, not the strip', () => {
    // Right value, wrong subject: holding "Front Door" opened a screen headed
    // "Doors — Closed" because the strip's config.name ("Doors") traveled as
    // the entity's. The chip's own tidied name now titles the detail.
    vi.useFakeTimers();
    try {
      const openMoreInfo = vi.fn();
      const c = ctx(['binary_sensor.front_door_sensor_door'],
        { 'binary_sensor.front_door_sensor_door':
          state('binary_sensor.front_door_sensor_door', 'off',
            { friendly_name: 'Front Door Sensor Door' }) }, 'Doors');
      c.openMoreInfo = openMoreInfo;
      const root = widget.render(c);
      const chip = root.querySelector('.hd-glance__item');
      const down = new MouseEvent('pointerdown', { bubbles: true, cancelable: true });
      for (const [key, value] of Object.entries({ clientX: 10, clientY: 10, pointerId: 1 })) {
        Object.defineProperty(down, key, { value });
      }
      chip.dispatchEvent(down);
      vi.advanceTimersByTime(500);
      expect(openMoreInfo).toHaveBeenCalledWith('binary_sensor.front_door_sensor_door', {
        config: { name: 'Front Door' },
      });
    } finally {
      vi.useRealTimers();
    }
  });

  it('keeps the full name for a screen reader', () => {
    const root = widget.render(ctx(['binary_sensor.front_door_sensor_door'],
      { 'binary_sensor.front_door_sensor_door':
        state('binary_sensor.front_door_sensor_door', 'off',
          { friendly_name: 'Front Door Sensor Door' }) }, 'Doors'));
    const chip = root.querySelector('.hd-glance__item');
    expect(chip.querySelector('.hd-glance__n').textContent).toBe('Front Door');
    expect(chip.getAttribute('aria-label')).toBe('Front Door — Closed');
    expect(chip.getAttribute('aria-description')).toBe('Front Door Sensor Door');
  });
});

describe('a chip wears a token the stylesheet defines (the Hallmark pass)', () => {
  const ctx = (entityIds, states) => ({
    config: { entity_ids: entityIds, name: 'Locks' },
    state: null,
    states,
    callService: vi.fn().mockResolvedValue({}),
  });

  it('resolves ok and alert to the semantic pair, presence to its hue', () => {
    // `var(--hue-ok)` and `var(--hue-alert)` name nothing — the semantic pair
    // is `--hd-ok` / `--hd-alert` — and an undefined property made every rule
    // reading it invalid: a locked lock drew a bare glyph with no circle
    // beside doors wearing the artifact's `.c-ic` (the live bedroom wall).
    const root = widget.render(ctx(
      ['lock.front', 'lock.back', 'binary_sensor.gate'],
      {
        'lock.front': state('lock.front', 'locked'),
        'lock.back': state('lock.back', 'unlocked'),
        'binary_sensor.gate': state('binary_sensor.gate', 'off'),
      },
    ));
    const hue = (id) => root.querySelector(`[data-entity="${id}"]`).style.getPropertyValue('--hd-glance-hue');
    expect(hue('lock.front')).toBe('var(--hd-alert)');
    expect(hue('lock.back')).toBe('var(--hd-ok)');
    expect(hue('binary_sensor.gate')).toBe('var(--hue-presence)');
  });

  it('an unavailable actionable member is marked disabled and declines the tap', () => {
    const c = ctx(['lock.front'], { 'lock.front': state('lock.front', 'unavailable') });
    const root = widget.render(c);
    const chip = root.querySelector('[data-entity="lock.front"]');
    expect(chip.getAttribute('aria-disabled')).toBe('true');
    press(chip);
    expect(c.callService).not.toHaveBeenCalled();
  });

  it('is busy while the house is asked, and shows the error edge when it fails', async () => {
    let reject;
    const c = ctx(['lock.front'], { 'lock.front': state('lock.front', 'locked') });
    c.callService = vi.fn(() => new Promise((_resolve, r) => { reject = r; }));
    c.notify = vi.fn();
    const root = widget.render(c);
    const chip = root.querySelector('[data-entity="lock.front"]');
    press(chip);
    expect(chip.getAttribute('aria-busy')).toBe('true');
    reject(new Error('nope'));
    await Promise.resolve(); await Promise.resolve(); await Promise.resolve();
    expect(chip.getAttribute('aria-busy')).toBeNull();
    expect(chip.classList.contains('is-error')).toBe(true);
  });
});

describe('the head stands down by rung, and the strip sheds nothing (D1/D23)', () => {
  const ctx = (entityIds = ['lock.front'], states = { 'lock.front': state('lock.front', 'locked') }) => ({
    config: { entity_ids: entityIds, name: 'Locks' },
    state: null,
    states,
    callService: vi.fn().mockResolvedValue({}),
  });

  it('hides its tile header at render, which is what the ladder now reads', () => {
    const root = widget.render(ctx());
    // The card has no single subject, so the tile header describes nothing.
    expect(root.querySelector('.hd-tile__header').hidden).toBe(true);
  });

  it('leaves the head to the stylesheet: no measured step, nothing hidden by the widget', () => {
    /* It used to carry a `preferred` step that set `head.hidden` when the
     * card overflowed — which hid the head on the tablet and the phone and
     * showed it at the desk and in the kitchen on the same `strip` rung, and
     * V19 read the difference across the dock edge as a face flip. */
    const root = widget.render(ctx());
    expect(root._fitPlan).toBeUndefined();
    expect(root.querySelector('.hd-glance__head').hidden).toBe(false);
  });

  it('never stamps the tight rung, however short the card is', () => {
    const root = widget.render(ctx());
    document.body.append(root);
    const body = root.querySelector('.hd-glance');
    Object.defineProperty(root, 'clientHeight', { configurable: true, get: () => 40 });
    Object.defineProperty(root, 'scrollHeight', { configurable: true, get: () => 400 });
    Object.defineProperty(body, 'clientHeight', { configurable: true, get: () => 40 });
    Object.defineProperty(body, 'scrollHeight', { configurable: true, get: () => 400 });

    root._fit.reflow();

    // `tight` only ever shrank header parts, and this card's header is
    // hidden — so it was a no-op that flipped a face. It is skipped now.
    expect(root.dataset.shed).not.toBe('tight');
    // And the body it is all about survives whatever the ladder decides.
    expect(body.classList.contains('hd-shed')).toBe(false);
    root.remove();
  });
});
