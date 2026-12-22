/**
 * REST calls the runtime makes alongside its WebSocket.
 *
 * Only more-info data lives here: state and service calls go over the socket
 * (lower latency, already open). History and logbook are on-demand, so a
 * request/response fetch is the right shape.
 */

import { previewPins } from './preview-pins.js';
import { withBase } from '../core/base.js';
import { refusalWords } from '../core/access.js';
import { FOLLOWS, screenForecast } from '../core/weather-units.js';

const DEFAULT_TIMEOUT_MS = 8000;

/**
 * The server's own reason, when it gave one.
 *
 * Every music route answers a failure as `{detail: {error, code}}` — "Could
 * not reach Music Assistant", `not_connected` — written for somebody standing
 * at the panel. Throwing the status line instead put "502 Bad Gateway" under
 * the search box and left the music face unable to tell an unconfigured house
 * (say nothing) from a server that is down (say so). Falls back to the status
 * line for a body that is not JSON or carries no reason; `code` and `status`
 * ride on the error for callers that branch on them.
 */
async function httpError(response) {
  let body = null;
  try {
    body = await response.json();
  } catch {
    // Not JSON, or no body at all: the status line is the whole story.
  }
  const detail = body?.detail && typeof body.detail === 'object' ? body.detail : null;
  // The server's own words when it gave some (a string `detail` is FastAPI's plain
  // HTTPException), else words for a person: "503 Service Unavailable" under the
  // recipe search was a status line on a kitchen wall (uicrawl, 2026-10-29).
  const said = typeof body?.detail === 'string' ? body.detail : null;
  const plain = response.status >= 500 ? 'Not answering right now' : 'That did not work';
  const message = refusalWords(detail ?? body) ?? detail?.error ?? body?.error ?? said ?? plain;
  return Object.assign(new Error(message), {
    code: detail?.code ?? body?.code,
    status: response.status,
    // What the refusal is about (an intercom's `name`, `notified`), for words in the screen's language.
    detail,
  });
}

export async function getJson(path, params = {}, timeoutMs = DEFAULT_TIMEOUT_MS) {
  const url = new URL(withBase(path), window.location.origin);
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null) url.searchParams.set(key, String(value));
  }

  // A panel must never hang on a slow backend; the dialog shows "unavailable"
  // instead of a spinner that never resolves.
  const controller = new AbortController();
  let timedOut = false;
  const timer = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeoutMs);
  try {
    let response;
    try {
      response = await fetch(url, {
        credentials: 'same-origin',
        signal: controller.signal,
        headers: { Accept: 'application/json' },
      });
    } catch (err) {
      throw timedOut ? timeoutError() : (err?.name === 'AbortError' ? err : networkError());
    }
    if (!response.ok) throw await httpError(response);
    try {
      return await response.json();
    } catch (err) {
      throw timedOut ? timeoutError() : badReplyError();
    }
  } finally {
    clearTimeout(timer);
  }
}

/** The double-submit CSRF token the server set as a readable cookie. */
function csrfToken() {
  const match = document.cookie.match(/(?:^|;\s*)hadash_csrf=([^;]+)/);
  return match ? decodeURIComponent(match[1]) : '';
}

export async function postJson(path, body, timeoutMs = SEND_TIMEOUT_MS) {
  return sendJson('POST', path, body, timeoutMs);
}

/**
 * How long a mutating request may take before the panel gives up on it.
 *
 * Longer than a read's (a scene, a music group or a calendar write can take a
 * few seconds), but finite: without it a half-open connection — the Wi-Fi drops
 * after the request went out — never settles, and every caller that set a busy
 * flag or drew an optimistic change around the await shows it for ever.
 */
export const SEND_TIMEOUT_MS = 15000;

/**
 * The error a request that never got an answer throws. fetch rejects with the
 * engine's own words ("Failed to fetch", Safari's "Load failed", "signal is
 * aborted without reason"), and those reached the recipe and music pages as
 * they were; a sign-in proxy's redirect fails the same way (a CORS error).
 */
function networkError() {
  return Object.assign(new Error("Can't reach Homeframe. Check the connection"), { code: 'network', status: 0 });
}

/** A body that is not the JSON asked for (a proxy's page in front of the server). */
function badReplyError() {
  return Object.assign(new Error('That did not work'), { code: 'bad_reply', status: 0 });
}

/** The error a request that ran out of time throws: words for a person, a code to branch on. */
function timeoutError() {
  return Object.assign(new Error('No answer — try again'), { code: 'timeout', status: 0 });
}

