/**
 * One thing on the glass, and how it gets on and off: the layer primitive.
 *
 * Every page, sheet and kept page the window puts on the glass used to run its
 * own little state machine out of classes and timers: a close added
 * `is-closing` and set a timer that took the overlay out 170 ms later "if it is
 * not in the stack any more". Kept pages share ONE overlay between the sheet
 * objects that wrap it, one per open, so open, close and open again inside
 * those 170 ms let the first close's timer take the second open's overlay off
 * the glass: its classes stripped mid-rise (a ~100 ms full-page flash, the
 * photo dimmed twice). An in-place swap's `is-swap` was never taken off, so the
 * settle replayed on a later display change; a page handed back under a popup
 * lost its `inert` (docs/UI-QUALITY.md, "Layers").
 *
 * A layer owns its node's whole lifecycle instead:
 *
 *   const layer = createLayer(node, { kind, enterClass, leaveClass, parkClass, maxMs, converge });
 *   layer.show() | layer.hide({ remove | park }) | layer.cover() | layer.uncover() | layer.swap()
 *     each → Promise<{ canceled }>
 *   layer.state: detached | parked | entering | shown | covered | leaving
 *
 *   - **One layer per node.** `createLayer` on a node that has one returns it:
 *     every sheet object around a kept overlay drives the same model.
 *   - **Generations.** Every op bumps `node._layerGen`; an op that a later op
 *     superseded never commits and resolves `{ cancelled: true }`. A close's
 *     end can no longer land on the open after it.
 *   - **Guaranteed completion.** The op's classes go on, then the node's own
 *     animations (`getAnimations({ subtree: true })`, finite and running) are
 *     awaited, raced with a timer of the longest one's remaining time + 100 ms
 *     (capped by `maxMs`). Never transitionend, never rAF alone; nothing
 *     running commits at once. Without the Web Animations API (tests) the
 *     timer is `maxMs`, the nominal duration.
 *   - **Idempotent.** Hiding while hiding returns the same promise; showing
 *     while leaving turns it round (the CSS transitions reverse from where
 *     they are).
 *   - **Still** (`still()`: the low tier, reduced motion, rest) commits
 *     synchronously. The arbiter's tap guard is the caller's (window-nav.js).
 *   - **Explicit final states.** A commit strips every transient class, sets
 *     `inert` / parks / removes, lets go of focus inside (and the on-screen
 *     keyboard when its field is inside), clears pressed states, and, when
 *     something left the glass, asks for the frames that put its leaving
 *     on the glass (core/glass.js: a Pi 5 wall shows a frame only once two
 *     more follow it, so a layer's last frames stayed on).
 *   - **An invariant.** Every live layer is registered; `checkLayers()` says
 *     where a node's DOM does not match its model. The surface manager runs it
 *     when a transition window ends: in tests and the crawl harness a
 *     violation throws; on a panel it is checked at idle every minute and
 *     reported in the heartbeat (runtime/boot-saver.js).
 */

import { refreshGlass } from './glass.js';
import { closeKeyboard, keyboardField } from './keyboard.js';

/** Classes only an op in flight may leave on a node; every commit strips them. */
export const TRANSIENTS = Object.freeze(['is-closing', 'is-leaving', 'is-entering', 'is-off', 'is-swap']);
/** Past its own longest animation an op waits this long before it commits anyway. */
export const SLACK_MS = 100;
/** An op older than its maxMs by this much is stuck (the invariant). */
const STUCK_MS = 1500;
const DEFAULT_MAX_MS = 600;

const registry = new Set();
let violationsSeen = 0;
let lastViolation = null;

// The clock the ops' timers run on (and the tests' fake timers drive): an
// op's age against it, so "stuck" is never a clock mismatch.
const now = () => Date.now();

function nextFrame(fn) {
  const raf = globalThis.requestAnimationFrame;
  if (typeof raf === 'function') raf(() => fn());
  else setTimeout(fn, 16);
}

