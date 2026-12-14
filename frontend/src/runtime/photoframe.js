/**
 * Photos mode — the idle panel as a picture frame.
 *
 * A peer of the other idle faces (`ambient`, `clock`, `night`), not a widget:
 * the screensaver host mounts it when the panel's policy says `photos`, and
 * the first touch wakes the panel exactly as it does from the others. What
 * this layer owns is the rotation.
 *
 * Three rules shape it, all learned elsewhere in this codebase:
 *
 * - **The next photo is decoded off-screen before the swap.** The camera
 *   widget's double-buffered still exists because a wall that blinks between
 *   frames reads as broken; the same is true tenfold for a photo frame, whose
 *   entire job is the transition. Two stacked <img>s, and the hidden one gets
 *   the next picture, `decode()`s, and only then trades places.
 *
 * - **Visibility is a class, never `[hidden]`.** The global
 *   `[hidden] { display: none !important }` beats any opacity rule, so an
 *   attribute-hidden buffer would yank out of layout and the cross-fade the
 *   stylesheet promises would never run — the exact bug the camera's
 *   JPEG-to-stream handover had.
 *
 * - **Drift is transform-only and tier-gated.** The slow Ken Burns push is
 *   applied through `motionProfile()`: a tier with no transforms to spend
 *   (a Pi Zero, or anyone asking for reduced motion) shows still photos with
 *   plain cross-fades, which is a photo frame, not a degraded one.
 *
 * Short video clips (#83, the screensaver's "Include videos"; core/clips.js)
 * come in the manifest with a poster: the poster is shown like any photo,
 * then the clip plays over it, muted, once, and the rotation moves on when
 * it ends. A weak screen leaves the clips out.
 *
 * The manifest is polled gently. The server's ETag makes an unchanged album
 * cost a revalidation round trip, and the browser's HTTP cache handles the
 * If-None-Match dance on its own — the code here just asks again every so
 * often and applies whatever comes back.
 */

import { everyMinute } from '../core/minute.js';
import { onAlerts, sinceText, visibleAlerts } from '../core/alerts.js';
import { canPlayClips, playable, playClip } from '../core/clips.js';
import { el, setText } from '../core/dom.js';
import { onFrameDirective } from '../core/frame-bus.js';
import { decodeWithin } from '../core/picture-bg.js';
import { formatTime } from '../core/format.js';
import { motionProfile, settleRepaint } from '../core/motion.js';
import { formatLocale } from '../core/i18n.js';
import { photoLine } from '../core/photo-caption.js';
import { onNowPlayingShown } from '../core/now-playing-pref.js';
import { restPlaying } from './rest-playing.js';
import { blurUrl } from '../pages/frame-look.js';

/** A crop point as the server writes it: two percentages. */
const FOCUS = /^\d{1,3}(\.\d)?% \d{1,3}(\.\d)?%$/;

/** How long each photo holds the wall. Slow on purpose: this is furniture. */
export const DWELL_MS = 45_000;
/** How often to ask whether the album changed. The ETag makes this cheap. */
const MANIFEST_MS = 15 * 60 * 1000;
/** How often the clock overlay moves, for burn-in. The photos themselves are
 *  full-refresh, so the clock is the only thing that could etch. */
const DRIFT_MS = 5 * 60 * 1000;

/**
 * Resting places for the clock, same trick as ambient's ANCHORS: percentages
 * plus a matching translate keep it wholly on screen without measuring.
 * Corners and edge midpoints, walked in an order that never lands in the
 * same region twice running.
 */
const ANCHORS = [
  { x: 6, y: 90 }, { x: 94, y: 8 }, { x: 6, y: 8 },
  { x: 94, y: 90 }, { x: 50, y: 92 }, { x: 6, y: 50 },
];

