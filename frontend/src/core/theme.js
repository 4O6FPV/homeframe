/**
 * Theming — NFR-9 ("Theming (light/dark, per-room/per-time)").
 *
 * Three inputs decide what a panel looks like, in priority order:
 *
 *   1. An explicit runtime override (the operator picked one in the panel menu)
 *   2. The dashboard's `theme` field — this is the *per-room* lever, because a
 *      dashboard is assigned to a room's panel. There is no separate room-theme
 *      concept to keep in sync with it.
 *   3. `auto`, which follows the clock — and only falls back to the OS
 *      preference when the clock is not usable.
 *
 * Per-time is resolved from the *clock*, not `prefers-color-scheme`. A wall
 * panel is a fixed appliance: Chromium in kiosk mode reports whatever the OS
 * says, which on a Pi is "light" forever regardless of the hour. The whole
 * point of NFR-9's per-time clause is that a bedroom panel stops glowing white
 * at 2am, and an OS media query will not deliver that.
 *
 * Applied by setting `data-theme` on the document element; the CSS carries both
 * palettes. No stylesheet swap, so a theme change cannot flash unstyled content
 * or drop a frame on a Pi.
 */

import { rememberBootLook } from './boot-look.js';
import { defaultIsNight } from '../runtime/backgrounds.js';

/** Themes the runtime ships. Named themes resolve to a base palette + accent. */
export const THEMES = {
  auto: { base: null, label: 'Auto (follows time of day)' },
  light: { base: 'light', label: 'Light' },
  dark: { base: 'dark', label: 'Dark' },
  // Deliberately more than a palette tweak: NFR-9 also requires WCAG AA, and
  // AA on a glossy panel in daylight is not the same problem as AA on a
  // monitor. This is the escape hatch for a panel in a bright kitchen.
  'high-contrast': { base: 'high-contrast', label: 'High contrast' },
};

export const THEME_NAMES = Object.keys(THEMES);

/**
 * Resolve a theme name to the palette actually applied.
 *
 * Exported separately from the controller so it is testable without a DOM and
 * without waiting for a clock tick.
 */
export function resolveTheme(
  name,
  { now = new Date(), prefersDark = null, isNight = defaultIsNight } = {},
) {
  const theme = THEMES[name] ? name : 'auto';
  if (theme !== 'auto') return THEMES[theme].base;

  // `isNight` is injected rather than read from the clock here so the panel has
  // exactly one notion of night. The dashboard's day/night setting drives the
  // background as well, and two independent clocks means the wallpaper going
  // dark while the palette stays light — which reads as a rendering bug, not a
  // setting.
  //
  // Clock first (see the module note), OS preference only as a tiebreaker for
  // the ambiguous daytime hours where a user preference is genuinely the best
  // signal available.
  if (isNight(now)) return 'dark';
  return prefersDark ? 'dark' : 'light';
}


/** The three phases the design language names, in the order a day runs. */
export const PHASES = ['day', 'evening', 'night'];

/**
 * Which phase a board should be in, given the phases it has enabled.
 *
 * The set is the mechanism, and its size does the work. One entry pins it — an
 * always-light kitchen, an always-dark cinema room, a nursery that only ever
 * wants the limited screen. Several and the schedule chooses among *those*.
 *
 * The important property is negative: a phase this board has turned off cannot be
 * reached, by a clock, by an ambient sensor, or by a future scheduling change. A
 * room that has said it never wants the 2am screen will never be given it. That is
 * why this takes the enabled set rather than consulting it afterwards — filtering
 * a decision already made is how "always light" ends up dark for an hour.
 */
