/**
 * What this screen's own player is showing (#234, pages/wall-watch/player.js),
 * for the parts of the board that say what is playing: the Now Playing card
 * (pages/window-nowplaying.js) draws a film playing here as it draws music.
 *
 * The player writes it; nothing here knows what a player is. Null is nothing
 * playing here.
 *
 * `{ kind, title, poster, playing, position, duration, atMs, volume, muted,
 *    mode, command(action, value), expand() }`: `position` seconds at `atMs`
 * (this screen's clock), moving while `playing`; `volume` 0-100.
 */

const listeners = new Set();
let now = null;

export function setWatching(next) {
  if (next === now) return;
  now = next ?? null;
  for (const fn of [...listeners]) {
    try { fn(now); } catch (error) { console.warn('homeframe: a watching listener failed', error); }
  }
}

export function getWatching() {
  return now;
}

export function onWatching(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

/**
 * The line for a video (core/progress.js), or null when its length is not
 * known. One answer for the Now Playing card and the classic dock.
 */
export function watchingTimeline(watching) {
  if (!watching || !(watching.duration > 0)) return null;
  return {
    key: `here|${watching.kind ?? ''}|${watching.title ?? ''}`,
    position: watching.position,
    atMs: watching.atMs,
    playing: Boolean(watching.playing),
    duration: watching.duration,
  };
}
