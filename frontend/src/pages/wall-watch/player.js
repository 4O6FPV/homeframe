/**
 * The wall screen's own player (#234): a film from Plex or a YouTube video,
 * on this glass. Loaded on demand and only where the screen may watch
 * (runtime/wall-watch.js).
 *
 * - **Plex** is a native `<video>`: the file itself where the browser plays
 *   it, else Plex's converted stream (HLS), both from this server under the
 *   playback's ticket (backend api/wallwatch.py). No player library: where
 *   the browser cannot play HLS itself, a file that needs converting says so.
 * - **YouTube** is YouTube's official embedded player in an `<iframe>` on the
 *   privacy-enhanced host, driven by the IFrame Player API's own messages.
 *   Its controls and its ads are YouTube's and are left alone: this page's
 *   bar sits below the frame, never over it. The frame is sandboxed without
 *   top-navigation or pop-ups, so nothing in it can take the kiosk elsewhere.
 * - **Never a black screen.** A playback that has not started in
 *   `START_TIMEOUT_MS`, or fails, says why and closes itself; one that ends
 *   closes itself.
 * - **House moments.** A call or the doorbell (core/intercom.js), the door's
 *   camera while it stays up on the screen that answered (runtime/intercom.js)
 *   and a ringing alarm pause it and shrink it to its corner so their card is
 *   seen, and it carries on after; talking to a camera from this screen
 *   (runtime/camera-talk.js) pauses it; a new alert ducks the sound for a few
 *   seconds; a resting screen pauses it. The wall's voice assistant lowers
 *   everything the browser plays while it listens (agent av.py `duck`), this
 *   included.
 * - **One volume.** Where the screen has a speaker of its own
 *   (docs/help/wall-screen-sound.md), the player's volume is that speaker's
 *   level, the one the board's Volume sheet and the admin set: it reads it,
 *   sets it, and follows a change made in the sheet or the admin. Elsewhere it is the
 *   player's own, starting at the screen's "Starting volume".
 * - **Subtitles.** A film's subtitle files that the server passes on
 *   (backend media/wallwatch.py `subtitle_tracks`) are `<track>`s, with one
 *   on/off button. YouTube's are its own player's.
 * - **Now Playing.** What plays here is published (core/watching.js), and the
 *   board's Now Playing card draws it like any other playback.
 */

import sheetUrl from './player.css?url';
import { onAlerts } from '../../core/alerts.js';
import { el, icon as iconEl } from '../../core/dom.js';
import { loadCatalogs, registerCatalog, registerCatalogLoaders, t } from '../../core/i18n.js';
import { ICONS } from '../../core/icons.js';
import { getIntercom, isActive, onIntercom } from '../../core/intercom.js';
import { lazySheet } from '../../core/lazy.js';
import { onRest } from '../../core/rest.js';
import { getWatching, setWatching } from '../../core/watching.js';
import words from '../../i18n/en/wallwatch.json';

registerCatalog('en', words);
registerCatalogLoaders(import.meta.glob(['../../i18n/*/wallwatch.json', '!../../i18n/en/**'], { import: 'default' }));

/** The player's stylesheet and words, in before the first open. */
export function styles() {
  return Promise.all([lazySheet(sheetUrl), loadCatalogs()]);
}

export const YOUTUBE_ORIGIN = 'https://www.youtube-nocookie.com';
/** Nothing playing this long after opening: say so and close. */
export const START_TIMEOUT_MS = 25_000;
/** How long a failure's words stay before the player closes itself. */
export const FAILED_CLOSE_MS = 12_000;
/** The controls step back out of the picture after this long without a touch. */
export const QUIET_MS = 4000;
export const REPORT_MS = 10_000;
const KEEP_AWAKE_MS = 30_000;
export const DUCK_MS = 8000;
const DUCK_TO = 0.25;
const BACK_S = 10;
const FORWARD_S = 30;
const ALARM_EVENT = 'homeframe-alarm';
/** The door's camera is up on this screen, answered here (runtime/intercom.js). */
export const DOOR_WATCH_EVENT = 'homeframe-door-watch';
/** Somebody is talking to a camera from this screen (runtime/camera-talk.js). */
export const TALK_EVENT = 'homeframe-camera-talk';
/** The board's Volume sheet set the wall's levels (pages/window-sound.js). */
export const WALL_SOUND_EVENT = 'homeframe-wall-sound';
/** A dragged volume is sent to the screen's speaker once it has stood this long. */
export const SPEAKER_SEND_MS = 400;
/** Published again when the position is this far (seconds) from where it was moving to. */
const DRIFT_S = 1.5;
/* The player's own words for what it is doing, reported to the server
 * (backend api/wallwatch.py). Not a Home Assistant state: core/playing.js
 * is where a house's player is read. */
