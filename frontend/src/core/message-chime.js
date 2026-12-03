/**
 * A message's chime (backend messages/chime.py, docs/MESSAGES.md "A chime").
 *
 * The server decides when a message chimes on this screen, once per message
 * and screen (and once more for an urgent one nobody has seen), and says so
 * with a `message_chime` directive. A reconnect, a reload or a re-push of the
 * messages list never chimes again: those are not directives the server sends
 * twice, and an id heard here is not played a second time anyway.
 *
 * Two soft notes from Web Audio, no file to fetch. Soft on purpose: a bedside
 * tablet's media stream sits at 100%, so the page's own level (`level`, about
 * 0.15 of full scale) is the volume.
 *
 * A browser may hold sound back until somebody touches the page. A Pi and the
 * Homeframe tablet app are launched to allow it; any other page is unlocked by
 * its first touch or key (`unlockOnGesture`), and a chime asked for while it
 * is still locked is kept and played on that touch if it is still fresh.
 */

/** A chime asked for while locked is still worth playing this long after. */
const PENDING_MS = 60_000;
const DEFAULT_LEVEL = 0.15;
/** Chimes remembered, so the same directive delivered twice plays once. */
const REMEMBERED = 50;

/**
 * A chime player. `context` makes the AudioContext (swappable for tests),
 * `now` the clock.
 */
export function createMessageChime({ context = defaultContext, now = () => Date.now() } = {}) {
  let ctx = null;
  let pending = null;
  const heard = [];

  function audio() {
    if (ctx) return ctx;
    try {
      ctx = context();
    } catch {
      ctx = null;
    }
    return ctx;
  }

  function tones(level) {
    const a = audio();
    if (!a) return false;
    const peak = Math.max(0.01, Math.min(0.5, Number(level) || DEFAULT_LEVEL));
    const start = a.currentTime + 0.05;
    // A falling fifth: a doorbell's "ding-dong", gentler than the timer's three notes.
    [880, 587.33].forEach((frequency, index) => {
      const at = start + index * 0.32;
      const tone = a.createOscillator();
      const gain = a.createGain();
      tone.type = 'sine';
      tone.frequency.value = frequency;
      gain.gain.setValueAtTime(0.0001, at);
      gain.gain.exponentialRampToValueAtTime(peak, at + 0.02);
      gain.gain.exponentialRampToValueAtTime(0.0001, at + 0.9);
      tone.connect(gain).connect(a.destination);
      tone.start(at);
      tone.stop(at + 0.95);
    });
    return true;
  }

  /** Whether the page may sound now. */
  function unlocked() {
    const a = audio();
    return Boolean(a) && a.state !== 'suspended';
  }

  /**
   * Play for a `message_chime` directive. Returns 'played', 'pending' (the
   * page is locked: played on the next touch), or 'skipped'.
   */
  function play(directive) {
    const id = directive?.id;
    if (!id) return 'skipped';
    // An urgent message's second chime says `repeat`: one of each, never more.
    const key = `${id}:${directive.repeat ? 'repeat' : 'first'}`;
    if (heard.includes(key)) return 'skipped';
    heard.push(key);
    if (heard.length > REMEMBERED) heard.shift();
    const a = audio();
    if (!a) return 'skipped';
    try {
      a.resume?.();
    } catch {
      // A context that will not resume stays locked: kept for the next touch.
    }
    if (!unlocked()) {
      pending = { level: directive.level, at: now() };
      return 'pending';
    }
    try {
      return tones(directive.level) ? 'played' : 'skipped';
    } catch {
      return 'skipped';
    }
  }

  /** A touch or a key: the browser lets the page sound now. Plays a fresh pending chime. */
  async function unlock() {
    const a = audio();
    if (!a) return false;
    try {
      await a.resume?.();
    } catch {
      return false;
    }
    if (pending && now() - pending.at <= PENDING_MS && unlocked()) {
      const { level } = pending;
      pending = null;
      try {
        tones(level);
      } catch {
        // No sound is a quiet message: the card still shows.
      }
    } else if (pending && now() - pending.at > PENDING_MS) {
      pending = null;
    }
    return unlocked();
  }

  /** Unlock on the page's first touches or keys. Returns a function that stops listening. */
  function unlockOnGesture(target = globalThis.window) {
    if (!target?.addEventListener) return () => {};
    const handler = () => {
      void unlock().then((ok) => {
        if (ok && !pending) stop();
      });
    };
    const events = ['pointerdown', 'keydown', 'touchstart'];
    const stop = () => events.forEach((name) => target.removeEventListener(name, handler, true));
    events.forEach((name) => target.addEventListener(name, handler, true));
    return stop;
  }

  return { play, unlock, unlockOnGesture, get pending() { return pending; } };
}

function defaultContext() {
  const Context = globalThis.window?.AudioContext ?? globalThis.window?.webkitAudioContext;
  if (!Context) return null;
  return new Context();
}
