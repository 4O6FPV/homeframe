/**
 * The status strip.
 *
 * The behaviour that matters is what it *declines* to say: a strip that reports
 * inventory instead of exceptions is decoration, and the tests below are mostly
 * about silence — a locked lock, a closed blind, and an unavailable entity all
 * produce nothing.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import {
  statusWidget, summarise, alertPhrase, phrase, CATEGORIES,
  planChipRow, applyChipPlan, naturalChipWidth, fitChips, unresponsiveEntities, UNRESPONSIVE_AFTER_MS,
  unresponsiveLabel, unresponsiveSkipDomains, unresponsiveEnabled,
} from './status.js';
import { _resetPeople } from '../core/people.js';
import { resetAlerts, setAlertScope, setAlerts } from '../core/alerts.js';
import { _resetHealth, setHaConnected } from '../core/health.js';
import { _resetIgnored, loadIgnored } from '../core/ignored.js';
import { setResting } from '../core/rest.js';
import { closeControlSheet } from '../core/sheet.js';

function on(extra = {}) {
  return { state: 'on', attributes: {}, ...extra };
}

function ctxFor(states, config = {}, extra = {}) {
  return {
    config,
    states,
    state: null,
    mode: 'runtime',
    callService: vi.fn(() => Promise.resolve()),
    // Alerts act through the same confirm path as a tile, so the fake needs
    // to answer it — a missing `confirm` would silently refuse every action.
    confirm: vi.fn(() => Promise.resolve(true)),
    openMoreInfo: vi.fn(),
    notify: vi.fn(),
    // Merged last so the 123 tests written before batch 1a keep exactly the
    // context they had: no `dashboard`, which means the whole house (D-a).
    ...extra,
  };
}

function mount(states, config = {}, extra = {}) {
  const ctx = ctxFor(states, config, extra);
  const root = statusWidget.render(ctx);
  document.body.append(root);
  return { root, ctx };
}

function chipText(root) {
  // Visible chips only: the fold chip ("+N more") is always in the DOM and
  // simply hidden while everything fits, and a folded-away chip keeps its
  // element. What the strip *says* is what is not hidden.
  return [...root.querySelectorAll('.hd-summary__chip')]
    .filter((n) => !n.hidden)
    .map((n) => n.textContent);
}

beforeEach(() => {
  document.body.replaceChildren();
  // Module-level, and shared by three surfaces on purpose — so a test that left
  // alerts set would leak into the next one.
  resetAlerts();
  // Same reasoning: a case that took Home Assistant down must not leave every
  // later strip reporting an outage.
  _resetHealth();
});

afterEach(() => {
  closeControlSheet();
  resetAlerts();
});

describe('what it reports', () => {
  it('names what is on rather than counting what exists', () => {
    const { root } = mount({
      'light.a': on(),
      'light.b': on(),
      'light.c': { state: 'off', attributes: {} },
    });
    expect(chipText(root)).toEqual(['2 lights on']);
  });

  it('says nothing at all when the house is at rest', () => {
    const { root } = mount({
      'light.a': { state: 'off', attributes: {} },
      'lock.front': { state: 'locked', attributes: {} },
      'cover.blind': { state: 'closed', attributes: {} },
    });
    expect(chipText(root)).toEqual([]);
    expect(root.querySelector('.hd-summary__quiet').hidden).toBe(false);
    expect(root.dataset.quiet).toBe('true');
  });

  it('hides the resting message the moment there is something to say', () => {
    const { root, ctx } = mount({ 'light.a': { state: 'off', attributes: {} } });
    expect(root.querySelector('.hd-summary__quiet').hidden).toBe(false);

    statusWidget.update(root, { ...ctx, states: { 'light.a': on() } });
    expect(root.querySelector('.hd-summary__quiet').hidden).toBe(true);
    expect(root.dataset.quiet).toBe('false');
  });

  it('puts an unlocked door ahead of a room full of lamps', () => {
    // Ordering is by consequence, not by count — that is what makes reading
    // left-to-right and stopping when satisfied a sound strategy.
    const { root } = mount({
      'light.a': on(),
      'light.b': on(),
      'light.c': on(),
      'lock.front': { state: 'unlocked', attributes: { friendly_name: 'Front door' } },
    });
    expect(chipText(root)).toEqual(['Front door unlocked', '3 lights on']);
  });

  it('names a single item instead of counting to one', () => {
    // "1 door open" withholds the one fact the panel already knows. A count
    // is the honest summary of many; of one, the name is.
    const { root } = mount({ 'light.a': on({ attributes: { friendly_name: 'Desk lamp' } }) });
    expect(chipText(root)).toEqual(['Desk lamp on']);
  });

  it('falls back to the id-derived name when there is no friendly_name', () => {
    // An entity with no friendly_name still gets named — `light.desk_lamp`
    // reads "Desk lamp", which beats "1 light on" and never renders blank.
    const { root } = mount({ 'light.desk_lamp': on() });
    expect(chipText(root)).toEqual(['Desk lamp on']);
  });

  it('keeps counts for two or more', () => {
    const { root } = mount({
      'binary_sensor.front_gate': { state: 'on', attributes: { device_class: 'door' } },
      'binary_sensor.back_door': { state: 'on', attributes: { device_class: 'door' } },
    });
    expect(chipText(root)).toEqual(['2 doors open']);
  });

  it('names the one open door', () => {
    const { root } = mount({
      'binary_sensor.front_gate': {
        state: 'on',
        attributes: { device_class: 'door', friendly_name: 'Front gate' },
      },
    });
    expect(chipText(root)).toEqual(['Front gate open']);
  });

  it('sheds integration suffix noise from a long name', () => {
    // "Front Gate Sensor Door open" clipped mid-word on the desk's strip —
    // the taxonomy words are the integration talking, not the house.
    const { root } = mount({
      'binary_sensor.front_gate_sensor_door': {
        state: 'on',
        attributes: { device_class: 'door', friendly_name: 'Front Gate Sensor Door' },
      },
    });
    expect(chipText(root)).toEqual(['Front Gate open']);
  });

  it('never trims a short name into ambiguity', () => {
    const { root } = mount({
      'binary_sensor.garage': {
        state: 'on',
        attributes: { device_class: 'door', friendly_name: 'Garage Sensor' },
      },
    });
    expect(chipText(root)).toEqual(['Garage Sensor open']);
  });
});

describe('what it declines to report', () => {
  it('ignores an unavailable entity rather than counting it as off or on', () => {
    const { root } = mount({
      'light.a': on(),
      'light.b': { state: 'unavailable', attributes: {} },
    });
    expect(chipText(root)).toEqual(['A on']);
  });

  it('honours the never-report list', () => {
    // The always-on hallway lamp would otherwise pin a chip to the strip
    // forever, which trains people to stop reading it.
    const { root } = mount(
      { 'light.a': on(), 'light.always': on() },
      { exclude: ['light.always'] },
    );
    expect(chipText(root)).toEqual(['A on']);
  });

  it('drops a whole category when it is switched off', () => {
    const { root } = mount({ 'light.a': on(), 'fan.b': on() }, { categories: ['fans'] });
    expect(chipText(root)).toEqual(['B on']);
  });

  it('counts an entity once even when two categories would take it', () => {
    const states = {
      'binary_sensor.garage': { state: 'on', attributes: { device_class: 'garage_door' } },
    };
    const entries = summarise(states);
    expect(entries.reduce((total, entry) => total + entry.entityIds.length, 0)).toBe(1);
  });

  it('survives a state map that is empty or missing', () => {
    expect(summarise(undefined)).toEqual([]);
    expect(summarise({})).toEqual([]);
    expect(summarise({ 'light.a': null })).toEqual([]);
  });
});

describe('every chip is a control', () => {
  it('opens a sheet listing the exact entities behind the chip', () => {
    const { root } = mount({ 'light.a': on(), 'light.b': on() });
    root.querySelector('.hd-summary__chip').click();

    const sheet = document.querySelector('.hd-sheet');
    expect(sheet).not.toBeNull();
    expect(sheet.querySelectorAll('.hd-group-row')).toHaveLength(2);
    expect(sheet.textContent).toContain('2 lights on');
  });

  it('offers the bulk action as one call, not one per entity', () => {
    // N calls arrive staggered and make six blinds move like a wave.
    const { root, ctx } = mount({ 'cover.a': on(), 'cover.b': on() });
    root.querySelector('.hd-summary__chip').click();
    document.querySelector('.hd-summary-sheet__all').click();

    expect(ctx.callService).toHaveBeenCalledTimes(1);
    expect(ctx.callService).toHaveBeenCalledWith('cover', 'close_cover', {
      target: { entity_id: ['cover.a', 'cover.b'] },
    });
  });

  it('offers no bulk action for something with no opposite', () => {
    // There is no service that closes a door somebody left open.
    const { root } = mount({
      'binary_sensor.back': { state: 'on', attributes: { device_class: 'door' } },
    });
    root.querySelector('.hd-summary__chip').click();
    expect(document.querySelector('.hd-summary-sheet__all')).toBeNull();
  });

  it('sends each row its own domain-correct opposite', () => {
    const { root, ctx } = mount({ 'lock.front': { state: 'unlocked', attributes: {} } });
    root.querySelector('.hd-summary__chip').click();
    document.querySelector('.hd-group-row').click();

    expect(ctx.callService).toHaveBeenCalledWith('lock', 'lock', {
      target: { entity_id: 'lock.front' },
    });
  });

  it('does not let a failed service call reach the console', async () => {
    const ctx = ctxFor({ 'light.a': on() });
    ctx.callService = vi.fn(() => Promise.reject(new Error('offline')));
    const root = statusWidget.render(ctx);
    document.body.append(root);
    root.querySelector('.hd-summary__chip').click();
    expect(() => document.querySelector('.hd-summary-sheet__all').click()).not.toThrow();
    await Promise.resolve();
  });
});

describe('not flickering', () => {
  it('leaves the chips alone when the counts have not changed', () => {
    // A house with motion sensors in it produces state batches several times a
    // minute. Rebuilding the chips each time restarts their entry animation,
    // which is precisely the twitch that makes a UI feel cheap.
    const { root, ctx } = mount({ 'light.a': on(), 'sensor.x': { state: '1', attributes: {} } });
    const before = root.querySelector('.hd-summary__chip');

    statusWidget.update(root, {
      ...ctx,
      states: { 'light.a': on({ attributes: { brightness: 12 } }), 'sensor.x': { state: '2', attributes: {} } },
    });

    expect(root.querySelector('.hd-summary__chip')).toBe(before);
  });

  it('does rebuild when a count actually moves', () => {
    const { root, ctx } = mount({ 'light.a': on() });
    const before = root.querySelector('.hd-summary__chip');
    statusWidget.update(root, { ...ctx, states: { 'light.a': on(), 'light.b': on() } });
    expect(root.querySelector('.hd-summary__chip')).not.toBe(before);
    expect(chipText(root)).toEqual(['2 lights on']);
  });

  it('announces itself politely rather than interrupting', () => {
    const { root } = mount({});
    const live = root.querySelector('.hd-summary__live');
    expect(live.getAttribute('role')).toBe('status');
    expect(live.getAttribute('aria-live')).toBe('polite');
    // The clock lives *outside* the live region: a region that announced the
    // time every minute would be the chattiest thing in the house.
    expect(live.querySelector('.hd-summary__clock')).toBeNull();
    expect(root.querySelector('.hd-summary__clock')).not.toBeNull();
  });
});

describe('alerts', () => {
  // The strip does not work these out. An alert is a state plus a *duration* —
  // "unlocked for twenty minutes" — and a duration needs one clock, so the
  // server keeps it and the panel is told. See `core/alerts.js`.

  const alert = (text, extra = {}) => ({
    rule_id: 'r', entity_id: 'lock.front_door', text, severity: 'warning', seconds: 0, ...extra,
  });

  it('adds nothing when nothing is wrong', () => {
    // The whole point of the feature on this surface: a strip that gained a
    // permanent "0 alerts" would be the inventory it exists not to be.
    setAlerts([]);
    const { root } = mount({ 'light.a': on() });
    expect(chipText(root)).toEqual(['A on']);
  });

  it('counts two and up, so the strip keeps its width', () => {
    // Two sentences side by side would push everything else off the end of a
    // strip that shares its row with the tabs; three would be inventory.
    setAlerts([alert('Front Door is unlocked'), alert('Garage is open')]);
    const { root } = mount({});
    expect(chipText(root)).toEqual(['2 alerts']);
  });

  it('names the one thing when there is exactly one', () => {
    // "1 alert" made you stop and tap to learn the one fact the panel already
    // had — the exact 3-metre case the strip exists to answer, and the same
    // rule the counted-category chips have followed all along.
    setAlerts([alert('Front Door is unlocked')]);
    const { root } = mount({});
    expect(chipText(root)).toEqual(['Front Door is unlocked']);
  });

  it('puts what is wrong ahead of what is merely happening', () => {
    // Same rule as the categories, one rung further up: nothing the house is
    // doing outranks something that has been wrong for twenty minutes.
    setAlerts([alert('Front Door is unlocked')]);
    const { root } = mount({ 'light.a': on(), 'lock.back': { state: 'unlocked', attributes: {} } });
    expect(chipText(root)).toEqual(['Front Door is unlocked', 'Back unlocked', 'A on']);
  });

  it('does not let an alert sit next to "All quiet"', () => {
    // An alert with no category behind it — a window nothing here claims —
    // would otherwise leave the strip reassuring somebody about it.
    setAlerts([alert('Loft window is open', { entity_id: 'binary_sensor.loft' })]);
    const { root } = mount({});
    expect(root.querySelector('.hd-summary__quiet').hidden).toBe(true);
    expect(root.dataset.quiet).toBe('false');
  });

  it('appears without waiting for the house to do something else', () => {
    // Alerts arrive on their own message. A door unlocking at 3am produces no
    // state batch, so a strip that only repainted on one would stay silent
    // until somebody turned a light on.
    const { root } = mount({});
    setAlerts([alert('Front Door is unlocked')]);
    expect(chipText(root)).toEqual(['Front Door is unlocked']);
  });

  it('stops listening when the strip leaves the page', () => {
    // The renderer calls `_destroy` when a tile is torn down; a subscription
    // that outlives its strip repaints a detached node on every page change.
    const { root } = mount({});
    root._destroy();
    root.remove();
    setAlerts([alert('Front Door is unlocked')]);
    expect(chipText(root)).toEqual([]);
  });

  it('shows a critical alert as critical', () => {
    // Smoke and a lamp left on are not the same news, and this is the one chip
    // that can be carrying either.
    setAlerts([alert('Smoke detected', { severity: 'critical' })]);
    const { root } = mount({});
    expect(root.querySelector('.hd-summary__chip').classList.contains('is-critical')).toBe(true);
  });

  it('can be left off a strip that is only meant to report devices', () => {
    setAlerts([alert('Front Door is unlocked')]);
    const { root } = mount({ 'light.a': on() }, { alerts: false });
    expect(chipText(root)).toEqual(['A on']);
  });

  it('spells them out on tap, since the chip only counts', () => {
    setAlerts([alert('Front Door is unlocked', { seconds: 1200 })]);
    const { root } = mount({});
    root.querySelector('.hd-summary__chip').click();

    const sheet = document.querySelector('.hd-sheet');
    expect(sheet.textContent).toContain('Front Door is unlocked');
    expect(sheet.textContent).toContain('for 20 min');
  });

  it('lists what is wrong now, not what was wrong when the chip was drawn', () => {
    // The chip survives any update that left its count alone, so a sheet built
    // at render time would show ages from ten minutes ago.
    setAlerts([alert('Front Door is unlocked', { seconds: 60 })]);
    const { root } = mount({});
    setAlerts([alert('Front Door is unlocked', { seconds: 3600 })]);
    root.querySelector('.hd-summary__chip').click();
    expect(document.querySelector('.hd-sheet').textContent).toContain('for 1 hour');
  });

  it('opens nothing when the alert cleared while the page was hidden', () => {
    // A strip on a page nobody is looking at gets no repaint, so its chip can
    // outlive the alert behind it. A sheet reading "0 alerts" is worse than a
    // tap that does nothing.
    setAlerts([alert('Front Door is unlocked')]);
    const { root } = mount({});
    root.remove();
    setAlerts([]);
    root.querySelector('.hd-summary__chip').click();
    expect(document.querySelector('.hd-sheet')).toBeNull();
  });

  it('offers to fix the thing that is wrong, one tap from reading it', () => {
    setAlerts([alert('Front Door is unlocked')]);
    const { root, ctx } = mount({});
    root.querySelector('.hd-summary__chip').click();
    document.querySelector('.hd-summary-sheet__alert').click();

    // A lock wants locking. Asked first — FR-SEC-5 sensitive actions.
    expect(ctx.confirm).toHaveBeenCalled();
    // And the sheet goes with it: two stacked overlays cost two dismissals to
    // get out of on a panel with no keyboard.
    expect(document.querySelector('.hd-sheet')).toBeNull();
  });

  it('lists the set the chip counted, not the whole house', () => {
    /* The label was already computed from `visibleAlerts()` while the sheet
     * opened `currentAlerts()`, so a board scoped to one rule said "1 alert"
     * and then listed the house. Same bug class as the fleet carve-out, from
     * the other side. */
    setAlerts([
      alert('Front Door is unlocked', { rule_id: 'doors_unlocked' }),
      alert('Garage is open', { rule_id: 'garage_open', entity_id: 'cover.garage' }),
    ]);
    setAlertScope({ alert_rules: ['garage_open'] });
    const { root } = mount({});
    expect(chipText(root)).toEqual(['Garage is open']);

    root.querySelector('.hd-summary__chip').click();
    const rows = [...document.querySelectorAll('.hd-summary-sheet__alert')];
    expect(rows.map((r) => r.dataset.entity)).toEqual(['cover.garage']);
  });
});

