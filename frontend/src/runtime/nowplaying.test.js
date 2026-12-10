/**
 * The now-playing dock.
 *
 * Two things carry it. It has to pick *one* player out of a house full of them,
 * stably — a bar that swaps between two idle speakers on every state batch is a
 * flicker nobody can explain. And it has to make room for itself, because a
 * fixed bar over a fixed grid covers the bottom row of tiles.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { _resetIgnored, loadIgnored, withoutIgnored } from '../core/ignored.js';
import { setResting } from '../core/rest.js';
import { _resetMusicMode, setMusicMode } from '../core/music-mode.js';
import { _resetProgressLoop } from '../core/progress.js';
import { setWatching } from '../core/watching.js';
import { isMusic } from '../core/playing.js';
import { chooseActive, createNowPlaying, liveProgressOf, whereText } from './nowplaying.js';

function speaker(state, overrides = {}) {
  return { state, attributes: { friendly_name: 'Speaker', ...overrides } };
}

describe('choosing which player the bar is about', () => {
  it('says nothing when nothing is playing', () => {
    expect(chooseActive({ 'media_player.a': speaker('idle') })).toBeNull();
    expect(chooseActive({})).toBeNull();
    expect(chooseActive(undefined)).toBeNull();
  });

  it('prefers something playing over something paused', () => {
    expect(
      chooseActive({
        'media_player.a': speaker('paused'),
        'media_player.z': speaker('playing'),
      }),
    ).toBe('media_player.z');
  });

  it('keeps a paused player, so there is something to press play on', () => {
    expect(chooseActive({ 'media_player.a': speaker('paused') })).toBe('media_player.a');
  });

  it('prefers the group somebody deliberately set up', () => {
    expect(
      chooseActive({
        'media_player.a': speaker('playing'),
        'media_player.b': speaker('playing', {
          group_members: ['media_player.b', 'media_player.c'],
        }),
      }),
    ).toBe('media_player.b');
  });

  it('lets the board scope pick its own room over a louder one elsewhere', () => {
    expect(
      chooseActive(
        {
          'media_player.kitchen': speaker('playing'),
          'media_player.office': speaker('playing'),
        },
        { preferred: ['media_player.office'] },
      ),
    ).toBe('media_player.office');
  });

  it('still finds the office when it is playing as part of a group', () => {
    expect(
      chooseActive(
        {
          'media_player.kitchen': speaker('playing', {
            group_members: ['media_player.kitchen', 'media_player.office'],
          }),
        },
        { preferred: ['media_player.office'] },
      ),
    ).toBe('media_player.kitchen');
  });

  it('never blanks the bar just because the scope is silent', () => {
    /* Reported from the office: music playing, the status strip reading
     * "4 playing", and no bar at all — so no pause, no volume, no title. The
     * board was scoped to one speaker and the music had started on another, and
     * the scope filter returned null rather than falling back. A scope may
     * decide *which* player the bar is about; it must never decide that there
     * is no bar while the house is audibly playing something. */
    expect(
      chooseActive(
        { 'media_player.kitchen': speaker('playing') },
        { preferred: ['media_player.office'] },
      ),
    ).toBe('media_player.kitchen');
  });

  it('a paused speaker outside the scope does not hold the bar', () => {
    /* The fallback exists for music that is AUDIBLE with no control surface.
     * A paused record in the office is not audible, and with the paused
     * allowance applied to the whole house it held a "paused" bar on every
     * wall for as long as nobody pressed stop there. */
    expect(
      chooseActive(
        {
          'media_player.office': speaker('paused'),
          'media_player.kitchen': speaker('idle'),
        },
        { preferred: ['media_player.kitchen'] },
      ),
    ).toBeNull();
  });

  it('a playing speaker outside the scope still gets the bar, over a paused one', () => {
    expect(
      chooseActive(
        {
          'media_player.office': speaker('paused'),
          'media_player.bedroom': speaker('playing'),
          'media_player.kitchen': speaker('idle'),
        },
        { preferred: ['media_player.kitchen'] },
      ),
    ).toBe('media_player.bedroom');
  });

  it('prefers a merely paused scoped player over a playing one elsewhere', () => {
    // The fallback is for an *empty-handed* scope. A paused speaker in your own
    // room is still your room, and pressing play on it is the likelier intent.
    expect(
      chooseActive(
        {
          'media_player.kitchen': speaker('playing'),
          'media_player.office': speaker('paused'),
        },
        { preferred: ['media_player.office'] },
      ),
    ).toBe('media_player.office');
  });

  it('is stable when two players are otherwise equal', () => {
    // Without a tiebreak the bar swaps on every state batch.
    const states = {
      'media_player.z': speaker('playing'),
      'media_player.a': speaker('playing'),
    };
    expect(chooseActive(states)).toBe('media_player.a');
    expect(chooseActive({ ...states })).toBe('media_player.a');
  });

  it('ignores everything that is not a media player', () => {
    expect(chooseActive({ 'light.a': { state: 'playing' } })).toBeNull();
  });
});

describe('saying where it is playing', () => {
  it('names the room when it is alone', () => {
    expect(
      whereText('media_player.kitchen', {
        'media_player.kitchen': speaker('playing', { friendly_name: 'Kitchen' }),
      }),
    ).toBe('Kitchen');
  });

  it('names two rooms and counts them', () => {
    const states = {
      'media_player.kitchen': speaker('playing', {
        friendly_name: 'Kitchen',
        group_members: ['media_player.kitchen', 'media_player.living'],
      }),
      'media_player.living': speaker('playing', { friendly_name: 'Living' }),
    };
    expect(whereText('media_player.kitchen', states)).toBe('Kitchen + Living · 2 rooms');
  });

  it('does not try to name a whole house', () => {
    const members = ['a', 'b', 'c', 'd'].map((n) => `media_player.${n}`);
    const states = Object.fromEntries(
      members.map((id) => [id, speaker('playing', { friendly_name: id.slice(13), group_members: members })]),
    );
    expect(whereText('media_player.a', states)).toBe('a + b +2 · 4 rooms');
  });

  it('isolates a right-to-left room name from the count beside it', () => {
    const states = {
      'media_player.kitchen': speaker('playing', {
        friendly_name: 'Kitchen',
        group_members: ['media_player.kitchen', 'media_player.salon'],
      }),
      'media_player.salon': speaker('playing', { friendly_name: 'غرفة المعيشة 2' }),
    };
    expect(whereText('media_player.kitchen', states)).toBe('Kitchen + \u2068غرفة المعيشة 2\u2069 · 2 rooms');
  });
});

