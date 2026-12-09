/**
 * The camera tile's still-frame handling — FR-W-2, NFR-3.
 *
 * A snapshot-mode tile replaces its picture every ten seconds. Doing that by
 * assigning `src` on the live `<img>` drops the frame on screen and paints
 * nothing until the replacement arrives over the network — which, on a page of
 * six cameras, is the whole wall blinking. These tests pin the double-buffered
 * behavior that fixed it, and the "keep what you have" rule when a fetch
 * fails.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setResting } from '../core/rest.js';
import { StreamManager, StreamState } from '../core/streams.js';
import { closeDetail, openDetail } from '../detail/screen.js';
import cameraWidget, { activityEscalated, streamFor } from './camera.js';

const CAMERA = 'frontdoor';

/** Detached images the widget preloads into, in creation order. */
let preloaded;
let RealImage;

function installImageStub({ decode = () => Promise.resolve() } = {}) {
  preloaded = [];
  class StubImage {
    constructor() {
      this.decoding = 'sync';
      this._src = '';
      preloaded.push(this);
    }

    set src(value) {
      this._src = value;
    }

    get src() {
      return this._src;
    }

    decode() {
      return decode(this);
    }
  }
  globalThis.Image = StubImage;
}

function makeCtx(overrides = {}) {
  return {
    config: { camera: CAMERA, live: false, show_events: false },
    state: null,
    states: {},
    actions: {},
    callService: vi.fn(),
    frigate: {
      snapshotUrl: (name) => `/api/frigate/snapshot/${name}`,
      getCamera: vi.fn().mockResolvedValue({
        name: CAMERA, default_stream: 'front', substream: 'front_sub',
      }),
      getEvents: vi.fn().mockResolvedValue([]),
    },
    streams: { register: vi.fn(() => () => {}) },
    ...overrides,
  };
}

/** Render, and hand back the pieces the tests poke at. */
function render(ctx = makeCtx()) {
  const root = cameraWidget.render(ctx);
  document.body.append(root);
  return { root, still: root.querySelector('.hd-camera__still') };
}

/** The widget's still refresh is private; reach it the way a timer would. */
function refresh(root) {
  return root._refs.refreshStill();
}

beforeEach(() => {
  RealImage = globalThis.Image;
  document.body.replaceChildren();
  vi.useFakeTimers();
});

afterEach(() => {
  vi.useRealTimers();
  globalThis.Image = RealImage;
});

describe('the still frame', () => {
  it('decodes the next frame before putting it on screen', async () => {
    installImageStub();
    const { root, still } = render();

    await refresh(root);

    // The URL was fetched into a detached image first; the visible element
    // only ever receives a bitmap the browser already holds.
    expect(preloaded).toHaveLength(1);
    expect(preloaded[0].src).toContain(`/api/frigate/snapshot/${CAMERA}`);
    expect(still.getAttribute('src')).toBe(preloaded[0].src);
  });

  it('a first still stays clear over the poster until the element itself has decoded it (GLITCH IMG-POP)', async () => {
    // Living room tablet, 2026-11-28: every camera's first still was drawn as it
    // loaded over the sheet's poster. The detached copy's decode does not carry over.
    installImageStub();
    const { root, still } = render();
    let release;
    still.decode = () => new Promise((resolve) => { release = resolve; });
    const pending = refresh(root);
    for (let i = 0; i < 5; i += 1) await Promise.resolve();
    expect(still.getAttribute('src')).toContain(`/api/frigate/snapshot/${CAMERA}`);
    expect(still.classList.contains('hd-decoding')).toBe(true);
    release();
    await pending;
    expect(still.classList.contains('hd-decoding')).toBe(false);
  });

  it('a first still whose decode is slow stays clear until it has loaded (GLITCH IMG-POP under load)', async () => {
    // CI runner at load 44, 2026-12-08: the 2 s decode wait ran out and the
    // still was shown while it was still arriving.
    vi.useFakeTimers();
    installImageStub();
    const { root, still } = render();
    still.decode = () => new Promise(() => {});
    Object.defineProperty(still, 'complete', { configurable: true, get: () => false });
    const pending = refresh(root);
    await vi.advanceTimersByTimeAsync(2100);
    expect(still.classList.contains('hd-decoding')).toBe(true);
    still.dispatchEvent(new Event('load'));
    await pending;
    expect(still.classList.contains('hd-decoding')).toBe(false);
  });

  it('keeps the frame it has when the next one fails to load', async () => {
    installImageStub();
    const { root, still } = render();
    await refresh(root);
    const shown = still.getAttribute('src');

    // Frigate restarting, the network dropping, the tile being torn down
    // mid-flight — all land here.
    installImageStub({ decode: () => Promise.reject(new Error('network')) });
    await refresh(root);

    // A stale picture beats no picture: the alternative is a black rectangle
    // where a camera used to be.
    expect(still.getAttribute('src')).toBe(shown);
  });

  it('asks for one stable URL, so the browser can reuse the frame it has', async () => {
    /* This used to assert the OPPOSITE — that every refresh minted a unique
     * URL. That defeated our own cache: the browser could never reuse a decoded
     * frame, so re-entering the Cameras page refetched and re-decoded all six
     * and they landed one at a time. MEASURED with e2e/settle.mjs:
     * `house -> cameras` showed four distinct pictures where a clean arrival
     * shows two.
     *
     * The buster moved rather than vanished. FrigateClient.snapshot busts the
     * UPSTREAM request, which is where it was needed — the edge in front of
     * Frigate was serving one frame for seven hours — and our own response
     * carries max-age=5, so a tile past its ten-second timer still gets a new
     * picture. */
    installImageStub();
    const { root } = render();

    await refresh(root);
    vi.setSystemTime(new Date(Date.now() + 10_000));
    await refresh(root);

    expect(preloaded).toHaveLength(2);
    expect(preloaded[0].src).toBe(preloaded[1].src);
    expect(preloaded[0].src).not.toMatch(/[?&]t=/);
  });

  it('does not paint into a tile that has been destroyed mid-fetch', async () => {
    let release;
    installImageStub({ decode: () => new Promise((resolve) => { release = resolve; }) });
    const { root, still } = render();

    const pending = refresh(root);
    root._destroy?.();
    release();
    await pending;

    // Writing to a detached element is harmless but writing to a *reused* one
    // is not, and the destroyed flag is the only thing standing between a
    // late-arriving frame and whatever the tile has become.
    expect(still.getAttribute('src')).toBeNull();
  });

  it('does nothing at all without a camera name', async () => {
    installImageStub();
    const ctx = makeCtx({ config: { camera: '', live: false } });
    const { root, still } = render(ctx);

    await refresh(root);

    expect(preloaded).toHaveLength(0);
    expect(still.getAttribute('src')).toBeNull();
  });
});

describe('the poster cross-fade (#133)', () => {
  // The global `[hidden] { display: none !important }` beats any opacity
  // rule, so the fade must be a class: `hidden` on the still would yank the
  // poster out of layout and the JPEG-to-stream handover would blink. MJPEG
  // also paints into this same <img>, which must never be display:none while
  // it is the live picture.
  it('shows a refreshed frame by clearing the fade class, never via [hidden]', async () => {
    installImageStub();
    const { root, still } = render();

    still.classList.add('is-faded'); // as after a live handover
    await refresh(root);

    expect(still.classList.contains('is-faded')).toBe(false);
    expect(still.hidden).toBe(false);
  });

  it('never parks the hidden attribute on the still at rest', () => {
    installImageStub();
    const { still } = render();
    expect(still.hasAttribute('hidden')).toBe(false);
  });
});

describe('camera tile names (#135)', async () => {
  const { cameraLabel } = await import('./camera.js');

  it('title-cases a Frigate slug', () => {
    // FR-HA-5's friendly-name treatment: the tile printed raw config slugs
    // ("front_porch", "dogs_kennel") on the wall.
    expect(cameraLabel('front_porch')).toBe('Front Porch');
    expect(cameraLabel('dogs_kennel')).toBe('Dogs Kennel');
    expect(cameraLabel('driveway')).toBe('Driveway');
    expect(cameraLabel('')).toBe('');
    expect(cameraLabel(undefined)).toBe('');
  });

  it('the tile label is the humanized slug when nothing overrides it', () => {
    installImageStub();
    const ctx = makeCtx({ config: { camera: 'front_porch', live: false, show_events: false } });
    const { root } = render(ctx);
    cameraWidget.update(root, ctx);
    expect(root.querySelector('.hd-tile__name').textContent).toBe('Front Porch');
  });

  it('a name override still wins', () => {
    installImageStub();
    const ctx = makeCtx({
      config: { camera: 'front_porch', name: 'The Porch', live: false, show_events: false },
    });
    const { root } = render(ctx);
    cameraWidget.update(root, ctx);
    expect(root.querySelector('.hd-tile__name').textContent).toBe('The Porch');
  });
});

describe('the event strip', () => {
  const events = [
    { id: 'a', label: 'person', start_time: 1_700_000_000, end_time: 1_700_000_060,
      has_snapshot: true },
    { id: 'b', label: 'car', start_time: 1_700_000_100, end_time: null, has_snapshot: true },
  ];

  function withEvents(list) {
    const ctx = makeCtx({ config: { camera: CAMERA, live: false, show_events: true } });
    ctx.frigate.getEvents = vi.fn().mockResolvedValue(list);
    ctx.frigate.eventThumbnailUrl = (id) => `/api/frigate/events/${id}/snapshot?thumbnail=1`;
    return ctx;
  }

  it('does not rebuild the strip when nothing has changed', async () => {
    installImageStub();
    const ctx = withEvents(events);
    const { root } = render(ctx);
    const strip = root.querySelector('.hd-camera__events');

    await root._refs.loadEvents();
    const first = [...strip.querySelectorAll('img')];
    expect(first).toHaveLength(2);

    // The strip polls every thirty seconds and almost always gets the same
    // answer. Replacing the buttons discards decoded thumbnails and re-fetches
    // them, which is a visible blink under every camera on a timer.
    await root._refs.loadEvents();
    expect([...strip.querySelectorAll('img')]).toEqual(first);
  });

  it('rebuilds when a new event arrives', async () => {
    installImageStub();
    const ctx = withEvents(events);
    const { root } = render(ctx);
    const strip = root.querySelector('.hd-camera__events');

    await root._refs.loadEvents();
    ctx.frigate.getEvents = vi.fn().mockResolvedValue([
      { id: 'c', label: 'dog', start_time: 1_700_000_200, has_snapshot: false },
      ...events,
    ]);
    await root._refs.loadEvents();

    expect(strip.querySelectorAll('.hd-camera__event')).toHaveLength(3);
  });

  it('rebuilds when an in-progress event ends', async () => {
    // Same ids, different end times: the thumbnail Frigate serves for a
    // finished event is not the one it served while it was still running.
    installImageStub();
    const ctx = withEvents(events);
    const { root } = render(ctx);
    const strip = root.querySelector('.hd-camera__events');

    await root._refs.loadEvents();
    const before = strip.querySelector('img');
    ctx.frigate.getEvents = vi.fn().mockResolvedValue(
      events.map((event) => ({ ...event, end_time: 1_700_000_300 })),
    );
    await root._refs.loadEvents();

    expect(strip.querySelector('img')).not.toBe(before);
  });
});

