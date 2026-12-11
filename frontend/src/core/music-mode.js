/**
 * Music mode's session, as the server keeps it (docs/MUSIC-MODE.md).
 *
 * One session for the house, pushed to every screen as `{type: "music_mode",
 * state}` on the panel socket (runtime/boot-directives.js) and on connect.
 * A module-level cache like cook's and the alerts': every surface that shows
 * music mode — the full screen, the dock's chip, the face's button — reads the
 * same object, so two panels (or two surfaces of one panel) are identical.
 *
 * Taps are optimistic. A tap lays a *patch* over the server's state: the view
 * is `confirmed` with every pending patch applied, in order. A patch whose
 * request failed is dropped, and the view falls back to what the server said
 * — the rollback is free. A patch whose request succeeded is kept until the
 * server's next newer state arrives (or a short net expires), so the control
 * never snaps back to the old value in the gap between the reply and the push.
 *
 * The push only updates state. Nothing here navigates or opens anything: on a
 * panel, tablet or phone music mode is opt-in (only a TV is opened by the
 * server, through its own directive).
 */

import { withBase } from '../core/base.js';

/** A resolved patch outlives its reply by at most this, waiting for the push. */
export const SETTLE_NET_MS = 2500;

/**
 * An unsettled patch (its request never answered either way) is drawn for at
 * most this long; then the server's state wins. The request itself gives up at
 * 15 s (runtime/api.js SEND_TIMEOUT_MS) and fails the patch; this is the floor
 * under a caller that never settles its handle at all.
 */
export const PATCH_MAX_AGE_MS = 20000;

export const EMPTY_SESSION = Object.freeze({
  active: false,
  rooms: [],
  volume: 0,
  now_playing: null,
  queue: { index: -1, items: [], offset: 0, total: 0 },
  shuffle: false,
  repeat: 'off',
  started_at: 0,
  updated_at: 0,
});

const REPEATS = ['off', 'all', 'one'];

const listeners = new Set();
let confirmed = EMPTY_SESSION;
let pending = [];
let view = EMPTY_SESSION;
let seq = 0;
/** Server clock minus this screen's, in seconds: see `observeSkew`. */
let skew = 0;
let netTimer = 0;
/** Whether any state has arrived at all (a push, a GET, or a reply). */
let known = false;

const num = (value, fallback = 0) => {
  const n = Number(value);
  return Number.isFinite(n) ? n : fallback;
};

/** Every room in the session is muted (none in it: not muted). */
export function allMuted(rooms) {
  const inside = (rooms ?? []).filter((room) => room.in);
  return inside.length > 0 && inside.every((room) => room.muted);
}

/** The state in a well-formed shape, whatever the server (or a mock) sent. */
export function normaliseSession(body) {
  const src = body && typeof body === 'object' ? body : {};
  const np = src.now_playing && typeof src.now_playing === 'object' ? src.now_playing : null;
  const queue = src.queue && typeof src.queue === 'object' ? src.queue : {};
  const rooms = (Array.isArray(src.rooms) ? src.rooms : [])
    .filter((room) => room && room.id !== undefined)
    .map((room) => ({
      ...room,
      id: String(room.id),
      name: room.name || String(room.id),
      in: Boolean(room.in),
      available: room.available !== false,
      volume: num(room.volume),
      muted: Boolean(room.muted),
      playing: Boolean(room.playing),
    }));
  return {
    ...src,
    active: Boolean(src.active),
    rooms,
    /* Every room in the session muted: said plainly, with one "Unmute all"
     * (every speaker once ended up muted and nothing on screen said so). */
    all_muted: allMuted(rooms),
    volume: num(src.volume),
    now_playing: np
      ? {
          ...np,
          state: np.state || 'idle',
          duration: num(np.duration),
          position: num(np.position),
          position_at: num(np.position_at),
        }
      : null,
    /* A WINDOW of the queue (the backend sends up to 200 items from 20
     * before the current track): `index` is within `items` (null when the
     * current track is outside the window, kept here as -1), `offset` where
     * the window starts in the whole queue, `total` the queue's length. */
    queue: {
      index: Number.isInteger(queue.index) ? queue.index : -1,
      items: (Array.isArray(queue.items) ? queue.items : []).filter(Boolean),
      offset: Number.isInteger(queue.offset) ? queue.offset : 0,
      total: Number.isInteger(queue.total) ? queue.total : (Array.isArray(queue.items) ? queue.items.filter(Boolean).length : 0),
    },
    shuffle: Boolean(src.shuffle),
    repeat: REPEATS.includes(src.repeat) ? src.repeat : 'off',
    started_at: num(src.started_at),
    updated_at: num(src.updated_at),
  };
}

