import { describe, expect, it, vi, beforeEach, afterEach } from 'vitest';
import { ThemeController, resolveTheme, THEME_NAMES, resolvePhase, paletteForPhase, nightWindowTest } from './theme.js';

const at = (hour) => new Date(2026, 0, 15, hour, 30, 0);

describe('resolveTheme', () => {
  it('honours an explicit choice regardless of the hour', () => {
    expect(resolveTheme('light', { now: at(23) })).toBe('light');
    expect(resolveTheme('dark', { now: at(9) })).toBe('dark');
    expect(resolveTheme('high-contrast', { now: at(9) })).toBe('high-contrast');
  });

  it('follows the clock on auto — the per-time half of NFR-9', () => {
    expect(resolveTheme('auto', { now: at(22) })).toBe('dark');
    expect(resolveTheme('auto', { now: at(3) })).toBe('dark');
    expect(resolveTheme('auto', { now: at(12) })).toBe('light');
  });

  it('goes dark at night even when the OS insists it is light', () => {
    // The whole point: a kiosk Pi reports "light" forever.
    expect(resolveTheme('auto', { now: at(2), prefersDark: false })).toBe('dark');
  });

  it('uses the OS preference only to break a daytime tie', () => {
    expect(resolveTheme('auto', { now: at(12), prefersDark: true })).toBe('dark');
    expect(resolveTheme('auto', { now: at(12), prefersDark: false })).toBe('light');
  });

  it('treats an unknown theme name as auto rather than throwing', () => {
    expect(resolveTheme('neon', { now: at(12), prefersDark: false })).toBe('light');
    expect(resolveTheme(undefined, { now: at(23) })).toBe('dark');
  });
});

describe('ThemeController', () => {
  let controller;
  let now;

  beforeEach(() => {
    vi.useFakeTimers();
    now = at(12);
    controller = new ThemeController({ clock: () => now });
  });

  afterEach(() => {
    controller.stop();
    document.documentElement.removeAttribute('data-theme');
    document.documentElement.style.colorScheme = '';
    vi.useRealTimers();
  });

  it('stamps data-theme and color-scheme on the document element', () => {
    controller.start();
    expect(document.documentElement.dataset.theme).toBe('light');
    expect(document.documentElement.style.colorScheme).toBe('light');
  });

  it('applies the dashboard theme as the per-room setting', () => {
    controller.start();
    controller.setDashboardTheme('dark');
    expect(document.documentElement.dataset.theme).toBe('dark');
  });

  it('lets a panel override outrank the dashboard', () => {
    controller.start();
    controller.setDashboardTheme('dark');
    controller.setOverride('light');
    expect(controller.palette).toBe('light');
    controller.setOverride(null);
    expect(controller.palette).toBe('dark');
  });

  it('re-evaluates on the minute boundary', () => {
    controller.start();
    expect(controller.palette).toBe('light');
    now = at(21);
    // The next minute's wakeup flips it (it was the next hour: up to 59 min late).
    vi.advanceTimersByTime(60_000);
    expect(controller.palette).toBe('dark');
  });

  it('notifies listeners only when the palette actually changes', () => {
    const seen = [];
    controller.onChange((palette) => seen.push(palette));
    controller.start();
    controller.setDashboardTheme('light');
    controller.setDashboardTheme('auto');
    expect(seen).toEqual(['light']);
  });

  it('stops cleanly and leaves no timer behind', () => {
    controller.start();
    controller.stop();
    now = at(23);
    vi.advanceTimersByTime(6 * 3_600_000);
    expect(controller.palette).toBe('light');
  });

  it('exposes exactly the theme names the builder offers', () => {
    expect(THEME_NAMES).toEqual(['auto', 'light', 'dark', 'high-contrast']);
  });
});