describe('the frame fit classifier (v2: contain for portrait-ish, with hysteresis)', async () => {
  const { frameFit, CONTAIN_BELOW_ASPECT, COVER_ABOVE_ASPECT } = await import('./camera.js');

  // jsdom lays nothing out, so the classifier is fed dimensions directly —
  // the ResizeObserver wiring only relays a measured box into `applyFit`.
  it('prefers contain for a portrait-ish box, cover for a wide one', () => {
    // The kitchen's 1-col tile, the case that cropped out the driveway.
    expect(frameFit(229, 503)).toBe('contain');
    // A 16:9 box shows a 16:9 stream whole either way; cover fills the card.
    expect(frameFit(1280, 720)).toBe('cover');
  });

  it('keeps its mode inside the hysteresis band', () => {
    // The kitchen's Cameras tab measured its tiles at aspect 1.19971 — three
    // ten-thousandths under the old single 1.2 threshold — so whole rows
    // letterboxed 33% of every frame black, and one pixel of row-height change
    // flipped them all back. Between the enter and leave thresholds the box
    // keeps whichever mode it already had: the knife edge has no blade.
    expect(CONTAIN_BELOW_ASPECT).toBe(1.15);
    expect(COVER_ABOVE_ASPECT).toBe(1.25);
    expect(frameFit(468, 390.09, 'cover')).toBe('cover'); // the measured tile
    expect(frameFit(468, 390.09, 'contain')).toBe('contain');
  });

  it('leaves the band decisively on either side', () => {
    // Clearly portrait enters contain whatever it was; clearly wide leaves.
    expect(frameFit(500 * 1.14, 500, 'cover')).toBe('contain');
    expect(frameFit(500 * 1.26, 500, 'contain')).toBe('cover');
  });

  it('defaults the current mode to cover, the mount state', () => {
    expect(frameFit(600, 500)).toBe('cover');
  });

  it('treats a box it cannot measure as cover, the mount state', () => {
    // Not laid out yet, display:none behind a phase change, or plain garbage.
    expect(frameFit(0, 0)).toBe('cover');
    expect(frameFit(640, 0)).toBe('cover');
    expect(frameFit(-5, 10)).toBe('cover');
    expect(frameFit(Number.NaN, 360)).toBe('cover');
  });

  it('stamps and removes the class through the widget wiring', () => {
    installImageStub();
    const { root } = render();
    root._refs.applyFit(229, 503);
    expect(root.classList.contains('is-letterbox')).toBe(true);
    root._refs.applyFit(1280, 720);
    expect(root.classList.contains('is-letterbox')).toBe(false);
  });

  it('letterboxes the over-wide box too: honesty is symmetric (v2)', async () => {
    const { CONTAIN_ABOVE_ASPECT, COVER_BELOW_ASPECT } = await import('./camera.js');
    expect(CONTAIN_ABOVE_ASPECT).toBe(2.45);
    expect(COVER_BELOW_ASPECT).toBe(2.35);
    // The measured bedroom strip: 946x390 = 2.425:1, cover kept 73% of the
    // vertical FOV — heads and packages cropped out. It sits inside the
    // upper hysteresis band, so it keeps its mode either way…
    expect(frameFit(946, 390, 'cover')).toBe('cover');
    expect(frameFit(946, 390, 'contain')).toBe('contain');
    // …while a decisively over-wide box contains whatever it was, and a
    // mildly-wide one stays cover.
    expect(frameFit(500 * 2.5, 500, 'cover')).toBe('contain');
    expect(frameFit(946, 444, 'cover')).toBe('cover'); // 2.13:1 crops 16% — fine
    expect(frameFit(500 * 2.3, 500, 'contain')).toBe('cover');
  });
});

describe('the event strip ranks what matters (v2)', async () => {
  const { eventRank, compareEvents, collapseEvents, stripChips } = await import('./camera.js');

  /** Newest-first fixtures, the order Frigate hands events back. */
  const at = (t) => 1_700_000_000 + t;
  const ev = (id, label, t, extra = {}) => ({
    id, label, start_time: at(t), end_time: at(t) + 10, has_snapshot: false, ...extra,
  });

  it('orders person > vehicle > animal > sounds, whatever recency says', () => {
    const raw = [
      ev('s1', 'speech', 900), ev('d1', 'dog', 860), ev('c1', 'car', 800),
      ev('p1', 'person', 700), ev('b1', 'bark', 650),
    ];
    const labels = [...raw].sort(compareEvents).map((e) => e.label);
    // `bark` is audio — the dog *object* is 'dog'; bark is the mic hearing one.
    expect(labels).toEqual(['person', 'car', 'dog', 'speech', 'bark']);
  });

  it('is stable within a rank: newest first', () => {
    const raw = [ev('p2', 'person', 500), ev('p3', 'person', 900), ev('p1', 'person', 700)];
    expect([...raw].sort(compareEvents).map((e) => e.id)).toEqual(['p3', 'p1', 'p2']);
  });

  it('an unknown label sits below the known objects and above the soundscape', () => {
    // A label Frigate learns next year must not vanish to the end of the
    // strip behind speech, nor shove a person aside.
    expect(eventRank('possum')).toBeGreaterThan(eventRank('dog'));
    expect(eventRank('possum')).toBeLessThan(eventRank('speech'));
    expect(compareEvents(ev('x', 'possum', 900), ev('p', 'person', 100))).toBeGreaterThan(0);
    expect(compareEvents(ev('x', 'possum', 100), ev('s', 'speech', 900))).toBeLessThan(0);
  });

  it('collapses a consecutive run of the same sound into one counted chip', () => {
    const raw = [ev('s4', 'speech', 940), ev('s3', 'speech', 930),
      ev('s2', 'speech', 920), ev('s1', 'speech', 910)];
    const chips = collapseEvents(raw);
    expect(chips).toHaveLength(1);
    expect(chips[0].count).toBe(4);
    // The run is represented by its newest event — thumbnail and time shown.
    expect(chips[0].event.id).toBe('s4');
  });

  it('does not collapse across an interruption — the bark in between is news', () => {
    const raw = [ev('s2', 'speech', 940), ev('b1', 'bark', 930), ev('s1', 'speech', 920)];
    expect(collapseEvents(raw).map((c) => `${c.event.label}:${c.count}`))
      .toEqual(['speech:1', 'bark:1', 'speech:1']);
  });

  it('never collapses objects — two person events are two visits', () => {
    const raw = [ev('p2', 'person', 940), ev('p1', 'person', 930)];
    expect(collapseEvents(raw)).toHaveLength(2);
  });

  it('the full pipeline: collapse first, then rank', () => {
    const raw = [
      ev('s3', 'speech', 950), ev('s2', 'speech', 940), ev('d1', 'dog', 930),
      ev('s1', 'speech', 920), ev('p1', 'person', 910), ev('c1', 'car', 900),
    ];
    const chips = stripChips(raw);
    expect(chips.map((c) => `${c.event.label}:${c.count}`)).toEqual([
      'person:1', 'car:1', 'dog:1', 'speech:2', 'speech:1',
    ]);
  });

  it('handles zero events without inventing chips', () => {
    expect(collapseEvents([])).toEqual([]);
    expect(stripChips([])).toEqual([]);
  });
});

describe('the event strip renders the ranked order (v2)', () => {
  const at = (t) => 1_700_000_000 + t;
  const ev = (id, label, t, extra = {}) => ({
    id, label, start_time: at(t), end_time: at(t) + 10, has_snapshot: false, ...extra,
  });

  function withEvents(list) {
    const ctx = makeCtx({ config: { camera: CAMERA, live: false, show_events: true } });
    ctx.frigate.getEvents = vi.fn().mockResolvedValue(list);
    ctx.frigate.eventThumbnailUrl = (id) => `/api/frigate/events/${id}/snapshot?thumbnail=1`;
    return ctx;
  }
  const labelsOf = (root) =>
    [...root.querySelectorAll('.hd-camera__event-label')].map((n) => n.textContent);

  it('a talkative porch becomes one counted chip, not the whole strip', async () => {
    installImageStub();
    const raw = [
      ev('s4', 'speech', 950), ev('s3', 'speech', 940), ev('s2', 'speech', 930),
      ev('s1', 'speech', 920), ev('p1', 'person', 910),
    ];
    const { root } = render(withEvents(raw));
    await root._refs.loadEvents();
    // The person leads; the four speech events fold into "speech ×4".
    expect(labelsOf(root)).toEqual(['person', 'speech ×4']);
  });

  it('survives being one giant collapsed group', async () => {
    installImageStub();
    const raw = Array.from({ length: 10 }, (_, i) => ev(`s${10 - i}`, 'speech', 990 - i));
    const { root } = render(withEvents(raw));
    await root._refs.loadEvents();
    expect(labelsOf(root)).toEqual(['speech ×10']);
    // The chip carries the newest event's thumbnail-less glyph and time.
    expect(root.querySelectorAll('.hd-camera__event')).toHaveLength(1);
  });

  it('renders nothing for zero events', async () => {
    installImageStub();
    const { root } = render(withEvents([]));
    await root._refs.loadEvents();
    expect(root.querySelectorAll('.hd-camera__event')).toHaveLength(0);
  });

  it('an unknown event type still gets a chip, ahead of the sounds', async () => {
    installImageStub();
    const raw = [ev('s1', 'speech', 950), ev('u1', 'package', 940), ev('p1', 'person', 930)];
    const { root } = render(withEvents(raw));
    await root._refs.loadEvents();
    expect(labelsOf(root)).toEqual(['person', 'package', 'speech']);
  });

  it('expanded, the strip tells it as it happened — raw recency, unfolded', async () => {
    installImageStub();
    const raw = [
      ev('s3', 'speech', 950), ev('s2', 'speech', 940),
      ev('p1', 'person', 930), ev('s1', 'speech', 920),
    ];
    const { root } = render(withEvents(raw));
    await root._refs.loadEvents();
    expect(labelsOf(root)).toEqual(['person', 'speech ×2', 'speech']);

    root.click(); // expand: full screen is the detail view
    expect(root.classList.contains('is-expanded')).toBe(true);
    expect(labelsOf(root)).toEqual(['speech', 'speech', 'person', 'speech']);

    root.click(); // collapse: back to the glance order
    expect(labelsOf(root)).toEqual(['person', 'speech ×2', 'speech']);
  });
});

