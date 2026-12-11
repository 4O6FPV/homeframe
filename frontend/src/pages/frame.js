/**
 * The Frame — a display-only photo frame (models/frame.py, core/frames.py).
 *
 * The one widget on the built-in frame board. The server fills its config
 * from the screen's Frame settings when it connects, so this file holds no
 * settings of its own:
 *
 *   interval_seconds  how long a photo shows (the manifest's pace wins)
 *   transition        crossfade | kenburns | slide | blur | stack | shuffle
 *   fit               auto | blur | crop: never black bars
 *   extras            { time, date, weather, next_event, caption, caption_place,
 *                       memories: today's memories say so in the corner (#122) }
 *   corner            where the extras sit
 *   weather, calendars
 *   dim               { start, end, level }: a dimmer stretch of the day
 *   brightness        the day level, where the page dims
 *   page_dims         no backlight to set: the page draws dims itself
 *   paused            a pause from the admin or Home Assistant
 *   order             shuffle (a new order each round) | album (#55) |
 *                     newest | oldest (the server's order by date, #83)
 *   pair_portraits    two portraits side by side on a wide screen (#55)
 *
 * What it shares with the resting photo frame (runtime/photoframe.js): the
 * next photo is decoded off the glass before the swap, visibility is a class,
 * and every move is opacity or transform, so a Pi 4 composites it without
 * painting. Reduced motion (the browser's setting or a low tier) turns every
 * transition into a plain fade and the slow pan off.
 *
 * A short video clip (#83, the Frame's "Include videos"; core/clips.js) shows
 * like a photo: its poster is decoded and changed to, then the clip plays
 * over it, muted, once, and the Frame moves on when it ends rather than at
 * the photo pace. A weak screen leaves the clips out.
 *
 * Nothing on it is pressed: no buttons, no focus ring, no cursor
 * (`hd-display-only` on the document). The screen's night, presence and
 * brightness are the server's, as for every screen.
 */

// The Frame's own stylesheet, fetched with it and never by another screen: not
// in runtime.css, so the screens' start-up budget does not carry it (NFR-2).
import frameCssUrl from './frame.css?url';
import { canPlayClips, playable, playClip } from '../core/clips.js';
import { el } from '../core/dom.js';
import { onFrameDirective } from '../core/frame-bus.js';
import { t } from '../core/i18n.js';
import { everyMinute } from '../core/minute.js';
import { motionProfile } from '../core/motion.js';
import { decodeWithin } from '../core/picture-bg.js';
import { isResting } from '../core/rest.js';
import { photoLine } from '../core/photo-caption.js';
import { createCorner } from './frame-corner.js';
import { blurUrl, fitFor, inkFor, pageLevel, refOf, transitionFor } from './frame-look.js';
import { Round, partnerFor } from './frame-order.js';

/** How long a change takes on the glass, per transition (frame.css matches). */
export const CHANGE_MS = { crossfade: 1600, kenburns: 1600, slide: 1100, blur: 2100, stack: 1300 };
/** A crop point as the server writes it (pictures/focus.py). */
const FOCUS = /^\d{1,3}(\.\d)?% \d{1,3}(\.\d)?%$/;
/** How often to ask whether the photos changed. The ETag makes this cheap. */
const MANIFEST_MS = 15 * 60 * 1000;
/** How often to read the next event. */
const EVENTS_MS = 10 * 60 * 1000;
/** Burn-in care for the corner: a few pixels, every few minutes. */
const DRIFT_MS = 4 * 60 * 1000;
const DRIFTS = [[0, 0], [6, -4], [-4, -8], [8, 4], [-6, 2]];

