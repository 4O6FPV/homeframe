/**
 * Watch on this screen (#234): the start-up half, and it is small on purpose.
 *
 * A capable mini PC (the server's `onscreen_video` capability) whose own
 * "Watch on this screen" is on is told so in the hello (`watch`); every other
 * screen is told null. With `sound_rooms` in it, the household has "a screen's
 * sound in other rooms" on (#265) and the player offers it. The player itself (pages/wall-watch/player.js, its
 * styles and words) is a chunk of its own, fetched the first time something
 * is played here. It is deliberately not a `lazyPart`: those are fetched
 * ahead on every screen, and a screen that may not watch must never
 * download it.
 */

import { can } from '../core/capabilities.js';

let settings = null;
let rt = null;
let player = null;
let loading = null;

/** This screen's watch settings (`{ youtube, volume, youtube_captions }`), or null where it may not. */
export function watchHere() {
  return settings && can('onscreen_video') ? settings : null;
}

function load() {
  loading ??= import('../pages/wall-watch/player.js').then(
    async (module) => { await module.styles(); return module; },
    (error) => { loading = null; throw error; },
  );
  return loading;
}

/** The player does not wait longer than this to hear the screen's speaker level. */
export const SPEAKER_ASK_MS = 1500;

/**
 * This screen's own speaker level (backend api/screen_av.py `…/av/levels`,
 * the one the board's Volume sheet and the admin set), and how to set it; or
 * null where the screen has no speaker of its own with a known level (sound
 * not set up, a screen run by another kiosk app, an answer that is late).
 * With it the player's volume is the speaker's; without, the player's own.
 */
async function speakerHere() {
  const api = rt?.api;
  const panelId = rt?.panelId;
  if (!panelId || typeof api?.wallSound !== 'function') return null;
  let timer = null;
  try {
    const reply = await Promise.race([
      api.wallSound(panelId),
      new Promise((resolve) => { timer = setTimeout(() => resolve(null), SPEAKER_ASK_MS); }),
    ]);
    const level = Number(reply?.speaker?.volume ?? NaN);
    if (!Number.isFinite(level)) return null;
    return { level, set: (next) => api.setWallSound?.(panelId, { speaker_volume: next }) };
  } catch {
    return null;
  } finally {
    clearTimeout(timer);
  }
}

/** Play an item here: a Plex ticket's answer or a YouTube video. Resolves once it is on the glass. */
export async function playHere(item) {
  const allowed = watchHere();
  if (!allowed || !item || (item.kind === 'youtube' && !allowed.youtube)) return false;
  const [module, speaker] = await Promise.all([load(), speakerHere()]);
  player?.close({ quiet: true });
  rt?.activity?.touch?.();
  if (rt?.screensaver?.active) rt.screensaver.exit({ via: 'watch' });
  player = module.openPlayer(item, {
    api: rt?.api,
    volume: allowed.volume,
    speaker,
    // This screen's sound in other rooms (#265): the household has it on.
    soundRooms: allowed.sound_rooms === true,
    // YouTube's captions, as this screen last left them: kept by the server (#240).
    captions: allowed.youtube_captions === true,
    saveCaptions: (on) => {
      if (settings) settings.youtube_captions = on;
      return rt?.api?.mediaHereYoutubeCaptions?.(on);
    },
    notify: rt?.notify,
    // Somebody watching is somebody here: the screen does not rest under a film.
    keepAwake: () => { rt?.activity?.touch?.(); rt?.connection?.noteActivity?.(); },
    onClose: (closed) => { if (player === closed) player = null; },
  });
  return true;
}

/**
 * Play a title that is on Plex on this screen (the Watch page's "This
 * screen", widgets/media-center.js). False where this screen may not watch.
 * A failure is said in `hooks.status`, the card's own status line.
 */
export async function playTitleHere(item, hooks = {}) {
  if (!watchHere()) return false;
  const module = await load();
  return module.playTitle(item, { api: rt?.api, notify: rt?.notify, ...hooks, play: playHere });
}

/** A `watch` directive (backend media/wallwatch.py): play, a command, or new settings. */
export function onWatchDirective(directive) {
  switch (directive?.action) {
    case 'settings':
      settings = directive.settings ?? null;
      if (!watchHere()) player?.close();
      break;
    case 'play':
      playHere(directive.item).catch((error) => console.warn('homeframe: could not open the player', error));
      break;
    default:
      player?.command(directive?.action, directive?.value);
  }
}

/** Wire the hello's `watch` (runtime/index.js). */
export function wireWallWatch(runtime) {
  rt = runtime;
  runtime.connection.on('hello', (message) => {
    settings = message?.watch ?? null;
    if (!watchHere()) player?.close();
  });
}

/** Tests only. */
export function _resetWallWatch() {
  player?.close({ quiet: true });
  settings = null; rt = null; player = null; loading = null;
}
