/**
 * Performance tiers — NFR-1.
 *
 * A Pi 5 renders frosted surfaces, ambient gradients and animated gauges at
 * 4.8% CPU and a locked 60fps; that is measured on the hardware, not assumed.
 * A Pi Zero driving a 5" panel cannot, and would drop frames on every state
 * change. One design that survives the weakest device wastes the strongest,
 * so the *same dashboard* renders at three levels of richness.
 *
 *   high      frosted surfaces, ambient gradients, animated arcs, full motion
 *   standard  solid surfaces, shadows, short transitions
 *   low       flat surfaces, no blur, no gradients, no transitions
 *
 * The profile's tier is the starting point. The panel then measures its own
 * frame rate and steps down if the hardware disagrees with the label — because
 * a mislabelled profile should degrade rather than stutter, and because a
 * label nobody verifies is a label that eventually lies.
 */

export const TIERS = ['low', 'standard', 'high'];

/** Below this, the tier steps down. 45fps is where dropped frames become
 *  visible as judder on a panel showing a moving gauge. */
export const MIN_ACCEPTABLE_FPS = 45;

/** Frames to watch before judging. Short enough not to delay first paint,
 *  long enough that one slow frame during mount does not condemn the device. */
const SAMPLE_MS = 2500;

export function normaliseTier(value) {
  return TIERS.includes(value) ? value : 'standard';
}

export function stepDown(tier) {
  const index = TIERS.indexOf(normaliseTier(tier));
  return TIERS[Math.max(0, index - 1)];
}

/**
 * Measure the panel's actual frame rate.
 *
 * @returns {Promise<number>} frames per second, rounded
 */
export function measureFps({ sampleMs = SAMPLE_MS, raf = requestAnimationFrame, now = () => performance.now() } = {}) {
  return new Promise((resolve) => {
    let frames = 0;
    const started = now();
    const tick = () => {
      frames += 1;
      const elapsed = now() - started;
      if (elapsed < sampleMs) raf(tick);
      else resolve(Math.round(frames / (elapsed / 1000)));
    };
    raf(tick);
  });
}

export class TierController {
  constructor({ document: doc = globalThis.document, onChange = null } = {}) {
    this._doc = doc;
    this._onChange = onChange;
    this.tier = 'standard';
    this.measured = null;
    // What this device measured itself down to. Every reconnect's hello applies
    // the profile's tier again, and verify runs once, so a Pi that had stepped
    // down went back to frosted, blurred tiles on each reconnect. The floor holds.
    this._ceiling = null;
  }

  /** Apply the profile's tier immediately, before any measurement — never above
   *  what this device has measured it can render. */
  apply(tier) {
    const asked = normaliseTier(tier);
    this.tier = this._ceiling && TIERS.indexOf(asked) > TIERS.indexOf(this._ceiling) ? this._ceiling : asked;
    const root = this._doc?.documentElement;
    if (root) root.dataset.tier = this.tier;
    this._onChange?.(this.tier);
    return this.tier;
  }

  /**
   * Verify the applied tier against real frame timing, stepping down once if
   * the device cannot keep up.
   *
   * Only ever steps *down*, and only once. Stepping up would mean re-enabling
   * effects on a device that just proved it cannot render them, and a
   * controller that could oscillate would spend its life switching.
   */
  async verify(options = {}) {
    if (this.tier === 'low') return this.tier;
    this.measured = await measureFps(options);
    if (this.measured >= MIN_ACCEPTABLE_FPS) return this.tier;
    const next = stepDown(this.tier);
    // Logged loudly: a panel that silently downgrades looks like a panel that
    // was always plain, and nobody investigates a device that never had a
    // problem to report.
    console.warn(
      `[homeframe] measured ${this.measured}fps at tier "${this.tier}"; ` +
        `stepping down to "${next}". Set performance_tier on the device ` +
        'profile to pin it.',
    );
    this._ceiling = next;
    return this.apply(next);
  }
}