/** A mutating request with the CSRF header (postJson's, for PATCH and DELETE too). */
export async function sendJson(method, path, body, timeoutMs = SEND_TIMEOUT_MS) {
  const controller = new AbortController();
  let timedOut = false;
  const timer = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeoutMs);
  try {
    const response = await fetch(new URL(withBase(path), window.location.origin), {
      method,
      credentials: 'same-origin',
      signal: controller.signal,
      headers: {
        'Content-Type': 'application/json',
        Accept: 'application/json',
        // Every mutating endpoint is behind `require_csrf`. Without this header
        // ticking off a to-do item from a panel gets a 403 and the item simply
        // does not move — no error, because the widget's optimistic update
        // reverts and looks like the tap missed.
        'X-CSRF-Token': csrfToken(),
      },
      ...(body === undefined ? {} : { body: JSON.stringify(body) }),
    });
    if (!response.ok) throw await httpError(response);
    return await response.json();
  } catch (err) {
    // The abort surfaces as a DOMException named AbortError (from fetch, or from
    // reading a body that stalled half way); callers get one honest error instead.
    if (timedOut) throw timeoutError();
    if (err instanceof TypeError) throw networkError();
    if (err instanceof SyntaxError) throw badReplyError();
    throw err;
  } finally {
    clearTimeout(timer);
  }
}

