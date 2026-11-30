/**
 * Dashboard backgrounds — FR-B-7.
 *
 * "solid/gradient/image/camera + blur/dim + night variant"
 *
 * The night variant is the part that matters on a wall panel and the part
 * that is easy to get wrong. §7 warns against "animations that flash on panels
 * at night", and a bedroom panel at full brightness at 3am is the same problem
 * in a different form. The variant is applied by *time*, re-evaluated on a
 * timer, so a panel that has been on since morning still dims at night without
 * anyone reloading it.
 *
 * A camera background is a live stream, so it goes through the same stream
 * manager as camera widgets (NFR-3) rather than opening an uncounted feed —
 * otherwise the concurrent-stream cap would be a lie.
 */

import { el, safeUrl } from '../core/dom.js';
import { decodeWithin } from '../core/picture-bg.js';
import { refreshGlass } from '../core/glass.js';
import { isResting, onWake, restFace } from '../core/rest.js';
import { isDetailOpen } from '../detail/screen.js';
import { withBase } from '../core/base.js';

/** How often the night variant is re-checked. A minute is plenty. */
const VARIANT_INTERVAL_MS = 60_000;

/** How long an album photo stays before the next fades in, when neither the
 *  board nor the wall's screensaver says. */

/**
 * The rendition a screen needs: "sd" (1280 px) where the glass is no wider than
 * that in device pixels, else "hd" (1920 px). The desk (1280x720, a Pi 3
 * compositing in software) decoded and scaled the 1920x1440 photo at every
 * wake from its dark rest, most of a 600 ms tap-to-first-frame (2026-11-27);
 * a picture at the screen's own width is less to decode, to scale and to keep.
 */
export function photoSize(win = globalThis.window) {
  const px = Math.max(win?.innerWidth || 0, win?.innerHeight || 0) * (win?.devicePixelRatio || 1);
  return px > 0 && px <= 1280 ? 'sd' : 'hd';
}

export const photoUrl = (ref, size = photoSize()) => withBase(`/api/wallpapers/img/${ref}?size=${size}`);

export const ALBUM_ROTATE_MS = 15 * 60 * 1000;

/**
 * How long each album photo stays, in ms; 0 = it never changes.
 *
 * The board's own `rotate_minutes` (admin → Appearance → Background) first,
 * 0 meaning one photo for good; then the wall's screensaver pace that the
 * server adds (core/screensavers.py board_for_wall); then a quarter hour.
 */
export function albumRotateMs(background) {
  const minutes = background?.rotate_minutes;
  if (minutes !== null && minutes !== undefined && minutes !== '' && Number.isFinite(Number(minutes))) {
    return Math.min(1440, Math.max(0, Number(minutes))) * 60_000;
  }
  const seconds = Number(background?.interval_seconds);
  return seconds > 0 ? seconds * 1000 : ALBUM_ROTATE_MS;
}

/**
 * How much shade the words need over this photo, 0.2 to 0.7.
 *
 * Sampled from the region the glance writes on (left 55%, top 75%: a bedside
 * clock's lines run that far down) at 32x18:
 * mean relative luminance, and how busy it is (the spread between those
 * samples). A bright glacier asks for 0.7; a night sky for the floor; a
 * stained-glass window, medium on average but every cell light against dark,
 * asks for more than its mean says — its words were unreadable at the mean's
 * shade (living-room tablet, 2026-10-31). Same-origin, so the canvas is never
 * tainted; if it is anyway, the middle of the range is the answer.
 */