describe('the bar', () => {
  let root;
  let callService;
  let dock;

  beforeEach(() => {
    document.body.replaceChildren();
    root = document.createElement('div');
    root.className = 'hd-root';
    document.body.append(root);
    callService = vi.fn(() => Promise.resolve());
    dock = createNowPlaying({ root, callService, onOpen: vi.fn(), notify: vi.fn() });
    root.append(dock.root);
  });

  it('stays out of the way when nothing is playing', () => {
    dock.update({ 'media_player.a': speaker('idle') });
    expect(dock.root.hidden).toBe(true);
    // And the canvas keeps its full height, rather than padding for a bar that
    // is not there.
    expect(root.classList.contains('has-dock')).toBe(false);
  });

  it('appears and makes room for itself when something starts', () => {
    dock.update({ 'media_player.a': speaker('playing', { media_title: 'Birdland' }) });
    expect(dock.root.hidden).toBe(false);
    expect(root.classList.contains('has-dock')).toBe(true);
    expect(dock.root.querySelector('.hd-dock__text b').textContent).toBe('Birdland');
  });

  describe('making room for itself', () => {
    // The sizing itself is the renderer's — see renderer.test.js. What the bar
    // owes is the *signal*, and owes it only on a change: firing on every
    // state batch would relayout the whole panel every time a track ticks a
    // second forward.
    it('says so when it appears, and when it goes', () => {
      const onDockChange = vi.fn();
      const bar = createNowPlaying({
        root, callService, onOpen: vi.fn(), notify: vi.fn(), onDockChange,
      });
      root.append(bar.root);

      bar.update({ 'media_player.a': speaker('playing') });
      expect(onDockChange).toHaveBeenCalledWith(true);

      bar.update({ 'media_player.a': speaker('idle') });
      expect(onDockChange).toHaveBeenLastCalledWith(false);
      expect(onDockChange).toHaveBeenCalledTimes(2);
    });

    it('does not relayout the panel on every tick of a song', () => {
      const onDockChange = vi.fn();
      const bar = createNowPlaying({
        root, callService, onOpen: vi.fn(), notify: vi.fn(), onDockChange,
      });
      root.append(bar.root);

      for (let i = 0; i < 20; i += 1) {
        bar.update({ 'media_player.a': speaker('playing', { media_position: i }) });
      }
      expect(onDockChange).toHaveBeenCalledTimes(1);
    });
  });

  it('falls back to the speaker name when there is no track title', () => {
    dock.update({ 'media_player.a': speaker('playing', { friendly_name: 'Kitchen' }) });
    expect(dock.root.querySelector('.hd-dock__text b').textContent).toBe('Kitchen');
  });

  /* REQUESTED, twice: "The bar at the bottom shouldn't be there maybe you can
   * show if something is playing lightly at the bottom etc like progress and
   * where and what or something not the normal play bar etc."
   *
   * So: no transport on the board. What it shows was always right — what,
   * where, how far through — and the full-height accent play button on every
   * page of every board was what made it a play bar. */
  /* REVERSED 2 Aug 2026. This asserted the bar carried no transport at all.
   *
   * The request it came from was about the v1 bar's bulk — "not the normal play
   * bar" — and I implemented it as removing every control, which left the bar a
   * status line you had to open a screen to act on. Reported back plainly:
   * "no play pause stop or volumn no album art... it was supposed to be a play
   * bar, when things are playing?"
   *
   * So the controls return as icon buttons on the line. What made it a play bar
   * was the full-height accent slab, not the existence of pause. */
  it('carries a transport, because a bar you cannot pause is not a play bar', () => {
    dock.update({ 'media_player.a': speaker('playing') });
    const buttons = [...dock.root.querySelectorAll('.hd-dock__transport button:not([hidden])')];
    expect(buttons.map((node) => node.getAttribute('aria-label'))).toEqual([
      'Previous track', 'Pause', 'Next track',
    ]);
    // Volume rides the transport as one relative slider now, not +/- steps.
    expect(dock.root.querySelector('.hd-dock__vol[role="slider"]')).not.toBeNull();
  });

  /* The shape below is the wire's, not a convenience: connection.js
   * destructures exactly `{ target, serviceData }` and discards everything
   * else. This test used to assert a flat `{ entity_id }` — enshrining the
   * bug, because that payload went out as `target: {}` and every transport
   * tap was a no-op the promise still resolved for. */
  it('presses play/pause on the player the bar is actually about', () => {
    dock.update({ 'media_player.a': speaker('playing') });
    dock.root.querySelector('.hd-dock__play').click();
    expect(callService).toHaveBeenCalledWith('media_player', 'media_play_pause', {
      target: { entity_id: 'media_player.a' },
      serviceData: {},
    });
  });

  it('does not open the player when a transport button is pressed', () => {
    // The line opens the detail screen and the buttons sit on top of it. Without
    // stopPropagation every pause would also throw a full-screen player over the
    // board — the control working *and* being wrong.
    const onOpen = vi.fn();
    const bar = createNowPlaying({ root, callService, onOpen, notify: vi.fn() });
    root.append(bar.root);
    bar.update({ 'media_player.a': speaker('playing') });
    bar.root.querySelector('.hd-dock__play').click();
    expect(callService).toHaveBeenCalled();
    expect(onOpen).not.toHaveBeenCalled();
  });

  it('shows play on a paused player and pause on a playing one', () => {
    // The glyph is the state. A pause icon over a stopped player is the kind of
    // wrong that makes someone press twice and stop the music they just started.
    dock.update({ 'media_player.a': speaker('playing') });
    expect(dock.root.querySelector('.hd-dock__play').getAttribute('aria-label')).toBe('Pause');
    dock.update({ 'media_player.a': speaker('paused') });
    expect(dock.root.querySelector('.hd-dock__play').getAttribute('aria-label')).toBe('Play');
  });

  it('moves the group volume relatively, one call per landing value', () => {
    /* Two rooms at 20% and 60% average 40. A keyboard step asks for 41; both
     * rooms move +1 — 21 and 61 — rather than being flattened to one value.
     * The same arithmetic as every group control (core/levels.js). */
    dock.update({
      'media_player.a': speaker('playing', {
        volume_level: 0.2,
        group_members: ['media_player.a', 'media_player.b'],
      }),
      'media_player.b': speaker('playing', { volume_level: 0.6 }),
    });
    const slider = dock.root.querySelector('.hd-dock__vol');
    expect(slider.getAttribute('aria-valuenow')).toBe('40');
    slider.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true }));
    const volumeCalls = callService.mock.calls.filter(([, service]) => service === 'volume_set');
    expect(volumeCalls).toEqual([
      ['media_player', 'volume_set', {
        target: { entity_id: ['media_player.a'] },
        serviceData: { volume_level: 0.21 },
      }],
      ['media_player', 'volume_set', {
        target: { entity_id: ['media_player.b'] },
        serviceData: { volume_level: 0.61 },
      }],
    ]);
  });

  it('hides the volume slider when no player in the group reports one', () => {
    dock.update({ 'media_player.a': speaker('playing') });
    expect(dock.root.querySelector('.hd-dock__vol').hidden).toBe(true);
  });

  it('still says what is playing, and that a tap opens the player', () => {
    // The transport used to carry this for a screen reader. With it gone the
    // line has to, so it names the track and the verb.
    dock.update({ 'media_player.a': speaker('playing') });
    const label = dock.root.querySelector('.hd-dock__open').getAttribute('aria-label');
    expect(label).toMatch(/playing/i);
    expect(label).toMatch(/open/i);

    dock.update({ 'media_player.a': speaker('paused') });
    expect(dock.root.querySelector('.hd-dock__open').getAttribute('aria-label'))
      .toMatch(/paused/i);
  });

  it('commands nothing at all — the player is where playback is worked', () => {
    const onOpen = vi.fn();
    const bar = createNowPlaying({ root, callService, onOpen, notify: vi.fn() });
    bar.update({ 'media_player.a': speaker('playing') });
    bar.root.querySelector('.hd-dock__open').click();
    // The tap goes to the player, and nothing is sent on the board's behalf.
    expect(onOpen).toHaveBeenCalledWith('media_player.a');
    expect(callService).not.toHaveBeenCalled();
  });

  it('opens the detail screen when the bar itself is pressed', () => {
    const onOpen = vi.fn();
    const bar = createNowPlaying({ root, callService, onOpen, notify: vi.fn() });
    bar.update({ 'media_player.a': speaker('playing') });
    bar.root.querySelector('.hd-dock__open').click();
    expect(onOpen).toHaveBeenCalledWith('media_player.a');
  });

  it('hides the progress bar for a stream with no length', () => {
    dock.update({ 'media_player.a': speaker('playing') });
    expect(dock.root.querySelector('.hd-dock__bar').hidden).toBe(true);

    dock.update({
      'media_player.a': speaker('playing', { media_duration: 300, media_position: 150 }),
    });
    const bar = dock.root.querySelector('.hd-dock__bar');
    expect(bar.hidden).toBe(false);
    // scaleX rather than width: the stylesheet glides it on the compositor.
    // The position runs on from the speaker's update on the real clock, so a
    // busy machine adds a few ms: about half way, not an exact string.
    const m = /^scaleX\(([\d.]+)\)$/.exec(bar.querySelector('i').style.transform);
    expect(m).not.toBeNull();
    expect(Number(m[1])).toBeCloseTo(0.5, 2);
  });

  it('shows a speaker glyph rather than a broken image with no artwork', () => {
    dock.update({ 'media_player.a': speaker('playing') });
    const art = dock.root.querySelector('.hd-dock__art');
    expect(art.classList.contains('is-empty')).toBe(true);
    expect(art.querySelector('svg')).not.toBeNull();
  });

  it('writes nothing to the line on a state batch with no media-relevant change', () => {
    /* `update` runs on every 50ms state batch. A batch that changes nothing the
     * line shows — the common case while a song plays, where only the position
     * moves — must produce no DOM write here: the title/where text is left
     * alone and the play-icon SVG is not remounted. The progress fill is
     * exempt: it is a compositor-only scaleX, not a line write. */
    const track = (over = {}) => ({
      'media_player.a': speaker('playing', {
        media_title: 'Birdland',
        media_duration: 100,
        media_position: 10,
        media_position_updated_at: new Date().toISOString(),
        ...over,
      }),
    });
    dock.update(track());

    const titleEl = dock.root.querySelector('.hd-dock__text b');
    const whereEl = dock.root.querySelector('.hd-dock__text span');
    const iconBefore = dock.root.querySelector('.hd-dock__play svg');
    expect(iconBefore).not.toBeNull();

    // Count every textContent write to the two text nodes.
    const proto = Object.getOwnPropertyDescriptor(Node.prototype, 'textContent');
    const writes = new Map([[titleEl, 0], [whereEl, 0]]);
    for (const node of writes.keys()) {
      Object.defineProperty(node, 'textContent', {
        configurable: true,
        get() { return proto.get.call(this); },
        set(value) { writes.set(node, writes.get(node) + 1); proto.set.call(this, value); },
      });
    }

    // A second batch: the position ticks (compositor-only), nothing else moves.
    dock.update(track({ media_position: 11 }));

    expect(writes.get(titleEl), 'the title was rewritten').toBe(0);
    expect(writes.get(whereEl), 'the where line was rewritten').toBe(0);
    // The play icon is the same node — not torn down and remounted.
    expect(dock.root.querySelector('.hd-dock__play svg')).toBe(iconBefore);

    for (const node of writes.keys()) delete node.textContent;
  });

  describe('the album art', () => {
    /* HA emits `entity_picture` relative to the HASS host —
     * `/api/media_player_proxy/…?token=…` — which resolves against the panel's
     * own backend and 404s (curl-verified). The attribute being truthy removed
     * the glyph, and a CSS background that fails paints nothing and says
     * nothing: an empty square on every dock in the house. So the URL goes
     * through the backend's picture proxy, and the glyph holds the frame until
     * a probe proves the bytes actually answer. */
    let probes;

    beforeEach(() => {
      probes = [];
      vi.stubGlobal('Image', class {
        constructor() { probes.push(this); }
      });
    });
    afterEach(() => vi.unstubAllGlobals());

    const withArt = (picture) => ({
      'media_player.a': speaker('playing', { entity_picture: picture }),
    });
    const art = () => dock.root.querySelector('.hd-dock__art');

    it('asks the backend proxy, and keeps the glyph until the image answers', () => {
      dock.update(withArt('/api/media_player_proxy/media_player.a?token=abc'));

      // Unproven yet: the glyph stays, and nothing is painted behind it.
      expect(art().classList.contains('is-empty')).toBe(true);
      expect(art().querySelector('svg')).not.toBeNull();
      expect(art().style.backgroundImage).toBe('');

      expect(probes).toHaveLength(1);
      expect(probes[0].src).toBe(
        '/api/ha/picture?entity_id=media_player.a&v='
          + encodeURIComponent('/api/media_player_proxy/media_player.a?token=abc'),
      );

      probes[0].onload();
      expect(art().classList.contains('is-empty')).toBe(false);
      expect(art().querySelector('svg')).toBeNull();
      expect(art().style.backgroundImage).toContain('/api/ha/picture?entity_id=media_player.a');
    });

    it('a dead URL degrades to the glyph, never to an empty square', () => {
      dock.update(withArt('/art/missing.jpg'));
      // The probe never loads — a 404 fires no onload — and nothing changes.
      expect(art().classList.contains('is-empty')).toBe(true);
      expect(art().querySelector('svg')).not.toBeNull();
      expect(art().style.backgroundImage).toBe('');
    });

    it('does not re-probe or flash the glyph on every state batch', () => {
      // State batches arrive once a second while music plays; the memo is what
      // keeps the painted art painted between them.
      dock.update(withArt('/art/a.jpg'));
      probes[0].onload();
      dock.update(withArt('/art/a.jpg'));
      expect(probes).toHaveLength(1);
      expect(art().classList.contains('is-empty')).toBe(false);
    });

    it('swaps one cover for the next without ever blanking to the glyph between them', () => {
      /* The flash the Pi5 prolongs. The old paint blanked the square to the
       * speaker glyph on *every* URL change and only swapped the new cover in
       * on load — an empty→cover gap at every track boundary. Decode-then-swap:
       * the cover that is up stays up while the next decodes off-screen, and the
       * art is never emptied between two good covers. */
      dock.update(withArt('/art/a.jpg'));
      probes[0].onload();
      expect(art().style.backgroundImage).toContain(encodeURIComponent('/art/a.jpg'));
      expect(art().classList.contains('is-empty')).toBe(false);

      // The track changes. Cover a must hold the square — no is-empty, no glyph,
      // no emptied background — while cover b loads.
      dock.update(withArt('/art/b.jpg'));
      expect(art().classList.contains('is-empty'), 'blanked to the glyph mid-swap').toBe(false);
      expect(art().querySelector('svg'), 'glyph mounted mid-swap').toBeNull();
      expect(art().style.backgroundImage).toContain(encodeURIComponent('/art/a.jpg'));
      expect(probes).toHaveLength(2);

      // Only once b has answered does the visible art change — straight from a
      // to b, in one assignment, with no blank frame in between.
      probes[1].onload();
      expect(art().style.backgroundImage).toContain(encodeURIComponent('/art/b.jpg'));
      expect(art().classList.contains('is-empty')).toBe(false);
    });

    it('falls back to the glyph when a fresh cover fails, rather than keeping the last one', () => {
      // A load that actually fails is the one time a cover is torn down: the
      // track has moved on and the old art would be wrong.
      dock.update(withArt('/art/a.jpg'));
      probes[0].onload();
      dock.update(withArt('/art/gone.jpg'));
      probes[1].onerror();
      expect(art().classList.contains('is-empty')).toBe(true);
      expect(art().querySelector('svg')).not.toBeNull();
      expect(art().style.backgroundImage).toBe('');
    });

    it('a probe answering late, for art no longer wanted, paints nothing', () => {
      dock.update(withArt('/art/a.jpg'));
      const stale = probes[0];
      dock.update(withArt('/art/b.jpg'));

      stale.onload();
      expect(art().classList.contains('is-empty')).toBe(true);
      expect(art().style.backgroundImage).toBe('');

      // The track's own probe still lands its art.
      probes[1].onload();
      expect(art().style.backgroundImage).toContain(encodeURIComponent('/art/b.jpg'));
    });

    it('passes an absolute URL through untouched', () => {
      dock.update(withArt('https://i.scdn.co/image/cover'));
      expect(probes[0].src).toBe('https://i.scdn.co/image/cover');
    });
  });

  it('puts the room back when the music stops', () => {
    dock.update({ 'media_player.a': speaker('playing') });
    dock.update({ 'media_player.a': speaker('idle') });
    // The layout answer is immediate — the grid takes its row back while the
    // bar is still animating out…
    expect(root.classList.contains('has-dock')).toBe(false);
    expect(dock.docked).toBe(false);
    const dockEl = dock.root.querySelector('.hd-dock');
    expect(dockEl.classList.contains('is-leaving')).toBe(true);
    expect(dock.root.hidden).toBe(false);
    // …and the bar itself leaves when its exit finishes.
    dockEl.dispatchEvent(new Event('animationend'));
    expect(dockEl.hidden).toBe(true);
    expect(dock.root.hidden).toBe(true);
  });

  it('does nothing when pressed with nothing playing', () => {
    dock.update({});
    dock.root.querySelector('.hd-dock__open').click();
    expect(callService).not.toHaveBeenCalled();
  });
});