export function resolvePhase(enabled, { now = new Date(), isNight = defaultIsNight,
                                        isDeepNight = null, ambientDark = null } = {}) {
  const allowed = PHASES.filter((phase) => (enabled ?? []).includes(phase));
  // No enabled set at all is an older board, which behaved as day/evening.
  const usable = allowed.length ? allowed : ['day', 'evening'];
  if (usable.length === 1) return usable[0];

  // Deep night first, because it is the most specific claim on the screen. Falls
  // back to the night decider where no separate deep-night rule is given, so a
  // board that enables all three still behaves before that arrives (#102).
  //
  // Deliberately above the ambient hold: the sleep window is the room's
  // explicit schedule, and a bedroom with its lamp on at 2am still wants the
  // 2am screen — the touch override is what wakes it, not the lamp.
  const deep = isDeepNight ? isDeepNight(now) : false;
  if (deep && usable.includes('night')) return 'night';
  // The room's own light gets a veto, never a vote (DESIGN-LANGUAGE.md: clock
  // and sensor *together*, "because a dark kitchen at 4pm in December is still
  // daytime"). `ambientDark === false` — a measured bright room — holds the
  // board in day past the clock: the lights are on, a dark palette under them
  // is glare, and when the room goes dark the panel follows it. A dark reading
  // (true) changes nothing the clock did not already decide, and unknown
  // (null: no sensor, no reading yet) leaves the clock alone entirely.
  if (isNight(now) && !(ambientDark === false && usable.includes('day'))) {
    // Dark if the board has it; otherwise the darkest thing it does allow, which
    // for a night-only board is `night` and for a day-only board is `day`.
    if (usable.includes('evening')) return 'evening';
    if (usable.includes('night')) return 'night';
    return usable[usable.length - 1];
  }
  return usable.includes('day') ? 'day' : usable[0];
}

/** The palette a phase renders in. `night` is a modifier on dark, not a third. */
export function paletteForPhase(phase) {
  return phase === 'day' ? 'light' : 'dark';
}

export class ThemeController {
  /**
   * @param {object} options
   * @param {Document} [options.document]
   * @param {() => Date} [options.clock] injectable so tests do not wait for 9pm
   */
  constructor({
    document: doc = globalThis.document,
    clock = () => new Date(),
    isNight = defaultIsNight,
  } = {}) {
    this._doc = doc;
    this._clock = clock;
    this._isNight = isNight;
    this._dashboardTheme = 'auto';
    /** Which phases the mounted board allows. Empty until a board is mounted. */
    this._phases = null;
    /** The panel's deep-night window, once the server has sent one. */
    this._isDeepNight = null;
    /** What the room's light sensor last said: true dark, false bright, null unknown. */
    this._ambientDark = null;
    /** An admin preview's pinned phase; never set on a token-authenticated load. */
    this._phasePin = null;
    this._override = null;
    /** The house's "high contrast when the device asks" setting; on unless turned off. */
    this._autoContrast = true;
    this._contrast = null;
    this._timer = null;
    this._media = null;
    this._applied = null;
    this._listeners = new Set();
  }

  /** The theme *name* in effect (may be 'auto'). */
  get name() {
    return this._override ?? this._dashboardTheme ?? 'auto';
  }

  /** The palette actually applied ('light' | 'dark' | 'high-contrast'). */
  get palette() {
    return this._applied;
  }

  start() {
    const win = this._doc?.defaultView;
    if (this._media === null && typeof win?.matchMedia === 'function') {
      this._media = win.matchMedia('(prefers-color-scheme: dark)');
      this._contrast = win.matchMedia('(prefers-contrast: more)');
      this._onMedia = () => this.refresh();
      for (const query of [this._media, this._contrast]) query.addEventListener?.('change', this._onMedia);
    }
    this.refresh();
    this._schedule();
    return this;
  }

  stop() {
    if (this._timer) {
      clearTimeout(this._timer);
      this._timer = null;
    }
    for (const query of [this._media, this._contrast]) {
      if (query && this._onMedia) query.removeEventListener?.('change', this._onMedia);
    }
    this._media = this._contrast = null;
  }

  /**
   * The house's "use the high-contrast look when the device asks for more
   * contrast" setting (Appearance.auto_high_contrast). On unless it is `false`.
   * Only ever fills in for `auto`: any theme somebody chose still wins.
   */
  setAutoContrast(enabled) {
    this._autoContrast = enabled !== false;
    this.refresh();
  }

  /** Called when a dashboard is mounted — its `theme` is the per-room setting. */
  setDashboardTheme(theme) {
    this._dashboardTheme = THEMES[theme] ? theme : 'auto';
    this.refresh();
  }