export function shadeFor(image) {
  try {
    const canvas = document.createElement('canvas');
    canvas.width = 32;
    canvas.height = 18;
    const g = canvas.getContext('2d', { willReadFrequently: true });
    g.drawImage(image, 0, 0, 32, 18);
    const { data } = g.getImageData(0, 0, 18, 14);
    const values = [];
    for (let i = 0; i < data.length; i += 4) {
      values.push((0.2126 * data[i] + 0.7152 * data[i + 1] + 0.0722 * data[i + 2]) / 255);
    }
    const mean = values.reduce((a, b) => a + b, 0) / values.length;
    const spread = Math.sqrt(values.reduce((a, v) => a + (v - mean) ** 2, 0) / values.length);
    return shadeForLuminance(mean, spread);
  } catch {
    return 0.45;
  }
}

/** Undo the page shell's boot photo (api/runtime.py WALL_BOOT_JS). */
function clearBootWall() {
  const root = typeof document !== 'undefined' ? document.documentElement : null;
  if (!root?.classList.contains('hd-wall-boot')) return;
  root.classList.remove('hd-wall-boot');
  root.style.removeProperty('background');
}

/**
 * Mean luminance (0..1) and its spread (standard deviation, 0..0.5) to shade:
 * dark, even photos barely shaded, bright or busy ones well. Capped at 0.75 so
 * the photo is still the picture.
 */
export function shadeForLuminance(luminance, spread = 0) {
  const l = Math.min(1, Math.max(0, Number(luminance) || 0));
  const s = Math.min(0.5, Math.max(0, Number(spread) || 0));
  return Math.round(Math.min(0.75, 0.2 + 0.5 * l + 0.8 * s) * 100) / 100;
}

function shuffled(list) {
  const out = [...list];
  for (let i = out.length - 1; i > 0; i -= 1) {
    const j = Math.floor(Math.random() * (i + 1));
    [out[i], out[j]] = [out[j], out[i]];
  }
  return out;
}

/** How long the album's crossfade is (backgrounds.css), plus a frame or two. */
const ALBUM_FADE_MS = 1600;

/**
 * Take the old album photos off once the new one is really up.
 *
 * On a clock alone (the old photo removed at 1600 ms) a panel whose frames
 * were throttled had not yet run the frame that adds `is-in`: the old photo
 * went, the new one still sat at opacity 0, and the wall was blank until the
 * next turn. Now the old photos leave at the end of the new one's fade
 * (`transitionend`), or, checked after the fade's length, once it reads fully
 * opaque; a fade that has still not landed after a few checks is finished at
 * once (`is-instant`) before anything is removed. The wall is never empty.
 */
function leaveWhenShown(next, old) {
  let done = false;
  let timer = 0;
  let checks = 0;
  const finish = () => {
    if (done) return;
    done = true;
    clearTimeout(timer);
    next.removeEventListener('transitionend', onEnd);
    // A newer turn or a teardown took the new photo away first: leave what is up.
    if (!next.isConnected) return;
    old.forEach((child) => child.remove());
    // What left was under a photo that never changes: draw every buffer again (core/glass.js).
    if (old.length) refreshGlass();
  };
  const onEnd = (event) => {
    if (event.target === next && (!event.propertyName || event.propertyName === 'opacity')
      && next.classList.contains('is-in')) finish();
  };
  next.addEventListener('transitionend', onEnd);
  const check = () => {
    if (done) return;
    if (!next.isConnected) return finish();
    const opacity = Number.parseFloat(globalThis.getComputedStyle?.(next).opacity ?? '1');
    if (next.classList.contains('is-in') && !(opacity < 0.99)) return finish();
    checks += 1;
    if (checks >= 3 || !next.classList.contains('is-in')) {
      // The frame that starts the fade never came (or it is crawling): up at once.
      next.classList.add('is-in', 'is-instant');
      return finish();
    }
    timer = setTimeout(check, ALBUM_FADE_MS / 2);
  };
  timer = setTimeout(check, ALBUM_FADE_MS);
}

