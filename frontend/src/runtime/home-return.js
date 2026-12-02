/**
 * Go back to the home board after a quiet spell (issue #56).
 *
 * A child taps into a room, a camera or the music page and walks away, and the
 * wall stays there until somebody notices. A screen that rests already closes
 * its pages (the saver's `onEnter`, boot-saver.js), but a kitchen wall that
 * never rests while people are about sat on the wrong page for hours.
 *
 * So each screen has a quiet spell (the server's `home_after_s`, two minutes
 * unless the household picked otherwise, 0 for never). Once nobody has touched
 * the screen for that long, it closes what is open (a page, a sheet, a detail
 * screen), goes back to its board's first page (or to the board it was on
 * before somebody tapped through to another) and scrolls to the top.
 *
 * What it never interrupts (`homeHold`): an intercom call, something in front
 * that the house put there (a camera popup, the intercom card, a timer's or a
 * critical alert's card, an alarm), a video playing with its sound or full
 * screen, the on-screen keyboard, a running timer on the glass, or a recipe
 * being cooked from. Those hold it off; it goes home once they end, if the
 * screen is still quiet.
 *
 * Rest belongs to the screensaver and the night faces, which already close
 * what a person had open: nothing here runs while the screen rests. A screen
 * that rested through the quiet spell goes home as it wakes, so the touch that
 * wakes it finds the home board, not the page somebody left an hour ago.
 *
 * A person's own phone or browser (no panel id, runtime/reroute.js
 * `isViewerSession`) never goes home by itself: it is in a hand, and it stays
 * where its person put it. TVs have their own home behavior (tv-app).
 */

import { closeControlSheet } from '../core/sheet.js';
import { getIntercom, isActive as callActive } from '../core/intercom.js';
import { isKeyboardOpen } from '../core/keyboard.js';
import { onWake, isResting } from '../core/rest.js';
import { LAYER } from '../core/surface-manager.js';
import { withBase } from '../core/base.js';
import { closeAllDetails } from '../detail/screen.js';
import { forgetWander, wanderedFrom } from './home-wander.js';

export { forgetWander, noteWander, wanderedFrom } from './home-wander.js';

/** The server's default (models/panel.py `home_after_s`); a test keeps the two the same. */
export const HOME_AFTER_DEFAULT_S = 120;
/** What the admin offers, in seconds; 0 is never. */
export const HOME_AFTER_CHOICES_S = Object.freeze([0, 60, 120, 300, 900]);
/**
 * What stays open through a quiet spell unless the house says otherwise
 * (backend models/stay_open.py STAY_OPEN_DEFAULT): a recipe or the meal plan
 * being cooked from, and music mode. A test keeps the two the same.
 */
export const STAY_OPEN_DEFAULT = Object.freeze(['kitchen', 'music-mode']);

/** Which stay-open feature a window page's route is (pages/window-menu.js). */
const FEATURE_OF_ROUTE = [
  [/^(?:recipes|meals)\b/, 'kitchen'],
  [/^(?:music|watch)$/, 'music'],
  [/^cameras?\b/, 'cameras'],
  [/^(?:calendar|event)$/, 'calendar'],
  [/^(?:shopping|chores)$/, 'lists'],
  [/^timers$/, 'timers'],
];

/** The stay-open feature in front, or null: music mode's screen, else the top window page or sheet. */
export function frontFeature(doc = document) {
  const mm = [...(doc.querySelectorAll?.('.hd-detail--musicmode') ?? [])]
    .find((node) => shown(node) && !node.hasAttribute('inert'));
  if (mm) return 'music-mode';
  const pages = [...(doc.querySelectorAll?.('.hd-win__overlay[data-hd-route]') ?? [])]
    .filter((node) => shown(node) && !node.matches('.is-under, .is-covered'));
  const route = pages.at(-1)?.dataset.hdRoute ?? '';
  return FEATURE_OF_ROUTE.find(([re]) => re.test(route))?.[1] ?? null;
}

/** How often the quiet spell is looked at: a few seconds late is not noticed. */
export const HOME_POLL_MS = 5_000;

const shown = (node) => node.isConnected && !node.hidden
  && !node.closest('[hidden], .is-parked, .is-closing');

/** A video somebody is watching: playing with its sound on, or full screen. A
 *  muted camera stream left open on a page is not one; it is what this closes. */
function watching(doc) {
  if (doc.fullscreenElement || doc.pictureInPictureElement) return true;
  return [...(doc.querySelectorAll?.('video') ?? [])]
    .some((v) => shown(v) && !v.paused && !v.ended && !v.muted && (v.volume ?? 1) > 0);
}

/**
 * Why the screen may not go home now, or null when it may.
 *
 * @param {Document} doc
 * @param {{ surfaces?: { snapshot(): Array<{priority: number}> } | null, call?: object|null, keyboard?: boolean, stayOpen?: string[] }} [said]
 */