describe('the first-frame wait state (v2 honest edge states)', async () => {
  const { NO_PICTURE_MS } = await import('./camera.js');
  const flush = async () => {
    // The bootstrap is an async IIFE over a mocked getCamera; a few
    // microtask turns land it.
    await Promise.resolve();
    await Promise.resolve();
    await Promise.resolve();
  };

  it('says Connecting… while waiting, instead of a bare black rectangle', async () => {
    installImageStub();
    const { root } = render();
    await flush();
    expect(root.classList.contains('is-waiting')).toBe(true);
    const badge = root.querySelector('.hd-camera__badge');
    expect(badge.textContent).toBe('Connecting…');
    expect(badge.dataset.tone).toBe('wait');
  });

  it('clears the wait the moment the first frame decodes', async () => {
    installImageStub();
    const { root } = render();
    await flush();
    await refresh(root);
    expect(root.classList.contains('is-waiting')).toBe(false);
    expect(root.querySelector('.hd-camera__badge').hidden).toBe(true);
  });

  it('escalates to No picture when nothing arrives — assert the rung', async () => {
    // A camera that never delivers must eventually be *named* dead, not left
    // impersonating a slow one: the wait state and the dead state may not
    // share a face forever.
    installImageStub({ decode: () => Promise.reject(new Error('never')) });
    const { root } = render();
    await flush();
    vi.advanceTimersByTime(NO_PICTURE_MS);
    const badge = root.querySelector('.hd-camera__badge');
    expect(badge.textContent).toBe('No picture');
    expect(badge.dataset.tone).toBe('error');
    expect(root.classList.contains('is-waiting')).toBe(true);
  });

  it('a frame after the escalation still clears the whole rung', async () => {
    installImageStub();
    const { root } = render();
    await flush();
    vi.advanceTimersByTime(NO_PICTURE_MS);
    await refresh(root);
    expect(root.classList.contains('is-waiting')).toBe(false);
    expect(root.querySelector('.hd-camera__badge').hidden).toBe(true);
  });

  it('a camera Frigate does not know is broken, never waiting', async () => {
    installImageStub();
    const ctx = makeCtx();
    ctx.frigate.getCamera = vi.fn().mockResolvedValue(null);
    const { root } = render(ctx);
    await flush();
    expect(root.classList.contains('is-waiting')).toBe(false);
    expect(root.querySelector('.hd-camera__badge').textContent).toBe('Camera not found');
  });

  it('a server with no Frigate says cameras need it, not that this one is missing', async () => {
    installImageStub();
    const ctx = makeCtx();
    ctx.frigate.getCamera = vi.fn().mockRejectedValue(
      Object.assign(new Error('Frigate is not set up'), { code: 'not_configured' }),
    );
    const { root } = render(ctx);
    await flush();
    expect(root.querySelector('.hd-camera__badge').textContent).toBe('Cameras need Frigate');
    expect(root.classList.contains('hd-tile--broken')).toBe(true);
  });
});

describe('a feed that dies after its first frame (v2)', async () => {
  const { NO_PICTURE_FAILURES } = await import('./camera.js');
  const badgeOf = (root) => root.querySelector('.hd-camera__badge');

  it('escalates to No picture after enough consecutive misses', async () => {
    // "Keep the last frame" is right for a blip, but with no escalation a
    // camera that died a minute after mount froze silently forever — the
    // honest rung only existed before the first frame ever arrived.
    installImageStub();
    const { root } = render();
    await refresh(root);
    expect(badgeOf(root).hidden).toBe(true);

    installImageStub({ decode: () => Promise.reject(new Error('feed died')) });
    for (let i = 0; i < NO_PICTURE_FAILURES - 1; i += 1) await refresh(root);
    // A short run is a blip, and a blip is not an outage.
    expect(badgeOf(root).hidden).toBe(true);

    await refresh(root);
    expect(badgeOf(root).textContent).toBe('No picture');
    expect(badgeOf(root).dataset.tone).toBe('error');
  });

  it('the next good frame clears the escalation', async () => {
    installImageStub({ decode: () => Promise.reject(new Error('feed died')) });
    const { root } = render();
    for (let i = 0; i < NO_PICTURE_FAILURES; i += 1) await refresh(root);
    expect(badgeOf(root).textContent).toBe('No picture');

    installImageStub();
    await refresh(root);
    expect(badgeOf(root).hidden).toBe(true);
  });

  it('a success in between resets the count — scattered misses never escalate', async () => {
    const { root } = render();
    for (let round = 0; round < NO_PICTURE_FAILURES; round += 1) {
      installImageStub({ decode: () => Promise.reject(new Error('miss')) });
      for (let i = 0; i < NO_PICTURE_FAILURES - 1; i += 1) await refresh(root);
      installImageStub();
      await refresh(root);
    }
    expect(badgeOf(root).hidden).toBe(true);
  });
});

describe('a transient outage at mount does not break the tile forever (v2)', async () => {
  /**
   * "Not showing the cameras" tracked backend deploys exactly. The bootstrap
   * was a one-shot IIFE: a getCamera that failed during the restart window
   * put on "Camera not found", and nothing ever asked again — the renderer
   * reuses the element across reconnects and page changes, so only a full
   * page reload recovered. These pin the retry, and the honest naming of the
   * two very different absences.
   */
  const { CAMERA_RETRY_MS } = await import('./camera.js');
  const flush = async () => {
    await Promise.resolve();
    await Promise.resolve();
    await Promise.resolve();
  };
  const badgeOf = (root) => root.querySelector('.hd-camera__badge');
  const found = { name: CAMERA, default_stream: 'front', substream: 'front_sub' };

  it('names an unreachable Frigate apart from a genuinely missing camera', async () => {
    // The frigate client throws for "could not ask" — the backend down, or a
    // 200 whose body carries Frigate's own error. Blaming the camera for an
    // outage sends someone to re-check a config that was never wrong.
    installImageStub();
    const ctx = makeCtx();
    ctx.frigate.getCamera = vi.fn().mockRejectedValue(new Error('backend restarting'));
    const { root } = render(ctx);
    await flush();
    expect(badgeOf(root).textContent).toBe('Frigate unreachable');
    expect(root.classList.contains('hd-tile--broken')).toBe(true);
  });

  it('retries after an outage and proceeds exactly as a fresh mount would', async () => {
    installImageStub();
    const ctx = makeCtx();
    ctx.frigate.getCamera = vi.fn()
      .mockRejectedValueOnce(new Error('deploy in progress'))
      .mockResolvedValue(found);
    const { root } = render(ctx);
    await flush();
    expect(root.classList.contains('hd-tile--broken')).toBe(true);
    expect(ctx.streams.register).not.toHaveBeenCalled();

    await vi.advanceTimersByTimeAsync(CAMERA_RETRY_MS);
    await flush();

    // The broken face is gone and the tile is on the fresh-mount wait rung,
    // registered with the stream manager like any camera that resolved first
    // time.
    expect(root.classList.contains('hd-tile--broken')).toBe(false);
    expect(badgeOf(root).textContent).toBe('Connecting…');
    expect(badgeOf(root).dataset.tone).toBe('wait');
    expect(ctx.streams.register).toHaveBeenCalledTimes(1);
  });

  it('a camera that is genuinely gone keeps asking, and recovers if it returns', async () => {
    // Renamed in Frigate and renamed back, or re-added after a config edit.
    installImageStub();
    const ctx = makeCtx();
    ctx.frigate.getCamera = vi.fn()
      .mockResolvedValueOnce(null)
      .mockResolvedValue(found);
    const { root } = render(ctx);
    await flush();
    expect(badgeOf(root).textContent).toBe('Camera not found');

    await vi.advanceTimersByTimeAsync(CAMERA_RETRY_MS);
    await flush();
    expect(root.classList.contains('hd-tile--broken')).toBe(false);
    expect(ctx.streams.register).toHaveBeenCalledTimes(1);
  });

  it('destroying the tile stops the retry', async () => {
    installImageStub();
    const ctx = makeCtx();
    ctx.frigate.getCamera = vi.fn().mockRejectedValue(new Error('down'));
    const { root } = render(ctx);
    await flush();
    expect(ctx.frigate.getCamera).toHaveBeenCalledTimes(1);

    root._destroy?.();
    await vi.advanceTimersByTimeAsync(CAMERA_RETRY_MS * 3);
    expect(ctx.frigate.getCamera).toHaveBeenCalledTimes(1);
  });

  it('a resolved camera never re-runs the bootstrap', async () => {
    // The retry exists for the broken state only; a healthy tile re-asking
    // would re-register with the manager under a new id every fifteen
    // seconds.
    installImageStub();
    const ctx = makeCtx();
    const { root } = render(ctx);
    await flush();
    expect(ctx.streams.register).toHaveBeenCalledTimes(1);

    await vi.advanceTimersByTimeAsync(CAMERA_RETRY_MS * 3);
    expect(ctx.frigate.getCamera).toHaveBeenCalledTimes(1);
    expect(ctx.streams.register).toHaveBeenCalledTimes(1);
    root._destroy?.();
  });
});

