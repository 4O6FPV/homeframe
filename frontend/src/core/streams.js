/**
 * Live stream lifecycle — NFR-3 (cameras are the biggest cost on-device).
 *
 * Cameras are the dominant cost on a panel, and NFR-3
 * turns that into three rules this module enforces centrally rather than
 * per-widget:
 *
 *   1. **Cap concurrent live streams.** A dashboard with six camera tiles must
 *      not decode six streams. Slots are granted to visible tiles, newest
 *      request first; the rest fall back to periodic snapshots, which cost
 *      almost nothing.
 *   2. **Stop off-screen streams.** A tile scrolled out of view keeps its
 *      decoder running unless something stops it — so an IntersectionObserver
 *      releases the slot, and the freed slot immediately goes to a tile that
 *      *is* visible.
 *   3. **Stop when the panel is not being looked at.** Screensaver, blackout,
 *      or a hidden tab all mean nobody is watching, and a Pi decoding H.264
 *      into a switched-off backlight is pure waste.
 *
 * Centralizing this is what makes rule 1 possible at all: a widget cannot know
 * whether it is the seventh camera on the page.
 */

/** Default ceiling. A Pi 5 handles a few hardware-decoded streams comfortably. */
export const DEFAULT_MAX_CONCURRENT = 4;

export const StreamState = {
  /** Decoding live video. */
  LIVE: 'live',
  /** Visible but over the cap — showing periodic snapshots instead. */
  SNAPSHOT: 'snapshot',
  /** Off-screen or panel asleep — nothing running. */
  IDLE: 'idle',
};

export class StreamManager {
  /**
   * @param {object} [options]
   * @param {number} [options.maxConcurrent]
   * @param {Document} [options.doc] injectable for tests
   */
  constructor({ maxConcurrent = DEFAULT_MAX_CONCURRENT, doc = null } = {}) {
    this.maxConcurrent = maxConcurrent;
    /** Whether a tile may go live at all, or only ever show refreshing stills. */
    this.liveAllowed = true;
    this._doc = doc ?? (typeof document !== 'undefined' ? document : null);

    /** id → { id, visible, wantsLive, requestedAt, onStateChange, state } */
    this._consumers = new Map();
    this._observer = null;
    this._asleep = false;
    this._sequence = 0;

    this._onVisibilityChange = () => {
      // `hidden` covers a backgrounded tab; the screensaver path calls
      // setAsleep directly, because a kiosk browser stays "visible" while the
      // backlight is off.
      this.setAsleep(Boolean(this._doc?.hidden));
    };
    this._doc?.addEventListener?.('visibilitychange', this._onVisibilityChange);

    if (typeof IntersectionObserver !== 'undefined') {
      this._observer = new IntersectionObserver(
        (entries) => {
          for (const entry of entries) {
            const id = entry.target.dataset?.streamId;
            const consumer = id && this._consumers.get(id);
            if (consumer) consumer.visible = entry.isIntersecting;
          }
          this._rebalance();
        },
        // A small margin so a tile scrolling into view starts a beat early
        // rather than showing a blank frame.
        { rootMargin: '96px', threshold: 0.01 },
      );
    }
  }

  // --- registration ------------------------------------------------------

  /**
   * @param {string} id
   * @param {HTMLElement} element the tile, observed for visibility
   * @param {(state: string) => void} onStateChange
   */

  /**
   * Take the budget from the panel's tier rather than from a constant.
   *
   * `DEFAULT_MAX_CONCURRENT` is a guess that has to be wrong for somebody: four
   * simultaneous streams is generous on a Pi 5 and more than a Pi 3 can decode
   * while still answering touches. The server knows which board this is and what
   * that board measured, so it sends the number — one table, not a constant
   * copied onto every panel. See ENDPOINT-CONTRACT.md.
   *
   * Applied live rather than only at construction: a panel can be reassigned to a
   * different profile, and a cap it adopted at boot would then be the previous
   * board's answer. Lowering it while streams are running releases the excess
   * rather than waiting for them to end on their own.
   */
  applyCapabilities({ max_live_streams: max, live_streams: live, stream_transports: transports } = {}) {
    if (Number.isFinite(max) && max >= 0) this.maxConcurrent = max;
    if (typeof live === 'boolean') this.liveAllowed = live;
    // Which transports this hardware may attempt (low tier: ["mjpeg"] only).
    // Held here because this object already carries the tier's other stream
    // policy; the camera widget hands it to each player it builds.
    if (Array.isArray(transports)) this.transports = transports;
    this._rebalance?.();
    return { maxConcurrent: this.maxConcurrent, liveAllowed: this.liveAllowed };
  }