export function homeHold(doc = document, {
  surfaces = null,
  call = getIntercom().call,
  keyboard = isKeyboardOpen(),
  stayOpen = STAY_OPEN_DEFAULT,
} = {}) {
  if (callActive(call)) return 'call';
  // Above a detail screen is what the house put in front: a camera popup, the
  // intercom card, a timer's or a critical alert's card, an alarm. A plain
  // alert's card (LAYER.alert) can stay up for a day, so it is not a hold:
  // going home leaves it where it is.
  const front = surfaces?.snapshot?.() ?? [];
  if (front.some((e) => e.priority >= LAYER.popup && e.priority !== LAYER.alert)) return 'front';
  if (keyboard) return 'keyboard';
  const kbd = doc.querySelector?.('.hd-kbd');
  if (kbd && shown(kbd)) return 'keyboard';
  if (watching(doc)) return 'video';
  if ([...(doc.querySelectorAll?.('[data-hd-timer-active]') ?? [])].some(shown)) return 'timer';
  // A recipe being cooked from asks to stay awake (core/activity.js); it is
  // read with the hands busy, so it is not left either.
  if ([...(doc.querySelectorAll?.('[data-hd-awake]') ?? [])].some(shown)) return 'cooking';
  // What the household asked to stay open, while it is in front. Left with
  // Back, it is a touch like any other: the spell starts again from there.
  const feature = frontFeature(doc);
  if (feature && stayOpen?.includes?.(feature)) return 'stay-open';
  return null;
}

/**
 * The clock alone, with everything it asks injected (home-return.test.js).
 *
 * `goHome` runs once per quiet stretch: when the spell has passed since the
 * last touch and nothing holds it. A hold that ends inside the same stretch
 * lets it run then. While resting it waits; a wake after a rest that outlasted
 * the spell runs it at once.
 */
export function createHomeReturn({
  afterS = () => null,
  lastInputAt = () => -Infinity,
  resting = () => isResting(),
  hold = () => null,
  goHome = () => {},
  wake = onWake,
  now = () => Date.now(),
  setTimer = (fn, ms) => setTimeout(fn, ms),
  clearTimer = (id) => clearTimeout(id),
  pollMs = HOME_POLL_MS,
} = {}) {
  const bootAt = now();
  // The input stamp the last return was for: one return per quiet stretch.
  let handled = null;
  // The last touch before the current rest, seen while resting.
  let inputAtRest = null;
  let timer = null;
  let stopped = false;

  const spellMs = () => {
    const s = Number(afterS());
    return Number.isFinite(s) && s > 0 ? s * 1000 : 0;
  };
  // Before any touch the stretch starts at boot, so a reload that kept its
  // page (boot-navigation.js) is not sent home on its first tick.
  const lastInput = () => Math.max(lastInputAt(), bootAt);

  function attempt(input) {
    if (handled === input) return false;
    if (hold()) return false;
    handled = input;
    goHome();
    return true;
  }

  function tick() {
    const spell = spellMs();
    if (!spell) {
      inputAtRest = null;
      return;
    }
    const input = lastInput();
    if (resting()) {
      inputAtRest ??= input;
      return;
    }
    if (now() - input >= spell) attempt(input);
  }

  const offWake = wake(() => {
    const before = inputAtRest;
    inputAtRest = null;
    const spell = spellMs();
    if (before === null || before === handled || !spell || now() - before < spell) return;
    // After the waking touch has been delivered and the saver has gone.
    setTimer(() => {
      if (!stopped && !resting()) attempt(`wake:${before}`);
    }, 0);
  });

  function loop() {
    timer = setTimer(() => {
      timer = null;
      if (stopped) return;
      tick();
      loop();
    }, pollMs);
    timer?.unref?.();
  }
  loop();

  return {
    tick,
    stop() {
      stopped = true;
      if (timer !== null) clearTimer(timer);
      offWake?.();
    },
  };
}

/** Every scrolled container in `root`, back to its top. */
export function scrollToTop(doc = document) {
  const root = doc.scrollingElement ?? doc.documentElement;
  if (root && root.scrollTop) root.scrollTop = 0;
  for (const node of doc.querySelectorAll?.('.hd-root *') ?? []) {
    if (node.scrollTop > 0) node.scrollTop = 0;
  }
}

/**
 * Everything a person opened, off the glass, and the board back at its top:
 * the detail screens, a control sheet, the window's pages and sheets (they end
 * as they do at rest, window-nav.js), every scrolled list. The crawl harness
 * runs the same (`__hf.goHome`).
 */
export function closeForHome({ surfaces = null, doc = document } = {}) {
  closeAllDetails();
  closeControlSheet();
  surfaces?.rest?.();
  scrollToTop(doc);
}

/**
 * Wires the return onto the boot's shared `rt` (runtime/index.js), after the
 * activity clock (boot-navigation.js) and the saver (boot-saver.js).
 */
export function wireHomeReturn(rt) {
  const { renderer, activity, surfaces, dashboardId, panelId, connection } = rt;
  // A person's own phone or browser: it stays where they put it.
  if (!panelId) return null;

  const goHome = () => {
    const board = wanderedFrom(dashboardId);
    if (board) {
      forgetWander();
      window.location.assign(withBase(`/dashboards/${encodeURIComponent(board)}`));
      return;
    }
    const first = connection.dashboard?.pages?.[0]?.id;
    if (first && renderer?.pageId && renderer.pageId !== first) rt.navigateTo(first);
    closeForHome({ surfaces, doc: document });
  };

  // The spell is `rt.homeAfterS`: the server's, from hello and the
  // `home_return` directive (runtime/index.js, boot-directives.js); unknown
  // (null) until it says, so a cached first paint does nothing.
  return createHomeReturn({
    afterS: () => rt.homeAfterS ?? null,
    lastInputAt: () => activity?.lastInputAt?.() ?? -Infinity,
    resting: () => isResting() || Boolean(rt.screensaver?.active),
    // What stays open (rt.homeStayOpen, from hello and the directive); the
    // house's default where the server has not said.
    hold: () => homeHold(document, { surfaces, stayOpen: rt.homeStayOpen ?? STAY_OPEN_DEFAULT }),
    goHome,
  });
}
