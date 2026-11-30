/**
 * A playing track's progress bar, moving with the music (docs/MUSIC-MODE.md, "Progress").
 *
 * One clock and one rule for every bar that shows a track's position — music
 * mode's, the speaker sheet's, the now-playing dock's:
 *
 *  - A **timeline** is an anchor: `position` seconds at `atMs` (this screen's
 *    clock, already corrected for the server's), moving at 1x while `playing`.
 *  - A new report **replaces** the timeline only when it says something the
 *    timeline does not: another track, play/pause, another duration, or a
 *    position more than `CORRECT_S` off where the timeline already is. Each
 *    push re-reads the position from the speakers, whole seconds stamped when
 *    heard; taken as is, every push nudged the bar back or forward by up to a
 *    second, and the glide restarted (2026-11-26, "it jumps around").
 *  - The bar is drawn by the compositor: one linear `transform: scaleX`
 *    animation from where the track is to its end (Web Animations), made again
 *    only when the timeline changes. No layout, no style write and no script
 *    per frame, which is what keeps a Pi smooth. Where the Web Animations API
 *    is missing, one shared requestAnimationFrame loop writes the transforms.
 *  - `smooth: false` (the low tier, reduced motion) steps once a second instead.
 *  - The time text changes on the timeline's own second boundaries, from the
 *    same clock as the bar, so the digits and the bar never disagree.
 */

/** A report this far (seconds) from the timeline's own position is a correction (a seek, a stall). */
export const CORRECT_S = 1.5;

const num = (value, fallback = 0) => {
  const n = Number(value);
  return Number.isFinite(n) ? n : fallback;
};

/** Where `timeline` is at `nowMs`, in seconds, clamped to the track. */
export function positionAt(timeline, nowMs = Date.now()) {
  if (!timeline) return 0;
  let position = num(timeline.position);
  if (timeline.playing) position += (nowMs - num(timeline.atMs, nowMs)) / 1000;
  const duration = num(timeline.duration);
  if (position < 0) position = 0;
  if (duration > 0 && position > duration) position = duration;
  return position;
}

/**
 * The timeline to keep: `current` unless `next` changes what is drawn. `force`
 * takes `next` whatever it says (a seek this screen asked for).
 */
export function acceptTimeline(current, next, { force = false } = {}) {
  if (!next) return null;
  if (!current || force) return next;
  if (current.key !== next.key || current.playing !== next.playing
    || num(current.duration) !== num(next.duration)) return next;
  if (!next.playing) return Math.abs(num(current.position) - num(next.position)) > 0.05 ? next : current;
  const at = num(next.atMs);
  return Math.abs(positionAt(next, at) - positionAt(current, at)) > CORRECT_S ? next : current;
}

/* --- the fallback loop: one requestAnimationFrame for every bar on the screen --- */

const looping = new Set();
let frame = 0;
const nextFrame = (fn) => (globalThis.requestAnimationFrame
  ? globalThis.requestAnimationFrame(fn)
  : setTimeout(fn, 16));
const cancelFrame = (id) => (globalThis.cancelAnimationFrame
  ? globalThis.cancelAnimationFrame(id)
  : clearTimeout(id));
/* One chain of frames at a time: a chain the page stopped serving (a hidden
 * tab, a swapped clock) is replaced, and the old one ends at its next frame. */
let chain = 0;
let lastRun = 0;
function schedule() {
  chain += 1;
  const mine = chain;
  frame = nextFrame(() => loop(mine));
}
function loop(mine) {
  if (mine !== chain) return;
  frame = 0;
  const now = Date.now();
  lastRun = now;
  for (const driver of looping) driver._frame(now);
  if (looping.size) schedule();
}
function joinLoop(driver) {
  looping.add(driver);
  if (!frame || Date.now() - lastRun > 500) {
    lastRun = Date.now();
    schedule();
  }
}
function leaveLoop(driver) {
  looping.delete(driver);
  if (!looping.size && frame) {
    cancelFrame(frame);
    frame = 0;
    chain += 1;
  }
}