export function createApi() {
  return {
    /**
     * Recorder history, downsampled by the server (≤ `points`, default 96) so
     * a Pi never parses raw recorder output — a chatty power sensor is tens of
     * thousands of state changes a week.
     */
    getHistory: (entityId, hours = 24, { points } = {}) =>
      getJson('/api/ha/history', { entity_id: entityId, hours, points }),
    getLogbook: (entityId, hours = 24) =>
      getJson('/api/ha/logbook', { entity_id: entityId, hours }),
    getState: (entityId) => getJson('/api/ha/state', { entity_id: entityId }),

    /**
     * Live alerts, for a cold load.
     *
     * The socket pushes changes; this is only what to show before the first
     * push arrives. A panel that waited for a push would start every morning
     * with an empty alert area regardless of what was actually wrong.
     */
    async alerts() {
      try {
        const body = await getJson('/api/alerts/live');
        return body?.alerts ?? [];
      } catch {
        // Silent. An alert area is additive — showing nothing is the same as
        // the common case, and an error banner over a working dashboard is
        // worse than the thing it is reporting.
        return [];
      }
    },

    /** Family notes for this screen's room (backend tv/notes.py), for a cold load. */
    async notes() {
      try {
        const body = await getJson('/api/notes/here');
        return body?.notes ?? [];
      } catch {
        return [];
      }
    },

    /** The messages for a person or a room routed to this screen (backend messages/), for a cold load. */
    async messages() {
      try {
        const body = await getJson('/api/messages/here');
        return body?.messages ?? [];
      } catch {
        return [];
      }
    },

    /** A private message's words, when somebody taps Show. */
    showMessage: (id) => postJson(`/api/messages/${encodeURIComponent(id)}/show`, {}),

    /** Got it: the message leaves every screen, TV and phone. */
    messageSeen: (id) => postJson(`/api/messages/${encodeURIComponent(id)}/seen`, {}),

    /**
     * The morning brief for this screen (backend brief/): the person in its
     * room or in front of it, the phone's own person, else the house's. The
     * server decides whose; null when it cannot be read.
     */
    async brief() {
      try {
        // The admin's brief preview asks for one person's (runtime/preview-pins.js).
        const { person } = previewPins();
        const body = await getJson('/api/brief/here', person ? { person } : {});
        return body?.brief ?? null;
      } catch {
        return null;
      }
    },

    /**
     * The house's next trip (backend trips/): `{ text: "Vietnam in 4 days", ... }`,
     * or null with none within the horizon or when it cannot be read.
     */
    async trip() {
      try {
        const body = await getJson('/api/trips/next');
        return body?.trip ?? null;
      } catch {
        return null;
      }
    },

    /**
     * The household's countdowns showing today (backend standalone/countdowns.py):
     * `[{ title, emoji, days, date }]`, soonest first; [] when none or unreadable.
     */
    async countdowns() {
      try {
        const body = await getJson('/api/standalone/countdowns/next');
        return Array.isArray(body?.countdowns) ? body.countdowns : [];
      } catch {
        return [];
      }
    },

    /**
     * Trash day as the screens say it now (backend standalone/trash.py):
     * `{ when: 'today' | 'tomorrow', recycling }` from the evening before and
     * on the day; null otherwise, with none set, or when it cannot be read.
     */
    async trashDay() {
      try {
        const body = await getJson('/api/standalone/trash/next');
        return body?.trash ?? null;
      } catch {
        return null;
      }
    },

    /** The room's TV (api/tv_remote.py): status, its remote keys, its own apps. */
    roomTv: (room) => getJson(`/api/rooms/${encodeURIComponent(room)}/tv`),
    roomTvKey: (room, key) => postJson(`/api/rooms/${encodeURIComponent(room)}/tv/key`, { key }),
    roomTvLaunch: (room, pkg) => postJson(`/api/rooms/${encodeURIComponent(room)}/tv/launch`, { package: pkg }),

    /** Where a phone can send a photo (backend api/photos.py): rooms and screens. */
    photoTargets: () => getJson('/api/photos/send/targets'),
    /** "Show this photo now" (#122): the house's albums, one album's photos, and the showing. */
    photoPickAlbums: () => getJson('/api/photos/pick'),
    photoPickPhotos: (album, offset = 0, limit = 30) =>
      getJson(`/api/photos/pick/${encodeURIComponent(album)}?offset=${offset}&limit=${limit}`),
    showPhoto: (body) => postJson('/api/photos/show', body),
    /** A library picture's address under this install's base path. */
    photoUrl: (path) => withBase(path),
    /**
     * Send a photo to the screens: `fields` are target, caption, keep. Over
     * XMLHttpRequest, not fetch, for the one thing fetch cannot say — how much
     * of a phone photo has gone up — as `onProgress(0..1)`.
     */
    sendPhoto: (file, fields = {}, onProgress = () => {}) => new Promise((resolve, reject) => {
      const form = new FormData();
      for (const [key, value] of Object.entries(fields)) {
        if (value !== undefined && value !== null) form.append(key, String(value));
      }
      form.append('photo', file, file?.name || 'photo.jpg');
      const xhr = new XMLHttpRequest();
      xhr.open('POST', new URL(withBase('/api/photos/send'), window.location.origin));
      xhr.withCredentials = true;
      xhr.setRequestHeader('Accept', 'application/json');
      xhr.setRequestHeader('X-CSRF-Token', csrfToken());
      xhr.upload.onprogress = (event) => {
        if (event.lengthComputable && event.total) onProgress(event.loaded / event.total);
      };
      xhr.onload = () => {
        let body = null;
        try {
          body = JSON.parse(xhr.responseText);
        } catch {
          // Not JSON: the status line is the whole story.
        }
        if (xhr.status >= 200 && xhr.status < 300) {
          resolve(body ?? {});
          return;
        }
        const said = typeof body?.detail === 'string' ? body.detail : null;
        reject(Object.assign(new Error(said ?? (xhr.status >= 500 ? 'Not answering right now' : 'That did not work')),
          { status: xhr.status }));
      };
      xhr.onerror = () => reject(Object.assign(new Error('Could not reach the house'), { status: 0 }));
      xhr.send(form);
    }),

    /** Dismiss one of Home Assistant's alerts: it clears on every screen and phone. */
    dismissHouseAlert: (key) => postJson(`/api/alerts/house/${encodeURIComponent(key)}/dismiss`, {}),

    /** Run a Home Assistant alert's action button (its script); the alert then clears everywhere. */
    runHouseAlertAction: (key) => postJson(`/api/alerts/house/${encodeURIComponent(key)}/action`, {}),

    /**
     * The family album's rotation, for photos idle mode.
     *
     * `null` on failure rather than `[]`, because the two mean different
     * things to a frame already showing pictures: an empty album clears the
     * wall, an unreachable server should change nothing. The ETag economy is
     * the browser's HTTP cache doing If-None-Match on its own — the server
     * sends `no-cache` plus an ETag, so an unchanged album costs a
     * revalidation, not a body.
     */
    /** When and where a photo was taken, for a Frame's caption (api/frames.py). */
    async getPhotoInfo(kind, ref) {
      try {
        return await getJson(`/api/frame/photo/${encodeURIComponent(kind)}/${encodeURIComponent(ref)}`);
      } catch {
        return null;
      }
    },

    async getPhotoManifest() {
      try {
        // The glass in pixels, for "Fit to this screen" (api/photos.py, #83).
        const g = globalThis;
        const r = g.devicePixelRatio || 1;
        const body = await getJson(g.innerWidth ? `/api/photos/manifest?w=${Math.round(g.innerWidth * r)}&h=${Math.round(g.innerHeight * r)}` : '/api/photos/manifest');
        return {
          photos: body?.photos ?? [],
          interval_seconds: body?.interval_seconds ?? 0,
          // The order is the server's to keep, it wants to hear what is
          // shown, and a resting wall captions its photos (#122).
          ordered: Boolean(body?.ordered),
          report: Boolean(body?.report),
          caption: Boolean(body?.caption),
        };
      } catch {
        return null;
      }
    },

    /** What this screen just showed, for "No repeats" (api/photos.py, #122). */
    async reportPhotosShown(ids) {
      try {
        let answer = null;
        // The server takes so many at a time (api/photos.py `Shown`).
        for (let at = 0; at < ids.length; at += 60) {
          answer = await postJson('/api/photos/shown', { ids: ids.slice(at, at + 60) });
        }
        return answer;
      } catch {
        return null;
      }
    },

    /**
     * Music Assistant, which is a second server rather than part of Home
     * Assistant — see `homeframe/music/client.py`.
     *
     * `musicStatus` is the one a panel asks before drawing a search box at
     * all, and it never fails: a house without Music Assistant answers
     * `available: false` rather than erroring, so the music screen is simply
     * absent instead of being a button that reports a fault when pressed.
     */
    async musicStatus() {
      try {
        return await getJson('/api/music/status');
      } catch {
        return { available: false, server: '' };
      }
    },

    /** Slow on purpose: a cold search across providers can take 30 seconds. */
    musicSearch: (query, { limit = 8, kinds = '' } = {}) =>
      getJson('/api/music/search', { q: query, limit, kinds }, 45_000),

    // What is already here, for a screen nobody has typed into yet. Slower than
    // a normal read — three library queries against Music Assistant — but it
    // runs once when the tab mounts, not per keystroke.
    musicLibrary: ({ limit = 24 } = {}) => getJson('/api/music/library', { limit }, 30_000),

    musicPlayers: () => getJson('/api/music/players'),
    /** The next few songs on a Music Assistant speaker's own queue (#202): never an error. */
    musicUpNext: (entity, limit = 3) => getJson('/api/music/up-next', { entity, limit }, 10_000),

    /* Recipes, read from Mealie's API rather than its web UI.
     *
     * An empty query is not an empty result: the server answers with the
     * library, newest first, so the tab opens on what you have rather than on
     * a box asking you to type. Same call, same reasoning as `musicLibrary`.
     *
     * Generous timeout: Mealie is behind a reverse proxy on a house
     * connection, and a cold container takes its time on the first read. */
    recipeSearch: (query = '', { limit = 20 } = {}) =>
      getJson('/api/mealie/recipes', { q: query, limit }, 20_000),

    recipe: (slug) => getJson(`/api/mealie/recipes/${encodeURIComponent(slug)}`, {}, 20_000),

    recipeStatus: () => getJson('/api/mealie/status', {}, 10_000),

    /* The week's meals (pages/meals.js), Mealie's meal planner read and written
     * by the server. Dates are the screen's own: "tonight" is the house's
     * evening, not the server's UTC one. */
    mealWeek: (start, days = 7) => getJson('/api/mealie/mealplan', { start, days }, 20_000),
    mealTonight: (date) => getJson('/api/mealie/tonight', { date }, 10_000),
    planMeal: ({ date, slot = 'dinner', recipeId = '', title = '', replace = '' }) =>
      postJson('/api/mealie/mealplan', { date, slot, recipe_id: recipeId, title, replace }),
    clearMeal: (id) => postJson('/api/mealie/mealplan/clear', { id }),
    suggestMeal: (exclude = []) => getJson('/api/mealie/suggest', { exclude: exclude.join(',') }, 20_000),
    /** The week's ingredients onto the shopping list; `entityId` is the board's list. */
    shopForMeals: ({ start, days = 7, today, entityId }) =>
      postJson('/api/mealie/mealplan/shopping', { start, days, today, entity_id: entityId ?? null }),

    /* Meals to groceries (pages/groceries-sheet.js, backend api/groceries.py):
     * what a recipe or the week would add, reviewed, then added in aisle order. */
    groceryReview: ({ recipe = '', start = null, days = 7, today = null, list = '', entityId = null }) =>
      postJson('/api/groceries/review', { recipe, start, days, today, list, entity_id: entityId ?? null }),
    groceryAdd: ({ list, items, entityId = null }) =>
      postJson('/api/groceries/add', { list, items, entity_id: entityId ?? null }),
    /** An item put in another aisle, remembered for next time. */
    groceryMove: (entityId, item, aisle) =>
      postJson('/api/groceries/aisle', { entity_id: entityId, item, aisle }),
    /** What is still to buy on a list, under its aisles, to share as text
     *  (pages/groceries-share.js). */
    groceryShare: (entityId) => getJson('/api/groceries/share', { entity_id: entityId }),
    /** "Sort by aisle": what is already on a list, put in the order it is shopped. */
    grocerySort: (entityId) => postJson('/api/groceries/sort', { entity_id: entityId }),

    /* Cook mode (pages/cook.js, backend api/cook.py): steps done per recipe
     * and the kitchen's timers, kept by the server so every screen agrees.
     * Each answers the whole cook state, as the `cook` push does. */
    cookState: () => getJson('/api/cook', {}, 10_000),
    cookStep: (slug, step, done) =>
      postJson(`/api/cook/progress/${encodeURIComponent(slug)}/step`, { step, done }),
    cookReset: (slug) => postJson(`/api/cook/progress/${encodeURIComponent(slug)}/reset`, {}),
    cookTimerStart: ({ slug, recipe, step, key, label, seconds }) =>
      postJson('/api/cook/timers', { slug, recipe, step, key, label, seconds }),
    /** `action`: pause, resume or cancel (a finished timer's cancel dismisses it). */
    cookTimer: (id, action) =>
      postJson(`/api/cook/timers/${encodeURIComponent(id)}/${action}`, {}),

    /* Alarms (core/alarms.js, backend api/alarms.py): each answers the whole
     * alarms state, as the `alarms` push does. `action` on a ring: snooze,
     * dismiss or skip-next. */
    alarmsState: () => getJson('/api/alarms', {}, 10_000),
    alarmCreate: (alarm) => postJson('/api/alarms', alarm),
    alarmUpdate: (id, changes) => sendJson('PATCH', `/api/alarms/${encodeURIComponent(id)}`, changes),
    alarmDelete: (id) => sendJson('DELETE', `/api/alarms/${encodeURIComponent(id)}`),
    /* `at`: when it was pressed (server ms), so a snooze sent late counts from the press. */
    alarmAction: (id, action, body = {}) => postJson(`/api/alarms/${encodeURIComponent(id)}/${action}`, body),
    /* Sleep sounds (core/sleep-sound.js, backend api/alarms.py): this screen's own. */
    sounds: () => getJson('/api/alarms/sounds', {}, 10_000),
    sleepSound: (panelId) => getJson(`/api/alarms/sleep/${encodeURIComponent(panelId)}`, {}, 10_000),
    sleepPlay: (panelId, body) => sendJson('PUT', `/api/alarms/sleep/${encodeURIComponent(panelId)}`, body),
    sleepVolume: (panelId, volume) => sendJson('PATCH', `/api/alarms/sleep/${encodeURIComponent(panelId)}`, { volume }),
    sleepStop: (panelId) => sendJson('DELETE', `/api/alarms/sleep/${encodeURIComponent(panelId)}`),
    /* The intercom (core/intercom.js, backend api/intercom.py): each press
     * answers the asker's own view of the call. */
    intercom: () => getJson('/api/intercom', {}, 10_000),
    intercomCall: (target, urgent = false) => postJson('/api/intercom/calls', { target, urgent }),
    /* The missed calls were looked at: the server forgets them. */
    intercomMissedSeen: () => postJson('/api/intercom/missed/seen', {}),
    /* "Dinner's ready" (backend api/moments.py): everyone at home, where they are. */
    dinnerReady: () => postJson('/api/moments/dinner', {}),
    /* A Guest screen's Wi-Fi card (backend api/moments.py). */
    wifi: () => getJson('/api/moments/wifi', {}, 10_000),
    /** A quick reply at the door (#211): the ring's `door.replies[reply]`, said at its speaker. */
    intercomDoorReply: (id, reply) => postJson(`/api/intercom/calls/${encodeURIComponent(id)}/door-reply`, { reply }),
    intercomAction: (id, action) => postJson(`/api/intercom/calls/${encodeURIComponent(id)}/${action}`, {}),
    /** A walkie-talkie message from a phone's browser, as a WAV. */
    async intercomClip(id, wav) {
      const response = await fetch(new URL(withBase(`/api/intercom/calls/${encodeURIComponent(id)}/clip`), window.location.origin), {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'audio/wav', Accept: 'application/json', 'X-CSRF-Token': csrfToken() },
        body: wav,
      });
      if (!response.ok) throw await httpError(response);
      return response.json();
    },
    /* Voice search (core/voice-search.js, backend api/voice.py): the room's
     * satellite listens once. `voiceListen` waits for the words (the chime, up
     * to 8 s of listening and the speech-to-text: 20 s at most) and takes a
     * signal, so the press again or Back drops it at once. */
    voiceStatus: (room) => getJson('/api/voice', { room: room || undefined }, 8000),
    async voiceListen({ room, surface, signal } = {}) {
      const response = await fetch(new URL(withBase('/api/voice/listen'), window.location.origin), {
        method: 'POST',
        credentials: 'same-origin',
        signal,
        headers: { 'Content-Type': 'application/json', Accept: 'application/json', 'X-CSRF-Token': csrfToken() },
        body: JSON.stringify({ room: room || null, surface: surface || null }),
      });
      if (!response.ok) throw await httpError(response);
      return response.json();
    },
    voiceCancel: (room) => postJson('/api/voice/cancel', { room: room || null }),
    /*
     * A tablet's sound levels (backend api/android.py): `{percent, levels}`, 409 on a
     * screen with none. `setVolume` takes some of {replies, announcements, calls,
     * alarms}, or a number: replies and announcements together.
     */
    volume: (panelId) => getJson(`/api/panels/${encodeURIComponent(panelId)}/android/volume`, {}, 10_000),
    setVolume: (panelId, levels) => sendJson('PUT', `/api/panels/${encodeURIComponent(panelId)}/android/volume`,
      typeof levels === 'number' ? { percent: levels } : levels),
    /*
     * A wall screen's own speaker and microphone levels and its voice
     * assistant's mute (backend api/screen_av.py): `{speaker, microphone,
     * voice}`, each null where the screen has none; an error on a tablet.
     * `setWallSound` takes some of {speaker_volume, microphone_volume, voice_muted}.
     */
    wallSound: (panelId) => getJson(`/api/panels/${encodeURIComponent(panelId)}/av/levels`, {}, 10_000),
    setWallSound: (panelId, change) => sendJson('PUT', `/api/panels/${encodeURIComponent(panelId)}/av/levels`, change),

    /**
     * `playerId` is one Music Assistant player id, or an array of them. The
     * array form plays to the rooms *as a synced group* — the server groups
     * them before playback starts (players/cmd/group_many), with the first
     * entry leading. It is never play-to-each.
     */
    musicPlay: (uri, playerId, { enqueue = 'replace', radioMode = false } = {}) =>
      postJson('/api/music/play', {
        uri,
        ...(Array.isArray(playerId) ? { player_ids: playerId } : { player_id: playerId }),
        enqueue,
        radio_mode: radioMode,
      }),

    /* Music mode (docs/MUSIC-MODE.md): one session for the house — a queue,
     * a set of rooms, their volumes. GET is the session; every POST changes
     * it, and the change reaches every screen as the `music_mode` push. A
     * reply that carries the session is taken too (core/music-mode.js). */
    musicMode: () => getJson('/api/music/mode', {}, 10_000),
    musicModeStart: (rooms, { uri, enqueue } = {}) =>
      postJson('/api/music/mode/start', {
        rooms,
        ...(uri ? { uri } : {}),
        ...(enqueue ? { enqueue } : {}),
      }),
    musicModeRooms: ({ add = [], remove = [] } = {}) =>
      postJson('/api/music/mode/rooms', {
        ...(add.length ? { add } : {}),
        ...(remove.length ? { remove } : {}),
      }),
    /** `action`: play, pause, toggle, next, previous or seek (with `position`, seconds). */
    musicModeTransport: (action, position) =>
      postJson('/api/music/mode/transport', { action, ...(position === undefined ? {} : { position }) }),
    musicModeSetMode: ({ shuffle, repeat } = {}) =>
      postJson('/api/music/mode/mode', {
        ...(shuffle === undefined ? {} : { shuffle }),
        ...(repeat === undefined ? {} : { repeat }),
      }),
    /** One room's level, or (no `room`) the global level that scales them all. */
    musicModeVolume: (level, room) =>
      postJson('/api/music/mode/volume', { level, ...(room ? { room } : {}) }),
    musicModeMute: (muted, room) =>
      postJson('/api/music/mode/mute', { muted, ...(room ? { room } : {}) }),
    /** `enqueue`: play, next, add or replace — into the session's queue. */
    musicModePlay: (uri, enqueue = 'play') => postJson('/api/music/mode/play', { uri, enqueue }),
    /** YouTube Music through Music Assistant (backend api/music_youtube.py): whether it is there, its search, a pasted link. */
    musicYoutube: () => getJson('/api/music/youtube', {}, 10_000),
    musicYoutubeSearch: (q, { limit = 12 } = {}) => getJson('/api/music/youtube/search', { q, limit }, 60_000),
    musicYoutubeLink: (text) => getJson('/api/music/youtube/link', { text }, 20_000),
    /** `action`: play_index, move (with `to`), remove or clear. */
    musicModeQueue: (action, { itemId, to } = {}) =>
      postJson('/api/music/mode/queue', {
        action,
        ...(itemId === undefined ? {} : { item_id: itemId }),
        ...(to === undefined ? {} : { to }),
      }),
    /** "Follow <name>" on or off for this session (no `person`: the sender's own, or the only one). */
    musicModeFollow: (on, person) => postJson('/api/music/mode/follow', { on, ...(person ? { person } : {}) }),
    musicModeFollowResume: () => postJson('/api/music/mode/follow/resume', {}),
    musicModeEnd: () => postJson('/api/music/mode/end', {}),
    /* A wall screen's sound in rooms (#265, backend music/screen_sound.py).
     * No `screen`: the screen that asks. No `rooms`: the session's own. */
    screenSoundChoices: (screen) => getJson('/api/music/mode/screen-sound', screen ? { screen } : {}),
    screenSoundStart: (rooms, screen) => postJson('/api/music/mode/screen-sound/start', {
      ...(screen ? { screen } : {}),
      ...(rooms ? { rooms } : {}),
    }),
    screenSoundStop: () => postJson('/api/music/mode/screen-sound/stop', {}),

    /* Playlists, outside the session: browse, open, create, add and remove. */
    musicPlaylists: () => getJson('/api/music/playlists', {}, 30_000),
    musicPlaylistTracks: (id) => getJson(`/api/music/playlists/${encodeURIComponent(id)}/tracks`, {}, 30_000),
    musicPlaylistCreate: (name) => postJson('/api/music/playlists', { name }),
    musicPlaylistAdd: (id, uris) => postJson(`/api/music/playlists/${encodeURIComponent(id)}/tracks`, { uris }),
    musicPlaylistRemove: (id, positions) =>
      sendJson('DELETE', `/api/music/playlists/${encodeURIComponent(id)}/tracks`, { positions }),

    /**
     * The media command center (#111) — Overseerr and the Plex library,
     * both proxied so a panel never learns an API key or fetches the
     * internet. Posters are plain `<img>` tags at `/api/media/poster`.
     *
     * `mediaStatus` never fails, like `musicStatus` and for the same reason:
     * a house without Overseerr answers `available: false`, and the widget
     * simply hides its search box rather than erroring on mount.
     */
    async mediaStatus() {
      try {
        return await getJson('/api/media/status');
      } catch {
        return { available: false, version: '' };
      }
    },

    /** Overseerr fans a search out to TMDB, which can be slow on a cold hit. */
    mediaSearch: (query, { page = 1 } = {}) =>
      getJson('/api/media/search', { q: query, page }, 20_000),

    mediaRecent: (limit = 12) => getJson('/api/media/recent', { limit }),

    mediaRequest: (mediaType, mediaId, seasons = null) =>
      postJson('/api/media/request', {
        media_type: mediaType,
        media_id: mediaId,
        seasons,
      }),

    /** One level of a media_player's browse tree — how Plex is listed. */
    mediaBrowse: (entityId, contentId = null, contentType = null) =>
      getJson('/api/media/browse', {
        entity_id: entityId,
        media_content_id: contentId,
        media_content_type: contentType,
      }),

    /**
     * Watch-on-TV (#111 follow-on) — the orchestrated rooms and the chain.
     *
     * Targets never fail, like `mediaStatus`: a house with none configured
     * simply grows no "Watch on…" buttons. The watch call itself runs the
     * whole power → app → wait → play chain server-side, so its answer can
     * take `wait_seconds` (~25s) to arrive — the step log in the response is
     * what the card shows either way.
     */
    async mediaWatchTargets() {
      try {
        const body = await getJson('/api/media/watch/targets');
        return body?.targets ?? [];
      } catch {
        return [];
      }
    },

    mediaWatch: (target, mediaType, title, year = null) =>
      postJson('/api/media/watch', {
        target,
        media_type: mediaType,
        title,
        year,
      }),

    /**
     * Watch on this screen (#234): "Play here" answers with addresses under a
     * ticket (backend api/wallwatch.py), never Plex's own; the screen then
     * says what it is playing, so the house and Plex know.
     */
    mediaPlayHere: (mediaType, title, year = null) =>
      postJson('/api/media/here/play', { media_type: mediaType, title, year }, 20_000),

    /** YouTube's captions on this screen, on or off: kept on the screen's record (#240). */
    mediaHereYoutubeCaptions: (on) =>
      sendJson('PUT', '/api/media/here/youtube-captions', { on: Boolean(on) }),

    /** The viewer's subtitle choice for a playback: a track's id, or null for Off. */
    mediaHereSubtitles: (ticket, id) =>
      postJson(`/api/media/here/${encodeURIComponent(ticket)}/subtitles`, { id }, 20_000),

    /**
     * Whether a subtitle track being read out of a large film is whole yet
     * (`ready`), or still being read (`reading`); the page shows a part of it meanwhile.
     */
    mediaHereSubtitleState: (ticket, id) =>
      getJson(`/api/media/here/${encodeURIComponent(ticket)}/subtitles/${encodeURIComponent(id)}/state`),

    /** The viewer's audio track for a playback: one of the ticket's tracks. */
    mediaHereAudio: (ticket, id) =>
      postJson(`/api/media/here/${encodeURIComponent(ticket)}/audio`, { id }, 20_000),

    /**
     * YouTube on wall screens (#265, backend api/youtube.py). The status
     * never fails: a house with it off, or a screen that may not watch,
     * grows no YouTube part. Playing and searching say why they could not.
     */
    async youtubeStatus() {
      try {
        return await getJson('/api/media/youtube');
      } catch {
        return { on: false, search: false, screens: [], recent: [], here: false };
      }
    },
    youtubePlay: ({ url, screen = null, title = '', channel = '', live = false }) =>
      postJson('/api/media/youtube/play', { url, screen, title, channel, live }),
    youtubeSearch: (q, kind = 'video') => getJson('/api/media/youtube/search', { q, kind }, 12_000),
    youtubeClearRecent: () => sendJson('DELETE', '/api/media/youtube/recent'),

    async mediaHereState(state) {
      try {
        return await postJson('/api/media/here/state', state);
      } catch {
        return null;
      }
    },

    /**
     * The chain's live step ladder, polled while `mediaWatch` is in flight so
     * the card can animate the artifact's chain from real progress (§02:
     * "each step reports honestly — a spinner is not"). Never fails: a poll
     * that errors answers idle-and-empty, and the POST's final answer is the
     * authority either way.
     */
    async mediaWatchProgress(target) {
      try {
        return await getJson('/api/media/watch/progress', { target });
      } catch {
        return { running: false, ok: null, steps: [] };
      }
    },

    /**
     * Long-term statistics (FR-W-14) — one row an hour, kept for years, as
     * against history's raw state kept for days. A week of a sensor is 168
     * rows here and tens of thousands there.
     */
    getStatistics: (entityId, { hours = 24, period = 'hour', types = 'mean' } = {}) =>
      getJson('/api/ha/statistics', { entity_id: entityId, hours, period, types }),

    /**
     * The energy card's four numbers, computed server-side from HA's energy
     * dashboard config. `configured: false` is the common, honest answer for
     * a house that never set the energy dashboard up.
     */
    getEnergySummary: () => getJson('/api/ha/energy/summary'),

    /**
     * Calendars, to-do lists, and forecasts are service-backed rather than
     * state-backed — an entity's state carries only its next event, its item
     * count, or its current conditions.
     */
    async getCalendarEvents(entityIds, start, end) {
      // Dates normalize to ISO 8601 here, at the wire. Callers pass raw Date
      // objects (the ambient poll does), and letting URLSearchParams stringify
      // one produces 'Sun Aug 02 2026 …' — which the backend's
      // datetime.fromisoformat rejects with a 422, once per poll, forever.
      const iso = (value) => (value instanceof Date ? value.toISOString() : value);
      const data = await getJson('/api/ha/calendar', {
        entity_ids: entityIds.join(','),
        start: iso(start),
        end: iso(end),
      });
      return data.events ?? [];
    },

    /**
     * The calendar sheet's read: the events, each with its `uid` where it may
     * be changed, and `editable` — what this screen may do to each calendar
     * (`{ 'calendar.family': ['create', 'delete', 'update'] }`). The server
     * decides it from the calendar's own features and this screen's rights,
     * so the sheet offers exactly what would be accepted.
     */
    async getCalendarEditable(entityIds, start, end) {
      const iso = (value) => (value instanceof Date ? value.toISOString() : value);
      const data = await getJson('/api/ha/calendar', {
        entity_ids: entityIds.join(','),
        start: iso(start),
        end: iso(end),
        editable: true,
      });
      return { events: data.events ?? [], editable: data.editable ?? {} };
    },

    /** `{entity_id, summary, all_day, start, end, description, location}`. */
    createCalendarEvent: (event) => postJson('/api/ha/calendar/event', event),
    /** The same, with the event's `uid` (and `recurrence_id`: this occurrence;
     *  with `recurrence_range` "THISANDFUTURE", it and the following ones). */
    updateCalendarEvent: (event) => postJson('/api/ha/calendar/event/update', event),
    /** One occurrence, it and the following ones (`recurrence_range`), or with
     *  no `recurrence_id` the event and every repeat of it (#129). */
    deleteCalendarEvent: ({ entity_id, uid, recurrence_id = null, recurrence_range = null }) =>
      postJson('/api/ha/calendar/event/delete', { entity_id, uid, recurrence_id, ...(recurrence_range ? { recurrence_range } : {}) }),

    async getTodoItems(entityId) {
      const data = await getJson('/api/ha/todo', { entity_id: entityId });
      return data.items ?? [];
    },

    /** The list whole: `aisles` (the house's order) and each item's `aisle`
     *  when the list is grouped (it has had a meal's ingredients), else just
     *  `items` (backend groceries/store.py). */
    getTodoList: (entityId) => getJson('/api/ha/todo', { entity_id: entityId }),

    addTodoItem: (entityId, item) => postJson('/api/ha/todo/add', { entity_id: entityId, item }),

    updateTodoItem: (entityId, item, patch) =>
      postJson('/api/ha/todo/update', { entity_id: entityId, item, ...patch }),

    async getForecast(entityId, type = 'daily') {
      const data = await getJson('/api/ha/weather/forecast', {
        entity_id: entityId,
        forecast_type: type,
      });
      // Homeframe's own weather in this screen's units (#95).
      return screenForecast(data.forecast ?? [], data.units, data[FOLLOWS]);
    },

    /**
     * Type into the kiosk browser itself.
     *
     * The only way to reach a text field inside a cross-origin iframe — the
     * recipe site's search box — because synthetic key events do not cross a
     * frame boundary. The backend forwards this to the panel's agent, which
     * injects it through DevTools, at which point it is real input.
     */
    sendKeys: ({ text = null, key = null }) =>
      postJson('/api/panels/keyboard', { text, key }),
  };
}