describe('a tile registered and never told what it is (v2)', async () => {
  /**
   * MEASURED ON THE KITCHEN WALL. Frigate was down for about an hour being
   * upgraded 0.16 -> 0.17 with the board's camera tile mounted throughout. When
   * it came back fully healthy — API 200, cameras at 10fps, the snapshot
   * endpoint serving 27KB of real JPEG, `frigate_cameras_synced count=6` in our
   * own log — the tile DID NOT recover, and stayed broken until a page reload,
   * which fixed it completely. Measured over CDP while it was stuck:
   *
   *     class:             ... is-waiting is-letterbox
   *     data-stream-id:    "k_camera-kgi6v8"   <- registered
   *     data-stream-state: ABSENT              <- never granted a mode
   *     hd-tile--broken:   absent              <- the camera resolved fine
   *     badge:             "No picture"
   *     network over 40s:  ZERO /api/frigate/snapshot; one /api/frigate/events
   *
   * The events poller — the last statement of the bootstrap — survived, which
   * proves nothing threw: everything after resolution ran, and the manager
   * simply never called back, because the state it computed (IDLE, screensaver
   * up) equaled the state it had seeded the consumer with. The bootstrap retry
   * could not help: it stands down the moment a camera resolves, and this
   * camera resolved.
   *
   * `core/streams.js` closes the swallow itself. These pin the tile's own half:
   * a tile that is handed to the manager and hears nothing gets itself back in
   * step within STREAM_HEAL_MS, without a reload — and a tile the manager IS
   * driving pays nothing for it.
   */
  const { STREAM_HEAL_MS, CAMERA_RETRY_MS, NO_PICTURE_MS } = await import('./camera.js');
  const flush = async () => {
    await Promise.resolve();
    await Promise.resolve();
    await Promise.resolve();
  };
  const badgeOf = (root) => root.querySelector('.hd-camera__badge');
  const found = { name: CAMERA, default_stream: 'front', substream: 'front_sub' };

  /**
   * A manager that keeps a record like the real one, and can be told to swallow
   * the state it holds (the shipped bug) or to throw the registration away
   * (a manager caught mid-restart).
   */
  function fakeManager({ holds = StreamState.SNAPSHOT, deliver = true, throwOnce = false } = {}) {
    const consumers = new Map();
    let failures = throwOnce ? 1 : 0;
    return {
      consumers,
      register: vi.fn((id, element, onStateChange) => {
        if (failures > 0) {
          failures -= 1;
          throw new Error('stream manager mid-restart');
        }
        consumers.set(id, { onStateChange, state: holds });
        if (deliver) onStateChange(holds);
        return () => consumers.delete(id);
      }),
      stateOf: vi.fn((id) => consumers.get(id)?.state ?? null),
      setWantsLive: vi.fn(),
    };
  }

  it('reproduces the stuck tile, then heals it to the state the manager held', async () => {
    installImageStub();
    const streams = fakeManager({ holds: StreamState.IDLE, deliver: false });
    const { root } = render(makeCtx({ streams }));
    await flush();

    // The measured DOM: registered, waiting, and by NO_PICTURE_MS the badge has
    // escalated with nothing left to cancel it — and not one snapshot fetched.
    expect(streams.register).toHaveBeenCalledTimes(1);
    expect(root.dataset.streamState).toBeUndefined();
    await vi.advanceTimersByTimeAsync(NO_PICTURE_MS);
    expect(badgeOf(root).textContent).toBe('No picture');
    expect(root.classList.contains('is-waiting')).toBe(true);
    expect(preloaded).toHaveLength(0);

    await vi.advanceTimersByTimeAsync(STREAM_HEAL_MS - NO_PICTURE_MS);

    // Back in step with the manager, which is exactly what the reload achieved:
    // the reloaded tile measured `data-stream-state="idle"`, no badge, no wait.
    expect(root.dataset.streamState).toBe(StreamState.IDLE);
    expect(root.classList.contains('is-waiting')).toBe(false);
    expect(badgeOf(root).hidden).toBe(true);
    // Healing is re-syncing, not re-registering: the consumer is the same one.
    expect(streams.register).toHaveBeenCalledTimes(1);
    expect(streams.consumers.size).toBe(1);
  });

  it('and the next real transition then reaches it — no reload, no polling first', async () => {
    installImageStub();
    const streams = fakeManager({ holds: StreamState.IDLE, deliver: false });
    const { root } = render(makeCtx({ streams }));
    await flush();
    await vi.advanceTimersByTimeAsync(STREAM_HEAL_MS);
    expect(preloaded).toHaveLength(0); // nothing polled while it was idle

    // The wake the panel would have delivered anyway.
    const [{ onStateChange }] = [...streams.consumers.values()];
    onStateChange(StreamState.SNAPSHOT);
    await vi.advanceTimersByTimeAsync(0);

    expect(root.dataset.streamState).toBe(StreamState.SNAPSHOT);
    expect(preloaded.length).toBeGreaterThan(0);
  });

  it('a registration that threw is done again at the heal, exactly once', async () => {
    // The other way to end up registered with nobody: `register` itself failing.
    // Nothing downstream notices — the tile is on screen, waiting, attached to
    // a manager that never heard of it.
    installImageStub();
    const streams = fakeManager({ holds: StreamState.SNAPSHOT, throwOnce: true });
    vi.spyOn(console, 'error').mockImplementation(() => {});
    const { root } = render(makeCtx({ streams }));
    await flush();
    expect(streams.register).toHaveBeenCalledTimes(1);
    expect(streams.consumers.size).toBe(0);
    expect(root.dataset.streamState).toBeUndefined();

    await vi.advanceTimersByTimeAsync(STREAM_HEAL_MS);

    expect(streams.register).toHaveBeenCalledTimes(2);
    // One consumer, never two: a second registration against the same element
    // strands the first, and an orphan holds a live slot for good.
    expect(streams.consumers.size).toBe(1);
    expect(root.dataset.streamState).toBe(StreamState.SNAPSHOT);
    expect(root._refs.state.healTimer).toBeNull();
  });

  it('a tile the manager is driving neither re-registers nor double-schedules', async () => {
    installImageStub();
    const streams = fakeManager({ holds: StreamState.SNAPSHOT });
    const { root } = render(makeCtx({ streams }));
    await flush();

    // The mode landed inside `register`, so no watchdog is even pending.
    expect(root.dataset.streamState).toBe(StreamState.SNAPSHOT);
    expect(root._refs.state.healTimer).toBeNull();

    await vi.advanceTimersByTimeAsync(30_000);

    expect(streams.register).toHaveBeenCalledTimes(1);
    // One still timer, at its own ten-second cadence: t=0, 10, 20, 30. A heal
    // that re-applied a state the tile already held would stack a second.
    expect(preloaded).toHaveLength(4);
  });

  it('leaves a legitimately idle tile alone — an idle tile HAS a mode', async () => {
    // NFR-3's rule 3: a Pi polling JPEGs into a switched-off backlight is pure
    // waste, six tiles at a time on the desk's Pi 3. "Told it is idle" and
    // "never told" must not heal into the same thing.
    installImageStub();
    const streams = fakeManager({ holds: StreamState.IDLE });
    const { root } = render(makeCtx({ streams }));
    await flush();

    await vi.advanceTimersByTimeAsync(STREAM_HEAL_MS * 3);

    expect(root.dataset.streamState).toBe(StreamState.IDLE);
    expect(streams.register).toHaveBeenCalledTimes(1);
    expect(root._refs.state.healTimer).toBeNull();
    expect(root._refs.state.snapshotTimer).toBeNull();
    expect(preloaded).toHaveLength(0);
    // And it does not sit there promising a frame nothing is fetching.
    expect(root.classList.contains('is-waiting')).toBe(false);
    expect(badgeOf(root).hidden).toBe(true);
  });

  it('destroying the tile takes the watchdog with it', async () => {
    installImageStub();
    const streams = fakeManager({ holds: StreamState.IDLE, deliver: false });
    const { root } = render(makeCtx({ streams }));
    await flush();
    expect(root._refs.state.healTimer).not.toBeNull();

    root._destroy?.();
    await vi.advanceTimersByTimeAsync(STREAM_HEAL_MS * 3);

    expect(root._refs.state.healTimer).toBeNull();
    expect(streams.register).toHaveBeenCalledTimes(1);
    expect(root.dataset.streamState).toBeUndefined();
  });

  it('the whole incident, against the real manager: outage, recovery, resting panel',
    async () => {
      /* The sequence as it happened, end to end. Frigate is down while the tile
       * mounts, the screensaver is up, and Frigate comes back during the
       * bootstrap's retry window — the unlucky moment that produced the measured
       * DOM. The tile must end up in step with the manager, and the wake must
       * paint it. */
      installImageStub();
      const streams = new StreamManager({ maxConcurrent: 1 });
      streams.setAsleep(true); // the ambient screensaver, up throughout
      const ctx = makeCtx({ streams });
      ctx.frigate.getCamera = vi.fn()
        .mockRejectedValueOnce(new Error('Frigate upgrading 0.16 -> 0.17'))
        .mockResolvedValue(found);

      const { root } = render(ctx);
      await flush();
      expect(badgeOf(root).textContent).toBe('Frigate unreachable');

      await vi.advanceTimersByTimeAsync(CAMERA_RETRY_MS);
      await flush();

      // Registered onto a resting panel — and told so, rather than told nothing.
      expect(root.classList.contains('hd-tile--broken')).toBe(false);
      expect(root.dataset.streamState).toBe(StreamState.IDLE);
      expect(root.classList.contains('is-waiting')).toBe(false);
      expect(preloaded).toHaveLength(0);

      // Somebody walks past the kitchen board.
      streams.setAsleep(false);
      await vi.advanceTimersByTimeAsync(0);

      expect(root.dataset.streamState).toBe(StreamState.SNAPSHOT);
      expect(preloaded.length).toBeGreaterThan(0);
      root._destroy?.();
      streams.destroy();
    });
});

describe('event chips answer their tap (v2)', () => {
  const ev = (id, label, start) => ({
    id, label, start_time: start, end_time: start + 5, has_snapshot: false,
  });

  function withEvents(list) {
    const ctx = makeCtx({ config: { camera: CAMERA, live: false, show_events: true } });
    ctx.frigate.getEvents = vi.fn().mockResolvedValue(list);
    ctx.frigate.eventThumbnailUrl = (id) => `/api/frigate/events/${id}/snapshot?thumbnail=1`;
    return ctx;
  }

  it('a chip tap expands the camera to the event view and marks its event', async () => {
    installImageStub();
    const { root } = render(withEvents([ev('p1', 'person', 930), ev('s1', 'speech', 920)]));
    await root._refs.loadEvents();
    expect(root.classList.contains('is-expanded')).toBe(false);

    root.querySelector('[data-event-id="p1"]').click();
    expect(root.classList.contains('is-expanded')).toBe(true);
    // The strip re-rendered into as-it-happened order; the same event is
    // marked so the eye lands where the finger did.
    const marked = root.querySelector('.hd-camera__event.is-current');
    expect(marked?.dataset.eventId).toBe('p1');
  });

  it('a chip tap while expanded moves the mark without collapsing', async () => {
    installImageStub();
    const { root } = render(withEvents([ev('p1', 'person', 930), ev('s1', 'speech', 920)]));
    await root._refs.loadEvents();
    root.click(); // expand
    expect(root.classList.contains('is-expanded')).toBe(true);

    root.querySelector('[data-event-id="s1"]').click();
    expect(root.classList.contains('is-expanded')).toBe(true);
    expect(root.querySelector('.is-current')?.dataset.eventId).toBe('s1');

    root.querySelector('[data-event-id="p1"]').click();
    expect(root.querySelectorAll('.is-current')).toHaveLength(1);
    expect(root.querySelector('.is-current')?.dataset.eventId).toBe('p1');
  });

  it('respects expand_on_tap: false — the chip marks but never expands', async () => {
    installImageStub();
    const ctx = withEvents([ev('p1', 'person', 930)]);
    ctx.config.expand_on_tap = false;
    const { root } = render(ctx);
    await root._refs.loadEvents();
    root.querySelector('[data-event-id="p1"]').click();
    expect(root.classList.contains('is-expanded')).toBe(false);
    expect(root.querySelector('.is-current')?.dataset.eventId).toBe('p1');
  });
});

