/**
 * The window's sheets, opening and closing (pages/window.js): what a tile does
 * when pressed, one thing's sheet in the window's frame, the cameras, the music
 * and Watch pages, and the heavy pages kept between opens, built ahead in idle
 * time, their sheets parked in the window while closed (window-keep.js,
 * window-park.js).
 *
 * Everything here goes on the glass through the window's navigation stack
 * (window-nav.js): a tile's one thing is a sheet, a task with depth (the house
 * menu, a room, Find music) is a page, and whatever is opened from something
 * open is pushed over it, so Back is the level under, kept as it was left.
 */

import { setText } from '../core/dom.js';
import { t } from '../core/i18n.js';
import { scopedBoard } from '../core/playing.js';
import { isResting } from '../core/rest.js';
import { heldStill } from '../core/snapshot.js';
import cameraWidget from '../widgets/camera.js';
import mediaCenterWidget, { mediaCenterPart } from '../widgets/media-center-lazy.js';
import musicWidget, { musicPart } from './music-lazy.js';
import { idsOf, isTvTile, snapshotFor } from './window-common.js';
import { mediaSheet, roomName } from './window-media.js';
import { createKeep, currentTier, keepCap, parking, prebuilds } from './window-keep.js';
import { createParking, detachOverlay } from './window-park.js';
import { section as partSection, sheetFrame } from './window-parts.js';
import { cameraSheet, locksSheet, sheetFor } from './window-sheets.js';
import { createWindowNav } from './window-nav.js';
import { needsHouse } from '../core/health.js';
import { sheetGate, sheetNotice } from './window-away.js';

/** The next frame, or a timer where there are none. */
const nextFrame = (fn) => {
  const raf = globalThis.requestAnimationFrame;
  if (typeof raf === 'function') raf(() => fn());
  else setTimeout(fn, 16);
};