/**
 * A panel standing dark gets its own chip.
 *
 * "3 alerts" on the one screen still lit is how a wall sat dark for six and a
 * half hours while the server knew within a minute. The fleet is not one more
 * thing wrong in the house; it is the thing that decides whether the house is
 * being reported at all.
 */
describe('panel health', () => {
  const down = (extra = {}) => ({
    rule_id: 'panel_offline', entity_id: 'panel.bedroom', name: 'Bedroom',
    text: 'Bedroom has stopped reporting', severity: 'warning', seconds: 7500, ...extra,
  });
  const door = () => ({
    rule_id: 'doors_unlocked', entity_id: 'lock.front_door', text: 'Front Door is unlocked',
    severity: 'warning', seconds: 0,
  });
  const specsOf = (root) => [...root.querySelectorAll('.hd-summary__chip')]
    .map((n) => n.dataset.category);

  it('names the room and how long', () => {
    setAlerts([down()]);
    const { root } = mount({});
    expect(chipText(root)).toEqual(['Bedroom panel offline 2h']);
  });

  it("keeps the operator's casing and never doubles the word", () => {
    // It is their name for the thing. "Kitchen Panel panel offline" is a chip
    // nobody wrote.
    setAlerts([down({ name: 'Bedroom Panel' })]);
    const { root } = mount({});
    expect(chipText(root)).toEqual(['Bedroom Panel offline 2h']);
  });

  it('falls back to the entity id when the backend is older than this bundle', () => {
    // The two deploy separately, and a chip must still say something true.
    // Never the rendered sentence: that is editable data.
    setAlerts([down({ name: undefined })]);
    const { root } = mount({});
    expect(chipText(root)).toEqual(['bedroom panel offline 2h']);
  });

  it('counts two and up', () => {
    setAlerts([down(), down({ entity_id: 'panel.kitchen', name: 'Kitchen', seconds: 900 })]);
    const { root } = mount({});
    expect(chipText(root)).toEqual(['2 panels offline']);
  });

  it('sits after the house being unreachable and before the house\'s own alerts', () => {
    /* The order IS the overflow fold — it eats from the tail — so a dark wall
     * survives a strip that also has an open door. Asserted on `specs`, never
     * on rendered geometry. */
    setHaConnected(false);
    setAlerts([down(), door()]);
    const { root } = mount({ 'light.a': on() });
    expect(specsOf(root).slice(0, 3)).toEqual(['ha-offline', 'panel-health', 'alerts']);
  });

  it('outranks the faces, which is what costs the desk both of them', () => {
    /* The measured consequence of the ordering, pinned so it is a decision
     * and not an accident. On the 1280x720 desk wall with the bar up, the
     * strip had room for three chips: adding a fourth at the HEAD folds two
     * from the TAIL, and the tail is the people. Measured in the matrix dump
     * for all four desk pages: ["Office playing","GEAlex","HASam"]
     * became ["2 panels offline","Office playing","+2 more"].
     *
     * That is the intended priority — the faces already sit at the tail
     * "deliberately", because a face must fold before an open gate does, and
     * a wall standing dark is the same class of fact. Nothing measures it,
     * because no invariant says a person chip stays visible; this does. */
    setAlerts([down()]);
    const { root } = mount({
      'person.alex': {
        entity_id: 'person.alex', state: 'home',
        attributes: { friendly_name: 'Alex Man' }, last_changed: new Date().toISOString(),
      },
    });
    const specs = specsOf(root);
    expect(specs.indexOf('panel-health')).toBeLessThan(specs.indexOf('person-person.alex'));
  });

  it('stops the generic chip double-counting the fleet', () => {
    // One panel down and one door open used to read "2 alerts", which named
    // neither.
    setAlerts([down(), door()]);
    const { root } = mount({});
    expect(chipText(root)).toEqual(['Bedroom panel offline 2h', 'Front Door is unlocked']);
  });

  it('is urgent, not dangerous', () => {
    // `critical` is the colour for the house being unsafe, and the rule's own
    // severity is `warning`. Borrowing the loudest colour is how the loudest
    // colour stops meaning anything.
    setAlerts([down({ severity: 'critical' })]);
    const { root } = mount({});
    const chip = [...root.querySelectorAll('.hd-summary__chip')]
      .find((n) => n.dataset.category === 'panel-health');
    expect(chip.classList.contains('is-critical')).toBe(false);
  });

  it("obeys this strip's own exclude list", () => {
    // `exclude` reached the category pass and not the alerts, so a panel you
    // had told THIS strip to stop mentioning came back as an alert.
    setAlerts([down()]);
    const { root } = mount({}, { exclude: ['panel.bedroom'] });
    expect(specsOf(root)).not.toContain('panel-health');
  });

  it('obeys the strip being told not to report alerts at all', () => {
    setAlerts([down()]);
    const { root } = mount({}, { alerts: false });
    expect(specsOf(root)).not.toContain('panel-health');
  });

  it('opens a sheet of rooms and ages with nothing to press', () => {
    /* There is no service that reboots a Pi from here, and `remedyFor`
     * returns null for a `panel.` entity — its fallback would open more-info
     * over a state that does not exist. Rows, not disabled buttons: `disabled`
     * greys the most urgent thing on the surface and still announces a control
     * that is not there. */
    setAlerts([down(), down({ entity_id: 'panel.kitchen', name: 'Kitchen', seconds: 900 })]);
    const { root } = mount({});
    [...root.querySelectorAll('.hd-summary__chip')]
      .find((n) => n.dataset.category === 'panel-health').click();

    const rows = [...document.querySelectorAll('.hd-summary-sheet__alert--report')];
    expect(rows.map((r) => r.dataset.entity)).toEqual(['panel.bedroom', 'panel.kitchen']);
    expect(rows.map((r) => r.tagName)).toEqual(['DIV', 'DIV']);
    for (const row of rows) {
      expect(row.hasAttribute('disabled')).toBe(false);
      expect(row.dataset.service).toBeUndefined();
    }
    expect(document.querySelector('.hd-sheet').textContent).toContain('2 panels offline');
    expect(rows[0].textContent).toContain('offline 2 hours');
  });

  it('repaints when its words change and not once a scan', () => {
    /* The signature carries the RENDERED short form, not the raw seconds —
     * the same discipline `setAlerts` applies when it compares text. A chip
     * rebuilt on every state batch would restart its entry animation several
     * times a minute, which is the flicker the signature exists to stop.
     *
     * Driven through `update`, not through `setAlerts` alone: `setAlerts`
     * already refuses to notify when only the age moved, so a test that
     * pushed and waited would pass without the signature term existing. */
    const chipOf = (root) => [...root.querySelectorAll('.hd-summary__chip')]
      .find((n) => n.dataset.category === 'panel-health');

    setAlerts([down({ seconds: 7500 })]);
    const { root, ctx } = mount({});
    const chip = chipOf(root);
    expect(chip.textContent).toBe('Bedroom panel offline 2h');

    setAlerts([down({ seconds: 7530 })]);
    statusWidget.update(root, ctx);
    expect(chipOf(root)).toBe(chip);

    setAlerts([down({ seconds: 3601 })]);
    statusWidget.update(root, ctx);
    expect(chipOf(root)).not.toBe(chip);
    expect(chipOf(root).textContent).toBe('Bedroom panel offline 1h');
  });

  it('holds still while two panels age, and rebuilds when one is a different panel', () => {
    /* The case the count-only label creates. With two down the chip says "2
     * panels offline" and names no clock, so a signature built from each
     * panel's own age moved every minute under words that did not — and this
     * signature guards the WHOLE chip row, so the strip restarted its entry
     * animation several times an hour. The ids stay in the term because the
     * label cannot tell bedroom-and-desk from bedroom-and-kitchen, and an id
     * does not tick.
     *
     * Ten and fifteen minutes, deliberately: `sinceShort` counts whole
     * minutes below the hour, so this is where the old term moved fastest.
     * Two hours apart it buckets to "2h" and the defect would hide. */
    const chipOf = (root) => [...root.querySelectorAll('.hd-summary__chip')]
      .find((n) => n.dataset.category === 'panel-health');

    setAlerts([down({ seconds: 600 }), down({ entity_id: 'panel.desk', name: 'Desk', seconds: 900 })]);
    const { root, ctx } = mount({});
    const chip = chipOf(root);
    expect(chip.textContent).toBe('2 panels offline');

    // Both age a whole minute. Same words, same panels: same chip.
    setAlerts([down({ seconds: 660 }), down({ entity_id: 'panel.desk', name: 'Desk', seconds: 960 })]);
    statusWidget.update(root, ctx);
    expect(chipOf(root)).toBe(chip);

    // A different wall goes dark in the desk's place. Same words, other
    // subject — and the sheet behind the chip is a different list.
    setAlerts([down({ seconds: 660 }), down({ entity_id: 'panel.kitchen', name: 'Kitchen', seconds: 960 })]);
    statusWidget.update(root, ctx);
    expect(chipOf(root)).not.toBe(chip);
    expect(chipOf(root).textContent).toBe('2 panels offline');
  });

  it('survives the fold that eats a lamp', () => {
    /* Not through rendered geometry: `foldChips` reads `naturalChipWidth` and
     * `offsetWidth`, both 0 in jsdom, so nothing ever folds and such a test
     * would pass unconditionally. The pure function is fed instead, with the
     * widths in `specs` order — the panel chip is second, ahead of every
     * category, so a width that folds the lights still leaves it visible. */
    const widths = [120, 180, 90, 90, 90];   // panel-health, alerts, then lamps
    const plan = planChipRow(widths, { available: 340, gap: 8, moreWidth: 70 });
    expect(plan.hidden).toBeGreaterThan(0);
    expect(plan.visible).toBeGreaterThanOrEqual(1);
  });

  it('colours the fold when even it is folded away', () => {
    // A 393px phone folds every chip. The "+N more" wears the loudest tone it
    // is hiding, so a dark wall still changes the strip's colour from across
    // the room on the one board where nothing else survives.
    const more = document.createElement('span');
    applyChipPlan(
      { chipEls: [], chipSpecs: [{ tone: 'alert', critical: false }], more },
      { visible: 0, hidden: 1 },
    );
    expect(more.classList.contains('hd-summary__chip--alert')).toBe(true);
    expect(more.classList.contains('is-critical')).toBe(false);
    expect(more.hidden).toBe(false);
  });
});

