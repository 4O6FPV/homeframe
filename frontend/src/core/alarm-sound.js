/**
 * An alarm's sound: the alarm's file from the house's sound library, looped
 * and rising, with Web Audio patterns underneath for when the file cannot be
 * had (core/chime.js's reasoning: a screen that lost the server must still be
 * able to wake somebody).
 *
 * The file is `/api/alarms/sounds/<id>/file` (backend alarms/sounds.py): an
 * OGG for the shipped sounds, whatever the household uploaded otherwise. It is
 * fetched (or taken from what `prefetch` already holds), decoded and looped
 * seamlessly. If it is not playing within LOAD_TIMEOUT_MS — the server down,
 * a codec this browser lacks — the synthesized pattern of the same name rings
 * instead (`gentle` for any id without one), so an alarm is never silent.
 *
 * Two patterns, as the contract first named them. `gentle` is a soft rising
 * chime (four sine notes up an arpeggio, every four seconds); `classic` is the
 * bedside-clock beep-beep-beep-beep, once a second.
 *
 * Either way it starts quiet (START_LEVEL) and rises to the alarm's volume
 * over its rise time, on an exponential curve: loudness is heard roughly
 * logarithmically, so equal steps in decibels sound like a steady rise where a
 * straight line sounds loud almost at once and then barely changes. It goes on
 * until it is stopped: there is no natural end to an alarm nobody has answered
 * (the server times a ring out after half an hour and the state change stops
 * it here).
 *
 * The pattern's notes are scheduled a little ahead on the audio clock by a
 * short timer, not all at once: a looping sound has no end to schedule up to,
 * and a timer that wakes late (a busy page) still leaves the next notes queued.
 */

import { withBase } from '../core/base.js';

/** The rise when an alarm does not say its own (`rise_seconds`). */
export const RAMP_SECONDS = 60;
/** The share of full volume the rise starts from: heard in a quiet bedroom, not loud. */
export const START_LEVEL = 0.06;
/** How long the file gets to arrive and decode before the pattern rings instead. */
export const LOAD_TIMEOUT_MS = 4000;
/** How many prefetched files are held (compressed, well under a megabyte or two each). */
const HELD_FILES = 4;
/** How far ahead of the audio clock notes are queued, and how often the queue is topped up. */
const LOOKAHEAD_S = 1.5;
const TICK_MS = 250;

/** Each pattern's cycle: when its notes start within it, their pitch, voice and length. */
export const PATTERNS = {
  gentle: {
    period: 4,
    type: 'sine',
    length: 1.4,
    peak: 0.5,
    // C5 E5 G5 C6: up, never down, so it reads as "time to get up" and not a doorbell.
    notes: [[0, 523.25], [0.45, 659.25], [0.9, 783.99], [1.35, 1046.5]],
  },
  classic: {
    period: 1,
    type: 'square',
    length: 0.09,
    peak: 0.22,
    notes: [[0, 1000], [0.16, 1000], [0.32, 1000], [0.48, 1000]],
  },
};

/** Where a sound's file is served (api/alarms.py); the same path for every screen. */
export function soundUrl(id) {
  return withBase(`/api/alarms/sounds/${encodeURIComponent(id)}/file`);
}

function defaultContext() {
  const Context = globalThis.AudioContext ?? globalThis.webkitAudioContext;
  return Context ? new Context() : null;
}

/** A sound's file as bytes. The server says a week's caching, so a refetch is usually the browser's cache. */
async function defaultFetchBytes(url) {
  const response = await fetch(url, { credentials: 'same-origin' });
  if (!response.ok) throw new Error(`sound ${response.status}`);
  return response.arrayBuffer();
}

/** The rise on a gain: quiet to `volume` over `rise` seconds from `at`; at once when `rise` is 0. */
export function scheduleRise(gain, at, volume, rise) {
  const start = Math.min(START_LEVEL, volume);
  if (!(rise > 0) || start >= volume) {
    gain.setValueAtTime(volume, at);
    return;
  }
  gain.setValueAtTime(start, at);
  gain.exponentialRampToValueAtTime(volume, at + rise);
}

/**
 * One sound player. `makeContext`, `fetchBytes` and the timer functions are
 * swappable for the tests; a page has one (runtime/alarm-ring.js).
 */