describe('what it refuses to notice', () => {
  it('leaves an ignored player alone', async () => {
    // Home Assistant calls a Tesla a media_player. A podcast playing in a car
    // on the driveway is not what the kitchen panel is for.
    _resetIgnored();
    await loadIgnored(() =>
      Promise.resolve({ ok: true, json: () => Promise.resolve({ entity_ids: ['media_player.car'] }) }),
    );
    expect(chooseActive({ 'media_player.car': speaker('playing') })).toBe('media_player.car');

    const root = document.createElement('div');
    const bar = createNowPlaying({ root, callService: vi.fn(), onOpen: vi.fn(), notify: vi.fn() });
    bar.update({ 'media_player.car': speaker('playing') });
    expect(bar.root.hidden).toBe(true);
    _resetIgnored();
  });

  it('still picks a speaker that is not ignored', async () => {
    _resetIgnored();
    await loadIgnored(() =>
      Promise.resolve({ ok: true, json: () => Promise.resolve({ entity_ids: ['media_player.car'] }) }),
    );
    const root = document.createElement('div');
    const bar = createNowPlaying({ root, callService: vi.fn(), onOpen: vi.fn(), notify: vi.fn() });
    bar.update({
      'media_player.car': speaker('playing'),
      'media_player.kitchen': speaker('playing', { friendly_name: 'Kitchen' }),
    });
    expect(bar.root.hidden).toBe(false);
    expect(bar.entityId).toBe('media_player.kitchen');
    _resetIgnored();
  });

  it('never lets an ignored player reach the picker', async () => {
    // `chooseActive` deliberately works on the raw map — filtering is the
    // caller's job, asserted just above on the raw call — so the guarantee the
    // auto-surfacing sites owe is that they filter *first*. Once the ignore set
    // is applied, the car's player is gone before the picker is asked, and
    // the picker can never return it.
    _resetIgnored();
    await loadIgnored(() =>
      Promise.resolve({ ok: true, json: () => Promise.resolve({ entity_ids: ['media_player.car'] }) }),
    );
    expect(chooseActive(withoutIgnored({ 'media_player.car': speaker('playing') }))).toBeNull();
    _resetIgnored();
  });
});

