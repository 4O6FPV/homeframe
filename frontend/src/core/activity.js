/**
 * Is somebody using this panel? — the one answer every "may I change the
 * screen now?" question asks.
 *
 * Before this, each thing that could move the glass under a person decided for
 * itself: the mount gate held only while a finger was physically down, the
 * screensaver kept its own timer, and a reload, a page switch from the server
 * or a reassign did not ask at all. So a remount could land a second after a
 * tap, mid-read of a detail screen, or between two taps of a thermostat.
 *
 * In use means any of:
 *   - a touch, click, key or wheel in the last `quietMs`
 *   - a finger still down (a press, a drag, a slider)
 *   - a text field with text in it focused, typed into in the last
 *     `typingIdleMs` (15 min)
 *   - something a person opens (a page, a sheet, a detail screen, the
 *     on-screen keyboard) open, and touched or opened in the last
 *     `openIdleMs` (5 min)
 *
 * Open used to count however long ago anybody touched it. The kitchen kept a
 * music mode screen that had said "Music mode ended" for an hour, reported
 * itself in use the whole time (so the server never rested it), and held the
 * deploy's reload until somebody closed it (2026-11-26). Something left open
 * and untouched is not somebody mid-task: after `openIdleMs` the panel is
 * idle, and what waits (a reload, a remount) goes ahead and closes it.
 *
 * `inTask()` is the narrower question the mount gate asks: a finger down,
 * text being typed, or something open and recently touched, without the
 * `quietMs` after a plain tap on the board.
 *
 * `whenIdle(key, fn)` runs `fn` once nobody is using the panel, replacing any
 * earlier wait under the same key, with an optional `maxWaitMs` after which it
 * runs regardless (for things that must happen eventually). Non-critical
 * changes to the screen go through here; critical ones (an alarm, the panel
 * being told to show a camera because the doorbell rang) do not.
 */

export const DEFAULT_QUIET_MS = 90_000;
/** Something open and untouched this long is left open, not in use. */
export const OPEN_IDLE_MS = 5 * 60_000;
/** Something you read while your hands are busy (a recipe being cooked,
 *  `data-hd-awake` on it) holds the panel awake this long after the last touch:
 *  the kitchen rested five minutes into a recipe and closed it under the cook. */
export const AWAKE_IDLE_MS = 45 * 60_000;
/** A field with text in it, untouched this long, was abandoned. */
export const TYPING_IDLE_MS = 15 * 60_000;
const POLL_MS = 1000;

const INPUT_EVENTS = ['pointerdown', 'pointerup', 'keydown', 'wheel', 'touchstart'];

