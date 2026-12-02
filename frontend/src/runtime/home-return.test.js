// Going back to the home board after a quiet spell (issue #56), on a fake clock.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { LAYER } from '../core/surface-manager.js';
import {
  HOME_POLL_MS,
  STAY_OPEN_DEFAULT,
  createHomeReturn,
  frontFeature,
  forgetWander,
  homeHold,
  noteWander,
  scrollToTop,
  wanderedFrom,
} from './home-return.js';

const MIN = 60_000;

/** A clock with a quiet spell, an injectable touch, rest and hold. */
function harness({ after = 120 } = {}) {
  const state = {
    after,
    lastInput: Date.now(),
    resting: false,
    hold: null,
    homes: 0,
    wakes: new Set(),
  };
  const clock = createHomeReturn({
    afterS: () => state.after,
    lastInputAt: () => state.lastInput,
    resting: () => state.resting,
    hold: () => state.hold,
    goHome: () => { state.homes += 1; },
    wake: (fn) => { state.wakes.add(fn); return () => state.wakes.delete(fn); },
  });
  return {
    state,
    clock,
    touch: () => { state.lastInput = Date.now(); },
    wake: () => { state.resting = false; for (const fn of state.wakes) fn(); },
  };
}

describe('the quiet spell', () => {
  let h;
  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-10-28T12:00:00Z'));
  });
  afterEach(() => {
    h?.clock.stop();
    vi.useRealTimers();
  });

  it('goes home once two minutes pass without a touch, and only once', () => {
    h = harness();
    vi.advanceTimersByTime(2 * MIN - HOME_POLL_MS);
    expect(h.state.homes).toBe(0);
    vi.advanceTimersByTime(HOME_POLL_MS);
    expect(h.state.homes).toBe(1);
    // Still quiet: the screen is home already, nothing runs again.
    vi.advanceTimersByTime(10 * MIN);
    expect(h.state.homes).toBe(1);
  });

  it('starts over at each touch', () => {
    h = harness();
    vi.advanceTimersByTime(90_000);
    h.touch();
    vi.advanceTimersByTime(90_000);
    expect(h.state.homes).toBe(0);
    vi.advanceTimersByTime(30_000 + HOME_POLL_MS);
    expect(h.state.homes).toBe(1);
    // A new stretch after a new touch goes home again.
    h.touch();
    vi.advanceTimersByTime(2 * MIN + HOME_POLL_MS);
    expect(h.state.homes).toBe(2);
  });

  it('follows the screen setting, and never is never', () => {
    h = harness({ after: 300 });
    vi.advanceTimersByTime(4 * MIN);
    expect(h.state.homes).toBe(0);
    vi.advanceTimersByTime(MIN + HOME_POLL_MS);
    expect(h.state.homes).toBe(1);
    h.clock.stop();
    h = harness({ after: 0 });
    vi.advanceTimersByTime(60 * MIN);
    expect(h.state.homes).toBe(0);
    // Not told yet (no hello): nothing either.
    h.clock.stop();
    h = harness({ after: null });
    vi.advanceTimersByTime(60 * MIN);
    expect(h.state.homes).toBe(0);
  });

  it('waits for a hold to end, then goes home if still quiet', () => {
    h = harness();
    h.state.hold = 'call';
    vi.advanceTimersByTime(10 * MIN);
    expect(h.state.homes).toBe(0);
    h.state.hold = null;
    vi.advanceTimersByTime(HOME_POLL_MS);
    expect(h.state.homes).toBe(1);
  });

  it('does nothing while the screen rests, and wakes to home after a long rest', () => {
    h = harness();
    vi.advanceTimersByTime(30_000);
    h.state.resting = true;
    vi.advanceTimersByTime(60 * MIN);
    expect(h.state.homes).toBe(0);
    // The touch that wakes it.
    h.touch();
    h.wake();
    vi.advanceTimersByTime(0);
    expect(h.state.homes).toBe(1);
  });

  it('does not go home on waking from a short rest', () => {
    h = harness();
    h.state.resting = true;
    vi.advanceTimersByTime(MIN);
    h.touch();
    h.wake();
    vi.advanceTimersByTime(HOME_POLL_MS);
    expect(h.state.homes).toBe(0);
  });

  it('does not wake to home when it went home before it rested', () => {
    h = harness();
    vi.advanceTimersByTime(2 * MIN + HOME_POLL_MS);
    expect(h.state.homes).toBe(1);
    h.state.resting = true;
    vi.advanceTimersByTime(30 * MIN);
    h.touch();
    h.wake();
    vi.advanceTimersByTime(HOME_POLL_MS);
    expect(h.state.homes).toBe(1);
  });

  it('a wake that finds a hold leaves the screen where it is', () => {
    h = harness();
    h.state.resting = true;
    vi.advanceTimersByTime(30 * MIN);
    h.state.hold = 'front';
    h.touch();
    h.wake();
    vi.advanceTimersByTime(HOME_POLL_MS);
    expect(h.state.homes).toBe(0);
  });
});

