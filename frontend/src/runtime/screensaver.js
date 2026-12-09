/**
 * Screensaver — FR-R-5, and the browser half of FR-P-2.
 *
 * The agent on the Pi owns the *backlight*; this owns the *page*. Both are
 * needed and neither is sufficient: a dark backlight over a live dashboard
 * still burns CPU rendering it, and a black overlay over a lit backlight is
 * exactly the `wallpanel` behavior FR-P-2 exists to replace.
 *
 * The part that is easy to miss is what happens on the way *out*. On a dark
 * panel the first touch has to wake the screen and go no further — otherwise
 * you walk up to a bedroom panel at 2am, tap it to see the time, and unlock the
 * front door because that is what was under your finger. The agent cannot
 * prevent that: by the time it sees the evdev event the kernel has already
 * delivered it to the browser. So the swallow happens here, in the capture
 * phase, before the event can reach any widget.
 *
 * FR-R-5 says "dismissal and screensaver/backlight always win", so entering
 * dismisses whatever overlay is up rather than stacking on top of it and
 * leaving a popup waiting underneath.
 */

import { NAME, el, setText } from '../core/dom.js';
import { everyMinute } from '../core/minute.js';
import { settleRepaint } from '../core/motion.js';
import { formatTime } from '../core/format.js';
import { restFace, restsOnPhoto, setResting } from '../core/rest.js';
import { rememberBootLook } from '../core/boot-look.js';
import { formatLocale } from '../core/i18n.js';
import { lazyPart } from '../core/lazy.js';

/**
 * The two rich resting faces, ambient and photos (./rest-faces.js: their code
 * and their styles), loaded on demand: no screen rests in the first moments of
 * a boot, so the start-up bundle does not carry them (NFR-2, core/lazy.js).
 * Fetched ahead in idle time after the first paint, so a rest finds them in
 * memory and builds its face in the same task, as it always did. A rest that
 * beats them (a screen told to rest the moment it boots) rests on the empty
 * dark layer and gets its face the moment they are in.
 */
export const restFaces = lazyPart('rest faces', () => import('./rest-faces.js')
  // Their stylesheet with them (rest-faces.css): in before the first face is drawn.
  .then(async (module) => { await module.styles(); return module; }));

/** Events that count as "someone is here". */
const WAKE_EVENTS = ['pointerdown', 'mousedown', 'touchstart', 'keydown', 'wheel'];

/* How long the waking gesture's tail may trail its pointerdown before the
 * suppressors disarm themselves. A tap's own pointerup/click land within a
 * frame or two; anything still armed after half a second is no longer
 * protecting the wake, it is eating the next deliberate tap. */
// The waking gesture's tail is swallowed until its click, or until a new tap starts.
// The time limit is only a safety net: 500 ms let the click through when the
// wake itself kept the main thread busy past it (uicrawl on a loaded box, 2026-10-29).
const WAKE_TAIL_MS = 2000;

/**
 * A timeline of everything the resting screen does, kept in memory.
 *
 * USER-REPORTED: "kitchen is flapping when it's in idle to main dash, it's a
 * full on strobe… can we log and determine why automatically?" — and yes, that
 * is the right instinct, because the alternative has been me trying to catch a
 * flicker in a screenshot. I have measured this surface twice and found a
 * perfectly stable DOM both times, which tells you the event is over before
 * anything can look at it.
 *
 * So the events record themselves. Enter, exit, every re-render and the mode
 * each one resolved to, with a timestamp — a strobe then reads as what it
 * actually is: two enters a hundred milliseconds apart, or an exit and an enter
 * chasing each other, or one mount thrashing between modes. Any of those is a
 * diagnosis; a screenshot of a black rectangle is not.
 *
 * A ring buffer, deliberately: this runs for weeks on a wall, and a log that
 * grows without bound is a memory leak wearing a diagnostic's coat. `e2e/
 * idle-log.mjs` reads it.
 */