const PLAYING = 'playing';
const LOADING = 'loading';
const HLS_TYPE = 'application/vnd.apple.mpegurl';

const clampLevel = (value) => Math.max(0, Math.min(100, Math.round(Number(value) || 0)));

/** 0:07, 12:34, 1:02:03. */
export function clock(seconds) {
  const whole = Math.max(0, Math.floor(Number(seconds) || 0));
  const h = Math.floor(whole / 3600);
  const m = Math.floor((whole % 3600) / 60);
  const s = String(whole % 60).padStart(2, '0');
  return h ? `${h}:${String(m).padStart(2, '0')}:${s}` : `${m}:${s}`;
}

/** The embed's address: the privacy-enhanced host, the video's id and nothing of the link's. */
export function youtubeEmbedUrl(videoId, { start = 0, origin = globalThis.location?.origin ?? '' } = {}) {
  if (!/^[A-Za-z0-9_-]{11}$/.test(String(videoId))) return null;
  const query = new URLSearchParams({
    enablejsapi: '1', autoplay: '1', playsinline: '1', rel: '0', fs: '0', origin,
  });
  if (start > 0) query.set('start', String(Math.floor(start)));
  return `${YOUTUBE_ORIGIN}/embed/${videoId}?${query}`;
}

/**
 * Play a title that is on Plex here (the Watch page's "This screen",
 * widgets/media-center.js): asks the server for the title's ticket and opens
 * the player on it. Resolves true once it is on the glass.
 *
 * @param {object} item the card's title (`title`, `year`, `media_type`)
 * @param {object} hooks `api`, `play(answer)`, `status` (the card's status line), `notify`
 */
export async function playTitle(item, { api, play, status, notify }) {
  if (status) { delete status.dataset.tone; status.textContent = ''; }
  try {
    const year = Number.parseInt(item.year, 10);
    const answer = await api.mediaPlayHere(item.media_type, item.title, Number.isFinite(year) ? year : null);
    return await play(answer);
  } catch (error) {
    // A Kid or Guest screen is refused in its own words ("Ask an adult",
    // "Not TV time right now"): said calmly, as a TV's refusal is.
    if (error?.code === 'not_permitted') notify?.(error.message, 'info');
    else if (status) {
      status.dataset.tone = 'error';
      status.textContent = error?.code === 'not_found'
        ? t('wallWatch.notInPlex', { title: item.title })
        : t('wallWatch.couldNotStart');
    }
    return false;
  }
}

/* --- the two engines: one small interface over <video> and the embed ------- */