// --- only while playing (#95) ------------------------------------------------

describe('whether a paused speaker holds the bar up', () => {
  /**
   * Asked directly: "is there a good way where the media thing at the bottom only
   * shows if media is playing?"
   *
   * Both answers are defensible — a kitchen panel that pauses music to answer the
   * door wants the bar to still be there to press play — so it is a per-dashboard
   * setting rather than a judgment baked into the runtime.
   */
  it('keeps a paused speaker by default', () => {
    expect(chooseActive({ 'media_player.a': speaker('paused') })).toBe('media_player.a');
  });

  it('drops a paused speaker when the dashboard says playing only', () => {
    expect(
      chooseActive({ 'media_player.a': speaker('paused') }, { includePaused: false }),
    ).toBeNull();
  });

  it('still shows something actually playing', () => {
    expect(
      chooseActive({ 'media_player.a': speaker('playing') }, { includePaused: false }),
    ).toBe('media_player.a');
  });

  it('prefers the playing speaker over the paused one either way', () => {
    const states = {
      'media_player.a': speaker('paused'),
      'media_player.z': speaker('playing'),
    };
    expect(chooseActive(states, { includePaused: true })).toBe('media_player.z');
    expect(chooseActive(states, { includePaused: false })).toBe('media_player.z');
  });

  it('a buffering speaker holds the bar up the same as a playing one', () => {
    /* Not a widening: the dock's own `PLAYING` Set always held 'buffering'.
     * Batch 1a deleted that Set and derived the answer from `playerPhase`,
     * and this is the pin that the deletion changed nothing here. */
    expect(chooseActive({ 'media_player.a': speaker('buffering') }))
      .toBe('media_player.a');
    expect(chooseActive({ 'media_player.a': speaker('buffering') }, { includePaused: false }))
      .toBe('media_player.a');
    // And it still outranks a paused sibling, because it counts as playing.
    expect(chooseActive({
      'media_player.a': speaker('paused'),
      'media_player.z': speaker('buffering'),
    })).toBe('media_player.z');
  });
});