export class BackgroundHost {
  /**
   * @param {HTMLElement} target element the background is applied to
   * @param {object} options { isNight, frigate, streams }
   */
  constructor(
    target,
    { isNight = defaultIsNight, frigate = null, streams = null, markerTarget = null } = {},
  ) {
    this._target = target;
    // Where `data-background` goes, when that is not the element being
    // painted. The picture needs a layer the renderer will not wipe; the
    // *marker* needs to be an ancestor of the tiles, because that is the only
    // place a `[data-background] .hd-tile` rule can be written from. Those are
    // two different elements, and conflating them cost a background that
    // vanished on the next state change.
    this._marker = markerTarget ?? target;
    this._isNight = isNight;
    this._frigate = frigate;
    this._streams = streams;

    this._background = null;
    this._layer = null;
    this._timer = null;
    this._releaseStream = null;
    this._appliedVariant = null;
  }

  apply(background) {
    const next = background ?? null;
    /* A reconnect hello re-applies whatever the server sent, and it is almost
     * always the record already up. Forcing the repaint anyway tore the layer
     * down each time: a camera backdrop rebuilt as an empty <img> with no src
     * until its next frame decoded — the whole wall blinking on every
     * reconnect. Compared as JSON, night variant included (the paint key
     * deliberately omits it), so only a real edit rebuilds; the phase timer
     * below still arms either way. */
    const unchanged = JSON.stringify(next) === JSON.stringify(this._background);
    this._background = next;

    if (this._timer === null) {
      this._timer = setInterval(() => this._paint(), VARIANT_INTERVAL_MS);
    }
    if (unchanged) return;

    this._appliedVariant = null;
    this._paint();
  }

  /**
   * Re-check which variant applies, now.
   *
   * The minute timer above is a safety net, not the mechanism. The phase moves
   * for reasons that have nothing to do with the clock — the room's lights going
   * out, a board switching, an admin pinning a preview — and waiting up to sixty
   * seconds to follow it means the wallpaper and the palette visibly disagree
   * for as long as a minute, which reads as a rendering fault rather than as a
   * setting. The runtime calls this whenever the theme resolves differently.
   */
  refresh() {
    this._paint();
  }

  /** Which of the two definitions applies right now. */
  activeBackground() {
    if (!this._background) return null;
    const night = this._background.night_variant;
    return night && this._isNight() ? night : this._background;
  }

  _paint() {
    const active = this.activeBackground();
    // A variant key rather than deep equality: repainting a camera background
    // every minute would tear down and restart a live stream for no reason.
    const key = active
      ? `${active.kind}:${active.value}:${active.blur}:${active.dim}:${active.kind === 'album' ? albumRotateMs(active) : ''}`
      : 'none';
    if (key === this._appliedVariant) return;
    this._appliedVariant = key;

    this._teardownLayer();
    // Tells the stylesheet that the ground is no longer the theme's own.
    //
    // Chrome drawn *on* the background — section headings, the status pill —
    // takes its colour from the theme, which is right until somebody puts a
    // photograph behind it. A light theme's headings are dark text, and on a
    // dark background they simply vanish; the panel looked like it had lost
    // its section titles. The theme cannot know what an arbitrary image looks
    // like, so above a background the chrome stops guessing and carries its
    // own contrast.
    // Only when something is actually painted. A `solid` with no value is a
    // background record that draws nothing — the default every dashboard
    // starts with — and marking it would put white headings on the theme's
    // own pale ground, which is the same bug the other way round.
    if (active?.value) {
      this._marker.dataset.background = active.kind;
    } else {
      delete this._marker.dataset.background;
    }
    // The page shell's boot photo (api/runtime.py) has done its job once the
    // real ground is decided, in this same task, so no frame falls between.
    // A board that is no longer an album forgets its remembered photo.
    if (active?.kind !== 'album') {
      try {
        localStorage.removeItem(`hd-wall-last:${location.pathname}`);
      } catch {
        // nothing remembered, nothing to forget
      }
    }
    // An album clears it once its own first photo has decoded (_paintAlbum).
    if (active?.kind !== 'album') clearBootWall();
    if (!active) return;

    switch (active.kind) {
      case 'solid':
        this._target.style.background = cssColour(active.value) ?? '';
        break;

      case 'gradient':
        // A gradient value is authored CSS, so it is bounded rather than
        // trusted: anything that is not a plain gradient is ignored.
        this._target.style.background = cssGradient(active.value) ?? '';
        break;

      case 'image': {
        const url = safeUrl(typeof active.value === 'string' ? active.value.trim() : '');
        if (url) {
          this._layer = el('div', { class: 'hd-background hd-background--image' });
          this._layer.style.backgroundImage = `url("${encodeURI(url)}")`;
          this._mount(active);
        }
        break;
      }

      case 'camera':
        this._paintCamera(active);
        break;

      case 'album':
        this._paintAlbum(active);
        break;

      default:
        break;
    }
  }

