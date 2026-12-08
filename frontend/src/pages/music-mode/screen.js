/**
 * Music mode — its own screen lifecycle: prepare, commit, cancel.
 *
 * Every other detail screen is built and shown in the tap's task
 * (detail/screen.js openDetail). Music mode is the heaviest screen on the
 * glass (the art, the backdrop, the transport, the rooms, up next), and built
 * in the tap it was the whole of what the open waited for: the view's DOM, then
 * its style and layout forced by the arbiter's blur, then its raster in the
 * first frame (kitchen Pi 5, CDP profiles and traces, 2026-11-28: ~50 ms of
 * main thread in the tap with a session, one ~50 ms frame in the entrance).
 *
 * A press says what is coming before the click does. So:
 *
 *   prepareMusicMode(ctx, options)  on press intent (./intent.js: a finger down
 *     on a way in, still, for PRESS_HOLD_MS): the screen is built in chunks
 *     between frames (scheduler.yield), put in the document at its final
 *     geometry and look, parked (core/layer.js: `is-parked`, inert, never
 *     reachable), drawn at a hair over nothing (music-mode.css) in the same
 *     composited layer it is shown in, its pictures decoded, so the GPU has
 *     rastered it before the finger lifts.
 *   commitMusicMode(ctx, options)   on the click (= openMusicMode): the prepared
 *     screen, when it is the one asked for, is shown from its parking through
 *     its layer: only the root's opacity and transform change (its entrance
 *     animation), a compositor change. What prepare had not finished yet is
 *     finished first, synchronously: a half-built screen is never shown. With
 *     nothing prepared (a key, the remote, voice, the server, a press too short
 *     to say anything) it is built and shown in the task as before.
 *   cancelMusicMode()               the press became something else (a drag, a
 *     scroll, a cancel, the finger left, no click came): out of the document
 *     at once, nothing left on the glass or in the layers. The built screen is
 *     kept, out of the document, for KEEP_MS (a quick re-press, or the tap
 *     after a scroll, skips its build), one at most.
 *
 * Nothing here is shared with the other screens: the stack itself (Back, the
 * arbiter, the board under it) is detail/screen.js's, reached through
 * `buildDetailFrame` and `presentDetail`.
 */

import { buildDetailFrame, closeDetail, presentDetail, raiseDetail } from '../../detail/screen.js';
import { createLayer, layerOf } from '../../core/layer.js';
import { applyOrigin, originFrom } from '../../core/motion.js';
import { busyUntil, lazyPart } from '../../core/lazy.js';

/**
 * The screen's own code (./view.js and what only it uses: the player, up next,
 * search, lyrics) is loaded on demand: most boards never open music mode, and
 * it is the heaviest screen on the glass (NFR-2, core/lazy.js). It is fetched
 * ahead in idle time after the first paint, so a press finds it in memory and
 * everything below runs exactly as it did; a prepare that beats it waits for
 * it before its first chunk, and an open that beats it opens once it is in.
 * The screen's styles come with it, not in the start-up sheet (issue 201).
 */
export const musicModeScreen = lazyPart('music mode', () => import('./view.js')
  // Its stylesheet with it (view.css): in before the first build.
  .then(async (module) => { await module.styles(); return module; }));

/** A screen built ahead and not shown is kept out of the document this long. */
export const KEEP_MS = 4000;
/** Pictures wait this long at most before the screen counts as ready anyway. */
const DECODE_CAP_MS = 800;
/** A focus wanted while the shown screen is still inert waits at most this many frames. */
const FOCUS_FRAMES = 30;

let open = null;
/** An open asked for before the screen's code was in: the latest one wins. */
let waiting = null;
/** The screen being built ahead, or built and waiting: at most one. */
let prepared = null;
/** One built ahead and canceled, kept out of the document for a quick re-press. */
let kept = null;

const lowTier = () => globalThis.document?.documentElement?.dataset?.tier === 'low';

/** One frame, or a timer where frames do not come (a hidden page, a test). */
function frame() {
  return new Promise((resolve) => {
    let done = false;
    const once = () => {
      if (done) return;
      done = true;
      clearTimeout(timer);
      resolve();
    };
    const timer = setTimeout(once, 50);
    const raf = globalThis.requestAnimationFrame;
    if (typeof raf === 'function') raf(once);
  });
}