function videoEngine(item, { onChange, onEnded, onFailed }) {
  const video = el('video', { class: 'hd-watch__video', attrs: { playsinline: '', preload: 'auto' } });
  if (item.poster) video.poster = item.poster;
  const playsHls = () => Boolean(video.canPlayType?.(HLS_TYPE));
  // The film's subtitle files, as the server passes them on. One shows at a
  // time: the one Plex has selected, else the first.
  const tracks = (Array.isArray(item.subtitles) ? item.subtitles : [])
    .filter((entry) => entry && typeof entry.src === 'string' && entry.src)
    .map((entry) => {
      const attrs = { kind: 'subtitles', src: entry.src, label: String(entry.label ?? '') };
      if (entry.lang) attrs.srclang = String(entry.lang);
      const node = el('track', { attrs });
      video.append(node);
      return { node, on: Boolean(entry.on) };
    });
  const chosen = tracks.find((track) => track.on) ?? tracks[0] ?? null;
  let captions = false;
  const setCaptions = (on) => {
    captions = Boolean(on) && chosen !== null;
    for (const track of tracks) {
      // `disabled` is not fetched at all; `showing` fetches and draws it.
      const mode = captions && track === chosen ? 'showing' : 'disabled';
      track.node.dataset.mode = mode;
      if (track.node.track) track.node.track.mode = mode;
    }
  };
  setCaptions(tracks.some((track) => track.on));
  let usedFallback = false;
  let resumeAt = (Number(item.resume_ms) || 0) / 1000;
  // The film's own length, as the server read it from Plex.
  const filmLength = (Number(item.duration_ms) || 0) / 1000;
  // Plex's converted stream (HLS) is the whole film from its start, so the
  // video's own time is the film's time. Its length is the film's, not what
  // the stream says: while Plex is still converting, a stream can report
  // only as much as is converted so far.
  const converted = () => Boolean(item.hls) || usedFallback;

  const start = (src) => {
    video.src = src;
    video.play?.()?.catch?.(() => {});
  };
  video.addEventListener('loadedmetadata', () => {
    if (resumeAt > 0) { video.currentTime = resumeAt; resumeAt = 0; }
  });
  for (const name of ['playing', 'pause', 'waiting', 'timeupdate', 'volumechange', 'durationchange', 'seeked']) {
    video.addEventListener(name, () => onChange());
  }
  video.addEventListener('ended', () => onEnded());
  video.addEventListener('error', () => {
    // The file the browser refused after all: Plex's converted stream, from
    // where it had got to, where this browser plays one.
    if (item.fallback && !usedFallback && playsHls()) {
      usedFallback = true;
      resumeAt = video.currentTime || resumeAt;
      start(item.fallback);
      return;
    }
    onFailed(item.hls || usedFallback || item.fallback ? 'convert' : 'file');
  });

  return {
    node: video,
    begin() {
      if (item.hls && !playsHls()) { onFailed('convert'); return; }
      start(item.src);
    },
    state: () => (video.ended ? 'idle' : video.paused ? 'paused' : video.readyState < 3 ? LOADING : PLAYING),
    position: () => video.currentTime || 0,
    duration: () => (!(converted() && filmLength) && Number.isFinite(video.duration) && video.duration > 0 ? video.duration : filmLength),
    title: () => item.title ?? '',
    play: () => video.play?.()?.catch?.(() => {}),
    pause: () => video.pause?.(),
    seek: (seconds) => {
      // Before the video knows its length, where to start is the seek.
      if (!video.readyState) resumeAt = seconds;
      video.currentTime = seconds;
    },
    volume: () => video.volume,
    setVolume: (level) => { video.volume = level; },
    muted: () => video.muted,
    setMuted: (muted) => { video.muted = muted; },
    captions: () => ({ available: chosen !== null, on: captions }),
    setCaptions,
    destroy() { video.pause?.(); video.removeAttribute('src'); video.load?.(); },
  };
}