describe('vocabulary', () => {
  it('reads as English at one and at many', () => {
    // Not a generic "singular ≠ plural" rule: "unlocked", "playing" and
    // "running" are correctly identical in both, and asserting otherwise would
    // force a wrong word into the strip to satisfy a test.
    const say = (key, count) => phrase(CATEGORIES.find((c) => c.key === key), count);
    expect(say('lights', 1)).toBe('1 light on');
    expect(say('lights', 4)).toBe('4 lights on');
    expect(say('doors', 1)).toBe('1 door open');
    expect(say('doors', 2)).toBe('2 doors open');
    expect(say('locks', 1)).toBe('1 unlocked');
    expect(say('media', 3)).toBe('3 playing');
  });

  it('reads as English about alerts too', () => {
    // One names itself; several count. `alertPhrase` still accepts a bare
    // number, which is what the sheet title and the fold count pass.
    expect(alertPhrase([{ text: 'Front Door is unlocked' }]))
      .toBe('Front Door is unlocked');
    expect(alertPhrase([{ text: 'a' }, { text: 'b' }])).toBe('2 alerts');
    expect(alertPhrase(1)).toBe('1 alert');
    expect(alertPhrase(4)).toBe('4 alerts');
  });

  it('gives every category both forms', () => {
    for (const category of CATEGORIES) {
      expect(category.singular).toBeTruthy();
      expect(category.plural).toBeTruthy();
    }
  });

  it('gives every actionable category a bulk label', () => {
    for (const category of CATEGORIES) {
      if (category.off) expect(typeof category.bulk(2)).toBe('string');
    }
  });
});

describe('the chrome clock', () => {
  // The glance layer's anchor: the strip carries the time while the panel is
  // awake, in the same position in every phase. It repaints on the minute
  // boundary — a clock with no seconds has no business waking sixty times a
  // minute on a Pi.

  const clockText = (root) => root.querySelector('.hd-summary__clock').textContent;

  afterEach(() => {
    vi.useRealTimers();
    setResting(false);
  });

  it('lets the minute pass while the panel rests, and repays it on wake', () => {
    // MEASURED on the kitchen (2026-09-15): under the opaque ambient face the
    // strip still repainted its clock on the minute — a presented frame for a
    // chrome nobody could see, and the one (at :00.14) that carried the
    // resting clock's stale minute back onto the glass.
    vi.useFakeTimers({ now: new Date(2026, 6, 30, 18, 42, 12) });
    setResting(true);
    const { root } = mount({});
    vi.advanceTimersByTime(48_000);
    expect(clockText(root)).toContain('6:42');
    setResting(false);
    expect(clockText(root)).toContain('6:43');
    expect(vi.getTimerCount()).toBe(1);
  });

  it('a rest that crossed no boundary repays nothing', () => {
    vi.useFakeTimers({ now: new Date(2026, 6, 30, 18, 42, 12) });
    setResting(true);
    const { root } = mount({});
    vi.advanceTimersByTime(10_000);
    setResting(false);
    expect(clockText(root)).toContain('6:42');
  });

  it('renders the time immediately, before any timer has fired', () => {
    vi.useFakeTimers({ now: new Date(2026, 6, 30, 18, 42, 12) });
    const { root } = mount({});
    expect(clockText(root)).toContain('6:42');
  });

  it('sets the meridiem small, apart from the datum', () => {
    vi.useFakeTimers({ now: new Date(2026, 6, 30, 18, 42, 12) });
    const { root } = mount({});
    const suffix = root.querySelector('.hd-summary__clock-suffix');
    expect(suffix).not.toBeNull();
    expect(suffix.textContent.trim()).toMatch(/^[AP]M$/);
  });

  it('holds one timer and does not tick between minute boundaries', () => {
    vi.useFakeTimers({ now: new Date(2026, 6, 30, 18, 42, 12) });
    const { root } = mount({});
    expect(vi.getTimerCount()).toBe(1);
    // 47 one-second steps: still 6:42, still one armed timer, no churn.
    for (let i = 0; i < 47; i += 1) vi.advanceTimersByTime(1000);
    expect(clockText(root)).toContain('6:42');
    expect(vi.getTimerCount()).toBe(1);
  });

  it('repaints exactly on the minute boundary', () => {
    vi.useFakeTimers({ now: new Date(2026, 6, 30, 18, 42, 12) });
    const { root } = mount({});
    vi.advanceTimersByTime(47_999);
    expect(clockText(root)).toContain('6:42');
    vi.advanceTimersByTime(1);
    expect(clockText(root)).toContain('6:43');
  });

  it('keeps landing on the boundary, minute after minute', () => {
    vi.useFakeTimers({ now: new Date(2026, 6, 30, 18, 59, 30) });
    const { root } = mount({});
    vi.advanceTimersByTime(30_000);
    expect(clockText(root)).toContain('7:00');
    vi.advanceTimersByTime(60_000);
    expect(clockText(root)).toContain('7:01');
  });

  it('stops the timer when the strip leaves the page', () => {
    vi.useFakeTimers({ now: new Date(2026, 6, 30, 18, 42, 12) });
    const { root } = mount({});
    root._destroy();
    root.remove();
    expect(vi.getTimerCount()).toBe(0);
  });
});