describe('the cold-start chip (v2 #2)', () => {
  /**
   * A board with named speakers, all silent, used to lose the dock entirely —
   * the panel could steer music but nothing on it could begin any. Now one
   * quiet Play… chip stands in for the bar and opens the media screen, which
   * carries the search box and the room grouping.
   */
  let root;
  let onOpen;

  const make = (options = {}) => {
    const bar = createNowPlaying({
      root,
      callService: vi.fn(() => Promise.resolve()),
      onOpen,
      notify: vi.fn(),
      preferredPlayers: () => ['media_player.kitchen', 'media_player.living'],
      ...options,
    });
    root.append(bar.root);
    return bar;
  };

  const chip = () => root.querySelector('.hd-dock__start');

  beforeEach(() => {
    document.body.replaceChildren();
    root = document.createElement('div');
    root.className = 'hd-root';
    document.body.append(root);
    onOpen = vi.fn();
  });

  it('stays away when every named speaker is idle, and takes no grid row', () => {
    /* The chip used to APPEAR here, and that was a deliberate trade: an idle
     * house should not pay a row of glass forever for a button it needs twice
     * a day, so a floating chip stood in for the bar.
     *
     * The user has now rejected it twice — "is that a v1 remnant?", then a
     * photograph of the kitchen wall with "the old media play thing still shows
     * in the bottom right corner". The cost was known when it went in ("on the
     * desk that puts the chip on top of the second door of the Doors card") and
     * was measured again on the Cameras page, where it sat at (1856, 1034)
     * directly over a live camera tile. A floating affordance on a full board
     * always lands on something, and the Media tab is one tap away.
     *
     * What must NOT change is the row: the grid still keeps its bottom row when
     * nothing is playing, which is the half of the original design that was
     * right. */
    const bar = make();
    bar.update({
      'media_player.kitchen': speaker('idle'),
      'media_player.living': speaker('off'),
    });

    expect(chip().hidden, 'the cold-start chip is off by decision').toBe(true);
    expect(root.querySelector('.hd-dock').hidden).toBe(true);
    expect(root.classList.contains('has-dock'), 'and still reserves no row').toBe(false);
  });

  it('opens the media screen for the first speaker still standing', () => {
    const bar = make();
    bar.update({
      'media_player.kitchen': speaker('unavailable'),
      'media_player.living': speaker('idle'),
    });

    chip().click();
    // The kitchen is configured first but unreachable — opening its screen
    // would be a page of dead controls beside a living sibling.
    expect(onOpen).toHaveBeenCalledWith('media_player.living');
  });

  it('gives way to the bar the moment anything plays', () => {
    const bar = make();
    bar.update({
      'media_player.kitchen': speaker('idle'),
      'media_player.living': speaker('idle'),
    });
    // Nothing playing: no chip (see above) and no bar.
    expect(chip().hidden).toBe(true);
    expect(root.querySelector('.hd-dock').hidden).toBe(true);

    bar.update({
      'media_player.kitchen': speaker('playing'),
      'media_player.living': speaker('idle'),
    });
    // The bar arriving is the behavior that matters and is unchanged.
    expect(chip().hidden).toBe(true);
    expect(root.querySelector('.hd-dock').hidden).toBe(false);
  });

  it('does not call all-idle while a scoped speaker is merely paused', () => {
    // Even on a board that hides the bar for paused players: paused is not
    // idle, and "Play…" over something half-finished misdescribes the house.
    const bar = make({ showWhilePaused: () => false });
    bar.update({
      'media_player.kitchen': speaker('paused'),
      'media_player.living': speaker('idle'),
    });

    expect(root.querySelector('.hd-dock').hidden).toBe(true);
    expect(chip().hidden).toBe(true);
  });

  it('offers nothing on a board that never named its speakers', () => {
    // An empty scope means the whole house for the *bar*; for the chip it
    // means there is nowhere sensible to send the tap.
    const bar = make({ preferredPlayers: () => [] });
    bar.update({ 'media_player.kitchen': speaker('idle') });

    expect(chip().hidden).toBe(true);
    expect(bar.root.hidden).toBe(true);
  });

  it('offers nothing while the named speakers are missing from the states', () => {
    const bar = make();
    bar.update({});
    expect(chip().hidden).toBe(true);
    expect(bar.root.hidden).toBe(true);
  });

  it('stays away when the board disabled its dock', () => {
    const bar = make({ enabled: () => false });
    bar.update({
      'media_player.kitchen': speaker('idle'),
      'media_player.living': speaker('idle'),
    });
    expect(chip().hidden).toBe(true);
  });
});

