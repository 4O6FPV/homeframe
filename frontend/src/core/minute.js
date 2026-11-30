/**
 * The minute boundary — one moment for every clock on the wall.
 *
 * Four clocks repainted the minute on four cadences of their own: the strip
 * on a boundary timer, the bare clock and the night face every ten seconds,
 * the ambient face every twenty from whenever it happened to go up. MEASURED
 * on the kitchen (2026-09-15): the ambient tick sat at :18.45/:38.45/:58.45,
 * so the resting clock turned up to twenty seconds late — and the strip's
 * own boundary repaint, invisible under the saver, presented the stale digit
 * from another swapchain buffer in between. Two clocks disagreeing about
 * when the minute is, on one screen, was the flash.
 *
 * One helper, then: a single timeout re-armed onto each boundary. No
 * per-second interval — a Pi waking sixty times a minute to change nothing
 * is the sort of idle cost that shows up as a warm panel — and no drift, since
 * each arm is measured from the clock rather than added to the last delay.
 */

/** Milliseconds until the next :00, from whatever the clock says now. */
export function msToNextMinute(now = Date.now()) {
  return 60_000 - (now % 60_000);
}

/**
 * Call `fn` on every minute boundary. Returns a stop function.
 *
 * A clock jump (NTP) can land a tick early; the re-arm then measures the
 * remaining milliseconds and fires again on the true boundary — two repaints
 * of one minute, which is harmless. The 50ms floor keeps a timer that fired a
 * millisecond early from spinning.
 */
export function everyMinute(fn) {
  let timer = null;
  const arm = () => {
    timer = setTimeout(tick, Math.max(50, msToNextMinute()));
    timer?.unref?.();
  };
  const tick = () => {
    // Re-armed whatever the paint does: one thrown repaint must not silence
    // the clock for the rest of the day.
    try {
      fn();
    } finally {
      arm();
    }
  };
  arm();
  return () => clearTimeout(timer);
}