/** Give the frame its turn between two chunks of building. */
function nextChunk() {
  const yieldTo = globalThis.scheduler?.yield;
  if (typeof yieldTo === 'function') return yieldTo.call(globalThis.scheduler);
  return new Promise((resolve) => setTimeout(resolve, 0));
}

/** Which screen a request asks for: the same api, rooms and start item. */
function requestKey(ctx, { preferRooms = [], startItem = null } = {}) {
  return JSON.stringify([(preferRooms ?? []).map((room) => String(room ?? '')), startItem?.uri ?? startItem?.name ?? startItem?.title ?? null]);
}

const sameRequest = (p, ctx, options) => p.api === ctx?.api && p.key === requestKey(ctx, options);

/* The steps of a build, in order. Prepare runs them a chunk at a time; a
 * commit runs what is left at once. */
function buildView(p) {
  p.view = musicModeScreen.loaded.createMusicModeView({
    api: p.ctx.api,
    notify: p.ctx.notify ?? (() => {}),
    preferRooms: p.options.preferRooms ?? [],
    startItem: p.options.startItem ?? null,
    onClose: () => p.screen?.close(),
  });
}

function buildFrame(p) {
  const frameParts = buildDetailFrame({ title: 'Music mode', body: p.view.root });
  const { root } = frameParts;
  root.classList.add('hd-detail--musicmode');
  /* A phone's music mode is an app's player: its own head (close, the rooms,
   * ⋯) replaces the screen's Back and corner close, which took a row and a
   * corner of 390 px for one way out. Escape and the system Back still close
   * it (detail/screen.js). */
  if (p.view.tier?.layout === 'phone') {
    root.classList.add('hd-detail--mmphone');
    for (const node of root.querySelectorAll(':scope > .hd-detail__header, :scope > .hd-detail__close')) node.hidden = true;
  }
  // Grown from what was pressed: read before the screen is in the document.
  applyOrigin(root, originFrom(p.options.origin));
  p.frame = frameParts;
}

function layerFor(root) {
  return createLayer(root, { kind: 'detail', name: 'Music mode', host: globalThis.document.body, maxMs: 400 });
}

function park(p) {
  layerFor(p.frame.root).park({ host: globalThis.document.body });
  p.parked = true;
}

/** Up next, filled to the pane it is laid out in (the layout is there now). */
function fit(p) {
  p.view.fit?.();
}

function stepsFor() {
  // The low tier composites in software: a screen drawn ahead at a hair over
  // nothing is a full-glass blend every frame there. Its build alone is kept.
  return lowTier() ? [buildView, buildFrame] : [buildView, buildFrame, park, fit];
}

function runStep(p) {
  const step = p.steps[p.at];
  p.at += 1;
  step(p);
}

/** Its pictures decoded and two frames drawn with it in them: rastered. */
async function settle(p) {
  const root = p.frame?.root;
  if (!root || !p.parked) return;
  const imgs = [...root.querySelectorAll('img')].filter((img) => img.getAttribute('src'));
  const decoded = Promise.allSettled(imgs.map((img) => (typeof img.decode === 'function' ? img.decode() : Promise.resolve())));
  await Promise.race([decoded, new Promise((resolve) => setTimeout(resolve, DECODE_CAP_MS))]);
  await frame();
  await frame();
}

async function drive(p) {
  // One drive per prepare: a build put away and prepared again starts a new
  // one, and the old one (still waiting for its next chunk) stops there.
  const run = {};
  p.run = run;
  const mine = () => prepared === p && p.run === run;
  if (!musicModeScreen.loaded) {
    await musicModeScreen.load();
    if (!mine()) return;
  }
  while (p.at < p.steps.length) {
    await nextChunk();
    if (!mine()) return;
    /* Built (DOM and JS) as soon as the press says a tap is coming; drawn
     * (style, layout, paint, raster: a heavy frame and the GPU's time) only
     * once the press has stayed down and still a while longer (`steady`):
     * a scroll that starts on the control leaves before that, and pays
     * for nothing on the glass. */
    if (p.steps[p.at] === park) {
      while (!p.steady()) {
        await frame();
        if (!mine()) return;
      }
    }
    runStep(p);
  }
  await settle(p);
  if (mine()) p.ready = true;
}

