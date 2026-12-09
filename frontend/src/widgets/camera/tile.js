/**
 * Camera — one tile's life: its DOM, its state, the fit observer, the warm
 * poster, the bootstrap that resolves the camera and hands it to the stream
 * manager, and teardown. Each concern is installed onto one shared handle
 * (`t`) and they call each other through it, so none of them imports another.
 */

import { onDetailChange } from '../../detail/screen.js';
import { el } from '../../core/dom.js';
import { ICONS } from '../../core/icons.js';
import { decodeWithin } from '../../core/picture-bg.js';
import { createTile } from '../base.js';
import { installExpand, wireTap } from './expand.js';
import { frameFit } from './fit.js';
import { framesBucket } from './memory.js';
import { installPicture } from './picture.js';
import { cameraPlayer, installStream } from './stream.js';
import { installStrip } from './strip.js';
import { streamFor } from './video.js';
import { CAMERA_RETRY_MS } from './timing.js';

/** Build a camera tile; the widget's `render` runs its first update. */
export function renderCamera(ctx) {
  const cameraName = ctx.config?.camera ?? '';

  const video = el('video', {
    class: 'hd-camera__video',
    attrs: {
      // Muted + playsinline is what makes autoplay permissible at all, and
      // a kiosk has no one to click "allow".
      muted: 'muted',
      playsinline: 'playsinline',
      autoplay: 'autoplay',
      disablepictureinpicture: 'true',
    },
  });
  video.muted = true;

  const still = el('img', {
    class: 'hd-camera__still',
    attrs: { alt: '', decoding: 'async' },
  });
  const badge = el('div', { class: 'hd-camera__badge' });
  // A way out, visible only while expanded.
  //
  // Tapping the picture already collapses it, and on a touchscreen filled
  // edge to edge with a driveway there is nothing to say so. An affordance
  // you have to be told about is not an affordance.
  const close = el('button', {
    class: 'hd-camera__close',
    attrs: { type: 'button', 'aria-label': 'Close full screen' },
    on: {
      click: (event) => {
        event.stopPropagation();
        t.collapse();
      },
    },
  });
  // Set rather than passed as a child: `el` takes nodes, not strings, and a
  // bare string reaches `appendChild` as a non-Node.
  close.textContent = '\u00d7';
  const events = el('div', { class: 'hd-camera__events' });
  // Hidden rather than unmounted when the strip is off. The container used
  // to be left out of the tree entirely, which coupled the two surfaces:
  // turning the tile strip off also killed the expanded view's events,
  // because there was nowhere to render them. The expanded view always
  // shows events — "only show that on the LARGE camera view of a single
  // camera" — so the element is always there, and `hidden` (empty, no
  // fetches, no timer) is what "off" means for the tile.
  events.hidden = ctx.config?.show_events === false;
  // The activity chip is separate from `badge`, which reports the *feed*
  // (MJPEG fallback, live unavailable). One says how you are seeing, the
  // other says what is happening; sharing an element would make a barking
  // dog erase a transport warning.
  const activity = el('div', { class: 'hd-camera__activity' });
  activity.hidden = true;
  const overlay = el('div', {
    class: 'hd-camera__overlay',
    children: [activity, badge],
  });

  const frame = el('div', { class: 'hd-camera__frame', children: [still, video, overlay, close] });
  const body = el('div', {
    class: 'hd-camera',
    children: [frame, events],
  });

  // A Frigate camera is not an HA entity, so entity-icon resolution would fall
  // through to the unknown glyph and put a question mark on a working feed.
  const { root, refs } = createTile(ctx, {
    extraClass: 'hd-tile--camera',
    body,
    icon: ICONS.camera ?? ICONS.video,
    domain: 'camera',
  });

  const state = {
    cameraName,
    // When this tile was asked for, for the open's stopwatch (core/marks.js).
    openedAt: performance.now(),
    camera: null,
    expanded: false,
    // `null` until the manager says otherwise — "never told" and "told it is
    // idle" are different tiles, and only the first one is broken.
    streamState: null,
    snapshotTimer: null,
    // When the still was last asked for, so re-entering a page does not
    // re-download a picture that is seconds old. See `startSnapshots`.
    lastStillAt: 0,
    eventsTimer: null,
    player: null,
    streamId: null,
    unregister: null,
    destroyed: false,
    /** Raw newest-first events, kept so expand/collapse can re-order them. */
    events: [],
    fitObserver: null,
    /** The "no picture yet" escalation timer — see NO_PICTURE_MS. */
    waitTimer: null,
    /** The bootstrap's try-again timer — see CAMERA_RETRY_MS. */
    retryTimer: null,
    /** The "registered but never told" watchdog — see STREAM_HEAL_MS. */
    healTimer: null,
    /** Consecutive still refreshes that failed — see NO_PICTURE_FAILURES. */
    stillFailures: 0,
  };

  const live = () => root._ctx ?? ctx;

  /**
   * `cover` fills the box; below CONTAIN_BELOW_ASPECT it letterboxes.
   *
   * Class on the root rather than a style on the media: both the <img> and
   * the <video> follow it, and the stylesheet keeps the expanded view's own
   * `contain` rule alongside. Exposed on _refs so the classifier's wiring
   * can be exercised with fed dimensions — jsdom has no ResizeObserver and
   * gives every box zero size.
   */
  const applyFit = (width, height) => {
    const current = root.classList.contains('is-letterbox') ? 'contain' : 'cover';
    root.classList.toggle('is-letterbox', frameFit(width, height, current) === 'contain');
  };
  if (typeof ResizeObserver !== 'undefined') {
    state.fitObserver = new ResizeObserver((entries) => {
      const box = entries.at(-1)?.contentRect;
      if (box) applyFit(box.width, box.height);
    });
    // The frame, not the tile: the header and the (now floor-height) event
    // strip take their share first, and the picture's crop is decided by
    // the box the picture actually gets.
    state.fitObserver.observe(frame);
  }

  const t = {
    ctx, root, state, live,
    video, still, badge, events,
  };
  installPicture(t);
  installStream(t);
  installStrip(t);
  installExpand(t);
  const {
    setBadge, beginWaiting, showStill, refreshStill, startSnapshots, stopSnapshots,
    stopLive, disarmHeal, registerStream, claimSlot,
    stripEnabled, loadEvents, startEvents, stopEvents, claimScreen,
  } = t;

  // A remount paints the previous mount's frame before anything is fetched
  // (see `lastFrames`). The wait rung still runs its course over it — the
  // badge stays honest about the feed — but the tile is never a shimmer
  // when the house already knows what this camera looked like.
  {
    // The still the host is already showing for this camera (a sheet's or a
    // card's own poster, `config.poster`: the same URL, so it is in the page's
    // cache) comes before the last frame this tile held: it is newer, and
    // taking it means the tile does not ask the server for a second copy of
    // the picture the screen is already drawing (issue 135).
    const hosted = ctx.config?.poster;
    const warmPoster = hosted || framesBucket(live().frigate)?.get(cameraName);
    if (warmPoster) {
      still.src = warmPoster;
      // Drawn whole or not at all (UI-STANDARDS MOT-9): a held frame is an
      // object URL, which the browser reads asynchronously. On a busy device
      // it was not there for the tile's first frames and popped in (uiqa
      // crawl IMG-POP on a camera switched to from another camera's sheet,
      // only under host load, 2026-12-08). Clear until this element has it.
      if (!(still.complete && still.naturalWidth > 0) && typeof still.decode === 'function') {
        still.classList.add('hd-decoding');
        const shown = () => still.classList.remove('hd-decoding');
        decodeWithin(still).then(shown, shown);
      }
      if (hosted) state.lastStillAt = Date.now();
      showStill();
    }
  }

  // Bootstrap: resolve the camera, then hand control to the stream manager.
  //
  // Re-armed rather than one-shot. This used to run once, and a transient
  // outage at page mount — the exact minute of a backend deploy — broke the
  // tile permanently: the renderer reuses the element across reconnects and
  // page changes, so "Camera not found" outlived the outage by however long
  // the panel stayed up. A failed resolve now schedules another try, and a
  // success proceeds exactly as a fresh mount would.
  const bootstrap = async () => {
    state.retryTimer = null;
    if (state.destroyed) return;
    if (!state.cameraName) {
      setBadge('No camera selected');
      return;
    }
    let unreachable = false;
    let noFrigate = false;
    try {
      state.camera = await live().frigate.getCamera(state.cameraName);
    } catch (err) {
      noFrigate = err?.code === 'not_configured';
      // The client throws for "could not ask" — the backend down, or a 200
      // whose body carries Frigate's own error — and answers null only from
      // a healthy list. See runtime/frigate.js.
      state.camera = null;
      unreachable = !noFrigate;
    }
    if (state.destroyed) return;
    if (!state.camera) {
      // FR-HA-9's spirit: a camera removed from Frigate shows a placeholder,
      // not a blank tile. The two absences are named apart, because they ask
      // for opposite reactions: "Frigate unreachable" is an outage that will
      // pass on its own, "Camera not found" is a name a healthy Frigate does
      // not have — a config to go fix.
      // And a server with no Frigate connection at all is neither: the
      // household has not set cameras up, so the tile says what they need.
      setBadge(
        noFrigate ? 'Cameras need Frigate' : unreachable ? 'Frigate unreachable' : 'Camera not found',
        'error',
      );
      root.classList.add('hd-tile--broken');
      state.retryTimer = setTimeout(bootstrap, CAMERA_RETRY_MS);
      return;
    }
    root.classList.remove('hd-tile--broken');
    // A sheet's layer asks the server to start the stream now (config.warm), a
    // moment before the player asks it for one: its first frame waits on the
    // camera, not on the connect (the doorbell's ring does the same, server side).
    if (ctx.config?.warm) cameraPlayer.loaded?.warmStream(streamFor(state.camera, state.expanded, live().config));

    // The camera exists but no frame has arrived yet: say so, quietly,
    // instead of presenting the dead camera's black rectangle.
    beginWaiting();

    // Registration, its slot claim and the watchdog that proves it landed.
    // The wait rung above is deliberately still armed from here: a tile that
    // hears nothing at all must LOOK like it is waiting, not like it is fine.
    registerStream();

    // The poller only exists for a surface that shows events. Every tile
    // used to start one from here regardless — six cameras on the desk's
    // Cameras tab asking Frigate every thirty seconds for chips the config
    // had turned off. A stripless tile now does zero event work until it is
    // expanded (which starts its own poller — and may already have, if the
    // tap landed before the camera resolved).
    if (stripEnabled() || state.expanded) startEvents();
  };
  bootstrap();

  // Tap expands to full quality and back.
  wireTap(t);

  /* A sheet opening or closing changes the answer to `wantsLive()`, so the
   * tile asks for — or gives up — its slot at that moment rather than at the
   * next state change, which for a quiet camera may never come.
   *
   * It asks, and then it stops. This handler used to also call
   * `applyStreamState(state.streamState)` directly, which was both redundant
   * and the thing the user saw:
   *
   *   - Redundant, because `claimSlot` goes through the manager, and the
   *     manager already calls back into `applyStreamState` — but only when
   *     the state actually *changed*.
   *   - Harmful, because `applyStreamState(LIVE)` is not idempotent. It runs
   *     `showStill(); startLive()`, so re-applying LIVE to a tile that is
   *     already live pops the poster back over the video and restarts the
   *     player.
   *
   * `onDetailChange` is global, so every camera on the page ran that on every
   * sheet open and close — hence "I saw the dogs run inside on the camera and
   * the feed was super stutter back and forth". See the note in
   * `core/streams.js` for the other half of the same thrash. */
  state.undetail = onDetailChange(() => {
    if (state.destroyed) return;
    claimSlot();
  });

  root._destroy = () => {
    state.destroyed = true;
    state.undetail?.();
    state.unregister?.();
    state.unkey?.();
    if (state.waitTimer) clearTimeout(state.waitTimer);
    if (state.retryTimer) clearTimeout(state.retryTimer);
    disarmHeal();
    // Give the screen back. A page change while expanded would otherwise leave
    // the flag set on a root this widget no longer exists in, and the dock
    // would stay hidden with nothing on screen explaining why.
    claimScreen(false);
    stopLive();
    stopSnapshots();
    stopEvents();
    state.fitObserver?.disconnect();
  };

  // `refreshStill` is exposed for the unit test: it is what the ten-second
  // timer calls, and its double-buffering is the whole reason a wall of
  // cameras no longer blinks. Driving it through a fake timer would test the
  // timer, not the swap.
  root._refs = {
    ...refs, video, still, badge, activity, events, state,
    refreshStill, loadEvents, applyFit, startSnapshots,
  };
  return root;
}