  _paintCamera(active) {
    if (!this._frigate || !active.value) return;

    const image = el('img', {
      class: 'hd-background hd-background--camera',
      attrs: { alt: '', decoding: 'async' },
    });
    this._layer = image;
    this._mount(active);

    const camera = active.value.includes('.') ? active.value.split('.')[1] : active.value;
    let stopped = false;
    let missed = false;
    const refresh = async () => {
      /* Not while nobody can see it. The saver and an open detail sheet both
       * leave this layer covered or hidden, and hidden is not stopped: this
       * refresh kept fetching and decoding a full-viewport frame every
       * fifteen seconds under the screensaver and under every open sheet.
       * The shared rest flag is the saver's own word (core/rest.js); the
       * streams manager still answers for a genuinely hidden tab, and the
       * detail module for a sheet that owns the screen. Skipping the tick
       * rather than tearing the interval down means waking costs nothing to
       * resume — and a skipped tick is repaid the moment the panel wakes, so
       * the wall behind the board is current before the next 15s slot. */
      if (stopped) return;
      if (isResting() || this._streams?.asleep || isDetailOpen()) {
        missed = true;
        return;
      }
      missed = false;
      /* Decode the next frame *before* it goes on screen — the same
       * double-buffering the camera tiles use, for the same reason: assigning
       * `src` on a live <img> drops the frame it is showing and paints
       * nothing until the replacement arrives, which on a full-viewport
       * background is the whole wall blinking on a timer. And no client-side
       * buster any more: FrigateClient.snapshot busts the UPSTREAM request,
       * and our own response carries a short max-age — a unique URL here only
       * ever defeated our own cache. See widgets/camera.js `refreshStill`. */
      const url = this._frigate.snapshotUrl(camera);
      try {
        const next = new Image();
        next.decoding = 'async';
        next.src = url;
        await decodeWithin(next);
      } catch {
        // Keep the frame already on screen: a stale wall beats a blank one.
        return;
      }
      if (stopped) return;
      image.src = url;
    };
    refresh();

    // A background is low priority by construction: it takes snapshots on a
    // slow cadence, never a live decode, so the NFR-3 concurrent-stream cap
    // stays truthful without it holding a slot.
    const interval = setInterval(refresh, 15_000);
    const offWake = onWake(() => {
      if (missed) refresh();
    });
    this._releaseStream = () => {
      // The flag as well as the interval: a decode still in flight must not
      // paint into a layer that has been torn down and replaced.
      stopped = true;
      clearInterval(interval);
      offWake();
    };
  }