describe('the strip keeps its weather where the phone needs it (RUNTIME-FIX #6)', () => {
  // The boards carry no weather tile, so this strip is the phone's ONE weather.
  // The date and conditions are separate spans so a narrow held strip can drop
  // the date and keep the temperature; a wall renders both, byte-identical.
  it('splits date and conditions into their own spans', () => {
    const { root } = mount(
      { 'weather.forecast_home': { state: 'partlycloudy', attributes: { temperature: 84 } } },
      { weather_entity: 'weather.forecast_home' },
    );
    const context = root.querySelector('.hd-summary__context');
    expect(context.querySelector('.hd-summary__context-date')).not.toBeNull();
    const wx = context.querySelector('.hd-summary__context-wx');
    expect(wx).not.toBeNull();
    expect(wx.textContent).toContain('84°');
  });

  it('omits the weather span when the house has no temperature — the date still stands', () => {
    const { root } = mount({}, {});
    const context = root.querySelector('.hd-summary__context');
    expect(context.querySelector('.hd-summary__context-wx')).toBeNull();
    expect(context.querySelector('.hd-summary__context-date')).not.toBeNull();
  });

  it('does not rebuild the context when nothing in it changed (board-5)', () => {
    // Every state batch ran update(), and update() rebuilt the date and the
    // weather spans whether or not a character of them had moved: a DOM
    // replace, a style recalc and a paint per batch, for the same text.
    const { root, ctx } = mount(
      { 'weather.forecast_home': { state: 'partlycloudy', attributes: { temperature: 84 } } },
      { weather_entity: 'weather.forecast_home' },
    );
    const date = root.querySelector('.hd-summary__context-date');
    const wx = root.querySelector('.hd-summary__context-wx');
    statusWidget.update(root, ctx);
    expect(root.querySelector('.hd-summary__context-date')).toBe(date);
    expect(root.querySelector('.hd-summary__context-wx')).toBe(wx);
  });

  it('rebuilds it the moment the weather moves', () => {
    const { root, ctx } = mount(
      { 'weather.forecast_home': { state: 'partlycloudy', attributes: { temperature: 84 } } },
      { weather_entity: 'weather.forecast_home' },
    );
    statusWidget.update(root, {
      ...ctx,
      states: { 'weather.forecast_home': { state: 'sunny', attributes: { temperature: 85 } } },
    });
    expect(root.querySelector('.hd-summary__context-wx').textContent).toContain('85°');
  });
});

describe('naming the singular (adversarial)', () => {
  it('phrase without a name keeps the counted form', () => {
    const doors = CATEGORIES.find((c) => c.key === 'doors');
    expect(phrase(doors, 1)).toBe('1 door open');
    expect(phrase(doors, 1, '')).toBe('1 door open');
  });

  it('phrase at zero stays plural and never crashes', () => {
    // `summarise` filters empty categories before any chip is built, so this
    // is the direct-call contract: a zero is a countable fact, not an error.
    const doors = CATEGORIES.find((c) => c.key === 'doors');
    expect(phrase(doors, 0)).toBe('0 doors open');
  });

  it('every category has a verb for its named singular', () => {
    for (const category of CATEGORIES) {
      expect(category.verb, `${category.key} has no verb`).toBeTruthy();
    }
  });

  it('rebuilds the chip when the one open door becomes a different door', () => {
    // The count never moves, but the chip carries a *name* now — a signature
    // keyed on counts alone would leave "Front gate open" on screen while the
    // back door was the one standing open.
    const gate = {
      state: 'on',
      attributes: { device_class: 'door', friendly_name: 'Front gate' },
    };
    const back = {
      state: 'on',
      attributes: { device_class: 'door', friendly_name: 'Back door' },
    };
    const { root, ctx } = mount({ 'binary_sensor.front_gate': gate });
    expect(chipText(root)).toEqual(['Front gate open']);
    statusWidget.update(root, {
      ...ctx,
      states: {
        'binary_sensor.front_gate': { ...gate, state: 'off' },
        'binary_sensor.back_door': back,
      },
    });
    expect(chipText(root)).toEqual(['Back door open']);
  });

  it('titles the sheet with the same name the chip wears', () => {
    // A *lock* rather than a door: the door chip is a report now and opens
    // nothing (see the actionable/report split below). The naming contract is
    // unchanged — whatever the chip says, the sheet it opens says too.
    const { root } = mount({
      'lock.front_door': { state: 'unlocked', attributes: { friendly_name: 'Front door' } },
    });
    root.querySelector('.hd-summary__chip').click();
    expect(document.querySelector('.hd-sheet').textContent).toContain('Front door unlocked');
  });
});

describe('a chip either goes somewhere or it reports', () => {
  /* USER-REPORTED: "clicking 7 lights on should take us to a light area etc ...
   * DOOR OPEN isnt actionable it just is an alert."
   *
   * The two kinds were identical — same shape, same press, both opening a
   * sheet — and the doors sheet offered rows that called turn_on/turn_off at
   * contact sensors, which is the tappable-front-door nonsense one level
   * deeper. `off` is the honest test and was already in the data. */
  const chip = (root) => root.querySelector('.hd-summary__chip');

  it('a door reports: no button, no chevron, nothing to press', () => {
    const { root } = mount({
      'binary_sensor.front_gate': {
        state: 'on',
        attributes: { device_class: 'door', friendly_name: 'Front gate' },
      },
    });
    const node = chip(root);
    expect(node.tagName).toBe('SPAN');
    expect(node.dataset.report).toBe('true');
    expect(node.querySelector('.hd-summary__chip-go')).toBeNull();
    // It still says its piece, at full strength — a door standing open is
    // often the most urgent thing on the strip.
    expect(node.textContent).toContain('Front gate open');
  });

  it('a lock is actionable: a real button, with the chevron that promises it', () => {
    const { root } = mount({
      'lock.front_door': { state: 'unlocked', attributes: { friendly_name: 'Front door' } },
    });
    const node = chip(root);
    expect(node.tagName).toBe('BUTTON');
    expect(node.dataset.report).toBeUndefined();
    expect(node.querySelector('.hd-summary__chip-go')).not.toBeNull();
  });

  it('lights are actionable, and land somewhere that can turn them off', () => {
    const { root } = mount({
      'light.a': { state: 'on', attributes: { friendly_name: 'Hall' } },
      'light.b': { state: 'on', attributes: { friendly_name: 'Porch' } },
    });
    chip(root).click();
    const sheet = document.querySelector('.hd-sheet');
    expect(sheet.textContent).toContain('2 lights on');
    // "Turn them all off" is the reason you tapped it.
    expect(sheet.querySelector('.hd-summary-sheet__all')).not.toBeNull();
  });

  it('a report is not a disabled button — it keeps its colour and its role', () => {
    // `disabled` was the old answer and it greyed the most important item on
    // the panel while still announcing a control that was not there.
    const { root } = mount({
      'binary_sensor.front_gate': {
        state: 'on',
        attributes: { device_class: 'door', friendly_name: 'Front gate' },
      },
    });
    const node = chip(root);
    expect(node.hasAttribute('disabled')).toBe(false);
    expect(node.getAttribute('role')).toBe('status');
    expect(node.className).toContain('hd-summary__chip--alert');
  });
});