const IDLE_LOG_MAX = 200;

export function noteIdleEvent(event, detail = {}) {
  if (typeof window === 'undefined') return;
  const log = (window.__hdIdleLog ??= []);
  log.push({ at: Math.round(performance.now()), event, ...detail });
  if (log.length > IDLE_LOG_MAX) log.splice(0, log.length - IDLE_LOG_MAX);
}

export class ScreensaverHost {
  /**
   * @param {HTMLElement} mountPoint
   * @param {object} options
   * @param {import('../core/streams.js').StreamManager} [options.streams]
   * @param {() => void} [options.onDismiss] told when the user woke it
   * @param {() => void} [options.onEnter]
   */
  constructor(
    mountPoint,
    {
      streams = null,
      onDismiss = null,
      onEnter = null,
      doc = document,
      getStates = () => ({}),
      ambientConfig = () => ({}),
      api = null,
      // What a night-face button does. Passed in rather than reached for, so
      // the screensaver still knows nothing about services.
      onNightAction = null,
      // Which phase the board has resolved to. See `_resolveMode`: the board's
      // night and the saver's night were two disconnected systems, and this is
      // the wire between them.
      phase = () => null,
    } = {},
  ) {
    this._mount = mountPoint;
    this._streams = streams;
    this._onDismiss = onDismiss;
    this._onEnter = onEnter;
    this._doc = doc;
    this._layer = null;
    this._clockTimer = null;
    this._active = false;
    this._mode = 'black';
    // Ambient needs live state — the weather, who is home, what is unlocked.
    // The screensaver had none, which is why it could only ever be a clock.
    this._getStates = getStates;
    this._ambientConfig = ambientConfig;
    this._api = api;
    this._onNightAction = onNightAction;
    this._phase = phase;
    this._ambient = null;
    this._photoframe = null;
    this._onWake = (event) => this._handleWake(event);
  }

  get active() {
    return this._active;
  }

  get mode() {
    return this._mode;
  }

  /**
   * The mode the server asked for, before this panel dressed it.
   *
   * A board at night upgrades `black`/`clock` to its night face (see
   * `_resolveMode`). Reporting that face as the shown mode made the server's
   * target check read every resting night panel as disobeying `black` — a
   * warning and a re-send every night, and the re-send rebuilding the face.
   * The heartbeat reports this (agreement is about the instruction) and the
   * face separately (what the glass shows, for the admin).
   */
  get askedMode() {
    return normaliseMode(this._asked?.mode ?? this._mode);
  }