function discard(p) {
  if (!p) return;
  clearTimeout(p.keepTimer);
  if (kept === p) kept = null;
  if (prepared === p) prepared = null;
  const root = p.frame?.root;
  if (root) {
    const layer = layerOf(root);
    if (layer) layer.detach();
    else root.remove();
  }
  p.view?.destroy();
  p.view = null;
}

/** Out of the document at once; the build itself kept for KEEP_MS. */
function putAway(p) {
  if (prepared === p) prepared = null;
  const root = p.frame?.root;
  if (root?.isConnected) {
    const layer = layerOf(root);
    // Drawn at opacity .001, nothing on the glass to converge.
    if (layer) layer.detach();
    else root.remove();
  }
  p.parked = false;
  p.ready = false;
  if (!p.view) return;
  if (kept && kept !== p) discard(kept);
  kept = p;
  // Built and kept: a re-press starts from its parking.
  p.steps = stepsFor();
  p.at = Math.min(p.steps.length, p.frame ? 2 : p.view ? 1 : 0);
  clearTimeout(p.keepTimer);
  p.keepTimer = setTimeout(() => discard(p), KEEP_MS);
}

function record(ctx, options) {
  return { ctx, options, api: ctx?.api, key: requestKey(ctx, options), steps: stepsFor(), at: 0,
    view: null, frame: null, parked: false, ready: false, screen: null, keepTimer: 0, run: null, steady: () => true };
}

/** The one built ahead for this request, if any (taken from the keep). */
function claim(ctx, options) {
  if (kept && sameRequest(kept, ctx, options)) {
    const p = kept;
    kept = null;
    clearTimeout(p.keepTimer);
    p.ctx = ctx;
    p.options = { ...p.options, origin: options.origin ?? p.options.origin };
    // Grown from what is pressed now (it is out of the document: nothing is forced).
    if (p.frame && options.origin) applyOrigin(p.frame.root, originFrom(options.origin));
    return p;
  }
  if (kept) discard(kept);
  return null;
}

/**
 * Build music mode ahead for a tap that is probably coming. Nothing is shown
 * and nothing is reachable; a second call for the same screen is the same
 * build. Returns whether a build is under way (false: one is open already).
 *
 * @param {object} ctx needs `api`; `notify` is used when present
 * @param {object} [options] as openMusicMode's
 * @param {object} [intent]
 * @param {() => boolean} [intent.steady] whether the press is still down and
 *   still enough to draw the screen ahead now (./intent.js); the build waits
 *   for it before it puts anything on the glass
 */
export function prepareMusicMode(ctx, options = {}, { steady = () => true } = {}) {
  if (open || !ctx?.api || !globalThis.document?.body) return false;
  if (prepared) {
    if (sameRequest(prepared, ctx, options)) {
      prepared.steady = steady;
      return true;
    }
    putAway(prepared);
  }
  const p = claim(ctx, options) ?? record(ctx, options);
  p.steady = steady;
  prepared = p;
  drive(p).catch((error) => {
    console.error('homeframe: music mode prepare failed', error);
    if (prepared === p) discard(p);
  });
  return true;
}

/** The press became something else: the screen built ahead leaves the document now. */
export function cancelMusicMode() {
  if (prepared) putAway(prepared);
}

/** Whether a screen is built ahead and waiting (`ready`: rastered too). For tests and probes. */
export function musicModePrepared() {
  if (!prepared) return null;
  return { dom: Boolean(prepared.frame), built: prepared.at >= prepared.steps.length, parked: prepared.parked, ready: prepared.ready };
}

/** Focus `target` once the screen it is in is reachable (a show from parking lifts inert a frame later). */
function focusWhenReachable(root, target) {
  let frames = 0;
  const go = () => {
    if (!target?.isConnected || !root.isConnected) return;
    if (root.hasAttribute('inert') && frames < FOCUS_FRAMES) {
      frames += 1;
      const raf = globalThis.requestAnimationFrame;
      if (typeof raf === 'function') raf(go);
      else setTimeout(go, 16);
      return;
    }
    target.focus({ preventScroll: true });
  };
  go();
}