export function createActivity(doc = document, {
  quietMs = DEFAULT_QUIET_MS,
  openIdleMs = OPEN_IDLE_MS,
  typingIdleMs = TYPING_IDLE_MS,
  now = () => Date.now(),
  busy = () => false,
} = {}) {
  let lastInputAt = -Infinity;
  let pressed = 0;
  /* When the current open stretch began: something can open without a tap on
   * this document (a deep link, a screen opened by script), and it counts
   * from then. */
  let openedAt = null;
  const waits = new Map();
  /* Inside check(): an idle task that waits again (a `whenIdle` from its own
   * callback) is looked at on the next poll, not at once. At once, the Cameras
   * still prefetch re-armed itself every 4 ms for as long as the panel was idle,
   * resting included: a timer loop on every wall (UI sign-off, 2026-11-28). */
  let checking = false;
  let timer = null;

  const onInput = (event) => {
    lastInputAt = now();
    if (event.type === 'pointerdown' || event.type === 'touchstart') pressed += 1;
    else if (event.type === 'pointerup') pressed = 0;
    schedule();
  };
  const onRelease = () => {
    pressed = 0;
    lastInputAt = now();
  };
  for (const type of INPUT_EVENTS) doc.addEventListener?.(type, onInput, { capture: true, passive: true });
  doc.addEventListener?.('pointercancel', onRelease, { capture: true, passive: true });
  doc.addEventListener?.('touchend', onRelease, { capture: true, passive: true });

  /** A page that asks to stay awake (data-hd-awake), shown and not parked. */
  const readingAwake = () => [...(doc.querySelectorAll?.('[data-hd-awake]') ?? [])]
    .some((n) => n.isConnected && !n.hidden && !n.closest('.is-parked, [hidden], .is-closing'));

  const surfaceOpen = () => {
    // The surface arbiter's answer first (core/surface-manager.js): a page, a
    // sheet or a detail screen open, or covered by a popup and coming back.
    try {
      if (busy()) return true;
    } catch {
      // A broken answer is not a reason to stop answering.
    }
    const root = doc.documentElement;
    if (root?.classList?.contains('hd-has-detail')) return true;
    // The window face's own sheets (pages/window-parts.js) never set
    // hd-has-detail, so a reload could land on somebody reading one. The window
    // closes its sheets when the panel rests, so this cannot hold forever. A
    // parked sheet (pages/window-park.js) is in the document but not open.
    if (doc.querySelector?.('.hd-win__overlay:not(.is-closing):not(.is-parked)')) return true;
    const kbd = doc.querySelector?.('.hd-kbd');
    return Boolean(kbd && !kbd.hidden && kbd.isConnected);
  };

  /** A focused text field with text in it: somebody typing. */
  const typing = () => {
    const field = doc.activeElement;
    if (!field || !field.isConnected) return false;
    const tag = field.tagName;
    const text = tag === 'TEXTAREA' || (tag === 'INPUT' && !/^(?:button|checkbox|radio|range|submit|reset|color|file|image|hidden)$/i.test(field.type ?? ''));
    return text && !field.readOnly && !field.disabled && String(field.value ?? '').length > 0;
  };

  const sinceTouched = (t) => t - Math.max(lastInputAt, openedAt ?? -Infinity);

  /** A finger down, text being typed, or something open and recently touched. */
  const inTask = () => {
    if (pressed > 0) return true;
    const t = now();
    if (typing() && t - lastInputAt < typingIdleMs) return true;
    if (!surfaceOpen()) {
      openedAt = null;
      return false;
    }
    openedAt ??= t;
    if (sinceTouched(t) < openIdleMs) return true;
    return readingAwake() && sinceTouched(t) < AWAKE_IDLE_MS;
  };

  const idleMs = () => (inTask() ? 0 : Math.max(0, now() - lastInputAt));

  const isActive = (quiet = quietMs) => idleMs() < quiet;

  function check() {
    timer = null;
    checking = true;
    const t = now();
    for (const [key, wait] of [...waits]) {
      const quiet = wait.quietMs ?? quietMs;
      const overdue = wait.maxWaitMs != null && t - wait.since >= wait.maxWaitMs;
      if (!isActive(quiet) || overdue) {
        waits.delete(key);
        try {
          wait.fn({ overdue });
        } catch (error) {
          console.error(`homeframe: idle task "${key}" failed`, error);
        }
      }
    }
    checking = false;
    schedule();
  }

  function schedule() {
    if (timer !== null || !waits.size) return;
    timer = setTimeout(check, POLL_MS);
    timer?.unref?.();
  }

  return {
    /** Milliseconds since anybody last used the panel; 0 while in use. */
    idleMs,
    isActive,
    /** Somebody mid-task (see the header): what holds a board remount. */
    inTask,
    /** When the last touch, click, key or wheel came (-Infinity before any),
     *  whatever is open: going home after a quiet spell counts from it
     *  (runtime/home-return.js), where `idleMs` holds at 0 while a sheet is open. */
    lastInputAt: () => lastInputAt,
    /** Record use that did not arrive as a DOM event (e.g. a hardware button). */
    touch() {
      lastInputAt = now();
    },
    /**
     * Run `fn` when nobody is using the panel. Same key replaces the earlier
     * wait. Returns a cancel function.
     *
     * @param {string} key
     * @param {(info: { overdue: boolean }) => void} fn
     * @param {{ quietMs?: number, maxWaitMs?: number }} [options]
     */
    whenIdle(key, fn, options = {}) {
      const entry = { fn, since: now(), quietMs: options.quietMs, maxWaitMs: options.maxWaitMs };
      waits.set(key, entry);
      if (!checking && !isActive(options.quietMs ?? quietMs)) {
        // Idle now: still asynchronous, so callers see one behavior.
        if (timer !== null) clearTimeout(timer);
        timer = setTimeout(check, 0);
      } else {
        schedule();
      }
      // Cancels this wait only: a later one under the same key (a board mounted
      // before the last one let go) is not this caller's to cancel.
      return () => {
        if (waits.get(key) === entry) waits.delete(key);
      };
    },
    /** Pending waits, for diagnostics. */
    pending: () => [...waits.keys()],
  };
}