describe('one notion of night', () => {
  it('follows the injected decider rather than its own clock', () => {
    // The dashboard's day/night setting drives the background too. Two
    // independent clocks means the wallpaper going dark while the palette
    // stays light, which reads as a rendering bug rather than a setting.
    const noon = new Date(2026, 6, 25, 12, 0, 0);
    expect(resolveTheme('auto', { now: noon, isNight: () => true })).toBe('dark');

    const midnight = new Date(2026, 6, 25, 2, 0, 0);
    expect(resolveTheme('auto', { now: midnight, isNight: () => false, prefersDark: false }))
      .toBe('light');
  });

  it('still uses the clock when nobody injected one', () => {
    expect(resolveTheme('auto', { now: new Date(2026, 6, 25, 2, 0, 0) })).toBe('dark');
  });

  it('is overridden by an explicit theme, whatever the hour', () => {
    // "Always light" has to mean always, or the setting is a suggestion.
    expect(resolveTheme('light', { isNight: () => true })).toBe('light');
  });
});

describe('night, awake', () => {
  function controller(isNight) {
    const doc = document.implementation.createHTMLDocument('t');
    return { doc, ctl: new ThemeController({ document: doc, isNight: () => isNight }) };
  }

  it('marks the root when it is night, so the palette can quieten', () => {
    // The middle state: the dashboard you always had, only quieter. A bedroom
    // at eleven wants the TV controls readable and the color pulled out of
    // them — not the sleeping face, which replaces the page for a 3am glance.
    const { doc, ctl } = controller(true);
    ctl.setDashboardTheme('auto');
    ctl.refresh();
    expect(doc.documentElement.dataset.theme).toBe('dark');
    expect(doc.documentElement.dataset.night).toBe('true');
  });

  it('takes the mark off in the morning', () => {
    // Otherwise the panel spends the day in a grayscale it was never asked
    // for, which reads as a broken screen rather than a setting.
    const { doc, ctl } = controller(false);
    ctl.setDashboardTheme('dark');
    ctl.refresh();
    expect(doc.documentElement.dataset.theme).toBe('dark');
    expect(doc.documentElement.dataset.night).toBeUndefined();
  });

  it('is a modifier, not a third palette', () => {
    // Deliberate: a separate `night` theme would mean every rule written since
    // needs a third variant, and the two drift the first time somebody adds a
    // tile. The theme name stays one of the four that already exist.
    const { doc, ctl } = controller(true);
    ctl.setDashboardTheme('auto');
    ctl.refresh();
    expect(['light', 'dark', 'high-contrast']).toContain(doc.documentElement.dataset.theme);
  });
});

// --- phases per board (#102) --------------------------------------------------

describe('which phases a board is allowed to be in', () => {
  /**
   * The user's own framing: "we should be able to enable which modes per endpoint
   * — maybe some we always want dark or light or only night. Or some we want all 3
   * (bedroom) but only 2 dark and light (office)."
   *
   * So the enabled set is the mechanism and its size does the work. The property
   * that matters is negative: a phase a board has turned off must be unreachable,
   * whatever the clock says.
   */
  const day = new Date(2026, 6, 29, 13, 0);
  const evening = new Date(2026, 6, 29, 22, 30);
  const isNight = (at) => at.getHours() >= 21 || at.getHours() < 6;

  const at = (when, enabled, extra = {}) =>
    resolvePhase(enabled, { now: when, isNight, ...extra });

  it('pins a board that enables only one phase', () => {
    // A bright kitchen stays light at 10:30pm; a cinema room stays dark at 1pm.
    expect(at(evening, ['day'])).toBe('day');
    expect(at(day, ['evening'])).toBe('evening');
    expect(at(day, ['night'])).toBe('night');
  });

  it('runs an office through light and dark, and never the 2am screen', () => {
    expect(at(day, ['day', 'evening'])).toBe('day');
    expect(at(evening, ['day', 'evening'])).toBe('evening');
    // Even asked directly for deep night.
    expect(at(evening, ['day', 'evening'], { isDeepNight: () => true })).toBe('evening');
  });

  it('lets a bedroom reach all three', () => {
    const all = ['day', 'evening', 'night'];
    expect(at(day, all)).toBe('day');
    expect(at(evening, all)).toBe('evening');
    expect(at(evening, all, { isDeepNight: () => true })).toBe('night');
  });

  it('treats a board with no phases as the old day/evening behaviour', () => {
    // Nothing changes by upgrading a board that predates the field.
    expect(at(day, undefined)).toBe('day');
    expect(at(evening, null)).toBe('evening');
    expect(at(evening, [])).toBe('evening');
  });

  it('ignores a phase order somebody typed backwards', () => {
    expect(at(day, ['night', 'evening', 'day'])).toBe('day');
  });

  it('maps phases to palettes with night as a modifier on dark', () => {
    // Not a third palette: making it one means every rule written since gets a
    // third variant to keep in step.
    expect(paletteForPhase('day')).toBe('light');
    expect(paletteForPhase('evening')).toBe('dark');
    expect(paletteForPhase('night')).toBe('dark');
  });
});

