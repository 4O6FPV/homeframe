import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createSurfaceManager, LAYER } from './surface-manager.js';

/** A surface that records what the manager told it. */
function surface(log, name, extra = {}) {
  return {
    key: name,
    show: (info) => log.push(`${name}:show${info?.swap ? ':swap' : ''}`),
    suspend: () => log.push(`${name}:suspend`),
    resume: () => log.push(`${name}:resume`),
    onEnd: (reason) => log.push(`${name}:end:${reason}`),
    ...extra,
  };
}

describe('surface manager — who is in front', () => {
  let sm;
  let log;
  beforeEach(() => {
    vi.useFakeTimers();
    log = [];
    sm = createSurfaceManager({ frame: (fn) => setTimeout(fn, 16), log: { error: () => {} } });
  });
  afterEach(() => vi.useRealTimers());

  it('shows the first request at once', () => {
    const page = sm.request({ ...surface(log, 'page'), layer: 'page' });
    expect(page.front).toBe(true);
    expect(log).toEqual(['page:show']);
    expect(sm.front()).toBe('page');
  });

  it('a popup over a page suspends the page and hands it back when it ends', () => {
    sm.request({ ...surface(log, 'page'), layer: 'page' });
    const popup = sm.request({ ...surface(log, 'popup'), layer: 'popup' });
    expect(log).toEqual(['page:show', 'page:suspend', 'popup:show']);
    popup.end();
    expect(log.at(-1)).toBe('page:resume');
    expect(sm.front()).toBe('page');
  });

  it('a lower request waits behind a higher one, then shows', () => {
    const alert = sm.request({ ...surface(log, 'alert'), layer: 'alert' });
    const page = sm.request({ ...surface(log, 'page'), layer: 'page' });
    expect(page.status).toBe('waiting');
    expect(log).toEqual(['alert:show']);
    alert.end();
    expect(log.at(-1)).toBe('page:show');
  });

  it('a critical alert goes in front of a popup; ending it uncovers the popup, then the page', () => {
    sm.request({ ...surface(log, 'page'), layer: 'page' });
    const popup = sm.request({ ...surface(log, 'popup'), layer: 'popup' });
    const critical = sm.request({ ...surface(log, 'critical'), layer: 'critical' });
    expect(sm.front()).toBe('critical');
    critical.end();
    expect(sm.front()).toBe('popup');
    popup.end();
    expect(sm.front()).toBe('page');
    expect(log.filter((l) => l.startsWith('page'))).toEqual(['page:show', 'page:suspend', 'page:resume']);
  });

  it('preempt: the newest of a priority is in front; queue: first come first shown', () => {
    sm.request({ ...surface(log, 'a'), priority: 30, policy: 'preempt' });
    sm.request({ ...surface(log, 'b'), priority: 30, policy: 'preempt' });
    expect(sm.front()).toBe('b');
    const q1 = createSurfaceManager({ log: { error: () => {} } });
    q1.request({ key: 'x', priority: 30, policy: 'queue' });
    q1.request({ key: 'y', priority: 30, policy: 'queue' });
    expect(q1.front()).toBe('x');
  });

  it('drop: shown now or never', () => {
    sm.request({ ...surface(log, 'alert'), layer: 'alert' });
    const hint = sm.request({ ...surface(log, 'hint'), layer: 'notice', policy: 'drop' });
    expect(hint.status).toBe('dropped');
    expect(log).toContain('hint:end:dropped');
  });

  it('maxWaitMs drops an entry that waited too long', () => {
    sm.request({ ...surface(log, 'alert'), layer: 'alert' });
    const greet = sm.request({ ...surface(log, 'greet'), layer: 'notice', policy: 'queue', maxWaitMs: 1000 });
    vi.advanceTimersByTime(1001);
    expect(greet.status).toBe('dropped');
  });

  it('defer waits until ready() says so, polling', () => {
    let idle = false;
    const reload = sm.request({ ...surface(log, 'reload'), priority: 5, policy: 'defer', ready: () => idle });
    expect(reload.status).toBe('waiting');
    vi.advanceTimersByTime(2500);
    expect(reload.status).toBe('waiting');
    idle = true;
    vi.advanceTimersByTime(1100);
    expect(reload.status).toBe('front');
  });

  it('nothing changes the front under a held finger; it changes a frame after the finger lifts', () => {
    sm.request({ ...surface(log, 'page'), layer: 'page' });
    sm.pointer(true);
    sm.request({ ...surface(log, 'popup'), layer: 'popup' });
    expect(sm.front()).toBe('page');
    sm.pointer(false);
    expect(sm.front()).toBe('page');
    vi.advanceTimersByTime(20);
    expect(sm.front()).toBe('popup');
  });

  it('an urgent entry (an alarm) passes a held finger', () => {
    sm.request({ ...surface(log, 'page'), layer: 'page' });
    sm.pointer(true);
    sm.request({ ...surface(log, 'alarm'), layer: 'alarm', urgent: true });
    expect(sm.front()).toBe('alarm');
  });

  it('a finger that never lifts is let go after the safety time', () => {
    sm.request({ ...surface(log, 'page'), layer: 'page' });
    sm.pointer(true);
    sm.request({ ...surface(log, 'popup'), layer: 'popup' });
    vi.advanceTimersByTime(1400);
    expect(sm.front()).toBe('page');
    vi.advanceTimersByTime(200);
    expect(sm.front()).toBe('popup');
  });

  it('no front change during a transition; it lands when the transition ends', () => {
    sm.request({ ...surface(log, 'page'), layer: 'page' });
    sm.transition(300);
    expect(sm.transitioning()).toBe(true);
    sm.request({ ...surface(log, 'popup'), layer: 'popup' });
    expect(sm.front()).toBe('page');
    vi.advanceTimersByTime(320);
    expect(sm.front()).toBe('popup');
  });

  it('a transition ended early lets the front change at once', () => {
    sm.request({ ...surface(log, 'page'), layer: 'page' });
    const done = sm.transition(300);
    sm.request({ ...surface(log, 'popup'), layer: 'popup' });
    done();
    vi.advanceTimersByTime(17);
    expect(sm.front()).toBe('popup');
  });

  it('the same key replaces in place (swap), telling the old one', () => {
    sm.request({ ...surface(log, 'card'), layer: 'popup' });
    sm.request({ ...surface(log, 'card'), layer: 'alert' });
    expect(log).toEqual(['card:show', 'card:end:replaced', 'card:show:swap']);
    expect(sm.snapshot()).toHaveLength(1);
  });

  it('exclusive: one live entry on its layer', () => {
    sm.request({ ...surface(log, 'nav'), layer: 'page' });
    sm.request({ ...surface(log, 'other'), layer: 'page', exclusive: true });
    expect(log).toContain('nav:end:replaced');
    expect(sm.front()).toBe('other');
  });

  it('suspend may end what has no meaning covered', () => {
    sm.request({ ...surface(log, 'hint'), layer: 'notice', suspend: () => 'end' });
    sm.request({ ...surface(log, 'alert'), layer: 'alert' });
    expect(log).toContain('hint:end:covered');
    expect(sm.snapshot().map((e) => e.key)).toEqual(['alert']);
  });

  it('busy() is a person mid-task: a page or detail open or covered, not a popup alone', () => {
    expect(sm.busy()).toBe(false);
    const popup = sm.request({ key: 'popup', layer: 'popup' });
    expect(sm.busy()).toBe(false);
    sm.request({ key: 'page', layer: 'page' });
    expect(sm.busy()).toBe(true);
    popup.end();
    expect(sm.busy()).toBe(true);
  });

  it('rest() ends what asked to end at rest and keeps the rest', () => {
    sm.request({ ...surface(log, 'nav'), layer: 'page', endOnRest: true });
    sm.request({ ...surface(log, 'card'), layer: 'alert' });
    sm.rest();
    expect(log).toContain('nav:end:rest');
    expect(sm.front()).toBe('card');
  });

  it('afterGesture runs at once when free, else once the finger lifts', () => {
    const fn = vi.fn();
    sm.afterGesture(fn);
    expect(fn).toHaveBeenCalledTimes(1);
    sm.pointer(true);
    const later = vi.fn();
    sm.afterGesture(later);
    expect(later).not.toHaveBeenCalled();
    sm.pointer(false);
    vi.advanceTimersByTime(20);
    expect(later).toHaveBeenCalledTimes(1);
  });

  it('afterGesture waits for a running transition', () => {
    sm.transition(200);
    const fn = vi.fn();
    sm.afterGesture(fn);
    vi.advanceTimersByTime(100);
    expect(fn).not.toHaveBeenCalled();
    vi.advanceTimersByTime(150);
    expect(fn).toHaveBeenCalledTimes(1);
  });

  it('a surface that throws does not stop the next one showing', () => {
    sm.request({ key: 'bad', layer: 'page', suspend: () => { throw new Error('x'); } });
    const popup = sm.request({ ...surface(log, 'popup'), layer: 'popup' });
    expect(popup.front).toBe(true);
  });

  it('LAYER orders user surfaces under everything the house raises', () => {
    expect(LAYER.page).toBeLessThan(LAYER.detail);
    expect(LAYER.detail).toBeLessThan(LAYER.popup);
    expect(LAYER.popup).toBeLessThan(LAYER.alert);
    expect(LAYER.alert).toBeLessThan(LAYER.critical);
    expect(LAYER.critical).toBeLessThan(LAYER.alarm);
  });
});

