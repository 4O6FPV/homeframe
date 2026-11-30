/**
 * What is in front — the one arbiter (docs/UI-QUALITY.md §6, "One arbiter for
 * what is in front").
 *
 * Before this, every feature that put something on the glass decided for
 * itself: a camera popup or a critical alert closed whatever sheet was open
 * (a half-typed music search, a room three levels deep) and never gave it
 * back; music mode opened as a full-screen detail above the window, so a
 * doorbell popup landed *under* it where nobody could see it; the server's
 * rest landed between a finger's down and up; two taps 80 ms apart started two
 * transitions on one layer. Each was patched where it showed. The cause was
 * that nothing owned the question "who is in front, and may that change now?"
 *
 * This module owns it. Everything that wants the front asks here with a
 * priority and a policy; the manager keeps an ordered list and tells each
 * entry when it is shown, covered (suspended, kept), uncovered (resumed) or
 * ended — and it changes the front only between gestures and transitions:
 *
 *   - **priority** (`LAYER`): a higher entry is in front of a lower one,
 *     whatever arrived first. A user's page < a detail screen < a camera popup
 *     < an alert < a critical alert or a cook timer < an alarm.
 *   - **policy**, among equals and for what cannot be shown yet:
 *       `preempt`  newest of its priority in front (a user's own action);
 *       `queue`    first come, first shown; waits behind its equals;
 *       `drop`     shown now or never (a passing hint that would be stale);
 *       `defer`    waits until `spec.ready()` says so (idle, no surface open),
 *                  then behaves as `preempt` — reloads, reassigns.
 *     `maxWaitMs` drops a waiting entry that waited too long.
 *   - **exclusive**: one live entry per layer; a new one ends the others
 *     (`onEnd('replaced')`). A request with an existing **key** replaces that
 *     entry in place (`swap`: no exit/enter pair for a card replaced by a card).
 *   - **covered** entries are *suspended*, not ended: `suspend(by)` hides or
 *     inerts them, `resume()` brings them back as they were. A popup over a
 *     half-typed search hands the search back when it ends. `suspend` may
 *     return `'end'` for something that has no meaning covered.
 *   - **gesture**: while a pointer is down nothing changes the front (a node
 *     pulled out mid-tap is a tap lost), except an `urgent` entry (alarms).
 *     A finger that never lifts is let go after `gestureSafetyMs`.
 *   - **transitions**: one at a time. `transition(ms)` marks one running;
 *     front changes requested during it wait for its end, and taps during it
 *     are swallowed (`attach`) except Back and Close, which retarget it.
 *
 * Pure: no DOM unless `attach(doc)` is called, clock and timers injectable,
 * so the policies are unit-tested (surface-manager.test.js).
 *
 * The layers' invariant (core/layer.js) is checked here, as each transition
 * window ends: by then every registered layer's DOM must match its model.
 * `check` is injected: the panel's one manager runs assertLayers there in
 * strict builds (the tests, the crawl harness), where a violation throws; a
 * panel checks at idle every minute and reports in its heartbeat.
 */

import { assertLayers, strictLayers } from './layer.js';

/** Priorities: higher is in front. Gaps leave room between. */
export const LAYER = Object.freeze({
  sheet: 10,
  page: 20,
  detail: 25,
  notice: 30,
  popup: 40,
  alert: 50,
  critical: 60,
  alarm: 90,
});

/** The layers a person is working in (busy() reports them; rest ends them). */
const USER_MAX = LAYER.detail;

const POLICIES = new Set(['preempt', 'queue', 'drop', 'defer']);

/** Controls that may act during a transition: they reverse or end it. */
/** A tap longer than this from finger-down to the new layer is not one tap spanning it. */
const MID_TAP_MS = 1000;
/** A second tap this soon after the last one, this close to it, is the same tap again (RESP-6). */
const REPEAT_TAP_MS = 400;
const REPEAT_TAP_PX = 40;

export const TRANSITION_PASS = '.hd-win__back, .hd-win__close, [data-nav-back], [data-nav-close], .hd-detail__back, .hd-detail__close';