  /**
   * @param {object} options
   * @param {'black'|'clock'|'ambient'|'night'|'photos'} [options.mode]
   * @param {'dark'|'auto'|'light'} [options.appearance] palette the resting
   *   screen wears — dark regardless of theme by default (direct instruction),
   *   `auto` follows the panel's theme, `light` forces the light face.
   */
  enter({ mode = 'black', appearance = 'dark' } = {}) {
    // What was asked, not what it resolved to: `reresolve` re-asks it when
    // the board's phase moves under a saver that is already up.
    this._asked = { mode, appearance };
    const nextAppearance = normaliseAppearance(appearance);
    if (this._active) {
      // Re-entering with a different mode should change it, not stack a second
      // layer that can never be removed.
      const resolved = this._resolveMode(mode);
      // A re-enter while already up. Two of these in quick succession, each
      // resolving to a different mode, is a strobe with a name.
      noteIdleEvent('re-enter', { mode: resolved, asked: mode });
      /* A server re-asserting `on` used to rebuild the whole layer every time:
       * the AmbientScreen destroyed and remade, its drift anchor snapped back
       * so the clock jumped across the glass, the calendar refetched — at the
       * policy's re-send cadence that is a rhythmic rebuild on a resting wall,
       * a named candidate for the kitchen strobe. When the face and palette it
       * resolves to are the ones already up, the re-assert is an
       * acknowledgment, not an instruction. It is logged above either way, so
       * `e2e/idle-log.mjs` still sees every re-send. */
      if (resolved === this._mode && nextAppearance === this._appearance && this._layer) {
        this._markIdle();
        return;
      }
      this._appearance = nextAppearance;
      this._mode = resolved;
      this._render();
      this._markIdle();
      return;
    }
    this._appearance = nextAppearance;
    this._mode = this._resolveMode(mode);
    noteIdleEvent('enter', { mode: this._mode, asked: mode });
    this._render();
    /* `_active` commits only once a layer actually mounted. It used to be set
     * first, so a face that threw during render left the saver half-armed:
     * `_active` true with no layer, no wake listeners, streams still awake —
     * and every re-enter took the early-return path and threw the same way.
     * `_render` falls back to the black face on a throwing one, so the only
     * way to reach this line without a layer is the fallback itself failing —
     * in which case nothing below arms and the next enter retries cleanly. */
    if (!this._layer) return;
    this._active = true;
    this._markIdle();

    // Capture phase, on the document: a widget's own handler must not see the
    // waking event at all. Bubble phase would be too late — the tile's listener
    // runs first.
    for (const name of WAKE_EVENTS) {
      this._doc.addEventListener(name, this._onWake, { capture: true });
    }
    // NFR-3: "off-screen/screensaver streams paused".
    this._streams?.setAsleep(true);
    // And every other periodic loader, the same way: the saver is the one
    // thing that knows the panel is resting — the kiosk document never
    // reports hidden while the backlight is off — so it says so directly,
    // exactly as it tells the StreamManager. See core/rest.js.
    setResting(true);
    this._onEnter?.();
  }

  /**
   * Tell the document a resting screen owns the glass.
   *
   * Only the ambient face: the black and photo savers cover the dock anyway,
   * and the class is what lets the *dock* stand down without the stylesheet
   * asking `:has()` — kiosk Chromium drops it, so a rule gated that way works
   * everywhere except the wall it was written for.
   */
  _markIdle() {
    // Every enter path, the early-return re-enter included: an ambient-to-night
    // change under the window face draws nothing new but is a new instruction.
    if (this._layer) {
      this._mount.dataset.saver = this.askedMode;
      this._mount.dataset.rest = this._mode;
    }
    this._doc.documentElement?.classList.toggle('hd-has-idle', this._mode === 'ambient');
    this._doc.documentElement?.classList.toggle('hd-rest-window', this._mode === 'window');
    this._doc.documentElement?.classList.toggle('hd-rest-photo', this._mode === 'window' && restsOnPhoto(this.askedMode));
    // A reload while resting dark (every deploy, late in the evening) starts
    // black too, not on the day's photo: the bedroom rests black at 11 pm
    // without the board being at night (core/boot-look.js, UI sign-off).
    const lit = this._mode === 'photos' || this._mode === 'ambient' || (this._mode === 'window' && restsOnPhoto(this.askedMode));
    rememberBootLook({ rest: lit ? 'lit' : 'dark' });
  }

  /**
   * @param {object} [options]
   * @param {string} [options.via] what ended the rest — the waking event's
   *   type (`pointerdown`, `keydown`…), `directive` for a server `off`, or
   *   `destroy`. A touch wake and a scheduler wake used to log the same bare
   *   `exit`, which is the difference between "somebody tapped it" and "the
   *   server woke it" on the kitchen's 07:27 flip.
   */
  exit({ via = 'call' } = {}) {
    if (!this._active) return;
    noteIdleEvent('exit', { mode: this._mode, via });
    this._active = false;
    this._doc.documentElement?.classList.remove('hd-has-idle', 'hd-rest-window', 'hd-rest-photo');
    rememberBootLook({ rest: null });
    for (const name of WAKE_EVENTS) {
      this._doc.removeEventListener(name, this._onWake, { capture: true });
    }
    this._ambient?.destroy();
    this._ambient = null;
    this._photoframe?.destroy();
    this._photoframe = null;
    this._clockTimer?.();
    this._clockTimer = null;
    this._layer?.remove();
    this._layer = null;
    delete this._mount.dataset.saver;
    delete this._mount.dataset.rest;
    this._streams?.setAsleep(false);
    // After the streams, so a wake listener that refreshes a snapshot finds
    // the manager already awake rather than skipping its one repaid tick.
    setResting(false);
  }

