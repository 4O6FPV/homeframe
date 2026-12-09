/**
 * Camera — the still picture: the badge, the "Connecting…" / "No picture"
 * wait rung, the double-buffered snapshot refresh, the poster's fade, and the
 * snapshot timer. Installed onto the tile by `renderCamera`.
 */

import { setText } from '../../core/dom.js';
import { decodeWithin } from '../../core/picture-bg.js';
import { Transport } from '../../core/transport.js';
import { rememberFrame } from './memory.js';
import { NO_PICTURE_FAILURES, NO_PICTURE_MS, SNAPSHOT_INTERVAL_MS } from './timing.js';

/** The longest a first still stays clear waiting for its own decode. */
const FIRST_DECODE_MS = 2000;

/** The longest it then stays clear waiting to have loaded at all. */
const FIRST_LOAD_MS = 15000;

/** Settles when `img` has loaded or failed, or after `ms`. */
const loadedWithin = (img, ms) => new Promise((resolve) => {
  const done = () => {
    clearTimeout(timer);
    img.removeEventListener('load', done);
    img.removeEventListener('error', done);
    resolve();
  };
  const timer = setTimeout(done, ms);
  img.addEventListener('load', done);
  img.addEventListener('error', done);
});

export function installPicture(t) {
  const { root, state, live, still, badge } = t;

  const setBadge = (text, tone = null) => {
    setText(badge, text ?? '');
    badge.hidden = !text;
    badge.dataset.tone = tone ?? '';
  };

  /**
   * The legible wait state — the first snapshot takes seconds, and during
   * them a loading camera and a dead camera used to present identically:
   * a bare black rectangle. `is-waiting` puts a shimmer on the placeholder
   * and a quiet "Connecting…" badge over it; NO_PICTURE_MS later, with
   * still nothing decoded, the badge escalates to "No picture" so a
   * genuinely dead feed is *named* rather than mistaken for a slow one.
   */
  const beginWaiting = () => {
    // One wait timer, ever. The rung is now armed by whichever state expects
    // frames (see applyStreamState), so a tile that goes snapshot -> live
    // before its first frame would otherwise leave a second timer running
    // with nothing able to cancel it — and a leaked wait timer stamps "No
    // picture" onto a tile that is by then perfectly healthy.
    if (state.waitTimer) clearTimeout(state.waitTimer);
    root.classList.add('is-waiting');
    setBadge('Connecting…', 'wait');
    state.waitTimer = setTimeout(() => {
      state.waitTimer = null;
      if (state.destroyed || !root.classList.contains('is-waiting')) return;
      setBadge('No picture', 'error');
    }, NO_PICTURE_MS);
  };

  /** A frame arrived, from any transport: the wait rung is over. */
  const clearWaiting = () => {
    if (state.waitTimer) {
      clearTimeout(state.waitTimer);
      state.waitTimer = null;
    }
    if (!root.classList.contains('is-waiting')) return;
    root.classList.remove('is-waiting');
    // Only the wait rung's own badges — a transport warning ('warn') that
    // landed mid-wait is somebody else's message and stays.
    if (badge.dataset.tone === 'wait' || badge.dataset.tone === 'error') setBadge(null);
  };

  /**
   * Put a new picture in the still without a blank frame.
   *
   * Decoding into a detached image first (below) was meant to make the swap
   * one frame; Chrome does not carry that decode over to the element whose
   * `src` changes, and the tile painted empty until it decoded again —
   * measured as black tiles on the Cameras page every time the snapshot
   * timer fired (staging nav probe, 2026-10-27). So the decoded image goes
   * on top first, the still changes underneath it and decodes, and only then
   * does the top copy go. Under the <video> in stacking order, so a live
   * picture is never covered.
   */
  const swapStill = async (url, decoded) => {
    if (stillFaded() || typeof still.decode !== 'function') {
      still.src = url;
      return;
    }
    // The first picture: nothing on screen to cover with the decoded copy.
    // Set straight on the element it was drawn as it loaded, over the poster
    // the sheet holds behind it (UI-STANDARDS MOT-9; GLITCH IMG-POP on every
    // camera of the living room tablet, 2026-11-28). Kept clear until this
    // element has decoded it (the copy's decode does not carry over), then
    // shown: the poster stays the picture until then.
    if (!still.getAttribute('src')) {
      still.classList.add('hd-decoding');
      still.src = url;
      try {
        await decodeWithin(still, FIRST_DECODE_MS);
      } catch {
        // Slow (a loaded device): still clear until it has at least loaded,
        // so it is never drawn half arrived; the poster stays the picture.
        // Undecodable or gone: shown anyway, as it was.
        if (!still.complete && still.getAttribute('src') === url) await loadedWithin(still, FIRST_LOAD_MS);
      }
      still.classList.remove('hd-decoding');
      return;
    }
    decoded.className = still.className;
    decoded.classList.add('hd-camera__swap');
    decoded.setAttribute('aria-hidden', 'true');
    decoded.alt = '';
    still.after(decoded);
    still.src = url;
    try {
      await still.decode();
    } catch {
      // Gone or undecodable: the copy on top was the same picture anyway.
    }
    decoded.remove();
  };

  const refreshStill = async () => {
    if (state.destroyed || !state.cameraName) return;
    state.lastStillAt = Date.now();
    // Cache-bust so the browser does not serve the previous frame; the
    // backend caches it for a few seconds anyway.
    /* Ask for the size the tile shows, not the size the camera has.
     *
     * A ~600px-wide tile was being handed 1280x720 and decoding all of it,
     * six at a time on the Cameras page. Leaving that page then cost
     * 318-414ms whatever you tapped next — against 52-81ms for leaving
     * Media — and the profiler put 97.8% of that outside JavaScript: decode,
     * layout, and freeing what the decode allocated.
     *
     * Rounded up to a 120px step so a subpixel relayout does not mint a new
     * URL (and a new upstream fetch) every ten seconds, and floored so a tile
     * that has not been laid out yet still asks for something sensible.
     */
    const shown = Math.round(still.getBoundingClientRect().height
      * (globalThis.devicePixelRatio || 1));
    // A tile on a page that is built but not on screen has no box; it asks
    // for a tile-sized picture rather than the camera's full resolution.
    const wanted = shown > 0 ? Math.min(1080, Math.ceil(shown / 120) * 120) : 360;
    /* No cache-buster here any more, deliberately.
     *
     * It used to carry `?t=<now>`, which made every URL unique and meant the
     * browser could never reuse a decoded frame — so re-entering the Cameras
     * page refetched and re-decoded all six, and they landed one at a time.
     * MEASURED with e2e/settle.mjs: `house -> cameras` showed FOUR distinct
     * pictures where a clean arrival shows two.
     *
     * The buster is not lost, it moved. `FrigateClient.snapshot` busts the
     * UPSTREAM request, which is where it was actually needed — the edge in
     * front of Frigate was serving one frame for seven hours. Our own
     * response carries `max-age=5`, so a tile re-entering inside five seconds
     * paints from memory and a tile past its ten-second timer fetches a
     * genuinely new frame. Both halves are what we want; the unique URL was
     * only ever defeating our own cache. */
    const size = wanted ? `?h=${wanted}` : '';
    const url = `${live().frigate.snapshotUrl(state.cameraName)}${size}`;

    // Decode the next frame *before* it goes on screen.
    //
    // Assigning `src` on a live `<img>` drops the frame it is showing and
    // paints nothing until the replacement arrives. Over a LAN round trip to
    // Frigate that gap is 50-200ms, and it happened on every tile every ten
    // seconds — which reads as the whole wall of cameras blinking. Loading
    // into a detached image first means the bitmap is already decoded and in
    // the memory cache when `src` changes, so the swap is one frame.
    //
    const next = new Image();
    try {
      next.decoding = 'async';
      next.src = url;
      await next.decode();
    } catch {
      // A failed or aborted decode: keep the frame already on screen rather
      // than replacing a stale picture with no picture. But only for a
      // while — a feed that dies after its first frame used to freeze here
      // silently forever, a stale driveway indistinguishable from a live
      // quiet one. Enough consecutive misses and the tile says so; the next
      // good frame takes it back.
      state.stillFailures += 1;
      if (state.stillFailures >= NO_PICTURE_FAILURES) setBadge('No picture', 'error');
      return;
    }
    if (state.destroyed) return;
    // MJPEG streams its multipart JPEGs through this same <img>: a still
    // landing on it would freeze the live picture and close the stream.
    // From the attempt, not the first frame: the mount's still decoded before
    // the stream's first frame, overwrote it, and the desk (MJPEG only) never
    // showed a live camera (2026-10-28). The decode has warmed the cache anyway.
    if (state.player?.transport === Transport.MJPEG || state.player?.ownsImage) return;

    // Remember this frame for the next mount of this camera (`lastFrames`).
    // Fetched again by URL, which lands in the response the decode above
    // just cached (`max-age=5` — the same reuse the no-cache-buster comment
    // banks on), so it costs no second upstream request. Best-effort and
    // fire-and-forget, because a remount poster is a nicety and a snapshot
    // cycle must never fail on it; jsdom has no usable fetch and skips it.
    if (typeof fetch === 'function') {
      fetch(url)
        .then((response) => (response.ok ? response.blob() : null))
        .then((blob) => {
          if (blob) rememberFrame(live().frigate, state.cameraName, blob);
        })
        .catch(() => {});
    }

    await swapStill(url, next);
    if (state.destroyed) return;
    showStill();
    // A good frame ends the post-first-frame escalation as well as the wait
    // rung below. Only the escalation's own badge — a transport warning
    // ('warn') is somebody else's message and stays.
    if (state.stillFailures >= NO_PICTURE_FAILURES && badge.dataset.tone === 'error') {
      setBadge(null);
    }
    state.stillFailures = 0;
    clearWaiting();
  };

  /**
   * The poster's visibility is a fade class, never the `hidden` attribute.
   *
   * The global `[hidden] { display: none !important }` wins over any
   * opacity rule, so `still.hidden = true` yanked the poster out of layout
   * and the JPEG-to-stream handover blinked — the cross-fade the stylesheet
   * promises never ran. `is-faded` keeps the element painted at zero
   * opacity, which also keeps the MJPEG path alive: that transport streams
   * its multipart JPEGs through this same <img>, which must never be
   * display:none while it is the live picture.
   */
  const showStill = () => still.classList.remove('is-faded');
  const fadeStill = () => still.classList.add('is-faded');
  const stillFaded = () => still.classList.contains('is-faded');

  /**
   * A page change must not re-download a picture we already have.
   *
   * MEASURED on the kitchen: twelve tab taps fetched the frontdoor still
   * fifteen times in forty seconds — one every 2.7s against a ten-second
   * timer. The camera is on three of the four pages, and every entry called
   * this, which fetched immediately and started a fresh interval. Six tiles
   * at 60-100KB each, on a Pi, arriving exactly while the new page is trying
   * to paint. It is the same shape as the sheet-open refetch (#166), one
   * level up: the *page* became the trigger.
   *
   * So the immediate fetch is conditional on the picture actually being
   * stale. The timer still runs from now either way, which keeps the tile's
   * ten-second promise without paying for it twice.
   */
  const startSnapshots = () => {
    stopSnapshots();
    const age = Date.now() - (state.lastStillAt ?? 0);
    if (age >= SNAPSHOT_INTERVAL_MS || !still.getAttribute('src')) refreshStill();
    state.snapshotTimer = setInterval(refreshStill, SNAPSHOT_INTERVAL_MS);
  };
  const stopSnapshots = () => {
    if (state.snapshotTimer) clearInterval(state.snapshotTimer);
    state.snapshotTimer = null;
  };

  Object.assign(t, {
    setBadge, beginWaiting, clearWaiting, refreshStill,
    showStill, fadeStill, stillFaded, startSnapshots, stopSnapshots,
  });
}