describe('the slide bar (#128)', () => {
  const mem = () => {
    const store = new Map();
    return {
      getItem: (k) => store.get(k) ?? null,
      setItem: (k, v) => store.set(k, v),
    };
  };
  const playing = { 'media_player.a': speaker('playing') };

  function make(overrides = {}) {
    const root = document.createElement('div');
    return createNowPlaying({
      root,
      callService: vi.fn(() => Promise.resolve()),
      onOpen: vi.fn(),
      notify: vi.fn(),
      storage: mem(),
      ...overrides,
    });
  }

  it('a board can opt out, and silence means on', () => {
    const off = make({ enabled: () => false });
    off.update(playing);
    expect(off.root.hidden).toBe(true);

    const on = make({});
    on.update(playing);
    expect(on.root.hidden).toBe(false);
    expect(on.docked).toBe(true);
  });

  it('a downward drag sends the bar away entirely — no pill behind it', () => {
    const bar = make();
    bar.update(playing);
    const dockEl = bar.root.querySelector('.hd-dock');
    dockEl.dispatchEvent(new MouseEvent('pointerdown', { clientY: 100 }));
    dockEl.dispatchEvent(new MouseEvent('pointermove', { clientY: 150 }));
    expect(bar.docked).toBe(false);
    // The bar slides out rather than vanishing; hidden lands when the exit
    // animation does.
    expect(dockEl.classList.contains('is-leaving')).toBe(true);
    dockEl.dispatchEvent(new Event('animationend'));
    expect(dockEl.hidden).toBe(true);
    // Music is still on, and nothing stands in for the bar: the way back is
    // the status strip's playing chip (D1), not a pill over the board.
    expect(bar.collapsed).toBe(true);
    expect(bar.root.querySelectorAll('.hd-dock__handle')).toHaveLength(0);
  });

  it('the wrap holds the bar and the cold-start chip, and nothing else', () => {
    // Two children, by name: the pill used to be the third, and its removal
    // is the whole of D1's "no target over the last row".
    const bar = make();
    const kids = [...bar.root.children].map((el) => el.className);
    expect(kids).toEqual(['hd-dock', 'hd-dock__start']);
  });

  it('show() brings a dismissed bar back — the strip chip calls it', () => {
    const bar = make();
    bar.update(playing);
    const dockEl = bar.root.querySelector('.hd-dock');
    dockEl.dispatchEvent(new MouseEvent('pointerdown', { clientY: 100 }));
    dockEl.dispatchEvent(new MouseEvent('pointermove', { clientY: 150 }));
    expect(bar.docked).toBe(false);
    bar.show();
    expect(bar.docked).toBe(true);
    expect(bar.collapsed).toBe(false);
  });

  it('the choice survives a remount through storage', () => {
    const storage = mem();
    const first = make({ storage });
    first.update(playing);
    const dockEl = first.root.querySelector('.hd-dock');
    dockEl.dispatchEvent(new MouseEvent('pointerdown', { clientY: 100 }));
    dockEl.dispatchEvent(new MouseEvent('pointermove', { clientY: 150 }));

    const second = make({ storage });
    second.update(playing);
    expect(second.docked).toBe(false);
    expect(second.collapsed).toBe(true);
  });

  it('a tap on the bar does not collapse it', () => {
    const bar = make();
    bar.update(playing);
    const dockEl = bar.root.querySelector('.hd-dock');
    dockEl.dispatchEvent(new MouseEvent('pointerdown', { clientY: 100 }));
    dockEl.dispatchEvent(new MouseEvent('pointermove', { clientY: 110 }));
    dockEl.dispatchEvent(new MouseEvent('pointerup', {}));
    expect(bar.docked).toBe(true);
  });

  /* "You can also hide that player." A gesture nobody can see is not an
   * affordance, and what a dismissal REMEMBERS is the harder half: a flag
   * fights people in the other direction — dinner music dismissed at six left
   * the panel with no bar when somebody put a record on at nine. */
  describe('dismissing it', () => {
    const dismissButton = (bar) => bar.root.querySelector('.hd-dock__dismiss');

    it('offers a visible way out, not only a secret drag', () => {
      const bar = make();
      bar.update(playing);
      expect(dismissButton(bar)).not.toBeNull();
      expect(dismissButton(bar).getAttribute('aria-label')).toMatch(/hide/i);

      dismissButton(bar).click();
      expect(bar.docked).toBe(false);
      expect(bar.collapsed).toBe(true);
    });

    it('reports collapsed separately from docked, so the reserve can tell a Hide from silence', () => {
      // A dismissed bar is "no dock" for the bar's visuals and NO band at
      // all for layout — the room comes back at once (D1). `collapsed` is
      // what tells the reserve this is not silence and must not linger.
      const bar = make();
      bar.update(playing);
      expect(bar.collapsed).toBe(false);

      dismissButton(bar).click();
      expect(bar.collapsed).toBe(true);
      expect(bar.docked).toBe(false);

      // Silence ends the session: no bar, no band, nothing dismissed.
      bar.update({ 'media_player.a': speaker('idle') });
      expect(bar.collapsed).toBe(false);
      expect(bar.docked).toBe(false);
    });

    it('stays hidden through the rest of the same session', () => {
      // A track change, a pause and a resume are all the same music. Coming
      // back every three minutes is exactly what dismissing it means to stop.
      const bar = make();
      bar.update(playing);
      dismissButton(bar).click();

      bar.update({ 'media_player.a': speaker('playing', { media_title: 'Next track' }) });
      expect(bar.docked).toBe(false);
      bar.update({ 'media_player.a': speaker('paused') });
      expect(bar.docked).toBe(false);
      bar.update(playing);
      expect(bar.docked).toBe(false);
    });

    it('comes back for a NEW session, not the dismissed one', () => {
      const bar = make();
      bar.update(playing);
      dismissButton(bar).click();
      expect(bar.docked).toBe(false);

      // The music stops: the session the person dismissed is over, and the
      // strip's chip goes with it — there is nothing left to bring back.
      bar.update({ 'media_player.a': speaker('idle') });
      expect(bar.entityId).toBeNull();
      expect(bar.collapsed).toBe(false);

      // Something starts. That is new, and it gets the bar.
      bar.update(playing);
      expect(bar.docked).toBe(true);
      expect(bar.root.hidden).toBe(false);
    });

    it('comes back when a different player takes the bar', () => {
      // The dismissal named one player's music. The bedroom starting is not
      // the thing that was slid away.
      const bar = make();
      bar.update(playing);
      dismissButton(bar).click();

      bar.update({
        'media_player.a': speaker('idle'),
        'media_player.b': speaker('playing'),
      });
      expect(bar.docked).toBe(true);
      expect(bar.entityId).toBe('media_player.b');
    });

    it('the dismissal survives a remount, and is still about that session', () => {
      const storage = mem();
      const first = make({ storage });
      first.update(playing);
      first.root.querySelector('.hd-dock__dismiss').click();

      const second = make({ storage });
      second.update(playing);
      expect(second.docked).toBe(false);

      // …and a remount into a different session shows the bar.
      const third = make({ storage });
      third.update({ 'media_player.b': speaker('playing') });
      expect(third.docked).toBe(true);
    });

    it('presses through to the full player, which is where the transport is', () => {
      const onOpen = vi.fn();
      const bar = make({ onOpen });
      bar.update(playing);
      bar.root.querySelector('.hd-dock__open').click();
      expect(onOpen).toHaveBeenCalledWith('media_player.a');
    });

    it('does not remember a dismissal made with nothing playing', () => {
      // Nothing to name, so nothing to outlive the silence.
      const storage = mem();
      const bar = make({ storage });
      bar.update({});
      bar.root.querySelector('.hd-dock__dismiss').click();

      bar.update(playing);
      expect(bar.docked).toBe(true);
    });
  });
});

