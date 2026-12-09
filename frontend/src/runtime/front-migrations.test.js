// The things that used to draw themselves over everything now ask the one
// arbiter (core/surface-manager.js): the alarm ring, the intercom card and the
// classic boards' overlay slot (docs/UI-QUALITY.md §6, "Not yet migrated").
import { afterEach, describe, expect, it, vi } from 'vitest';

import { getAlarms, resetAlarms, setAlarms } from '../core/alarms.js';
import { clearIntercomCall, setIntercomCall } from '../core/intercom.js';
import { callLine } from './intercom-words.js';
import { createSurfaceManager, LAYER } from '../core/surface-manager.js';
import { createAlarmRing } from './alarm-ring.js';
import { CARD_PRIORITY, createIntercom } from './intercom.js';
import { OverlayHost } from './overlays.js';

const quiet = { log: { error: () => {} } };
const ALARM = { id: 'work', label: 'Work', time: '06:30', days: [], panels: ['bedside'], snooze_minutes: 7, sound: 'classic' };
const ringing = (revision, rings) => ({ type: 'alarms', revision, now: Date.now(), alarms: [ALARM], upcoming: [], ringing: rings });
const ring = { alarm_id: 'work', occurrence_at: 1000, since: 1000, snoozed_until: null, panels: ['bedside'] };

function ringer(manager) {
  const sound = { start: vi.fn(async () => true), stop: vi.fn(), prefetch: vi.fn(), playing: () => null };
  return createAlarmRing({
    panelId: 'bedside', api: {}, sound, target: new EventTarget(), host: document.body,
    every: () => 0, cancel: () => {}, manager,
  });
}

afterEach(() => {
  resetAlarms();
  clearIntercomCall();
  document.body.replaceChildren();
});

describe('the alarm ring is the front', () => {
  it('covers an open page and a popup, which wait and come back when it is answered', () => {
    const sm = createSurfaceManager(quiet);
    const log = [];
    sm.request({ key: 'nav', layer: 'page', suspend: () => log.push('page:covered'), resume: () => log.push('page:back') });
    const r = ringer(sm);
    setAlarms(ringing(1, [ring]));
    r.update(getAlarms());
    expect(document.querySelector('.hd-alarm-ring')).not.toBeNull();
    expect(sm.front()).toBe('alarm-ring');
    expect(log).toEqual(['page:covered']);
    // A doorbell while it rings waits behind it.
    const popup = sm.request({ key: 'card', layer: 'popup', show: () => log.push('popup:show') });
    expect(popup.front).toBe(false);
    // Answered (the server says it stopped): the popup comes, then the page.
    setAlarms(ringing(2, []));
    r.update(getAlarms());
    expect(document.querySelector('.hd-alarm-ring')).toBeNull();
    expect(log).toContain('popup:show');
    popup.end();
    expect(log.at(-1)).toBe('page:back');
    r.destroy();
  });

  it('is not closed by Back', () => {
    const sm = createSurfaceManager(quiet);
    const r = ringer(sm);
    setAlarms(ringing(1, [ring]));
    r.update(getAlarms());
    expect(sm.back()).toBe(false);
    expect(document.querySelector('.hd-alarm-ring')).not.toBeNull();
    r.destroy();
  });
});

describe('the intercom card asks for the front', () => {
  const call = { id: 'c1', role: 'callee', state: 'ringing', mode: 'live', urgent: false, auto: false,
    peer: { id: 'panel:bedside', kind: 'screen', name: 'Bedside', room: 'bedroom' }, started_ms: 1, answered_ms: null };

  it('is over a popup, under an alarm that covers it and hands it back', () => {
    expect(CARD_PRIORITY).toBeGreaterThan(LAYER.alert);
    expect(CARD_PRIORITY).toBeLessThan(LAYER.critical);
    const sm = createSurfaceManager(quiet);
    const ui = createIntercom({ api: { intercom: () => Promise.resolve({}) }, manager: sm });
    setIntercomCall(call);
    expect(sm.front()).toBe('intercom-card');
    expect(ui.root.style.visibility).toBe('');
    const alarm = sm.request({ key: 'alarm', layer: 'alarm', urgent: true });
    expect(ui.root.style.visibility).toBe('hidden');
    expect(ui.root.hasAttribute('inert')).toBe(true);
    alarm.end();
    expect(ui.root.style.visibility).toBe('');
    // Answered: a bar, not a card; the front is free again.
    setIntercomCall({ ...call, state: 'live', answered_ms: 2 });
    expect(sm.front()).toBe(null);
    ui.destroy();
  });
});

describe('the intercom words after a decline', () => {
  it('the screen that declined says so; the caller hears who said not now', () => {
    const ended = { state: 'ended', reason: 'declined', peer: { name: 'Bedroom' } };
    expect(callLine({ ...ended, role: 'callee' })).toBe('Call declined');
    expect(callLine({ ...ended, role: 'caller' })).toBe('Bedroom said not now');
  });
});

describe('the classic overlay slot asks for the front', () => {
  const host = (sm) => new OverlayHost(document.body, {
    renderWidget: () => document.createElement('div'), context: () => ({}), manager: sm,
  });

  it('a popup is over a detail screen, and Back dismisses it', () => {
    vi.useFakeTimers();
    const sm = createSurfaceManager(quiet);
    const log = [];
    sm.request({ key: 'detail', layer: 'detail', suspend: () => log.push('detail:covered'), resume: () => log.push('detail:back') });
    const h = host(sm);
    h.showPopup({ widget: { type: 'camera' }, duration: 30 });
    expect(h.isShowing).toBe(true);
    expect(document.querySelector('.hd-overlay--reactive').isConnected).toBe(true);
    expect(log).toEqual(['detail:covered']);
    expect(sm.back()).toBe(true);
    expect(h.isShowing).toBe(false);
    expect(log.at(-1)).toBe('detail:back');
    vi.useRealTimers();
  });

  it('waits for a held finger to lift', () => {
    vi.useFakeTimers();
    const sm = createSurfaceManager({ ...quiet, frame: (fn) => setTimeout(fn, 16) });
    const h = host(sm);
    sm.pointer(true);
    const node = h.showPopup({ widget: {}, duration: 30 });
    expect(node.isConnected).toBe(false);
    sm.pointer(false);
    vi.advanceTimersByTime(20);
    expect(node.isConnected).toBe(true);
    h.destroy();
    vi.useRealTimers();
  });
});