  /** The backlight is only dimmed (the page is left alone): the first tap brightens it and goes no further, as a wake's does. */
  setDimmed(on) {
    for (const name of ['pointerdown', 'mousedown', 'touchstart']) {
      this._doc[on ? 'addEventListener' : 'removeEventListener'](name, this._onWake, { capture: true });
    }
  }

  destroy() {
    this.setDimmed(false);
    this.exit({ via: 'destroy' });
    // The tail suppressors outlive exit() on purpose — the waking gesture is
    // still in flight when exit runs — but they must not outlive the host.
    this._disarmWakeTail?.();
  }

  /**
   * The board's phase moved while the saver is up: resolve the face again.
   *
   * The clock-to-night wire (`_resolveMode`) only ever ran on enter, so a
   * panel that rested at dusk kept its bare clock all night and one that
   * rested at night kept the night face into the morning. Re-entering with
   * what was originally asked is the whole of it — an explicit ambient or
   * photos resolves to itself and nothing is rebuilt.
   */
  reresolve() {
    if (!this._active || !this._asked) return;
    if (this._resolveMode(this._asked.mode) === this._mode) return;
    this.enter(this._asked);
  }

  // --- internals --------------------------------------------------------

  /**
   * Which face to draw, once the board's phase has had its say.
   *
   * There were two nights in this product and they had never met. The board's
   * phase system resolves `night` from the clock, the panel's own asleep window
   * and the room's lux sensor, and paints the board's night treatment. The
   * screensaver's `night` face — near-black, warm ink at ~70% luminance,
   * outlined errand buttons along the bottom where a hand lands and a sleeve
   * does not — was reachable only if something named the mode explicitly, and
   * until now nothing could: the rules engine did not list it. So a bedroom
   * panel at 2am went to sleep as a bare clock on black while the board it had
   * been showing knew perfectly well it was night, and the authored night face
   * sat unreachable behind a schema nobody could write to.
   *
   * The wire is deliberately narrow. Only the two undesigned modes are
   * upgraded: `black` (the default, and what a typo falls back to) and `clock`.
   * An explicit `ambient` or `photos` is somebody's decision about what this
   * panel does at rest, and a phase must not overrule it.
   *
   * And only when the board has actually authored a night face. Without
   * buttons, the night face IS a bare clock — a slightly warmer, dimmer one —
   * so upgrading would be churn for no gain, and the honest reading of an
   * unauthored board is that nobody has said what 2am should offer.
   */
  _resolveMode(mode) {
    const asked = normaliseMode(mode);
    // A window board rests as itself: whatever face was asked, short of the
    // screen being off. Its own night style covers 'night'.
    if (asked !== 'black' && restFace() === 'window') return 'window';
    if (asked !== 'black' && asked !== 'clock') return asked;
    if (this._phase?.() !== 'night') return asked;
    const buttons = this._ambientConfig()?.night_buttons ?? [];
    return buttons.length ? 'night' : asked;
  }