describe('the fold: chips that do not fit collapse, never clip (v2)', () => {
  it('everything fits: no fold, no overflow chip', () => {
    expect(planChipRow([100, 100, 100], { available: 340, gap: 10, moreWidth: 90 }))
      .toEqual({ visible: 3, hidden: 0 });
  });

  it('an exact fit is a fit — the boundary does not fold', () => {
    expect(planChipRow([100, 100], { available: 210, gap: 10, moreWidth: 90 }))
      .toEqual({ visible: 2, hidden: 0 });
  });

  it('adversarial: exactly one chip fits beside the fold', () => {
    // k=1: 100 + 90 + 10 = 200 ≤ 240; k=2: 200 + 90 + 20 = 310 > 240.
    expect(planChipRow([100, 100, 100], { available: 240, gap: 10, moreWidth: 90 }))
      .toEqual({ visible: 1, hidden: 2 });
  });

  it('adversarial: no chip fits — the fold alone is the floor, never nothing', () => {
    // Even a strip narrower than the fold chip itself still shows it: a
    // counted fold is the honest floor, an invisible exception is a lie.
    expect(planChipRow([100, 100], { available: 80, gap: 10, moreWidth: 90 }))
      .toEqual({ visible: 0, hidden: 2 });
  });

  it('an empty row plans nothing', () => {
    expect(planChipRow([], { available: 500, gap: 10, moreWidth: 90 }))
      .toEqual({ visible: 0, hidden: 0 });
  });

  it('measures what a chip wants, not what the ellipsis clipped it to (RUNTIME-FIX #4)', () => {
    // The seatbelt (max-width:100% + label ellipsis) squeezes the label's box;
    // its scrollWidth is the width the text actually wants, and the chip's fixed
    // parts (icon, chevron, padding) measure honestly as offsetWidth - label
    // offsetWidth. Fixed parts 90-40=50, plus the natural label 150, is 200.
    const chip = document.createElement('span');
    chip.className = 'hd-summary__chip';
    const label = document.createElement('span');
    label.className = 'hd-summary__chip-label';
    chip.append(label);
    Object.defineProperty(chip, 'offsetWidth', { value: 90, configurable: true });
    Object.defineProperty(label, 'offsetWidth', { value: 40, configurable: true });
    Object.defineProperty(label, 'scrollWidth', { value: 150, configurable: true });
    expect(naturalChipWidth(chip)).toBe(200);
  });

  it('falls back to the box for a chip with no label (the fold chip)', () => {
    const more = document.createElement('button');
    Object.defineProperty(more, 'offsetWidth', { value: 44, configurable: true });
    expect(naturalChipWidth(more)).toBe(44);
  });

  it('measures the chips out of the flex squeeze', () => {
    /* Measured inside the squeeze, every chip on the phone reported 34px —
     * the fold chip too (107px really) — the plan "fit" one chip beside the
     * fold, and the strip read `▷ ! ⌄ +4 mo` with the fold cut off the end.
     * The boxes here answer honestly only while the row wears `is-measuring`,
     * which is exactly what the stylesheet's `flex: none` makes true. */
    const bar = document.createElement('div');
    bar.className = 'hd-summary__bar';
    Object.defineProperty(bar, 'clientWidth', { value: 240, configurable: true });
    const clock = document.createElement('div');
    clock.className = 'hd-summary__clock';
    Object.defineProperty(clock, 'offsetWidth', { value: 60, configurable: true });
    const live = document.createElement('div');
    live.className = 'hd-summary__live';
    const chips = document.createElement('div');
    chips.className = 'hd-summary__chips';
    live.append(chips);
    bar.append(clock, live);
    document.body.append(bar);

    const measuring = () => chips.classList.contains('is-measuring');
    const chipEls = Array.from({ length: 5 }, () => {
      const chip = document.createElement('button');
      chip.className = 'hd-summary__chip';
      const label = document.createElement('span');
      label.className = 'hd-summary__chip-label';
      chip.append(label);
      Object.defineProperty(chip, 'offsetWidth', { get: () => (measuring() ? 157 : 34), configurable: true });
      Object.defineProperty(label, 'offsetWidth', { get: () => (measuring() ? 100 : 3), configurable: true });
      Object.defineProperty(label, 'scrollWidth', { get: () => (measuring() ? 100 : 3), configurable: true });
      return chip;
    });
    const more = document.createElement('button');
    more.className = 'hd-summary__chip hd-summary__chip--more';
    Object.defineProperty(more, 'offsetWidth', { get: () => (measuring() ? 107 : 34), configurable: true });
    chips.append(...chipEls, more);

    const refs = { chips, chipEls, chipSpecs: [], more };
    fitChips(refs);

    // ~180px of room: not one 157px chip fits beside a 107px fold, so the
    // honest strip is the fold alone.
    expect(chipEls.every((chip) => chip.hidden)).toBe(true);
    expect(more.hidden).toBe(false);
    expect(more.textContent).toBe('+5 more');
    // And the row is out of the measuring pass before anything paints.
    expect(chips.classList.contains('is-measuring')).toBe(false);
  });

  it('natural widths fold where clipped widths would have lied', () => {
    // Two chips the seatbelt squeezed to 90px each "fit" a 200px strip and the
    // old measure showed both whole while clipping their words. Their natural
    // 120px each overflow, and the honest plan folds the tail into +1 more.
    expect(planChipRow([90, 90], { available: 200, gap: 8, moreWidth: 40 }))
      .toEqual({ visible: 2, hidden: 0 });
    expect(planChipRow([120, 120], { available: 200, gap: 8, moreWidth: 40 }))
      .toEqual({ visible: 1, hidden: 1 });
  });

  it('folds the tail, keeps the head: consequence order decides survival', () => {
    // An unlocked lock (consequence rank 1) and lights (rank 4): when one
    // chip survives, it is the lock — the open gate can never be invisible.
    const { root } = mount({
      'lock.front': { state: 'unlocked', attributes: { friendly_name: 'Front Door' } },
      'light.a': on(),
      'light.b': on(),
    });
    const refs = root._refs;
    applyChipPlan(refs, planChipRow([100, 100], { available: 180, gap: 10, moreWidth: 40 }));
    expect(chipText(root)).toEqual(['Front Door unlocked', '+1 more']);
  });

  it('the fold chip wears alert when anything alert-toned is hidden behind it', () => {
    const { root } = mount({
      'lock.front': { state: 'unlocked', attributes: {} },
      'binary_sensor.gate': { state: 'on', attributes: { device_class: 'door' } },
      'light.a': on(),
    });
    const refs = root._refs;
    // Hide everything: locks (alert), doors (alert), lights (active).
    applyChipPlan(refs, { visible: 0, hidden: 3 });
    expect(refs.more.hidden).toBe(false);
    expect(refs.more.textContent).toBe('+3 more');
    expect(refs.more.classList.contains('hd-summary__chip--alert')).toBe(true);
    expect(refs.more.classList.contains('hd-summary__chip--active')).toBe(false);
  });

  it('adversarial: all chips alert-toned, none fit — one alert fold carries them', () => {
    setAlerts([{ id: 'a1', entity_id: 'lock.front', text: 'Front door unlocked',
      severity: 'critical', seconds: 1200 }]);
    const { root } = mount({
      'lock.front': { state: 'unlocked', attributes: {} },
      'binary_sensor.gate': { state: 'on', attributes: { device_class: 'door' } },
    });
    const refs = root._refs;
    applyChipPlan(refs, { visible: 0, hidden: 3 });
    expect(chipText(root)).toEqual(['+3 more']);
    expect(refs.more.classList.contains('hd-summary__chip--alert')).toBe(true);
    // The folded alert chip was critical, so the fold is too.
    expect(refs.more.classList.contains('is-critical')).toBe(true);
  });

  it('a fold of merely-active chips stays in the quiet tone', () => {
    const { root } = mount({ 'light.a': on(), 'fan.a': on() });
    const refs = root._refs;
    applyChipPlan(refs, { visible: 1, hidden: 1 });
    expect(refs.more.classList.contains('hd-summary__chip--active')).toBe(true);
    expect(refs.more.classList.contains('hd-summary__chip--alert')).toBe(false);
  });

  it('tapping the fold lists what it hides, and each row opens its sheet', () => {
    const { root } = mount({
      'lock.front': { state: 'unlocked', attributes: { friendly_name: 'Front Door' } },
      'light.a': on({ attributes: { friendly_name: 'Desk lamp' } }),
    });
    const refs = root._refs;
    applyChipPlan(refs, { visible: 1, hidden: 1 });
    refs.more.click();
    const sheet = document.querySelector('.hd-sheet');
    expect(sheet).not.toBeNull();
    // The folded chip's own wording, not a re-summary.
    expect(sheet.textContent).toContain('Desk lamp on');
    // The row opens the category's own sheet in place of the fold's.
    sheet.querySelector('[data-category="lights"]').click();
    expect(document.querySelector('.hd-sheet').textContent).toContain('Turn it off');
  });

  it('unfolding restores every chip and hides the fold', () => {
    const { root } = mount({
      'light.a': on(), 'light.b': on(), 'fan.a': on(), 'fan.b': on(),
    });
    const refs = root._refs;
    applyChipPlan(refs, { visible: 0, hidden: 2 });
    expect(chipText(root)).toEqual(['+2 more']);
    applyChipPlan(refs, { visible: 2, hidden: 0 });
    expect(chipText(root)).toEqual(['2 lights on', '2 fans on']);
    expect(refs.more.hidden).toBe(true);
  });
});

/**
 * The two things the strip could never say.
 *
 * "Offline says offline" and "long unavailability reaches the status strip"
 * have been the chrome's contract since it was written, and both were
 * structurally impossible rather than merely unimplemented — the first because
 * the value was destructured away before anything could read it, the second
 * because `summarise` dropped unavailable entities and the server's alert
 * engine skipped dead states, on both sides of the wire.
 */
describe('a strip that never lies', () => {
  const dead = { state: 'unavailable', attributes: {} };

  it('says the house is unreachable, not that this panel is offline', () => {
    // Two different failures, fixed in two different rooms: the corner pill
    // means "I cannot reach my server", this means "my server cannot reach the
    // house". A panel that showed only the first during the second would be
    // reporting a healthy socket over a frozen board.
    setHaConnected(false);
    const { root } = mount({ 'light.a': on() });
    expect(chipText(root)[0]).toBe('Home Assistant unreachable');
  });

  it('is never quiet while the house is not answering', () => {
    setHaConnected(false);
    const { root } = mount({});
    expect(root.dataset.quiet).toBe('false');
  });

  it('takes the outage chip away when the house comes back', () => {
    setHaConnected(false);
    const { root, ctx } = mount({ 'light.a': on() });
    expect(chipText(root)[0]).toBe('Home Assistant unreachable');
    setHaConnected(true);
    statusWidget.update(root, ctx);
    expect(chipText(root)).toEqual(['A on']);
  });

  it('reports a thing that has stopped answering for long enough', () => {
    const since = new Map([['binary_sensor.back_door', 0]]);
    const ripe = unresponsiveEntities(
      { 'binary_sensor.back_door': dead },
      since,
      { now: UNRESPONSIVE_AFTER_MS + 1 },
    );
    expect(ripe).toEqual(['binary_sensor.back_door']);
  });

  it('says nothing about a restart, which is what a short silence is', () => {
    const since = new Map();
    // First sighting starts the clock; nothing is ripe yet.
    expect(unresponsiveEntities({ 'sensor.x': dead }, since, { now: 0 })).toEqual([]);
    // Four seconds later — Home Assistant reloading an integration — still not.
    expect(unresponsiveEntities({ 'sensor.x': dead }, since, { now: 4000 })).toEqual([]);
  });

  it('makes a thing that recovers start again from nothing', () => {
    // "Unresponsive" has to mean *continuously*, or a device that flaps every
    // few minutes would accumulate toward the threshold and be reported as
    // having been dead the whole time.
    const since = new Map();
    unresponsiveEntities({ 'sensor.x': dead }, since, { now: 0 });
    unresponsiveEntities({ 'sensor.x': on() }, since, { now: 60_000 });
    expect(since.has('sensor.x')).toBe(false);
    const ripe = unresponsiveEntities(
      { 'sensor.x': dead },
      since,
      { now: 60_001 + UNRESPONSIVE_AFTER_MS - 1 },
    );
    expect(ripe).toEqual([]);
  });

  it('puts a long-dead sensor on the strip, named', () => {
    // Switched on explicitly: the chip is opt-in since the owner overruled it
    // (see "offline sensors are not what the strip is for", below). What this
    // case still pins is that, once asked for, it says the thing's name.
    const { root, ctx } = mount({
      'binary_sensor.back_door': {
        state: 'unavailable',
        attributes: { friendly_name: 'Back Door', device_class: 'door' },
      },
    }, { unresponsive: true });
    // Wind its clock back past the threshold and repaint, the way fifteen
    // minutes of silence would.
    root._refs.deadSince.set('binary_sensor.back_door', Date.now() - UNRESPONSIVE_AFTER_MS - 1);
    root._refs.signature = null;
    statusWidget.update(root, ctx);
    expect(chipText(root)).toEqual(['Back Door unresponsive']);
  });

  it('does not list forty dead sensors during an outage', () => {
    // An unreachable Home Assistant makes everything unavailable at once. A
    // strip that then enumerated them would be burying the one fact that
    // explains all of them.
    setHaConnected(false);
    // With the chip switched on, or the outage rule would be examining a
    // feature that is off anyway and this would pass for the wrong reason.
    const { root, ctx } = mount({ 'sensor.a': dead, 'sensor.b': dead }, { unresponsive: true });
    root._refs.deadSince.set('sensor.a', 0);
    root._refs.deadSince.set('sensor.b', 0);
    root._refs.signature = null;
    statusWidget.update(root, ctx);
    expect(chipText(root)).toEqual(['Home Assistant unreachable']);
  });

  it('leaves ordinary unavailability out of the categories, as before', () => {
    // The original silence still holds: an unavailable light is not "on".
    expect(summarise({ 'light.a': dead })).toEqual([]);
  });
});

