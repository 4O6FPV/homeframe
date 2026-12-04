/**
 * Camera — live video and the panel's stream manager: starting the player and
 * stopping it without losing the picture, the live slot, the mode the manager
 * hands down, and the watchdog that heals a tile it never told. Installed onto
 * the tile by `renderCamera`.
 */

import { isDetailOpen } from '../../detail/screen.js';
import { lazyPart } from '../../core/lazy.js';
import { Transport } from '../../core/transport.js';
import { StreamState } from '../../core/streams.js';
import { SNAPSHOT_INTERVAL_MS, STREAM_HEAL_MS } from './timing.js';
import { streamFor, whenFirstFrame } from './video.js';

/* The player (core/player.js: the WebRTC, MSE and MJPEG ladder) is code of its
 * own, loaded on demand (issue 75): a board shows stills until a camera goes
 * live, and many never do. Fetched ahead in idle time after the first paint
 * (core/lazy.js), so a camera going live finds it in memory. */
export const cameraPlayer = lazyPart('camera player', () => import('../../core/player.js'));

export function installStream(t) {
  const {
    ctx, root, state, live, video, still,
    setBadge, beginWaiting, clearWaiting, refreshStill,
    showStill, fadeStill, stillFaded, startSnapshots, stopSnapshots,
  } = t;

  // Every transport failed (or the player's code could not be had): fall back
  // to stills rather than a black rectangle, so the tile still shows the camera.
  const liveFailed = (error) => {
    setBadge(error ? 'Live unavailable' : '', 'warn');
    video.hidden = true;
    startSnapshots();
  };

  const startLive = async () => {
    if (state.destroyed || !state.camera) return;
    stopLive();

    // Show a still immediately as a poster while the stream negotiates.
    //
    // WebRTC signaling plus the first keyframe is a second or two, and a
    // tile that spends that showing a black rectangle with a name on it
    // looks broken — especially on a page of six, where they do not all
    // arrive together. The snapshot is one cached JPEG and it is replaced
    // the moment video paints.
    //
    // A poster the tile has held since before the panel rested is not a
    // poster, it is a photograph of earlier (the player no longer clears
    // it on stop — board-2); past the tile's own ten-second promise it is
    // refreshed under the negotiating stream, like a missing one.
    const stale = Date.now() - (state.lastStillAt ?? 0) >= SNAPSHOT_INTERVAL_MS;
    if (stillFaded() || !still.getAttribute('src') || stale) refreshStill();
    showStill();
    // The refresher and the MJPEG transport write the same <img>. A snapshot
    // timer firing mid-attempt replaces the stream URL and the attempt never
    // loads — so the timer stops before the player starts, and the failure
    // path restarts it.
    stopSnapshots();

    // Substream for a tile, full stream once expanded (NFR-3).
    /* Expanded takes the substream too, unless a board is told it can cope.
     *
     * MEASURED on the kitchen wall: tapping the front door open plays
     * `default_stream`, which for that camera is 3840x2160 — and it managed
     * 82 frames in 45 seconds, about 1.8fps, with only 2 of them dropped.
     * The decoder is not discarding work it cannot keep up with; it simply
     * cannot produce frames faster than that. This is the "camera fps is not
     * even low, it's like stuttering" report.
     *
     * The Pi 5 kept HEVC and dropped H.264, so every Frigate stream is
     * decoded in software. A 4K one cannot play here, and the panel is
     * 1920x1080 — it could not show those pixels even if it decoded them.
     *
     * `full_stream_on_expand` exists so a board that genuinely has the
     * decoder can have the full picture, and defaults to off because none of
     * the boards in this house do. NFR-3 asks for full-res on expand; this
     * honors the intent (the best stream the panel can actually play) rather
     * than the letter (a stream that arrives at 1.8fps).
     */
    const stream = streamFor(state.camera, state.expanded, live().config);
    if (!stream) return;

    // The player's code, when a camera goes live before it was fetched ahead.
    // Stopped, torn down or started again meanwhile: this start is over.
    if (!cameraPlayer.loaded) {
      const asked = state.liveGen;
      try {
        await cameraPlayer.load();
      } catch (error) {
        if (state.destroyed || state.liveGen !== asked) return;
        console.error('homeframe: the camera player could not be loaded', error);
        liveFailed(error);
        return;
      }
      if (state.destroyed || state.liveGen !== asked) return;
    }
    const { CameraPlayer } = cameraPlayer.loaded;

    state.player = new CameraPlayer({
      video,
      image: still,
      stream,
      camera: state.cameraName,
      api: live().frigate,
      transports: live().streams?.transports ?? null,
      onTransport: (transport, error) => {
        if (transport === null) {
          liveFailed(error);
          return;
        }
        stopSnapshots();
        // A live transport is delivering frames — MJPEG through the <img>,
        // everything else into the <video> — so the wait rung is over even
        // though refreshStill never ran, and any run of still failures is
        // broken: frames are arriving.
        state.stillFailures = 0;
        clearWaiting();
        if (transport === Transport.MJPEG) {
          // MJPEG paints into the *image* element — the player streams the
          // multipart JPEGs through the same <img> the poster used. Hiding
          // the image and showing the empty <video> was precisely the desk's
          // "big camera is not live" bug: the stream was running, invisibly,
          // behind a black rectangle.
          video.hidden = true;
          showStill();
          // The CPU-bound last resort, and the desk's (low tier) normal one:
          // worth knowing on a Pi, but it is ours to know, not the household's
          // — a pink "MJPEG" on the picture told them nothing. The log says it.
          console.warn(`homeframe: camera "${state.cameraName}" live as MJPEG`);
          setBadge(null);
        } else {
          // The handover waits for a picture. A transport "succeeding" means
          // the socket or peer is up, not that a frame has decoded: fading
          // the poster then uncovered a black <video> for the half second
          // before the first keyframe — the flash measured on every return
          // to a camera page (staging nav probe, 2026-10-27). The video sits
          // invisible over the poster until it has painted.
          video.hidden = false;
          video.classList.add('is-pending');
          const attempt = state.player;
          whenFirstFrame(video, () => {
            if (state.destroyed || state.player !== attempt) return;
            video.classList.remove('is-pending');
            // The poster fades over the now-painting video rather than
            // leaving layout — see showStill/fadeStill above.
            fadeStill();
          });
          setBadge(null, null);
        }
      },
    });
    await state.player.start();
  };

  /**
   * Keep the picture when the video goes.
   *
   * A stream stops whenever its tile leaves the screen — a page change, the
   * screensaver, the slot going to another tile. Stopping used to hide the
   * <video> over a poster that was faded out (or minutes old), so a tile came
   * back as a black box until a fresh snapshot landed. The frame on screen at
   * the moment of stopping is the best poster there is: drawn into the still,
   * shown with no fade, and counted as a fresh still so coming back within
   * the refresh interval does not re-download one.
   */
  const captureFrame = () => {
    if (state.destroyed) return null;
    // WebRTC/MSE paint into the <video>; MJPEG streams through the <img>,
    // which the player clears on stop — so either way the frame has to be
    // read before stopping and written back after.
    const source = !video.hidden && video.videoWidth && !video.classList.contains('is-pending')
      ? video
      : state.player?.transport === Transport.MJPEG && still.naturalWidth ? still : null;
    if (!source) return null;
    try {
      const w = source.videoWidth || source.naturalWidth;
      const h = source.videoHeight || source.naturalHeight;
      const scale = Math.min(1, 960 / w);
      const canvas = document.createElement('canvas');
      canvas.width = Math.round(w * scale);
      canvas.height = Math.round(h * scale);
      canvas.getContext('2d').drawImage(source, 0, 0, canvas.width, canvas.height);
      return canvas.toDataURL('image/jpeg', 0.82);
    } catch {
      // No frame yet, or not readable here: the ordinary poster path runs.
      return null;
    }
  };

  const stopLive = () => {
    // A start still waiting for the player's code is called off (startLive).
    state.liveGen = (state.liveGen ?? 0) + 1;
    const frame = captureFrame();
    state.player?.stop();
    state.player = null;
    video.hidden = true;
    video.classList.remove('is-pending');
    if (frame) {
      still.src = frame;
      state.lastStillAt = Date.now();
      still.classList.add('is-instant');
      showStill();
      requestAnimationFrame(() => requestAnimationFrame(() => still.classList.remove('is-instant')));
    }
  };

  /**
   * Is this tile big enough to be worth a live stream?
   *
   * The Pi 5 has no hardware H.264 decoder — it kept HEVC and dropped H.264
   * — so a Frigate stream is decoded in software. Measured on the panel:
   * three live tiles take the whole dashboard from 60fps to 9, and *one*
   * costs as much as three, because the page cannot composite faster than
   * the decode. The same tiles showing stills run at 55fps.
   *
   * A postage-stamp tile does not need 30fps of a driveway. Expanded, it
   * does — and that is when motion actually matters.
   */
  const wantsLive = () => {
    const config = live().config ?? {};
    if (config.live === false) return false;
    /* Not while a sheet owns the screen.
     *
     * The board behind an open detail is `visibility: hidden`, which stops
     * it painting — and that is not the same as stopping a decode. A live
     * H.264 layer under a full-screen overlay is what made the lights sheet
     * flicker on the kitchen wall: measured with the sheet open, the DOM was
     * completely stable (no transitions, no mutations, opacity 1) and one
     * video was still playing behind it.
     *
     * The tile is expanded-first, though: an *expanded camera* is itself the
     * thing on screen, and it must keep its stream.
     */
    if (!state.expanded && isDetailOpen()) return false;
    if (state.expanded) return true;
    const threshold = Number(config.live_min_width ?? 640);
    if (!Number.isFinite(threshold) || threshold <= 0) return true;
    return root.getBoundingClientRect().width >= threshold;
  };

  /**
   * Tell the panel's stream manager whether this tile wants a live slot.
   *
   * `setWantsLive` has existed since the manager was written, is documented for
   * exactly this case — "a tile expanded to full screen wants live" — and was
   * never called by anything but a test mock. So the mechanism that lets a
   * tapped camera take the one slot a Pi 3 has was fully built and entirely
   * inert: expanding a tile on the desk gave you a full-screen *snapshot*.
   *
   * The click handler used to only re-evaluate `if (state.streamState === LIVE)`,
   * which is backwards — a tile that already had the slot would keep it, and a
   * tile that did not could never ask.
   */
  const claimSlot = () => {
    if (!state.streamId) return;
    live().streams.setWantsLive?.(state.streamId, wantsLive());
  };

  const applyStreamState = (next) => {
    // A mode landed, so the watchdog stands down — that is the entire thing
    // it was watching for. IDLE counts: a tile the manager has told to run
    // nothing is not the half-initialised tile, it is a resting one.
    disarmHeal();
    state.streamState = next;
    root.dataset.streamState = next;

    if (state.destroyed) return;
    if (next === StreamState.LIVE && wantsLive()) {
      // The wait rung belongs to the state that actually expects frames, not
      // to the bootstrap: a tile that mounted asleep cleared it on IDLE (see
      // below), and this is where it is owed again.
      if (!still.getAttribute('src')) beginWaiting();
      showStill(); // keep the last still visible until video paints
      startLive();
    } else if (next === StreamState.SNAPSHOT || next === StreamState.LIVE) {
      // A LIVE grant on a tile too small to justify one still shows stills:
      // the manager decides *whether* a slot is available, this decides
      // whether the tile should spend it.
      stopLive();
      setBadge(null);
      if (!still.getAttribute('src')) beginWaiting();
      startSnapshots();
    } else {
      // Idle: release everything. This is the requirement that a tile
      // scrolled off-screen stops its stream.
      stopLive();
      stopSnapshots();
      setBadge(null);
      // Including the promise of a frame. Nothing is running, so
      // "Connecting…" is a lie — and NO_PICTURE_MS later the wait timer
      // behind it would stamp "No picture" on a tile whose only fault was
      // being registered while the screensaver was up, which is precisely
      // the badge measured on the kitchen wall.
      clearWaiting();
      // A tile on a page built ahead of time (renderer `prebuild`, hidden
      // until visited) gets exactly one picture, so the first visit shows
      // cameras rather than black boxes waiting on a first snapshot. Only
      // there: a resting panel's tiles fetch nothing (NFR-3 rule 3). One
      // fetch, no timer.
      if (!still.getAttribute('src') && !state.idlePosterAsked && root.closest?.('[hidden]')) {
        state.idlePosterAsked = true;
        refreshStill();
      }
    }
  };

  const armHeal = () => {
    if (state.healTimer) clearTimeout(state.healTimer);
    state.healTimer = setTimeout(healStreamState, STREAM_HEAL_MS);
  };
  const disarmHeal = () => {
    if (state.healTimer) clearTimeout(state.healTimer);
    state.healTimer = null;
  };

  /**
   * The tile was handed to the stream manager and never heard back.
   *
   * MEASURED on the kitchen wall (see STREAM_HEAL_MS): `data-stream-id`
   * present, `data-stream-state` absent, no snapshot request in forty
   * seconds, and a reload — the only cure in the product — put the tile
   * straight into `idle`, which is what the manager had thought all along.
   * So the heal is a reconciliation, not a guess: ask the manager what it
   * holds for this tile and apply that. Applying the manager's own answer
   * cannot thrash, and it puts the tile back in step so the next real
   * transition (a wake, a scroll, a slot changing hands) reaches it.
   *
   * If the manager holds nothing for this id, the registration itself is what
   * failed — a manager that threw mid-call leaves the tile registered with
   * nobody — and the only recovery is to register again.
   */
  const healStreamState = () => {
    state.healTimer = null;
    if (state.destroyed || !state.camera) return;
    // Told while the timer was pending. Nothing to heal, and nothing re-armed:
    // the manager is driving this tile now.
    if (state.streamState !== null) return;

    const held = state.streamId
      ? live().streams?.stateOf?.(state.streamId) ?? null
      : null;
    if (held) {
      applyStreamState(held);
      return;
    }
    // No record *and* no registration handle: the register call threw, so the
    // manager has never heard of this tile. Anything else — a manager with no
    // introspection to offer — is not evidence of a fault, and re-registering
    // on a hunch would mint consumers on a timer.
    if (!state.unregister) registerStream();
  };

  /**
   * Hand this tile to the panel's stream manager, and watch that it lands.
   *
   * Factored out of the bootstrap so the heal can repeat it without repeating
   * the resolve, the wait rung or the event poller — re-running the whole
   * bootstrap would re-ask Frigate for a camera that is already in hand and
   * restart a poller that is already running.
   */
  const registerStream = () => {
    // One consumer per element, always. A second registration against the
    // same tile would strand the first: the manager's IntersectionObserver
    // keys by `dataset.streamId`, so the orphan freezes at whatever
    // visibility it last had and holds a live slot on a panel that may only
    // have one.
    state.unregister?.();
    state.unregister = null;
    state.streamId =
      `${ctx.widgetId ?? state.cameraName}-${Math.random().toString(36).slice(2, 8)}`;
    // Armed *before* the call, because a healthy manager answers inside
    // `register` — `applyStreamState` disarms it, so a tile that is being
    // driven never carries a heal timer at all.
    armHeal();
    try {
      state.unregister = live().streams.register(
        state.streamId,
        root,
        applyStreamState,
      );
    } catch (error) {
      // A manager that threw mid-registration leaves a tile that is on screen,
      // waiting, and attached to nothing. The rest of the bootstrap still has
      // value (the event strip is its own surface), so this is logged rather
      // than thrown, and the heal above is what tries again.
      console.error('homeframe: camera tile could not register with the stream manager', error);
    }
    // Every consumer registers wanting a slot, which on a page of six tiles and
    // a one-slot budget means the last one registered holds it — and then shows
    // stills anyway, being far too small to justify a stream. So the tile tells
    // the manager what it actually wants, immediately.
    //
    // Without this the only slot on the desk was permanently held by whichever
    // camera happened to mount last, and no tap could take it.
    claimSlot();
  };

  Object.assign(t, { stopLive, claimSlot, disarmHeal, registerStream });
}