describe('what holds it off', () => {
  afterEach(() => {
    document.body.replaceChildren();
  });

  const none = { surfaces: null, call: null, keyboard: false };

  it('holds for nothing on a plain board', () => {
    document.body.innerHTML = '<div class="hd-root"><div class="hd-canvas"></div></div>';
    expect(homeHold(document, none)).toBe(null);
  });

  it('holds for a call or the intercom', () => {
    expect(homeHold(document, { ...none, call: { state: 'live' } })).toBe('call');
    expect(homeHold(document, { ...none, call: { state: 'ringing' } })).toBe('call');
    expect(homeHold(document, { ...none, call: { state: 'hung_up' } })).toBe(null);
  });

  it('holds for what the house put in front, not for a plain alert or a page', () => {
    const front = (priority) => ({ ...none, surfaces: { snapshot: () => [{ priority }] } });
    expect(homeHold(document, front(LAYER.popup))).toBe('front');
    expect(homeHold(document, front(LAYER.alert + 5))).toBe('front');
    expect(homeHold(document, front(LAYER.critical))).toBe('front');
    expect(homeHold(document, front(LAYER.alarm))).toBe('front');
    expect(homeHold(document, front(LAYER.alert))).toBe(null);
    expect(homeHold(document, front(LAYER.page))).toBe(null);
    expect(homeHold(document, front(LAYER.detail))).toBe(null);
  });

  it('holds for the on-screen keyboard in use', () => {
    expect(homeHold(document, { ...none, keyboard: true })).toBe('keyboard');
    document.body.innerHTML = '<div class="hd-kbd"></div>';
    expect(homeHold(document, none)).toBe('keyboard');
    document.body.innerHTML = '<div class="hd-kbd" hidden></div>';
    expect(homeHold(document, none)).toBe(null);
  });

  it('holds for a video with its sound on, not a muted camera stream', () => {
    document.body.innerHTML = '<video></video>';
    const video = document.querySelector('video');
    Object.defineProperty(video, 'paused', { value: false, configurable: true });
    expect(homeHold(document, none)).toBe('video');
    video.muted = true;
    expect(homeHold(document, none)).toBe(null);
    video.muted = false;
    Object.defineProperty(video, 'paused', { value: true, configurable: true });
    expect(homeHold(document, none)).toBe(null);
  });

  it('holds for a running timer on the glass, and a recipe being cooked from', () => {
    document.body.innerHTML = '<div data-hd-timer-active></div>';
    expect(homeHold(document, none)).toBe('timer');
    document.body.innerHTML = '<div class="is-parked"><div data-hd-timer-active></div></div>';
    expect(homeHold(document, none)).toBe(null);
    document.body.innerHTML = '<div data-hd-awake></div>';
    expect(homeHold(document, none)).toBe('cooking');
  });
});

describe('the board a person wandered from', () => {
  const store = () => {
    const map = new Map();
    return {
      getItem: (k) => (map.has(k) ? map.get(k) : null),
      setItem: (k, v) => map.set(k, String(v)),
      removeItem: (k) => map.delete(k),
    };
  };

  it('keeps the first board tapped away from, and forgets it at home', () => {
    const s = store();
    noteWander('kitchen', s);
    noteWander('garage', s);
    expect(wanderedFrom('garage', s)).toBe('kitchen');
    expect(wanderedFrom('kitchen', s)).toBe(null);
    expect(wanderedFrom('garage', s)).toBe(null);
  });

  it('is forgotten when the server moves the screen', () => {
    const s = store();
    noteWander('kitchen', s);
    forgetWander(s);
    expect(wanderedFrom('garage', s)).toBe(null);
  });
});

describe('scrolling to the top', () => {
  it('puts every scrolled container in the screen back at its top', () => {
    document.body.innerHTML = '<div class="hd-root"><div class="list"></div><div class="other"></div></div>';
    const list = document.querySelector('.list');
    // jsdom lays nothing out, so its scrollTop is always 0: a stand-in that keeps what is set.
    let top = 400;
    Object.defineProperty(list, 'scrollTop', { get: () => top, set: (v) => { top = v; }, configurable: true });
    scrollToTop(document);
    expect(list.scrollTop).toBe(0);
  });
});

