/**
 * The alert cache.
 *
 * Module-level state, shared by three surfaces on purpose — the resting
 * screen, the summary strip and a board card must agree. Two of them
 * disagreeing about whether the back door is unlocked is worse than neither
 * saying so.
 *
 * Nothing here derives an alert. That is the server's job, because an alert is
 * a state plus a duration and a duration needs exactly one clock.
 */

import { beforeEach, describe, expect, it, vi } from 'vitest';

import {
  alertsLoaded,
  currentAlerts,
  isFleetAlert,
  onAlerts,
  remedyFor,
  resetAlerts,
  setAlertScope,
  setAlerts,
  setSelfPanel,
  sinceShort,
  sinceText,
  visibleAlerts,
} from './alerts.js';
import { _resetIgnored, loadIgnored } from './ignored.js';

const alert = (extra = {}) => ({
  rule_id: 'r', entity_id: 'lock.front', text: 'Front Door is unlocked',
  severity: 'warning', seconds: 0, ...extra,
});

beforeEach(() => {
  resetAlerts();
  _resetIgnored();
});

describe('holding what the server said', () => {
  it('starts empty and unloaded', () => {
    expect(currentAlerts()).toEqual([]);
    expect(alertsLoaded()).toBe(false);
  });

  it('knows the difference between "none" and "not told yet"', () => {
    // A surface that cannot tell them apart shows an empty alert area as if it
    // were good news, on a panel that has not heard from the server.
    setAlerts([]);
    expect(alertsLoaded()).toBe(true);
  });

  it('survives being handed something that is not a list', () => {
    setAlerts(null);
    expect(currentAlerts()).toEqual([]);
  });
});

describe('telling the surfaces', () => {
  it('calls a new listener with what it already has', () => {
    // Otherwise a surface mounted after the socket message sits empty until
    // something else changes — which on a resting screen could be hours.
    setAlerts([alert()]);
    const listener = vi.fn();
    onAlerts(listener);
    expect(listener).toHaveBeenCalledWith([expect.objectContaining({ text: expect.any(String) })]);
  });

  it('does not call a listener before the server has said anything', () => {
    const listener = vi.fn();
    onAlerts(listener);
    expect(listener).not.toHaveBeenCalled();
  });

  it('stays quiet when the set has not actually changed', () => {
    // A panel repainting its alert area every time a light changes would
    // animate for no reason, and on the resting screen that is a moving
    // element in a dark room at 3am.
    setAlerts([alert()]);
    const listener = vi.fn();
    onAlerts(listener);
    listener.mockClear();

    setAlerts([alert()]);
    expect(listener).not.toHaveBeenCalled();
  });

  it('speaks up when something is added, removed or reworded', () => {
    setAlerts([alert()]);
    const listener = vi.fn();
    onAlerts(listener);
    listener.mockClear();

    setAlerts([alert(), alert({ entity_id: 'lock.back' })]);
    expect(listener).toHaveBeenCalledTimes(1);

    setAlerts([alert({ text: 'Front Door is jammed' })]);
    expect(listener).toHaveBeenCalledTimes(2);
  });

  it('ignores a changing age, which ticks constantly', () => {
    // `seconds` climbs on every push. Repainting for it would make the alert
    // area the busiest thing on a resting screen.
    setAlerts([alert({ seconds: 60 })]);
    const listener = vi.fn();
    onAlerts(listener);
    listener.mockClear();

    setAlerts([alert({ seconds: 120 })]);
    expect(listener).not.toHaveBeenCalled();
  });

  it('can be unsubscribed', () => {
    const listener = vi.fn();
    onAlerts(listener)();
    setAlerts([alert()]);
    expect(listener).not.toHaveBeenCalled();
  });
});

describe('how long it has been wrong', () => {
  it('says nothing about something that just happened', () => {
    // "for 0 min" is noise, and reads as broken.
    expect(sinceText(0)).toBe('');
    expect(sinceText(59)).toBe('');
  });

  it('rounds minutes hard', () => {
    // "23 minutes" invites you to work out whether that is a problem. "20
    // minutes" is the same fact with the arithmetic already done.
    expect(sinceText(60 * 23)).toBe('25 min');
    expect(sinceText(60 * 21)).toBe('20 min');
  });

  it('never rounds down to nothing', () => {
    // A minute and a half rounds to zero fives. "1 min" is both accurate and
    // the smallest thing worth saying; "0 min" would read as broken.
    expect(sinceText(90)).toBe('1 min');
  });

  it('moves up to hours and days', () => {
    expect(sinceText(3600)).toBe('1 hour');
    expect(sinceText(3600 * 5)).toBe('5 hours');
    expect(sinceText(86_400)).toBe('1 day');
    expect(sinceText(86_400 * 3)).toBe('3 days');
  });

  it('says nothing rather than NaN', () => {
    expect(sinceText(undefined)).toBe('');
    expect(sinceText('nonsense')).toBe('');
  });
});