  register(id, element, onStateChange) {
    this._sequence += 1;
    const consumer = {
      id,
      element,
      onStateChange,
      // Assume visible until the observer says otherwise: with no observer
      // available (jsdom, old browsers) everything stays eligible, which
      // degrades to "cap only" rather than "nothing ever streams".
      visible: true,
      wantsLive: true,
      requestedAt: this._sequence,
      /* No state yet — and `null` is not one, deliberately.
       *
       * This seeded `StreamState.IDLE`, and `_rebalance` only calls a consumer
       * back when the computed state DIFFERS from the one it is holding. So a
       * consumer that registered while the panel was asleep computed IDLE,
       * matched its own seed, and was never called at all: registered, and
       * never told what it was.
       *
       * MEASURED on the kitchen wall: Frigate was down for an hour being
       * upgraded 0.16 -> 0.17, the camera tile's bootstrap retry finally
       * resolved onto a resting panel, and the tile ended up carrying
       * `data-stream-id="k_camera-kgi6v8"` with `data-stream-state` ABSENT —
       * no snapshot request in forty seconds, no transport, `is-waiting` and
       * a "No picture" badge, and nothing in the product able to recover it
       * short of a page reload.
       *
       * `null` makes the first pass an unconditional change, so every consumer
       * is told its state exactly once — IDLE included. That is the honest
       * reading of the contract: a consumer is *told* its state, not merely
       * notified when it changes from a value it was never given. */
      state: null,
    };
    this._consumers.set(id, consumer);

    if (element && this._observer) {
      element.dataset.streamId = id;
      this._observer.observe(element);
    }
    this._rebalance();
    return () => this.unregister(id);
  }

  unregister(id) {
    const consumer = this._consumers.get(id);
    if (!consumer) return;
    if (consumer.element && this._observer) this._observer.unobserve(consumer.element);
    this._consumers.delete(id);
    // Releasing a slot must immediately benefit whoever was waiting.
    this._rebalance();
  }

  /**
   * Ask for (or give up) a live slot — e.g. a tile expanded to full screen
   * wants live; a collapsed one may be happy with snapshots.
   */
  setWantsLive(id, wantsLive) {
    const consumer = this._consumers.get(id);
    if (!consumer) return;

    /* Nothing changed, so nothing happens.
     *
     * USER-REPORTED: "I saw the dogs run inside on the camera and the feed was
     * super stutter back and forth — there is some core issue." There was.
     *
     * `requestedAt` used to be bumped on EVERY call with `wantsLive: true`,
     * including a tile merely re-asserting an intent it already held. Since
     * `_rebalance` sorts newest-first, that made every re-assert a bid that
     * *won* — so with one slot and two eligible tiles:
     *
     *     A asks    -> A live, B snapshot   (B stops its stream)
     *     B re-asks -> newer, so B wins     (A stops its stream)
     *     A re-asks -> newer, so A wins     (B stops its stream)
     *
     * forever, each swap flipping a tile between its poster and its video.
     * That is the stutter, and it is a thrash, not a decode problem. Anything
     * that re-asks on a timer or a state tick feeds it — a re-render, a
     * profile change, or the detail-sheet listener added for #156.
     *
     * So a re-assert is now a no-op, and only a *change* of intent rebalances.
     */
    if (consumer.wantsLive === wantsLive) return;
    consumer.wantsLive = wantsLive;
    if (wantsLive) {
      this._sequence += 1;
      // Most recent *new* intent wins a contested slot: the tile you just
      // tapped is the one you are looking at. Re-asserting is not new intent —
      // it must not be able to take the slot back off whoever holds it.
      consumer.requestedAt = this._sequence;
    }
    this._rebalance();
  }

  /** Screensaver / blackout / panel asleep. */
  setAsleep(asleep) {
    if (this._asleep === asleep) return;
    this._asleep = asleep;
    this._rebalance();
  }

  get asleep() {
    return this._asleep;
  }

  setMaxConcurrent(max) {
    this.maxConcurrent = Math.max(0, max);
    this._rebalance();
  }

  // --- allocation --------------------------------------------------------

  _rebalance() {
    const eligible = [...this._consumers.values()].filter(
      (consumer) => consumer.visible && consumer.wantsLive && !this._asleep,
    );
    // Newest request first, so an expanded or freshly scrolled-in tile wins.
    eligible.sort((a, b) => b.requestedAt - a.requestedAt);

    // `liveAllowed` is the board saying it may not stream at ALL — a stronger
    // statement than a cap, and one this method stored dutifully and then
    // never read: only `maxConcurrent` limited grants, so `live_streams:
    // false` was a policy the manager acknowledged and ignored, and the board
    // it was written for kept decoding. Forbidden means snapshots, not fewer.
    const granted = new Set(
      this.liveAllowed
        ? eligible.slice(0, this.maxConcurrent).map((consumer) => consumer.id)
        : [],
    );

    for (const consumer of this._consumers.values()) {
      let next;
      if (granted.has(consumer.id)) next = StreamState.LIVE;
      else if (consumer.visible && !this._asleep) next = StreamState.SNAPSHOT;
      else next = StreamState.IDLE;

      if (next !== consumer.state) {
        consumer.state = next;
        try {
          consumer.onStateChange(next);
        } catch (error) {
          console.error(`homeframe: stream consumer "${consumer.id}" threw`, error);
        }
      }
    }
  }

  // --- introspection (used by tests and the builder's cost telemetry) ----

  get liveCount() {
    return [...this._consumers.values()].filter((c) => c.state === StreamState.LIVE).length;
  }

  stateOf(id) {
    return this._consumers.get(id)?.state ?? null;
  }

  get consumerCount() {
    return this._consumers.size;
  }

  destroy() {
    this._doc?.removeEventListener?.('visibilitychange', this._onVisibilityChange);
    this._observer?.disconnect();
    this._consumers.clear();
  }
}