  _handleWake(event) {
    // The now-playing bar keeps working through the idle screen (direct ask):
    // a tap on it pauses the music without lighting the whole board up — the
    // same carve-out the night mode's own buttons get. Everything else wakes.
    if (event.target?.closest?.('.hd-dockwrap')) return;
    // Swallow it. This is the whole point of the capture listener.
    event.preventDefault();
    event.stopPropagation();
    if (typeof event.stopImmediatePropagation === 'function') {
      event.stopImmediatePropagation();
    }
    /* Canceling the pointerdown is not the whole swallow. Per the Pointer
     * Events compatibility mapping it suppresses the synthetic mousedown and
     * mouseup — but never the `click`, and on a touchscreen the gesture's own
     * touch events follow regardless. So the tap that woke the panel still
     * delivered a click to whatever sat under the finger: a page tab, a
     * camera's expand — the exact 2am activation this handler exists to
     * prevent, arriving one event later. The rest of the gesture is swallowed
     * too, before exit() takes the wake listeners off. Key and wheel wakes
     * have no click tail and must not arm a trap for the first real tap. */
    if (event.type === 'pointerdown' || event.type === 'mousedown' || event.type === 'touchstart') {
      this._suppressWakeTail();
    }
    if (!this._active) this.setDimmed(false);
    this.exit({ via: event.type });
    this._onDismiss?.();
  }

  /**
   * Swallow the remainder of the gesture whose first touch woke the panel.
   *
   * One-shot per event name: the waking tap produces at most one pointerup,
   * one touchend and one click, and the *next* tap is meant to land. The timer
   * disarms whatever never fired — a wake whose gesture produced no click (a
   * drag, a palm) must not leave a trap for a tap made minutes later.
   */
  _suppressWakeTail() {
    // A second wake inside the window replaces the armed set rather than
    // stacking one that would then eat a legitimate tap.
    this._disarmWakeTail?.();
    const doc = this._doc;
    const armed = new Map();
    const timer = setTimeout(() => this._disarmWakeTail?.(), WAKE_TAIL_MS);
    timer?.unref?.();
    for (const name of ['click', 'pointerup', 'touchend', 'touchstart', 'mousedown', 'mouseup']) {
      const swallow = (event) => {
        event.preventDefault();
        event.stopPropagation();
        if (typeof event.stopImmediatePropagation === 'function') {
          event.stopImmediatePropagation();
        }
        armed.delete(name);
        doc.removeEventListener(name, swallow, { capture: true });
      };
      armed.set(name, swallow);
      doc.addEventListener(name, swallow, { capture: true });
    }
    // The next tap is meant to land: its first event takes the trap away. Added
    // during this pointerdown's dispatch, so it does not fire for this one.
    const nextTap = () => this._disarmWakeTail?.();
    doc.addEventListener('pointerdown', nextTap, { capture: true });
    this._disarmWakeTail = () => {
      clearTimeout(timer);
      doc.removeEventListener('pointerdown', nextTap, { capture: true });
      for (const [name, swallow] of armed) {
        doc.removeEventListener(name, swallow, { capture: true });
      }
      armed.clear();
      this._disarmWakeTail = null;
    };
  }

  /**
   * The night face: the time, small and dim, and a few things you can press.
   *
   * Not a dimmed dashboard. A dashboard at eight per cent still has cameras,
   * graphs and six domain colors in it — all light in a dark room, and none
   * of it wanted at three in the morning. This is the opposite: near-black, no
   * fills, and a handful of outlined targets along the bottom where a hand
   * lands and a sleeve does not.
   *
   * The buttons are real, which is why this mode is not `aria-hidden` like the
   * others: a tap here does the thing rather than being swallowed as a wake.
   */
  _buildNight() {
    const time = el('div', { class: 'hd-night__time' });
    const paint = () => {
      setText(time, formatTime(new Date()));
      // The minute's repaint must reach every swapchain buffer, or the last
      // digit alternates old/new on the Pi's stale-buffer class (c3a2339).
      settleRepaint(time);
    };
    paint();
    // On the minute boundary, with every other clock on the wall
    // (core/minute.js); the 10s interval this replaces repainted the same
    // string five times a minute and still turned the minute late.
    this._clockTimer?.();
    this._clockTimer = everyMinute(paint);

    const buttons = (this._ambientConfig()?.night_buttons ?? []).slice(0, 4);
    return el('div', {
      class: 'hd-night',
      children: [
        time,
        buttons.length
          ? el('div', {
              class: 'hd-night__row',
              children: buttons.map((button) =>
                el('button', {
                  class: 'hd-night__btn',
                  attrs: { type: 'button', ...NAME },
                  text: button.label ?? '',
                  on: {
                    click: (event) => {
                      // Stops the tap being read as "wake the panel", which is
                      // what every other touch on this layer means.
                      event.stopPropagation();
                      this._onNightAction?.(button);
                    },
                  },
                }),
              ),
            })
          : null,
      ],
    });
  }