function youtubeEngine(item, { onChange, onEnded, onFailed, target = globalThis }) {
  const src = youtubeEmbedUrl(item.video_id, { start: Number(item.start_s) || 0 });
  const frame = el('iframe', { class: 'hd-watch__frame' });
  frame.setAttribute('title', t('wallWatch.youtubeFrame'));
  // Scripts and its own origin (the player needs both), and nothing that
  // could leave: no top-navigation, no pop-ups, no forms, no downloads.
  frame.setAttribute('sandbox', 'allow-scripts allow-same-origin allow-presentation');
  frame.setAttribute('allow', 'autoplay; encrypted-media; picture-in-picture');
  frame.setAttribute('referrerpolicy', 'strict-origin-when-cross-origin');
  const info = { playerState: -1, currentTime: 0, duration: 0, volume: 100, muted: false, title: '' };
  let heard = false;
  let listening = null;

  const post = (message) => {
    try {
      frame.contentWindow?.postMessage(JSON.stringify({ id: 1, channel: 'widget', ...message }), YOUTUBE_ORIGIN);
    } catch { /* not loaded yet */ }
  };
  const call = (func, ...args) => post({ event: 'command', func, args });
  const onMessage = (event) => {
    if (event.origin !== YOUTUBE_ORIGIN || event.source !== frame.contentWindow) return;
    let data;
    try { data = typeof event.data === 'string' ? JSON.parse(event.data) : event.data; } catch { return; }
    if (!data || typeof data !== 'object') return;
    if (!heard) {
      heard = true;
      clearInterval(listening);
      call('addEventListener', 'onStateChange');
      call('addEventListener', 'onError');
    }
    if (data.event === 'onError') { onFailed('youtube'); return; }
    if (data.event === 'onStateChange' && typeof data.info === 'number') info.playerState = data.info;
    if ((data.event === 'infoDelivery' || data.event === 'initialDelivery') && data.info && typeof data.info === 'object') {
      for (const key of ['playerState', 'currentTime', 'duration', 'volume', 'muted']) {
        if (data.info[key] !== undefined && data.info[key] !== null) info[key] = data.info[key];
      }
      if (data.info.videoData?.title) info.title = String(data.info.videoData.title);
    }
    if (info.playerState === 0) { onEnded(); return; }
    onChange();
  };

  return {
    node: frame,
    begin() {
      if (!src) { onFailed('youtube'); return; }
      target.addEventListener('message', onMessage);
      frame.addEventListener('load', () => {
        // The API's handshake: the embed starts reporting once it hears this.
        listening = setInterval(() => post({ event: 'listening' }), 500);
        post({ event: 'listening' });
      });
      frame.src = src;
    },
    state: () => ({ 1: PLAYING, 2: 'paused', 3: LOADING, 0: 'idle' }[info.playerState] ?? (heard ? 'paused' : LOADING)),
    position: () => Number(info.currentTime) || 0,
    duration: () => Number(info.duration) || 0,
    title: () => info.title || t('wallWatch.youtubeTitle'),
    play: () => call('playVideo'),
    pause: () => call('pauseVideo'),
    seek: (seconds) => { info.currentTime = seconds; call('seekTo', seconds, true); },
    volume: () => (Number(info.volume) || 0) / 100,
    setVolume: (level) => { info.volume = Math.round(level * 100); call('setVolume', info.volume); },
    muted: () => Boolean(info.muted),
    setMuted: (muted) => { info.muted = muted; call(muted ? 'mute' : 'unMute'); },
    destroy() {
      clearInterval(listening);
      target.removeEventListener('message', onMessage);
      call('stopVideo');
      frame.removeAttribute('src');
    },
  };
}

/* --- the player -------------------------------------------------------------- */

/**
 * Open the player over the board.
 *
 * @param {object} item a Plex ticket's answer (`kind: 'plex'`) or `{ kind: 'youtube', video_id, start_s }`
 * @param {object} deps `api`, `volume` (0-100, where the screen has no speaker
 *   level of its own), `speaker` (`{ level, set(level) }`: the screen's own
 *   speaker level, 0-100, and how to set it), `keepAwake()`, `onClose(player)`, `root`
 * @returns {{ close: Function, command: Function, node: HTMLElement }}
 */