export class PhotoFrame {
  /**
   * @param {object} options
   * @param {{ getPhotoManifest: () => Promise<Array|null> }} options.api
   * @param {() => object} [options.getStates] the screen's states, for the
   *   line that says what is playing (#202); without it there is no line
   */
  constructor({ api = null, getStates = null, doc = globalThis.document } = {}) {
    this._api = api;
    this._getStates = getStates;
    this._doc = doc;
    this._photos = [];
    this._index = -1;
    this._anchor = 0;
    /** Which buffer currently shows. The other is the preload target. */
    this._front = 0;
    this._root = null;
    this._refs = null;
    this._timers = [];
    this._destroyed = false;
    /** Alternates so consecutive photos drift opposite ways. */
    this._kenburns = 0;
    /** Guards overlapping advances: a slow decode must not race the timer. */
    this._advancing = false;
    /** The clip playing (#83): its stop function, a token for a stale end. */
    this._stopClip = null;
    this._clipToken = 0;
    this._clipPlaying = false;
    this._clips = false;
    /** The manifest asked to hear what is shown ("No repeats", #122), and
     *  whether this wall's screensaver captions its photos. */
    this._report = false;
    this._caption = false;
    this._captionToken = 0;
  }

  /** Build the layer. The caller mounts and owns it. */
  render() {
    const buffers = [
      el('img', { class: 'hd-photoframe__img', attrs: { alt: '', decoding: 'async' } }),
      el('img', { class: 'hd-photoframe__img', attrs: { alt: '', decoding: 'async' } }),
    ];
    // Behind a child's drawing, its own blurred copy, so the glass around it
    // is its colors and not bars (#240): one under each buffer, the server's
    // small `size=blur` picture, each just under its buffer and swapped with it.
    const fills = [
      el('img', { class: 'hd-photoframe__fill', attrs: { alt: '', decoding: 'async', 'aria-hidden': 'true' } }),
      el('img', { class: 'hd-photoframe__fill', attrs: { alt: '', decoding: 'async', 'aria-hidden': 'true' } }),
    ];
    // A clip plays here, over the poster in the front buffer (#83).
    const clip = el('video', { class: 'hd-photoframe__clip', attrs: { muted: '', playsinline: '', preload: 'auto', 'aria-hidden': 'true' } });
    this._clips = canPlayClips({ doc: this._doc });
    const time = el('div', { class: 'hd-photoframe__time' });
    const date = el('div', { class: 'hd-photoframe__date' });
    // One of today's memories, and when and where the photo was taken when
    // the screensaver asks for captions (#122). Empty takes no room.
    const caption = el('div', { class: 'hd-photoframe__caption' });
    // What is playing, said once and quietly under the clock (#202), as the
    // ambient face says it. It drifts with the clock, so it cannot etch.
    const playing = el('div', { class: 'hd-photoframe__playing' });
    const clock = el('div', { class: 'hd-photoframe__clock', children: [time, date, caption, playing] });
    /* A gradient under the corner furniture, not over the whole photograph.
     *
     * The clock carries a text shadow, which is enough over a busy image and
     * not enough over a bright evenly-lit one — a white sky takes the shadow and
     * gives back a gray smudge. The artifact's answer is a scrim, and it is why
     * its clock is readable over every photograph rather than most of them. */
    const scrim = el('div', { class: 'hd-photoframe__scrim' });
    // "Idle faces report too": the same exceptions the ambient face carries, in
    // the same chip shape, opposite the clock.
    const alerts = el('div', { class: 'hd-photoframe__alerts' });

    this._root = el('div', {
      class: 'hd-photoframe',
      children: [fills[0], buffers[0], fills[1], buffers[1], clip, scrim, clock, alerts],
    });
    this._refs = { buffers, fills, clip, time, date, caption, playing, clock, scrim, alerts };

    this._paintClock();
    this._paintAlerts();
    // Repainted when the server's alert set changes rather than on the tick: a
    // door unlocking at 3am belongs on the glass now, not in fifty seconds.
    this._offAlerts = onAlerts(() => this._paintAlerts());
    // The screen's Now Playing switched in the admin (#202): the line goes or comes now.
    this._offShown = onNowPlayingShown(() => this._paintPlaying());
    // "Next photo" from the server (an assistant, Home Assistant): the same
    // `frame` directive a Frame gets (core/frame-bus.js), heard while resting.
    this._offDirectives = onFrameDirective((directive) => {
      if (directive?.type === 'frame' && directive.action === 'next') this._advance();
    });
    this._place();
    // On the minute boundary (core/minute.js), as every other clock on the wall:
    // a 20 s interval from mount turned the minute up to 20 s late.
    const stopMinute = everyMinute(() => this._paintClock());
    this._timers.push({ stop: stopMinute });
    this._every(DRIFT_MS, () => {
      this._anchor = (this._anchor + 1) % ANCHORS.length;
      this._place();
    });

    // The album, then the rotation. Nothing waits on the fetch: the clock is
    // already painting, which is also the whole face when the album is empty.
    this._loadManifest().then(() => this._advance());
    this._every(MANIFEST_MS, () => this._loadManifest());
    this._dwell(DWELL_MS);

    return this._root;
  }