describe('what stays open', () => {
  const none = { surfaces: null, call: null, keyboard: false };
  const page = (route, cls = '') => `<div class="hd-win__overlay ${cls}" data-hd-route="${route}"><div class="hd-win__sheet"></div></div>`;
  const musicMode = '<div class="hd-detail hd-detail--musicmode"></div>';

  afterEach(() => {
    document.body.replaceChildren();
  });

  it('knows the feature in front from the top page, or music mode', () => {
    document.body.innerHTML = page('recipes');
    expect(frontFeature(document)).toBe('kitchen');
    document.body.innerHTML = page('meals:todo.shopping');
    expect(frontFeature(document)).toBe('kitchen');
    document.body.innerHTML = page('house') + page('calendar');
    expect(frontFeature(document)).toBe('calendar');
    document.body.innerHTML = page('camera:front_door');
    expect(frontFeature(document)).toBe('cameras');
    document.body.innerHTML = page('shopping');
    expect(frontFeature(document)).toBe('lists');
    // Covered, parked or closing is not in front.
    document.body.innerHTML = page('recipes', 'is-under') + page('house');
    expect(frontFeature(document)).toBe(null);
    document.body.innerHTML = page('recipes', 'is-parked');
    expect(frontFeature(document)).toBe(null);
    document.body.innerHTML = page('house') + musicMode;
    expect(frontFeature(document)).toBe('music-mode');
  });

  it('holds recipes and music mode by default, and nothing else', () => {
    expect(STAY_OPEN_DEFAULT).toEqual(['kitchen', 'music-mode']);
    document.body.innerHTML = page('recipes');
    expect(homeHold(document, none)).toBe('stay-open');
    document.body.innerHTML = musicMode;
    expect(homeHold(document, none)).toBe('stay-open');
    document.body.innerHTML = page('cameras');
    expect(homeHold(document, none)).toBe(null);
  });

  it('follows the screen: a feature it picked stays, one it left out goes', () => {
    document.body.innerHTML = page('cameras');
    expect(homeHold(document, { ...none, stayOpen: ['cameras'] })).toBe('stay-open');
    document.body.innerHTML = musicMode;
    expect(homeHold(document, { ...none, stayOpen: [] })).toBe(null);
    document.body.innerHTML = page('recipes');
    expect(homeHold(document, { ...none, stayOpen: ['music-mode'] })).toBe(null);
  });

  it('never lets go of what holds it regardless', () => {
    document.body.innerHTML = '<div data-hd-timer-active></div>';
    expect(homeHold(document, { ...none, stayOpen: [] })).toBe('timer');
    expect(homeHold(document, { ...none, stayOpen: [], call: { state: 'live' } })).toBe('call');
  });
});

describe('what stays open, on the clock', () => {
  const page = (route) => `<div class="hd-win__overlay" data-hd-route="${route}"><div class="hd-win__sheet"></div></div>`;
  let clock = null;

  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-10-28T12:00:00Z'));
  });
  afterEach(() => {
    clock?.stop();
    clock = null;
    document.body.replaceChildren();
    vi.useRealTimers();
  });

  /** The clock with the real holds over the document, and a screen's stay-open list. */
  function run(stayOpen) {
    const state = { lastInput: Date.now(), homes: 0 };
    clock = createHomeReturn({
      afterS: () => 120,
      lastInputAt: () => state.lastInput,
      resting: () => false,
      hold: () => homeHold(document, { surfaces: null, call: null, keyboard: false, ...(stayOpen ? { stayOpen } : {}) }),
      goHome: () => { state.homes += 1; document.body.replaceChildren(); },
      wake: () => () => {},
    });
    return state;
  }

  for (const [name, dom] of [['recipes', page('recipes')], ['music mode', '<div class="hd-detail--musicmode"></div>']]) {
    it(`keeps ${name} open by default, and goes home once it is left`, () => {
      document.body.innerHTML = dom;
      const state = run();
      vi.advanceTimersByTime(30 * MIN);
      expect(state.homes).toBe(0);
      // Back: off the glass, and a touch.
      document.body.innerHTML = page('house');
      state.lastInput = Date.now();
      vi.advanceTimersByTime(2 * MIN - HOME_POLL_MS);
      expect(state.homes).toBe(0);
      vi.advanceTimersByTime(HOME_POLL_MS);
      expect(state.homes).toBe(1);
    });

    it(`closes ${name} after the spell on a screen that did not ask to keep it`, () => {
      document.body.innerHTML = dom;
      const state = run([]);
      vi.advanceTimersByTime(2 * MIN);
      expect(state.homes).toBe(1);
    });
  }

  it('keeps what a screen added (the calendar) and closes it on one that did not', () => {
    document.body.innerHTML = page('calendar');
    const kept = run(['calendar']);
    vi.advanceTimersByTime(10 * MIN);
    expect(kept.homes).toBe(0);
    clock.stop();
    document.body.innerHTML = page('calendar');
    const closed = run();
    vi.advanceTimersByTime(2 * MIN);
    expect(closed.homes).toBe(1);
  });
});