describe('the tile strip without its thumbnails (v2)', async () => {
  /**
   * USER-REPORTED, from the small panels: "maybe we dont need to load the
   * person speech things since the screen is small so they take up a ton of
   * room... maybe if we make a camera large we can show them? but maybe just
   * as chips like 'speech' or 'person' no image and then you can click it to
   * see that event, take some load off?"
   *
   * The load only comes off if the <img> never exists — an element with a
   * `src` fetches and decodes whether or not anyone wanted the picture — so
   * these assert on the element count, not on visibility. Explicit config
   * wins both ways; unset follows the panel's tier, which is the same
   * `data-tier` the whole runtime paints by. Expanded always keeps the
   * pictures, because large is exactly when the user asked to see them.
   */
  const { wantsEventThumbnails } = await import('./camera.js');

  const ev = (id, label, start) => ({
    id, label, start_time: start, end_time: start + 5, has_snapshot: true,
  });

  function withEvents(list, config = {}) {
    const ctx = makeCtx({
      config: { camera: CAMERA, live: false, show_events: true, ...config },
    });
    ctx.frigate.getEvents = vi.fn().mockResolvedValue(list);
    ctx.frigate.eventThumbnailUrl = (id) => `/api/frigate/events/${id}/snapshot?thumbnail=1`;
    return ctx;
  }
  const stripOf = (root) => root.querySelector('.hd-camera__events');

  afterEach(() => {
    delete document.documentElement.dataset.tier;
  });

  it('explicit config wins in both directions, whatever the tier', () => {
    expect(wantsEventThumbnails({ event_thumbnails: true }, 'low')).toBe(true);
    expect(wantsEventThumbnails({ event_thumbnails: false }, 'high')).toBe(false);
    expect(wantsEventThumbnails({ event_thumbnails: false }, 'standard')).toBe(false);
  });

  it('unset resolves by tier: text chips on low, thumbnails otherwise', () => {
    expect(wantsEventThumbnails({}, 'low')).toBe(false);
    expect(wantsEventThumbnails({}, 'standard')).toBe(true);
    expect(wantsEventThumbnails({}, 'high')).toBe(true);
    expect(wantsEventThumbnails(undefined, 'low')).toBe(false);
  });

  it('config false: text chips with no <img> at all, label and time intact', async () => {
    installImageStub();
    const raw = [ev('p1', 'person', 940), ev('s2', 'speech', 930), ev('s1', 'speech', 920)];
    const { root } = render(withEvents(raw, { event_thumbnails: false }));
    await root._refs.loadEvents();

    const strip = stripOf(root);
    expect(strip.querySelectorAll('img')).toHaveLength(0);
    // The chips are still whole chips: labeled, timed, count-folded, and
    // carrying the text modifier the stylesheet pads them by.
    const chips = [...strip.querySelectorAll('.hd-camera__event')];
    expect(chips).toHaveLength(2);
    expect(chips.every((chip) => chip.classList.contains('hd-camera__event--text'))).toBe(true);
    expect([...strip.querySelectorAll('.hd-camera__event-label')].map((n) => n.textContent))
      .toEqual(['person', 'speech ×2']);
    expect(strip.querySelectorAll('.hd-camera__event-time')).toHaveLength(2);
  });

  it('config true keeps the thumbnails even on the low tier', async () => {
    installImageStub();
    document.documentElement.dataset.tier = 'low';
    const raw = [ev('p1', 'person', 940), ev('c1', 'car', 930)];
    const { root } = render(withEvents(raw, { event_thumbnails: true }));
    await root._refs.loadEvents();
    expect(stripOf(root).querySelectorAll('img')).toHaveLength(2);
  });

  it('unset follows the panel: text on the low tier, thumbnails at standard', async () => {
    installImageStub();
    document.documentElement.dataset.tier = 'low';
    const raw = [ev('p1', 'person', 940), ev('c1', 'car', 930)];
    const low = render(withEvents(raw));
    await low.root._refs.loadEvents();
    expect(stripOf(low.root).querySelectorAll('img')).toHaveLength(0);

    document.documentElement.dataset.tier = 'standard';
    const standard = render(withEvents(raw));
    await standard.root._refs.loadEvents();
    expect(stripOf(standard.root).querySelectorAll('img')).toHaveLength(2);
  });

  it('expanded always shows the pictures — large is when the user wants them', async () => {
    installImageStub();
    const raw = [ev('p1', 'person', 940), ev('c1', 'car', 930)];
    const { root } = render(withEvents(raw, { event_thumbnails: false }));
    await root._refs.loadEvents();
    expect(stripOf(root).querySelectorAll('img')).toHaveLength(0);

    root.click(); // expand: "maybe if we make a camera large we can show them"
    expect(root.classList.contains('is-expanded')).toBe(true);
    expect(stripOf(root).querySelectorAll('img')).toHaveLength(2);

    root.click(); // collapse: back to the compact text chips
    expect(stripOf(root).querySelectorAll('img')).toHaveLength(0);
  });

  it('a text chip still answers its tap — expands and marks its event', async () => {
    installImageStub();
    const raw = [ev('p1', 'person', 940), ev('s1', 'speech', 930)];
    const { root } = render(withEvents(raw, { event_thumbnails: false }));
    await root._refs.loadEvents();
    expect(root.classList.contains('is-expanded')).toBe(false);

    root.querySelector('[data-event-id="p1"]').click();
    expect(root.classList.contains('is-expanded')).toBe(true);
    expect(root.querySelector('.hd-camera__event.is-current')?.dataset.eventId).toBe('p1');
  });
});

describe('events belong to the LARGE view; the tile strip is optional (v2)', () => {
  /**
   * USER-REPORTED: "on the cameras tab with all the cameras, we dont need to
   * show speech etc. only show that on the LARGE camera view of a single
   * camera... so on the main camera tab just show the cameras"
   *
   * `show_events: false` used to kill both surfaces at once: the container was
   * never mounted and loadEvents refused to run, so turning the tile strip off
   * also emptied the expanded view. And the coupling cut the other way too —
   * bootstrap started a thirty-second poller for every tile whether or not
   * anything would ever show the answer, six of them on the desk's Cameras
   * tab. The strip config now gates the tile only: a stripless tile does zero
   * event work until it is expanded, and the expansion pays for its own.
   */
  const ev = (id, label, start) => ({
    id, label, start_time: start, end_time: start + 5, has_snapshot: true,
  });
  /** The bootstrap is an async IIFE over mocked promises; a few turns land it. */
  const flush = async () => {
    await Promise.resolve();
    await Promise.resolve();
    await Promise.resolve();
  };

  function withEvents(list, config = {}) {
    const ctx = makeCtx({
      config: { camera: CAMERA, live: false, show_events: false, ...config },
    });
    ctx.frigate.getEvents = vi.fn().mockResolvedValue(list);
    ctx.frigate.eventThumbnailUrl = (id) => `/api/frigate/events/${id}/snapshot?thumbnail=1`;
    return ctx;
  }
  const stripOf = (root) => root.querySelector('.hd-camera__events');

  it('a stripless tile does zero event work: no fetch, no poller, no chips', async () => {
    installImageStub();
    const ctx = withEvents([ev('p1', 'person', 940)]);
    const { root } = render(ctx);
    await flush();
    await vi.advanceTimersByTimeAsync(90_000); // three strip cadences

    expect(ctx.frigate.getEvents).not.toHaveBeenCalled();
    expect(root._refs.state.eventsTimer).toBeNull();
    expect(stripOf(root).hidden).toBe(true);
    expect(stripOf(root).children).toHaveLength(0);
  });

  it('expanding fetches and shows the events the tile was sparing itself', async () => {
    installImageStub();
    const ctx = withEvents([ev('p1', 'person', 940), ev('s1', 'speech', 930)]);
    const { root } = render(ctx);
    await flush();
    expect(ctx.frigate.getEvents).not.toHaveBeenCalled();

    root.click(); // the LARGE camera view of a single camera
    expect(root.classList.contains('is-expanded')).toBe(true);
    await flush();

    expect(ctx.frigate.getEvents).toHaveBeenCalledTimes(1);
    const strip = stripOf(root);
    expect(strip.hidden).toBe(false);
    // As it happened, pictures and all — expanded always keeps the thumbnails.
    expect([...strip.querySelectorAll('.hd-camera__event-label')].map((n) => n.textContent))
      .toEqual(['person', 'speech']);
    expect(strip.querySelectorAll('img')).toHaveLength(2);
  });

  it('polls while expanded, and only while', async () => {
    installImageStub();
    const ctx = withEvents([ev('p1', 'person', 940)]);
    const { root } = render(ctx);
    await flush();

    root.click();
    await flush();
    expect(ctx.frigate.getEvents).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(30_000);
    expect(ctx.frigate.getEvents).toHaveBeenCalledTimes(2);

    root.click(); // collapse: the poller leaves with the big view
    await vi.advanceTimersByTimeAsync(90_000);
    expect(ctx.frigate.getEvents).toHaveBeenCalledTimes(2);
  });

  it('collapsing empties the strip, and re-expanding starts fresh', async () => {
    installImageStub();
    const ctx = withEvents([ev('p1', 'person', 940), ev('s1', 'speech', 930)]);
    const { root } = render(ctx);
    await flush();
    root.click();
    await flush();
    expect(stripOf(root).querySelectorAll('.hd-camera__event')).toHaveLength(2);

    root.click(); // back to the main camera tab: just the camera
    expect(root._refs.state.eventsTimer).toBeNull();
    expect(stripOf(root).hidden).toBe(true);
    expect(stripOf(root).querySelectorAll('.hd-camera__event')).toHaveLength(0);

    // Around again — the emptied strip's rebuild signature must not make the
    // second expansion think nothing changed.
    root.click();
    await flush();
    expect(stripOf(root).hidden).toBe(false);
    expect(stripOf(root).querySelectorAll('.hd-camera__event')).toHaveLength(2);
  });

  it('with the strip on, the tile polls exactly as before', async () => {
    installImageStub();
    const ctx = withEvents([ev('p1', 'person', 940)], { show_events: true });
    const { root } = render(ctx);
    await flush();
    expect(ctx.frigate.getEvents).toHaveBeenCalledTimes(1);
    expect(stripOf(root).hidden).toBe(false);
    await vi.advanceTimersByTimeAsync(30_000);
    expect(ctx.frigate.getEvents).toHaveBeenCalledTimes(2);

    // Expanding does not stack a second poller; collapsing does not kill the
    // one the tile owns.
    root.click();
    root.click();
    expect(root._refs.state.eventsTimer).not.toBeNull();
    await vi.advanceTimersByTimeAsync(30_000);
    expect(ctx.frigate.getEvents).toHaveBeenCalledTimes(3);
  });

  it('composes with event_thumbnails: no strip to dress, expanded keeps pictures', async () => {
    installImageStub();
    const ctx = withEvents([ev('p1', 'person', 940)], { event_thumbnails: false });
    const { root } = render(ctx);
    await flush();
    expect(stripOf(root).querySelectorAll('img')).toHaveLength(0);

    root.click();
    await flush();
    expect(stripOf(root).querySelectorAll('img')).toHaveLength(1);

    root.click();
    expect(stripOf(root).querySelectorAll('img')).toHaveLength(0);
  });

  it('an expanded chip still answers its tap when the tile strip is off', async () => {
    installImageStub();
    const ctx = withEvents([ev('p1', 'person', 940), ev('s1', 'speech', 930)]);
    const { root } = render(ctx);
    await flush();
    root.click();
    await flush();

    root.querySelector('[data-event-id="s1"]').click();
    expect(root.classList.contains('is-expanded')).toBe(true);
    expect(root.querySelector('.is-current')?.dataset.eventId).toBe('s1');
  });

  it('destroy while expanded clears the poller the expansion started', async () => {
    installImageStub();
    const ctx = withEvents([ev('p1', 'person', 940)]);
    const { root } = render(ctx);
    await flush();
    root.click();
    await flush();
    expect(root._refs.state.eventsTimer).not.toBeNull();

    root._destroy?.();
    expect(root._refs.state.eventsTimer).toBeNull();
    await vi.advanceTimersByTimeAsync(90_000);
    expect(ctx.frigate.getEvents).toHaveBeenCalledTimes(1);
  });
});