/**
 * A TV that is off is not a device that broke.
 *
 * USER-REPORTED: a permanent red "Speakers unavailable" chip on the kitchen
 * wall. The panel's own snapshot: 103 entities subscribed, 33 unavailable, all
 * 33 media_player — Plex clients whose apps are closed, televisions that are
 * off, cast targets, and stale registry leftovers. Nothing else in the house
 * was dead. The chip was lit every hour of every day and so said nothing.
 */
describe('what unavailability is normal for', () => {
  const dead = { state: 'unavailable', attributes: {} };
  const ripeOptions = { now: UNRESPONSIVE_AFTER_MS + 1 };

  it('says nothing about a television that has been off all day', () => {
    const since = new Map([['media_player.bedroom_tv', 0]]);
    expect(unresponsiveEntities(
      { 'media_player.bedroom_tv': dead },
      since,
      ripeOptions,
    )).toEqual([]);
  });

  it('keeps saying so about a sensor, which is the case this exists for', () => {
    const since = new Map([
      ['binary_sensor.back_door', 0],
      ['sensor.freezer', 0],
      ['media_player.office_tv', 0],
    ]);
    expect(unresponsiveEntities(
      {
        'binary_sensor.back_door': dead,
        'sensor.freezer': dead,
        'media_player.office_tv': dead,
      },
      since,
      ripeOptions,
    )).toEqual(['binary_sensor.back_door', 'sensor.freezer']);
  });

  it('gives a skipped domain no clock, so opting back in starts from now', () => {
    // Not merely filtered at the end: the TV must not carry a clock that
    // claims it has been broken since breakfast the moment the switch flips.
    const since = new Map();
    unresponsiveEntities({ 'media_player.garage_tv': dead }, since, { now: 0 });
    expect(since.has('media_player.garage_tv')).toBe(false);
  });

  it('reports them again for a household that asks for it', () => {
    const since = new Map([['media_player.kitchen', 0]]);
    expect(unresponsiveEntities(
      { 'media_player.kitchen': dead },
      since,
      { ...ripeOptions, skipDomains: unresponsiveSkipDomains({ unresponsive_media: true }) },
    )).toEqual(['media_player.kitchen']);
  });

  it('reads the switch off the widget config, defaulting to quiet', () => {
    expect(unresponsiveSkipDomains(undefined)).toEqual(['media_player']);
    expect(unresponsiveSkipDomains({})).toEqual(['media_player']);
    // Only the real thing counts — a stray string must not turn speakers on.
    expect(unresponsiveSkipDomains({ unresponsive_media: 'yes' })).toEqual(['media_player']);
    expect(unresponsiveSkipDomains({ unresponsive_media: true })).toEqual([]);
  });

  it('leaves the strip quiet about a houseful of dead media players', () => {
    const states = Object.fromEntries(
      ['whole_house', 'main_area', 'kitchen_2', 'office_sonos', 'garage_tv']
        .map((name) => [`media_player.${name}`, dead]),
    );
    // The chip switched on, so the silence being measured is the domain skip's
    // and not the master switch's.
    const { root, ctx } = mount(states, { unresponsive: true });
    for (const entityId of Object.keys(states)) root._refs.deadSince.set(entityId, 0);
    root._refs.signature = null;
    statusWidget.update(root, ctx);
    expect(chipText(root)).toEqual([]);
    expect(root.dataset.quiet).toBe('true');
  });

  it('puts them back on the strip when the config asks', () => {
    const states = Object.fromEntries(
      ['whole_house', 'main_area', 'kitchen_2']
        .map((name) => [`media_player.${name}`, dead]),
    );
    // Both switches: the master one to report anything at all, and the media
    // one to include speakers in what is reported.
    const { root, ctx } = mount(states, { unresponsive: true, unresponsive_media: true });
    for (const entityId of Object.keys(states)) {
      root._refs.deadSince.set(entityId, Date.now() - UNRESPONSIVE_AFTER_MS - 1);
    }
    root._refs.signature = null;
    statusWidget.update(root, ctx);
    expect(chipText(root)).toEqual(['Speakers unavailable']);
  });

  it('still honours the never-report list, unchanged', () => {
    // The per-entity exclude runs alongside the domain rule and is untouched
    // by it: a sensor on the strip's own list stays off the strip.
    const since = new Map([
      ['sensor.spare', 0],
      ['sensor.freezer', 0],
    ]);
    expect(unresponsiveEntities(
      { 'sensor.spare': dead, 'sensor.freezer': dead },
      since,
      { ...ripeOptions, exclude: ['sensor.spare'] },
    )).toEqual(['sensor.freezer']);
  });

  it('still hides an entity the house was told to ignore, unchanged', async () => {
    // "Never mention this anywhere" has to survive the thing breaking, and it
    // still does — the domain rule is a second filter, not a replacement.
    // An earlier mount has already resolved the real endpoint into an empty
    // cache, and `loadIgnored` answers from it — so clear it before feeding
    // this one, or the list under test never loads.
    _resetIgnored();
    await loadIgnored(() => Promise.resolve({
      ok: true,
      json: () => Promise.resolve({ entity_ids: ['sensor.tesla_range'] }),
    }));
    try {
      const since = new Map([
        ['sensor.tesla_range', 0],
        ['sensor.freezer', 0],
      ]);
      expect(unresponsiveEntities(
        { 'sensor.tesla_range': dead, 'sensor.freezer': dead },
        since,
        ripeOptions,
      )).toEqual(['sensor.freezer']);
    } finally {
      _resetIgnored();
    }
  });
});

/**
 * Offline sensors are not what the strip is for.
 *
 * USER-REPORTED, from the owner of the house: "I dont need alerts bout like
 * illuminnace senors being offline, not sure we need any offline sensors
 * honestly more just gates open doors unlocked whatever." Skipping televisions
 * answered the televisions; this answers the objection under them. The chip is
 * opt-in from here, and the household that wants one specific dead thing
 * reported writes an alert rule for it server-side.
 *
 * What the cases below hold is the pair: silent and clockless by default, and
 * — once switched on — exactly the behaviour that was argued for, thresholds
 * and domain skip included.
 */
describe('offline sensors are not what the strip is for', () => {
  const illuminance = () => ({
    'sensor.side_yard_illuminance': {
      state: 'unavailable',
      attributes: { friendly_name: 'Side Yard Illuminance' },
    },
  });
  const hoursAgo = () => Date.now() - UNRESPONSIVE_AFTER_MS * 8;

  it('says nothing about a sensor dead for hours when nobody asked it to', () => {
    const { root, ctx } = mount(illuminance());
    root._refs.deadSince.set('sensor.side_yard_illuminance', hoursAgo());
    root._refs.signature = null;
    statusWidget.update(root, ctx);
    expect(chipText(root)).toEqual([]);
  });

  it('is still All quiet with a dead sensor on the board', () => {
    // Not merely chipless: a house whose only "exception" is an illuminance
    // sensor that stopped answering is a quiet house, and the strip must say so
    // rather than sitting blank between the clock and the weather.
    const { root } = mount(illuminance());
    expect(root.dataset.quiet).toBe('true');
  });

  it('keeps no clock at all while it is off', () => {
    // The switch sits before the bookkeeping, not after it. A strip that
    // counted silently would, the moment somebody enabled the chip, announce
    // that everything had been dead since breakfast.
    const { root, ctx } = mount(illuminance());
    statusWidget.update(root, ctx);
    expect(root._refs.deadSince.size).toBe(0);
  });

  it('drops the clocks it had when the chip is switched back off', () => {
    const { root, ctx } = mount(illuminance(), { unresponsive: true });
    expect(root._refs.deadSince.has('sensor.side_yard_illuminance')).toBe(true);
    statusWidget.update(root, { ...ctx, config: {} });
    expect(root._refs.deadSince.size).toBe(0);
  });

  it('reports it again for a household that asks for it', () => {
    const { root, ctx } = mount(illuminance(), { unresponsive: true });
    root._refs.deadSince.set('sensor.side_yard_illuminance', hoursAgo());
    root._refs.signature = null;
    statusWidget.update(root, ctx);
    expect(chipText(root)).toEqual(['Side Yard Illuminance unresponsive']);
  });

  it('keeps the threshold once switched on', () => {
    // A minute of silence is not fifteen. `unresponsive_after` is the enabled
    // chip's own setting and the master switch does not change what it means.
    const states = illuminance();
    const minuteAgo = () => Date.now() - 61_000;

    const patient = mount(states, { unresponsive: true });
    patient.root._refs.deadSince.set('sensor.side_yard_illuminance', minuteAgo());
    patient.root._refs.signature = null;
    statusWidget.update(patient.root, patient.ctx);
    expect(chipText(patient.root)).toEqual([]);

    const impatient = mount(states, { unresponsive: true, unresponsive_after: 1 });
    impatient.root._refs.deadSince.set('sensor.side_yard_illuminance', minuteAgo());
    impatient.root._refs.signature = null;
    statusWidget.update(impatient.root, impatient.ctx);
    expect(chipText(impatient.root)).toEqual(['Side Yard Illuminance unresponsive']);
  });

  it('keeps the television skip once switched on', () => {
    // Enabling the chip does not undo the narrowing that came before it: the
    // sensor speaks, the TV that is off does not, and the TV keeps no clock.
    const { root, ctx } = mount(
      { ...illuminance(), 'media_player.garage_tv': { state: 'unavailable', attributes: {} } },
      { unresponsive: true },
    );
    root._refs.deadSince.set('sensor.side_yard_illuminance', hoursAgo());
    root._refs.signature = null;
    statusWidget.update(root, ctx);
    expect(chipText(root)).toEqual(['Side Yard Illuminance unresponsive']);
    expect(root._refs.deadSince.has('media_player.garage_tv')).toBe(false);
  });

  it('reads the switch off the widget config, defaulting to silence', () => {
    expect(unresponsiveEnabled(undefined)).toBe(false);
    expect(unresponsiveEnabled({})).toBe(false);
    // Only the real thing counts — a board saved with a string must not turn
    // the chip on, and every non-empty string is truthy.
    expect(unresponsiveEnabled({ unresponsive: 'no' })).toBe(false);
    expect(unresponsiveEnabled({ unresponsive: true })).toBe(true);
  });

  it('publishes the switch to the admin, off, in words a household reads', () => {
    const field = statusWidget.configSchema.find((f) => f.key === 'unresponsive');
    expect(field).toMatchObject({ type: 'boolean', default: false });
    // No Home Assistant vocabulary in the label: "unavailable" is the state
    // machine's word, not the household's.
    expect(field.label).not.toMatch(/unavailable|entity|domain/i);
  });
});

/**
 * Scene chips ride in the band.
 *
 * Scenes shipped as a full-width five-row card competing with the room's real
 * controls. The artifact puts them in the chrome — "Cooking · Dinner ·
 * Goodnight ... in chrome, every phase" — one touch from rest, costing the
 * board no rows at all.
 */