/** The next frame, or a timer where frames do not come (a hidden page, a test's clock): once. */
function frameOrTimer(fn, ms = 50) {
  let done = false;
  const once = () => {
    if (done) return;
    done = true;
    clearTimeout(timer);
    fn();
  };
  const timer = setTimeout(once, ms);
  nextFrame(once);
}

/** After the next frame has been produced: two animation frames. */
function afterFrame(fn) {
  nextFrame(() => nextFrame(fn));
}

/**
 * Once the next frame has been drawn (or a timer where frames do not come): the
 * browser has styled and laid out what changed, so a look at the animations
 * then is free. Asked in the task that put a fresh node on the glass,
 * `getAnimations()` styled and laid out the whole page there and then: a third
 * to a half of the long task the crawl measured when a camera sheet first
 * opened on a phone (issue 114, CDP trace: Layout and UpdateLayoutTree under
 * runningAnimations).
 */
export function afterDrawn(fn) {
  frameOrTimer(() => setTimeout(fn, 0));
}

const list = (value) => (Array.isArray(value) ? value.filter(Boolean) : value ? [value] : []);

/** The finite animations running on a node and under it, or null without the API. */
function runningAnimations(node) {
  if (typeof node.getAnimations !== 'function') return null;
  let all;
  try {
    all = node.getAnimations({ subtree: true });
  } catch {
    return null;
  }
  const out = [];
  for (const a of all) {
    if (a.playState !== 'running' && a.playState !== 'pending') continue;
    const timing = a.effect?.getComputedTiming?.();
    const end = Number(timing?.endTime);
    if (!Number.isFinite(end)) continue; // a spinner: never "done"
    const at = Number(a.currentTime);
    out.push({ a, left: Math.max(0, end - (Number.isFinite(at) ? at : 0)) });
  }
  return out;
}

/** Whether this build checks its layers strictly: the tests and the crawl harness. */
export function strictLayers() {
  if (globalThis.__HF_LAYER_STRICT === true) return true;
  if (globalThis.__HF_LAYER_STRICT === false) return false;
  return Boolean(globalThis.process?.env?.VITEST);
}

/**
 * The layer of `node`, made if it has none. Options given again update it.
 * @param {Element} node
 * @param {object} [options]
 * @param {string} [options.kind]        what it is, for reports ('page', 'sheet')
 * @param {string|string[]} [options.enterClass]  on while it comes on
 * @param {string|string[]} [options.leaveClass]  on while it goes off
 * @param {string} [options.parkClass]   on while it waits parked ('is-parked')
 * @param {string} [options.coverClass]  on at once when something covers it ('is-under')
 * @param {string} [options.coveredClass] on once the cover has landed ('is-covered')
 * @param {string} [options.holdClass]   on while it is held under a popup ('is-suspended')
 * @param {string[]} [options.placeClasses] where it sat (the nav's `is-stacked`): off once it is off the glass
 * @param {boolean} [options.parkedAtStart] parked, it already rests where it comes in from (show needs no `from` frame)
 * @param {number} [options.maxMs]       the longest an op may take
 * @param {boolean} [options.converge]   a tail of frames after it left (core/glass.js)
 * @param {() => boolean} [options.still] commit at once (low tier, reduced motion, rest)
 * @param {Element} [options.host]       where show() puts a detached node
 * @param {string} [options.name]        what reports call it
 */