  _render() {
    noteIdleEvent('render', { mode: this._mode });
    const wasFocused = this._doc.activeElement;
    this._layer?.remove();

    // A mode change while active must not leave the old face's timers running
    // behind the new one — an ambient still fetching events under a photo
    // frame is exactly the idle cost these modes exist to avoid.
    this._ambient?.destroy();
    this._ambient = null;
    this._photoframe?.destroy();
    this._photoframe = null;

    let children;
    try {
      children = this._buildFace();
    } catch (error) {
      /* A face that throws must not take the whole saver with it. Unlike the
       * OverlayHost, which contains a broken widget, this used to propagate —
       * and a richer face has real ways to fail: a config getter, a state map,
       * a fetch wrapper, all supplied from outside. The black face is the
       * fallback because it is the one face with nothing in it left to fail:
       * the panel still rests dark and the first touch still wakes it, which
       * beats a lit board with paused streams and no way back. */
      this._ambient?.destroy();
      this._ambient = null;
      this._photoframe?.destroy();
      this._photoframe = null;
      this._clockTimer?.();
      this._clockTimer = null;
      noteIdleEvent('face-error', { mode: this._mode });
      console.error('homeframe: screensaver face failed to render, resting black', error);
      this._mode = 'black';
      children = [];
    }

    // `night` is the one mode with things in it you are meant to press, so it
    // is the one mode that is not hidden from assistive tech. Everything else
    // here is scenery: announcing it, or letting focus into it, would be a way
    // to make a panel unusable.
    const interactive = this._mode === 'night';
    const layer = el('div', {
      class: ['hd-screensaver', `hd-screensaver--${this._mode}`],
      attrs: interactive
        ? { role: 'group', 'aria-label': 'Night controls' }
        : { role: 'presentation', 'aria-hidden': 'true' },
      children,
    });
    // The stylesheet keys the rest palette off this: `dark` (default) keeps
    // the resting screen dark whatever the panel's theme, `auto` lets the
    // theme decide, `light` forces the light face.
    layer.dataset.appearance = this._appearance ?? 'dark';
    /* There used to be a `dim` here, applied as the layer's opacity, and it was
     * never once non-zero: nothing on the server ever sent one. It was a second
     * implementation of dimming that could not work, because dimming is a
     * *backlight* concern and this layer is a page. `ScreenPolicy.dim_percent`
     * is the real one, `dim` is a screen mode the scheduler handles by leaving
     * the page entirely alone (see `rules/screen.py` — sending the page a
     * `dim` mode it does not know made a bedroom panel go fully black, which is
     * precisely what dim exists not to do), and a half-transparent dashboard on
     * a lit backlight was never the effect anybody wanted. Deleted rather than
     * left as a parameter somebody might one day believe. */
    this._mount.appendChild(layer);
    this._layer = layer;
    // Two stamps on the mount. `data-saver` is the instruction being followed,
    // in the server's words: the Pi agent reads it to check the glass against
    // its target, and stamping the drawn face there instead ("window" for an
    // asked "ambient" or "night") read as a diverged screen and the agent
    // reloaded the page — the panels' flashes in and out (2026-10-27/28, six
    // reloads in an hour on the bedroom). `data-rest` is the face actually
    // drawn, for the stylesheet: the now-playing bar over clock and photos,
    // the board kept visible under the window's clear pane.
    this._mount.dataset.saver = this.askedMode;
    this._mount.dataset.rest = this._mode;

    // A focused control under the screensaver would still receive keystrokes,
    // and the first keypress is supposed to be swallowed.
    if (wasFocused && typeof wasFocused.blur === 'function') wasFocused.blur();
  }

