/**
 * Now Playing on a wall or a tablet (#128, pages/window.js): while music plays
 * in this screen's room, or on the tablet itself, a card above the tiles with
 * the cover, the track and the artist, how far through it is, previous,
 * play/pause, next, this room's volume and what is up next. It leaves when
 * nothing plays. A tap on the track opens the room's music (window-media.js).
 *
 * It is not a second player, and not a second pipeline. What plays comes from
 * the speakers' states the board already has; the queue and the session's
 * transport are music mode's (core/music-mode.js, the TVs' Now Playing reads
 * the same session); the line is the dock's timeline (runtime/nowplaying.js).
 * A phone has its mini player instead (window-phone-player.js).
 *
 * What it respects:
 * - **Who may control the music** (docs/PERMISSIONS.md, core/music-access.js):
 *   a screen with less than full control sees what plays and what is next, and
 *   gets no transport and no volume, as a TV does.
 * - **Home Assistant away**: a speaker's card grays and says why, and a press
 *   says the same (window-away.js). A music mode session is Homeframe's own
 *   and stays live.
 * - **Night and rest**: at night a paused track gives the card up at once
 *   rather than holding it, and the card is as dim as the rest of the glass;
 *   a resting screen shows no card.
 * - **A video on this screen itself** (#234, pages/wall-watch/player.js): a
 *   film or a YouTube video playing here is this screen's own playback and
 *   takes the card before any music (core/watching.js): its title, "This
 *   screen", how far through it is, play/pause and the volume, all asked of
 *   the player on this glass and never of Home Assistant. No previous, next
 *   or queue. A tap on the title brings the player back to full screen.
 * - **No Music Assistant**: no session and no queue, so no "up next"; the
 *   card still shows a Home Assistant speaker playing in the room. No
 *   speakers at all: nothing is drawn and nothing is asked of the server.
 * - **The screen's own switch** (#202, core/now-playing-pref.js): turned off
 *   in the admin, there is no card and no line at rest, and nothing is asked.
 *
 * Up next outside a session (#202): a Music Assistant speaker playing its own
 * queue has one to read too (backend music/upnext.py). The card asks for it
 * when the track changes and when somebody opens the list, never on a timer
 * (`createSpeakerQueue`).
 *
 * At rest (#202): the window is its own resting face (pages/window.js), and
 * the card gives way to one quiet line at the foot of the glass, the track
 * and who by, for as long as music plays in the room. Nothing at night,
 * nothing when nothing plays, nothing to press (`restWords`).
 */

// The card's own stylesheet, fetched with it: the start-up bundle carries
// neither (NFR-2, core/lazy.js).
import cardCssUrl from './window-nowplaying.css?url';
import { el, icon as iconEl, NAME, resolvePicture, setText } from '../core/dom.js';
import { isolate } from '../core/format.js';
import { haAway } from '../core/health.js';
import { loadCatalogs, t } from '../core/i18n.js';
import { ICONS } from '../core/icons.js';
import '../core/nowplaying-words.js';
import { motionProfile } from '../core/motion.js';
import { musicAccess, onMusicAccess } from '../core/music-access.js';
import { nowPlayingShown, onNowPlayingShown } from '../core/now-playing-pref.js';
import { getMusicMode, onMusicMode } from '../core/music-mode.js';
import { onUpNext } from '../core/up-next-signal.js';
import { setBackground } from '../core/picture-bg.js';
import { groupOf, isMusic, playerPhase } from '../core/playing.js';
import { createProgressDriver } from '../core/progress.js';
import { isResting, onRest, onWake } from '../core/rest.js';
import { getWatching, onWatching, watchingTimeline } from '../core/watching.js';
import { createSlider } from '../core/slider.js';
import { dockTimeline } from '../runtime/nowplaying.js';
import { createMusicModeController } from './music-mode/controller.js';
import { awayReason, houseGate } from './window-away.js';
import { roomName, sessionRoomFor, sourceFor } from './window-media.js';
import { optimistic } from './window-parts.js';