describe('a phase change is applied even when the palette does not move', () => {
  /**
   * Evening and night are both dark. The controller used to bail out of `refresh`
   * when the palette matched what was already applied — right while the palette
   * was the only thing it wrote, and wrong once it also wrote `data-phase` and
   * `data-night`. The effect was that `data-phase` was never set at all: the
   * palette is applied by `setDashboardTheme`, so by the time `setPhases` ran there
   * was nothing left to change and it returned early.
   */
  const mk = (hour, phases) => {
    const doc = { documentElement: { dataset: {}, style: {} } };
    const controller = new ThemeController({
      document: doc,
      clock: () => new Date(2026, 6, 29, hour, 0),
      isNight: (at) => at.getHours() >= 21 || at.getHours() < 6,
    });
    controller.setDashboardTheme('auto');
    controller.setPhases(phases);
    return doc.documentElement.dataset;
  };

  it('writes the phase on a first mount', () => {
    expect(mk(13, ['day', 'evening']).phase).toBe('day');
  });

  it('distinguishes evening from night despite one shared palette', () => {
    const evening = mk(22, ['day', 'evening']);
    expect(evening.theme).toBe('dark');
    expect(evening.phase).toBe('evening');
    expect(evening.night).toBeUndefined();
  });

  it('never marks a board night when it has not enabled night', () => {
    // The negative property: a room that has said it never wants the 2am screen
    // cannot be given it by a clock.
    expect(mk(3, ['day', 'evening']).night).toBeUndefined();
  });
});

describe('the deep-night window', () => {
  /**
   * Taken from the panel's own screen policy rather than a second setting: it
   * already says when the room is asleep, and two windows would drift the first
   * time somebody edited one.
   */
  const at = (test, hour, minute = 0) => test(new Date(2026, 6, 29, hour, minute));

  it('handles a window that crosses midnight, which every real one does', () => {
    // 22:00–07:00 is not `start <= now <= end`. Getting this wrong means a bedroom
    // only ever reaches its night screen if the window sits inside one day.
    const test = nightWindowTest({ start: '22:00', end: '07:00' });
    expect(at(test, 23)).toBe(true);
    expect(at(test, 2)).toBe(true);
    expect(at(test, 6, 59)).toBe(true);
    expect(at(test, 7)).toBe(false);
    expect(at(test, 14)).toBe(false);
    expect(at(test, 21, 59)).toBe(false);
    expect(at(test, 22)).toBe(true);
  });

  it('handles a window inside one day', () => {
    const test = nightWindowTest({ start: '01:00', end: '05:00' });
    expect(at(test, 3)).toBe(true);
    expect(at(test, 23)).toBe(false);
    expect(at(test, 5)).toBe(false);
  });

  it('is null where there is no window, so night is simply unreachable', () => {
    // The honest behavior: "night" means the hours the room is asleep, and only
    // the panel's own schedule knows that.
    expect(nightWindowTest(null)).toBeNull();
    expect(nightWindowTest({})).toBeNull();
    expect(nightWindowTest({ start: '22:00' })).toBeNull();
    expect(nightWindowTest({ start: 'bedtime', end: 'morning' })).toBeNull();
  });

  it('treats a zero-length window as no window rather than never true', () => {
    // A setting that silently does nothing is worse than one that is absent.
    expect(nightWindowTest({ start: '22:00', end: '22:00' })).toBeNull();
  });

  it('rejects an impossible time rather than computing with it', () => {
    expect(nightWindowTest({ start: '25:00', end: '07:00' })).toBeNull();
    expect(nightWindowTest({ start: '22:00', end: '07:75' })).toBeNull();
  });
});