/**
 * The session's track as a progress timeline (core/progress.js): its anchor
 * moved from the server's clock to this screen's. Null when nothing is loaded.
 */
export function sessionTimeline(nowPlaying) {
  if (!nowPlaying) return null;
  const at = num(nowPlaying.position_at);
  return {
    key: `${nowPlaying.uri ?? ''}|${nowPlaying.title ?? ''}`,
    position: num(nowPlaying.position),
    atMs: at ? (at - skew) * 1000 : Date.now(),
    playing: (nowPlaying.state || 'idle') === 'playing',
    duration: num(nowPlaying.duration),
  };
}

function emit() {
  for (const listener of [...listeners]) {
    try {
      listener(view);
    } catch (error) {
      console.error('homeframe: music mode listener threw', error);
    }
  }
}

const clone = (value) => JSON.parse(JSON.stringify(value));

function recompute() {
  let next = confirmed;
  for (const patch of pending) {
    try {
      next = normaliseSession(patch.fn(clone(next)) ?? next);
    } catch (error) {
      console.error('homeframe: music mode patch threw', error);
    }
  }
  view = next;
  emit();
}

/* The server's clock, as this screen can tell it. Every state carries the
 * server's `now` (seconds) at the moment it was sent: `now - (this screen's
 * clock at receipt)` is the offset less the trip's latency, so the largest of
 * the last few is the best estimate (the fastest trip), and an old sample ages
 * out after `SKEW_SAMPLES` (a clock NTP stepped is followed within a few pushes).
 * A state without `now` (an older server) still proves a screen behind by its
 * `updated_at`, forward only, as before. */
const SKEW_SAMPLES = 8;
let skewSamples = [];
function observeSkew(body, nowMs) {
  const stamp = Number(body?.now);
  if (Number.isFinite(stamp) && stamp > 0) {
    skewSamples = [...skewSamples, stamp - nowMs / 1000].slice(-SKEW_SAMPLES);
    skew = Math.max(...skewSamples);
    return;
  }
  const updated = Number(body?.updated_at);
  if (!skewSamples.length && Number.isFinite(updated) && updated - nowMs / 1000 > skew) skew = updated - nowMs / 1000;
}

/** Server clock minus this screen's, in seconds (for tests and the probes). */
export function serverSkew() {
  return skew;
}

/** When a patch stops being drawn: a settled one after the net, an unsettled one after its max age. */
const expiresAt = (patch) => (patch.doneAt ? patch.doneAt + SETTLE_NET_MS : patch.madeAt + PATCH_MAX_AGE_MS);

function scheduleNet(nowMs) {
  clearTimeout(netTimer);
  netTimer = 0;
  if (!pending.length) return;
  const soonest = Math.min(...pending.map(expiresAt));
  netTimer = setTimeout(() => {
    const now = Date.now();
    const before = pending.length;
    pending = pending.filter((patch) => expiresAt(patch) > now);
    if (pending.length !== before) recompute();
    scheduleNet(now);
    // Clamped: a caller's `nowMs` from another clock must not overflow the timer
    // (it fires at once past 2^31 ms); an early wake just re-checks and re-arms.
  }, Math.min(Math.max(0, soonest - nowMs), PATCH_MAX_AGE_MS + SETTLE_NET_MS));
}

/**
 * Take a session (a push, a GET, or a reply carrying one). A state stamped
 * older than the one held is a reply that crossed a push and is dropped —
 * unless `fresh`: a read made after (re)connecting is the truth whatever its
 * stamp, because the server sends no frame on connect when no session is on,
 * and a session that ended (or a server that restarted) while this screen
 * was away would otherwise stand here for good.
 * Returns whether it was taken.
 */
export function setMusicMode(body, nowMs = Date.now(), { fresh = false } = {}) {
  if (!body || typeof body !== 'object') return false;
  const next = normaliseSession(body);
  if (!fresh && known && next.updated_at && next.updated_at < confirmed.updated_at) return false;
  /* The session ended: what was patched over it (a volume, a play) belongs to
   * a session that is gone, and a patch still waiting would keep drawing it
   * as on (the kitchen panel still said "End music mode" after the end,
   * 2026-11-26). A start patch made while it was off is kept. */
  if (!next.active && confirmed.active) pending = [];
  confirmed = next;
  known = true;
  observeSkew(body, nowMs);
  // Patches whose request has answered were waiting for exactly this.
  pending = pending.filter((patch) => !patch.doneAt || (next.updated_at && next.updated_at <= patch.stamp));
  scheduleNet(nowMs);
  recompute();
  return true;
}

export function getMusicMode() {
  return view;
}

/** Whether a state has arrived yet — a screen can say "Loading" rather than "Off". */
export function musicModeKnown() {
  return known;
}