let styles = null;

/**
 * The card's stylesheet, linked once per document. Resolves when it is in
 * (or will not come: a card with plain looks beats no card).
 */
export function cardStyles(doc = document) {
  if (styles) return styles;
  const link = doc.createElement('link');
  link.rel = 'stylesheet';
  link.href = cardCssUrl;
  link.dataset.hdNowPlaying = '';
  styles = new Promise((resolve) => {
    link.addEventListener('load', resolve, { once: true });
    link.addEventListener('error', resolve, { once: true });
    setTimeout(resolve, 3000);
  });
  doc.head.append(link);
  return styles;
}

/** Tests only: no stylesheet ever loads there. */
export function _settleCardStyles() {
  styles = Promise.resolve();
}

/** A paused track keeps its card this long (to press play again), then lets it go. */
export const PAUSED_HOLD_MS = 10 * 60_000;

/** How many of the queue's next songs the card lists. */
export const UP_NEXT = 3;

// One id per card for its queue's list (aria-controls).
let cards = 0;

const idsOf = (list) => (Array.isArray(list) ? list : []).filter((id) => typeof id === 'string' && id.startsWith('media_player.'));
const unique = (list) => [...new Set(list.filter((id) => typeof id === 'string' && id))];

/** Music, not a TV's sound: `isMusic`, and not a soundbar's TV app ("com.sonos.tv"). */
const music = (state) => isMusic(state) && !/(^|[._])tv$/i.test(String(state?.attributes?.app_id ?? ''));

/**
 * Which player this screen's Now Playing follows, or null (no card).
 *
 * In order: the tablet itself while it plays (`own`); the room's speaker
 * (`here`, then each of `room`) while it plays, or the leader of a group it
 * is in; then the one this card showed until it was paused, for a while
 * (`kept`), never at night. Music elsewhere in the house is not this room's:
 * a wall is its room's screen, not the house's remote. A TV's sound is not
 * music (core/playing.js `isMusic`).
 *
 * @returns {{entity: string, here: string, own: boolean, playing: boolean} | null}
 */
export function followPlayer(states, {
  here = null, speakers = [], own = [], room = [], kept = null, night = false, now = Date.now(),
} = {}) {
  const live = states ?? {};
  const playing = (id) => Boolean(live[id]) && playerPhase(live[id]) === 'playing' && music(live[id]);

  const mine = unique(own).find(playing);
  if (mine) return { entity: mine, here: mine, own: true, playing: true };

  const known = unique([...speakers, ...room, ...own]);
  for (const anchor of unique([here, ...room])) {
    if (!live[anchor]) continue;
    const source = sourceFor(anchor, known.includes(anchor) ? known : [anchor, ...known], live);
    if (!source || !playing(source)) continue;
    // Playing somewhere this room is not part of: another room's music.
    if (source !== anchor && !groupOf(live[source], source).includes(anchor)) continue;
    return { entity: source, here: anchor, own: false, playing: true };
  }

  if (kept && !night && now - kept.since < PAUSED_HOLD_MS
    && playerPhase(live[kept.entity]) === 'paused' && music(live[kept.entity])) {
    return { entity: kept.entity, here: kept.here, own: Boolean(kept.own), playing: false };
  }
  return null;
}

/**
 * Whether the followed player is playing the music mode session's music: this
 * room is one of the session's, or the player shows the session's track.
 */
export function inSession(session, states, followed) {
  if (!session?.active || !session.now_playing || !followed) return false;
  if (sessionRoomFor(states?.[followed.here], followed.here, session)?.in) return true;
  const title = states?.[followed.entity]?.attributes?.media_title;
  return Boolean(title) && session.now_playing.title === title;
}

/**
 * The next few songs, when the source has a queue to read: music mode's
 * session, for a player that is playing it. Any other speaker has none (Home
 * Assistant reports no queue), and neither does a house without Music
 * Assistant: an empty list, and the card offers no "up next".
 */
