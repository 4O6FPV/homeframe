import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import {
  HOUSE_AFTER_MS, _resetHealth, haAway, haConnected, haDownSince, isLocalEntity, needsHouse, onHaAway, setHaConnected,
} from './health.js';

beforeEach(() => {
  sessionStorage.clear();
  vi.useFakeTimers();
  _resetHealth();
});
afterEach(() => vi.useRealTimers());

describe('Home Assistant away, after the wait (#151)', () => {
  it('is not away until it has been unreachable for the pill\'s wait', () => {
    const heard = [];
    onHaAway((away) => heard.push(away));
    setHaConnected(true);
    setHaConnected(false);
    expect(haConnected()).toBe(false);
    expect(haAway()).toBe(false);
    vi.advanceTimersByTime(HOUSE_AFTER_MS - 1);
    expect(haAway()).toBe(false);
    vi.advanceTimersByTime(1);
    expect(haAway()).toBe(true);
    expect(heard).toEqual([true]);
  });

  it('a blip shorter than the wait is never away, and tells nobody', () => {
    const heard = [];
    onHaAway((away) => heard.push(away));
    setHaConnected(true);
    setHaConnected(false);
    vi.advanceTimersByTime(HOUSE_AFTER_MS / 2);
    setHaConnected(true);
    vi.advanceTimersByTime(HOUSE_AFTER_MS * 2);
    expect(haAway()).toBe(false);
    expect(heard).toEqual([]);
  });

  it('is back at once when Home Assistant is, and says so once', () => {
    const heard = [];
    onHaAway((away) => heard.push(away));
    setHaConnected(false);
    vi.advanceTimersByTime(HOUSE_AFTER_MS);
    setHaConnected(false);
    setHaConnected(true);
    setHaConnected(true);
    expect(haAway()).toBe(false);
    expect(heard).toEqual([true, false]);
  });

  it('a screen that starts with Home Assistant answering is never away', () => {
    setHaConnected(true);
    vi.advanceTimersByTime(HOUSE_AFTER_MS * 2);
    expect(haAway()).toBe(false);
  });

  it('stops telling a listener that unsubscribed', () => {
    const heard = [];
    const stop = onHaAway((away) => heard.push(away));
    stop();
    setHaConnected(false);
    vi.advanceTimersByTime(HOUSE_AFTER_MS);
    expect(heard).toEqual([]);
  });
});

describe('a page reloaded in the middle of an outage (#151)', () => {
  it('keeps when it began, and is away at once when the wait is already over', () => {
    setHaConnected(true);
    setHaConnected(false);
    const began = haDownSince();
    vi.advanceTimersByTime(HOUSE_AFTER_MS + 5000);
    _resetHealth(); // the reload: a fresh module, the same session
    const heard = [];
    onHaAway((away) => heard.push(away));
    setHaConnected(false);
    expect(haDownSince()).toBe(began);
    expect(haAway()).toBe(true);
    expect(heard).toEqual([true]);
  });

  it('waits only what is left of the wait', () => {
    setHaConnected(false);
    vi.advanceTimersByTime(HOUSE_AFTER_MS / 2);
    _resetHealth();
    setHaConnected(false);
    expect(haAway()).toBe(false);
    vi.advanceTimersByTime(HOUSE_AFTER_MS / 2);
    expect(haAway()).toBe(true);
  });

  it('forgets it once Home Assistant answers, so the next outage starts fresh', () => {
    setHaConnected(false);
    setHaConnected(true);
    expect(haDownSince()).toBeNull();
    vi.advanceTimersByTime(60_000);
    _resetHealth();
    setHaConnected(false);
    expect(haDownSince()).toBe(Date.now());
  });
});

describe('what needs Home Assistant', () => {
  it('Homeframe\'s own calendars, lists and weather do not', () => {
    expect(isLocalEntity('calendar.homeframe_family')).toBe(true);
    expect(isLocalEntity('todo.homeframe_shopping')).toBe(true);
    expect(isLocalEntity('weather.homeframe')).toBe(true);
    expect(isLocalEntity('weather.homeframe_other')).toBe(false);
    expect(isLocalEntity('light.kitchen')).toBe(false);
    expect(isLocalEntity(null)).toBe(false);
  });

  it('anything that names an entity of Home Assistant\'s does; nothing named does not', () => {
    expect(needsHouse(['light.kitchen'])).toBe(true);
    expect(needsHouse('scene.movie')).toBe(true);
    expect(needsHouse(['todo.homeframe_shopping', 'light.kitchen'])).toBe(true);
    expect(needsHouse(['todo.homeframe_shopping', 'calendar.homeframe_family'])).toBe(false);
    expect(needsHouse([])).toBe(false);
    expect(needsHouse([undefined, ''])).toBe(false);
    expect(needsHouse(null)).toBe(false);
  });
});