  /**
   * Which phases the mounted board allows.
   *
   * An explicit `theme` still wins — somebody who pinned a board to `light` has
   * said something more specific than which phases it may use. This decides what
   * `auto` is allowed to resolve to.
   */
  setPhases(phases) {
    this._phases = Array.isArray(phases) && phases.length ? phases : null;
    this.refresh();
  }

  /**
   * When this panel considers it deep night.
   *
   * Without one, a board that enables `night` never reaches it — which is the
   * honest behavior: "night" here means the hours the room is actually asleep,
   * and nothing else in the system knows that except the panel's own schedule.
   */
  setNightWindow(window) {
    this._isDeepNight = nightWindowTest(window);
    this.refresh();
  }

  /**
   * The room's illuminance, in lux, from the board's own sensor.
   *
   * With hysteresis, because dusk crosses any single threshold slowly and a
   * palette that flaps light/dark/light while the sun goes down reads as a
   * broken screen: dark below ~20 lux (a room with its lights off), bright
   * above ~40 (a room somebody has lit), and between the two the last answer
   * stands. A reading that is not a number — `unavailable`, an empty state,
   * a sensor that left — resets to unknown rather than to a guess, and the
   * clock decides alone again. Note `Number('')` is 0, which would read an
   * empty state as pitch dark; hence the explicit emptiness check.
   */
  setAmbientLux(value) {
    const text = String(value ?? '').trim();
    const lux = text === '' ? NaN : Number(text);
    if (!Number.isFinite(lux)) this._ambientDark = null;
    else if (lux < 20) this._ambientDark = true;
    else if (lux > 40) this._ambientDark = false;
    this.refresh();
  }

  /**
   * Pin the phase outright — the admin's preview lever (#120).
   *
   * Exists so a person building the 2am screen does not have to wait for 2am.
   * The caller gates WHO may pin: the runtime only ever calls this for a
   * `?phase=` override on a session-authenticated load, never on a
   * token-authenticated one — a wall panel must not be pinnable to daytime by
   * anything as accidental as a URL parameter.
   */
  setPhasePin(phase) {
    this._phasePin = PHASES.includes(phase) ? phase : null;
    this.refresh();
  }

  /** The phase currently applied, for anything that needs more than the palette. */
  get phase() {
    if (this._phasePin) return this._phasePin;
    if (this._dashboardTheme !== 'auto' || this._override) {
      // Pinned by theme rather than by phase: report the phase its palette
      // corresponds to, so `data-phase` never contradicts `data-theme`.
      return this._applied === 'light' ? 'day' : 'evening';
    }
    return resolvePhase(this._phases, {
      now: this._clock(),
      isNight: this._isNight,
      isDeepNight: this._isDeepNight,
      ambientDark: this._ambientDark,
    });
  }

  /** An explicit choice at the panel, which outranks the dashboard's setting. */
  setOverride(theme) {
    this._override = THEMES[theme] ? theme : null;
    this.refresh();
  }

  onChange(listener) {
    this._listeners.add(listener);
    return () => this._listeners.delete(listener);
  }