describe('acting on an alert', () => {
  const alert = (entityId, text = 'Garage is open') => ({
    rule_id: 'r', entity_id: entityId, text, severity: 'warning', seconds: 900,
  });

  it('offers the obvious fix for the things that have one', () => {
    // An alert you can only read is half a control: "garage left open" is a
    // fact you then have to go and act on somewhere else, and the somewhere
    // else may not be on the page you are looking at.
    expect(remedyFor(alert('cover.garage')).service).toBe('cover.close_cover');
    expect(remedyFor(alert('lock.front')).service).toBe('lock.lock');
    expect(remedyFor(alert('switch.heater')).service).toBe('switch.turn_off');
  });

  it('offers nothing for something with no inverse', () => {
    // A door *sensor* reporting open has no service that closes a door, and a
    // button that silently does nothing is worse than no button.
    expect(remedyFor(alert('binary_sensor.back_door'))).toBeNull();
    // Nor should a dashboard offer to silence a smoke alarm.
    expect(remedyFor(alert('binary_sensor.hall_smoke'))).toBeNull();
  });

  it('survives an alert with no entity at all', () => {
    expect(remedyFor({})).toBeNull();
    expect(remedyFor(null)).toBeNull();
  });

  it("takes the server's remedy when it sends one, the same one the TVs get", () => {
    // backend alerts/remedy.py: one answer for the walls and OK on a TV remote.
    const served = {
      ...alert('lock.front'),
      remedy: { service: 'lock.lock', label: 'Lock it', verb: 'Lock', working: 'Locking…' },
    };
    expect(remedyFor(served)).toEqual({ service: 'lock.lock', label: 'Lock it', verb: 'Lock' });
    // The server's "nothing obvious" wins over the domain guess.
    expect(remedyFor({ ...alert('switch.server_rack'), remedy: null })).toBeNull();
    // A malformed one is no remedy, never a broken button.
    expect(remedyFor({ ...alert('lock.front'), remedy: { service: 'nonsense' } })).toBeNull();
  });
});

describe('which alerts this dashboard shows', () => {
  const two = () => setAlerts([
    { rule_id: 'doors_unlocked', entity_id: 'lock.front', text: 'Front Door is unlocked',
      severity: 'warning', seconds: 0 },
    { rule_id: 'garage_open', entity_id: 'cover.garage', text: 'Garage is open',
      severity: 'warning', seconds: 0 },
  ]);

  it('shows everything when nothing has been chosen', () => {
    // An empty list is the unconfigured default, not a selection of nothing.
    // `people: []` was read the other way once and every unconfigured
    // dashboard silently stopped saying who was home.
    two();
    setAlertScope({ alert_rules: [] });
    expect(visibleAlerts()).toHaveLength(2);
  });

  it('shows only the chosen rules', () => {
    two();
    setAlertScope({ alert_rules: ['garage_open'] });
    expect(visibleAlerts().map((a) => a.rule_id)).toEqual(['garage_open']);
  });

  it('shows nothing when the dashboard has them off', () => {
    two();
    setAlertScope({ alerts: false });
    expect(visibleAlerts()).toEqual([]);
  });

  it('treats a missing scope as "show everything"', () => {
    // A dashboard saved before this existed has no `ambient.alert_rules` at
    // all, and must not lose its alerts because of it.
    two();
    setAlertScope(undefined);
    expect(visibleAlerts()).toHaveLength(2);
  });

  it('tells the surfaces when the selection changes', () => {
    // Otherwise a panel reassigned to another dashboard keeps showing the
    // previous room's alerts until something else happens to change.
    two();
    const listener = vi.fn();
    onAlerts(listener);
    listener.mockClear();

    setAlertScope({ alert_rules: ['garage_open'] });
    expect(listener).toHaveBeenCalledWith([expect.objectContaining({ rule_id: 'garage_open' })]);
  });
});

/**
 * A panel being dark is the fleet's fact, not a room's.
 *
 * The defect these pin: a wall sat dark for six and a half hours while the
 * server had known within a minute. `panel_offline` reached the wire and every
 * surface dropped it — the bedroom because its `alert_rules` was a list
 * curated before the rule existed, and nowhere else because nothing said it.
 */