function slide() {
  const fill = el('img', { class: 'hd-frame__fill', attrs: { alt: '', decoding: 'async', 'aria-hidden': 'true' } });
  const photo = el('img', { class: 'hd-frame__photo', attrs: { alt: '', decoding: 'async', 'aria-hidden': 'true' } });
  // The second of two portraits side by side (frame-order.js partnerFor).
  const second = el('img', { class: ['hd-frame__photo', 'hd-frame__photo--second'], attrs: { alt: '', decoding: 'async', 'aria-hidden': 'true' } });
  // A clip plays here, over its poster (`photo`), once it is playing.
  const clip = el('video', { class: 'hd-frame__clip', attrs: { muted: '', playsinline: '', preload: 'auto', 'aria-hidden': 'true' } });
  const scrim = el('div', { class: 'hd-frame__scrim' });
  const root = el('div', { class: 'hd-frame__slide', children: [fill, photo, second, clip, scrim] });
  return { root, fill, photo, second, clip, scrim };
}

let styles = null;
/** Put the Frame's stylesheet on the page once; resolves when it has loaded. */
export function frameStyles(doc = globalThis.document) {
  if (styles) return styles;
  const link = doc.createElement('link');
  link.rel = 'stylesheet';
  link.href = frameCssUrl;
  link.dataset.hdFrame = '';
  styles = new Promise((resolve) => {
    link.addEventListener('load', resolve, { once: true });
    // A stylesheet that will not load must not keep the photos off the glass.
    link.addEventListener('error', resolve, { once: true });
    setTimeout(resolve, 3000);
  });
  doc.head.append(link);
  return styles;
}