export function upNext(session, bound, limit = UP_NEXT) {
  if (!bound || !session?.active) return [];
  const queue = session.queue ?? {};
  const items = Array.isArray(queue.items) ? queue.items : [];
  if (!Number.isInteger(queue.index) || queue.index < 0) return [];
  return items.slice(queue.index + 1, queue.index + 1 + limit)
    .filter((item) => item && (item.title || item.name))
    .map((item) => ({ id: String(item.id ?? item.uri ?? ''), title: item.title || item.name, artist: item.artist ?? '' }));
}

/**
 * What the card is, in one word each, from everything that decides it:
 * - `show`: `playing`, `paused` or `nothing` (no card);
 * - `controls`: `live`, `away` (Home Assistant is not answering: gray, with
 *   the reason) or `none` (this screen may not control the music).
 * `shown` is the screen's own switch (#202): off, there is no card.
 */
export function cardState({ followed = null, access = { level: 'full' }, away = false, bound = false, resting = false, shown = true } = {}) {
  if (!followed || resting || !shown) return { show: 'nothing', controls: 'none' };
  const show = followed.playing ? 'playing' : 'paused';
  if (access?.level !== 'full') return { show, controls: 'none' };
  // The session's transport goes to the music server, not through Home Assistant.
  if (away && !bound) return { show, controls: 'away' };
  return { show, controls: 'live' };
}

/**
 * This screen's own video (core/watching.js) as what the card follows, or
 * null. It has no entity: `local` is the player's own account and its controls.
 */
export function followWatching(watching) {
  if (!watching) return null;
  return { entity: null, here: null, own: true, local: watching, playing: watching.state !== 'paused' };
}

export { watchingTimeline };

/** The least time between two asks for one speaker's queue. */
export const QUEUE_ASK_GAP_MS = 5000;
/** How old a list may be before opening it asks again. */
export const QUEUE_FRESH_MS = 20_000;
/** While the list is open: how often it is asked again, in case a change was missed (#241). */
export const QUEUE_POLL_MS = 30_000;

/** A speaker of Music Assistant's (its Home Assistant integration says so). */
export const hasOwnQueue = (state) => 'mass_player_type' in (state?.attributes ?? {});

/**
 * The followed speaker's own queue, outside a music mode session (#202): the
 * next few songs of a Music Assistant player, asked of the server
 * (`api.musicUpNext`, backend music/upnext.py, which shares one answer between
 * the screens of a room).
 *
 * No timer while the list is closed. `want(entity, track)` asks when the speaker or its track is not
 * the one the list is for; `refresh()` asks again when somebody opens a list
 * that has grown old. Never two asks at once, and never two within
 * `QUEUE_ASK_GAP_MS`: a speaker whose title flaps cannot make a storm. A
 * failed ask is no queue, said once.
 *
 * A queue edited without a track change (#241): the server says so
 * (`poke(queueId)`, from its `up_next` frame), and a list that is open asks
 * every `QUEUE_POLL_MS` besides. An answer that lists the same songs as the
 * last one does not call `changed`, so nothing repaints.
 *
 * @param {(entity: string, limit: number) => Promise<object>} ask
 * @param {() => void} changed called when the list is in
 */