  /**
   * The TVs' albums behind the board (Phase 5, the window design).
   *
   * One photo at a time, the next decoded before it is shown and crossfaded in,
   * at albumRotateMs (never, for 0). Each photo's brightness behind the words (the top-left
   * region where the clock and the day's lines sit) is measured once and
   * published as `--hd-wall-shade` on the marker, so a glacier gets a deep
   * shade and a night sky almost none — a fixed scrim is either too heavy on
   * dark photos or too light on bright ones.
   */
  _paintAlbum(active) {
    const albums = String(active.value).split(',').map((a) => a.trim()).filter(Boolean);
    if (!albums.length) return;
    const holder = el('div', { class: 'hd-background hd-background--album' });
    this._layer = holder;
    this._mount(active);

    let photos = [];
    let index = -1;
    let stopped = false;
    let missed = false;
    /* The photo this board showed last, put up at once: a reload otherwise
     * drew the board on the bare theme while the album list and a photo were
     * fetched (recorded on the kitchen Pi, every update). The same URL comes
     * from the browser's cache; the page shell paints it even earlier
     * (api/runtime.py WALL_BOOT_JS). */
    const lastKey = `hd-wall-last:${location.pathname}`;
    let last = null;
    try {
      last = JSON.parse(localStorage.getItem(lastKey) ?? 'null');
    } catch {
      last = null;
    }
    if (last?.url && /^\/api\/wallpapers\/img\//.test(last.url)) {
      const first = new Image();
      first.className = 'hd-album__photo is-in is-instant';
      first.alt = '';
      first.src = last.url;
      holder.appendChild(first);
      (first.decode?.() ?? Promise.resolve()).catch(() => {}).finally(clearBootWall);
      if (last.shade) this._marker.style.setProperty('--hd-wall-shade', String(last.shade));
    } else {
      last = null;
      clearBootWall();
    }
    const show = async () => {
      if (stopped || !photos.length) return;
      // Under a dark rest (the window on black, or the saver's clock) the wall cannot be seen:
      // change it there, at once, instead of saving the change for the wake —
      // a crossfade and a shade jump under the person's first look. Resting on
      // the photos (core/rest.js restsOnPhoto) is a slideshow: they turn, fading.
      // Awake, a sheet open holds the picture behind it still.
      const photoAtRest = restFace() === 'window' && document.documentElement.classList.contains('hd-rest-photo');
      const unseen = isResting() && !photoAtRest;
      if (!isResting() && isDetailOpen()) {
        missed = true;
        return;
      }
      missed = false;
      index = (index + 1) % photos.length;
      const url = photoUrl(photos[index]);
      const next = new Image();
      next.decoding = 'async';
      next.className = 'hd-album__photo';
      next.alt = '';
      next.src = url;
      try {
        await decodeWithin(next);
      } catch {
        return; // keep the photo on screen: a stale wall beats a blank one
      }
      if (stopped) return;
      const shade = shadeFor(next);
      this._marker.style.setProperty('--hd-wall-shade', String(shade));
      try {
        localStorage.setItem(lastKey, JSON.stringify({ url, shade }));
      } catch {
        // Private storage off: the next boot fetches first, as before.
      }
      holder.appendChild(next);
      const old = [...holder.children].filter((child) => child !== next);
      if (unseen) {
        next.classList.add('is-in', 'is-instant');
        old.forEach((child) => child.remove());
        if (old.length) refreshGlass();
        return;
      }
      requestAnimationFrame(() => next.classList.add('is-in'));
      leaveWhenShown(next, old);
    };
    const load = async () => {
      try {
        const response = await fetch(
          withBase(`/api/wallpapers?albums=${encodeURIComponent(albums.join(','))}`),
          { credentials: 'same-origin', headers: { Accept: 'application/json' } },
        );
        if (!response.ok) return;
        photos = shuffled((await response.json()).photos ?? []);
      } catch {
        return; // no pictures: the theme's own ground shows, which is fine
      }
      // Still in the album: carry on from it rather than swapping at boot.
      const at = last ? photos.findIndex((ref) => last.url === photoUrl(ref)) : -1;
      if (at >= 0) {
        index = at;
        last = null;
        return;
      }
      // Set to never change: the re-list below brings new photos, not a turn.
      if (every === 0 && index >= 0) return;
      show();
    };
    // The board's own pace, else the wall's screensaver's, else a quarter hour.
    const every = albumRotateMs(active);
    load();
    const interval = every > 0 ? setInterval(show, every) : null;
    // A day's worth of rotation is enough; re-list so new photos arrive.
    const relist = setInterval(load, 6 * 60 * 60 * 1000);
    const offWake = onWake(() => {
      if (missed) show();
    });
    this._releaseStream = () => {
      stopped = true;
      if (interval !== null) clearInterval(interval);
      clearInterval(relist);
      offWake();
      this._marker.style.removeProperty('--hd-wall-shade');
    };
  }