describe('the scene row', () => {
  it('renders nothing at all when the board names no scenes', () => {
    const { root } = mount({}, {});
    expect(root.querySelector('.hd-summary__scenes')).toBeNull();
  });

  it('names each scene rather than printing its entity id', () => {
    const { root } = mount(
      { 'scene.cooking': { state: 'on', attributes: { friendly_name: 'Cooking' } } },
      { scenes: ['scene.cooking'] },
    );
    const chips = [...root.querySelectorAll('.hd-summary__scene')].map((n) => n.textContent);
    expect(chips).toEqual(['Cooking']);
  });

  it('fires the scene through the ordinary action path', () => {
    // Which is what keeps a confirmation or a PIN on a scene that has one.
    const { root, ctx } = mount(
      { 'scene.goodnight': { state: 'on', attributes: { friendly_name: 'Goodnight' } } },
      { scenes: ['scene.goodnight'] },
    );
    root.querySelector('.hd-summary__scene').click();
    expect(ctx.callService).toHaveBeenCalled();
  });
});

describe('unresponsiveLabel', () => {
  it('names the domain that owns most of them and counts the rest', () => {
    // The real failure, read off the panel's own state stream: an expired
    // Google Calendar token took 13 calendars down, and two speakers were
    // separately offline. The first version of this rule required a single
    // domain and so never fired on the case it was written for.
    const dead = [
      ...Array.from({ length: 13 }, (_, i) => `calendar.thing_${i}`),
      'media_player.whole_house',
      'media_player.main_area',
    ];
    expect(unresponsiveLabel(dead)).toBe('Calendars unavailable +2');
  });

  it('drops the suffix when the domain owns all of them', () => {
    expect(unresponsiveLabel(
      Array.from({ length: 4 }, (_, i) => `calendar.thing_${i}`),
    )).toBe('Calendars unavailable');
  });

  it('keeps the count when nothing dominates', () => {
    // Several unrelated things down IS the story, and a number tells it best.
    expect(unresponsiveLabel([
      'calendar.family', 'media_player.kitchen', 'lock.front_door',
    ])).toBeNull();
  });

  it('says nothing about one or two, which already have names', () => {
    expect(unresponsiveLabel(['calendar.family'])).toBeNull();
    expect(unresponsiveLabel(['calendar.family', 'calendar.travel'])).toBeNull();
  });

  it('falls back rather than inventing a plural for an unmapped domain', () => {
    expect(unresponsiveLabel([
      'weather.home', 'weather.away', 'weather.work',
    ])).toBeNull();
  });
});

describe('the photo chips (the D grammar)', () => {
  const person = (id, state, name) => ({ entity_id: id, state,
    attributes: { friendly_name: name }, last_changed: new Date().toISOString() });
  const ctxFor = (states, config = {}) => ({
    config: { ...config },
    states,
    actions: {},
    callService: vi.fn().mockResolvedValue({}),
    openMoreInfo: vi.fn(),
  });

  it('each person rides the strip as a face with their first name', () => {
    const ctx = ctxFor({
      'person.alex': person('person.alex', 'home', 'Alex Man'),
      'person.sam': person('person.sam', 'not_home', 'Sam Man'),
    });
    const root = statusWidget.render(ctx);
    const chips = [...root.querySelectorAll('.hd-summary__chip--person')];
    expect(chips).toHaveLength(2);
    expect(chips[0].querySelector('.hd-summary__chip-label').textContent).toBe('Alex');
    expect(chips[0].querySelector('.hd-summary__chip-photo')).not.toBeNull();
    // Away wears the dimmed ring, exactly like the people roster.
    expect(chips[1].querySelector('.hd-summary__chip-photo').classList.contains('is-away')).toBe(true);
    expect(chips[1].getAttribute('aria-label')).toContain('Sam Man — Away');
  });

  it('pressing a face opens that person, titled with their own name', () => {
    const ctx = ctxFor({ 'person.alex': person('person.alex', 'home', 'Alex Man') });
    const root = statusWidget.render(ctx);
    root.querySelector('.hd-summary__chip--person').click();
    expect(ctx.openMoreInfo).toHaveBeenCalledWith('person.alex', {
      config: { name: 'Alex Man' },
    });
  });

  it('a big household folds into one counting chip with stacked faces', () => {
    const ctx = ctxFor({
      'person.a': person('person.a', 'home', 'Ada'),
      'person.b': person('person.b', 'home', 'Ben'),
      'person.c': person('person.c', 'not_home', 'Cal'),
      'person.d': person('person.d', 'home', 'Dee'),
    });
    const root = statusWidget.render(ctx);
    const chips = [...root.querySelectorAll('.hd-summary__chip--person')];
    expect(chips).toHaveLength(1);
    expect(chips[0].querySelector('.hd-summary__chip-label').textContent).toBe('3 of 4 home');
    expect(chips[0].querySelectorAll('.hd-summary__chip-photo')).toHaveLength(3);
  });

  it('loads the people store itself, and the photo lands when the fetch does', async () => {
    // The desk: a board with no people widget, so nothing else ever calls
    // loadPeople() — the strip must fetch its own faces or every chip sits
    // on its initials forever (owner-reported: "GE Alex").
    _resetPeople();
    let resolveFetch;
    const fetcher = vi.fn(() => new Promise((resolve) => { resolveFetch = resolve; }));
    vi.stubGlobal('fetch', fetcher);
    try {
      const ctx = ctxFor({ 'person.alex': person('person.alex', 'home', 'Alex Man') });
      const root = statusWidget.render(ctx);
      document.body.append(root);
      expect(fetcher).toHaveBeenCalledWith('/api/people', expect.anything());
      // Before the fetch lands: initials, honestly.
      expect(root.querySelector('.hd-summary__chip-initials')).not.toBeNull();
      resolveFetch({
        ok: true,
        json: async () => ({ people: [
          { entity_id: 'person.alex', name: 'Alex', photo_url: '/api/people/alex/photo' },
        ] }),
      });
      await new Promise((resolve) => setTimeout(resolve, 0));
      const img = root.querySelector('.hd-summary__chip-photo img');
      expect(img).not.toBeNull();
      expect(img.getAttribute('src')).toBe('/api/people/alex/photo');
      root.remove();
    } finally {
      vi.unstubAllGlobals();
      _resetPeople();
    }
  });

  it('stands down when the board says no people', () => {
    const ctx = ctxFor(
      { 'person.alex': person('person.alex', 'home', 'Alex Man') },
      { show_people: false },
    );
    const root = statusWidget.render(ctx);
    expect(root.querySelector('.hd-summary__chip--person')).toBeNull();
  });

  it('faces sit at the tail, so the fold eats a face before a category chip', () => {
    const ctx = ctxFor({
      'person.alex': person('person.alex', 'home', 'Alex Man'),
      'light.a': { entity_id: 'light.a', state: 'on', attributes: {} },
    });
    const root = statusWidget.render(ctx);
    const chips = [...root.querySelectorAll('.hd-summary__chip')]
      .map((chip) => chip.dataset.category)
      .filter(Boolean);
    expect(chips.indexOf('lights')).toBeLessThan(chips.indexOf('person-person.alex'));
  });
});


/* D1 — the playing chip is the dismissed bar's way back.
 *
 * There is no pill any more: a target floating over the last row of live
 * controls was measured closing six covers. The chip that already says "3
 * playing" takes the job, and wears the bar's state while it is down.
 */
describe('the playing chip and the folded bar', () => {
  const PLAYING = {
    'media_player.kitchen': {
      entity_id: 'media_player.kitchen', state: 'playing',
      attributes: { friendly_name: 'Kitchen', media_title: 'A song' },
    },
  };
  const mediaChip = (root) => root.querySelector('.hd-summary__chip[data-category="media"]');

  it('re-opens a folded bar instead of opening the pause sheet', () => {
    const ctx = ctxFor(PLAYING);
    ctx.dock = { collapsed: true, show: vi.fn(), onChange: () => () => {} };
    const root = statusWidget.render(ctx);
    document.body.append(root);

    mediaChip(root).click();
    expect(ctx.dock.show).toHaveBeenCalled();
    // And nothing else opened: the tap means "bring the bar back", full stop.
    expect(document.querySelector('.hd-sheet')).toBeNull();
  });

  it('opens the pause sheet when the bar is up', () => {
    const ctx = ctxFor(PLAYING);
    ctx.dock = { collapsed: false, show: vi.fn(), onChange: () => () => {} };
    const root = statusWidget.render(ctx);
    document.body.append(root);

    mediaChip(root).click();
    expect(ctx.dock.show).not.toHaveBeenCalled();
    expect(document.querySelector('.hd-sheet')).not.toBeNull();
  });

  it('wears data-dock=folded while the bar is down, and repaints on the dock edge', () => {
    let fire = null;
    const dock = {
      collapsed: false,
      show: vi.fn(),
      onChange: (fn) => { fire = fn; return () => { fire = null; }; },
    };
    const ctx = ctxFor(PLAYING);
    ctx.dock = dock;
    const root = statusWidget.render(ctx);
    document.body.append(root);
    expect(mediaChip(root).dataset.dock).toBeUndefined();

    // The bar is dismissed. The strip hears it through the context, not
    // through a board repaint — one chevron is not worth fifty widgets.
    dock.collapsed = true;
    fire();
    expect(mediaChip(root).dataset.dock).toBe('folded');
    /* WCAG 2.5.3: the accessible name contains the visible label, so "click
     * Office playing" reaches the control a sighted user is looking at. */
    const visible = mediaChip(root).querySelector('.hd-summary__chip-label').textContent;
    const name = mediaChip(root).getAttribute('aria-label');
    expect(name).toContain(visible);
    expect(name).toBe(`${visible} — show the playback bar`);

    dock.collapsed = false;
    fire();
    expect(mediaChip(root).dataset.dock).toBeUndefined();
  });

  it('unsubscribes from the dock when the strip is destroyed', () => {
    const stop = vi.fn();
    const ctx = ctxFor(PLAYING);
    ctx.dock = { collapsed: false, show: vi.fn(), onChange: () => stop };
    const root = statusWidget.render(ctx);
    root._destroy();
    expect(stop).toHaveBeenCalled();
  });

  it('works on a board whose runtime never gave it a dock', () => {
    // Every other surface that mounts this widget — the builder, a test —
    // passes no `ctx.dock` at all.
    const root = statusWidget.render(ctxFor(PLAYING));
    expect(mediaChip(root)).not.toBeNull();
    expect(() => root._destroy()).not.toThrow();
  });
});

describe('only the media chip answers for the bar', () => {
  it('a lights chip opens its own sheet even while the bar is folded', () => {
    // The dismissal is the media chip's business. A folded bar must not turn
    // every chip on the strip into a "show the player" button.
    const ctx = ctxFor({
      'light.a': { entity_id: 'light.a', state: 'on', attributes: { friendly_name: 'Lamp' } },
      'media_player.kitchen': {
        entity_id: 'media_player.kitchen', state: 'playing',
        attributes: { friendly_name: 'Kitchen', media_title: 'A song' },
      },
    });
    ctx.dock = { collapsed: true, show: vi.fn(), onChange: () => () => {} };
    const root = statusWidget.render(ctx);
    document.body.append(root);

    root.querySelector('.hd-summary__chip[data-category="lights"]').click();
    expect(ctx.dock.show).not.toHaveBeenCalled();
    expect(document.querySelector('.hd-sheet')).not.toBeNull();
  });
});