  destroy() {
    this._destroyed = true;
    this._endClip();
    // A subscription that outlives its face repaints a detached node forever.
    this._offAlerts?.();
    this._offAlerts = null;
    this._offDirectives?.();
    this._offDirectives = null;
    this._offShown?.();
    this._offShown = null;
    for (const timer of this._timers) {
      if (typeof timer?.stop === 'function') timer.stop();
      else clearInterval(timer);
    }
    this._timers = [];
    this._root?.remove();
    this._root = null;
    this._refs = null;
  }

  // --- internals --------------------------------------------------------

  _every(ms, fn) {
    const timer = setInterval(fn, ms);
    timer?.unref?.();
    this._timers.push(timer);
  }

  /** (Re)start the rotation at `ms` a photo: the screensaver profile's pace. */
  _dwell(ms) {
    if (ms === this._dwellMs) return;
    this._dwellMs = ms;
    if (this._dwellTimer) {
      clearInterval(this._dwellTimer);
      this._timers = this._timers.filter((t) => t !== this._dwellTimer);
    }
    this._every(ms, () => this._advance());
    this._dwellTimer = this._timers.at(-1);
  }

  async _loadManifest() {
    const body = await this._api?.getPhotoManifest?.();
    if (this._destroyed) return;
    // The manifest carries the wall's screensaver profile's pace beside the
    // photos (api/photos.py); a bare list is the older answer.
    const photos = Array.isArray(body) ? body : body?.photos;
    const seconds = Array.isArray(body) ? 0 : Number(body?.interval_seconds);
    if (seconds > 0) this._dwell(seconds * 1000);
    // `null` is "could not reach the server", which is not "the album is
    // empty" — keep rotating what we have rather than blanking the wall
    // because the backend restarted.
    if (Array.isArray(photos)) {
      this._report = !Array.isArray(body) && Boolean(body?.report);
      this._caption = !Array.isArray(body) && Boolean(body?.caption);
      // With "No repeats" the list starts with what this wall has not shown
      // (api/photos.py): walked from the top again, not from where the old
      // list was left.
      if (this._report) this._index = -1;
      const listed = photos.filter((photo) => photo?.url);
      this._photos = playable(listed, this._clips);
      // Clips this wall will not play have had their turn as far as the
      // round goes: left unsaid, they would stay "not shown yet" for good.
      if (this._report && listed.length > this._photos.length) {
        this._say(listed.filter((photo) => !this._photos.includes(photo)).map((photo) => photo.id));
      }
      this._root?.classList.toggle('hd-photoframe--empty', this._photos.length === 0);
    }
  }