  _mount(active) {
    if (!this._layer) return;

    // Clamp *before* deciding whether the effect applies at all: a negative
    // dim clamps to zero, and adding the dimmed class for a zero dim would
    // paint an overlay that does nothing.
    const blur = clampPercent(active.blur);
    const dim = clampPercent(active.dim);

    if (blur > 0) this._layer.style.filter = `blur(${blur / 5}px)`;
    if (dim > 0) {
      this._layer.style.setProperty('--hd-bg-dim', String(dim / 100));
      this._layer.classList.add('is-dimmed');
    }
    this._target.prepend(this._layer);
  }

  _teardownLayer() {
    this._releaseStream?.();
    this._releaseStream = null;
    this._layer?.remove();
    this._layer = null;
    this._target.style.background = '';
  }

  destroy() {
    if (this._timer !== null) clearInterval(this._timer);
    this._timer = null;
    this._teardownLayer();
  }
}

/** Night by clock. A panel that has been on since morning still dims. */
export function defaultIsNight(now = new Date()) {
  const hour = now.getHours();
  return hour >= 21 || hour < 7;
}

/**
 * How a dashboard decides it is night — the admin's day/night setting.
 *
 * `auto` asks the house. Home Assistant already tracks sunrise and sunset for
 * this location, and a fixed 21:00 is wrong by two hours twice a year: in
 * December the room is dark at five, and in June it is broad daylight at nine.
 * The clock is the fallback for a panel whose `sun.sun` has not arrived yet,
 * not the primary.
 *
 * `day` and `night` pin it. They exist because "auto" is wrong for real rooms:
 * a windowless hallway is dark at noon, and a panel above a desk that is only
 * used in the evening should not be dimmed while somebody is working at it.
 * A setting that can only be automatic is a setting that is wrong somewhere.
 */
export function nightDecider(mode, getStates = () => ({})) {
  if (mode === 'day') return () => false;
  if (mode === 'night') return () => true;
  return (now = new Date()) => {
    const sun = getStates()?.['sun.sun']?.state;
    // Only the two states it actually reports. `unavailable` and `unknown` are
    // not "night", and treating them as such would black out a panel whenever
    // the sun integration reloaded.
    if (sun === 'below_horizon') return true;
    if (sun === 'above_horizon') return false;
    return defaultIsNight(now);
  };
}

/** Only recognisable colour syntax reaches a style property. */
export function cssColour(value) {
  if (typeof value !== 'string') return null;
  const trimmed = value.trim();
  return /^(#[0-9a-f]{3,8}|rgba?\([\d\s.,%/]+\)|hsla?\([\d\s.,%/deg]+\)|[a-z]{3,20})$/i.test(
    trimmed,
  )
    ? trimmed
    : null;
}

/** A gradient value is authored CSS; anything else is ignored rather than set. */
export function cssGradient(value) {
  if (typeof value !== 'string') return null;
  const trimmed = value.trim();
  if (!/^(linear|radial|conic)-gradient\([^;{}]*\)$/i.test(trimmed)) return null;
  // `url(` inside a gradient would fetch, and `expression(` is a legacy
  // execution vector; neither belongs in a colour stop.
  if (/url\s*\(|expression\s*\(|@import/i.test(trimmed)) return null;
  return trimmed;
}

function clampPercent(value) {
  const number = Number(value);
  return Number.isFinite(number) ? Math.min(100, Math.max(0, number)) : 0;
}