describe('the room’s own light as a second opinion', () => {
  /**
   * DESIGN-LANGUAGE.md: phase comes from the clock AND the ambient light sensor
   * together, "because a dark kitchen at 4pm in December is still daytime."
   *
   * The shape of the rule: the sensor gets a veto, never a vote. A measured
   * bright room can hold day past the clock; a dark reading can never drag a
   * board into evening while the clock says day; deep night ignores it
   * entirely.
   */
  const day = new Date(2026, 6, 29, 13, 0);
  const evening = new Date(2026, 6, 29, 22, 30);
  const isNight = (at) => at.getHours() >= 21 || at.getHours() < 6;
  const at = (when, enabled, extra = {}) =>
    resolvePhase(enabled, { now: when, isNight, ...extra });

  it('a lit room holds its board in day past the clock', () => {
    expect(at(evening, ['day', 'evening'], { ambientDark: false })).toBe('day');
  });

  it('a dark room at 4pm in December is still daytime', () => {
    // The quote itself: darkness cannot advance the phase, only the clock can.
    expect(at(day, ['day', 'evening'], { ambientDark: true })).toBe('day');
  });

  it('a dark room in the evening changes nothing the clock did not decide', () => {
    expect(at(evening, ['day', 'evening'], { ambientDark: true })).toBe('evening');
  });

  it('no sensor means the clock decides alone, exactly as before', () => {
    expect(at(evening, ['day', 'evening'], { ambientDark: null })).toBe('evening');
    expect(at(evening, ['day', 'evening'])).toBe('evening');
  });

  it('the sleep window outranks a lamp left on at 2am', () => {
    // The touch override is what wakes a bedroom, not its light.
    expect(at(evening, ['day', 'evening', 'night'],
      { isDeepNight: () => true, ambientDark: false })).toBe('night');
  });

  it('a board that has turned day off cannot be held in it', () => {
    expect(at(evening, ['evening'], { ambientDark: false })).toBe('evening');
  });

  describe('lux readings through the controller', () => {
    it('applies hysteresis so dusk does not flap the palette', () => {
      const theme = new ThemeController({
        clock: () => new Date(2026, 6, 29, 22, 30),
        isNight: (at) => at.getHours() >= 21,
      }).start();
      theme.setDashboardTheme('auto');
      theme.setPhases(['day', 'evening']);

      theme.setAmbientLux('120');
      expect(theme.phase).toBe('day'); // bright room holds day
      theme.setAmbientLux('30');
      expect(theme.phase).toBe('day'); // in the dead band the last answer stands
      theme.setAmbientLux('5');
      expect(theme.phase).toBe('evening'); // lights off, the room goes dark
      theme.setAmbientLux('30');
      expect(theme.phase).toBe('evening'); // dead band again, still dark
      theme.stop();
    });

    it('an unavailable sensor resets to unknown rather than guessing', () => {
      const theme = new ThemeController({
        clock: () => new Date(2026, 6, 29, 22, 30),
        isNight: (at) => at.getHours() >= 21,
      }).start();
      theme.setDashboardTheme('auto');
      theme.setPhases(['day', 'evening']);
      theme.setAmbientLux('120');
      expect(theme.phase).toBe('day');
      theme.setAmbientLux('unavailable');
      expect(theme.phase).toBe('evening'); // clock alone again
      // The Number('') === 0 trap: an empty state must not read as pitch dark.
      theme.setAmbientLux('');
      expect(theme.phase).toBe('evening');
      theme.stop();
    });
  });
});

