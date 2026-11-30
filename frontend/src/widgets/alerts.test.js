/**
 * The alerts card.
 *
 * The board's place to stand and read what is wrong, where the resting screen
 * shows three and the strip shows a count. Two things matter more than the
 * drawing: that it never invents an alert of its own — an alert is a state plus
 * a duration and the duration belongs to the server's clock — and that it can
 * tell "nothing is wrong" apart from "nobody has told us yet", because a panel
 * whose server is rebooting must not put "All clear" on a wall.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import alertsWidget from './alerts.js';
import { resetAlerts, setAlerts, setSelfPanel } from '../core/alerts.js';

const alert = (text, extra = {}) => ({
  rule_id: 'r', entity_id: 'lock.front_door', text, severity: 'warning', seconds: 0, ...extra,
});

function ctxFor(config = {}) {
  return {
    config,
    states: {},
    state: null,
    mode: 'runtime',
    callService: vi.fn(() => Promise.resolve()),
    // Alerts act through the same confirm path as a tile, so the fake needs
    // to answer it — a missing `confirm` would silently refuse every action.
    confirm: vi.fn(() => Promise.resolve(true)),
    openMoreInfo: vi.fn(),
    notify: vi.fn(),
  };
}

function mount(config = {}) {
  const ctx = ctxFor(config);
  const root = alertsWidget.render(ctx);
  document.body.append(root);
  return { root, ctx };
}

const rows = (root) => [...root.querySelectorAll('.hd-alerts__item')];
const text = (root, selector) => root.querySelector(selector)?.textContent ?? '';

beforeEach(() => {
  document.body.replaceChildren();
  // Module-level, and shared by three surfaces on purpose — so a test that left
  // alerts set would leak into the next one.
  resetAlerts();
});

afterEach(() => {
  resetAlerts();
});

describe('what it says', () => {
  it('lists what the server said, in the order it said it', () => {
    // Worst first is the server's decision, not ours: it is the only party that
    // knows how long each of these has been true.
    setAlerts([alert('Smoke detected', { severity: 'critical' }), alert('Front Door is unlocked')]);
    const { root } = mount();
    expect(rows(root).map((row) => row.textContent)).toEqual([
      'Smoke detected',
      'Front Door is unlocked',
    ]);
  });

  it('says how long, because that is the whole point', () => {
    // "Unlocked" is a door somebody is walking through. "Unlocked for 20
    // minutes" is a door that was left.
    setAlerts([alert('Front Door is unlocked', { seconds: 1200 })]);
    const { root } = mount();
    expect(text(root, '.hd-alerts__age')).toBe('for 20 min');
  });

  it('lists a dark panel, with how long', () => {
    // D12: the fleet's own health is the house's business too, and the card
    // draws it like any other alert because `visibleAlerts()` now returns it.
    setAlerts([alert('Bedroom has stopped reporting', {
      rule_id: 'panel_offline', entity_id: 'panel.bedroom', name: 'Bedroom', seconds: 7500,
    })]);
    const { root } = mount();
    expect(rows(root).map((row) => row.textContent.trim())).toEqual(
      [expect.stringContaining('Bedroom has stopped reporting')],
    );
    expect(text(root, '.hd-alerts__age')).toBe('for 2 hours');
  });

  it('never lists the panel it is being read on', () => {
    setAlerts([alert('Bedroom has stopped reporting', {
      rule_id: 'panel_offline', entity_id: 'panel.bedroom', name: 'Bedroom', seconds: 7500,
    })]);
    setSelfPanel('bedroom');
    const { root } = mount();
    expect(rows(root)).toHaveLength(0);
  });

  it('leaves the age off something that just happened', () => {
    // "for 0 min" is noise, and worse, it reads as broken.
    setAlerts([alert('Smoke detected', { seconds: 4 })]);
    const { root } = mount();
    expect(root.querySelector('.hd-alerts__age')).toBeNull();
  });

  it('carries the severity through, so critical can look critical', () => {
    setAlerts([alert('Smoke detected', { severity: 'critical' })]);
    const { root } = mount();
    expect(rows(root)[0].classList.contains('is-critical')).toBe(true);
  });

  it('stops where the card runs out of room', () => {
    // A list that overflows its cell is a list whose last line nobody reaches,
    // and on a wall there is no scrollbar to tell you it is there.
    setAlerts(Array.from({ length: 9 }, (_, index) => alert(`Door ${index}`)));
    const { root } = mount({ max: 3 });
    expect(rows(root)).toHaveLength(3);
  });

  it('shows something rather than nothing when the limit is nonsense', () => {
    // A number field somebody cleared arrives as '' or 0. A card showing zero
    // rows while the house is on fire is the worst reading of that.
    setAlerts([alert('Smoke detected')]);
    const { root } = mount({ max: 0 });
    expect(rows(root)).toHaveLength(1);
  });
});

describe('when nothing is wrong', () => {
  it('answers the question rather than going blank', () => {
    // Unlike the resting screen, this cell was placed deliberately and holds
    // its space either way — an empty rectangle reads as broken, not as calm.
    setAlerts([]);
    const { root } = mount();
    expect(rows(root)).toHaveLength(0);
    expect(root.querySelector('.hd-alerts__quiet').hidden).toBe(false);
    expect(text(root, '.hd-alerts__quiet')).toBe('All clear');
    expect(root.dataset.quiet).toBe('true');
  });

  it('says nothing at all before the server has spoken', () => {
    // A panel that has just booted, or whose server is rebooting, knows
    // nothing. "All clear" on a wall is a claim, and it would be a false one.
    const { root } = mount();
    expect(root.querySelector('.hd-alerts__quiet').hidden).toBe(true);
  });

  it('drops the reassurance the moment there is something to say', () => {
    setAlerts([]);
    const { root } = mount();
    setAlerts([alert('Front Door is unlocked')]);
    expect(root.querySelector('.hd-alerts__quiet').hidden).toBe(true);
    expect(root.dataset.quiet).toBe('false');
  });
});

describe('keeping up', () => {
  it('repaints when the server changes its mind, not on the state tick', () => {
    // A door unlocking at 3am in a house where nothing else is happening
    // produces no state batch at all, so waiting for one would leave the card
    // silent for however long it takes somebody to turn a light on.
    setAlerts([]);
    const { root } = mount();
    setAlerts([alert('Back Door is unlocked')]);
    expect(rows(root)).toHaveLength(1);
    expect(rows(root)[0].textContent).toContain('Back Door');
  });

  it('leaves the rows alone while only the seconds move', () => {
    // `seconds` climbs on every push. Rebuilding for it would replace every row
    // several times a minute, which is the twitch that makes a UI feel cheap.
    setAlerts([alert('Front Door is unlocked', { seconds: 1200 })]);
    const { root, ctx } = mount();
    const before = rows(root)[0];

    alertsWidget.update(root, ctx);
    expect(rows(root)[0]).toBe(before);
  });

  it('does redraw once the age has actually changed words', () => {
    setAlerts([alert('Front Door is unlocked', { seconds: 1200 })]);
    const { root, ctx } = mount();

    setAlerts([alert('Front Door is unlocked', { seconds: 3600 })]);
    alertsWidget.update(root, ctx);
    expect(text(root, '.hd-alerts__age')).toBe('for 1 hour');
  });

  it('stops listening when the card leaves the page', () => {
    // The renderer calls `_destroy` when a tile is torn down; a subscription
    // that outlives its card repaints a detached node on every page change.
    const { root } = mount();
    expect(typeof root._destroy).toBe('function');
    root._destroy();
    root.remove();
    expect(() => setAlerts([alert('Front Door is unlocked')])).not.toThrow();
    expect(rows(root)).toHaveLength(0);
  });
});

describe('acting on it', () => {
  it('offers to fix the thing rather than merely restating it', () => {
    // A list you cannot act on is a list that sends you to find your phone.
    // "Front door unlocked" wants locking, and the lock is one tap away.
    setAlerts([alert('Front Door is unlocked', { entity_id: 'lock.front_door' })]);
    const { root, ctx } = mount();
    rows(root)[0].click();
    // Asked first: these are the FR-SEC-5 sensitive actions.
    expect(ctx.confirm).toHaveBeenCalled();
  });

  it('falls back to more-info where there is nothing obvious to do', () => {
    // A door *sensor* reporting open has no service that closes a door, and a
    // button that silently does nothing is worse than no button.
    setAlerts([alert('Back Door is open', { entity_id: 'binary_sensor.back_door' })]);
    const { root, ctx } = mount();
    rows(root)[0].click();
    expect(ctx.openMoreInfo).toHaveBeenCalledWith('binary_sensor.back_door');
  });

  it('opens against the current context, not the one it was drawn with', () => {
    // A card mounts before the first state snapshot arrives, so a handler that
    // captured its render-time context would act on an empty house.
    setAlerts([alert('Back Door is open', { entity_id: 'binary_sensor.back_door' })]);
    const { root, ctx } = mount();
    const later = { ...ctx, openMoreInfo: vi.fn() };

    alertsWidget.update(root, later);
    rows(root)[0].click();
    expect(later.openMoreInfo).toHaveBeenCalledWith('binary_sensor.back_door');
    expect(ctx.openMoreInfo).not.toHaveBeenCalled();
  });

  it('offers no tap at all on a dark panel', () => {
    /* D12: `remedyFor` has no rung for a `panel.` entity, so the button this
     * row used to be fell through to more-info against a state that does not
     * exist — an unknown readout and no controls, during an outage. A row
     * that states a fact is a <div>, not a greyed-out button. */
    setAlerts([alert('Bedroom has stopped reporting', {
      rule_id: 'panel_offline', entity_id: 'panel.bedroom', name: 'Bedroom', seconds: 7500,
    })]);
    const { root, ctx } = mount();
    const [row] = rows(root);
    expect(row.tagName).toBe('DIV');
    expect(row.hasAttribute('type')).toBe(false);
    expect(row.hasAttribute('disabled')).toBe(false);
    expect(row.classList.contains('hd-alerts__item--report')).toBe(true);
    row.click();
    expect(ctx.openMoreInfo).not.toHaveBeenCalled();
    expect(ctx.callService).not.toHaveBeenCalled();
  });

  it('still makes every other row a button', () => {
    // The carve-out is a carve-out: a house alert beside a fleet one keeps its
    // tap, and the two rows sit in the same list at the same strength.
    setAlerts([
      alert('Bedroom has stopped reporting', {
        rule_id: 'panel_offline', entity_id: 'panel.bedroom', name: 'Bedroom', seconds: 7500,
      }),
      alert('Back Door is open', { entity_id: 'binary_sensor.back_door' }),
    ]);
    const { root, ctx } = mount();
    expect(rows(root).map((row) => row.tagName)).toEqual(['DIV', 'BUTTON']);
    rows(root)[1].click();
    expect(ctx.openMoreInfo).toHaveBeenCalledWith('binary_sensor.back_door');
  });

  it('announces itself politely rather than interrupting', () => {
    const { root } = mount();
    expect(root.getAttribute('role')).toBe('status');
    expect(root.getAttribute('aria-live')).toBe('polite');
  });
});