  /**
   * Show the next photo: decode it into the hidden buffer, then cross-fade.
   */
  async _advance() {
    // A clip moves the rotation on itself when it ends (_startClip).
    if (this._destroyed || this._advancing || this._clipPlaying || !this._refs) return;
    const count = this._photos.length;
    if (count === 0) return;
    // One photo: it is already up, and re-fading a picture into itself reads
    // as a glitch. (The first show still runs, when nothing is up yet.)
    if (count === 1 && this._index === 0) return;

    this._advancing = true;
    try {
      // The end of the list with "No repeats": every photo has had its
      // turn, and the server has the next round's order.
      if (this._report && this._index >= count - 1) await this._loadManifest();
      if (this._destroyed || !this._refs) return;
      await this._walk();
    } finally {
      this._advancing = false;
    }
  }

  /** Try the entries after the one showing until one makes it up. */
  async _walk() {
    const count = this._photos.length;
    // Walk the manifest's order — the server already shuffled it, stably —
    // trying successive entries so one broken file skips rather than stalls.
    for (let attempt = 0; attempt < count; attempt += 1) {
      const nextIndex = (this._index + 1 + attempt) % count;
      const entry = this._photos[nextIndex];
      const url = entry?.url;
      if (!url) continue;
      if (await this._show(url, entry?.focus, Boolean(entry?.drawing))) {
        this._index = nextIndex;
        if (entry.video && this._clips) this._startClip(entry);
        this._shown(entry);
        return;
      }
      // One that will not decode has had its turn too.
      if (this._report && entry?.id) this._say([entry.id]);
    }
    // Every photo failed to decode. Keep whatever is on screen; the next
    // tick tries again, and the manifest poll may bring a healthier album.
  }

  /** Tell the server these were shown, for "No repeats" (#122). Not waited
   *  for: a report that does not arrive costs a repeat, not a photo. */
  _say(ids) {
    if (ids.length) Promise.resolve(this._api?.reportPhotosShown?.(ids)).catch(() => {});
  }

  /** `entry` is on the glass: say so to the server when it asked, and write
   *  its line under the clock (a memory, a caption), or clear the last one. */
  _shown(entry) {
    if (this._report && entry?.id) this._say([entry.id]);
    const token = ++this._captionToken;
    const paint = (info) => {
      if (token !== this._captionToken || !this._refs) return;
      // A child's drawing says whose it is and when (#240), captions or not.
      setText(this._refs.caption, photoLine(entry?.memory, info, undefined, entry?.drawing));
    };
    paint(null);
    const [kind, ref] = String(entry?.id ?? '').split(/_(.*)/s);
    if (this._caption && !entry?.drawing && (kind === 'i' || kind === 'v') && ref) {
      Promise.resolve(this._api?.getPhotoInfo?.(kind, ref)).then(paint, () => {});
    }
  }

  /** Play `entry`'s clip over the poster just shown; on when it ends. */
  _startClip(entry) {
    const token = ++this._clipToken;
    this._clipPlaying = true;
    this._stopClip = playClip(this._refs.clip, entry, (played) => {
      if (token !== this._clipToken || this._destroyed) return;
      this._clipPlaying = false;
      // One that would not play leaves its poster up until the next tick.
      if (played) this._advance();
    });
  }

  _endClip() {
    const stop = this._stopClip;
    this._stopClip = null;
    this._clipToken += 1;
    this._clipPlaying = false;
    stop?.();
  }