describe('the admin’s phase pin (#120)', () => {
  const build = () =>
    new ThemeController({
      clock: () => new Date(2026, 6, 30, 14, 0), // 2pm
      isNight: (at) => at.getHours() >= 21,
    }).start();

  it('pins any phase regardless of the clock, so 2am is buildable at 2pm', () => {
    const theme = build();
    theme.setPhases(['day', 'evening', 'night']);
    theme.setPhasePin('night');
    expect(theme.phase).toBe('night');
    expect(theme.palette).toBe('dark');
    theme.setPhasePin('evening');
    expect(theme.phase).toBe('evening');
    theme.stop();
  });

  it('outranks even a pinned dashboard theme — a preview must show what it names', () => {
    const theme = build();
    theme.setDashboardTheme('light');
    theme.setPhasePin('night');
    expect(theme.phase).toBe('night');
    theme.stop();
  });

  it('clears back to the schedule, and rejects garbage', () => {
    const theme = build();
    theme.setPhases(['day', 'evening']);
    theme.setPhasePin('night');
    theme.setPhasePin(null);
    expect(theme.phase).toBe('day'); // 2pm again
    theme.setPhasePin('lunch');
    expect(theme.phase).toBe('day'); // not a phase, not a pin
    theme.stop();
  });

  it('writes data-phase and data-night so the night CSS actually engages', () => {
    const doc = document;
    const theme = new ThemeController({
      document: doc,
      clock: () => new Date(2026, 6, 30, 14, 0),
      isNight: (at) => at.getHours() >= 21,
    }).start();
    theme.setPhases(['day', 'evening', 'night']);
    theme.setPhasePin('night');
    expect(doc.documentElement.dataset.phase).toBe('night');
    expect(doc.documentElement.dataset.night).toBe('true');
    theme.setPhasePin(null);
    expect(doc.documentElement.dataset.night).toBeUndefined();
    theme.stop();
  });
});

describe('the palette turns when the night does, not on the next hour', () => {
  it('a 22:30 night is dark by 22:31, not 23:00', () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date(2026, 10, 28, 22, 29, 10));
    let night = false;
    const ctl = new ThemeController({ isNight: () => night, clock: () => new Date() }).start();
    expect(ctl.palette).toBe('light');
    vi.setSystemTime(new Date(2026, 10, 28, 22, 30, 0));
    night = true;
    vi.advanceTimersByTime(60_000);
    expect(ctl.palette).toBe('dark');
    ctl.stop();
    vi.useRealTimers();
  });
});

describe('a device that asks for more contrast', () => {
  function controller(more) {
    const doc = document.implementation.createHTMLDocument('t');
    const query = (matches) => ({ matches, addEventListener() {}, removeEventListener() {} });
    Object.defineProperty(doc, 'defaultView', {
      value: { matchMedia: (q) => query(q.includes('prefers-contrast') ? more : false) },
    });
    return { doc, ctl: new ThemeController({ document: doc, isNight: () => false }) };
  }

  it('gets the high-contrast look where no theme was chosen', () => {
    const { doc, ctl } = controller(true);
    ctl.start();
    ctl.setPhases(['day', 'evening']);
    expect(doc.documentElement.dataset.theme).toBe('high-contrast');
    ctl.stop();
  });

  it('keeps an explicit theme, a pinned preview phase and the house switch', () => {
    const { doc, ctl } = controller(true);
    ctl.start();
    ctl.setDashboardTheme('light');
    expect(doc.documentElement.dataset.theme).toBe('light');
    ctl.setDashboardTheme('auto');
    ctl.setOverride('dark');
    expect(doc.documentElement.dataset.theme).toBe('dark');
    ctl.setOverride(null);
    expect(doc.documentElement.dataset.theme).toBe('high-contrast');
    ctl.setPhasePin('evening');
    expect(doc.documentElement.dataset.theme).toBe('dark');
    ctl.setPhasePin(null);
    ctl.setAutoContrast(false);
    expect(doc.documentElement.dataset.theme).toBe('light');
    ctl.stop();
  });

  it('changes nothing for a device that did not ask', () => {
    const { doc, ctl } = controller(false);
    ctl.start();
    expect(doc.documentElement.dataset.theme).toBe('light');
    ctl.stop();
  });
});