export function openPlayer(item, { api, volume = 40, speaker = null, keepAwake, onClose, root = document.body } = {}) {
  const youtube = item.kind === 'youtube';
  let closed = false;
  let started = false;
  let failed = false;
  let ended = false;
  let mode = 'full';
  // Paused for a moment of the house's (a call, an alarm), to carry on after.
  const held = new Set();
  let resumeAfterHold = false;
  let modeBeforeHold = null;
  let ducked = null;
  // The screen's own speaker level (0-100) where it has one: the one volume.
  let house = speaker && Number.isFinite(Number(speaker.level)) ? clampLevel(speaker.level) : null;
  let houseTimer = null;
  // The level last known to be the speaker's: where the slider returns if a send fails.
  let houseSaved = house;
  let lastState = '';
  const timers = new Set();
  const later = (fn, ms) => { const id = setTimeout(() => { timers.delete(id); fn(); }, ms); timers.add(id); return id; };
  const cleanups = [];

  const button = (key, path, onPress, extra = {}) => {
    const node = el('button', { class: ['hd-watch__btn', extra.class], attrs: { type: 'button', 'aria-label': t(key) } });
    if (path) node.append(iconEl(path, { size: 28 }));
    if (extra.text) node.append(el('span', { text: extra.text }));
    node.addEventListener('click', (event) => { event.stopPropagation(); onPress(); wake(); });
    return node;
  };

  const title = el('div', { class: 'hd-watch__title', attrs: { dir: 'auto' } });
  const message = el('div', { class: 'hd-watch__message', attrs: { role: 'status' } });
  const stage = el('div', { class: 'hd-watch__stage' });
  const playBtn = button('wallWatch.play', ICONS.play, () => toggle(), { class: 'hd-watch__btn--play' });
  const backBtn = button('wallWatch.back', null, () => seekBy(-BACK_S), { text: `−${BACK_S}` });
  const forwardBtn = button('wallWatch.forward', null, () => seekBy(FORWARD_S), { text: `+${FORWARD_S}` });
  const seek = el('input', { class: 'hd-watch__seek', attrs: { type: 'range', min: '0', max: '1000', value: '0', step: '1', 'aria-label': t('wallWatch.seek') } });
  const time = el('span', { class: 'hd-watch__time' });
  const ccBtn = button('wallWatch.subtitles', null, () => setCaptions(!engine.captions?.()?.on), { text: 'CC', class: 'hd-watch__btn--cc' });
  ccBtn.hidden = true;
  const muteBtn = button('wallWatch.mute', ICONS.volumeHigh, () => setMuted(!engine.muted()));
  const level = el('input', { class: 'hd-watch__volume', attrs: { type: 'range', min: '0', max: '100', value: String(volume), step: '1', 'aria-label': t('wallWatch.volume') } });
  const sizeBtn = button('wallWatch.shrink', ICONS.chevronDown, () => setMode(mode === 'full' ? 'mini' : 'full'));
  const closeBtn = button('wallWatch.close', ICONS.close, () => close());
  const bar = el('div', {
    class: 'hd-watch__bar',
    children: [backBtn, playBtn, forwardBtn, time, seek, ccBtn, muteBtn, level, sizeBtn, closeBtn],
  });
  const node = el('div', {
    class: ['hd-watch', youtube ? 'hd-watch--youtube' : 'hd-watch--video'],
    attrs: { role: 'dialog', 'aria-label': t('wallWatch.label') },
    dataset: { mode, state: LOADING },
    children: [stage, title, message, bar],
  });

  const engine = (youtube ? youtubeEngine : videoEngine)(item, {
    onChange: () => paint(),
    onEnded: () => { ended = true; close(); },
    onFailed: (why) => fail(why),
  });
  stage.append(engine.node);

  /* --- controls ---------------------------------------------------------- */

  let seeking = false;
  seek.addEventListener('input', () => { seeking = true; time.textContent = stamp((seek.value / 1000) * engine.duration()); wake(); });
  seek.addEventListener('change', () => { engine.seek((seek.value / 1000) * engine.duration()); seeking = false; report(); });
  level.addEventListener('input', () => { setVolume(Number(level.value) / 100); wake(); });
  for (const input of [seek, level]) input.addEventListener('click', (event) => event.stopPropagation());

  const stamp = (at) => `${clock(at)} / ${clock(engine.duration())}`;

  /** Playing, or about to (still loading): what Pause acts on. */
  const running = () => [PLAYING, LOADING].includes(engine.state());

  function toggle() {
    if (running()) pause();
    else play();
  }
  function play() { resumeAfterHold = false; engine.play(); }
  function pause() { resumeAfterHold = false; engine.pause(); }
  function seekBy(delta) { seekTo(engine.position() + delta); }
  function seekTo(seconds) {
    const length = engine.duration();
    engine.seek(Math.max(0, length ? Math.min(seconds, length - 1) : seconds));
    report();
  }
  /** How loud it is, 0 to 1: the screen's speaker where it has one, else the player's own. */
  const loudness = () => (house !== null ? house / 100 : (ducked ?? engine.volume()));
  function setVolume(to) {
    const next = Math.max(0, Math.min(1, to));
    if (house !== null) {
      // The screen's speaker, as the Volume sheet sets it: once the drag stands.
      house = clampLevel(next * 100);
      clearTimeout(houseTimer);
      houseTimer = setTimeout(sendHouse, SPEAKER_SEND_MS);
    } else if (ducked !== null) ducked = next; // set under a duck: where it returns to
    else engine.setVolume(next);
    if (next > 0 && engine.muted()) engine.setMuted(false);
    paint();
  }
  function sendHouse() {
    houseTimer = null;
    if (house === null) return;
    const sent = house;
    Promise.resolve()
      .then(() => speaker?.set?.(sent))
      .then(() => { houseSaved = sent; }, () => {
        // Not saved: the speaker is where it was, and the slider says so.
        if (closed || houseTimer !== null || house !== sent) return;
        house = houseSaved;
        paint();
      });
  }
  /** The screen's speaker was set somewhere else (the board's Volume sheet,
   *  the admin): the slider is that level. Not under a drag of its own. */
  function followSpeaker(level) {
    if (house === null || level == null || !Number.isFinite(Number(level)) || houseTimer !== null) return;
    house = clampLevel(level);
    houseSaved = house;
    paint();
  }
  function setMuted(muted) { engine.setMuted(muted); paint(); }
  function setCaptions(on) { engine.setCaptions?.(on); paint(); }

  function setMode(next) {
    mode = next;
    node.dataset.mode = mode;
    sizeBtn.setAttribute('aria-label', t(mode === 'full' ? 'wallWatch.shrink' : 'wallWatch.expand'));
    sizeBtn.replaceChildren(iconEl(mode === 'full' ? ICONS.chevronDown : ICONS.chevronUp, { size: 28 }));
    if (!closed && !failed) publish(engine.state());
    wake();
  }

  /* The controls leave the picture while it plays untouched; a touch brings
   * them back. Never for YouTube: its bar is below the frame, not over it. */
  let quietTimer = null;
  function wake() {
    node.classList.remove('is-quiet');
    clearTimeout(quietTimer);
    if (youtube || failed) return;
    quietTimer = setTimeout(() => {
      if (engine.state() === PLAYING && mode === 'full') node.classList.add('is-quiet');
    }, QUIET_MS);
  }
  stage.addEventListener('click', () => {
    if (youtube) return;
    if (mode === 'mini') { setMode('full'); return; }
    if (node.classList.contains('is-quiet')) wake();
    else { toggle(); wake(); }
  });

  function paint() {
    if (closed || failed) return;
    const state = engine.state();
    if (state === PLAYING && !started) { started = true; message.textContent = ''; wake(); }
    node.dataset.state = state;
    title.textContent = engine.title();
    const playing = running();
    playBtn.setAttribute('aria-label', t(playing ? 'wallWatch.pause' : 'wallWatch.play'));
    playBtn.replaceChildren(iconEl(playing ? ICONS.pause : ICONS.play, { size: 28 }));
    const length = engine.duration();
    if (!seeking) {
      seek.value = String(length ? Math.round((engine.position() / length) * 1000) : 0);
      time.textContent = stamp(engine.position());
    }
    seek.disabled = !length;
    const silent = engine.muted() || loudness() === 0;
    muteBtn.setAttribute('aria-label', t(silent ? 'wallWatch.unmute' : 'wallWatch.mute'));
    muteBtn.replaceChildren(iconEl(silent ? ICONS.volumeOff : ICONS.volumeHigh, { size: 28 }));
    level.value = String(Math.round(loudness() * 100));
    const captions = engine.captions?.() ?? { available: false, on: false };
    ccBtn.hidden = !captions.available;
    ccBtn.setAttribute('aria-pressed', String(captions.on));
    if (!started) message.textContent = t('wallWatch.starting');
    publish(state);
    if (state !== lastState) { lastState = state; report(); }
  }

  /* --- telling the board (core/watching.js): the Now Playing card draws it --- */

  let published = null;
  function publish(state) {
    const position = Math.max(0, engine.position());
    const next = {
      kind: youtube ? 'youtube' : 'plex',
      title: String(engine.title() ?? ''),
      poster: item.poster ?? null,
      state,
      playing: state === PLAYING,
      position,
      duration: Math.max(0, engine.duration()),
      atMs: Date.now(),
      volume: Math.round(loudness() * 100),
      muted: engine.muted(),
      mode,
      command,
      expand: () => setMode('full'),
    };
    if (published) {
      const expected = published.position + (published.playing ? (next.atMs - published.atMs) / 1000 : 0);
      const same = ['title', 'state', 'duration', 'volume', 'muted', 'mode'].every((key) => published[key] === next[key]);
      if (same && Math.abs(position - expected) <= DRIFT_S) return;
    }
    published = next;
    setWatching(next);
  }
  function unpublish() {
    if (published && getWatching() === published) setWatching(null);
    published = null;
  }

  /* --- telling the house -------------------------------------------------------- */

  function report(final = false) {
    const state = final ? 'idle' : engine.state();
    return api?.mediaHereState?.({
      kind: youtube ? 'youtube' : 'plex',
      state: failed ? 'idle' : state,
      title: String(engine.title() ?? '').slice(0, 200),
      position_s: Math.max(0, engine.position()),
      duration_s: Math.max(0, engine.duration()),
      volume: Math.round(loudness() * 100),
      muted: engine.muted(),
      ticket: item.ticket ?? null,
      ended: final && ended,
    });
  }
  const reporting = setInterval(() => { if (!failed) report(); }, REPORT_MS);
  const waking = setInterval(() => { if (engine.state() === PLAYING) keepAwake?.(); }, KEEP_AWAKE_MS);

  /* --- it failed: say so, then go ------------------------------------------------ */

  function fail(why) {
    if (closed || failed) return;
    failed = true;
    node.dataset.state = 'failed';
    node.classList.remove('is-quiet');
    engine.pause?.();
    unpublish();
    stage.hidden = true;
    message.textContent = t({
      convert: 'wallWatch.failedConvert',
      youtube: 'wallWatch.failedYoutube',
      timeout: youtube ? 'wallWatch.failedYoutubeTimeout' : 'wallWatch.failedTimeout',
    }[why] ?? 'wallWatch.failedFile');
    later(() => close(), FAILED_CLOSE_MS);
  }
  later(() => { if (!started) fail('timeout'); }, START_TIMEOUT_MS);

  /* --- the house's moments ---------------------------------------------------------- */

  function hold(reason) {
    if (held.has(reason)) return;
    if (!held.size) {
      resumeAfterHold = running();
      modeBeforeHold = mode;
      engine.pause();
      // Out of the way: the call's or the alarm's own card is what is shown.
      if (mode === 'full') setMode('mini');
    }
    held.add(reason);
  }
  function release(reason) {
    if (!held.delete(reason) || held.size) return;
    if (modeBeforeHold === 'full' && mode === 'mini') setMode('full');
    if (resumeAfterHold) engine.play();
    resumeAfterHold = false;
  }
  cleanups.push(onIntercom((now) => {
    if (isActive(now?.call)) { hold('call'); return; }
    // After everything else that heard the call end: a door answered here
    // says "its camera is up" in the same turn (below), and the film must
    // not start and stop again in between.
    queueMicrotask(() => { if (!closed && !isActive(getIntercom().call)) release('call'); });
  }));
  // A ringing alarm. The door answered here: its camera (and Talk) stays up
  // until Done, and the film waits for that too, not only for the ring.
  // Somebody talking to a camera from this screen (runtime/camera-talk.js):
  // the microphone is open, and the camera would hear the film.
  for (const [name, key] of [[ALARM_EVENT, 'ringing'], [DOOR_WATCH_EVENT, 'watching'], [TALK_EVENT, 'talking']]) {
    const heard = (event) => (event?.detail?.[key] ? hold(name) : release(name));
    globalThis.addEventListener?.(name, heard);
    cleanups.push(() => globalThis.removeEventListener?.(name, heard));
  }
  // The Volume sheet moved the screen's speaker: the player's volume is that.
  const onWallSound = (event) => followSpeaker(event?.detail?.speaker?.volume);
  globalThis.addEventListener?.(WALL_SOUND_EVENT, onWallSound);
  cleanups.push(() => globalThis.removeEventListener?.(WALL_SOUND_EVENT, onWallSound));
  // A resting screen is nobody watching: it stops there, and does not start
  // again by itself when the screen wakes.
  cleanups.push(onRest(() => pause()));
  // A new alert (a timer going off, a door left open) is heard over it.
  let known = null;
  cleanups.push(onAlerts((alerts) => {
    const ids = new Set((alerts ?? []).map((alert) => alert?.id));
    const fresh = known !== null && [...ids].some((id) => !known.has(id));
    known = ids;
    if (!fresh || closed) return;
    if (ducked === null) { ducked = engine.volume(); engine.setVolume(ducked * DUCK_TO); }
    later(() => {
      if (ducked === null || closed) return;
      engine.setVolume(ducked);
      ducked = null;
      paint();
    }, DUCK_MS);
  }));

  /* --- the keyboard ------------------------------------------------------------------ */

  const onKey = (event) => {
    if (closed || event.defaultPrevented || event.ctrlKey || event.metaKey || event.altKey) return;
    const typing = event.target?.closest?.('input:not([type="range"]), textarea, [contenteditable="true"]');
    if (typing) return;
    // Shrunk to its corner the board has the keys, but for Escape.
    if (mode === 'mini' && event.key !== 'Escape') return;
    const act = {
      ' ': toggle, k: toggle, MediaPlayPause: toggle,
      ArrowLeft: () => seekBy(-BACK_S), ArrowRight: () => seekBy(FORWARD_S),
      ArrowUp: () => setVolume(loudness() + 0.05), ArrowDown: () => setVolume(loudness() - 0.05),
      m: () => setMuted(!engine.muted()),
      c: () => setCaptions(!engine.captions?.()?.on),
      f: () => setMode('mini'),
      Escape: () => close(),
    }[event.key];
    if (!act) return;
    event.preventDefault();
    event.stopPropagation();
    act();
    wake();
  };
  document.addEventListener('keydown', onKey, true);
  cleanups.push(() => document.removeEventListener('keydown', onKey, true));

  /* --- commands from elsewhere (another screen, the admin, Home Assistant) ---- */

  function command(action, value) {
    if (closed) return;
    switch (action) {
      case 'pause': pause(); break;
      case 'resume': play(); break;
      case 'stop': close(); break;
      case 'seek': seekTo(Number(value) || 0); break;
      case 'volume': setVolume((Number(value) || 0) / 100); break;
      case 'mute': setMuted(Boolean(value)); break;
      // The screen's speaker level, set in the admin (backend panels/av.py).
      case 'speaker': followSpeaker(value); break;
      default: break;
    }
    paint();
    // Whoever asked (Home Assistant, the admin) hears the new volume now, not
    // at the next report.
    if (!closed && ['volume', 'mute', 'speaker'].includes(action)) report();
  }

  function close({ quiet = false } = {}) {
    if (closed) return;
    closed = true;
    clearInterval(reporting);
    clearInterval(waking);
    clearTimeout(quietTimer);
    // A volume still waiting to be sent goes now: it was set.
    if (houseTimer !== null) { clearTimeout(houseTimer); sendHouse(); }
    unpublish();
    for (const id of timers) clearTimeout(id);
    for (const undo of cleanups) { try { undo?.(); } catch { /* already gone */ } }
    const last = report(true);
    engine.destroy();
    node.remove();
    if (!quiet) onClose?.(controller);
    return last;
  }

  const controller = { node, close, command, hold, release, fail, get mode() { return mode; }, setMode };
  root.append(node);
  // With a speaker level of the screen's own, the player adds none of its own.
  engine.setVolume(house !== null ? 1 : Math.max(0, Math.min(1, Number(volume) / 100)));
  title.textContent = engine.title();
  message.textContent = t('wallWatch.starting');
  time.textContent = stamp(0);
  engine.begin();
  keepAwake?.();
  return controller;
}