/* The arbiter's clock never runs backwards. On the raw wall clock a backwards
 * NTP step (minutes, on a Pi that booted without the network) kept `now() <
 * transitionUntil` true for that long: the front froze mid-"transition" and
 * every tap was swallowed until the clock caught up again.
 *
 * Built on performance.now() — monotonic by definition — and anchored to
 * Date.now() only so the fake timers the tests (and the crawl's clock control)
 * use still drive it: the wall clock's forward steps count, its backward ones
 * are absorbed, so a step back can never stretch a transition or a hold. */
let monoLastWall = -Infinity;
let monoOffset = 0;
const monotonicNow = () => {
  const wall = Date.now();
  if (wall < monoLastWall) monoOffset += monoLastWall - wall;
  monoLastWall = wall;
  return wall + monoOffset;
};
const inputNow = () => (globalThis.performance?.now ? globalThis.performance.now() : Date.now());

export function createSurfaceManager({
  now = monotonicNow,
  setTimer = (fn, ms) => setTimeout(fn, ms),
  clearTimer = (id) => clearTimeout(id),
  frame = (fn) => (typeof requestAnimationFrame === 'function' ? requestAnimationFrame(fn) : setTimeout(fn, 16)),
  gestureSafetyMs = 1500,
  pollMs = 1000,
  log = console,
  // The clock input events are stamped on (Event.timeStamp).
  perfNow = inputNow,
  // The layers' invariant, once a transition window has ended (core/layer.js).
  check = null,
} = {}) {
  /** @type {Array<object>} live entries (waiting, front, suspended) */
  let entries = [];
  let seq = 0;
  let pointerDown = false;
  let pointerSince = 0;
  let safetyTimer = null;
  let transitionUntil = 0;
  /* Transitions on the input clock: a tap is judged by when the finger came
   * down, not when a busy main thread got round to it. Under load (a Pi
   * opening a heavy sheet) the second tap of a double tap is dispatched after
   * the slide, but it was made during it. */
  let windows = [];
  let lastDownStamp = -Infinity;
  let transitionTimer = null;
  let flushQueued = false;
  let pollTimer = null;
  let reconciling = false;
  let again = false;
  const listeners = new Set();
  const gestureWaits = [];

  const call = (entry, name, ...args) => {
    const fn = entry.spec[name];
    if (typeof fn !== 'function') return undefined;
    try {
      return fn(...args);
    } catch (error) {
      log.error?.(`homeframe: surface "${entry.key}" ${name} threw`, error);
      return undefined;
    }
  };

  const transitioning = () => now() < transitionUntil;
  const gestureHeld = () => pointerDown && now() - pointerSince < gestureSafetyMs;

  /** Order: priority, then among equals preempt newest-first ahead of queue oldest-first. */
  function rank(a, b) {
    if (a.priority !== b.priority) return b.priority - a.priority;
    const ap = a.policy === 'queue' ? 0 : 1;
    const bp = b.policy === 'queue' ? 0 : 1;
    if (ap !== bp) return bp - ap;
    return ap ? b.seq - a.seq : a.seq - b.seq;
  }

  const eligible = (entry) => entry.policy !== 'defer' || entry.status !== 'waiting' || entry.ready();

  function notify() {
    for (const fn of [...listeners]) {
      try {
        fn(snapshot());
      } catch (error) {
        log.error?.('homeframe: surface listener threw', error);
      }
    }
  }

  function finish(entry, reason, { tell = true } = {}) {
    if (entry.status === 'ended' || entry.status === 'dropped') return;
    const wasFront = entry.status === 'front';
    entry.status = reason === 'dropped' ? 'dropped' : 'ended';
    if (entry.waitTimer !== null) clearTimer(entry.waitTimer);
    entries = entries.filter((e) => e !== entry);
    if (tell) call(entry, 'onEnd', reason, { wasFront });
  }

  /** Is anything stopping the front changing now? Urgent entries pass a held finger. */
  function blocked(top) {
    if (transitioning()) return 'transition';
    if (gestureHeld() && !(top?.urgent)) return 'gesture';
    return null;
  }

  function schedulePoll() {
    if (pollTimer !== null) return;
    if (!entries.some((e) => e.status === 'waiting' && e.policy === 'defer')) return;
    pollTimer = setTimer(() => {
      pollTimer = null;
      reconcile();
    }, pollMs);
  }

  function reconcile() {
    if (reconciling) {
      again = true;
      return;
    }
    reconciling = true;
    try {
      do {
        again = false;
        step();
      } while (again);
    } finally {
      reconciling = false;
    }
    schedulePoll();
  }

  function step() {
    const live = entries.filter(eligible).sort(rank);
    const top = live[0] ?? null;
    const front = entries.find((e) => e.status === 'front') ?? null;
    if (top === front) return;
    const why = blocked(top);
    if (why) {
      // A gesture lifts or a transition ends: try again then (see flushSoon).
      if (why === 'transition') scheduleTransitionEnd();
      else armSafety();
      return;
    }
    if (front) {
      const covered = call(front, 'suspend', top);
      if (covered === 'end') finish(front, 'covered');
      else if (front.status === 'front') front.status = 'suspended';
    }
    if (!top) {
      notify();
      return;
    }
    const swap = Boolean(top.swapFrom);
    top.swapFrom = null;
    if (top.status === 'suspended') {
      top.status = 'front';
      call(top, 'resume');
    } else {
      top.status = 'front';
      if (top.waitTimer !== null) {
        clearTimer(top.waitTimer);
        top.waitTimer = null;
      }
      call(top, 'show', { swap });
    }
    // `drop` entries that are not the top now never will be.
    for (const e of [...entries]) {
      if (e !== top && e.policy === 'drop' && e.status === 'waiting') finish(e, 'dropped');
    }
    notify();
  }

  function scheduleTransitionEnd() {
    if (transitionTimer !== null) return;
    transitionTimer = setTimer(() => {
      transitionTimer = null;
      flushSoon();
    }, Math.max(0, transitionUntil - now()) + 1);
  }

  function flushSoon() {
    if (flushQueued) return;
    flushQueued = true;
    frame(() => {
      flushQueued = false;
      reconcile();
      const due = gestureWaits.splice(0).filter((w) => !w.cancelled);
      const later = [];
      for (const w of due) {
        if (!gestureHeld() && !transitioning()) w.fn();
        else later.push(w);
      }
      gestureWaits.push(...later);
      // Last: a strict check throws, and nothing above may be lost to it.
      if (check && !transitioning()) check();
    });
  }

  /**
   * Ask for the front.
   *
   * @param {object} spec
   * @param {string} spec.key        one live entry per key; a new request replaces it
   * @param {number} [spec.priority] or `layer` (a LAYER name)
   * @param {'preempt'|'queue'|'drop'|'defer'} [spec.policy]
   * @param {boolean} [spec.exclusive] one live entry on this priority
   * @param {boolean} [spec.urgent]  may change the front under a held finger
   * @param {number} [spec.maxWaitMs] dropped if not shown by then
   * @param {() => boolean} [spec.ready] `defer`: may it be shown now?
   * @param {boolean} [spec.endOnRest] ended when the panel rests (rest())
   * @param {(info: {swap: boolean}) => void} [spec.show]
   * @param {(by: object) => (void|'end')} [spec.suspend]
   * @param {() => void} [spec.resume]
   * @param {() => (boolean|void)} [spec.back] Back (Escape, a tablet's system Back) while in front: one level; false = not taken
   * @param {() => number} [spec.depth] how many Backs it takes to close it (1 without one)
   * @param {(reason: string) => void} [spec.onEnd] the manager ended it (not end())
   */
  function request(spec) {
    if (!spec?.key) throw new Error('surface request needs a key');
    const priority = Number.isFinite(spec.priority) ? spec.priority : LAYER[spec.layer] ?? LAYER.page;
    const policy = POLICIES.has(spec.policy) ? spec.policy : 'preempt';
    const entry = {
      key: spec.key,
      spec,
      priority,
      policy,
      urgent: Boolean(spec.urgent),
      seq: (seq += 1),
      status: 'waiting',
      since: now(),
      waitTimer: null,
      swapFrom: null,
      ready: () => {
        try {
          return spec.ready ? Boolean(spec.ready()) : true;
        } catch {
          return false;
        }
      },
    };
    const same = entries.find((e) => e.key === spec.key);
    if (same) {
      // In place: what showed it stops, the new one shows without an exit and an entrance.
      entry.swapFrom = same.status === 'front' ? same : null;
      finish(same, 'replaced');
    }
    if (spec.exclusive) {
      for (const other of entries.filter((e) => e.priority === priority)) finish(other, 'replaced');
    }
    entries.push(entry);
    if (Number.isFinite(spec.maxWaitMs)) {
      entry.waitTimer = setTimer(() => {
        entry.waitTimer = null;
        if (entry.status === 'waiting') {
          finish(entry, 'dropped');
          notify();
        }
      }, spec.maxWaitMs);
    }
    reconcile();
    if (policy === 'drop' && entry.status === 'waiting') {
      finish(entry, 'dropped');
      notify();
    }
    return handleFor(entry);
  }

  function handleFor(entry) {
    return {
      key: entry.key,
      get status() {
        return entry.status;
      },
      get front() {
        return entry.status === 'front';
      },
      /** The owner is done with it (closed, timed out): the next one comes forward. */
      end() {
        if (entry.status === 'ended' || entry.status === 'dropped') return;
        finish(entry, 'ended', { tell: false });
        reconcile();
        notify();
      },
      /** Something inside it changed that listeners care about (a level opened or closed: Back's depth). */
      update() {
        if (entry.status === 'ended' || entry.status === 'dropped') return;
        notify();
      },
      /** A new priority (a card whose lead became critical). */
      setPriority(priority) {
        if (entry.priority === priority) return;
        entry.priority = priority;
        reconcile();
      },
    };
  }

  function snapshot() {
    return entries
      .slice()
      .sort(rank)
      .map((e) => ({ key: e.key, priority: e.priority, policy: e.policy, status: e.status }));
  }

  /** Mark a transition running for `ms`; returns its early end. */
  function transition(ms) {
    const from = perfNow();
    windows = [...windows.filter((win) => win.until > from - 5000), { from, until: from + Math.max(0, ms) }];
    const until = now() + Math.max(0, ms);
    transitionUntil = Math.max(transitionUntil, until);
    scheduleTransitionEnd();
    return () => {
      if (transitionUntil <= until) transitionUntil = now();
      flushSoon();
    };
  }

  /**
   * A tap guard without a transition: where nothing slides (the low tier,
   * reduced motion) a fresh layer still swallows, for `ms`, a tap made for
   * what was there before it; the front is free to change meanwhile.
   */
  function guard(ms) {
    const from = perfNow();
    windows = [...windows.filter((win) => win.until > from - 5000), { from, until: from + Math.max(0, ms) }];
  }

  /** Run `fn` once no finger is down and no transition runs (a rest, a remount). */
  function afterGesture(fn) {
    if (!gestureHeld() && !transitioning()) {
      fn();
      return () => {};
    }
    const wait = { fn, cancelled: false };
    gestureWaits.push(wait);
    if (transitioning()) scheduleTransitionEnd();
    armSafety();
    return () => {
      wait.cancelled = true;
    };
  }

  /** A finger that never lifts (a palm off the edge, an eaten pointerup) is let go. */
  function armSafety() {
    if (!pointerDown || safetyTimer !== null) return;
    safetyTimer = setTimer(() => {
      safetyTimer = null;
      flushSoon();
    }, Math.max(0, gestureSafetyMs - (now() - pointerSince)) + 1);
  }

  function pointer(down) {
    if (down) {
      pointerDown = true;
      pointerSince = now();
      return;
    }
    if (!pointerDown) return;
    pointerDown = false;
    if (safetyTimer !== null) {
      clearTimer(safetyTimer);
      safetyTimer = null;
    }
    // A frame after the finger lifts: the gesture's click has been delivered.
    flushSoon();
  }

  /** Ends everything a person was working in that should not outlive a rest. */
  function rest() {
    let changed = false;
    for (const e of [...entries]) {
      if (e.priority <= USER_MAX && e.spec.endOnRest) {
        finish(e, 'rest');
        changed = true;
      }
    }
    if (changed) {
      reconcile();
      notify();
    }
  }

  /** Is a person in the middle of something (a page, a sheet, a detail screen; in front, covered or waiting)? */
  function busy() {
    return entries.some((e) => e.priority <= USER_MAX);
  }

  /** The front entry, if it answers Back. */
  const backable = () => {
    const front = entries.find((e) => e.status === 'front');
    return front && typeof front.spec.back === 'function' ? front : null;
  };

  /**
   * Back (a keyboard's Escape, a tablet's system Back): one level of whatever
   * is in front, by its own `spec.back()`. True when something took it. Not
   * during a running transition's first instant either: Back retargets a
   * slide like the Back button does (TRANSITION_PASS).
   */
  function back() {
    const front = backable();
    if (!front) return false;
    const took = call(front, 'back');
    return took !== false;
  }

  /** How many levels Back can take in front: the front entry's `spec.depth()` (1 without one), 0 when it has no Back. */
  const backDepth = () => {
    const front = backable();
    if (!front) return 0;
    const d = Number(call(front, 'depth') ?? 1);
    return Number.isFinite(d) && d > 0 ? Math.floor(d) : 1;
  };

  /**
   * Back from outside the page: Escape on a keyboard, and the platform's Back
   * (an Android tablet's WebView goes back in its history). Each level that
   * Back can take has one history entry above the page's own (same URL,
   * `hd-back: n`), pushed as the level opens; the system's Back pops one and
   * that is a Back here. Without them the tablet's Back did nothing with a
   * sheet open (2026-11-26, bedside tablet: menu open, Back pressed, nothing).
   *
   * One entry per level, pushed while the tap that opened it is still the
   * page's user activation, and never re-pushed from the popstate: Chromium
   * skips history entries a page added without a user gesture, so a
   * pop-then-push sentinel let the first Back through and swallowed the second
   * (bedside tablet, 2026-11-27: Rooms -> House, then nothing). A level closed
   * by its own button (or Escape) takes its entries off again, keeping the
   * page's URL.
   */
  function attachBack(win = globalThis.window) {
    if (!win?.addEventListener || !win.history) return () => {};
    const SENTINEL = 'hd-back';
    // One owner of Back per window: a manager replaced (a test's reset, a
    // remount) leaves its listeners, and two of them answered one popstate.
    const me = {};
    win.__homeframeBackOwner = me;
    const owner = () => win.__homeframeBackOwner === me;
    const have = () => {
      const n = Number(win.history.state?.[SENTINEL]);
      return Number.isFinite(n) && n > 0 ? n : 0;
    };
    // Traversals we asked for (history.go is asynchronous; several can be queued):
    // their popstates are ours to absorb, never a Back.
    let pending = 0;
    let dropHref = null;
    // How many of our entries we last left on top: a popstate that leaves
    // fewer is a Back; any other (another script's) is not ours.
    let mine = 0;
    const sync = () => {
      if (pending || !owner()) return;
      const want = backDepth();
      const now = have();
      try {
        if (want > now) {
          const base = { ...(win.history.state ?? {}) };
          for (let n = now + 1; n <= want; n += 1) win.history.pushState({ ...base, [SENTINEL]: n }, '', win.location.href);
          mine = want;
        } else if (want < now) {
          pending += 1;
          dropHref = win.location.href;
          win.history.go(want - now);
        } else {
          mine = now;
        }
      } catch {
        // A sandboxed frame without history: Escape still works.
        pending = 0;
      }
    };
    const onPop = () => {
      if (!owner()) return;
      if (pending) {
        pending -= 1;
        // The URL the entries carried (the page kept for a reload) stays the page's.
        try {
          if (dropHref && dropHref !== win.location.href) win.history.replaceState(win.history.state, '', dropHref);
        } catch { /* nothing to keep */ }
        dropHref = null;
        mine = have();
        sync();
        return;
      }
      // The platform's Back took one entry: one level here. What is left
      // already has its entries; nothing is pushed from here.
      const left = have();
      const ours = left < mine;
      mine = left;
      if (ours && backDepth() > left) back();
      // A Back that closed more than one level (or none) is squared up.
      if (backDepth() < have()) sync();
    };
    const onKey = (event) => {
      if (event.key !== 'Escape' || event.defaultPrevented || !owner()) return;
      if (back()) event.preventDefault();
    };
    win.addEventListener('popstate', onPop);
    win.addEventListener('keydown', onKey);
    listeners.add(sync);
    return () => {
      win.removeEventListener('popstate', onPop);
      win.removeEventListener('keydown', onKey);
      listeners.delete(sync);
    };
  }

  /**
   * Pointer tracking and the transition tap guard, on a document. Capture
   * phase, so a widget's own handler cannot see a swallowed tap.
   */
  function attach(doc = globalThis.document, { trusted = (event) => event.isTrusted } = {}) {
    if (!doc?.addEventListener) return () => {};
    const onDown = (event) => {
      lastDownStamp = Number.isFinite(event?.timeStamp) && event.timeStamp > 0 ? event.timeStamp : perfNow();
      pointer(true);
    };
    const madeDuringTransition = (event) => {
      const stamp = Math.max(lastDownStamp, 0) || (Number.isFinite(event.timeStamp) ? event.timeStamp : 0);
      if (!(stamp > 0)) return transitioning();
      // Pressed during a slide, or pressed on what was there before a new
      // layer appeared under the finger: the second tap of a double tap on the
      // desk Pi 3 came down on the board's menu button, and its click, handled
      // after the first had opened the menu, landed on the menu's backdrop and
      // closed it (uiqa w-adv, 2026-11-27; UI-STANDARDS RESP-8).
      const at = perfNow();
      return windows.some((win) => (stamp >= win.from && stamp <= win.until)
        || (stamp < win.from && at >= win.from && win.from - stamp < MID_TAP_MS));
    };
    const onUp = () => pointer(false);
    // The last tap let through: where and when (a double tap's second half is
    // judged against it).
    let lastTap = null;
    const sameTapAgain = (event) => {
      const x = event.clientX;
      const y = event.clientY;
      if (!lastTap || !Number.isFinite(x) || !Number.isFinite(y)) return false;
      return perfNow() - lastTap.at < REPEAT_TAP_MS
        && Math.abs(x - lastTap.x) <= REPEAT_TAP_PX && Math.abs(y - lastTap.y) <= REPEAT_TAP_PX;
    };
    const swallow = (event) => {
      event.preventDefault();
      event.stopPropagation();
    };
    const guard = (event) => {
      // A finger's tap, not a script's click (a test, a keyboard shortcut's own call).
      if (!trusted(event)) return;
      const during = madeDuringTransition(event);
      const target = event.target instanceof Element ? event.target : null;
      if (!during) {
        lastTap = { at: perfNow(), x: event.clientX, y: event.clientY };
        return;
      }
      if (target?.closest?.(TRANSITION_PASS)) {
        // Back and Close reverse a transition, except when they are the second
        // tap of a double tap that opened it: on the desk the House page's
        // Close sits where the menu button was, and a double tap on the menu
        // button opened the menu and closed it again (uiqa w-adv-sel,
        // 2026-11-27; UI-STANDARDS RESP-6).
        if (sameTapAgain(event)) swallow(event);
        else lastTap = { at: perfNow(), x: event.clientX, y: event.clientY };
        return;
      }
      // Only taps meant for something on the glass that is moving: the
      // keyboard's keys and the board under nothing are not.
      if (!target?.closest?.('.hd-win__overlay, .hd-detail')) return;
      swallow(event);
    };
    doc.addEventListener('pointerdown', onDown, { capture: true, passive: true });
    doc.addEventListener('pointerup', onUp, { capture: true, passive: true });
    doc.addEventListener('pointercancel', onUp, { capture: true, passive: true });
    doc.addEventListener('click', guard, { capture: true });
    return () => {
      doc.removeEventListener('pointerdown', onDown, { capture: true });
      doc.removeEventListener('pointerup', onUp, { capture: true });
      doc.removeEventListener('pointercancel', onUp, { capture: true });
      doc.removeEventListener('click', guard, { capture: true });
    };
  }

  return {
    request,
    transition,
    guard,
    transitioning,
    afterGesture,
    pointer,
    rest,
    busy,
    back,
    attach,
    attachBack,
    snapshot,
    front: () => entries.find((e) => e.status === 'front')?.key ?? null,
    onChange(fn) {
      listeners.add(fn);
      return () => listeners.delete(fn);
    },
  };
}

/* The panel's one manager. Created on first use and attached to the document,
 * so the window face, the detail screens and the runtime all ask the same one. */
let shared = null;

export function getSurfaceManager() {
  if (!shared) {
    // Strict builds (the tests, the crawl harness) check at every window's
    // end; a panel checks at idle instead (core/layer.js watchLayers).
    shared = createSurfaceManager({ check: () => { if (strictLayers()) assertLayers(); } });
    shared.attach(globalThis.document);
    shared.attachBack(globalThis.window);
  }
  return shared;
}

/** Tests: a fresh manager for the next getSurfaceManager(). */
export function _resetSurfaceManager(next = null) {
  shared = next;
}