export function createAlarmSound({
  makeContext = defaultContext,
  fetchBytes = defaultFetchBytes,
  every = setInterval,
  cancel = clearInterval,
  wait = setTimeout,
  unwait = clearTimeout,
} = {}) {
  let audio = null;
  let playing = null;
  /* Sound id -> a promise of its file's bytes, the newest last. Kept
   * compressed: decoding happens at the ring, so holding one costs little. */
  const held = new Map();

  function context() {
    if (!audio) audio = makeContext();
    return audio;
  }

  /** The file's bytes: what `prefetch` holds, else fetched now. A failure is not kept. */
  function bytesOf(id) {
    if (held.has(id)) return held.get(id);
    const promise = Promise.resolve().then(() => fetchBytes(soundUrl(id)));
    held.set(id, promise);
    while (held.size > HELD_FILES) held.delete(held.keys().next().value);
    promise.catch(() => {
      if (held.get(id) === promise) held.delete(id);
    });
    return promise;
  }

  /**
   * Fetch a sound's file ahead of its ring (alarm-ring.js asks for the next
   * one), so a network blip at the ring does not matter. Never throws.
   */
  function prefetch(id) {
    if (!id) return;
    bytesOf(id).catch(() => {});
  }

  /** Decoded, both the promise and the old callback form (an older WebView has only that). */
  function decode(ctx, bytes) {
    return new Promise((resolve, reject) => {
      // decodeAudioData takes the buffer over, so it gets a copy: the held one stays for the next ring.
      const answer = ctx.decodeAudioData(bytes.slice(0), resolve, reject);
      answer?.then?.(resolve, reject);
    });
  }

  /** The decoded file, or null when it is not there within LOAD_TIMEOUT_MS. */
  function loadBuffer(ctx, id) {
    return new Promise((resolve) => {
      const timer = wait(() => resolve(null), LOAD_TIMEOUT_MS);
      bytesOf(id)
        .then((bytes) => decode(ctx, bytes))
        .then((buffer) => resolve(buffer ?? null), () => resolve(null))
        .finally(() => unwait(timer));
    });
  }

  function note(master, pattern, at, frequency) {
    const tone = audio.createOscillator();
    const gain = audio.createGain();
    tone.type = pattern.type;
    tone.frequency.value = frequency;
    gain.gain.setValueAtTime(0.0001, at);
    gain.gain.exponentialRampToValueAtTime(pattern.peak, at + 0.015);
    gain.gain.exponentialRampToValueAtTime(0.0001, at + pattern.length);
    tone.connect(gain).connect(master);
    tone.start(at);
    tone.stop(at + pattern.length + 0.05);
    return tone;
  }

  function topUp(run) {
    const until = audio.currentTime + LOOKAHEAD_S;
    while (run.nextAt < until) {
      for (const [offset, frequency] of run.pattern.notes) {
        run.tones.push(note(run.master, run.pattern, run.nextAt + offset, frequency));
      }
      run.nextAt += run.pattern.period;
    }
    // Notes long finished are let go, so an alarm left ringing does not grow a list for half an hour.
    if (run.tones.length > 64) run.tones.splice(0, run.tones.length - 32);
  }

  function playPattern(run, at) {
    run.pattern = PATTERNS[run.sound] ?? PATTERNS.gentle;
    run.nextAt = at;
    topUp(run);
    run.timer = every(() => {
      if (playing === run) topUp(run);
    }, TICK_MS);
  }

  function playBuffer(run, buffer, at) {
    const source = audio.createBufferSource();
    source.buffer = buffer;
    source.loop = true;
    source.connect(run.master);
    source.start(at);
    run.tones.push(source);
  }

  /**
   * Start `sound` (a library id), replacing whatever plays. `volume` (0–1) is
   * where the rise ends, `rise` how many seconds it takes (0: full at once);
   * `file: false` skips the library and plays the pattern. Resolves whether
   * the audio is actually running: a browser that has not been allowed to
   * play sound leaves the context suspended, and the page must not claim to be
   * ringing then (the tablet's native alarm rings instead, runtime/alarm-ring.js).
   */
  async function start(sound, { volume = 1, rise = RAMP_SECONDS, tag = 'alarm', file = true } = {}) {
    // A preview never cuts in over a ringing alarm.
    if (tag !== 'alarm' && playing?.tag === 'alarm') return false;
    stop();
    let ctx;
    try {
      ctx = context();
    } catch {
      ctx = null;
    }
    if (!ctx) return false;
    const run = { sound: sound || 'gentle', tag, master: null, tones: [], timer: null, source: 'loading' };
    playing = run;
    try {
      // Asked first, so the context is waking while the file arrives.
      const resumed = Promise.resolve(ctx.resume?.()).catch(() => {});
      const buffer = file ? await loadBuffer(ctx, run.sound) : null;
      await resumed;
      // Stopped (or replaced) while the file was on its way: nothing to start.
      if (playing !== run) return false;
      run.master = ctx.createGain();
      const t0 = ctx.currentTime + 0.05;
      scheduleRise(run.master.gain, t0, Math.max(0, Math.min(1, Number(volume) || 0)), Number(rise) || 0);
      run.master.connect(ctx.destination);
      if (buffer) {
        run.source = 'file';
        playBuffer(run, buffer, t0);
      } else {
        run.source = 'pattern';
        playPattern(run, t0);
      }
    } catch {
      // No sound is a silent alarm, which the native fallback and the view still cover.
      if (playing === run) stop();
      return false;
    }
    return ctx.state === undefined || ctx.state === 'running';
  }

  /**
   * Silence at once: the notes already queued are stopped too, not left to
   * finish. With a `tag`, only a sound started with that tag: a preview's
   * timer must not silence an alarm that began ringing over it.
   */
  function stop(tag = null) {
    const run = playing;
    if (!run || (tag && run.tag !== tag)) return;
    playing = null;
    if (run.timer !== null) cancel(run.timer);
    const now = audio?.currentTime ?? 0;
    try {
      run.master?.gain.cancelScheduledValues?.(now);
      run.master?.gain.setValueAtTime(0, now);
    } catch {
      // A closed context has nothing left to silence.
    }
    for (const tone of run.tones) {
      try {
        tone.stop(0);
      } catch {
        // Already stopped.
      }
    }
    try {
      run.master?.disconnect();
    } catch {
      // Already disconnected.
    }
  }

  return {
    start,
    stop,
    prefetch,
    /** The sound playing now (or loading), or null. */
    playing: () => playing?.sound ?? null,
    /** 'file', or 'pattern' standing in for it, or 'loading' while the file is on its way. */
    source: () => playing?.source ?? null,
  };
}

let shared = null;
/** The page's one alarm sound. */
export function alarmSound() {
  shared ??= createAlarmSound();
  return shared;
}