/**
 * Open music mode: the screen built ahead for this press, or built now.
 *
 * @param {object} ctx needs `api`; `notify` is used when present
 * @param {object} [options]
 * @param {string[]} [options.preferRooms] rooms to preselect on the start view (ids or names)
 * @param {object} [options.startItem] something to play when the session starts
 * @param {HTMLElement} [options.origin] what was pressed, for the screen to grow from
 * @param {(screen: object) => void} [options.onOpen] called with the screen once it is open
 *   (at once, or once its code is in: see openOnceLoaded)
 */
export function commitMusicMode(ctx, options = {}) {
  if (!open && !musicModeScreen.loaded) return openOnceLoaded(ctx, options);
  // One music mode screen at a time: a second open is the same screen, in
  // front: buried under a screen opened from it, it comes back (L7).
  if (open) {
    cancelMusicMode();
    raiseDetail(open.root);
    options.onOpen?.(open);
    return open;
  }
  let p = null;
  if (prepared && sameRequest(prepared, ctx, options)) {
    p = prepared;
  } else {
    if (prepared) putAway(prepared);
    p = claim(ctx, options) ?? record(ctx, options);
  }
  prepared = null;
  // Whatever prepare had not done yet, now: never a half-built screen. A
  // build not yet parked is shown the way every screen is (inserted, its
  // entrance on insertion), not parked and unparked in one task. Nothing is
  // measured in the tap: up next not yet fitted to its pane is filled by its
  // own slices after the entrance (queue.js).
  const steps = [buildView, buildFrame];
  p.steps = steps;
  while (p.at < steps.length) runStep(p);
  clearTimeout(p.keepTimer);
  if (kept === p) kept = null;

  const { view, frame: frameParts } = p;
  const { root } = frameParts;
  const fromParking = p.parked;
  const phone = view.tier?.layout === 'phone';
  const screen = presentDetail(frameParts, {
    onClose: () => {
      view.destroy();
      open = null;
    },
    show: () => {
      const layer = layerFor(root);
      // From its parking the layer shows it in place: its parking class off
      // (the entrance animation starts on the compositor), inert lifted a
      // frame later. Not parked: in now, its entrance on insertion.
      if (fromParking && layer.state === 'parked') layer.show();
      else layer.show({ instant: true });
    },
    focus: () => {
      const target = phone ? view.firstFocus ?? frameParts.back : frameParts.back;
      if (fromParking) focusWhenReachable(root, target);
      else target?.focus({ preventScroll: true });
    },
  });
  p.screen = screen;
  open = { root: screen.root, view, close: screen.close };
  options.onOpen?.(open);
  return open;
}

/**
 * An open that came before the screen's code (a tap in the first moments of a
 * boot, before the idle prefetch): what was pressed says it was heard
 * (`aria-busy`), and the screen opens as soon as its code is in, unless
 * something else was asked for meanwhile. Returns null: there is no screen
 * yet; `options.onOpen` gets it when there is.
 */
function openOnceLoaded(ctx, options) {
  const ask = { ctx, options };
  waiting = ask;
  const loading = musicModeScreen.load();
  busyUntil(options.origin, loading);
  loading.then(() => {
    if (waiting !== ask) return;
    waiting = null;
    commitMusicMode(ctx, options);
  }, (error) => {
    if (waiting === ask) waiting = null;
    console.error('homeframe: music mode could not be loaded', error);
  });
  return null;
}

export const openMusicMode = commitMusicMode;

export function isMusicModeOpen() {
  return Boolean(open?.root?.isConnected);
}

export function closeMusicMode() {
  waiting = null;
  if (open?.root?.isConnected) open.close?.() ?? closeDetail();
}

/** For tests: forget the open screen and anything built ahead. */
export function _resetMusicModeScreen() {
  if (prepared) discard(prepared);
  if (kept) discard(kept);
  prepared = null;
  kept = null;
  open = null;
  waiting = null;
}
