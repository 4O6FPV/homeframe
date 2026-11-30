import { describe, expect, it } from 'vitest';
import { createSurfaceManager } from './surface-manager.js';

/** A window stand-in: history with a stack, popstate on back()/go(), keydown.
 *  Like Chromium, the platform's Back skips entries pushed without a user
 *  gesture (`win.gesture` false while they were pushed). */
function fakeWin() {
  const target = new EventTarget();
  const stack = [{ state: null, url: 'http://x/d?page=home', gesture: true }];
  let at = 0;
  const pop = () => queueMicrotask(() => target.dispatchEvent(new Event('popstate')));
  const win = {
    gesture: true,
    addEventListener: target.addEventListener.bind(target),
    removeEventListener: target.removeEventListener.bind(target),
    dispatchEvent: target.dispatchEvent.bind(target),
    get location() { return { href: stack[at].url }; },
    history: {
      get state() { return stack[at].state; },
      get length() { return stack.length; },
      pushState(state, _t, url) { stack.splice(at + 1); stack.push({ state, url: String(url), gesture: win.gesture }); at += 1; },
      replaceState(state, _t, url) { stack[at] = { ...stack[at], state, url: String(url) }; },
      back() { win.history.go(-1); },
      go(n) {
        const to = Math.max(0, Math.min(stack.length - 1, at + n));
        if (to === at) return;
        at = to;
        pop();
      },
    },
    // The platform's Back (an Android WebView's goBack): skips gesture-less entries.
    systemBack() {
      let to = at - 1;
      while (to > 0 && !stack[to].gesture) to -= 1;
      if (to < 0 || to === at) return;
      at = to;
      pop();
    },
    depth: () => at,
  };
  return win;
}
const tick = () => new Promise((r) => setTimeout(r, 0));
const quiet = { log: { error: () => {} } };

describe('surface manager — Back (Escape, a tablet\'s system Back)', () => {
  it('Back goes to the front entry, one level, and only one that answers Back', () => {
    const sm = createSurfaceManager(quiet);
    const backs = [];
    sm.request({ key: 'nav', layer: 'page', back: () => { backs.push('nav'); return true; } });
    expect(sm.back()).toBe(true);
    expect(backs).toEqual(['nav']);
    // An alarm in front has no Back: nothing under it is reached.
    sm.request({ key: 'alarm', layer: 'alarm', urgent: true });
    expect(sm.back()).toBe(false);
    expect(backs).toEqual(['nav']);
  });

  it('Escape is a Back, unless something nearer took it', () => {
    const sm = createSurfaceManager(quiet);
    const win = fakeWin();
    sm.attachBack(win);
    let n = 0;
    sm.request({ key: 'nav', layer: 'page', back: () => { n += 1; return true; } });
    const esc = new Event('keydown', { cancelable: true });
    esc.key = 'Escape';
    win.dispatchEvent(esc);
    expect(n).toBe(1);
    expect(esc.defaultPrevented).toBe(true);
    const taken = new Event('keydown', { cancelable: true });
    taken.key = 'Escape';
    taken.preventDefault();
    win.dispatchEvent(taken);
    expect(n).toBe(1);
  });

  it('keeps one history entry per level, so the system Back steps down every level', async () => {
    const sm = createSurfaceManager(quiet);
    const win = fakeWin();
    sm.attachBack(win);
    let levels = 1;
    let handle = null;
    handle = sm.request({
      key: 'nav',
      layer: 'page',
      depth: () => levels,
      back: () => {
        levels -= 1;
        if (!levels) handle.end();
        else handle.update();
        return true;
      },
    });
    // Two more levels opened by taps (a user gesture each).
    levels = 3;
    handle.update();
    expect(win.depth()).toBe(3);
    // The Backs come with no gesture on the page: nothing may be pushed then.
    win.gesture = false;
    for (const left of [2, 1, 0]) {
      win.systemBack();
      await tick();
      expect(levels).toBe(left);
      expect(win.depth()).toBe(left);
    }
  });

  it('takes its history entry off again when closed by its own button, keeping the page URL', async () => {
    const sm = createSurfaceManager(quiet);
    const win = fakeWin();
    sm.attachBack(win);
    const h = sm.request({ key: 'nav', layer: 'page', back: () => true });
    expect(win.depth()).toBe(1);
    // The board moved to another page while it was open (boot-navigation's replaceState).
    win.history.replaceState(win.history.state, '', 'http://x/d?page=music');
    h.end();
    await tick();
    expect(win.depth()).toBe(0);
    expect(win.location.href).toBe('http://x/d?page=music');
  });

  it('nothing that answers Back, nothing pushed', () => {
    const sm = createSurfaceManager(quiet);
    const win = fakeWin();
    sm.attachBack(win);
    sm.request({ key: 'alarm', layer: 'alarm', urgent: true });
    expect(win.depth()).toBe(0);
  });
});