  refresh() {
    // A device that asks for more contrast gets the high-contrast look where
    // nothing was chosen (`auto`, no pinned preview phase). An explicit theme
    // is not `auto`, so it always wins.
    const wantsMore = this._autoContrast && this.name === 'auto'
      && !this._phasePin && this._contrast?.matches;
    // Where a board has said which phases it uses, the phase decides the palette
    // — otherwise `auto` could resolve to dark on a board that only allows day.
    const phase = wantsMore ? null : this._phasePin ?? (this._dashboardTheme === 'auto' && !this._override && this._phases
      ? resolvePhase(this._phases, {
          now: this._clock(),
          isNight: this._isNight,
          isDeepNight: this._isDeepNight,
          ambientDark: this._ambientDark,
        })
      : null);
    const palette = wantsMore
      ? 'high-contrast'
      : phase
      ? paletteForPhase(phase)
      : resolveTheme(this.name, {
          now: this._clock(),
          prefersDark: this._media ? this._media.matches : null,
          isNight: this._isNight,
        });
    /* Bail out only when *nothing* has changed.
     *
     * This used to compare the palette alone, which was right while the palette
     * was the only thing applied. It now also writes `data-phase` and
     * `data-night`, and a board moving from evening to night keeps the same dark
     * palette — so the early return skipped the very transition the phase exists
     * to express. Worse, `data-phase` was never written at all on a first mount:
     * `setDashboardTheme` applies the palette, so by the time `setPhases` ran
     * there was nothing left to change and it returned early. */
    if (palette === this._applied && phase === this._phase) return palette;
    this._phase = phase;
    this._applied = palette;
    const root = this._doc?.documentElement;
    if (root) {
      root.dataset.theme = palette;
      // A second axis, deliberately not a third palette.
      //
      // A bedroom at eleven at night wants the dashboard it always had, only
      // quieter: the TV controls still readable, the colors pulled most of
      // the way to gray, nothing emitting more light than it must. That is a
      // *modifier* on the dark palette, not a separate theme — making it one
      // would mean every rule written since gets a third variant to keep in
      // step, and the two would drift the first time somebody added a tile.
      //
      // Distinct from the sleeping face, which replaces the page entirely.
      // This is for when you are awake and using it.
      // Driven by the resolved phase where there is one, so a board that has
      // turned `night` off never gets the modifier — previously this asked the
      // clock directly, which no per-board setting could override.
      // `this._clock()`, not the wall clock. Called with no argument this read
      // real time even where a clock had been injected, so the palette and the
      // night modifier could disagree about the hour — and a test that pins the
      // clock could not pin this.
      const nightly = this._phase
        ? this._phase === 'night'
        : this._isNight(this._clock());
      if (nightly) root.dataset.night = 'true';
      else delete root.dataset.night;
      if (this._phase) root.dataset.phase = this._phase;
      else delete root.dataset.phase;
      // Tells the UA to render form controls and scrollbars to match, which
      // `data-theme` alone does not do.
      root.style.colorScheme = palette === 'light' ? 'light' : 'dark';
      // The shell's first paint, next load (core/boot-look.js).
      rememberBootLook({ theme: palette });
    }
    for (const listener of this._listeners) listener(palette, this.name);
    return palette;
  }

  /**
   * Re-check on the next minute boundary. It was the next hour, to save idle
   * wakeups, but the phase follows the sun (`sun.sun`) and the night window
   * is any HH:MM: with sunset at 16:23 the palette went dark at 17:00, while
   * the wallpaper (backgrounds.js, a minute's repaint) had switched at 16:24,
   * the disagreement boot-theme.js exists to prevent. The minute is when every
   * clock on the wall already wakes (core/minute.js), and refresh() does
   * nothing unless the phase or palette moved.
   */
  _schedule() {
    if (this._timer) clearTimeout(this._timer);
    const now = this._clock();
    const msToNextMinute = 60_000 - (now.getSeconds() * 1000 + now.getMilliseconds());
    this._timer = setTimeout(() => {
      this.refresh();
      this._schedule();
    }, Math.max(50, msToNextMinute));
    // Never hold the process open in tests or Node.
    this._timer?.unref?.();
  }
}

/**
 * A deep-night test from an `HH:MM` window, or `null` where there is none.
 *
 * Taken from the panel's own screen policy rather than a second setting, because
 * that already says when the room is asleep and two windows would drift the first
 * time somebody edited one.
 *
 * Handles a window that crosses midnight, which every real one does: 22:00–07:00
 * is not `start <= now <= end`, and getting that wrong means a bedroom that only
 * reaches its night screen if you set the window inside a single day.
 */
export function nightWindowTest(window) {
  const parse = (value) => {
    const match = /^(\d{2}):(\d{2})$/.exec(String(value ?? ''));
    if (!match) return null;
    const hours = Number(match[1]);
    const minutes = Number(match[2]);
    if (hours > 23 || minutes > 59) return null;
    return hours * 60 + minutes;
  };

  const start = parse(window?.start);
  const end = parse(window?.end);
  if (start === null || end === null) return null;
  // A zero-length window would be permanently false, which is a setting that
  // silently does nothing; treat it as no window at all.
  if (start === end) return null;

  return (now = new Date()) => {
    const minutes = now.getHours() * 60 + now.getMinutes();
    return start < end
      ? minutes >= start && minutes < end
      : minutes >= start || minutes < end;
  };
}