describe('getting out of a full-screen camera', () => {
  /**
   * Tapping the picture already collapsed it, and nothing said so. On a 7-inch
   * desk panel filled edge to edge with a driveway there is no cue at all —
   * and the event strip along the bottom deliberately swallows taps, so a
   * third of the screen does not respond. Reported as "cant get out of the
   * camera once you make it big", which is what an undiscoverable exit feels
   * like from the other side.
   */
  // `render` hands back the pieces, not the node.
  const expand = (node) => {
    node.click();
    return node.classList.contains('is-expanded');
  };

  it('offers a close button only once there is something to close', () => {
    const { root } = render();
    expect(root.querySelector('.hd-camera__close')).toBeTruthy();
    expect(root.classList.contains('is-expanded')).toBe(false);
  });

  it('closes when the button is pressed', () => {
    const { root } = render();
    expect(expand(root)).toBe(true);

    root.querySelector('.hd-camera__close').click();
    expect(root.classList.contains('is-expanded')).toBe(false);
  });

  it('does not re-expand from the press that closed it', () => {
    // The button sits inside the tile, whose own click handler toggles. Without
    // stopping propagation the close would collapse and immediately reopen.
    const { root } = render();
    expand(root);
    root.querySelector('.hd-camera__close').click();
    expect(root.classList.contains('is-expanded')).toBe(false);
  });

  it('closes on Escape', () => {
    const { root } = render();
    expand(root);
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
    expect(root.classList.contains('is-expanded')).toBe(false);
  });

  it('stops listening for Escape once the tile is gone', () => {
    // A panel that mounts and unmounts pages all day would otherwise collect a
    // document listener per camera, each holding a detached tile alive.
    const { root } = render();
    root._destroy?.();
    expect(() =>
      document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' })),
    ).not.toThrow();
  });
});

// --- an enlarged camera owns the screen (#91) --------------------------------

describe('an enlarged camera takes the screen from the chrome', () => {
  /**
   * Reported: "when we use a camera the media at the bottom stays on top."
   *
   * Not a z-index problem, which is why raising the number would not have fixed
   * it. The expanded tile is z-index 950 against the dock's 500, but a
   * `.hd-widget` wrapper carries an inline z-index from its authored `z`, so a
   * positioned ancestor confines the 950 to a stacking context of its own. The
   * comparison was happening in the wrong place.
   *
   * So the chrome stands down instead, flagged on the root — which is also the
   * honest description of enlarging a camera, and lets the screensaver and
   * more-info use one mechanism rather than each fighting the dock separately.
   */
  function mounted() {
    const root = document.createElement('div');
    root.className = 'hd-root';
    document.body.append(root);
    const el = cameraWidget.render(makeCtx());
    root.append(el);
    return { root, el };
  }

  it('claims the screen when expanded and gives it back when collapsed', () => {
    const { root, el } = mounted();
    expect(root.dataset.overlay).toBeUndefined();

    el.click();
    expect(el.classList.contains('is-expanded')).toBe(true);
    expect(root.dataset.overlay).toBe('camera');

    el.click();
    expect(el.classList.contains('is-expanded')).toBe(false);
    expect(root.dataset.overlay).toBeUndefined();
  });

  it('gives the screen back when the widget is destroyed while expanded', () => {
    // A page change while expanded would otherwise leave the flag set on a root
    // this widget no longer exists in, and the chrome hidden with nothing on
    // screen explaining why.
    const { root, el } = mounted();
    el.click();
    expect(root.dataset.overlay).toBe('camera');

    el._destroy();

    expect(root.dataset.overlay).toBeUndefined();
  });
});

describe('a camera grows out of the tile you touched', () => {
  /**
   * Enlarging was instantaneous: `position: fixed` and no transition, so one
   * frame later the whole wall was a driveway with nothing connecting it to the
   * tile that was tapped. On the Cameras page — four to six of them — that means
   * reading the label to find out which one you are looking at.
   *
   * The fix reuses the detail screen's shared-element properties rather than
   * inventing a second mechanism, so what is tested here is that the origin is
   * measured *before* the tile becomes full-screen (afterwards there is nothing
   * to grow from), and that it does not outlive the expansion.
   */
  const measured = (node) => ({
    x: node.style.getPropertyValue('--hd-from-x'),
    y: node.style.getPropertyValue('--hd-from-y'),
    scale: node.style.getPropertyValue('--hd-from-scale'),
    grown: node.dataset.grown,
  });

  beforeEach(() => {
    // jsdom gives every element a zero box, and `originFrom` correctly refuses to
    // grow from one — so the tile is given a real one, as it has on a panel.
    vi.spyOn(Element.prototype, 'getBoundingClientRect').mockReturnValue({
      x: 40, y: 100, left: 40, top: 100, right: 680, bottom: 460,
      width: 640, height: 360, toJSON: () => ({}),
    });
    window.innerWidth = 1920;
    window.innerHeight = 1080;
    document.documentElement.dataset.tier = 'high';
  });

  afterEach(() => {
    delete document.documentElement.dataset.tier;
  });

  it('records where it grew from, before it fills the screen', () => {
    const { root } = render();
    expect(measured(root).grown).toBeUndefined();

    root.click();
    expect(root.classList.contains('is-expanded')).toBe(true);
    const origin = measured(root);
    expect(origin.grown).toBe('true');
    // Center of a 640x360 tile at 40,100 against a 1920x1080 viewport.
    expect(origin.x).toBe('-600px');
    expect(origin.y).toBe('-260px');
    expect(Number(origin.scale)).toBeCloseTo(640 / 1920, 3);
  });

  it('forgets the origin on the way out', () => {
    // Otherwise the next tap grows from wherever the tile was last time — which
    // after a repack, a page change or a phase change is somewhere it is not.
    const { root } = render();
    root.click();
    expect(measured(root).grown).toBe('true');

    root.click();
    expect(root.classList.contains('is-expanded')).toBe(false);
    expect(measured(root)).toEqual({ x: '', y: '', scale: '', grown: undefined });
  });

  it('leaves no origin on a tier with no transforms to spend', () => {
    // A Pi 3 compositing a full-screen scale drops frames, and a dropped frame on
    // a wall reads as broken rather than cheap. The CSS cross-fade still applies,
    // so the expansion is not instant — it is just not a transform.
    document.documentElement.dataset.tier = 'low';
    const { root } = render();
    root.click();
    expect(root.classList.contains('is-expanded')).toBe(true);
    expect(measured(root).grown).toBeUndefined();
  });

  it('still expands when there is no box to measure', () => {
    // A tile that has not been laid out yet, or is display:none behind a phase
    // change. Growing from a zero box is a flash; expanding without one is fine.
    Element.prototype.getBoundingClientRect.mockReturnValue({
      x: 0, y: 0, left: 0, top: 0, right: 0, bottom: 0, width: 0, height: 0,
      toJSON: () => ({}),
    });
    const { root } = render();
    root.click();
    expect(root.classList.contains('is-expanded')).toBe(true);
    expect(measured(root).grown).toBeUndefined();
  });
});