export function createSpeakerQueue(ask, changed, { limit = UP_NEXT, now = () => Date.now() } = {}) {
  let key = null;
  let entity = null;
  let track = '';
  let items = [];
  let askedAt = -Infinity;
  let asking = false;
  let again = false;
  let timer = null;
  let queueId = '';
  let askedOnce = false;
  let open = false;
  let poll = null;

  const sign = (list) => list.map((item) => `${item.id}|${item.title}|${item.artist}`).join('\n');

  function run() {
    asking = true;
    askedAt = now();
    const forKey = key;
    Promise.resolve().then(() => ask(entity, limit)).then((reply) => reply, () => null).then((reply) => {
      asking = false;
      if (forKey === key) {
        const list = Array.isArray(reply?.items) ? reply.items : [];
        queueId = String(reply?.queue_id ?? queueId);
        const before = sign(items);
        items = list
          .filter((item) => item && item.title)
          // An answer a moment behind the speaker still lists the song now playing.
          .filter((item, at) => !(at === 0 && track && item.title === track))
          .slice(0, limit)
          .map((item) => ({ id: String(item.id ?? ''), title: item.title, artist: item.artist ?? '' }));
        if (sign(items) !== before || !askedOnce) changed();
        askedOnce = true;
      }
      // The speaker moved on while this was out: once more, for where it is now.
      const more = again && key !== null && key !== forKey;
      again = false;
      if (more) soon();
    });
  }

  /** Ask as soon as the gap allows: at once, after the ask under way, or when the gap is over. */
  function soon() {
    if (asking) { again = true; return; }
    const wait = QUEUE_ASK_GAP_MS - (now() - askedAt);
    if (wait <= 0) { run(); return; }
    timer ??= setTimeout(() => {
      timer = null;
      if (key !== null && !asking) run();
    }, wait);
  }

  function startPoll() {
    if (poll || !open || key === null) return;
    poll = setInterval(() => { if (key !== null) soon(); }, QUEUE_POLL_MS);
  }

  function stopPoll() {
    clearInterval(poll);
    poll = null;
  }

  return {
    /** The server says this queue was edited: ask again, if it is the one listed. */
    poke(id) {
      if (key === null || (id && queueId && id !== queueId)) return;
      soon();
    },
    /** Whether somebody has the list open: only then is it asked again on a timer. */
    setOpen(on) {
      open = Boolean(on);
      if (open) startPoll();
      else stopPoll();
    },
    /** The list for this speaker's track; asks when it is another than before. */
    want(nextEntity, nextTrack) {
      const next = `${nextEntity}|${nextTrack}`;
      if (next === key) return;
      // Another speaker's list is not this one's; the same speaker's stays up until its next is in.
      if (nextEntity !== entity) items = [];
      key = next;
      entity = nextEntity;
      track = nextTrack;
      startPoll();
      soon();
    },
    /** Nothing followed that has a queue: forget the list, and ask nothing more. */
    drop() {
      clearTimeout(timer);
      timer = null;
      stopPoll();
      key = null;
      entity = null;
      track = '';
      items = [];
      queueId = '';
      askedOnce = false;
    },
    /** Somebody opened the list: ask again when it is old. */
    refresh() {
      if (key !== null && now() - askedAt >= QUEUE_FRESH_MS) soon();
    },
    get items() { return items; },
  };
}

/**
 * The resting screen's line (#202): the track and who by while music plays in
 * this screen's room, else null. Not a paused track, not this screen's own
 * video, not at night (a bedroom's glass stays dark), not with the screen's
 * switch off.
 */
export function restWords(states, followed, { resting = false, night = false, shown = true } = {}) {
  if (!resting || night || !shown || !followed?.playing || followed.local) return null;
  const a = states?.[followed.entity]?.attributes ?? {};
  if (!a.media_title) return null;
  return [a.media_title, a.media_artist || ''].filter(Boolean).map(isolate).join(' · ');
}

/** How long the glass takes to settle into its rest before the line is placed (window.css, .8s). */
export const REST_SETTLE_MS = 1000;

/** Whether two boxes on the glass share any of it. A box of no size shares nothing. */
export function boxesMeet(a, b) {
  if (!a || !b || !(a.width > 0) || !(b.width > 0) || !(a.height > 0) || !(b.height > 0)) return false;
  return a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom;
}