  /** Load `url` into the back buffer and swap. True when it made it up.
   * `focus`: where to crop it ("48% 30%", backend pictures/focus.py), so a
   * portrait photo on a landscape wall keeps its faces; the middle without one.
   * `whole`: a child's drawing (#240), shown to its edges, not cropped to the
   * glass, over its own blurred copy rather than bars. */
  async _show(url, focus = '', whole = false) {
    const back = this._refs.buffers[1 - this._front];
    back.classList.toggle('is-whole', whole);
    back.style.objectPosition = !whole && typeof focus === 'string' && FOCUS.test(focus) ? focus : '';
    back.src = url;
    const fill = this._refs.fills[1 - this._front];
    if (whole) fill.src = blurUrl(url);
    else fill.removeAttribute('src');
    try {
      // Decoded before it is shown — the swap must be paint-ready, never a
      // white flash while the Pi inflates a JPEG in the compositor's lap.
      // jsdom has no decode(); treat its absence as already-decoded. Raced
      // against a timeout: a decode that never settles held `_advancing` for
      // good, and the frame never turned again.
      await decodeWithin(back);
    } catch {
      // Keep the frame already on screen rather than replacing a photo with
      // no photo.
      return false;
    }
    if (this._destroyed) return false;
    // The fill is tiny: decoded in a moment, and not worth failing a drawing over.
    if (whole) await decodeWithin(fill, 3000).catch(() => {});
    if (this._destroyed) return false;

    const front = this._refs.buffers[this._front];
    // The drift costs a compositor transform for the whole dwell, so it is
    // asked for per swap, not assumed: the tier can change under a running
    // frame (the controller demotes a stuttering panel), and reduced motion
    // always wins.
    back.classList.remove('is-kb-a', 'is-kb-b');
    if (motionProfile(this._doc).transforms) {
      // The buffers alternate strictly, so a buffer tends to get the same
      // drift class it had last time — and a class removed and re-added in
      // the same frame never restarts its animation. The reflow read between
      // the two is what makes the browser commit the removal; without it
      // every photo after the first two would sit frozen at the drift's end.
      void back.offsetWidth;
      back.classList.add(this._kenburns % 2 ? 'is-kb-b' : 'is-kb-a');
      this._kenburns += 1;
    }
    // The clip over the photo leaving goes with it.
    this._endClip();
    back.classList.add('is-shown');
    front.classList.remove('is-shown');
    fill.classList.toggle('is-shown', whole);
    this._refs.fills[this._front].classList.remove('is-shown');
    this._front = 1 - this._front;
    return true;
  }

  /** What is wrong, opposite the clock. Nothing at all when nothing is. */
  _paintAlerts() {
    if (!this._refs?.alerts) return;
    this._refs.alerts.replaceChildren(
      ...visibleAlerts().slice(0, 2).map((alert) => {
        const since = sinceText(alert.seconds);
        return el('span', {
          class: ['hd-photoframe__alert', `is-${alert.severity ?? 'warning'}`],
          text: since ? `${alert.text} · ${since}` : alert.text,
        });
      }),
    );
  }

  _paintClock() {
    if (!this._refs) return;
    const now = new Date();
    // The meridiem set small beside the digits — ambient's treatment, for the
    // same reason: as one string the P of PM leans into the date below.
    const clock = formatTime(now);
    const meridiem = clock.match(/^(.*?)\s*(AM|PM)$/i);
    if (meridiem) {
      this._refs.time.replaceChildren(
        meridiem[1],
        el('span', { class: 'hd-photoframe__ampm', text: meridiem[2].toLowerCase() }),
      );
    } else {
      setText(this._refs.time, clock);
    }
    setText(
      this._refs.date,
      now.toLocaleDateString(formatLocale(), { weekday: 'long', month: 'long', day: 'numeric' }),
    );
    this._paintPlaying();
    // Over a turning photo the swapchain never rests: the minute into every buffer.
    settleRepaint(this._refs.clock);
  }

  /**
   * What is playing, on the minute with the clock (#202): the resting faces'
   * shared line (./rest-playing.js). Not where the now-playing bar rides this
   * face (a board with the dock, chrome/dock.css): that already says it.
   */
  _paintPlaying() {
    if (!this._refs) return;
    const docked = this._doc?.querySelector?.('.hd-dock:not([hidden])');
    const said = this._getStates && !docked ? restPlaying(this._getStates()) : null;
    setText(this._refs.playing, said?.text ?? '');
  }

  _place() {
    if (!this._refs) return;
    const anchor = ANCHORS[this._anchor] ?? ANCHORS[0];
    this._refs.clock.style.left = `${anchor.x}%`;
    this._refs.clock.style.top = `${anchor.y}%`;
    this._refs.clock.style.transform = `translate(-${anchor.x}%, -${anchor.y}%)`;
  }
}