/** Called with the view on every change. Returns an unsubscribe. */
export function onMusicMode(listener) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/**
 * Lay a patch over the view. `fn(draft)` edits (or returns) a copy of the
 * state. Settle the handle with `done()` when the request succeeded and
 * `fail()` when it did not — `fail` is the rollback. A handle never settled
 * stops being drawn after PATCH_MAX_AGE_MS.
 */
export function patchMusicMode(fn, nowMs = Date.now()) {
  seq += 1;
  const patch = { id: seq, fn, doneAt: 0, stamp: 0, madeAt: nowMs };
  pending.push(patch);
  scheduleNet(nowMs);
  recompute();
  return {
    done(nowMs = Date.now()) {
      if (!pending.includes(patch)) return;
      patch.doneAt = nowMs;
      patch.stamp = confirmed.updated_at;
      scheduleNet(nowMs);
    },
    fail() {
      const before = pending.length;
      pending = pending.filter((entry) => entry !== patch);
      if (pending.length !== before) recompute();
    },
  };
}

/** Server time now, in seconds, as well as this screen can tell. */
export function serverNow(nowMs = Date.now()) {
  return nowMs / 1000 + skew;
}

/**
 * The session's own phase: `now_playing.state`, which is music mode's word
 * (playing, paused, idle) rather than a Home Assistant state — so it is read
 * here, not through core/playing.js's `playerPhase`.
 */
export function sessionPhase(nowPlaying) {
  return nowPlaying?.state || 'idle';
}

/**
 * Where the track is, in seconds: `position + (now - position_at)` while
 * playing, the stored position otherwise. Clamped to the track. Never polled.
 */
export function livePosition(nowPlaying, nowMs = Date.now()) {
  if (!nowPlaying) return 0;
  const duration = num(nowPlaying.duration);
  let position = num(nowPlaying.position);
  if (sessionPhase(nowPlaying) === 'playing' && nowPlaying.position_at) {
    position += serverNow(nowMs) - num(nowPlaying.position_at);
  }
  if (position < 0) position = 0;
  if (duration > 0 && position > duration) position = duration;
  return position;
}

/** The rooms in the session, in the order the server listed them. */
export function roomsIn(session = view) {
  return (session?.rooms ?? []).filter((room) => room.in);
}

/** "Music mode · 3 rooms", for the dock's chip and the face's button. */
export function musicModeLabel(session = view) {
  const count = roomsIn(session).length;
  if (!count) return 'Music mode';
  return `Music mode · ${count} ${count === 1 ? 'room' : 'rooms'}`;
}

/** Who the session is following ("Follow me"), or '' when nobody. */
export function followedName(session = view) {
  return session?.active && session.follow?.on ? String(session.follow.person?.name ?? '') : '';
}

/** The repeat setting after `current`, in the order a tap cycles it. */
export function nextRepeat(current) {
  const index = REPEATS.indexOf(current);
  return REPEATS[(index + 1) % REPEATS.length];
}

/**
 * The global level moved to `level`, every room in the session keeping its
 * balance (the server's arithmetic, drawn ahead of its answer). A global of 0
 * has no balance to keep, so every room takes the level itself.
 */
export function scaleRooms(rooms, from, level) {
  return rooms.map((room) => {
    if (!room.in) return room;
    const volume = from > 0 ? Math.round((room.volume * level) / from) : level;
    return { ...room, volume: Math.max(0, Math.min(100, volume)) };
  });
}

/**
 * A cover URL at the width it is drawn. The server's own `/api/media/cover`
 * URLs are re-sized; a bare http(s) URL is proxied; anything relative (Music
 * Assistant's `logo.png`) cannot resolve and is no picture (pages/music/parts.js).
 */
export function coverAt(image, width) {
  const raw = String(image ?? '').trim();
  if (!raw) return null;
  if (raw.startsWith('/api/media/cover')) {
    const url = new URL(raw, 'http://x');
    url.searchParams.set('w', String(width));
    return withBase(`${url.pathname}${url.search}`);
  }
  if (/^https?:\/\//i.test(raw)) return withBase(`/api/media/cover?w=${width}&url=${encodeURIComponent(raw)}`);
  return null;
}

/** m:ss, or h:mm:ss for something long. */
export function clock(seconds) {
  const total = Math.max(0, Math.floor(num(seconds)));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = String(total % 60).padStart(2, '0');
  return h ? `${h}:${String(m).padStart(2, '0')}:${s}` : `${m}:${s}`;
}

/** For tests: forget everything. */
export function _resetMusicMode() {
  clearTimeout(netTimer);
  netTimer = 0;
  confirmed = EMPTY_SESSION;
  view = EMPTY_SESSION;
  pending = [];
  skew = 0;
  skewSamples = [];
  known = false;
  listeners.clear();
}