/** What the card says: the track, who by, and where it plays. */
export function cardWords(states, followed, session = null, bound = false) {
  if (followed.local) {
    return {
      title: followed.local.title || t('nowPlaying.untitled'),
      artist: '',
      where: t('nowPlaying.thisScreen'),
      picture: followed.local.poster || null,
    };
  }
  const st = states?.[followed.entity];
  const a = st?.attributes ?? {};
  const np = bound ? session?.now_playing : null;
  const members = groupOf(st, followed.entity);
  const rooms = followed.own
    ? [t('nowPlaying.thisTablet')]
    : (members.includes(followed.here) ? members : [followed.here]).map((id) => isolate(roomName(states?.[id], id)));
  return {
    title: a.media_title || np?.title || t('nowPlaying.untitled'),
    artist: a.media_artist || np?.artist || a.media_album_name || '',
    where: rooms.slice(0, 3).join(' · '),
    picture: a.entity_picture ? resolvePicture(followed.entity, a.entity_picture) : null,
  };
}

/** @param {object} w the window face's shared state (pages/window.js) */
export function createNowPlayingCard(w) {
  const canMode = typeof w.live?.api?.musicModeTransport === 'function';
  const controller = canMode
    ? createMusicModeController({ api: w.live.api, notify: (text) => w.showNote?.(text, 'warning') })
    : null;
  const call = (service, entity, serviceData = {}) =>
    w.live.callService?.('media_player', service, { target: { entity_id: entity }, serviceData });

  const art = el('span', { class: 'hd-win__now-art', attrs: { 'aria-hidden': 'true' }, children: [iconEl(ICONS.music)] });
  const title = el('b', { class: 'hd-win__now-title', attrs: { ...NAME } });
  const sub = el('span', { class: 'hd-win__now-sub' });
  const why = awayReason('hd-win__now-away');
  const fill = el('i');
  const line = el('span', { class: 'hd-win__now-line', attrs: { 'aria-hidden': 'true' }, children: [fill] });
  const open = el('button', {
    class: 'hd-win__now-open',
    attrs: { type: 'button', 'data-control': '', 'aria-haspopup': 'dialog' },
    children: [art, el('span', { class: 'hd-win__now-text', children: [title, sub, why, line] })],
    on: { click: () => (followed?.local ? followed.local.expand?.() : followed && w.openMedia?.(followed.here)) },
  });

  const button = (name, iconPath, run) => el('button', {
    class: ['hd-win__now-btn', `hd-win__now-btn--${name}`],
    attrs: { type: 'button', 'data-control': '' },
    children: [iconEl(iconPath, { size: 26 })],
    on: { click: run },
  });
  const prevBtn = button('previous', ICONS.previous, () => skip('previous'));
  const playBtn = button('play', ICONS.pause, () => toggle());
  const nextBtn = button('next', ICONS.next, () => skip('next'));
  const volume = createSlider({
    value: 0,
    label: t('nowPlaying.volume'),
    // On release only: a streamed drag would spend the screen's service budget.
    stream: false,
    onCommit: (value) => setVolume(value),
  });
  volume.root.classList.add('hd-win__now-volume');
  const transport = el('div', {
    class: 'hd-win__now-transport',
    attrs: { role: 'group' },
    children: [prevBtn, playBtn, nextBtn, volume.root],
  });

  const listId = `hd-now-next-${++cards}`;
  const queueTitle = el('b', { class: 'hd-win__now-next-title' });
  const list = el('ol', { class: 'hd-win__now-next-list' });
  const queue = el('div', { class: 'hd-win__now-next', attrs: { id: listId, hidden: '' }, children: [queueTitle, list] });
  const queueBtn = button('queue', ICONS.queue, () => setQueueOpen(queue.hidden));
  queueBtn.setAttribute('aria-controls', listId);
  queueBtn.setAttribute('aria-expanded', 'false');

  const bar = el('div', { class: 'hd-win__now-bar', children: [open, transport, queueBtn] });
  const root = el('div', {
    class: 'hd-win__now',
    attrs: { role: 'region', hidden: '' },
    children: [queue, bar],
  });
  // An anchor in the face's column that keeps the bar's room just above the
  // tiles (window-nowplaying.css): on a wall it comes out of the empty glass,
  // so the card arriving moves nothing; on a short glass the day's last lines
  // give way to it.
  const anchor = el('div', { class: 'hd-win__now-anchor', attrs: { hidden: '' }, children: [root] });
  // The resting screen's line (#202): at the foot of the glass, where the
  // tiles have faded (window-nowplaying.css). Scenery: nothing to press.
  const restText = el('span', { class: 'hd-win__now-rest-text', attrs: { ...NAME } });
  const rest = el('p', {
    class: 'hd-win__now-rest',
    attrs: { hidden: '' },
    children: [iconEl(ICONS.music, { size: 16 }), restText],
  });

  const driver = createProgressDriver({ fill, smooth: motionProfile().transforms });
  const hold = optimistic();
  let followed = null;
  let kept = null;
  let bound = false;
  let state = { show: 'nothing', controls: 'none' };
  let latest = null;
  let drawnIcon = null;
  let queueSignature = '';
  let moving = true;
  let restTimer = null;
  // The speaker's own queue, where the server can be asked for it (#202).
  const speakerQueue = typeof w.live?.api?.musicUpNext === 'function'
    ? createSpeakerQueue((entity, limit) => w.live.api.musicUpNext(entity, limit), () => paint())
    : null;

  // A speaker's card only: the session's transport does not need Home Assistant.
  const gate = houseGate(root, {
    reason: why,
    say: (text) => w.showNote?.(text, 'info'),
    needs: () => Boolean(followed) && !bound && !followed.local,
    skip: '.hd-win__now-btn--queue',
  });

  function setQueueOpen(on) {
    const shown = Boolean(on) && !queueBtn.hidden;
    queue.hidden = !shown;
    queueBtn.setAttribute('aria-expanded', String(shown));
    queueBtn.setAttribute('aria-label', t(shown ? 'nowPlaying.hideQueue' : 'nowPlaying.showQueue'));
    root.classList.toggle('has-next', shown);
    // A list somebody opens is read again when it has grown old.
    if (shown && !bound) speakerQueue?.refresh();
    speakerQueue?.setOpen(shown && !bound);
  }

  function toggle() {
    if (!followed || state.controls !== 'live') return;
    const wasPlaying = hold.shown(followed.playing);
    hold.press(!wasPlaying);
    paint();
    if (followed.local) followed.local.command?.(wasPlaying ? 'pause' : 'resume');
    else if (bound && controller) controller.toggle();
    else call('media_play_pause', followed.entity);
  }

  function skip(way) {
    if (!followed || followed.local || state.controls !== 'live') return;
    if (bound && controller) controller[way]();
    else call(way === 'next' ? 'media_next_track' : 'media_previous_track', followed.entity);
  }

  /** This room's own level: its row in the session, else its speaker. */
  function setVolume(value) {
    if (!followed || state.controls !== 'live') return;
    // This screen's own video: its player's volume (the screen's speaker).
    if (followed.local) { followed.local.command?.('volume', value); return; }
    const room = bound && controller ? sessionRoomFor(latest?.[followed.here], followed.here) : null;
    if (room?.in) controller.setVolume(value, room.id);
    else call('volume_set', followed.here, { volume_level: value / 100 });
  }

  /** The speaker's own queue is asked for while the card shows a Music Assistant speaker outside a session. */
  function wantSpeakerQueue(states) {
    if (!speakerQueue) return;
    const st = followed && !followed.local ? states[followed.entity] : null;
    if (!st || bound || !hasOwnQueue(st)) { speakerQueue.drop(); return; }
    const a = st.attributes ?? {};
    speakerQueue.want(followed.entity, String(a.media_title ?? ''));
  }

  /** The line at rest: drawn only where it stands clear of the clock and the day's lines. */
  function paintRest(states) {
    const said = restWords(states, followed, {
      resting: isResting(),
      night: w.root.classList.contains('is-night'),
      shown: nowPlayingShown(),
    });
    if (said === null) {
      if (!rest.hidden) rest.hidden = true;
      clearTimeout(restTimer);
      restTimer = null;
      return;
    }
    const changed = restText.textContent !== said;
    setText(restText, said);
    if (rest.hidden) {
      // Not drawn until the glass has settled into its rest (the clock moves,
      // window.css) and the line is seen to stand clear of it.
      rest.hidden = false;
      rest.classList.add('is-crowded');
      clearTimeout(restTimer);
      restTimer = setTimeout(clearOfTheGlance, REST_SETTLE_MS);
    } else if (changed && restTimer === null) {
      clearOfTheGlance();
    }
  }

  function clearOfTheGlance() {
    restTimer = null;
    if (rest.hidden || !rest.isConnected) return;
    // Measured as it would be drawn (`is-crowded` only hides it from view).
    const box = rest.getBoundingClientRect?.();
    const parts = w.root.querySelectorAll('.hd-win__glance > *');
    const crowded = [...parts].some((part) => boxesMeet(box, part.getBoundingClientRect?.()));
    rest.classList.toggle('is-crowded', crowded);
  }

  function paintQueue(session) {
    const items = bound ? upNext(session, bound) : (speakerQueue?.items ?? []);
    queueBtn.hidden = items.length === 0;
    if (!items.length) {
      if (!queue.hidden) setQueueOpen(false);
      queueSignature = '';
      return;
    }
    const signature = items.map((item) => `${item.id}|${item.title}|${item.artist}`).join('\n');
    if (signature === queueSignature) return;
    queueSignature = signature;
    setText(queueTitle, t('nowPlaying.upNext'));
    const scrolled = [queue.scrollTop ?? 0, list.scrollTop ?? 0];
    list.replaceChildren(...items.map((item) => el('li', {
      children: [
        el('b', { text: item.title, attrs: { ...NAME } }),
        item.artist ? el('span', { text: item.artist, attrs: { ...NAME } }) : null,
      ].filter(Boolean),
    })));
    // A list that changed while somebody reads it stays where they are.
    queue.scrollTop = scrolled[0];
    list.scrollTop = scrolled[1];
  }

  function paint(states = latest ?? w.live.states ?? {}) {
    latest = states;
    const session = getMusicMode();
    // Hello's `players` (backend api/panel_ws/hello.py): `own` is the tablet
    // itself where it is a speaker, `room` the media players in its room.
    const players = w.live?.players ?? {};
    if (followed?.playing && !followed.local) kept = { entity: followed.entity, here: followed.here, own: followed.own, since: Date.now() };
    // A video on this glass is this screen's own playback: before any music.
    followed = followWatching(getWatching()) ?? followPlayer(states, {
      here: w.roomSpeaker?.() ?? null,
      speakers: w.speakers?.() ?? [],
      own: idsOf(players.own),
      room: idsOf(players.room),
      kept,
      night: w.root.classList.contains('is-night'),
    });
    const local = followed?.local ?? null;
    bound = local ? false : inSession(session, states, followed);
    // The player on this glass answers by itself: Home Assistant away grays nothing.
    state = cardState({
      followed, access: musicAccess(), away: haAway(), bound: bound || Boolean(local), resting: isResting(), shown: nowPlayingShown(),
    });
    paintRest(states);

    const shown = state.show !== 'nothing';
    if (anchor.hidden === shown) {
      anchor.hidden = !shown;
      root.hidden = !shown;
      if (!shown) setQueueOpen(false);
    }
    // The line stands still while there is no card to draw it on.
    if (shown !== moving) {
      moving = shown;
      if (shown) driver.resume();
      else driver.pause();
    }
    if (!shown) {
      // Nothing is asked for a card nobody sees; the list is kept for the wake.
      if (!followed || !nowPlayingShown()) speakerQueue?.drop();
      return;
    }
    wantSpeakerQueue(states);

    gate.paint();
    const said = cardWords(states, followed, session, bound);
    setText(title, said.title);
    const paused = state.show === 'paused' ? t('nowPlaying.paused') : '';
    setText(sub, [paused, isolate(said.artist), said.where].filter(Boolean).join(' · '));
    root.setAttribute('aria-label', t('nowPlaying.label'));
    open.setAttribute('aria-label', local ? t('nowPlaying.openVideo', { title: isolate(said.title) }) : said.where
      ? t('nowPlaying.openIn', { title: isolate(said.title), where: said.where })
      : t('nowPlaying.open', { title: isolate(said.title) }));
    setBackground(art, said.picture);
    art.classList.toggle('has-art', Boolean(said.picture));

    const st = local ? null : states[followed.entity];
    const timeline = local ? watchingTimeline(local) : st ? dockTimeline(st, session) : null;
    line.hidden = timeline === null;
    driver.set(timeline);

    // Less than full control: what plays and what is next, and nothing to press.
    const may = state.controls !== 'none';
    transport.hidden = !may;
    root.classList.toggle('is-view-only', !may);
    if (may) {
      const playing = hold.shown(followed.playing);
      if (drawnIcon !== playing) {
        drawnIcon = playing;
        playBtn.replaceChildren(iconEl(playing ? ICONS.pause : ICONS.play, { size: 26 }));
      }
      playBtn.setAttribute('aria-label', t(playing ? 'nowPlaying.pause' : 'nowPlaying.play'));
      prevBtn.setAttribute('aria-label', t('nowPlaying.previous'));
      nextBtn.setAttribute('aria-label', t('nowPlaying.next'));
      transport.setAttribute('aria-label', t('nowPlaying.controls'));
      // A video has no previous or next.
      prevBtn.hidden = Boolean(local);
      nextBtn.hidden = Boolean(local);
      const level = local ? Number(local.volume) / 100 : states[followed.here]?.attributes?.volume_level;
      volume.root.hidden = typeof level !== 'number' || !Number.isFinite(level);
      if (!volume.root.hidden) volume.setValue(Math.round(level * 100));
      volume.root.setAttribute('aria-label', t('nowPlaying.volume'));
    }
    paintQueue(session);
    queueBtn.setAttribute('aria-label', t(queue.hidden ? 'nowPlaying.showQueue' : 'nowPlaying.hideQueue'));
  }

  // Escape closes what is up next, and gives the focus back to its button.
  root.addEventListener('keydown', (event) => {
    if (event.key !== 'Escape' || queue.hidden) return;
    event.stopPropagation();
    setQueueOpen(false);
    queueBtn.focus?.();
  });

  const repaint = () => paint();
  // The words of the language this screen speaks, when they are not English.
  loadCatalogs().then(repaint, () => {});
  const stops = [
    onMusicMode(repaint), onMusicAccess(repaint), onRest(repaint), onWake(repaint), onWatching(repaint),
    onNowPlayingShown(repaint),
    onUpNext((id) => { if (!bound) speakerQueue?.poke(id); }),
  ];
  w.awayPainters?.add(repaint);

  return {
    root: anchor,
    card: root,
    /** The resting screen's line (#202). */
    rest,
    paint,
    /** What the card is about now: `{entity, here, own, playing}` or null. */
    get followed() { return followed; },
    get state() { return state; },
    destroy() {
      for (const stop of stops) stop?.();
      w.awayPainters?.delete(repaint);
      controller?.destroy?.();
      driver.destroy();
      clearTimeout(restTimer);
      speakerQueue?.drop();
      rest.remove();
    },
  };
}

/**
 * Put the card on a window face, above its tiles (pages/window-playing.js).
 * Null where the face has no tiles of its own to stand above.
 */
export function mountCard(w) {
  if (w.tilesNode?.parentNode !== w.root) return null;
  const card = createNowPlayingCard(w);
  w.nowPlayingCard = card;
  w.root.insertBefore(card.root, w.tilesNode);
  w.root.append(card.rest);
  card.paint(w.live.states);
  return card;
}
