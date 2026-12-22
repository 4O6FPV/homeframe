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
 *   A live stream has no length to seek in: the bar says LIVE instead
 *   (#265). When it ends the player closes, onto whatever it was opened
 *   over (the Watch page, where it was started there), and YouTube's
 *   suggestions are never followed. A video YouTube will not play here
 *   says which kind of "will not" it is (`YOUTUBE_ERRORS`).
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
 * - **Subtitles (#242).** The CC button opens a picker of the film's tracks
 *   and Off (backend media/wallwatch.py `subtitle_tracks`), by touch or by
 *   keys (C, the arrows, Enter). A text track is a `<track>` the server
 *   gives as WebVTT; one inside the film's file is read out of it first.
 *   That takes up to two minutes for a large film, so until it is done the
 *   page shows the part of the track around where the film is (`showPart`),
 *   and the player says "Preparing subtitles" only for the second or two a
 *   part takes; a track read once is kept by the server. A picture track
 *   is drawn into the picture by Plex, so choosing one starts the film's
 *   converted stream from where it was, and is offered only where this
 *   browser plays one. The choice is kept by Plex for the title. YouTube's
 *   captions are its own player's: the bar's CC there turns them on or off
 *   (C does too) by asking that player, and the server keeps which for
 *   this screen (./captions.js, #240). Where the server could ask YouTube whether the video
 *   has captions at all (the play's `captions`, backend media/youtube.py
 *   `captions_of`, #240), a video without any has no CC button; the
 *   player's own word that its captions module is there brings it back.
 *   Not known, it is there as before.
 * - **Audio tracks (#242).** A film with more than one audio track lists
 *   them in the same picker, above the subtitles (A opens it there). A
 *   browser plays one track of a file and cannot be told another, so any
 *   other comes in Plex's converted stream, started from where the film
 *   was, and is offered only where this browser plays one. The choice is
 *   kept by Plex for the title (backend media/wallwatch.py `audio_tracks`).
 *   Where it plays none, the browser's own list of the file's tracks is
 *   the switch if it has one (`ownTracks`), and otherwise the picker says
 *   which one track plays here, where it used to show nothing.
 * - **Now Playing.** What plays here is published (core/watching.js), and the
 *   board's Now Playing card draws it like any other playback.
 * - **This screen's sound in other rooms (#265).** Where the household turned
 *   that on (`soundRooms`), the bar has a way into its room picker
 *   (./sound-rooms.js). It is the screen's sound the rooms get, whatever
 *   plays: the player is not asked, paused, hidden or changed by it.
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
import { captionLanguage, captionsRemembered, rememberCaptions } from './captions.js';
import { createSoundRooms } from './sound-rooms.js';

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
/** "Preparing subtitles" is said once they have taken this long, not before. */
export const PREPARING_AFTER_MS = 900;
/**
 * A subtitle track still being read out of a large film (`slow`): the page
 * is given the part of it around where the film is, `SUBTITLE_PART_S` long
 * from `SUBTITLE_LEAD_S` before that moment (backend media/wallwatch.py has
 * the same two numbers), and asks every `SUBTITLE_ASK_MS` whether the whole
 * track is there. A part is asked for again this long before it runs out.
 */
export const SUBTITLE_PART_S = 180;
export const SUBTITLE_LEAD_S = 15;
export const SUBTITLE_ASK_MS = 2500;
const SUBTITLE_RENEW_S = 30;
/** "Switching audio" is said once the new sound has taken this long. */
export const SWITCHING_AFTER_MS = 900;
/** How long "could not be shown" stays. */
export const NOTICE_MS = 6000;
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

/** What a viewer reads for a track's channels: a word, or the layout's own
 *  number (the same in every language). Other counts are left unsaid. */
const CHANNEL_WORDS = { 1: 'wallWatch.audioMono', 2: 'wallWatch.audioStereo' };
const CHANNEL_LAYOUTS = { 6: '5.1', 7: '6.1', 8: '7.1' };

const clampLevel = (value) => Math.max(0, Math.min(100, Math.round(Number(value) || 0)));

/**
 * What the embedded player's `onError` numbers mean (the IFrame Player API
 * reference, "onError"), as the reason the player then words: 2 a bad video
 * id, 5 a video the HTML5 player cannot play, 100 removed or private, 101
 * and 150 embedding not allowed by the owner, 153 the embed was not told
 * which page it is on.
 */
export const YOUTUBE_ERRORS = {
  2: 'youtube-invalid', 5: 'youtube-format', 100: 'youtube-gone',
  101: 'youtube-embed', 150: 'youtube-embed', 153: 'youtube-identity',
};

/** 0:07, 12:34, 1:02:03. */
export function clock(seconds) {
  const whole = Math.max(0, Math.floor(Number(seconds) || 0));
  const h = Math.floor(whole / 3600);
  const m = Math.floor((whole % 3600) / 60);
  const s = String(whole % 60).padStart(2, '0');
  return h ? `${h}:${String(m).padStart(2, '0')}:${s}` : `${m}:${s}`;
}

/**
 * The embed's address: the privacy-enhanced host, the video's id (and its
 * playlist's, `list`), nothing of the link's. A playlist alone plays from its
 * first video (`videoseries`).
 */
export function youtubeEmbedUrl(videoId, { start = 0, origin = globalThis.location?.origin ?? '', captions = false, language = '', list = '' } = {}) {
  const video = /^[A-Za-z0-9_-]{11}$/.test(String(videoId ?? '')) ? String(videoId) : null;
  const listed = /^[A-Za-z0-9_-]{12,64}$/.test(String(list ?? '')) ? String(list) : null;
  if (!video && !listed) return null;
  const query = new URLSearchParams({
    enablejsapi: '1', autoplay: '1', playsinline: '1', rel: '0', fs: '0', origin,
  });
  if (listed) query.set('list', listed);
  if (start > 0) query.set('start', String(Math.floor(start)));
  // Captions (./captions.js), by the player's own parameters: shown from the
  // start where this screen has them on, and in the screen's language where
  // the video has that one, whenever they are shown.
  if (captions) query.set('cc_load_policy', '1');
  if (/^[a-z]{2,3}$/.test(language)) query.set('cc_lang_pref', language);
  return `${YOUTUBE_ORIGIN}/embed/${video ?? 'videoseries'}?${query}`;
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

/** A cue counts as placed at the top on one of these first lines, or this far down (percent). */
const TOP_CUE_LINES = 6;
const TOP_CUE_PERCENT = 40;
/** About what one numbered line is of the picture's height, percent. */
const CUE_LINE_PERCENT = 5.5;

/**
 * Subtitles placed at the top of the picture, kept on the glass while the
 * controls are up (#242). The stylesheet lifts every subtitle by the bar's
 * height then (player.css), which is right for the usual ones at the foot
 * and carried a top one off the picture's edge, under the title. So for as
 * long as the controls are up (`set(percent)`: the lift and the title, in
 * percent of the picture's height; 0 when they are away) each top-placed cue
 * on show is moved down by that much, and put back as it was after.
 */
export function topCueKeeper(video) {
  const moved = new Map();
  let shift = 0;
  const isTop = (cue) => typeof cue?.line === 'number' && cue.line >= 0
    && cue.line < (cue.snapToLines ? TOP_CUE_LINES : TOP_CUE_PERCENT);
  function sweep() {
    if (!shift) return;
    for (const track of Array.from(video.textTracks ?? [])) {
      if (track.mode !== 'showing') continue;
      for (const cue of Array.from(track.activeCues ?? [])) {
        if (moved.has(cue) || !isTop(cue)) continue;
        const from = cue.snapToLines ? cue.line * CUE_LINE_PERCENT : cue.line;
        moved.set(cue, { line: cue.line, snapToLines: cue.snapToLines });
        cue.snapToLines = false;
        cue.line = Math.min(from + shift, 60);
      }
    }
  }
  function restore() {
    for (const [cue, was] of moved) {
      cue.snapToLines = was.snapToLines;
      cue.line = was.line;
    }
    moved.clear();
  }
  // A cue that comes on while the controls are up. The event is the track's
  // and does not bubble: heard on its way down to the <track>.
  video.addEventListener?.('cuechange', sweep, true);
  return {
    set(percent) {
      const next = Math.max(0, Math.min(50, Number(percent) || 0));
      if (next === shift) return;
      restore();
      shift = next;
      sweep();
    },
  };
}

function videoEngine(item, { onChange, onEnded, onFailed, onNotice, api }) {
  const video = el('video', { class: 'hd-watch__video', attrs: { playsinline: '', preload: 'auto' } });
  if (item.poster) video.poster = item.poster;
  const playsHls = () => Boolean(video.canPlayType?.(HLS_TYPE));
  // The film's subtitle tracks, as the server lists them. A text track is a
  // <track>; a picture track has no file (Plex draws it into its converted
  // picture), so it is offered only where this browser plays that stream.
  const tracks = (Array.isArray(item.subtitles) ? item.subtitles : [])
    .filter((entry) => entry && entry.id != null && (entry.kind === 'picture'
      ? playsHls()
      : typeof entry.src === 'string' && entry.src))
    .map((entry, at) => {
      const track = {
        id: String(entry.id),
        picture: entry.kind === 'picture',
        label: String(entry.label ?? '').trim() || t('wallWatch.subtitleTrack', { n: at + 1 }),
        forced: Boolean(entry.forced),
        on: Boolean(entry.on),
        node: null,
        // Still to be read out of the film: shown a part at a time until it is.
        slow: Boolean(entry.slow),
        src: entry.src,
        span: null,
        loading: false,
      };
      if (!track.picture) {
        const attrs = { kind: 'subtitles', src: entry.src, label: track.label };
        if (entry.lang) attrs.srclang = String(entry.lang);
        track.node = el('track', { attrs });
        // Read out of the film by the server: it arrives when it arrives.
        track.node.addEventListener('load', () => { track.loading = false; if (chosen === track) setPreparing(false); });
        track.node.addEventListener('error', () => {
          track.loading = false;
          if (chosen !== track) return;
          show(null);
          onNotice?.('wallWatch.subtitlesFailed');
        });
        video.append(track.node);
      }
      return track;
    });
  // Picture tracks this screen cannot show (#242): Plex draws them into its
  // converted stream, which this browser does not play. Named in the picker
  // so the viewer knows they are there, and where they can be seen.
  const unshown = playsHls() ? [] : (Array.isArray(item.subtitles) ? item.subtitles : [])
    .filter((entry) => entry && entry.id != null && entry.kind === 'picture')
    .map((entry, at) => String(entry.label ?? '').trim() || t('wallWatch.subtitleTrack', { n: at + 1 }));
  // The film's audio tracks. The file itself gives a browser one of them
  // (`direct`); any other is in Plex's converted stream, so it is offered
  // only where this browser plays that. One track is no choice.
  const everySound = (Array.isArray(item.audio) ? item.audio : [])
    .filter((entry) => entry && entry.id != null)
    .map((entry, at) => ({
      id: String(entry.id),
      label: String(entry.label ?? '').trim() || t('wallWatch.subtitleTrack', { n: at + 1 }),
      format: String(entry.format ?? ''),
      channels: Number(entry.channels) || 0,
      default: Boolean(entry.default),
      on: Boolean(entry.on),
      direct: Boolean(entry.direct),
      plays: Boolean(entry.plays),
    }));
  let sounds = everySound.filter((track) => track.direct || playsHls());
  // A browser that lists the file's tracks itself (`audioTracks`: Chromium
  // with its AudioVideoTracks feature on, which a mini PC's kiosk is started
  // with, #242) switches them itself, at once, with nothing asked of Plex:
  // measured in Chrome 159, the sound changes and the film plays on. It lists
  // the ones it decodes, in the file's order, which is the order of the
  // server's `plays` ones; if the two do not line up, nothing is guessed.
  // A track it cannot decode (Dolby, DTS) still comes from Plex's conversion
  // where this browser plays one. With no way at all, the picker says which
  // one track plays, not nothing.
  let own = null;
  let onlyOne = null;
  const decodes = everySound.filter((track) => track.plays);
  const listsTracks = () => Boolean(video.audioTracks) && decodes.length > 1;
  // The track Plex has selected, to be switched to by the browser once it lists them.
  let ownWanted = null;
  function ownTracks() {
    if (converted() || everySound.length < 2) return;
    const listed = video.audioTracks;
    if (listed && listed.length > 1 && listed.length === decodes.length) {
      own = listed;
      if (!playsHls()) sounds = decodes;
      heard = decodes[[...listed].findIndex((each) => each.enabled)] ?? decodes[0];
      onlyOne = null;
      if (ownWanted && ownWanted !== heard) switchOwn(ownWanted);
    } else if (!playsHls()) {
      onlyOne = sounds.find((track) => track.direct) ?? null;
    } else if (ownWanted && ownWanted !== heard) {
      // Not listed after all: Plex's conversion has it, as before.
      const wanted = ownWanted;
      ownWanted = null;
      chooseSound(wanted.id);
    }
    ownWanted = null;
    if (began) onChange();
  }
  /** The browser's own switch: the new one on before the old one is off. */
  function switchOwn(track) {
    const at = decodes.indexOf(track);
    own[at].enabled = true;
    [...own].forEach((each, index) => { if (index !== at) each.enabled = false; });
    heard = track;
  }
  // The one heard: the file's own while the file plays as it is, else the
  // one Plex has selected for the title (its conversion plays that).
  let heard = (item.hls ? sounds.find((track) => track.on) : sounds.find((track) => track.direct)) ?? sounds[0] ?? null;
  // The one asked for, until the film plays with it.
  let switching = null;
  let switchingSince = 0;
  let switchingTimer = null;
  function setSwitching(track) {
    clearTimeout(switchingTimer);
    switching = track;
    switchingSince = track ? Date.now() : 0;
    if (track) switchingTimer = setTimeout(() => onChange(), SWITCHING_AFTER_MS + 20);
    if (began) onChange();
  }
  let chosen = null;
  // The picture track in the picture now (Plex's converted stream carries it).
  let burned = null;
  let preparing = false;
  let preparingSince = 0;
  let preparingTimer = null;
  // Nothing is painted before the film is asked for (`begin`).
  let began = false;
  function setPreparing(on) {
    clearTimeout(preparingTimer);
    preparing = Boolean(on);
    preparingSince = preparing ? Date.now() : 0;
    // Said only once it is noticeable; painted again when that moment comes.
    if (preparing) preparingTimer = setTimeout(() => onChange(), PREPARING_AFTER_MS + 20);
    if (began) onChange();
  }
  /** Every <track> as chosen: the one that shows is fetched and drawn, no other is. */
  function apply() {
    for (const other of tracks) {
      if (!other.node) continue;
      // `disabled` is not fetched at all; `showing` fetches and draws it.
      const mode = other === chosen ? 'showing' : 'disabled';
      other.node.dataset.mode = mode;
      if (other.node.track && other.node.track.mode !== mode) other.node.track.mode = mode;
    }
  }
  // The browser picks tracks of its own once the film loads (by the viewer's
  // language), over what was set before: the choice here is put back.
  video.textTracks?.addEventListener?.('change', apply);
  const topCues = topCueKeeper(video);
  /* A track still being read out of the film (#242). Reading a large film's
   * track takes 30 seconds to two minutes, and the page used to wait for it
   * with nothing to show. Now it asks for the part around where the film is,
   * which the server reads in a second or two, and for the next part when
   * the film nears the end of this one or is sought out of it; meanwhile it
   * asks whether the whole track is there, and takes it when it is. */
  let askTimer = null;
  const place = () => Math.max(0, Math.floor(video.currentTime || resumeAt || 0));
  function showPart(track) {
    const at = place();
    track.span = [at - SUBTITLE_LEAD_S, at - SUBTITLE_LEAD_S + SUBTITLE_PART_S];
    track.loading = true;
    track.node.setAttribute('src', `${track.src}?at=${at}`);
    setPreparing(true);
  }
  function stopAsking() {
    clearInterval(askTimer);
    askTimer = null;
  }
  function askFor(track) {
    stopAsking();
    askTimer = setInterval(async () => {
      let state = null;
      try { state = await api?.mediaHereSubtitleState?.(item.ticket, track.id); } catch { return; /* asked again */ }
      if (chosen !== track || !track.slow) return;
      if (state?.ready) {
        // The whole track: from here on it is like any other.
        track.slow = false;
        track.span = null;
        stopAsking();
        track.node.setAttribute('src', track.src);
      } else if (!state?.reading) {
        stopAsking(); // the read failed: parts as the film goes are what there is
      }
    }, SUBTITLE_ASK_MS);
  }
  /** The film moved: a part that no longer covers it (or soon will not) is asked for again. */
  function keepPart({ sought = false } = {}) {
    const track = chosen;
    if (!track?.slow || !track.span || (track.loading && !sought)) return;
    // A film started again (another audio track) is at 0 until it is put back where it was.
    if (!sought && (resumeAt > 0 || video.seeking)) return;
    const at = video.currentTime || 0;
    if (at < track.span[0] || at > track.span[1] - SUBTITLE_RENEW_S) showPart(track);
  }
  video.addEventListener('timeupdate', () => keepPart());
  video.addEventListener('seeked', () => keepPart({ sought: true }));
  function show(track) {
    chosen = track;
    stopAsking();
    if (chosen?.slow) {
      // Its address first: shown with the old one, the whole track would be asked for and waited on.
      showPart(chosen);
      apply();
      askFor(chosen);
      return;
    }
    apply();
    // LOADED is 2: a track shown before is there already.
    setPreparing(Boolean(chosen?.node) && chosen.node.readyState !== 2);
  }

  let src = item.src;
  let fallback = item.fallback;
  let hls = Boolean(item.hls);
  let usedFallback = false;
  let resumeAt = (Number(item.resume_ms) || 0) / 1000;
  // The film's own length, as the server read it from Plex.
  const filmLength = (Number(item.duration_ms) || 0) / 1000;
  // Plex's converted stream (HLS) is the whole film from its start, so the
  // video's own time is the film's time. Its length is the film's, not what
  // the stream says: while Plex is still converting, a stream can report
  // only as much as is converted so far.
  const converted = () => hls || usedFallback;

  const start = (from, { paused = false } = {}) => {
    video.src = from;
    if (!paused) video.play?.()?.catch?.(() => {});
  };
  /** The server's answer to a choice: where the film plays from now. */
  const take = (answer) => {
    if (!answer || typeof answer.src !== 'string') return false;
    src = answer.src;
    fallback = answer.fallback ?? null;
    hls = Boolean(answer.hls);
    usedFallback = false;
    return true;
  };
  let asked = 0;
  /**
   * The viewer's choice: a track's id, or null for Off. The server saves it
   * (Plex keeps it for the title) and says whether the picture has to start
   * again: a picture track is drawn into Plex's converted stream, and leaving
   * one goes back to the film as it was.
   */
  async function choose(id) {
    const track = id == null ? null : tracks.find((entry) => entry.id === String(id)) ?? null;
    if (id != null && !track) return;
    const turn = ++asked;
    const before = chosen;
    // A picture track has nothing to show yet: it comes with the new picture.
    if (track?.picture) { show(null); chosen = track; setPreparing(true); } else show(track);
    let answer = null;
    try {
      answer = await api?.mediaHereSubtitles?.(item.ticket, track ? track.id : null);
    } catch {
      answer = null;
    }
    if (turn !== asked) return; // chosen again meanwhile: that one decides
    const needsRestart = track?.picture || burned !== null;
    if (!answer && needsRestart) {
      // The picture stays as it is, so the choice does too.
      show(before?.picture ? null : before);
      chosen = before;
      onNotice?.('wallWatch.subtitlesFailed');
      return;
    }
    if (answer?.restart && take(answer)) {
      burned = track?.picture ? track : null;
      resumeAt = video.currentTime || resumeAt;
      start(src, { paused: Boolean(video.paused) && video.readyState > 0 });
      // "Preparing subtitles" until the new picture is there.
      if (burned) { awaitingPicture = true; return; }
    }
    if (track?.picture) setPreparing(false);
  }
  let awaitingPicture = false;
  let askedSound = 0;
  let awaitingSound = false;
  /**
   * The viewer's audio track. The server saves it (Plex keeps it for the
   * title) and says where the film plays from now: any track but the file's
   * own is in Plex's converted stream, started from where the film was.
   */
  async function chooseSound(id) {
    const track = sounds.find((entry) => entry.id === String(id)) ?? null;
    if (!track || track === (switching ?? heard)) return;
    if (own && !converted() && decodes.includes(track)) {
      switchOwn(track);
      onChange();
      return;
    }
    const turn = ++askedSound;
    setSwitching(track);
    let answer = null;
    try {
      answer = await api?.mediaHereAudio?.(item.ticket, track.id);
    } catch {
      answer = null;
    }
    if (turn !== askedSound) return; // chosen again meanwhile: that one decides
    if (!answer) {
      // The sound stays as it is, so the choice does too.
      setSwitching(null);
      onNotice?.('wallWatch.audioFailed');
      return;
    }
    heard = track;
    if (answer.restart && take(answer)) {
      resumeAt = video.currentTime || resumeAt;
      awaitingSound = true;
      start(src, { paused: Boolean(video.paused) && video.readyState > 0 });
      return;
    }
    setSwitching(null);
  }
  for (const name of ['loadeddata', 'playing']) {
    video.addEventListener(name, () => {
      if (awaitingSound) { awaitingSound = false; setSwitching(null); }
      if (!awaitingPicture) return;
      awaitingPicture = false;
      setPreparing(false);
    });
  }

  video.addEventListener('loadedmetadata', () => {
    if (resumeAt > 0) { video.currentTime = resumeAt; resumeAt = 0; }
    ownTracks();
  });
  for (const name of ['playing', 'pause', 'waiting', 'timeupdate', 'volumechange', 'durationchange', 'seeked']) {
    video.addEventListener(name, () => onChange());
  }
  video.addEventListener('ended', () => onEnded());
  video.addEventListener('error', () => {
    // The file the browser refused after all: Plex's converted stream, from
    // where it had got to, where this browser plays one.
    if (fallback && !usedFallback && playsHls()) {
      usedFallback = true;
      resumeAt = video.currentTime || resumeAt;
      start(fallback);
      return;
    }
    onFailed(hls || usedFallback || fallback ? 'convert' : 'file');
  });

  return {
    node: video,
    liftTopCues: topCues.set,
    async begin() {
      if (hls && !playsHls()) { onFailed('convert'); return; }
      // The one Plex has selected for the title shows from the start. A
      // picture track is in the converted stream, asked for before anything
      // plays; if that cannot be had, the film plays without.
      // The audio track Plex has selected is not the one the file itself
      // gives a browser: the converted stream has it, where that can be had.
      const wanted = sounds.find((track) => track.on) ?? null;
      // One this browser can switch to itself: once it lists the tracks.
      if (!item.hls && wanted && wanted !== heard && wanted.plays && listsTracks()) ownWanted = wanted;
      else if (!item.hls && wanted && wanted !== heard) {
        let answer = null;
        try { answer = await api?.mediaHereAudio?.(item.ticket, wanted.id); } catch { answer = null; }
        if (answer && take(answer)) heard = wanted;
      }
      const first = tracks.find((track) => track.on) ?? null;
      if (first?.picture) {
        let answer = null;
        try { answer = await api?.mediaHereSubtitles?.(item.ticket, first.id); } catch { answer = null; }
        if (answer && take(answer)) { chosen = first; burned = first; }
      } else show(first);
      began = true;
      start(src);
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
    subtitles: () => ({
      tracks: tracks.map(({ id, label, forced }) => ({ id, label, forced })),
      chosen: chosen?.id ?? null,
      preparing: preparing && Date.now() - preparingSince >= PREPARING_AFTER_MS,
      // Picture tracks this screen cannot show, by name.
      unshown,
    }),
    chooseSubtitle: choose,
    audio: () => ({
      tracks: sounds.length > 1 ? sounds.map(({ id, label, format, channels, default: usual }) => ({ id, label, format, channels, default: usual })) : [],
      chosen: (switching ?? heard)?.id ?? null,
      switching: Boolean(switching) && Date.now() - switchingSince >= SWITCHING_AFTER_MS,
      // The one track this screen can play of a film that has more (no way to switch here).
      only: onlyOne ? onlyOne.label : null,
    }),
    chooseAudio: chooseSound,
    destroy() { stopAsking(); clearTimeout(preparingTimer); clearTimeout(switchingTimer); video.pause?.(); video.removeAttribute('src'); video.load?.(); },
  };
}

/** Whether a playlist has more after the video that just ended. */
export function playlistGoesOn({ playlist, playlistIndex }) {
  return Array.isArray(playlist) && playlist.length > 1 && Number(playlistIndex) < playlist.length - 1;
}

function youtubeEngine(item, { onChange, onEnded, onFailed, captions = false, target = globalThis }) {
  let captioned = Boolean(captions);
  const src = youtubeEmbedUrl(item.video_id, { start: Number(item.start_s) || 0, captions: captioned, language: captionLanguage(), list: item.list_id });
  const frame = el('iframe', { class: 'hd-watch__frame' });
  frame.setAttribute('title', t('wallWatch.youtubeFrame'));
  // Scripts and its own origin (the player needs both), and nothing that
  // could leave: no top-navigation, no pop-ups, no forms, no downloads.
  frame.setAttribute('sandbox', 'allow-scripts allow-same-origin allow-presentation');
  frame.setAttribute('allow', 'autoplay; encrypted-media; picture-in-picture');
  frame.setAttribute('referrerpolicy', 'strict-origin-when-cross-origin');
  const info = {
    playerState: -1, currentTime: 0, duration: 0, volume: 100, muted: false, title: String(item.title ?? ''), live: Boolean(item.live),
    // A playlist's videos and where in them it is, as the player says (`playlist`, `playlistIndex`).
    playlist: null, playlistIndex: -1,
    // Whether it has captions: the server's word where YouTube told it (#240), else not known.
    hasCaptions: typeof item.captions === 'boolean' ? item.captions : null,
  };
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
    if (data.event === 'onError') { onFailed(YOUTUBE_ERRORS[Number(data.info)] ?? 'youtube'); return; }
    if (data.event === 'onStateChange' && typeof data.info === 'number') info.playerState = data.info;
    // The player's modules: "captions" is among them where the video has some.
    if (data.event === 'apiInfoDelivery' && Array.isArray(data.info?.namespaces) && data.info.namespaces.includes('captions')) {
      info.hasCaptions = true;
    }
    if ((data.event === 'infoDelivery' || data.event === 'initialDelivery') && data.info && typeof data.info === 'object') {
      for (const key of ['playerState', 'currentTime', 'duration', 'volume', 'muted', 'playlist', 'playlistIndex']) {
        if (data.info[key] !== undefined && data.info[key] !== null) info[key] = data.info[key];
      }
      if (data.info.videoData?.title) info.title = String(data.info.videoData.title);
      // The player's own word for a live stream, where it gives one.
      if (typeof data.info.videoData?.isLive === 'boolean') info.live = data.info.videoData.isLive;
    }
    // A playlist goes on to its next video by itself: it has ended only after its last.
    if (info.playerState === 0 && !playlistGoesOn(info)) { onEnded(); return; }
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
    live: () => info.live,
    /** Whether YouTube's player has answered at all (it has not: no internet). */
    heard: () => heard,
    play: () => call('playVideo'),
    pause: () => call('pauseVideo'),
    seek: (seconds) => { info.currentTime = seconds; call('seekTo', seconds, true); },
    volume: () => (Number(info.volume) || 0) / 100,
    setVolume: (level) => { info.volume = Math.round(level * 100); call('setVolume', info.volume); },
    muted: () => Boolean(info.muted),
    setMuted: (muted) => { info.muted = muted; call(muted ? 'mute' : 'unMute'); },
    /** Whether captions were asked for. */
    captions: () => captioned,
    /** Whether the video has captions: true, false, or null where nobody said. */
    hasCaptions: () => info.hasCaptions,
    /** The player's own captions module, loaded or put away: it draws them. */
    setCaptions: (on) => { captioned = Boolean(on); call(captioned ? 'loadModule' : 'unloadModule', 'captions'); },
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
export function openPlayer(item, { api, volume = 40, speaker = null, soundRooms = false, captions = false, saveCaptions = null, keepAwake, onClose, root = document.body } = {}) {
  const youtube = item.kind === 'youtube';
  let closed = false;
  let started = false;
  let failed = false;
  let saidOver = null;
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
  const liveMark = el('span', { class: 'hd-watch__live', text: t('wallWatch.live') });
  liveMark.hidden = true;
  // One button for the film's tracks: "CC" where it has subtitles, a
  // waveform where it has a choice of audio, both where it has both.
  const ccBtn = button('wallWatch.subtitles', null, () => toggleSheet(), { class: 'hd-watch__btn--cc' });
  const ccWave = iconEl(ICONS.audioTrack, { size: 28 });
  const ccWord = el('span', { text: 'CC' });
  ccBtn.append(ccWave, ccWord);
  ccBtn.hidden = true;
  ccBtn.setAttribute('aria-haspopup', 'true');
  ccBtn.setAttribute('aria-expanded', 'false');
  // A YouTube video's captions are its own player's: one button, on or off,
  // as this screen last had them (./captions.js).
  const captionsBtn = youtube
    ? button('wallWatch.captions', null, () => setCaptions(!engine.captions()), { class: 'hd-watch__btn--cc', text: 'CC' })
    : null;
  // The picker: the film's audio tracks where there is a choice, then Off
  // and its subtitle tracks, one of each chosen.
  const part = (key, group) => el('div', {
    class: 'hd-watch__part',
    children: [el('div', { class: 'hd-watch__sheet-title', text: t(key) }), group],
  });
  const audioChoices = el('div', { class: 'hd-watch__choices', attrs: { role: 'radiogroup', 'aria-label': t('wallWatch.audio') } });
  const choices = el('div', { class: 'hd-watch__choices', attrs: { role: 'radiogroup', 'aria-label': t('wallWatch.subtitles') } });
  // Said where this screen cannot switch: which track plays, and where another can be heard.
  const audioOnly = el('p', { class: 'hd-watch__only', attrs: { dir: 'auto' } });
  audioOnly.hidden = true;
  const audioPart = part('wallWatch.audio', audioChoices);
  audioPart.append(audioOnly);
  const subtitlePart = part('wallWatch.subtitles', choices);
  // Said where this screen cannot show a film's picture subtitles: which, and where they can be seen.
  const pictureNote = el('p', { class: 'hd-watch__only', attrs: { dir: 'auto' } });
  pictureNote.hidden = true;
  subtitlePart.append(pictureNote);
  const sheet = el('div', {
    class: 'hd-watch__sheet',
    children: [el('div', { class: 'hd-watch__parts', children: [audioPart, subtitlePart] })],
  });
  sheet.hidden = true;
  sheet.addEventListener('click', (event) => event.stopPropagation());
  const muteBtn = button('wallWatch.mute', ICONS.volumeHigh, () => setMuted(!engine.muted()));
  const level = el('input', { class: 'hd-watch__volume', attrs: { type: 'range', min: '0', max: '100', value: String(volume), step: '1', 'aria-label': t('wallWatch.volume') } });
  const sizeBtn = button('wallWatch.shrink', ICONS.chevronDown, () => setMode(mode === 'full' ? 'mini' : 'full'));
  const closeBtn = button('wallWatch.close', ICONS.close, () => close());
  // This screen's sound in other rooms (#265): there only where the household
  // turned it on, and shown once the server says this screen can.
  const rooms = soundRooms && typeof api?.screenSoundChoices === 'function'
    ? createSoundRooms({ api, wake: () => wake(), onOpen: () => closeSheet({ refocus: false }) })
    : null;
  const bar = el('div', {
    class: 'hd-watch__bar',
    children: [backBtn, playBtn, forwardBtn, time, liveMark, seek, ccBtn, captionsBtn, rooms?.button ?? null, muteBtn, level, sizeBtn, closeBtn],
  });
  const node = el('div', {
    class: ['hd-watch', youtube ? 'hd-watch--youtube' : 'hd-watch--video'],
    attrs: { role: 'dialog', 'aria-label': t('wallWatch.label') },
    dataset: { mode, state: LOADING },
    children: [stage, title, message, bar, sheet, rooms?.panel ?? null],
  });

  const engine = (youtube ? youtubeEngine : videoEngine)(item, {
    onChange: () => paint(),
    onEnded: () => { ended = true; close(); },
    onFailed: (why) => fail(why),
    onNotice: (key) => notify(key),
    captions: youtube && captionsRemembered(captions),
    api,
  });
  stage.append(engine.node);
  // On only by this screen's older storage: that choice moves to the server.
  if (youtube && captions !== true && engine.captions()) rememberCaptions(true, { save: saveCaptions });
  paintCaptions();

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
  /** A live stream: nothing to seek in, from the bar, the keys or the house. */
  const live = () => Boolean(engine.live?.());
  function seekBy(delta) { seekTo(engine.position() + delta); }
  function seekTo(seconds) {
    if (live()) return;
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
  /** The CC of a YouTube video: lit and pressed while captions are asked for. */
  function paintCaptions() {
    if (!captionsBtn) return;
    // A video YouTube says has no captions has no CC to press (#240).
    captionsBtn.hidden = engine.hasCaptions?.() === false;
    const on = engine.captions();
    captionsBtn.dataset.on = String(on);
    captionsBtn.setAttribute('aria-pressed', String(on));
  }
  /** YouTube's captions on or off, kept by the server for this screen's next video. */
  function setCaptions(on) {
    if (!captionsBtn) return;
    engine.setCaptions(on);
    rememberCaptions(on, { save: saveCaptions });
    notify(on ? 'wallWatch.captionsOn' : 'wallWatch.captionsOff');
  }

  /* --- subtitles: the picker ------------------------------------------------ */

  let notice = '';
  let noticeTimer = null;
  /** A line over the picture for a moment (a track that could not be had). */
  function notify(key) {
    notice = t(key);
    clearTimeout(noticeTimer);
    noticeTimer = later(() => { notice = ''; paint(); }, NOTICE_MS);
    paint();
  }
  const sheetOpen = () => !sheet.hidden;
  const NO_SUBTITLES = { tracks: [], chosen: null, preparing: false, unshown: [] };
  const NO_AUDIO = { tracks: [], chosen: null, switching: false };
  /** One group of the picker: a row for each choice, the chosen one marked. */
  function drawGroup(group, rows, chosen, choose) {
    const focused = group.contains(document.activeElement) ? document.activeElement.dataset.id : undefined;
    group.replaceChildren(...rows.map((row) => {
      const on = row.id === chosen;
      const words = [el('span', { class: 'hd-watch__choice-label', text: row.label })];
      if (row.detail) words.push(el('span', { class: 'hd-watch__choice-detail', text: row.detail }));
      const choice = el('button', {
        class: 'hd-watch__choice',
        attrs: { type: 'button', role: 'radio', 'aria-checked': String(on), dir: 'auto' },
        dataset: { id: row.id ?? '' },
        children: [el('span', { class: 'hd-watch__choice-mark', attrs: { 'aria-hidden': 'true' } }), el('span', { class: 'hd-watch__choice-words', children: words })],
      });
      choice.addEventListener('click', () => {
        choose(row.id);
        closeSheet();
        wake();
      });
      return choice;
    }));
    if (focused !== undefined) [...group.children].find((choice) => choice.dataset.id === focused)?.focus();
  }
  /** "5.1 · Dolby Digital · Default": what tells two tracks in a language apart. */
  const audioDetail = (track) => [
    CHANNEL_WORDS[track.channels] ? t(CHANNEL_WORDS[track.channels]) : CHANNEL_LAYOUTS[track.channels] ?? '',
    track.format,
    track.default ? t('wallWatch.audioDefault') : '',
  ].filter(Boolean).join(' · ');
  function drawChoices() {
    const sound = engine.audio?.() ?? NO_AUDIO;
    audioPart.hidden = !sound.tracks.length && !sound.only;
    audioOnly.hidden = !sound.only;
    audioOnly.textContent = sound.only ? t('wallWatch.audioOnly', { name: sound.only }) : '';
    drawGroup(audioChoices, sound.tracks.map((track) => ({ id: track.id, label: track.label, detail: audioDetail(track) })), sound.chosen, (id) => engine.chooseAudio?.(id));
    const now = engine.subtitles?.() ?? NO_SUBTITLES;
    const unshown = now.unshown ?? [];
    subtitlePart.hidden = !now.tracks.length && !unshown.length;
    pictureNote.hidden = !unshown.length;
    pictureNote.textContent = unshown.length ? t('wallWatch.picturesUnshown', { names: unshown.join(', ') }) : '';
    drawGroup(choices, now.tracks.length ? [{ id: null, label: t('wallWatch.subtitlesOff') }, ...now.tracks.map((track) => ({
      id: track.id,
      label: track.forced && !/forced/i.test(track.label) ? t('wallWatch.subtitlesForced', { name: track.label }) : track.label,
    }))] : [], now.chosen, (id) => engine.chooseSubtitle?.(id));
  }
  const allChoices = () => [...sheet.querySelectorAll('.hd-watch__choice')];
  /** Open the picker at the subtitles, or (`at: 'audio'`) at the audio tracks. */
  function openSheet({ at = 'subtitles' } = {}) {
    if (ccBtn.hidden || mode !== 'full') return;
    rooms?.close({ refocus: false });
    sheet.hidden = false;
    ccBtn.setAttribute('aria-expanded', 'true');
    drawChoices();
    const group = [at === 'audio' ? audioChoices : choices, choices, audioChoices].find((each) => each.childElementCount);
    (group?.querySelector('[aria-checked="true"]') ?? group?.firstElementChild)?.focus();
    wake();
  }
  function closeSheet({ refocus = true } = {}) {
    if (!sheetOpen()) return;
    const within = sheet.contains(document.activeElement);
    sheet.hidden = true;
    ccBtn.setAttribute('aria-expanded', 'false');
    if (refocus && within) ccBtn.focus();
    wake();
  }
  function toggleSheet(where) {
    if (sheetOpen()) closeSheet();
    else openSheet(where);
  }
  /** Up and Down in the picker: the next choice, round and round. */
  function stepChoice(by) {
    const all = allChoices();
    if (!all.length) return;
    const at = all.indexOf(document.activeElement);
    all[(at + by + all.length) % all.length]?.focus();
  }

  function setMode(next) {
    mode = next;
    node.dataset.mode = mode;
    if (mode !== 'full') { closeSheet({ refocus: false }); rooms?.close({ refocus: false }); }
    sizeBtn.setAttribute('aria-label', t(mode === 'full' ? 'wallWatch.shrink' : 'wallWatch.expand'));
    sizeBtn.replaceChildren(iconEl(mode === 'full' ? ICONS.chevronDown : ICONS.chevronUp, { size: 28 }));
    if (!closed && !failed) publish(engine.state());
    wake();
  }

  /* The controls leave the picture while it plays untouched; a touch brings
   * them back. Never for YouTube: its bar is below the frame, not over it. */
  let quietTimer = null;
  /* Subtitles at the top of the picture stay readable while the controls are
   * up: below the title, and not carried off by the lift that clears the bar
   * (`topCueKeeper`). The title's box is half words, half fade. */
  function placeTopCues() {
    if (!engine.liftTopCues) return;
    const up = !closed && !failed && mode === 'full' && !node.classList.contains('is-quiet');
    const height = up ? engine.node.getBoundingClientRect().height : 0;
    engine.liftTopCues(height
      ? ((bar.getBoundingClientRect().height + title.getBoundingClientRect().height / 2) / height) * 100
      : 0);
  }
  function wake() {
    node.classList.remove('is-quiet');
    placeTopCues();
    clearTimeout(quietTimer);
    if (youtube || failed) return;
    quietTimer = setTimeout(() => {
      // Not from under a viewer who is choosing a track.
      if (sheetOpen() || rooms?.isOpen()) { wake(); return; }
      if (engine.state() === PLAYING && mode === 'full') node.classList.add('is-quiet');
      placeTopCues();
    }, QUIET_MS);
  }
  stage.addEventListener('click', () => {
    if (youtube) return;
    if (mode === 'mini') { setMode('full'); return; }
    // A touch beside the picker puts it away, and does nothing else.
    if (sheetOpen()) { closeSheet(); return; }
    if (rooms?.isOpen()) { rooms.close(); return; }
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
    const streaming = live();
    liveMark.hidden = !streaming;
    for (const part of [seek, time, backBtn, forwardBtn]) part.hidden = streaming;
    const silent = engine.muted() || loudness() === 0;
    muteBtn.setAttribute('aria-label', t(silent ? 'wallWatch.unmute' : 'wallWatch.mute'));
    muteBtn.replaceChildren(iconEl(silent ? ICONS.volumeOff : ICONS.volumeHigh, { size: 28 }));
    level.value = String(Math.round(loudness() * 100));
    paintCaptions();
    const subs = engine.subtitles?.() ?? NO_SUBTITLES;
    const sound = engine.audio?.() ?? NO_AUDIO;
    const hasSound = Boolean(sound.tracks.length || sound.only);
    const hasSubs = Boolean(subs.tracks.length || subs.unshown?.length);
    ccBtn.hidden = !hasSubs && !hasSound;
    ccBtn.dataset.on = String(subs.chosen !== null);
    ccWord.hidden = !hasSubs;
    ccWave.toggleAttribute('hidden', !hasSound);
    ccBtn.setAttribute('aria-label', t(!hasSound ? 'wallWatch.subtitles' : hasSubs ? 'wallWatch.audioAndSubtitles' : 'wallWatch.audio'));
    const drawn = `${subs.chosen}|${subs.tracks.length}|${subs.unshown?.length ?? 0}|${sound.chosen}|${sound.tracks.length}|${sound.only ?? ''}`;
    if (sheetOpen() && drawn !== choices.dataset.drawn) drawChoices();
    choices.dataset.drawn = drawn;
    if (!started) message.textContent = t('wallWatch.starting');
    else message.textContent = subs.preparing ? t('wallWatch.subtitlesPreparing') : sound.switching ? t('wallWatch.audioSwitching') : notice;
    message.classList.toggle('is-note', started);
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
      duration: live() ? 0 : Math.max(0, engine.duration()),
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
      duration_s: live() ? 0 : Math.max(0, engine.duration()),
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
    // The house and Plex hear that it is over now, not when the words about
    // it have been read (#260): this is the playback's last report.
    saidOver = report(true);
    node.dataset.state = 'failed';
    node.classList.remove('is-quiet');
    closeSheet({ refocus: false });
    engine.pause?.();
    unpublish();
    stage.hidden = true;
    message.classList.remove('is-note');
    message.textContent = t({
      convert: 'wallWatch.failedConvert',
      youtube: 'wallWatch.failedYoutube',
      'youtube-embed': 'wallWatch.failedYoutubeEmbed',
      'youtube-gone': 'wallWatch.failedYoutubeGone',
      'youtube-invalid': 'wallWatch.failedYoutubeInvalid',
      'youtube-format': 'wallWatch.failedYoutubeFormat',
      'youtube-identity': 'wallWatch.failedYoutubeIdentity',
      'youtube-stuck': 'wallWatch.failedYoutubeStuck',
      timeout: youtube ? 'wallWatch.failedYoutubeTimeout' : 'wallWatch.failedTimeout',
    }[why] ?? 'wallWatch.failedFile');
    later(() => close(), FAILED_CLOSE_MS);
  }
  // YouTube's player answered but nothing plays: it is showing words of its
  // own (a video that needs a sign-in to confirm an age, most often).
  later(() => { if (!started) fail(engine.heard?.() ? 'youtube-stuck' : 'timeout'); }, START_TIMEOUT_MS);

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
    // In the picker the arrows move between its choices, Enter and Space
    // press the one in focus (the button's own doing), and Escape or Back
    // puts the picker away, not the film.
    // The room picker has the keys while it is open: Escape or Back puts it
    // away, and everything else is its own buttons'.
    if (rooms?.isOpen()) {
      if (!['Escape', 'GoBack', 'BrowserBack'].includes(event.key)) return;
      event.preventDefault();
      event.stopPropagation();
      rooms.close();
      wake();
      return;
    }
    if (sheetOpen()) {
      const inSheet = {
        ArrowUp: () => stepChoice(-1), ArrowDown: () => stepChoice(1),
        ArrowLeft: () => {}, ArrowRight: () => {},
        Escape: () => closeSheet(), GoBack: () => closeSheet(), BrowserBack: () => closeSheet(), c: () => closeSheet(), a: () => closeSheet(),
      }[event.key];
      if (!inSheet) return;
      event.preventDefault();
      event.stopPropagation();
      inSheet();
      wake();
      return;
    }
    const act = {
      ' ': toggle, k: toggle, MediaPlayPause: toggle,
      ArrowLeft: () => seekBy(-BACK_S), ArrowRight: () => seekBy(FORWARD_S),
      ArrowUp: () => setVolume(loudness() + 0.05), ArrowDown: () => setVolume(loudness() - 0.05),
      m: () => setMuted(!engine.muted()),
      c: () => (youtube ? (captionsBtn.hidden || setCaptions(!engine.captions())) : toggleSheet()),
      a: () => toggleSheet({ at: 'audio' }),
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
    const last = failed ? saidOver : report(true);
    engine.destroy();
    node.remove();
    if (!quiet) onClose?.(controller);
    return last;
  }

  const controller = { node, close, command, hold, release, fail, get mode() { return mode; }, setMode };
  root.append(node);
  if (rooms) {
    cleanups.push(() => rooms.destroy());
    rooms.load();
  }
  // With a speaker level of the screen's own, the player adds none of its own.
  engine.setVolume(house !== null ? 1 : Math.max(0, Math.min(1, Number(volume) / 100)));
  title.textContent = engine.title();
  message.textContent = t('wallWatch.starting');
  time.textContent = stamp(0);
  engine.begin();
  keepAwake?.();
  return controller;
}