export function createLayer(node, options = {}) {
  if (node._layer) {
    Object.assign(node._layer.options, options);
    return node._layer;
  }
  const opts = {
    kind: 'layer',
    enterClass: null,
    leaveClass: null,
    parkClass: 'is-parked',
    coverClass: 'is-under',
    coveredClass: 'is-covered',
    holdClass: 'is-suspended',
    placeClasses: [],
    parkedAtStart: false,
    maxMs: DEFAULT_MAX_MS,
    converge: true,
    still: () => false,
    host: null,
    name: null,
    ...options,
  };
  node._layerGen ??= 0;

  let state = node.isConnected ? 'shown' : 'detached';
  let held = false;
  /** The op in flight: { op, key, gen, promise, resolve, timer, since, maxMs }. */
  let pending = null;
  /** When the current state was entered (the invariant's "stuck"). */
  let since = now();

  const bump = () => {
    node._layerGen = (node._layerGen ?? 0) + 1;
    return node._layerGen;
  };
  const isStill = () => {
    try {
      return Boolean(opts.still?.());
    } catch {
      return false;
    }
  };
  const setState = (next) => {
    state = next;
    since = now();
    if (next === 'detached') registry.delete(layer);
    else registry.add(layer);
  };

  /** Supersede what is in flight: it never commits. */
  function cancelPending() {
    const p = pending;
    if (!p) return;
    pending = null;
    clearTimeout(p.timer);
    clearTimeout(p.stuckTimer);
    p.resolve({ cancelled: true });
    settled(p);
  }

  /** Who waits on an op's end (another layer's cover), told in the same task. */
  function settled(p) {
    for (const fn of p.then.splice(0)) {
      try {
        fn();
      } catch (error) {
        console.error('homeframe: layer listener threw', error);
      }
    }
  }

  /**
   * One op: `apply()` now, then wait (animations, `until`, or nothing when
   * still / `instant`), then `commit()` if nothing superseded it.
   */
  function run(op, key, { apply, commit, instant = false, maxMs = opts.maxMs, until = null, deferStart = null }) {
    if (pending && pending.key === key && pending.gen === node._layerGen) return pending.promise;
    cancelPending();
    const gen = bump();
    const p = { op, key, gen, timer: null, since: now(), maxMs, then: [], stuck: false };
    p.promise = new Promise((resolve) => { p.resolve = resolve; });
    pending = p;
    /* Its completion timer, and the stuck timer always due after it: stuck is
     * judged on the clock the op's own timers run on, never on elapsed time.
     * Timers fire in the order they are due, so an event loop starved for
     * seconds (a loaded CI host) still runs the completion first and nothing
     * is judged stuck; only an op whose completion never comes (a frame that
     * never arrives with no timer behind it) is. Re-armed together whenever
     * the completion timer is (a show waiting for its first frame). */
    const arm = (ms, fn) => {
      clearTimeout(p.timer);
      clearTimeout(p.stuckTimer);
      p.timer = setTimeout(fn, ms);
      p.stuckTimer = setTimeout(() => { if (pending === p) p.stuck = true; }, ms + STUCK_MS);
    };
    apply();
    const done = () => {
      if (pending !== p) return;
      pending = null;
      clearTimeout(p.timer);
      clearTimeout(p.stuckTimer);
      if (node._layerGen !== gen) {
        p.resolve({ cancelled: true });
        settled(p);
        return;
      }
      commit();
      p.resolve({ cancelled: false });
      settled(p);
    };
    if (instant || isStill()) {
      done();
      return p.promise;
    }
    if (until) {
      arm(maxMs + SLACK_MS, done);
      // Another layer: told in the task its op ends; a promise: when it settles.
      if (typeof until.afterOp === 'function') until.afterOp(done);
      else Promise.resolve(until).then(done, done);
      return p.promise;
    }
    const watch = () => {
      if (pending !== p) return;
      const anims = runningAnimations(node);
      clearTimeout(p.timer);
      if (anims === null) {
        arm(maxMs, done);
        return;
      }
      if (!anims.length) {
        done();
        return;
      }
      const longest = Math.max(...anims.map((x) => x.left));
      arm(Math.min(longest, maxMs) + SLACK_MS, done);
      Promise.allSettled(anims.map((x) => x.a.finished)).then(done);
    };
    if (deferStart) {
      // A safety net for the frame it waits for, then the real watch.
      arm(maxMs + SLACK_MS, done);
      deferStart(() => {
        if (pending !== p) return;
        watch();
      });
    } else watch();
    return p.promise;
  }

  /** Off the glass and out of reach: what every way off has in common. */
  function letGo() {
    const doc = globalThis.document;
    const active = doc?.activeElement;
    if (active && active !== doc.body && node.contains(active)) active.blur?.();
    const field = keyboardField();
    if (field && node.contains(field)) closeKeyboard();
    for (const pressed of node.querySelectorAll?.('.is-pressed') ?? []) pressed.classList.remove('is-pressed');
  }

  function strip(...more) {
    node.classList.remove(...TRANSIENTS, ...list(opts.enterClass), ...list(opts.leaveClass), ...more);
  }

  function insert(host, before) {
    const into = host ?? opts.host;
    if (!into) return;
    if (node.isConnected && node.parentNode === into) return;
    const back = !node.isConnected;
    if (before && before.parentNode === into) into.insertBefore(node, before);
    else into.appendChild(node);
    if (back) restoreScroll();
  }

  /* A node out of the document loses every scroll offset under it: a kept
   * page detached while closed (past the parking cap, or on the low tier)
   * came back at the top of its list. Its offsets are read as it leaves and
   * put back as it returns, before the frame that draws it. */
  let scrolled = null;
  function saveScroll() {
    scrolled = null;
    const all = [node, ...(node.querySelectorAll?.('*') ?? [])];
    for (const e of all) {
      const top = e.scrollTop || 0;
      const left = e.scrollLeft || 0;
      if (top || left) (scrolled ??= []).push([e, top, left]);
    }
  }
  function restoreScroll() {
    const list = scrolled;
    scrolled = null;
    if (!list) return;
    for (const [e, top, left] of list) {
      if (!node.contains(e)) continue;
      if (top) e.scrollTop = top;
      if (left) e.scrollLeft = left;
    }
  }

  const reachable = () => {
    if (held) node.setAttribute('inert', '');
    else node.removeAttribute('inert');
  };

  const layer = {
    node,
    options: opts,
    get state() {
      return state;
    },
    get held() {
      return held;
    },
    /** The op in flight, if any ('show', 'hide', 'cover', 'swap'). */
    get pending() {
      return pending?.op ?? null;
    },
    get since() {
      return pending?.since ?? since;
    },
    /** In flight past its deadline (its own timers say so). */
    get stuck() {
      return Boolean(pending?.stuck);
    },
    get maxMs() {
      return pending?.maxMs ?? opts.maxMs;
    },

    /**
     * On the glass. `from`: a class it starts from for one frame (a parked
     * page put off-stage, then let go to slide in); `enterClass` overrides.
     */
    show({ host = null, before = null, from: startFrom = null, enterClass = opts.enterClass, maxMs = opts.maxMs, instant = false } = {}) {
      if (state === 'shown' && !pending) {
        insert(host, before);
        return Promise.resolve({ cancelled: false });
      }
      if (pending?.op === 'show') return pending.promise;
      const wasParked = state === 'parked' || node.classList.contains(opts.parkClass);
      // From parking with a start class: put there while still parked (its
      // transitions off: no motion, nothing drawn), let go a frame later. Both
      // in one frame, the sheet began transitioning toward off-stage and was
      // turned round a frame later: a kept page faded in and never slid.
      // Where parking itself rests the node at its start (`parkedAtStart`:
      // the window's parked sheets wait off-stage, transitions off), a show
      // from parking needs no start frame: unparking starts the motion in the
      // same style pass as the tap, a frame sooner.
      const from = wasParked && opts.parkedAtStart ? null : startFrom;
      const staged = wasParked && list(from).length > 0 && !isStill() && !instant;
      // A node new to the document: its first look at its animations waits for
      // the frame that draws it (afterDrawn), not in the tap's own task.
      const fresh = !node.isConnected && typeof node.getAnimations === 'function';
      let gen = 0;
      const promise = run('show', 'show', {
        maxMs,
        instant,
        apply: () => {
          gen = node._layerGen;
          setState('entering');
          // Turned round mid-leave: from where its transitions are.
          node.classList.remove(...TRANSIENTS, ...list(opts.leaveClass), opts.coverClass, opts.coveredClass);
          if (staged) {
            node.classList.add(...list(from));
          } else {
            node.classList.remove(opts.parkClass);
            node.classList.add(...list(enterClass), ...list(from));
          }
          insert(host, before);
          // Lifting `inert` restyles the whole page: from parking a frame
          // later, so the rise's first commit need not wait for it.
          if (wasParked && !isStill() && !instant) {
            node.setAttribute('inert', '');
            afterFrame(() => {
              if (node._layerGen === gen && !held && (state === 'entering' || state === 'shown')) node.removeAttribute('inert');
            });
          } else reachable();
        },
        deferStart: list(from).length ? (go) => frameOrTimer(() => {
          if (node._layerGen === gen) {
            node.classList.remove(...list(from), opts.parkClass);
            if (staged) node.classList.add(...list(enterClass));
          }
          go();
        }) : fresh ? afterDrawn : null,
        commit: () => {
          strip(opts.parkClass);
          setState('shown');
          reachable();
        },
      });
      return promise;
    },

    /** In place of another, settling in (`is-swap`): taken off once it has settled. */
    swap({ host = null, before = null, maxMs = opts.maxMs, instant = false } = {}) {
      return run('swap', 'swap', {
        maxMs,
        instant,
        apply: () => {
          setState('entering');
          strip(opts.coverClass, opts.coveredClass, opts.parkClass);
          node.classList.add('is-swap');
          insert(host, before);
          reachable();
        },
        commit: () => {
          strip();
          setState('shown');
          reachable();
        },
      });
    },

    /**
     * Off the glass: `park` (kept, in the document, `parkClass`, inert) or
     * `remove` (out of the document: the default; `park` wins when both are
     * given). `onCommit` runs inside the commit, only if nothing superseded it.
     */
    hide({ park = false, leaveClass = opts.leaveClass, maxMs = opts.maxMs, instant = false, converge = opts.converge, onCommit = null } = {}) {
      const mode = park ? 'park' : 'remove';
      const target = park ? 'parked' : 'detached';
      if (!pending && state === target && (park ? node.classList.contains(opts.parkClass) : !node.isConnected)) {
        return Promise.resolve({ cancelled: false });
      }
      if (pending?.op === 'hide' && pending.key === `hide:${mode}`) return pending.promise;
      const visible = state !== 'parked' && state !== 'detached';
      return run('hide', `hide:${mode}`, {
        maxMs,
        instant,
        apply: () => {
          setState(node.isConnected ? 'leaving' : state);
          node.classList.add(...list(leaveClass));
          node.setAttribute('inert', '');
          letGo();
        },
        commit: () => {
          // Parked as it will be shown next: a stale place (`is-stacked`) changed
          // its backdrop and fade at the next open and spoilt its primed tiles.
          strip(opts.coverClass, opts.coveredClass, opts.holdClass, ...list(opts.placeClasses));
          held = false;
          node.setAttribute('inert', '');
          letGo();
          if (park) {
            node.classList.add(opts.parkClass);
            setState('parked');
          } else {
            node.remove();
            setState('detached');
          }
          if (converge && visible) refreshGlass();
          onCommit?.();
        },
      });
    },

    /** Parked now (a page built ahead, a kept sheet put away): `host` it is put in. */
    park({ host = null } = {}) {
      if (!pending && state === 'parked' && node.classList.contains(opts.parkClass) && (!host || node.isConnected)) {
        return Promise.resolve({ cancelled: false });
      }
      node.classList.add(opts.parkClass);
      if (host && !node.isConnected) host.appendChild(node);
      return layer.hide({ park: true, instant: true });
    },

    /** Out of the document now, without a redraw (parked, nothing to see).
     *  Kept to come back: its scroll offsets go with it (restored on insert). */
    detach({ converge = false, keepScroll = true } = {}) {
      if (!pending && state === 'detached' && !node.isConnected) return Promise.resolve({ cancelled: false });
      // Reading every offset forces a style and layout pass of the whole
      // subtree (a hidden one's too): only for a node that is coming back.
      if (node.isConnected && keepScroll) saveScroll();
      return layer.hide({ remove: true, instant: true, converge });
    },

    /**
     * Something comes over it: out of reach at once (`coverClass`, inert), not
     * drawn (`coveredClass`) once `until` (the top's layer, or a promise) is done.
     * `onCover` runs in that commit, before it is hidden (its scroll is read).
     */
    cover({ until = null, maxMs = opts.maxMs, instant = false, onCover = null } = {}) {
      if (state === 'covered' && !pending) return Promise.resolve({ cancelled: false });
      if (pending?.op === 'cover') return pending.promise;
      return run('cover', 'cover', {
        maxMs,
        instant,
        until,
        apply: () => {
          setState('covered');
          strip(opts.parkClass);
          node.classList.add(opts.coverClass);
          node.setAttribute('inert', '');
          letGo();
        },
        commit: () => {
          onCover?.();
          node.classList.add(opts.coveredClass);
          if (opts.converge) refreshGlass();
        },
      });
    },

    /** Back on top, as it was left: drawn, reachable unless held, put back if it was detached. */
    uncover({ host = null, before = null } = {}) {
      return run('uncover', 'uncover', {
        instant: true,
        apply: () => {
          strip(opts.coverClass, opts.coveredClass, opts.parkClass);
          insert(host, before);
          setState('shown');
          reachable();
        },
        commit: () => {},
      });
    },

    /** Held under something in front (the arbiter suspended it): inert, focus let go. Not an op: no generation. */
    hold(on) {
      held = Boolean(on);
      node.classList.toggle(opts.holdClass, held);
      if (held) {
        node.setAttribute('inert', '');
        const active = globalThis.document?.activeElement;
        if (active && node.contains(active)) active.blur?.();
      } else if ((state === 'shown' || state === 'entering') && !(pending?.op === 'show' && node.classList.contains(opts.parkClass))) {
        node.removeAttribute('inert');
      }
    },

    /** `fn` once the op in flight ends (committed or superseded), in that task; now when none is. */
    afterOp(fn) {
      if (pending) pending.then.push(fn);
      else fn();
    },

    /** Where its DOM disagrees with its model (the invariant), as sentences. */
    check() {
      return violationsOf(layer);
    },
  };
  node._layer = layer;
  if (state !== 'detached') registry.add(layer);
  return layer;
}