export function createFrameFace(ctx) {
  frameStyles(globalThis.document);
  const config = ctx.config ?? {};
  const api = ctx.api ?? null;
  const doc = globalThis.document;
  const extras = config.extras ?? { time: true };
  const corner = createCorner(extras);
  const slides = [slide(), slide()];
  const dim = el('div', { class: 'hd-frame__dim' });
  const empty = el('div', { class: 'hd-frame__empty', text: t('frame.empty') });
  const root = el('div', {
    class: 'hd-frame',
    attrs: { role: 'img', 'aria-label': t('frame.label') },
    children: [...slides.map((s) => s.root), empty, corner.root, dim],
  });
  root.dataset.corner = config.corner ?? 'bottom_left';
  root.dataset.ink = 'light';
  doc?.documentElement?.classList.add('hd-display-only');

  const round = new Round({ order: config.order ?? 'shuffle' });
  const aspects = new Map();
  /** A photo's width / height: the manifest's when it says, else decoded once. */
  const aspectOf = async (entry) => {
    if (Number(entry?.aspect) > 0) return Number(entry.aspect);
    if (aspects.has(entry.id)) return aspects.get(entry.id);
    const probe = new Image();
    probe.src = entry.url;
    const ratio = await decodeWithin(probe, 8000)
      .then(() => probe.naturalWidth / probe.naturalHeight, () => Number.NaN);
    aspects.set(entry.id, ratio);
    return ratio;
  };
  const glassAspect = () => (root.clientWidth || globalThis.innerWidth || 16) / (root.clientHeight || globalThis.innerHeight || 9);

  const w = {
    photos: [],
    index: -1,
    history: [],
    front: 0,
    interval: Math.max(5, Number(config.interval_seconds) || 30) * 1000,
    paused: Boolean(config.paused),
    advancing: false,
    destroyed: false,
    lastTransition: null,
    sent: Number(config.brightness) || 100,
    drift: 0,
    timers: [],
    dwell: null,
    /** The clip on the glass: its stop function, and a token so a clip that
     *  ends after the Frame moved on (a "next" from the admin) is ignored. */
    stopClip: null,
    clipToken: 0,
    clipPlaying: false,
    clips: canPlayClips({ doc }),
    /** The manifest asked to be told what is shown (#122, "No repeats"). */
    report: false,
  };

  const later = (fn, ms) => {
    const id = setTimeout(fn, ms);
    w.timers.push(id);
    return id;
  };

  const paintDim = () => {
    const level = pageLevel({ dim: config.dim, sent: w.sent, pageDims: config.page_dims !== false });
    dim.style.opacity = String(Math.round((1 - level) * 100) / 100);
  };

  const schedule = () => {
    clearTimeout(w.dwell);
    // A clip moves the Frame on itself when it ends (startClip).
    if (w.paused || w.destroyed || w.clipPlaying) return;
    w.dwell = setTimeout(() => {
      // Resting (the night's black face, presence off): no point turning
      // photos nobody can see. Looked at again at the next dwell.
      if (isResting()) schedule();
      else advance(1);
    }, w.interval);
  };

  async function loadPhotos() {
    const body = await api?.getPhotoManifest?.();
    if (w.destroyed) return;
    const seconds = Number(body?.interval_seconds);
    if (seconds > 0) w.interval = Math.max(5, seconds) * 1000;
    // null is "could not reach the server": keep turning what we have.
    if (Array.isArray(body?.photos)) {
      const listed = body.photos.filter((photo) => photo?.url);
      w.photos = playable(listed, w.clips);
      // The server's order is kept as it is when it says so, and it is told
      // what was shown when it asks (#122: no repeats, memories first).
      w.report = Boolean(body.report);
      // Clips this screen will not play have had their turn as far as the
      // round goes: left unsaid, they would stay "not shown yet" for good.
      if (listed.length > w.photos.length) reportShown(...listed.filter((photo) => !w.photos.includes(photo)));
      round.setShuffle((config.order ?? 'shuffle') === 'shuffle' && !body.ordered);
      round.load(w.photos);
      root.classList.toggle('is-empty', w.photos.length === 0);
    }
  }

  async function captionFor(entry) {
    const [kind, ref] = refOf(entry);
    const info = extras.caption && !entry.drawing && (kind === 'i' || kind === 'v')
      ? await api?.getPhotoInfo?.(kind, ref) : null;
    // One of today's memories says so, with or without the caption (#122);
    // so does a child's drawing, whose it is and when (#240).
    return photoLine(entry.memory, info, undefined, entry.drawing);
  }

  /** Tell the server what is on the glass, for "No repeats" (#122). Not
   *  waited for: a report that does not arrive costs a repeat, not a photo. */
  function reportShown(...entries) {
    if (!w.report) return;
    const ids = entries.filter(Boolean).map((entry) => entry.id);
    if (ids.length) Promise.resolve(api?.reportPhotosShown?.(ids)).catch(() => {});
  }

  /** Play the clip of `entry` on `slide` (the one just shown); the Frame
   *  moves on when it ends. One that will not play leaves its poster up for
   *  the photo pace. */
  function startClip(entry, slide) {
    const token = ++w.clipToken;
    w.clipPlaying = true;
    w.stopClip = playClip(slide.clip, entry, (played) => {
      if (token !== w.clipToken || w.destroyed) return;
      w.clipPlaying = false;
      if (w.paused) return;
      if (!played) { schedule(); return; }
      // The clip holds its last frame while the next one comes.
      clearTimeout(w.dwell);
      if (isResting()) schedule();
      else advance(1);
    });
  }

  /** The clip on the glass, unloaded (once the change away from it is done). */
  function endClip() {
    const stop = w.stopClip;
    w.stopClip = null;
    w.clipToken += 1;
    w.clipPlaying = false;
    return stop ?? (() => {});
  }

  /** Decode `entry` into the back slide and change to it. */
  async function show(entry, partner = null) {
    const back = slides[1 - w.front];
    const front = slides[w.front];
    back.root.classList.remove('is-shown', 'is-leaving', 'is-entering', 'is-kb-a', 'is-kb-b', 'is-veiled');
    back.fill.src = blurUrl(entry.url);
    back.photo.src = entry.url;
    if (partner) back.second.src = partner.url;
    try {
      await decodeWithin(back.photo);
      if (partner) await decodeWithin(back.second);
    } catch {
      return false;
    }
    if (w.destroyed) return false;
    // The fill is tiny: decoded in a moment, and not worth failing a photo over.
    await decodeWithin(back.fill, 3000).catch(() => {});

    // Two portraits share the glass, each cropped to its half around its focus.
    // A drawing is shown whole, over its own blurred fill: its edge is part of it (#240).
    const fit = partner ? 'crop' : fitFor(entry.drawing ? 'blur' : config.fit ?? 'auto', back.photo.naturalWidth / back.photo.naturalHeight, glassAspect());
    back.root.dataset.fit = fit;
    back.root.dataset.pair = partner ? '1' : '';
    back.photo.style.objectPosition = fit === 'crop' && FOCUS.test(entry.focus ?? '') ? entry.focus : '';
    back.second.style.objectPosition = partner && FOCUS.test(partner.focus ?? '') ? partner.focus : '';
    const ink = inkFor(entry.tone, root.dataset.corner);
    if (ink.scrim) back.scrim.style.setProperty('--hd-frame-scrim', ink.scrim);
    else back.scrim.style.removeProperty('--hd-frame-scrim');
    back.scrim.style.setProperty('--hd-frame-scrim-strength', String(ink.strength));
    const caption = await captionFor(entry);
    if (w.destroyed) return false;
    const stopLeaving = endClip();

    const motion = motionProfile(doc).transforms;
    const name = transitionFor(config.transition ?? 'crossfade', { motion, last: w.lastTransition });
    w.lastTransition = name;
    root.dataset.transition = name;
    root.style.setProperty('--hd-frame-dwell', `${Math.round((w.interval + CHANGE_MS[name]) / 1000)}s`);
    // A clip does not pan: it would jump from the moving poster to the still clip.
    if (name === 'kenburns' && !entry.video) {
      // A class removed and added in one frame does not restart its animation:
      // the read between makes the browser take the removal (photoframe.js).
      void back.root.offsetWidth;
      back.root.classList.add(w.history.length % 2 ? 'is-kb-b' : 'is-kb-a');
    }
    if (name === 'blur') {
      // Dissolve through a blur: the photo leaving softens into its own
      // blurred copy, that gives way to the next one's, which sharpens.
      front.root.classList.add('is-veiled');
      back.root.classList.add('is-veiled');
      later(() => {
        back.root.classList.add('is-entering', 'is-shown');
        front.root.classList.remove('is-shown');
        front.root.classList.add('is-leaving');
      }, 700);
      later(() => back.root.classList.remove('is-veiled'), 1400);
    } else {
      back.root.classList.add('is-entering');
      void back.root.offsetWidth;
      back.root.classList.add('is-shown');
      front.root.classList.remove('is-shown');
      front.root.classList.add('is-leaving');
    }
    // The words change color with the photo under them, as it arrives.
    later(() => {
      root.dataset.ink = ink.ink;
      corner.caption(caption);
    }, name === 'blur' ? 700 : Math.round(CHANGE_MS[name] / 3));
    later(() => {
      front.root.classList.remove('is-leaving', 'is-veiled', 'is-kb-a', 'is-kb-b');
      back.root.classList.remove('is-entering');
      stopLeaving();
    }, CHANGE_MS[name] + 50);
    w.front = 1 - w.front;
    if (entry.video && !partner) startClip(entry, back);
    return true;
  }

  /** One photo on (step 1) or back (step -1), skipping any that will not decode. */
  async function advance(step) {
    if (w.destroyed || w.advancing) return;
    const count = w.photos.length;
    if (!count) { schedule(); return; }
    if (count === 1 && w.index === 0) { schedule(); return; }
    w.advancing = true;
    try {
      if (step < 0 && w.history.length > 1) {
        w.history.pop();
        const back = w.history.at(-1);
        const at = w.photos.findIndex((photo) => photo.id === back);
        if (at >= 0 && (await show(w.photos[at]))) w.index = at;
        return;
      }
      // The round's next photo (frame-order.js), and a second portrait
      // beside it when the glass is wide and pairing is on; one that will
      // not decode is skipped for this round rather than stalling it.
      // Every photo has had its turn: the server has the next round's order.
      const reloaded = w.report && round.done();
      if (reloaded) await loadPhotos();
      const left = round.upcoming();
      // The new round must not open with the photo still on the glass.
      if (reloaded && left.length > 1 && left[0].id === round.last) left.push(left.shift());
      for (let at = 0; at < left.length; at += 1) {
        const entry = left[at];
        const partner = config.pair_portraits === false ? null
          : await partnerFor(entry, left.slice(at + 1), glassAspect(), aspectOf);
        if (await show(entry, partner)) {
          round.mark(entry, partner);
          reportShown(entry, partner);
          w.index = w.photos.indexOf(entry);
          w.history.push(entry.id);
          if (w.history.length > 50) w.history.shift();
          return;
        }
        round.mark(entry);
        // One that will not decode has had its turn too.
        reportShown(entry);
      }
    } finally {
      w.advancing = false;
      schedule();
    }
  }

  async function loadEvents() {
    if (!extras.next_event || !(config.calendars ?? []).length || !api?.getCalendarEvents) return;
    const now = new Date();
    const until = new Date(now.getTime() + 2 * 24 * 3600 * 1000);
    try {
      corner.events(await api.getCalendarEvents(config.calendars, now, until));
    } catch {
      // The corner keeps what it had: a calendar that did not answer once is
      // not a day with nothing on it.
    }
  }

  const stopMinute = everyMinute(() => { corner.tick(); paintDim(); });
  const manifest = setInterval(() => loadPhotos(), MANIFEST_MS);
  const events = setInterval(() => loadEvents(), EVENTS_MS);
  const drift = setInterval(() => {
    w.drift = (w.drift + 1) % DRIFTS.length;
    const [x, y] = DRIFTS[w.drift];
    corner.root.style.transform = `translate(${x}px, ${y}px)`;
  }, DRIFT_MS);
  const stopDirectives = onFrameDirective((directive) => {
    if (directive.type === 'brightness') {
      w.sent = Number(directive.percent) || 100;
      paintDim();
    } else if (directive.type === 'screen_power' && directive.on) {
      w.sent = Number(config.brightness) || 100;
      paintDim();
    } else if (directive.type === 'frame') {
      const { action } = directive;
      const playing = slides[w.front].clip;
      if (action === 'pause') { w.paused = true; clearTimeout(w.dwell); if (w.clipPlaying) playing.pause?.(); }
      else if (action === 'resume') {
        w.paused = false;
        if (w.clipPlaying) playing.play?.()?.catch?.(() => {});
        else schedule();
      }
      else if (action === 'next') advance(1);
      else if (action === 'previous') advance(-1);
      else if (action === 'photos') loadPhotos().then(() => { round.restart(); w.index = -1; advance(1); });
      root.classList.toggle('is-paused', w.paused);
    }
  });

  corner.tick();
  corner.states(ctx.states ?? {}, config);
  paintDim();
  root.classList.toggle('is-paused', w.paused);
  loadPhotos().then(() => advance(1));
  loadEvents();

  return {
    root,
    update(states) { corner.states(states ?? {}, config); },
    /** For tests and the crawl: change now. */
    next: () => advance(1),
    destroy() {
      w.destroyed = true;
      stopMinute?.();
      stopDirectives();
      clearInterval(manifest);
      clearInterval(events);
      clearInterval(drift);
      clearTimeout(w.dwell);
      for (const id of w.timers) clearTimeout(id);
      endClip()();
      doc?.documentElement?.classList.remove('hd-display-only');
    },
  };
}

const frameWidget = {
  type: 'frame',
  displayName: 'Frame',
  category: 'system',
  description: 'A display-only photo frame: the photos full screen, with a quiet corner.',
  defaultSize: { w: 24, h: 14 },
  minSize: { w: 8, h: 6 },
  configSchema: [],
  // The weather it reads can be any weather entity in view.
  watchesEverything: true,

  render(ctx) {
    const face = createFrameFace(ctx);
    face.root._face = face;
    face.root._destroy = () => face.destroy();
    face.root._fitPlan = () => ({ regions: [], steps: [] });
    return face.root;
  },

  update(root, ctx) {
    root._face?.update(ctx.states);
  },
};

export default frameWidget;