describe('the delight pass (#113)', () => {
  function make(overrides = {}) {
    const root = document.createElement('div');
    root.className = 'hd-root';
    document.body.append(root);
    const bar = createNowPlaying({
      root,
      callService: vi.fn(() => Promise.resolve()),
      onOpen: vi.fn(),
      notify: vi.fn(),
      storage: null,
      ...overrides,
    });
    root.append(bar.root);
    return { root, bar };
  }

  beforeEach(() => {
    document.body.replaceChildren();
    delete document.documentElement.dataset.tier;
  });

  describe('a progress line that reads the clock', () => {
    it('advances a playing track by the time since HA reported', () => {
      // HA reports the position once and lets the timestamp carry the clock:
      // a playing track's position attribute can be minutes stale and correct.
      const state = speaker('playing', {
        media_duration: 200,
        media_position: 100,
        media_position_updated_at: new Date(Date.now() - 50_000).toISOString(),
      });
      expect(liveProgressOf(state)).toBeCloseTo(0.75, 2);
    });

    it('leaves a paused track exactly where it stopped', () => {
      const state = speaker('paused', {
        media_duration: 200,
        media_position: 100,
        media_position_updated_at: new Date(Date.now() - 50_000).toISOString(),
      });
      expect(liveProgressOf(state)).toBe(0.5);
    });

    it('never runs past the end of the track', () => {
      const state = speaker('playing', {
        media_duration: 200,
        media_position: 190,
        media_position_updated_at: new Date(Date.now() - 60_000).toISOString(),
      });
      expect(liveProgressOf(state)).toBe(1);
    });

    it('says nothing where there is no honest fraction', () => {
      expect(liveProgressOf(speaker('playing'))).toBeNull();
    });
  });

  describe('the line moves with the music (core/progress.js)', () => {
    /* jsdom has no Web Animations: the shared frame loop draws instead, so
     * the frames are faked along with the clock. */
    beforeEach(() => {
      vi.useFakeTimers({
        toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'Date',
          'requestAnimationFrame', 'cancelAnimationFrame'],
      });
      _resetProgressLoop();
    });
    afterEach(() => {
      vi.useRealTimers();
      setResting(false);
    });

    const playingAt = (position, extra = {}) => ({
      'media_player.a': speaker('playing', {
        media_duration: 100,
        media_position: position,
        media_position_updated_at: new Date().toISOString(),
        ...extra,
      }),
    });
    const scaleOf = (fill) => Number(fill.style.transform.match(/scaleX\(([\d.]+)\)/)[1]);

    it('keeps the line moving between state batches', () => {
      const { bar } = make();
      bar.update(playingAt(10));
      const fill = bar.root.querySelector('.hd-dock__bar i');
      expect(scaleOf(fill)).toBeCloseTo(0.1, 3);
      vi.advanceTimersByTime(5000);
      expect(scaleOf(fill)).toBeCloseTo(0.15, 2);
    });

    it('takes no notice of a batch that re-reads the position a second off', () => {
      // USER-REPORTED 2026-11-26 (kitchen): "it jumps around". Home Assistant
      // re-reports whole seconds on every batch; each nudged the line.
      const { bar } = make();
      bar.update(playingAt(10));
      const fill = bar.root.querySelector('.hd-dock__bar i');
      vi.advanceTimersByTime(3000);
      bar.update(playingAt(12.1, { volume_level: 0.3 }));
      vi.advanceTimersByTime(20);
      expect(scaleOf(fill)).toBeCloseTo(0.13, 2);
      bar.update(playingAt(17));    // a seek: four seconds on
      vi.advanceTimersByTime(20);
      expect(scaleOf(fill)).toBeCloseTo(0.17, 2);
    });

    it('steps once a second on a tier with no transforms', () => {
      document.documentElement.dataset.tier = 'low';
      const { bar } = make();
      bar.update(playingAt(10));
      const fill = bar.root.querySelector('.hd-dock__bar i');
      vi.advanceTimersByTime(500);
      expect(scaleOf(fill)).toBeCloseTo(0.1, 3);
      vi.advanceTimersByTime(4600);
      expect(scaleOf(fill)).toBeCloseTo(0.15, 2);
    });

    it('stops when the music pauses', () => {
      const { bar } = make();
      bar.update(playingAt(10));
      bar.update({
        'media_player.a': speaker('paused', {
          media_duration: 100,
          media_position: 10,
          media_position_updated_at: new Date().toISOString(),
        }),
      });
      const fill = bar.root.querySelector('.hd-dock__bar i');
      vi.advanceTimersByTime(5000);
      expect(scaleOf(fill)).toBeCloseTo(0.1, 3);
    });

    it('stands still while the panel rests, and picks the clock up on wake', () => {
      // MEASURED on the kitchen (2026-09-15): a moving line under the ambient
      // face kept the swapchain rotating under the resting clock.
      setResting(true);
      const { bar } = make();
      bar.update(playingAt(10));
      const fill = bar.root.querySelector('.hd-dock__bar i');
      vi.advanceTimersByTime(5000);
      expect(scaleOf(fill)).toBeCloseTo(0.1, 3);
      setResting(false);
      expect(scaleOf(fill)).toBeCloseTo(0.15, 2);
      vi.advanceTimersByTime(2000);
      expect(scaleOf(fill)).toBeCloseTo(0.17, 2);
    });

    it('follows music mode\'s clock when it shows the session\'s track', () => {
      setMusicMode({
        active: true, now: Date.now() / 1000,
        now_playing: { state: 'playing', title: 'Song', uri: 'x://1', duration: 100,
          position: 40, position_at: Date.now() / 1000 },
      });
      const { bar } = make();
      bar.update(playingAt(38, { media_title: 'Song' }));
      const fill = bar.root.querySelector('.hd-dock__bar i');
      expect(scaleOf(fill)).toBeCloseTo(0.4, 3);
      _resetMusicMode();
    });
  });

  describe('taking its leave', () => {
    const playing = { 'media_player.a': speaker('playing') };

    it('cuts instantly on a tier with no transforms to spend', () => {
      document.documentElement.dataset.tier = 'low';
      const { bar } = make();
      bar.update(playing);
      bar.update({ 'media_player.a': speaker('idle') });
      const dockEl = bar.root.querySelector('.hd-dock');
      expect(dockEl.classList.contains('is-leaving')).toBe(false);
      expect(dockEl.hidden).toBe(true);
      expect(bar.root.hidden).toBe(true);
    });

    it('hides on the fallback timer when animationend never comes', () => {
      // A throttled tab or a display:none ancestor must not leave a ghost bar.
      vi.useFakeTimers();
      const { bar } = make();
      bar.update(playing);
      bar.update({ 'media_player.a': speaker('idle') });
      const dockEl = bar.root.querySelector('.hd-dock');
      expect(dockEl.classList.contains('is-leaving')).toBe(true);
      vi.advanceTimersByTime(400);
      expect(dockEl.hidden).toBe(true);
      expect(bar.root.hidden).toBe(true);
      vi.useRealTimers();
    });

    it('an exit interrupted by more music never finishes', () => {
      vi.useFakeTimers();
      const { bar } = make();
      bar.update(playing);
      bar.update({ 'media_player.a': speaker('idle') });
      bar.update(playing);
      const dockEl = bar.root.querySelector('.hd-dock');
      expect(dockEl.classList.contains('is-leaving')).toBe(false);
      vi.advanceTimersByTime(400);
      expect(dockEl.hidden).toBe(false);
      vi.useRealTimers();
    });

    it('a stray animationend — the entrance finishing — hides nothing', () => {
      const { bar } = make();
      bar.update(playing);
      bar.root.querySelector('.hd-dock').dispatchEvent(new Event('animationend'));
      expect(bar.root.querySelector('.hd-dock').hidden).toBe(false);
    });
  });
});


describe('a television is not what the house is listening to', () => {
  /* USER-REPORTED: "we prob don't want to show audio from TVs, maybe just Sonos
   * and speakers."
   *
   * Every case below is taken from this house's own states, because the naive
   * filter — `device_class === 'tv'` — gets the actual offender wrong. */
  const player = (attributes) => ({
    entity_id: 'media_player.x', state: 'playing',
    attributes: { media_title: 'Something', ...attributes },
  });

  it('keeps a Sonos playing music', () => {
    expect(isMusic(player({ device_class: 'speaker', media_content_type: 'music' })))
      .toBe(true);
  });

  it('drops a Sonos switched to its TV input, which device_class calls a speaker', () => {
    // `media_player.living_room`: device_class "speaker", source "TV",
    // app_id "tv", media_content_id "homeTheater-input", title "TV Audio".
    // This is the one that put "TV Audio · Living Room" on the kitchen wall.
    expect(isMusic(player({
      device_class: 'speaker', source: 'TV', app_id: 'tv',
      media_content_id: 'homeTheater-input', media_content_type: 'music',
      media_title: 'TV Audio',
    }))).toBe(false);
  });

  it('drops a streaming box that declares no device class at all', () => {
    // `media_player.shield_android_tv`: no device_class, content type "video".
    expect(isMusic(player({ media_content_type: 'video', app_name: 'YouTube' })))
      .toBe(false);
  });

  it('drops anything that says outright that it is a television', () => {
    expect(isMusic(player({ device_class: 'tv' }))).toBe(false);
  });

  it('keeps a player that says almost nothing about itself', () => {
    // The default has to be "show it": a speaker with a thin integration would
    // otherwise go silent on every surface in the house.
    expect(isMusic(player({}))).toBe(true);
  });

  it('never picks a television as the active player', () => {
    const chosen = chooseActive({
      'media_player.living_room': player({
        device_class: 'speaker', source: 'TV', media_title: 'TV Audio',
      }),
      'media_player.office_sonos': { entity_id: 'media_player.office_sonos',
        state: 'playing', attributes: { media_title: 'Birdland', media_content_type: 'music' } },
    });
    expect(chosen).toBe('media_player.office_sonos');
  });

  it('picks nothing rather than a television, when a television is all there is', () => {
    expect(chooseActive({
      'media_player.living_room': player({ source: 'TV', media_title: 'TV Audio' }),
    })).toBeNull();
  });

  it('can still be asked for everything, television included', () => {
    // The flag exists so a surface that genuinely wants to pause the TV — a
    // media page, say — can ask for it.
    expect(chooseActive({
      'media_player.living_room': player({ source: 'TV', media_title: 'TV Audio' }),
    }, { musicOnly: false })).toBe('media_player.living_room');
  });
});