/** The node's layer, if it has one. */
export const layerOf = (node) => node?._layer ?? null;

/** Its drawn opacity, or null where no stylesheet says (a test's document). */
function opacityOf(node) {
  try {
    const v = parseFloat(globalThis.getComputedStyle?.(node)?.opacity);
    return Number.isFinite(v) ? v : null;
  } catch {
    return null;
  }
}

function violationsOf(layer) {
  const { node, state, options: o } = layer;
  const cl = node.classList;
  const out = [];
  const name = o.name ?? (node.dataset?.title || node.querySelector?.('.hd-win__section-title')?.textContent?.trim() || o.kind);
  const say = (what) => out.push(`${name} (${o.kind}) ${state}: ${what}`);
  const inert = node.hasAttribute('inert');
  const transients = TRANSIENTS.filter((c) => cl.contains(c));
  if (state === 'entering' || state === 'leaving' || layer.pending) {
    if (layer.stuck) say(`stuck past its ${layer.maxMs + STUCK_MS} ms deadline`);
    return out;
  }
  if (transients.length) say(`left on ${transients.join(' ')}`);
  if (state === 'shown') {
    if (!node.isConnected) say('not in the document');
    if (inert && !layer.held) say('inert');
    if (cl.contains(o.parkClass)) say(`has ${o.parkClass}`);
    if (cl.contains(o.coverClass) || cl.contains(o.coveredClass)) say('marked covered');
  } else if (state === 'covered') {
    if (!inert) say('not inert');
    if (!cl.contains(o.coverClass)) say(`without ${o.coverClass}`);
    if (cl.contains(o.parkClass)) say(`has ${o.parkClass}`);
  } else if (state === 'parked') {
    if (!cl.contains(o.parkClass)) say(`without ${o.parkClass}`);
    const dirty = [o.coverClass, o.coveredClass, o.holdClass, ...list(o.placeClasses)].filter((c) => cl.contains(c));
    if (dirty.length) say(`parked with ${dirty.join(' ')}`);
    if (!inert) say('not inert');
    const opacity = node.isConnected ? opacityOf(node) : null;
    if (opacity !== null && opacity > 0.01) say(`drawn at opacity ${opacity}`);
  } else if (state === 'detached') {
    if (node.isConnected) say('still in the document');
  }
  return out;
}