/**
 * Drive a bar. `fill` is scaled on X from its left edge (its stylesheet sets
 * `transform-origin: left`); `knob`, if any, is translated by `ratio * 100`
 * `knobUnit` (the rail's container width, `cqw`). `onSecond(position)` is
 * called on every whole second the position crosses (and on every change).
 */
export function createProgressDriver({
  fill,
  knob = null,
  knobUnit = 'cqw',
  onSecond = null,
  smooth = true,
  now = () => Date.now(),
} = {}) {
  let timeline = null;
  let animations = [];
  let secondTimer = 0;
  let stepTimer = 0;
  let paused = false;
  let lastSecond = null;

  const ratioOf = (position) => {
    const duration = num(timeline?.duration);
    return duration > 0 ? Math.max(0, Math.min(1, position / duration)) : 0;
  };
  const write = (ratio) => {
    if (fill) fill.style.transform = `scaleX(${ratio.toFixed(5)})`;
    if (knob) knob.style.transform = `translateX(${(ratio * 100).toFixed(3)}${knobUnit})`;
  };
  const stopMotion = () => {
    for (const animation of animations) {
      try { animation.cancel(); } catch { /* already gone */ }
    }
    animations = [];
    leaveLoop(driver);
    clearTimeout(secondTimer);
    clearTimeout(stepTimer);
    secondTimer = stepTimer = 0;
  };
  const say = (position, always = false) => {
    const second = Math.floor(position);
    if (!always && second === lastSecond) return;
    lastSecond = second;
    onSecond?.(position);
  };
  /** The text, on the timeline's own second boundaries. */
  const scheduleSecond = () => {
    clearTimeout(secondTimer);
    secondTimer = 0;
    if (!timeline?.playing || paused) return;
    const position = positionAt(timeline, now());
    if (num(timeline.duration) > 0 && position >= timeline.duration) return;
    const wait = Math.max(16, (Math.floor(position) + 1 - position) * 1000 + 8);
    secondTimer = setTimeout(() => {
      say(positionAt(timeline, now()));
      if (!smooth) write(ratioOf(positionAt(timeline, now())));
      scheduleSecond();
    }, wait);
  };

  const start = () => {
    stopMotion();
    if (!timeline) return;
    const t = now();
    const position = positionAt(timeline, t);
    const ratio = ratioOf(position);
    write(ratio);
    say(position, true);
    const duration = num(timeline.duration);
    if (!timeline.playing || paused || duration <= 0 || position >= duration) return;
    scheduleSecond();
    if (!smooth) return;
    const left = (duration - position) * 1000;
    if (typeof fill?.animate === 'function') {
      const options = { duration: left, easing: 'linear', fill: 'forwards' };
      animations.push(fill.animate([{ transform: `scaleX(${ratio})` }, { transform: 'scaleX(1)' }], options));
      if (knob?.animate) {
        animations.push(knob.animate([
          { transform: `translateX(${ratio * 100}${knobUnit})` },
          { transform: `translateX(100${knobUnit})` },
        ], options));
      }
    } else {
      joinLoop(driver);
    }
  };

  const driver = {
    /** Offer a report; returns whether it was taken (it changes what is drawn). */
    set(next, { force = false } = {}) {
      const kept = acceptTimeline(timeline, next, { force });
      if (kept === timeline) return false;
      timeline = kept;
      start();
      return true;
    },
    /** Draw `position` still (a finger scrubbing): the motion stops until `resume`. */
    hold(position) {
      paused = true;
      stopMotion();
      write(ratioOf(position));
    },
    /** Stop moving (the panel rests); `resume` picks the clock up again. */
    pause() {
      paused = true;
      stopMotion();
    },
    resume() {
      paused = false;
      start();
    },
    /** Where the bar says the track is. */
    position(nowMs = now()) {
      return positionAt(timeline, nowMs);
    },
    get timeline() { return timeline; },
    destroy() {
      stopMotion();
      timeline = null;
    },
    _frame(nowMs) {
      if (!timeline) return;
      write(ratioOf(positionAt(timeline, nowMs)));
    },
  };
  return driver;
}

/** For tests that swap the clock and the frames: forget the running chain. */
export function _resetProgressLoop() {
  chain += 1;
  frame = 0;
  lastRun = 0;
}