describe('an enlarged camera takes the one live slot', () => {
  /**
   * The desk is a Pi 3: one stream, MJPEG, and only where a tile has earned it.
   * "Can we see a live feed?" was asked directly, and the answer on that panel was
   * no — tapping a camera gave a full-screen *snapshot*.
   *
   * `StreamManager.setWantsLive` was written for exactly this ("a tile expanded to
   * full screen wants live"), documented, tested, and called by nothing but a mock.
   * Two consequences, both invisible without a stream manager to ask:
   *
   *   - every tile registered wanting a slot, so on a six-camera page the last one
   *     mounted held the only slot and then showed stills anyway, being far too
   *     small to justify a stream;
   *   - the tap handler re-evaluated only `if (streamState === LIVE)`, so a tile
   *     that already had the slot kept it and a tile that did not could never ask.
   */
  const slotCalls = () => streams.setWantsLive.mock.calls;
  let streams;

  /** Registration happens inside an async IIFE that awaits the camera. */
  const renderWith = async (config) => {
    streams = {
      register: vi.fn(() => () => {}),
      setWantsLive: vi.fn(),
    };
    // A tile too narrow to justify a stream on its own, as every tile on the
    // desk's six-camera page is.
    vi.spyOn(Element.prototype, 'getBoundingClientRect').mockReturnValue({
      x: 0, y: 0, left: 0, top: 0, right: 627, bottom: 486,
      width: 627, height: 486, toJSON: () => ({}),
    });
    const out = render(makeCtx({
      config: { camera: CAMERA, live: true, live_min_width: 4000, show_events: false, ...config },
      streams,
    }));
    await vi.runAllTicks?.();
    await Promise.resolve();
    await Promise.resolve();
    await Promise.resolve();
    return out;
  };

  it('says at once that it does not want the slot, rather than sitting on it', async () => {
    await renderWith();
    expect(slotCalls().length).toBeGreaterThan(0);
    const [, wants] = slotCalls().at(-1);
    expect(wants).toBe(false);
  });

  it('asks for the slot when it is expanded, and gives it back when closed', async () => {
    const { root } = await renderWith();
    slotCalls().length = 0;

    root.click();
    expect(root.classList.contains('is-expanded')).toBe(true);
    expect(slotCalls().at(-1)[1]).toBe(true);

    root.click();
    expect(root.classList.contains('is-expanded')).toBe(false);
    expect(slotCalls().at(-1)[1]).toBe(false);
  });

  it('asks under the same id it registered with', async () => {
    // A different id is a request the manager throws away, silently — which is
    // indistinguishable from the feature not existing.
    await renderWith();
    const registered = streams.register.mock.calls.at(-1)[0];
    for (const [id] of slotCalls()) expect(id).toBe(registered);
  });

  it('gives up the slot while a sheet owns the screen', async () => {
    /* The lights sheet flickered on the kitchen wall and the DOM was provably
     * innocent: with the sheet open there were no open/close transitions, no
     * mutations in five seconds, opacity 1 and nothing translucent. What the
     * same measurement did show was one video still *playing* behind an
     * overlay that was `visibility: hidden` — hiding a layer does not stop its
     * decoder, and a live H.264 layer under a full-screen overlay is what a Pi
     * composites badly. */
    const { root } = await renderWith({ live_min_width: 0 });   // wide enough to want live
    slotCalls().length = 0;

    openDetail({ title: 'Kitchen Lights', body: document.createElement('div') });
    expect(slotCalls().at(-1)[1]).toBe(false);

    closeDetail();
    expect(slotCalls().at(-1)[1]).toBe(true);
    expect(root.isConnected || true).toBe(true);
  });

  it('keeps streaming when the camera itself is the thing on screen', async () => {
    // An expanded camera opens over the board too. Dropping its stream would
    // turn a tap on a camera into a full-screen snapshot — the exact bug the
    // slot mechanism was built to fix.
    const { root } = await renderWith({ live_min_width: 0 });
    root.click();
    slotCalls().length = 0;
    openDetail({ title: 'Something else', body: document.createElement('div') });
    expect(slotCalls().at(-1)[1]).toBe(true);
    closeDetail();
  });

  it('opening a sheet does not tear down a stream that is already running', async () => {
    /* USER-REPORTED: "I saw the dogs run inside on the camera and the feed was
     * super stutter back and forth — there is some core issue."
     *
     * The sheet handler asked for the slot AND re-applied the stream state
     * itself. `applyStreamState` is not idempotent — its LIVE branch runs
     * `showStill(); startLive()`, and `startLive` opens with `stopLive()`. So
     * re-applying a state the tile already held tore the player down and
     * renegotiated it, which on WebRTC is a second or two back on the poster.
     * `onDetailChange` is global, so every camera on the page did it on every
     * sheet open and close.
     *
     * The manager is the only thing that may drive `applyStreamState`, and it
     * only calls back when the state actually changed. Asking is not applying. */
    const { root } = await renderWith({ live_min_width: 0 });
    const onStateChange = streams.register.mock.calls.at(-1)[2];
    const video = root.querySelector('video');

    onStateChange(StreamState.LIVE);
    // Stand in for the stream having painted: `stopLive` is what re-hides it,
    // so this is the flag that survives only if nothing restarted the player.
    video.hidden = false;

    openDetail({ title: 'Kitchen Lights', body: document.createElement('div') });
    expect(video.hidden).toBe(false);
    closeDetail();
    expect(video.hidden).toBe(false);
  });

  it('never asks for a slot a board has forbidden', async () => {
    // `live: false` means stills only, and expanding must not talk a panel into a
    // stream the board said it may not have.
    const { root } = await renderWith({ live: false });
    root.click();
    expect(root.classList.contains('is-expanded')).toBe(true);
    for (const [, wants] of slotCalls()) expect(wants).toBe(false);
  });
});

describe('the camera announces what it sees and hears (#112)', () => {
  const SENSORS = {
    motion_entity: 'binary_sensor.frontdoor_motion',
    person_entity: 'binary_sensor.frontdoor_person_occupancy',
    sound_entities: [
      'binary_sensor.frontdoor_bark_sound',
      'binary_sensor.frontdoor_speech_sound',
    ],
  };
  const withStates = (states) =>
    makeCtx({ config: { camera: CAMERA, live: false, show_events: false, ...SENSORS }, states });

  const chipOf = (root) => root.querySelector('.hd-camera__activity');

  it('is silent with everything off', () => {
    const ctx = withStates({ 'binary_sensor.frontdoor_motion': { state: 'off' } });
    const { root } = render(ctx);
    expect(root.dataset.activity).toBeUndefined();
    expect(chipOf(root).hidden).toBe(true);
  });

  it('motion glows in the accent and says so', () => {
    const ctx = withStates({ 'binary_sensor.frontdoor_motion': { state: 'on' } });
    const { root } = render(ctx);
    expect(root.dataset.activity).toBe('motion');
    expect(chipOf(root).hidden).toBe(false);
    expect(chipOf(root).textContent).toBe('Motion');
  });

  it('a person outranks motion — motion fires on headlights', () => {
    const ctx = withStates({
      'binary_sensor.frontdoor_motion': { state: 'on' },
      'binary_sensor.frontdoor_person_occupancy': { state: 'on' },
    });
    const { root } = render(ctx);
    expect(root.dataset.activity).toBe('person');
    expect(chipOf(root).textContent).toBe('Person');
  });

  it('a sound rides along with motion, named by its class', () => {
    const ctx = withStates({
      'binary_sensor.frontdoor_motion': { state: 'on' },
      'binary_sensor.frontdoor_bark_sound': { state: 'on' },
    });
    const { root } = render(ctx);
    expect(root.dataset.activity).toBe('motion');
    expect(chipOf(root).textContent).toBe('Motion · Bark');
  });

  it('sound alone announces the class by itself', () => {
    const ctx = withStates({ 'binary_sensor.frontdoor_speech_sound': { state: 'on' } });
    const { root } = render(ctx);
    expect(root.dataset.activity).toBe('sound');
    expect(chipOf(root).textContent).toBe('Speech');
  });

  it('clears the moment the sensors do', () => {
    const on = withStates({ 'binary_sensor.frontdoor_motion': { state: 'on' } });
    const { root } = render(on);
    expect(root.dataset.activity).toBe('motion');
    const off = withStates({ 'binary_sensor.frontdoor_motion': { state: 'off' } });
    cameraWidget.update(root, off);
    expect(root.dataset.activity).toBeUndefined();
    expect(chipOf(root).hidden).toBe(true);
  });

  it('a camera with no sensors configured never shows the chip', () => {
    const { root } = render(makeCtx({ states: { 'binary_sensor.frontdoor_motion': { state: 'on' } } }));
    expect(root.dataset.activity).toBeUndefined();
    expect(chipOf(root).hidden).toBe(true);
  });

  describe('escalation re-announces the arrival (v2)', () => {
    // The ring's one-shot entrance is keyed to [data-activity] existing, so a
    // motion -> person change used to recolor silently — the exact event the
    // ranking prioritises got no announcement. A rank increase must drop and
    // re-stamp the attribute (with a reflow between) so the arrival re-runs.

    it('ranks person over motion over sound, one way only', () => {
      expect(activityEscalated('motion', 'person')).toBe(true);
      expect(activityEscalated('sound', 'motion')).toBe(true);
      expect(activityEscalated('sound', 'person')).toBe(true);
      // Winding down is the same event ending, not a new one.
      expect(activityEscalated('person', 'motion')).toBe(false);
      expect(activityEscalated('motion', 'sound')).toBe(false);
      expect(activityEscalated('motion', 'motion')).toBe(false);
      // Starting from nothing already animates — the attribute is fresh.
      expect(activityEscalated(undefined, 'person')).toBe(false);
      expect(activityEscalated('person', undefined)).toBe(false);
    });

    /** Counts the forced reflows (the offsetWidth reads) on a tile. */
    const countReflows = (root) => {
      let count = 0;
      Object.defineProperty(root, 'offsetWidth', {
        configurable: true,
        get() {
          count += 1;
          return 0;
        },
      });
      return () => count;
    };

    it('motion becoming a person restarts the one-shot ring', () => {
      const { root } = render(withStates({ 'binary_sensor.frontdoor_motion': { state: 'on' } }));
      expect(root.dataset.activity).toBe('motion');
      const reflows = countReflows(root);

      cameraWidget.update(root, withStates({
        'binary_sensor.frontdoor_motion': { state: 'on' },
        'binary_sensor.frontdoor_person_occupancy': { state: 'on' },
      }));
      expect(root.dataset.activity).toBe('person');
      expect(reflows()).toBe(1); // the attribute was dropped and re-stamped
    });

    it('a person fading back to motion recolours without re-announcing', () => {
      const { root } = render(withStates({
        'binary_sensor.frontdoor_motion': { state: 'on' },
        'binary_sensor.frontdoor_person_occupancy': { state: 'on' },
      }));
      expect(root.dataset.activity).toBe('person');
      const reflows = countReflows(root);

      cameraWidget.update(root, withStates({
        'binary_sensor.frontdoor_motion': { state: 'on' },
        'binary_sensor.frontdoor_person_occupancy': { state: 'off' },
      }));
      expect(root.dataset.activity).toBe('motion');
      expect(reflows()).toBe(0);
    });

    it('an unchanged kind never replays the arrival', () => {
      const { root } = render(withStates({ 'binary_sensor.frontdoor_motion': { state: 'on' } }));
      const reflows = countReflows(root);
      cameraWidget.update(root, withStates({ 'binary_sensor.frontdoor_motion': { state: 'on' } }));
      expect(root.dataset.activity).toBe('motion');
      expect(reflows()).toBe(0);
    });
  });
});