describe('surface manager — the transition tap guard', () => {
  /** A finger's tap at `stamp` on the input clock: down, up, click. */
  const tap = (node, stamp) => {
    const down = new Event('pointerdown', { bubbles: true });
    Object.defineProperty(down, 'timeStamp', { value: stamp });
    node.dispatchEvent(down);
    node.dispatchEvent(new Event('pointerup', { bubbles: true }));
    node.click();
  };

  it('swallows a tap on a moving surface, lets Back through, and leaves the board alone', () => {
    let perf = 5000;
    const sm = createSurfaceManager({ perfNow: () => perf });
    const detach = sm.attach(document, { trusted: () => true });
    document.body.innerHTML = `<div class="hd-win__overlay"><button class="go">Go</button><button class="hd-win__back">Back</button></div><button class="tile">Tile</button>`;
    const hits = [];
    for (const sel of ['.go', '.hd-win__back', '.tile']) document.querySelector(sel).addEventListener('click', () => hits.push(sel));
    sm.transition(300);
    for (const sel of ['.go', '.hd-win__back', '.tile']) tap(document.querySelector(sel), 5100);
    expect(hits).toEqual(['.hd-win__back', '.tile']);
    perf = 5400;
    tap(document.querySelector('.go'), 5400);
    expect(hits.at(-1)).toBe('.go');
    detach();
    document.body.innerHTML = '';
  });

  it('judges a tap by when the finger came down, not when a busy page dispatched it', () => {
    let perf = 1000;
    const sm = createSurfaceManager({ perfNow: () => perf });
    const detach = sm.attach(document, { trusted: () => true });
    document.body.innerHTML = '<div class="hd-win__overlay"><button class="go">Go</button></div>';
    const go = document.querySelector('.go');
    const hits = [];
    go.addEventListener('click', () => hits.push('go'));
    // A sheet opened at 1000 slides until 1240; the second tap of a double tap
    // came down at 1100 but reached the page at 1400 (a long task in between).
    sm.transition(240);
    perf = 1400;
    const down = new Event('pointerdown', { bubbles: true });
    Object.defineProperty(down, 'timeStamp', { value: 1100 });
    go.dispatchEvent(down);
    go.dispatchEvent(new Event('pointerup', { bubbles: true }));
    go.click();
    expect(hits).toEqual([]);
    // A tap that came down after the slide is a tap.
    const later = new Event('pointerdown', { bubbles: true });
    Object.defineProperty(later, 'timeStamp', { value: 1300 });
    go.dispatchEvent(later);
    go.dispatchEvent(new Event('pointerup', { bubbles: true }));
    go.click();
    expect(hits).toEqual(['go']);
    detach();
    document.body.innerHTML = '';
  });
});

describe('surface manager — the wall clock stepping back (audit M5)', () => {
  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it('a transition ends on time even when Date.now() jumps back ten minutes', () => {
    vi.useFakeTimers();
    const sm = createSurfaceManager({ frame: (fn) => setTimeout(fn, 16), log: { error: () => {} } });
    const log = [];
    sm.request({ ...surface(log, 'page'), layer: 'page' });
    sm.transition(300);
    // NTP steps the wall clock back mid-transition; the monotonic clock does not move back.
    vi.setSystemTime(Date.now() - 10 * 60 * 1000);
    sm.request({ ...surface(log, 'popup'), layer: 'popup' });
    vi.advanceTimersByTime(320);
    expect(sm.transitioning()).toBe(false);
    expect(sm.front()).toBe('popup');
  });
});