describe('the where-chips (the D bar)', () => {
  let root;
  let callService;
  beforeEach(async () => {
    _resetIgnored();
    await loadIgnored(() =>
      Promise.resolve({ ok: true, json: () => Promise.resolve({ entity_ids: [] }) }),
    );
    root = document.createElement('div');
    callService = vi.fn().mockResolvedValue({});
  });

  const SCOPE = ['media_player.kitchen', 'media_player.living'];
  const states = () => ({
    'media_player.kitchen': speaker('playing', {
      friendly_name: 'Kitchen',
      group_members: ['media_player.kitchen'],
    }),
    'media_player.living': speaker('idle', { friendly_name: 'Living Room' }),
  });

  const make = () =>
    createNowPlaying({
      root, callService, notify: vi.fn(),
      preferredPlayers: () => SCOPE,
      storage: null,
    });

  it('shows the board rooms: the group ticked, the rest offered', () => {
    const bar = make();
    bar.update(states());
    const chips = [...bar.root.querySelectorAll('.hd-dock__room')];
    expect(chips.map((chip) => chip.textContent)).toEqual(['Kitchen', 'Living Room']);
    expect(chips.map((chip) => chip.getAttribute('aria-pressed'))).toEqual(['true', 'false']);
  });

  it('adding a room joins it to the playing leader', () => {
    const bar = make();
    bar.update(states());
    [...bar.root.querySelectorAll('.hd-dock__room')][1].click();
    expect(callService).toHaveBeenCalledWith('media_player', 'join', {
      target: { entity_id: 'media_player.kitchen' },
      serviceData: { group_members: ['media_player.living'] },
    });
  });

  it('dropping a grouped room unjoins that room, not the leader', () => {
    const bar = make();
    const grouped = states();
    grouped['media_player.kitchen'].attributes.group_members =
      ['media_player.kitchen', 'media_player.living'];
    bar.update(grouped);
    [...bar.root.querySelectorAll('.hd-dock__room')][1].click();
    expect(callService).toHaveBeenCalledWith('media_player', 'unjoin', {
      target: { entity_id: 'media_player.living' },
      serviceData: {},
    });
  });

  it('the leader chip reads, and refuses to drop itself', () => {
    const bar = make();
    bar.update(states());
    const leader = [...bar.root.querySelectorAll('.hd-dock__room')][0];
    expect(leader.getAttribute('aria-disabled')).toBe('true');
    leader.click();
    expect(callService).not.toHaveBeenCalled();
  });

  it('a dismissed bar returns when this room is added to a group', () => {
    /* The D bar's contract: never on a track change, always when the group
     * grows — somebody deliberately sent music here. */
    const bar = make();
    bar.update(states());
    bar.root.querySelector('.hd-dock__dismiss').click();
    expect(bar.docked).toBe(false);

    const grouped = states();
    grouped['media_player.kitchen'].attributes.group_members =
      ['media_player.kitchen', 'media_player.living'];
    bar.update(grouped);
    expect(bar.docked).toBe(true);
  });

  it('a track change still leaves a dismissed bar dismissed', () => {
    const bar = make();
    bar.update(states());
    bar.root.querySelector('.hd-dock__dismiss').click();
    const next = states();
    next['media_player.kitchen'].attributes.media_title = 'Another song';
    bar.update(next);
    expect(bar.docked).toBe(false);
  });
});

describe('a video playing on this screen', () => {
  let root;
  let dock;
  let video;
  const make = (extra = {}) => ({
    kind: 'plex', title: 'A film', poster: null, state: 'playing', playing: true, position: 10,
    duration: 600, atMs: Date.now(), volume: 40, muted: false, mode: 'mini',
    command: vi.fn(), expand: vi.fn(), ...extra,
  });

  beforeEach(() => {
    document.body.replaceChildren();
    root = document.createElement('div');
    root.className = 'hd-root';
    document.body.append(root);
    dock = createNowPlaying({ root, callService: vi.fn(), onOpen: vi.fn(), notify: vi.fn() });
    root.append(dock.root);
    video = make();
  });
  afterEach(() => setWatching(null));

  it('shows the bar with its title, stop in place of previous and next', () => {
    setWatching(video);
    expect(dock.docked).toBe(true);
    expect(root.classList.contains('has-dock')).toBe(true);
    expect(dock.root.querySelector('.hd-dock__text b').textContent).toBe('A film');
    expect(dock.root.querySelector('.hd-dock__stop').hidden).toBe(false);
    expect(dock.root.querySelector('.hd-dock__prev').hidden).toBe(true);
    expect(dock.root.querySelector('.hd-dock__next').hidden).toBe(true);
    expect(dock.root.querySelector('.hd-dock__dismiss').hidden).toBe(true);
  });

  it('pauses, resumes and stops the player, and a tap opens it', () => {
    setWatching(video);
    dock.root.querySelector('.hd-dock__play').click();
    expect(video.command).toHaveBeenLastCalledWith('pause');
    const paused = make({ state: 'paused', playing: false });
    setWatching(paused);
    dock.root.querySelector('.hd-dock__play').click();
    expect(paused.command).toHaveBeenLastCalledWith('resume');
    expect(dock.root.querySelector('.hd-dock__stop').getAttribute('aria-label')).toBeTruthy();
  });

  it('opens the full player on a tap, and leaves when the video ends', () => {
    setWatching(video);
    dock.root.querySelector('.hd-dock__open').click();
    expect(video.expand).toHaveBeenCalled();
    dock.root.querySelector('.hd-dock__stop').click();
    expect(video.command).toHaveBeenLastCalledWith('stop');
    setWatching(null);
    expect(dock.docked).toBe(false);
  });

  it('gives the music bar its own controls back afterwards', () => {
    setWatching(video);
    setWatching(null);
    dock.update({ 'media_player.a': speaker('playing', { media_title: 'Birdland' }) });
    expect(dock.root.querySelector('.hd-dock__stop').hidden).toBe(true);
    expect(dock.root.querySelector('.hd-dock__next').hidden).toBe(false);
    expect(dock.root.querySelector('.hd-dock__dismiss').hidden).toBe(false);
  });
});