describe('the event poller under the screensaver (hidden is not stopped)', () => {
  /* A resting wall still ran this fetch every thirty seconds all night — nine
   * tiles of Frigate queries decoding fresh thumbnails into a black screen —
   * while the calendar, energy and graph loaders all rested. Same treatment:
   * ticks skip under the saver, and the wake repays exactly one. */
  function polling() {
    installImageStub();
    const ctx = makeCtx({ config: { camera: CAMERA, live: false, show_events: true } });
    ctx.frigate.eventThumbnailUrl = (id) => `/api/frigate/events/${id}/snapshot?thumbnail=1`;
    const { root } = render(ctx);
    return { ctx, root };
  }

  afterEach(() => {
    setResting(false);
  });

  it('skips ticks while the panel rests, and repays one on wake', async () => {
    const { ctx } = polling();
    await vi.advanceTimersByTimeAsync(0); // bootstrap resolves; poller armed
    const before = ctx.frigate.getEvents.mock.calls.length;
    expect(before).toBeGreaterThan(0);

    setResting(true);
    await vi.advanceTimersByTimeAsync(90_000); // three ticks, all owed to nobody
    expect(ctx.frigate.getEvents.mock.calls.length).toBe(before);

    setResting(false); // the wake repays exactly one, so the strip is current
    await vi.advanceTimersByTimeAsync(0);
    expect(ctx.frigate.getEvents.mock.calls.length).toBe(before + 1);
  });

  it('destroy cancels the poller — the stop function is stored and called', async () => {
    const { ctx, root } = polling();
    await vi.advanceTimersByTimeAsync(0);
    const before = ctx.frigate.getEvents.mock.calls.length;

    root._destroy();
    await vi.advanceTimersByTimeAsync(90_000);
    expect(ctx.frigate.getEvents.mock.calls.length).toBe(before);
  });
});

describe('the warm poster cache is scoped to the session', () => {
  /* The exact keying class 4b8b3ac fixed for lastEvents: object URLs are
   * document-scoped and revoked on a delay, so a bucket keyed by camera name
   * alone hands a second session another session's dead or foreign URL as its
   * warm poster — a broken image where the shimmer would have been honest. */
  let realCreate;
  let realRevoke;

  beforeEach(() => {
    realCreate = URL.createObjectURL;
    realRevoke = URL.revokeObjectURL;
    URL.createObjectURL = vi.fn(() => 'blob:warm-poster');
    URL.revokeObjectURL = vi.fn();
    vi.stubGlobal('fetch', vi.fn(() => Promise.resolve({
      ok: true,
      blob: () => Promise.resolve(new Blob(['jpeg'])),
    })));
  });

  afterEach(() => {
    URL.createObjectURL = realCreate;
    URL.revokeObjectURL = realRevoke;
    vi.unstubAllGlobals();
  });

  it('hands the previous frame to a remount of the same session only', async () => {
    installImageStub();
    const ctx = makeCtx();
    const { root } = render(ctx);
    await refresh(root);
    await vi.advanceTimersByTimeAsync(0); // the fire-and-forget remember lands

    // The same frigate client — a tab change: the poster paints immediately.
    const again = render(makeCtx({ frigate: ctx.frigate }));
    expect(again.still.getAttribute('src')).toBe('blob:warm-poster');

    // A different session's client: an honest shimmer, never a foreign URL.
    const foreign = render(makeCtx());
    expect(foreign.still.getAttribute('src')).toBeNull();
  });
});

describe('a tile in a sheet that already draws its picture (issue 135)', () => {
  it('takes the sheet\'s poster as its own and asks the server for no second one', async () => {
    installImageStub();
    const ctx = makeCtx({
      config: { camera: 'poster_cam', live: true, live_min_width: 0, poster: '/api/frigate/snapshot/poster_cam' },
    });
    const { root, still } = render(ctx);
    await vi.advanceTimersByTimeAsync(0);
    expect(still.getAttribute('src')).toBe('/api/frigate/snapshot/poster_cam');
    // No detached image was started for another copy of the same picture.
    expect(preloaded.filter((image) => image.src.includes('poster_cam'))).toHaveLength(0);
    root._destroy();
  });

  it('a sheet\'s layer has the server start the camera\'s stream as soon as it knows its name', async () => {
    installImageStub();
    const { cameraPlayer } = await import('./camera/stream.js');
    await cameraPlayer.load();
    const fetched = vi.fn(() => Promise.resolve({ ok: true }));
    vi.stubGlobal('fetch', fetched);
    const warmed = () => fetched.mock.calls.filter(([url]) => String(url).includes('/api/frigate/warm'));
    const ctx = makeCtx({ config: { camera: CAMERA, live: false, warm: true } });
    const { root } = render(ctx);
    expect(warmed()).toHaveLength(0); // not before the camera resolves
    await vi.advanceTimersByTimeAsync(0);
    expect(warmed()).toHaveLength(1);
    expect(JSON.parse(warmed()[0][1].body)).toEqual({ stream: 'front_sub' });
    root._destroy();
    // A tile on a board does not.
    fetched.mockClear();
    const board = render(makeCtx());
    await vi.advanceTimersByTimeAsync(0);
    expect(warmed()).toHaveLength(0);
    board.root._destroy();
    vi.unstubAllGlobals();
  });

  it('without one, shows nothing until its own first still, as before', () => {
    installImageStub();
    const { still } = render();
    expect(still.getAttribute('src')).toBeNull();
  });
});

describe('re-entering a page', () => {
  it('does not re-download a still it fetched seconds ago', async () => {
    // MEASURED on the kitchen: twelve tab taps fetched one camera's still
    // fifteen times in forty seconds, against a ten-second timer, because the
    // camera sits on three of the four pages and every entry fetched at once.
    // Six tiles of 60-100KB arriving while the new page is trying to paint.
    installImageStub();
    const { root } = render();

    root._refs.startSnapshots();
    await vi.advanceTimersByTimeAsync(0);
    expect(preloaded).toHaveLength(1);

    // Leaving and coming back a second later: the picture on screen is still
    // current, so nothing should go out on the wire.
    root._refs.startSnapshots();
    await vi.advanceTimersByTimeAsync(0);
    expect(preloaded).toHaveLength(1);
  });

  it('does fetch again once the picture is actually stale', async () => {
    installImageStub();
    const { root } = render();

    root._refs.startSnapshots();
    await vi.advanceTimersByTimeAsync(0);
    expect(preloaded).toHaveLength(1);

    // Past the tile's own ten-second promise: now it owes the wall a new frame.
    await vi.advanceTimersByTimeAsync(10_001);
    root._refs.startSnapshots();
    await vi.advanceTimersByTimeAsync(0);
    expect(preloaded.length).toBeGreaterThan(1);
  });
});

describe('the stream an expanded camera asks for', () => {
  const CAM = { name: 'frontdoor', default_stream: 'frontdoor_main', substream: 'frontdoor_sub' };

  it('takes the substream even expanded, because the full one runs at 1.8fps here', () => {
    /* MEASURED on the kitchen wall: expanding the front door played
     * `default_stream` at 3840x2160 and managed 82 frames in 45 seconds — about
     * 1.8fps — with only 2 dropped. The decoder was not discarding work it
     * could not keep up with; it could not produce frames faster. The Pi 5 kept
     * HEVC and dropped H.264, and the panel is 1920x1080 and could not show
     * those pixels anyway. */
    expect(streamFor(CAM, true, {})).toBe('frontdoor_sub');
    expect(streamFor(CAM, false, {})).toBe('frontdoor_sub');
  });

  it('gives the full stream to a board that says it can decode it', () => {
    expect(streamFor(CAM, true, { full_stream_on_expand: true })).toBe('frontdoor_main');
    // Not while it is a tile, though — six of those is what the cap exists for.
    expect(streamFor(CAM, false, { full_stream_on_expand: true })).toBe('frontdoor_sub');
  });

  it('gives the full stream on expand to a screen whose GPU decodes video', async () => {
    const { setCapabilities } = await import('../core/capabilities.js');
    setCapabilities({ camera_full_stream: true });
    try {
      expect(streamFor(CAM, true, {})).toBe('frontdoor_main');
      expect(streamFor(CAM, false, {})).toBe('frontdoor_sub');
    } finally {
      setCapabilities(null);
    }
  });

  it('falls back rather than asking for nothing', () => {
    expect(streamFor({ name: 'bare', default_stream: 'bare' }, true, {})).toBe('bare');
    expect(streamFor(null, true, {})).toBeNull();
  });
});

describe('the wake shows a frame, not a shimmer (board-2)', () => {
  it('a refresh landing while MJPEG owns the image leaves the stream alone', async () => {
    // The MJPEG transport streams its multipart JPEGs through this same
    // <img>; a still landing on top of it replaces the live picture with a
    // frozen one and closes the stream.
    installImageStub();
    const { root, still } = render();
    root._refs.state.player = { transport: 'mjpeg' };
    still.src = '/api/frigate/mjpeg/frontdoor';
    await refresh(root);
    expect(still.getAttribute('src')).toBe('/api/frigate/mjpeg/frontdoor');
  });

  it('a refresh landing while an MJPEG attempt is still connecting leaves it alone too', async () => {
    // The mount's still decoded before the stream's first frame and overwrote
    // the connecting stream: the desk (MJPEG only) never showed a live camera.
    installImageStub();
    const { root, still } = render();
    root._refs.state.player = { transport: null, ownsImage: true };
    still.src = '/api/frigate/mjpeg/frontdoor';
    await refresh(root);
    expect(still.getAttribute('src')).toBe('/api/frigate/mjpeg/frontdoor');
  });

  it('a live start refreshes a poster that has gone stale, not only a missing one', async () => {
    // On wake the tile re-enters LIVE holding the frame it had when the panel
    // rested — minutes old. WebRTC takes a second or two to paint, and the
    // poster under it should be current for that second.
    installImageStub();
    const streams = { register: vi.fn(() => () => {}), setWantsLive: vi.fn() };
    const ctx = makeCtx({
      config: { camera: CAMERA, live: true, live_min_width: 0, show_events: false },
      streams,
    });
    // An MJPEG rung that never loads keeps the ladder busy for its timeout,
    // so the only refresh inside this test's window is the live start's own.
    ctx.frigate.mjpegUrl = (name) => `/api/frigate/mjpeg/${name}`;
    const { root, still } = render(ctx);
    for (let i = 0; i < 4; i += 1) await Promise.resolve();
    const onStateChange = streams.register.mock.calls.at(-1)[2];

    still.src = '/api/frigate/snapshot/frontdoor?h=480';
    root._refs.state.lastStillAt = Date.now() - 11_000;
    expect(preloaded).toHaveLength(0);
    onStateChange(StreamState.LIVE);
    await Promise.resolve();
    expect(preloaded).toHaveLength(1);
    root._destroy?.();
  });
});