/** Every registered layer's DOM against its model: the violations, as sentences. */
export function checkLayers() {
  const out = [];
  for (const layer of [...registry]) {
    // A detached layer, or one whose host went with it (a board torn down,
    // republished: the node still in its parent, the parent out of the
    // document), ends there. A node taken out on its own (no parent) while
    // its model says it is on the glass is a violation, reported below.
    const { node } = layer;
    if (!node.isConnected && (layer.state === 'detached' || (node.parentNode && !node.parentNode.isConnected))) {
      registry.delete(layer);
      continue;
    }
    out.push(...layer.check());
  }
  if (out.length) {
    violationsSeen += out.length;
    lastViolation = out[0];
  }
  return out;
}

/**
 * The check where the build says how: strict (tests, the crawl harness) it
 * records and throws; otherwise it records for the heartbeat.
 */
export function assertLayers() {
  const out = checkLayers();
  if (!out.length) return out;
  if (strictLayers()) {
    const seen = (globalThis.__hfLayerViolations ??= []);
    seen.push(...out);
    console.error('homeframe: layer invariant', out);
    throw new Error(`layer invariant: ${out.join('; ')}`);
  }
  return out;
}

let watchTimer = null;
/** A panel's own check, at idle every `everyMs` (the heartbeat reports it). */
export function watchLayers({ everyMs = 60_000 } = {}) {
  if (watchTimer) return () => {};
  const tick = () => {
    const idle = globalThis.requestIdleCallback;
    if (typeof idle === 'function') idle(() => checkLayers(), { timeout: 5000 });
    else checkLayers();
  };
  watchTimer = setInterval(tick, everyMs);
  watchTimer?.unref?.();
  return () => {
    clearInterval(watchTimer);
    watchTimer = null;
  };
}