  /** The ambient or the photo face, built from the loaded part (`restFaces`). */
  _richFace({ AmbientScreen, PhotoFrame }) {
    if (this._mode === 'ambient') {
      this._ambient = new AmbientScreen({
        getStates: this._getStates,
        config: this._ambientConfig,
        // The events API, so the resting screen can show the next few things
        // rather than each calendar's single own-next.
        api: this._api,
      });
      return this._ambient.render();
    }
    // The picture frame. Scenery like clock and ambient — the first touch
    // wakes, so it gets the same aria-hidden treatment — but it needs the
    // API to fetch its album, and the states for its one line about what
    // is playing (#202).
    this._photoframe = new PhotoFrame({ api: this._api, getStates: this._getStates });
    return this._photoframe.render();
  }

  /**
   * A rest that came before the rich faces' code: the layer is up, dark and
   * empty, and takes the face once the code is in, if the screen still rests
   * in that mode and nothing has given it a face meanwhile. A face that throws
   * then rests black, as one that throws in `_render` does.
   */
  _faceLater() {
    const mode = this._mode;
    restFaces.load().then((faces) => {
      if (!this._layer || this._mode !== mode || this._ambient || this._photoframe) return;
      try {
        this._layer.append(this._richFace(faces));
      } catch (error) {
        this._ambient?.destroy();
        this._ambient = null;
        this._photoframe?.destroy();
        this._photoframe = null;
        noteIdleEvent('face-error', { mode: this._mode });
        console.error('homeframe: screensaver face failed to render, resting black', error);
        this._mode = 'black';
        this._render();
        this._markIdle();
      }
    }, (error) => console.error('homeframe: the resting face could not be loaded', error));
  }

  /** The children of the resting layer, per mode. Black and window are empty
   * layers: black over nothing, window a clear pane over the window page,
   * there only to take the waking tap. */
  _buildFace() {
    const children = [];
    if (this._mode === 'ambient' || this._mode === 'photos') {
      // Loaded on demand (`restFaces`): in memory by the time a screen rests,
      // so this is the same synchronous build; a rest that beat the fetch
      // gets its face when it lands (`_faceLater`).
      if (restFaces.loaded) children.push(this._richFace(restFaces.loaded));
      else this._faceLater();
    } else if (this._mode === 'night') {
      children.push(this._buildNight());
    } else if (this._mode === 'clock') {
      const time = el('div', { class: 'hd-screensaver__time' });
      const date = el('div', { class: 'hd-screensaver__date' });
      children.push(el('div', { class: 'hd-screensaver__clock', children: [time, date] }));
      const paint = () => {
        const now = new Date();
        setText(time, formatTime(now));
        setText(date, now.toLocaleDateString(formatLocale(), {
          weekday: 'long', month: 'long', day: 'numeric',
        }));
        // See settleRepaint: the once-a-minute digit is the stale-buffer
        // class's worst victim (the kitchen's flashing clock).
        settleRepaint(time);
      };
      paint();
      // One timer, re-armed onto each minute boundary (core/minute.js): the
      // minute is the only thing displayed, so it turns exactly when the
      // minute does and nothing is repainted in between — not the 10s this
      // used to be, and never the 60 wakeups a minute that show up as a warm
      // panel.
      this._clockTimer?.();
      this._clockTimer = everyMinute(paint);
    }
    return children;
  }
}

/** `black` unless a richer mode was asked for by name. */
function normaliseMode(mode) {
  return ['clock', 'ambient', 'night', 'photos'].includes(mode) ? mode : 'black';
}

/** `dark` unless a legal alternative was asked for by name. */
function normaliseAppearance(appearance) {
  return ['auto', 'light'].includes(appearance) ? appearance : 'dark';
}