/* Batch 1a, commit 1: the sheet's per-row verb is a phase. */
describe('the category sheet reads a phase, not a state string', () => {
  it('offers Pause for a buffering player', () => {
    // Seeded playing so the chip exists at all in this commit — widening the
    // chip's own count to buffering is commit 4's. The row is built from the
    // live context when the sheet opens, so by then the speaker is fetching.
    const kitchen = {
      entity_id: 'media_player.kitchen', state: 'playing',
      attributes: { friendly_name: 'Kitchen' },
    };
    const { root, ctx } = mount({ 'media_player.kitchen': kitchen });
    kitchen.state = 'buffering';
    root.querySelector('.hd-summary__chip[data-category="media"]').click();
    const row = document.querySelector('.hd-group-row');
    expect(row.textContent).toContain('Kitchen');
    row.click();
    // Before batch 1a this row read `state.state === 'playing'` and offered
    // to START a speaker that was already fetching a track.
    expect(ctx.callService).toHaveBeenCalledWith('media_player', 'media_pause', {
      target: { entity_id: 'media_player.kitchen' },
    });
  });
});

/* D2, batch 1a commit 4 — the strip counts THIS BOARD's music. */
describe("the playing chip counts this board's rooms", () => {
  const playing = (id, name, attributes = {}) => [id, {
    entity_id: id, state: 'playing',
    attributes: { friendly_name: name, media_content_type: 'music', ...attributes },
  }];
  const THREE = () => Object.fromEntries([
    playing('media_player.office', 'Office'),
    playing('media_player.kitchen', 'Kitchen'),
    playing('media_player.living_room', 'Living room'),
  ]);
  const DESK = { media_players: ['media_player.office'] };
  const label = (root) => root
    .querySelector('.hd-summary__chip[data-category="media"] .hd-summary__chip-label')
    ?.textContent;

  it("counts the board's rooms, not the house", () => {
    const { root } = mount(THREE(), {}, { dashboard: DESK });
    expect(label(root)).toBe('Office playing');
    // Anti-vacuity: the same three states with no board still say three.
    expect(label(mount(THREE()).root)).toBe('3 playing');
  });

  it('"Pause all" acts on exactly those', () => {
    const { root, ctx } = mount(THREE(), {}, { dashboard: DESK });
    root.querySelector('.hd-summary__chip[data-category="media"]').click();
    document.querySelector('.hd-summary-sheet__all').click();
    expect(ctx.callService).toHaveBeenCalledWith('media_player', 'media_pause', {
      target: { entity_id: ['media_player.office'] },
    });
  });

  it('never counts a television, and never pauses one', () => {
    const states = Object.fromEntries([
      playing('media_player.office', 'Office'),
      playing('media_player.office_tv', 'Office TV', { device_class: 'tv' }),
    ]);
    const board = { media_players: ['media_player.office', 'media_player.office_tv'] };
    const { root, ctx } = mount(states, {}, { dashboard: board });
    expect(label(root)).toBe('Office playing');
    root.querySelector('.hd-summary__chip[data-category="media"]').click();
    document.querySelector('.hd-summary-sheet__all').click();
    expect(ctx.callService).toHaveBeenCalledWith('media_player', 'media_pause', {
      target: { entity_id: ['media_player.office'] },
    });

    // Anti-vacuity: with the device_class gone the same two count two, so
    // the filter is proved to be doing the work.
    const both = Object.fromEntries([
      playing('media_player.office', 'Office'),
      playing('media_player.office_tv', 'Office TV'),
    ]);
    expect(label(mount(both, {}, { dashboard: board }).root)).toBe('2 playing');
  });

  it('a board that named no rooms still counts the whole house', () => {
    // D-a, pinned so a later batch cannot flip it silently: an empty scope
    // at a SURFACE means the whole house, as the dock already decided.
    expect(label(mount(THREE(), {}, { dashboard: { media_players: [] } }).root))
      .toBe('3 playing');
    expect(label(mount(THREE()).root)).toBe('3 playing');
  });

  it('counts a buffering scoped player', () => {
    const states = { ...THREE() };
    states['media_player.office'].state = 'buffering';
    // Invisible while the old `match` was a strict string comparison.
    expect(label(mount(states, {}, { dashboard: DESK }).root)).toBe('Office playing');
  });

  it('an excluded player is not counted', () => {
    const { root } = mount(THREE(), { exclude: ['media_player.office'] }, { dashboard: DESK });
    expect(root.querySelector('.hd-summary__chip[data-category="media"]')).toBeNull();
  });

  it('an ignored player is not counted', async () => {
    // `withoutIgnored` is the house-wide list; `playing.js` knows about
    // neither filter on purpose, and both are asserted at the surface that
    // owns them.
    _resetIgnored();
    await loadIgnored(() => Promise.resolve({
      ok: true,
      json: () => Promise.resolve({ entity_ids: ['media_player.office'] }),
    }));
    try {
      const { root } = mount(THREE(), {}, { dashboard: DESK });
      expect(root.querySelector('.hd-summary__chip[data-category="media"]')).toBeNull();
    } finally {
      _resetIgnored();
    }
  });

  it('a media_player is only ever counted once', () => {
    const states = {
      ...THREE(),
      'light.a': { entity_id: 'light.a', state: 'on', attributes: {} },
      'lock.front': { entity_id: 'lock.front', state: 'unlocked', attributes: {} },
    };
    const entries = summarise(states);
    const media = entries.find((entry) => entry.category.key === 'media');
    expect(media.entityIds).toEqual([
      'media_player.kitchen', 'media_player.living_room', 'media_player.office',
    ]);
    expect(new Set(media.entityIds).size).toBe(media.entityIds.length);
  });

  it('every category answers one way or the other', () => {
    // No category keeps both, so there is no second definition to drift.
    for (const c of CATEGORIES) expect(Boolean(c.match) !== Boolean(c.select)).toBe(true);
  });
});

describe('the folded bar always has a way back', () => {
  const playing = (id, name, state = 'playing') => [id, {
    entity_id: id, state,
    attributes: { friendly_name: name, media_content_type: 'music' },
  }];
  const OUT_OF_SCOPE = (phase = 'playing') => Object.fromEntries([
    playing('media_player.office', 'Office', 'idle'),
    playing('media_player.kitchen', 'Kitchen', phase),
  ]);
  const DESK = { media_players: ['media_player.office'] };
  const dockFor = (overrides = {}) => ({
    collapsed: true, player: 'media_player.kitchen', show: vi.fn(),
    onChange: () => () => {}, ...overrides,
  });
  const chips = (root) => [...root.querySelectorAll('.hd-summary__chip[data-category="media"]')];
  const label = (chip) => chip.querySelector('.hd-summary__chip-label').textContent;

  it('a folded bar on an out-of-scope player still has a chip', () => {
    const dock = dockFor();
    const { root } = mount(OUT_OF_SCOPE(), {}, { dashboard: DESK, dock });
    expect(chips(root)).toHaveLength(1);
    expect(label(chips(root)[0])).toBe('Kitchen playing');
    chips(root)[0].click();
    expect(dock.show).toHaveBeenCalled();
    // Never a pause sheet: nothing out of scope can be acted on from here.
    expect(document.querySelector('.hd-sheet')).toBeNull();
  });

  it('a folded bar on a paused player says paused', () => {
    const { root } = mount(OUT_OF_SCOPE('paused'), {}, { dashboard: DESK, dock: dockFor() });
    expect(label(chips(root)[0])).toBe('Kitchen paused');
  });

  it('the handle is not a count', () => {
    const { root } = mount(OUT_OF_SCOPE(), {}, { dashboard: DESK, dock: dockFor() });
    chips(root)[0].click();
    expect(document.querySelector('.hd-summary-sheet__all')).toBeNull();
  });

  it('no handle while the bar is up', () => {
    const { root } = mount(
      OUT_OF_SCOPE(), {}, { dashboard: DESK, dock: dockFor({ collapsed: false }) },
    );
    expect(chips(root)).toHaveLength(0);
  });

  it('no handle when the scope is playing', () => {
    const states = OUT_OF_SCOPE();
    states['media_player.office'].state = 'playing';
    const { root } = mount(states, {}, { dashboard: DESK, dock: dockFor() });
    // The scoped chip is the way back; there is exactly one, not two.
    expect(chips(root)).toHaveLength(1);
    expect(label(chips(root)[0])).toBe('Office playing');
  });

  it('the handle repaints when the bar changes player', () => {
    let fire = null;
    const dock = dockFor({
      onChange: (fn) => { fire = fn; return () => { fire = null; }; },
    });
    const states = OUT_OF_SCOPE();
    states['media_player.living_room'] = {
      entity_id: 'media_player.living_room', state: 'paused',
      attributes: { friendly_name: 'Living room', media_content_type: 'music' },
    };
    const { root } = mount(states, {}, { dashboard: DESK, dock });
    expect(label(chips(root)[0])).toBe('Kitchen playing');
    dock.player = 'media_player.living_room';
    fire();
    expect(label(chips(root)[0])).toBe('Living room paused');
  });

  /* The three the handle has to refuse. It is the count's neighbour on the
   * same strip, and the count is filtered by `summarise` before `select`
   * ever runs (the strip's own `exclude`, the house-wide ignore list, and
   * whether this board asked for a media chip at all). A handle that
   * answers past those filters is a media chip on a strip that said no. */
  it('a board with no media category gets no handle', () => {
    const { root } = mount(
      OUT_OF_SCOPE(), { categories: ['lights', 'locks'] }, { dashboard: DESK, dock: dockFor() },
    );
    expect(chips(root)).toHaveLength(0);
  });

  it('an excluded player gets no handle', () => {
    // The dock knows nothing about a strip's `exclude`, so an excluded
    // speaker can perfectly well be the bar's player.
    const { root } = mount(
      OUT_OF_SCOPE(), { exclude: ['media_player.kitchen'] },
      { dashboard: DESK, dock: dockFor() },
    );
    expect(chips(root)).toHaveLength(0);
  });

  it('an ignored player gets no handle', async () => {
    // Unreachable through the live dock — `nowplaying.js:661` feeds
    // `chooseActive(withoutIgnored(...))`, so an ignored id is never
    // `dock.player` — and asserted anyway, because "never mention this
    // anywhere" is the one rule on this strip that has no exceptions.
    _resetIgnored();
    await loadIgnored(() => Promise.resolve({
      ok: true,
      json: () => Promise.resolve({ entity_ids: ['media_player.kitchen'] }),
    }));
    try {
      const { root } = mount(OUT_OF_SCOPE(), {}, { dashboard: DESK, dock: dockFor() });
      expect(chips(root)).toHaveLength(0);
    } finally {
      _resetIgnored();
    }
  });
});