/** For the heartbeat: how many violations since boot, and the last one. */
export function layerHealth() {
  return { violations: violationsSeen, last: lastViolation };
}

/** Whether any layer is on its way on, off, over or back (an op in flight). */
export function layersMoving() {
  for (const layer of registry) if (moving(layer)) return true;
  return false;
}

/** One frame at 60 Hz, and how many times `maxMs` whenLayersStill waits at most on a starved glass. */
const FRAME_MS = 1000 / 60;
const HARD_CAP = 4;
const perfNow = () => (globalThis.performance?.now ? globalThis.performance.now() : Date.now());

/** An op in flight on the glass: a node out of the document moves nothing anyone sees. */
const moving = (layer) => Boolean(layer.pending) && Boolean(layer.node.isConnected);

/**
 * `fn` once nothing on the glass moves: no layer op in flight and `busy()`
 * false (the arbiter's transition window); `within`: only layers under that
 * node (one window's, not another's). At once when nothing moves; at
 * the latest after `maxMs` (an op stuck is the invariant's business, not a
 * reason to hold the palette for ever). Returns a cancel.
 *
 * The cap is judged against the frames the glass actually drew: a starved
 * renderer (frames at under 20 Hz) draws late and lands its ops late, and
 * capped on the clock alone the palette switched under a slide still moving
 * on a loaded host (crawl night-midslide, THEME-MIDMOVE, issue 94). There it
 * waits on, up to `HARD_CAP` times `maxMs`. On a glass that keeps its frames
 * the cap is `maxMs`, as before.
 *
 * What it is for: a change of the whole glass's look (day to night) waits
 * for the slide or fade it would otherwise land in. Switched mid-slide, the
 * sheet changed color while it moved and its tiles' own transitions
 * restarted under it (crawl GLITCH THEME-MIDMOVE).
 */