/** The sheet part of a window face: `w` is the face's shared state (pages/window.js). */
export function installOpen(w) {
  const { config, root } = w;

  /* Motionless where motion costs or is not wanted: at rest, on the low tier
   * (its sheets open at once, window.css), with reduced motion asked for. */
  const still = () => isResting()
    || globalThis.document?.documentElement?.dataset?.tier === 'low'
    || Boolean(globalThis.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches);

  const nav = createWindowNav({
    host: root,
    still,
    // What the rest of the face calls "the open sheet": the top of the stack.
    onChange: (top) => {
      w.sheet = top;
      // A note on the glass moves out of the way of what opened (window-attention.js).
      w.placeNote?.();
      // The keyboard follows what opened, when a key opened it (window-focus.js).
      w.focusLayer?.(top);
    },
  });

  /** Everything the person opened, off the glass (the card is the attention part's). */
  function closeSheet({ instant = false } = {}) {
    clearInterval(w.snapshotTimer);
    w.snapshotTimer = null;
    nav.closeAll({ instant: instant || isResting() });
  }

  /** A frame (window-parts.js sheetFrame) whose Back is the stack's. */
  function frame(options) {
    return sheetFrame({ ...options, onClose: () => closeSheet(), onBack: () => nav.back({ fromButton: true }) });
  }

  /** Put a frame on the glass. `page`: a task with depth even from the board. */
  function present(overlay, { paint = null, destroy = null, route = null, page = false, house = false } = {}) {
    /* `house`: everything in the sheet is Home Assistant's. While it is away
     * the sheet says so at its top and holds its controls (window-away.js),
     * whether it went away before the sheet opened or under it. */
    const held = { paint, destroy };
    if (house) {
      const gate = sheetGate(overlay, (text) => w.showNote?.(text, 'info'));
      const repaint = () => gate.paint();
      held.paint = (states) => {
        paint?.(states);
        gate.paint();
      };
      held.destroy = () => {
        w.awayPainters?.delete(repaint);
        destroy?.();
      };
      w.awayPainters?.add(repaint);
    }
    const entry = { overlay, root: overlay, paint: held.paint, destroy: held.destroy, route };
    // Painted before it is put on the glass: a level painted after (the frame
    // was already styled by then) slid its fill up from the slider's minimum
    // on every open, a light's brightness or a speaker's volume sweeping in
    // under the push (crawl FRAME blank, 2026-11-28). Off the document the
    // values are simply there in the first frame.
    held.paint?.(w.live.states);
    nav.open(entry, { page });
    return entry;
  }

  function activate(tile) {
    if (tile.kind === 'cover' && w.tileIds(tile).length && w.tileIds(tile).every(w.isDoorCover)) {
      openBuilt(locksSheet(w.live, w.tileIds(tile), lockouts()), { house: true });
      return;
    }
    if (tile.kind === 'light' || tile.kind === 'cover') {
      w.openSheet();
      return;
    }
    if (tile.kind === 'camera' && tile.camera) {
      openCamera(tile.camera);
      return;
    }
    if (tile.kind === 'page') {
      if (tile.page) w.live.navigate?.(tile.page);
      return;
    }
    if (tile.kind === 'pets') {
      void w.feedPets?.();
      return;
    }
    if (tile.kind === 'scene' && tile.entity) {
      w.live.callService?.('scene', 'turn_on', { target: { entity_id: tile.entity } });
      return;
    }
    if (tile.kind === 'media' && tile.entity && !isTvTile(tile)) {
      openMedia(tile.entity);
      return;
    }
    const id = tile.entity ?? tile.entities?.[0];
    // A climate tile's room sensor rides along, so its sheet says what it is here too.
    const reading = tile.kind === 'climate' ? (tile.entities ?? []).filter((e) => e !== id) : [];
    if (id) openEntity(id, { room: tile.tv_room ?? null, reading });
  }

  /** One thing's sheet, in the window (window-sheets.js): never the classic detail.
   *  `back` says it was opened from something open (a room, the menu): pushed as
   *  a page over it, and Back is that level, kept, not rebuilt. */
  function openBuilt(built, { back = null, route = null, page = false, house = false } = {}) {
    const { overlay } = frame({
      // Split sheets bring their own titled columns (the TV: its state, its
      // remote); a title section of their own was an empty third column.
      children: built.split ? built.sections : [partSection({ title: built.title, icon: built.icon, children: built.sections })],
      split: Boolean(built.split),
      // `kind`: a sheet the stylesheet lays out by what it shows (a camera's: `is-camera`, #245).
      extraClass: [built.wide ? 'is-wide' : 'is-entity', built.kind ? `is-${built.kind}` : null],
      // Split columns are titled by part (the TV's state, its remote): the sheet by its own.
      label: built.label ?? (built.split ? built.title : null),
    });
    const titleText = overlay.querySelector('.hd-win__section-title span');
    built.setTitle = (text) => setText(titleText, text);
    built.start?.();
    return present(overlay, {
      paint: (states) => built.paint(states),
      destroy: built.destroy,
      route: route ?? built.route ?? null,
      page: page || Boolean(back) || Boolean(built.page),
      house: house || Boolean(built.house),
    });
  }

  function openEntity(id, { back = null, room = null, reading = [] } = {}) {
    openBuilt(sheetFor(w.live, id, { room, reading }), { back, route: `entity:${id}`, house: needsHouse([id]) });
  }

  // A garage opener's remote lockout: a switch of the door's, not a door to unlock.
  const lockouts = () => idsOf(config.locks?.lockouts) ?? [];

  function openLocks() {
    const locks = idsOf(config.locks) ?? Object.keys(w.live.states ?? {}).filter((x) => x.startsWith('lock.'));
    if (locks.length) openBuilt(locksSheet(w.live, locks, lockouts(), { readOnly: config.locks?.read_only === true, ask: config.locks?.ask }), { route: 'locks', house: true });
  }

  /** One camera's live picture (widgets/camera.js), for a sheet or the attention card. */
  function liveLayer(name, poster = '') {
    // `poster`: the picture the sheet is already drawing behind the layer, which
    // the tile takes as its own rather than asking the server for another.
    const ctx = { ...w.live, config: { camera: name, live: true, show_events: false, expand_on_tap: false, live_min_width: 0, warm: true, ...(poster ? { poster } : {}) } };
    const node = cameraWidget.render(ctx);
    node.dataset.camera = name;
    node._update = (states) => cameraWidget.update?.(node, { ...ctx, states });
    return node;
  }

  function openCamera(camera, back = null) {
    const cameras = config.cameras ?? (config.tiles ?? []).filter((t) => t.kind === 'camera')
      .map((t) => ({ camera: t.camera, label: t.label }));
    // The poster: the still this panel already shows for it (decoded, painted in the
    // sheet's first frame), else its snapshot URL (core/snapshot.js holdStill).
    const poster = (name) => {
      const url = snapshotFor(w.live.frigate, name, w.snapTick);
      return heldStill(url) ?? url;
    };
    // The live layer after the sheet's first frame: it rises on the poster (issue 114).
    openBuilt(cameraSheet(w.live, camera, cameras, liveLayer, poster, { liveAfterFrame: true, talk: true }),
      { back, route: `camera:${camera}` });
  }

  function openMedia(here, back = null) {
    const list = w.speakers().includes(here) ? w.speakers() : [here, ...w.speakers()];
    // Find music is pushed over this sheet: Back comes here, as it was left.
    const music = mediaSheet(w.live, here, list, { onFind: (room) => openFindMusic(room) });
    const { overlay } = frame({ children: [music.root], extraClass: 'is-media',
      label: t('window.sheet.media', { room: roomName(w.live.states?.[here], here) }) });
    present(overlay, { paint: music.paint, destroy: music.destroy, route: `media:${here}`, page: Boolean(back), house: needsHouse([here]) });
  }

  /* --- kept pages and their sheets (window-keep.js, window-park.js) -------
   * The menu's heavy pages are built once and kept between opens. Built fresh
   * each open, Meals rose empty, said "Loading the meal plan…" at +245 ms and
   * painted at +310 ms on the kitchen Pi 5, every time (2026-11-02). Each keeps
   * its own sheet too, parked in the window while closed where the panel can
   * afford it: opening one inserts nothing, so its rise has no style, layout
   * or first raster to wait for. Live streams and timers are not kept: cameras
   * and the tile sheets still go when they close. */
  const keep = createKeep();
  const parked = createParking({ root, keep, activity: () => w.live.activity });
  // A page built on its first open waits, primed, until its sheet has been
  // still this long, and no longer than PRIME_FIRST_MS after the tap (openUnbuilt).
  const QUIET_MS = 120;
  const PRIME_FIRST_MS = 600;
  // How long a sheet takes to rise (hd-win-rise, .22 s): what would change a
  // sheet under its rise waits this long.
  const RISE_MS = 240;

  /** A built page as the keep holds it: its face's refresh and home, if any. */
  function adopt(made, { key, className, pinned = false }) {
    made.node.classList.add(className);
    const face = made.node._face;
    return {
      ...made,
      key,
      back: made.back ?? (face?.back ? () => face.back() : null),
      target: made.target ?? (face?.target ? (id) => face.target(id) : null),
      pinned: Boolean(made.pinned ?? pinned),
      refresh: made.refresh ?? (face?.refresh ? () => face.refresh() : null),
      home: made.home ?? (face?.home ? () => face.home() : null),
    };
  }

  /** A kept page's own frame: a page (the wide frame), its Back the stack's. */
  function keptFrame({ title, icon, extraClass = 'is-wide' }, content) {
    const { overlay, body } = frame({
      children: [partSection({ title, icon, children: [content] })],
      extraClass,
    });
    // Always a page: set once, so opening it from its parking is only the classes that move it.
    overlay.classList.add('is-page');
    return { overlay, body };
  }

  function frameFor(spec, page) {
    if (!page.frame) {
      page.frame = keptFrame(spec, page.node);
      // A page that mostly works without Home Assistant says what will not
      // while it is away, and holds nothing (window-away.js sheetNotice).
      if (spec.notice) {
        const notice = sheetNotice(page.frame.overlay, spec.notice);
        notice.paint();
        w.awayPainters?.add(() => notice.paint());
      }
    }
    parked.observe(page);
    return page.frame;
  }

  /** A kept page's sheet: `spec` is `{ key, className, title, icon, build }`
   *  (window-menu.js hosted, musicPage, watchPage), `build()` returning
   *  `{ node, paint, destroy }`. Always a page. A spec with a `part` (core/lazy.js)
   *  builds from code loaded on demand: fetched ahead in idle time, so this
   *  only waits for it when the open came first, and then opens once it is in,
   *  unless the glass went elsewhere meanwhile. */
  function openKept(spec, { then = null } = {}) {
    if (spec.part && !spec.part.loaded && !keep.has(spec.key)) {
      const at = nav.path();
      spec.part.load().then(() => {
        if (nav.path() === at) openKept(spec, { then });
      }, (error) => console.error(`homeframe: "${spec.key}" could not be loaded`, error));
      return;
    }
    const page = keep.take(spec.key);
    if (!page) {
      openUnbuilt(spec, then);
      return;
    }
    then?.(page);
    frameFor(spec, page);
    const sheet = { overlay: page.frame.overlay, root: page.frame.overlay, route: spec.key, inner: () => page.back?.() ?? false };
    sheet.kept = { show: () => parked.show(page), putAway: () => putAway(sheet, page) };
    page.sheet = sheet;
    holdUntilRisen(sheet, page);
    nav.open(sheet, { page: true });
    sheet.riseAfter(sheet.risen);
  }

  /** What would change a kept sheet under its rise waits until it has risen:
   *  the state batches (a hidden page is painted lazily, here), and its data,
   *  read again with the old content standing (stale-while-revalidate). */
  function holdUntilRisen(sheet, page) {
    let latest = w.live.states;
    let risen = false;
    sheet.paint = (states) => {
      latest = states;
      if (risen) page.paint?.(states);
    };
    const rise = () => {
      if (risen) return;
      risen = true;
      clearTimeout(sheet.rise);
      if (page.sheet !== sheet || !nav.entries().includes(sheet)) return;
      page.paint?.(latest);
      Promise.resolve().then(() => page.refresh?.()).catch(() => {});
      // Whether it scrolls further is asked again (window-parts.js markScroll).
      page.frame.body.dispatchEvent(new Event('scroll'));
    };
    // Once its slide has landed (its layer's show, core/layer.js), a frame
    // after: at a fixed 240 ms the paint and the refresh landed inside the
    // 280 ms slide, and Find music's repaint (54 covers) was a 38-45 ms GPU
    // raster in its last third, a 50-67 ms frame on both walls (2026-11-28).
    // The timer is only the net for a show that never says.
    sheet.rise = setTimeout(rise, RISE_MS + 400);
    sheet.riseAfter = (shown) => Promise.resolve(shown).then(() => nextFrame(rise), rise);
  }

  /** A page not built yet (a panel's first open before idle time built it,
   *  or one the keep let go) is built BEFORE it is shown, then opened as
   *  every kept page is. It used to slide in as an empty placeholder of its
   *  size and be swapped for the page 240 ms later, under the eye (crawl
   *  GLITCH PLACEHOLDER-DRAWN): built inside the rise instead, it had held
   *  the rise's first frame 130 ms on the Pi 5 walls (uicrawl, kitchen,
   *  2026-10-29). So the build comes first, while the press shows the tap
   *  was heard: where sheets park, the page is parked primed (drawn at
   *  .001, window-park.js) for two frames, laid out and rastered unseen,
   *  and then slides in from its parking like any kept page; where they do
   *  not, it opens as soon as it is built. Asked for again meanwhile, or the
   *  glass gone somewhere else, it is not opened twice or over that. A
   *  `light` page (the house menu) and a still panel (the low tier, reduced
   *  motion) open in the same task. */
  function openUnbuilt(spec, then = null) {
    const page = keep.put(spec.key, adopt(spec.build(), spec));
    page.paint?.(w.live.states);
    if (still() || spec.light || !parked.parks()) {
      openKept(spec, { then });
      return;
    }
    const at = nav.path();
    frameFor(spec, page);
    parked.park(page);
    const { overlay } = page.frame;
    overlay.classList.add('is-priming');
    let done = false;
    const go = () => {
      if (done) return;
      done = true;
      clearTimeout(net);
      // Opened by a second tap meanwhile, or the glass went elsewhere: it stays parked.
      if (page.shown || nav.path() !== at || keep.peek(spec.key) !== page) {
        if (!page.shown && !page.pinned && parking() !== 'drawn') overlay.classList.remove('is-priming');
        return;
      }
      openKept(spec, { then });
    };
    // Settled first, then two frames (laid out and rastered unseen), then the
    // slide. A page built a moment ago starts its own reads, and their answers
    // painting inside the slide held a frame 123-136 ms in every first-ever
    // open of Find music on the bedroom Pi 5 (3 of 3, 2026-11-28; built after
    // the rise as before, the same frame came after the swap instead). So it
    // waits, parked, until its sheet has not changed for QUIET_MS, at most
    // PRIME_FIRST_MS after the tap.
    const net = setTimeout(go, PRIME_FIRST_MS + 200);
    whenQuiet(page.frame.body, () => nextFrame(() => nextFrame(go)));
  }

  /** `fn` once `node`'s subtree has not changed for QUIET_MS, at the latest
   *  PRIME_FIRST_MS from now; at once where nothing can watch it (tests). */
  function whenQuiet(node, fn) {
    const MO = globalThis.MutationObserver;
    if (typeof MO !== 'function') {
      fn();
      return;
    }
    let done = false;
    let quiet = null;
    const finish = () => {
      if (done) return;
      done = true;
      clearTimeout(quiet);
      clearTimeout(cap);
      observer.disconnect();
      fn();
    };
    const observer = new MO(() => {
      clearTimeout(quiet);
      quiet = setTimeout(finish, QUIET_MS);
    });
    observer.observe(node, { subtree: true, childList: true, attributes: true, characterData: true });
    const cap = setTimeout(finish, PRIME_FIRST_MS);
    quiet = setTimeout(finish, QUIET_MS);
  }

  /** A kept sheet that has closed: parked (or detached), its page kept. */
  function putAway(sheet, page) {
    clearTimeout(sheet.rise);
    // Opened again while it faded: it is that sheet's now.
    if (page.sheet !== sheet) return;
    // Let go while it was open (the board's teardown): it only leaves the glass.
    if (keep.peek(page.key) !== page) {
      detachOverlay(page.frame.overlay);
      return;
    }
    // Shown as it was left; the sheet's own rise is its arrival, not a second fade.
    page.node.classList.remove('hd-win__arrive');
    parked.park(page);
    keep.trim();
  }

  /** Build one page ahead, detached, and keep it: its data is fetched now, so
   *  the first open is as instant as every later one. Where sheets park, its
   *  sheet is laid out and parked now too (window-park.js). */
  function warm(spec) {
    if (keep.has(spec.key)) return keep.take(spec.key);
    const page = keep.put(spec.key, adopt(spec.build(), spec));
    page.paint?.(w.live.states);
    if (parked.parks()) {
      frameFor(spec, page);
      parked.park(page);
    }
    return page;
  }

  /* Building ahead, in idle time (core/activity.js): one page per idle slice,
   * never under a finger or while a sheet is open (the gate counts an open
   * sheet as use), the same rule the renderer builds unvisited pages by
   * (runtime/boot-navigation.js). Not on the low tier: the desk builds a page
   * when it is first opened and keeps it from then on. */
  const PREBUILD_QUIET_MS = 4000;
  // Not before the board itself has settled: an idle clock reads idle the
  // moment a panel boots, and the face's own first fetches (the forecast, the
  // calendar, the brief) and first paint come before pages nobody opened yet.
  const PREBUILD_SETTLE_MS = 5000;
  let settled = false;
  const settle = setTimeout(() => {
    settled = true;
    warmNext();
  }, PREBUILD_SETTLE_MS);
  // What the menu offers, each `() => spec | null` (openKept; window-menu.js adds its own).
  const warmers = [];
  let stopWarm = null;
  let warmDone = false;
  const nextWarm = () => {
    for (const spec of warmers) {
      const page = spec();
      if (page && !keep.has(page.key)) return page;
    }
    return null;
  };
  /* In somebody's hand: the phone face, or any person's browser (no screen
   * token) with a finger for a pointer, which is a phone showing a wall's
   * board too (the demo house's phone account, WK-5). */
  const inHand = () => Boolean(w.phone)
    || (!w.live?.panelId && globalThis.matchMedia?.('(pointer: coarse)')?.matches === true);
  function warmNext() {
    if (!settled || warmDone || stopWarm) return;
    const activity = w.live.activity;
    // The admin's preview and the tests have no activity clock: nothing is built ahead.
    if (!activity?.whenIdle) return;
    if (!prebuilds(currentTier(), globalThis.navigator?.connection, { handheld: inHand() })
        || keep.size >= keepCap(currentTier()) || !nextWarm()) {
      warmDone = true;
      return;
    }
    stopWarm = activity.whenIdle('window-prebuild', () => {
      stopWarm = null;
      const page = nextWarm();
      if (!page) return;
      // Its code not in yet (core/lazy.js): built ahead once it is.
      if (page.part && !page.part.loaded) {
        page.part.load().then(() => warmNext(), () => {
          warmDone = true;
        });
        return;
      }
      try {
        warm(page);
      } catch (error) {
        console.error(`homeframe: building "${page.key}" ahead failed`, error);
        warmDone = true;
        return;
      }
      warmNext();
    }, { quietMs: PREBUILD_QUIET_MS });
  }

  function releaseKept() {
    warmDone = true;
    clearTimeout(settle);
    if (typeof stopWarm === 'function') stopWarm();
    stopWarm = null;
    parked.release();
    keep.clear();
  }

  /** The library and search (pages/music.js), playing to this room first. One
   *  kept page per room: its board is scoped to that room's speaker. */
  function musicPage(here) {
    // Pinned: kept and parked outside the caps (window-keep.js, window-park.js).
    // Loaded on demand (pages/music-lazy.js): `part` makes an open wait for the chunk (openKept).
    return { key: 'music', className: 'hd-win__findmusic', title: 'Find music', icon: 'search', pinned: true, part: musicPart, build: () => {
      const others = w.speakers().filter((id) => id !== here);
      const musicCtx = { ...w.live, dashboard: scopedBoard([here, ...others]), pageId: null, widgetId: null };
      const node = musicWidget.render(musicCtx);
      return { node, paint: (states) => musicWidget.update(node, { ...musicCtx, states }), destroy: () => node._destroy?.() };
    } };
  }

  /** Find music: ONE kept page, scoped to this room's speaker first, for
   *  every way in (the menu, a speaker's sheet, Watch). Another room's
   *  speaker opens it with that room picked (music face `target`): built per
   *  room it rose empty and filled ~750 ms later (uiqa crawl, 2026-11-27). */
  function openFindMusic(here = null) {
    const home = w.roomSpeaker?.() ?? w.speakers()[0] ?? here;
    const want = here ?? home;
    // From this room (the menu, Watch), a selection somebody made stands,
    // unless another room was picked for them last time.
    openKept(musicPage(home), { then: (page) => {
      if (want === home && !page.targeted) return;
      page.target?.(want);
      page.targeted = want !== home;
    } });
  }

  /** Something to watch (widgets/media-center.js): Plex search and New on Plex,
   *  play on a TV, and an Overseerr request for what is not on Plex yet. */
  function watchPage() {
    // Searching Plex and asking for a title are Homeframe's own; only playing on a TV goes through Home Assistant.
    // Loaded on demand (widgets/media-center-lazy.js), as Find music is.
    return { key: 'watch', className: 'hd-win__findmusic', title: 'Watch something', icon: 'mediaPlayer', notice: () => t('house.away.play'), part: mediaCenterPart, build: () => {
      // Its Find music is the window's own page, pushed over Watch: one music
      // screen for one task, not a second full-screen one (uiqa crawl 2026-11-27).
      const watchCtx = { ...w.live, config: { name: 'Watch something' }, pageId: null, widgetId: null, openFindMusic: () => openFindMusic() };
      const node = mediaCenterWidget.render(watchCtx);
      return { node, paint: (states) => mediaCenterWidget.update?.(node, { ...watchCtx, states }), destroy: () => node._destroy?.() };
    } };
  }

  function openWatch() {
    openKept(watchPage());
  }

  warmers.push(
    () => (w.speakers().length ? musicPage(w.roomSpeaker?.() ?? w.speakers()[0]) : null),
    () => watchPage(),
  );

  Object.assign(w, { nav, frame, present, closeSheet, activate, openBuilt, openEntity, lockouts, openLocks, liveLayer, openCamera, openMedia, keep, openKept, warm, warmers, warmNext, releaseKept, primeLater: parked.primeLater, openFindMusic, openWatch });
}