describe('surface manager — a layer that appeared under a finger', () => {
  it('a click whose finger came down before the layer appeared does not land on it', () => {
    let perf = 900;
    const sm = createSurfaceManager({ ...quiet, perfNow: () => perf });
    const detach = sm.attach(document, { trusted: () => true });
    document.body.innerHTML = '<div class="hd-win__overlay"><button class="scrim">x</button><button class="hd-win__close">close</button></div>';
    const hits = [];
    for (const b of document.querySelectorAll('button')) b.addEventListener('click', () => hits.push(b.className));
    // The second tap of a double tap comes down at 900 on the board...
    const down = new Event('pointerdown', { bubbles: true });
    Object.defineProperty(down, 'timeStamp', { value: 900 });
    document.body.dispatchEvent(down);
    // ...the first tap's click opens the menu at 1000 (no slide on the low tier: a guard only)...
    perf = 1000;
    sm.guard(250);
    // ...and the second click is handled at 1300, on the menu's backdrop.
    perf = 1300;
    document.querySelector('.scrim').click();
    expect(hits).toEqual([]);
    // Close still passes.
    document.querySelector('.hd-win__close').click();
    expect(hits).toEqual(['hd-win__close']);
    detach();
    document.body.innerHTML = '';
  });
});

describe('surface manager — the second tap of a double tap on Close', () => {
  it('does not close what the first tap opened; a Close elsewhere or later still does', () => {
    let perf = 1000;
    const sm = createSurfaceManager({ ...quiet, perfNow: () => perf });
    const detach = sm.attach(document, { trusted: () => true });
    document.body.innerHTML = '<button class="hd-win__more">more</button>'
      + '<div class="hd-win__overlay"><button class="hd-win__close">close</button><button class="hd-win__back">back</button></div>';
    const hits = [];
    for (const b of document.querySelectorAll('button')) b.addEventListener('click', () => hits.push(b.className));
    const tap = (selector, x, y) => {
      const down = new Event('pointerdown', { bubbles: true });
      Object.defineProperty(down, 'timeStamp', { value: perf });
      document.body.dispatchEvent(down);
      document.querySelector(selector).dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, clientX: x, clientY: y }));
    };
    // The menu button at (1205, 73) opens a page (a still guard on the desk)...
    tap('.hd-win__more', 1205, 73);
    sm.transition(250);
    // ...and the second tap, 130 ms later in the same place, lands on its Close.
    perf = 1130;
    tap('.hd-win__close', 1207, 70);
    expect(hits).toEqual(['hd-win__more']);
    // Back pressed elsewhere mid-transition still reverses it.
    perf = 1180;
    tap('.hd-win__back', 60, 40);
    expect(hits).toEqual(['hd-win__more', 'hd-win__back']);
    // And Close once the page has settled closes it.
    perf = 1800;
    tap('.hd-win__close', 1207, 70);
    expect(hits).toEqual(['hd-win__more', 'hd-win__back', 'hd-win__close']);
    detach();
    document.body.innerHTML = '';
  });
});