export function whenLayersStill(fn, { maxMs = 2000, busy = () => false, within = null } = {}) {
  let done = false;
  let poll = null;
  let cap = null;
  let frame = null;
  let frames = 0;
  const finish = () => {
    if (done) return;
    done = true;
    stop();
    fn();
  };
  const stop = () => {
    clearTimeout(cap);
    clearTimeout(poll);
    if (frame !== null) globalThis.cancelAnimationFrame?.(frame);
    frame = null;
  };
  const check = () => {
    if (done) return;
    let busyLayer = null;
    for (const layer of registry) {
      if (moving(layer) && (!within || within.contains(layer.node))) {
        busyLayer = layer;
        break;
      }
    }
    let wait = false;
    try {
      wait = Boolean(busy());
    } catch {
      wait = false;
    }
    if (!busyLayer && !wait) {
      finish();
      return;
    }
    // Asked again a task after the op ends: the op that follows it (a cover
    // committing as the top lands) has started by then.
    if (busyLayer) busyLayer.afterOp(() => { poll = setTimeout(check, 0); });
    else poll = setTimeout(check, 50);
  };
  check();
  if (done) return () => {};
  // The cap, on the clock and on the glass's frames: when it comes, frames
  // drawn at under a third of 60 Hz say the renderer is starved (its ops land
  // late as well), and it is looked at again a quarter of `maxMs` later, up to
  // HARD_CAP times `maxMs`. No frames at all (a hidden page, a test's fake
  // clock) is no evidence: the clock decides.
  if (typeof globalThis.requestAnimationFrame === 'function') {
    const count = () => {
      frames += 1;
      frame = globalThis.requestAnimationFrame(count);
    };
    frame = globalThis.requestAnimationFrame(count);
  }
  const started = perfNow();
  const capped = () => {
    if (done) return;
    const elapsed = perfNow() - started;
    const hidden = globalThis.document?.visibilityState === 'hidden';
    const starved = !hidden && frames > 0 && frames < elapsed / FRAME_MS / 3;
    if (starved && elapsed < maxMs * HARD_CAP) {
      cap = setTimeout(capped, maxMs / 4);
      return;
    }
    finish();
  };
  cap = setTimeout(capped, maxMs);
  return () => {
    done = true;
    stop();
  };
}

/** The registered layers (tests, probes). */
export function layers() {
  return [...registry];
}

/* Read-only, for the probes on a real panel (DevTools): the check, now. */
if (typeof globalThis === 'object') {
  globalThis.__homeframeLayers = { check: () => checkLayers(), health: () => layerHealth(), count: () => registry.size };
}

/** For tests: forget every layer and count. */
export function _resetLayers() {
  registry.clear();
  violationsSeen = 0;
  lastViolation = null;
}