describe('the fleet carve-out', () => {
  const fleet = (extra = {}) => alert({
    rule_id: 'panel_offline', entity_id: 'panel.bedroom', name: 'Bedroom',
    text: 'Bedroom has stopped reporting', severity: 'warning', seconds: 7500, ...extra,
  });
  const door = () => alert({ rule_id: 'garage_open', entity_id: 'cover.garage' });

  it('knows a fleet alert from a house one', () => {
    expect(isFleetAlert(fleet())).toBe(true);
    expect(isFleetAlert(door())).toBe(false);
    expect(isFleetAlert(undefined)).toBe(false);
  });

  it('survives a room list that was written before the rule existed', () => {
    // e2e/fixtures/boards/bedroom.json's real list, which is the defect: on
    // the one board somebody took the trouble to configure, the rule was
    // dropped outright.
    setAlerts([fleet(), door()]);
    setAlertScope({ alert_rules: ['garage_open', 'doors_unlocked', 'safety'] });
    expect(visibleAlerts().map((a) => a.entity_id)).toEqual(['panel.bedroom', 'cover.garage']);
  });

  it('is a carve-out, not a hole: an unlisted house rule is still filtered', () => {
    setAlerts([fleet(), alert({ rule_id: 'window_open', entity_id: 'cover.study' })]);
    setAlertScope({ alert_rules: ['garage_open'] });
    expect(visibleAlerts().map((a) => a.entity_id)).toEqual(['panel.bedroom']);
  });

  it('is not a bypass: a dashboard with alerts off says nothing at all', () => {
    setAlerts([fleet()]);
    setAlertScope({ alerts: false });
    expect(visibleAlerts()).toEqual([]);
  });
});

describe('a panel cannot announce its own death', () => {
  const panels = () => setAlerts([
    alert({ rule_id: 'panel_offline', entity_id: 'panel.kitchen', name: 'Kitchen' }),
    alert({ rule_id: 'panel_offline', entity_id: 'panel.desk', name: 'Desk' }),
    alert({ rule_id: 'unlocked', entity_id: 'lock.front' }),
  ]);

  it('drops its own panel and only its own', () => {
    /* `liveness_seen` is the keeper's timestamp, so an agent that dies under a
     * perfectly healthy Chromium makes that Chromium the one screen in the
     * house saying it is offline — the right value about the wrong subject. */
    panels();
    setSelfPanel('kitchen');
    expect(visibleAlerts().map((a) => a.entity_id)).toEqual(['panel.desk', 'lock.front']);
  });

  it('excludes nothing in a viewer session', () => {
    // A phone has no `panel_id` and should hear about every wall.
    panels();
    setSelfPanel(null);
    expect(visibleAlerts()).toHaveLength(3);
  });

  it('tells the surfaces, because they mount before boot knows', () => {
    panels();
    const listener = vi.fn();
    onAlerts(listener);
    listener.mockClear();

    setSelfPanel('kitchen');
    expect(listener).toHaveBeenCalledWith([
      expect.objectContaining({ entity_id: 'panel.desk' }),
      expect.objectContaining({ entity_id: 'lock.front' }),
    ]);
  });

  it('is cleared by a reset, like every other piece of this module', () => {
    panels();
    setSelfPanel('kitchen');
    resetAlerts();
    panels();
    expect(visibleAlerts()).toHaveLength(3);
  });
});

describe('the house-wide ignore list reaches alerts too', () => {
  it('drops an ignored entity, and only that one', async () => {
    /* "Never mention this entity anywhere" is the one rule with no exceptions,
     * and until now it reached only the state-derived surfaces: core/ignored.js
     * filters state maps and nothing filtered alerts. The fleet carve-out sits
     * BELOW it, so an ignored panel is silent even though a room list could
     * not have silenced it. */
    await loadIgnored(async () => ({ ok: true, json: async () => ({ entity_ids: ['panel.workshop'] }) }));
    setAlerts([
      alert({ rule_id: 'panel_offline', entity_id: 'panel.workshop', name: 'Workshop' }),
      alert({ rule_id: 'panel_offline', entity_id: 'panel.desk', name: 'Desk' }),
    ]);
    expect(visibleAlerts().map((a) => a.entity_id)).toEqual(['panel.desk']);
  });
});

describe('how long, in a glance', () => {
  it('starts at a minute and rounds down, the way sinceText does', () => {
    // Same 60-second floor and the same empty string below it, so the chip and
    // the sheet never disagree about where a duration starts being worth saying.
    expect([0, 59, 60, 119, 3599, 3600, 7500, 86399, 86400].map(sinceShort))
      .toEqual(['', '', '1m', '1m', '59m', '1h', '2h', '23h', '1d']);
    expect(sinceShort(undefined)).toBe('');
    expect(sinceShort(30)).toBe(sinceText(30));
  });
});

describe('one meaning for one callback', () => {
  /* `setAlertScope` handed listeners `visibleAlerts()` while `setAlerts` and
   * `onAlerts` handed them the raw array. Harmless while all four consumers
   * ignored the argument, and a trap the moment one used it: a panel's own
   * death would arrive unfiltered through two of the three doors. */
  const both = () => setAlerts([
    alert({ rule_id: 'panel_offline', entity_id: 'panel.kitchen', name: 'Kitchen' }),
    alert({ rule_id: 'unlocked', entity_id: 'lock.front' }),
  ]);

  it('setAlerts hands the listener the visible set', () => {
    setSelfPanel('kitchen');
    const listener = vi.fn();
    onAlerts(listener);
    both();
    expect(listener).toHaveBeenLastCalledWith([expect.objectContaining({ entity_id: 'lock.front' })]);
  });

  it('onAlerts hands a late subscriber the visible set', () => {
    setSelfPanel('kitchen');
    both();
    const listener = vi.fn();
    onAlerts(listener);
    expect(listener).toHaveBeenCalledWith([expect.objectContaining({ entity_id: 'lock.front' })]);
  });
});

describe('house alerts from Home Assistant', () => {
  it('reach a board whose room list names only other rules, and tapping one opens nothing', async () => {
    const { setAlerts, setAlertScope, visibleAlerts, actOnAlert } = await import('./alerts.js');
    setAlertScope({ alert_rules: ['garage_open'] });
    setAlerts([
      { rule_id: 'house:washer', entity_id: '', text: 'Washer is done', name: 'Washer is done', severity: 'info', seconds: 0 },
      { rule_id: 'doors_unlocked', entity_id: 'lock.front', text: 'Front unlocked', name: 'Front', severity: 'warning', seconds: 0 },
    ]);
    expect(visibleAlerts().map((a) => a.rule_id)).toEqual(['house:washer']);
    const openMoreInfo = vi.fn();
    expect(await actOnAlert(visibleAlerts()[0], { openMoreInfo })).toBe(false);
    expect(openMoreInfo).not.toHaveBeenCalled();
    setAlertScope({});
    setAlerts([]);
  });
});

describe('a house alert for some rooms', () => {
  it('shows on those rooms’ panels and on phones, not on the others', async () => {
    const mod = await import('./alerts.js');
    mod.resetAlerts();
    const kitchenOnly = { rule_id: 'house:washer', key: 'washer', name: 'Washer', text: 'Washer', severity: 'info', rooms: ['kitchen'] };
    const everywhere = { rule_id: 'house:door', key: 'door', name: 'Door', text: 'Door', severity: 'info', rooms: [] };
    mod.setAlerts([kitchenOnly, everywhere]);
    mod.setSelfRoom('bedroom');
    expect(mod.visibleAlerts().map((a) => a.key)).toEqual(['door']);
    mod.setSelfRoom('kitchen');
    expect(mod.visibleAlerts().map((a) => a.key)).toEqual(['washer', 'door']);
    mod.setSelfRoom(null); // a phone
    expect(mod.visibleAlerts().map((a) => a.key)).toEqual(['washer', 'door']);
    mod.resetAlerts();
  });
});

describe('a critical alert wakes the glass', () => {
  it('wakes once per critical alert, not for warnings, and again for a new one', async () => {
    const { createCriticalWake } = await import('./alerts.js');
    const wake = vi.fn();
    const listen = createCriticalWake(wake);
    listen([{ rule_id: 'washer', severity: 'warn' }]);
    expect(wake).not.toHaveBeenCalled();
    listen([{ rule_id: 'smoke', severity: 'critical' }]);
    listen([{ rule_id: 'smoke', severity: 'critical' }, { rule_id: 'washer', severity: 'warn' }]);
    expect(wake).toHaveBeenCalledTimes(1);
    listen([]);
    listen([{ rule_id: 'smoke', severity: 'critical' }]);
    expect(wake).toHaveBeenCalledTimes(2);
  });

  it('wakes for the doorbell too (#142)', async () => {
    const { createCriticalWake } = await import('./alerts.js');
    const wake = vi.fn();
    const listen = createCriticalWake(wake);
    listen([{ rule_id: 'house:doorbell-front_door_doorbell', key: 'doorbell-front_door_doorbell', kind: 'doorbell', severity: 'warning' }]);
    expect(wake).toHaveBeenCalledTimes(1);
  });
});
