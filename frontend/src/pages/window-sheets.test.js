// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { cameraSheet, clockText, coverSheet, locksSheet, posterWhenDecoded, remainingSeconds, sheetFor } from './window-sheets.js';
import { _resetSurfaceManager } from '../core/surface-manager.js';

// One arbiter per test (core/surface-manager.js): a board a test leaves open must not stand in front of the next.
beforeEach(() => _resetSurfaceManager());

describe('the window never leaves itself', () => {
  it('every tile and row opens a window sheet; the classic detail and the old pages are never reached', async () => {
    const { default: widget } = await import('./window.js');
    const openMoreInfo = vi.fn();
    const navigate = vi.fn();
    const states = {
      'light.a': { state: 'on', attributes: { brightness: 100, supported_color_modes: ['color_temp', 'hs'] } },
      'climate.main': { state: 'heat', attributes: { temperature: 67, current_temperature: 66, hvac_modes: ['off', 'heat'] } },
      'fan.f': { state: 'on', attributes: { percentage: 33 } },
      'timer.t': { state: 'idle', attributes: {} },
      'media_player.office_tv_2': { state: 'off', attributes: {} },
      'lock.front': { state: 'locked', attributes: {} },
      'sensor.x': { state: '12', attributes: { unit_of_measurement: 'W' } },
    };
    const ctx = {
      states,
      config: {
        tiles: [
          { kind: 'light', label: 'Lights', entities: ['light.a'] },
          { kind: 'climate', label: 'Heat', entity: 'climate.main' },
          { kind: 'fan', label: 'Fan', entity: 'fan.f' },
          { kind: 'timer', label: 'Timer', entity: 'timer.t' },
          { kind: 'media', label: 'Office TV', entity: 'media_player.office_tv_2' },
          { kind: 'entity', label: 'Power', entity: 'sensor.x' },
        ],
        locks: { entities: ['lock.front'] },
      },
      api: {},
      callService: () => {},
      openMoreInfo,
      navigate,
    };
    const root = widget.render(ctx);
    document.body.append(root);
    const titles = [];
    for (let i = 0; i < 6; i += 1) {
      root.querySelectorAll('.hd-win__tile')[i].click();
      expect(root.querySelector('.hd-win__overlay:not(.is-closing):not(.is-under) .hd-win__sheet'), `tile ${i}`).not.toBeNull();
      titles.push(root.querySelector('.hd-win__overlay:not(.is-closing):not(.is-under) .hd-win__section-title')?.textContent);
      const top = () => root.querySelector('.hd-win__overlay:not(.is-closing):not(.is-under)');
      // The layout rule (UI-QUALITY §6): what has a second level is a page,
      // never a sheet. A room (its rows open each light) is a page; one
      // thing's controls from its tile are a sheet.
      if (top().querySelector('.hd-win__row-open')) expect(top().classList.contains('is-page'), `tile ${i}`).toBe(true);
      if (i === 0) {
        // A light's name in the room: its own page pushed over it, with Back to the room.
        top().querySelector('.hd-win__row-open').click();
        expect(top().classList.contains('is-page')).toBe(true);
        expect(top().querySelector('.hd-win__back').hidden).toBe(false);
        top().querySelector('.hd-win__back').click();
        expect(top().querySelector('.hd-win__row-open')).not.toBeNull();
      }
      root.querySelector('.hd-win__overlay:not(.is-closing):not(.is-under) .hd-win__close').click();
      expect(root.querySelector('.hd-win__overlay:not(.is-closing):not(.is-under)')).toBeNull();
    }
    root.querySelector('.hd-win__pill').click();
    expect(root.querySelector('.hd-win__overlay:not(.is-closing):not(.is-under) .hd-win__section-title').textContent).toBe('Doors');
    expect(openMoreInfo).not.toHaveBeenCalled();
    expect(navigate).not.toHaveBeenCalled();
    expect(titles.length).toBe(6);
    root._destroy();
  });

  it('routes each kind to its own sheet', () => {
    const live = { states: { 'climate.c': { state: 'heat', attributes: {} } } };
    expect(sheetFor(live, 'climate.c').icon).toBe('climate');
    expect(sheetFor(live, 'timer.t').icon).toBe('timer');
    expect(sheetFor(live, 'lock.l').title).toBe('Doors');
    expect(sheetFor(live, 'media_player.tv').icon).toBe('mediaPlayer');
    expect(sheetFor(live, 'sensor.s').icon).toBe('sensor');
  });
});

describe('a timer counts down on its own', () => {
  it('from finishes_at while active, from remaining while paused', () => {
    const now = Date.parse('2026-10-28T03:00:00Z');
    expect(remainingSeconds({ state: 'active', attributes: { finishes_at: '2026-10-28T03:04:05Z' } }, now)).toBe(245);
    expect(remainingSeconds({ state: 'paused', attributes: { remaining: '0:01:30' } }, now)).toBe(90);
    expect(clockText(245)).toBe('4:05');
    expect(clockText(3725)).toBe('1:02:05');
  });
});

describe('the doors on a kid\'s or a guest\'s screen (docs/PERMISSIONS.md)', () => {
  it('shows each door\'s status, nothing to press, and says why calmly', () => {
    const live = { states: { 'lock.front': { state: 'locked', attributes: { friendly_name: 'Front door lock' } } },
      callService: () => { throw new Error('a read-only door was pressed'); } };
    const sheet = locksSheet(live, ['lock.front'], [], { readOnly: true, ask: 'ask_adult' });
    const root = document.createElement('div');
    root.append(...sheet.sections);
    sheet.paint(live.states);
    expect(root.querySelector('.hd-win__chip')).toBe(null);
    expect(root.textContent).toContain('Ask an adult');
  });
  it('says nothing more on an ordinary screen', () => {
    const live = { states: { 'lock.front': { state: 'locked', attributes: {} } }, callService: () => {} };
    const root = document.createElement('div');
    root.append(...locksSheet(live, ['lock.front']).sections);
    expect(root.textContent).not.toContain('Ask an adult');
  });
});

describe('a lock from a wall', () => {
  it('locks at one tap and unlocks only at the second', () => {
    vi.useFakeTimers();
    const calls = [];
    const live = { states: { 'lock.front': { state: 'locked', attributes: { friendly_name: 'Front door lock' } } },
      callService: (d, s) => calls.push(`${d}.${s}`) };
    const sheet = locksSheet(live, ['lock.front']);
    const root = document.createElement('div');
    root.append(...sheet.sections);
    sheet.paint(live.states);
    const button = root.querySelector('.hd-win__chip');
    expect(button.textContent).toBe('Unlock');
    button.click();
    expect(calls).toEqual([]);
    expect(button.textContent).toBe('Tap again to unlock');
    button.click();
    expect(calls).toEqual(['lock.unlock']);
    vi.advanceTimersByTime(5000);
    live.states['lock.front'].state = 'unlocked';
    sheet.paint(live.states);
    root.querySelector('.hd-win__chip').click();
    expect(calls).toEqual(['lock.unlock', 'lock.lock']);
    vi.useRealTimers();
  });
});

describe('a switch answers the finger', () => {
  it('flips at the tap, holds while HA catches up, and follows HA after', async () => {
    vi.useFakeTimers();
    const { default: widget } = await import('./window.js');
    const states = { 'light.a': { state: 'off', attributes: {} } };
    const calls = [];
    const ctx = { states, config: { tiles: [{ kind: 'light', label: 'Lights', entities: ['light.a'] }] }, api: {},
      callService: (d, s) => calls.push(`${d}.${s}`) };
    const root = widget.render(ctx);
    document.body.append(root);
    root.querySelector('.hd-win__tile').click();
    const sw = () => root.querySelector('.hd-win__overlay:not(.is-closing):not(.is-under) .hd-win__switch');
    sw().click();
    expect(calls).toEqual(['light.toggle']);
    expect(sw().classList.contains('is-on')).toBe(true);
    // A batch that still says off (HA has not caught up) does not flip it back.
    widget.update(root, { ...ctx, states: { 'light.a': { state: 'off', attributes: {} } } });
    expect(sw().classList.contains('is-on')).toBe(true);
    // HA agrees.
    widget.update(root, { ...ctx, states: { 'light.a': { state: 'on', attributes: { brightness: 255 } } } });
    expect(sw().classList.contains('is-on')).toBe(true);
    // Later, HA says off (somebody else): it follows.
    widget.update(root, { ...ctx, states: { 'light.a': { state: 'off', attributes: {} } } });
    expect(sw().classList.contains('is-on')).toBe(false);
    // Refused: after the hold, the truth wins.
    sw().click();
    vi.advanceTimersByTime(4100);
    widget.update(root, { ...ctx, states: { 'light.a': { state: 'off', attributes: {} } } });
    expect(sw().classList.contains('is-on')).toBe(false);
    root._destroy();
    vi.useRealTimers();
  });
});

describe('what a TV is showing, in words', () => {
  it('never shows a package id', async () => {
    const { appLabel } = await import('./window-sheets.js');
    expect(appLabel('app.homeframe.tv')).toBe('Home screen');
    expect(appLabel('com.plexapp.android')).toBe('Plexapp');
    expect(appLabel('com.google.android.youtube.tv')).toBe('Youtube');
    expect(appLabel('Plex')).toBe('Plex');
    expect(appLabel('')).toBe('');
  });
});

describe('a garage door', () => {
  it('opens and closes rather than locking, and opening from a wall takes a second tap', async () => {
    const { locksSheet } = await import('./window-sheets.js');
    const calls = [];
    const live = {
      states: { 'cover.garage_door': { state: 'closed', attributes: { friendly_name: 'Garage Door Garage Door' } } },
      callService: (d, s, o) => calls.push([d, s, o.target.entity_id]),
    };
    const sheet = locksSheet(live, ['cover.garage_door']);
    sheet.paint(live.states);
    const root = document.createElement('div');
    for (const section of sheet.sections) root.append(section);
    const act = root.querySelector('.hd-win__chip');
    expect(root.textContent).toContain('Garage door');
    expect(act.textContent).toBe('Open');
    act.click();
    expect(calls).toEqual([]);
    expect(act.textContent).toBe('Tap again to open');
    act.click();
    expect(calls).toEqual([['cover', 'open_cover', 'cover.garage_door']]);
    live.states['cover.garage_door'].state = 'open';
    sheet.paint(live.states);
    expect(act.textContent).toBe('Close');
    act.click();
    expect(calls.at(-1)).toEqual(['cover', 'close_cover', 'cover.garage_door']);
  });
});

describe('a camera sheet opens on a picture', () => {
  it('the snapshot the tile already shows sits behind the live layer as an image decoded with the frame', () => {
    // A CSS background decodes after the frame that shows it: the sheet's first
    // frame was a black box (wallcheck, 2026-10-28).
    const layer = document.createElement('div');
    const built = cameraSheet({}, 'front_porch', [], () => layer, () => '/snap/front_porch?t=1');
    built.start();
    const holder = built.sections[0];
    const poster = holder.querySelector('img.hd-win__camera-poster');
    expect(poster?.getAttribute('src')).toBe('/snap/front_porch?t=1');
    expect(poster?.getAttribute('decoding')).toBe('sync');
    expect(holder.style.backgroundImage).toBe('');
    expect(holder.classList.contains('is-live')).toBe(false); // no black behind it yet
  });

  it('switching cameras shows the new one at once: the old picture leaves, the new snapshot is behind', () => {
    const layers = {};
    const render = (name) => { const n = document.createElement('div'); n.dataset.camera = name; layers[name] = n; return n; };
    const cams = [{ camera: 'front_porch', label: 'Front door' }, { camera: 'patio', label: 'Patio' }];
    const built = cameraSheet({}, 'front_porch', cams, render, (name) => `/snap/${name}`);
    built.start();
    const [holder, switcher] = built.sections;
    [...switcher.querySelectorAll('.hd-win__chip')].find((b) => b.textContent === 'Patio').click();
    // Not left on top until the patio's stream draws (it was the front door under "Patio").
    expect(layers.front_porch.classList.contains('is-leaving')).toBe(true);
    expect(holder.querySelector('img.hd-win__camera-poster').getAttribute('src')).toBe('/snap/patio');
  });
});

describe('a camera sheet on a small glass (#245)', () => {
  const cams = ['front', 'patio', 'yard', 'garage'].map((camera) => ({ camera, label: camera }));
  const render = (name) => { const n = document.createElement('div'); n.dataset.camera = name; return n; };

  it('says what it is, so the stylesheet can lay it out as a camera', () => {
    expect(cameraSheet({}, 'front', cams, render).kind).toBe('camera');
  });

  it('brings the chosen camera\'s chip to the middle of a row that scrolls, and moves nothing in a row that fits', () => {
    const built = cameraSheet({}, 'front', cams, render, (name) => `/snap/${name}`);
    built.start();
    const switcher = built.sections[1];
    const chip = (name) => [...switcher.querySelectorAll('.hd-win__chip')].find((b) => b.dataset.camera === name);
    // A row that fits (jsdom lays nothing out: no width at all): nothing moves.
    chip('patio').click();
    expect(switcher.scrollLeft).toBe(0);
    // 300 px of row with 500 px of chips; the garage's chip is 100 px wide at 380.
    Object.defineProperty(switcher, 'scrollWidth', { value: 500, configurable: true });
    Object.defineProperty(switcher, 'clientWidth', { value: 300, configurable: true });
    switcher.getBoundingClientRect = () => ({ left: 0, width: 300 });
    // Where it is on the glass moves with the row, as in a browser: asked twice (the
    // chip chosen, then its layer built), the second moves nothing more.
    chip('garage').getBoundingClientRect = () => ({ left: 380 - switcher.scrollLeft, width: 100 });
    chip('garage').click();
    expect(chip('garage').classList.contains('is-solid')).toBe(true);
    expect(switcher.scrollLeft).toBe(280);
    built.destroy();
  });

  it('says a row scrolls (#250): a mark on the side with more chips, none on a row that fits', () => {
    const built = cameraSheet({}, 'front', cams, render, (name) => `/snap/${name}`);
    built.start();
    const switcher = built.sections[1];
    const marks = () => [switcher.classList.contains('has-more-left'), switcher.classList.contains('has-more-right')];
    const chip = (name) => [...switcher.querySelectorAll('.hd-win__chip')].find((b) => b.dataset.camera === name);
    // Nothing laid out, so nothing scrolls.
    expect(marks()).toEqual([false, false]);
    Object.defineProperty(switcher, 'scrollWidth', { value: 500, configurable: true });
    Object.defineProperty(switcher, 'clientWidth', { value: 300, configurable: true });
    switcher.getBoundingClientRect = () => ({ left: 0, width: 300 });
    chip('front').getBoundingClientRect = () => ({ left: 0, width: 100 });
    chip('front').click();
    switcher.dispatchEvent(new Event('scroll'));
    expect(marks()).toEqual([false, true]);
    switcher.scrollLeft = 100;
    switcher.dispatchEvent(new Event('scroll'));
    expect(marks()).toEqual([true, true]);
    switcher.scrollLeft = 200;
    switcher.dispatchEvent(new Event('scroll'));
    expect(marks()).toEqual([true, false]);
    built.destroy();
  });
});

describe('a camera sheet opens the camera in parallel (issue 135)', () => {
  it('hands the layer the poster it is drawing, so the tile asks for no second picture', () => {
    const render = vi.fn(() => document.createElement('div'));
    const built = cameraSheet({}, 'front_porch', [], render, () => '/snap/front_porch');
    built.start();
    expect(render).toHaveBeenCalledWith('front_porch', '/snap/front_porch');
  });
});

describe('a camera sheet rises on its poster, its live layer a frame later (issue 114)', () => {
  it('builds the live layer once the first frame is drawn, not in the tap', () => {
    vi.useFakeTimers();
    const raf = globalThis.requestAnimationFrame;
    globalThis.requestAnimationFrame = (fn) => setTimeout(fn, 16);
    try {
      const render = vi.fn((name) => { const n = document.createElement('div'); n.dataset.camera = name; return n; });
      const built = cameraSheet({}, 'front_porch', [], render, () => '/snap/front_porch', { liveAfterFrame: true });
      built.start();
      const holder = built.sections[0];
      // The poster now, the widget not yet.
      expect(holder.querySelector('img.hd-win__camera-poster').getAttribute('src')).toBe('/snap/front_porch');
      expect(render).not.toHaveBeenCalled();
      vi.advanceTimersByTime(20);
      expect(render).toHaveBeenCalledTimes(1);
      expect(holder.querySelector('.hd-win__camera-layer').dataset.camera).toBe('front_porch');
    } finally {
      globalThis.requestAnimationFrame = raf;
      vi.useRealTimers();
    }
  });

  it('closed or switched before that frame, it builds nothing for the camera it left', () => {
    vi.useFakeTimers();
    const raf = globalThis.requestAnimationFrame;
    globalThis.requestAnimationFrame = (fn) => setTimeout(fn, 16);
    try {
      const render = vi.fn((name) => { const n = document.createElement('div'); n.dataset.camera = name; return n; });
      const closed = cameraSheet({}, 'front_porch', [], render, () => '/snap/x', { liveAfterFrame: true });
      closed.start();
      closed.destroy();
      vi.advanceTimersByTime(100);
      expect(render).not.toHaveBeenCalled();
      const cams = [{ camera: 'front_porch', label: 'Front door' }, { camera: 'patio', label: 'Patio' }];
      const built = cameraSheet({}, 'front_porch', cams, render, (name) => `/snap/${name}`, { liveAfterFrame: true });
      built.start();
      [...built.sections[1].querySelectorAll('.hd-win__chip')].find((b) => b.textContent === 'Patio').click();
      vi.advanceTimersByTime(100);
      expect(render.mock.calls.map(([name]) => name)).toEqual(['patio']);
    } finally {
      globalThis.requestAnimationFrame = raf;
      vi.useRealTimers();
    }
  });
});

describe('a camera poster is drawn whole or not at all (GLITCH IMG-POP)', () => {
  // A held still is an object URL, read asynchronously: on a busy host the
  // poster was not loaded for the sheet's first frames and popped in under
  // the switched-to camera (uiqa crawl, livingtab@stage, 2026-11-30).
  const img = ({ complete, width = 0, decode }) => {
    const i = document.createElement('img');
    Object.defineProperty(i, 'complete', { configurable: true, get: () => complete });
    Object.defineProperty(i, 'naturalWidth', { configurable: true, get: () => width });
    if (decode) i.decode = decode;
    return i;
  };

  it('one still loading stays clear until this element has decoded it', async () => {
    let done;
    const poster = img({ complete: false, decode: () => new Promise((resolve) => { done = resolve; }) });
    posterWhenDecoded(poster);
    expect(poster.classList.contains('hd-decoding')).toBe(true);
    await Promise.resolve();
    expect(poster.classList.contains('hd-decoding')).toBe(true);
    done();
    await new Promise((r) => setTimeout(r, 0));
    expect(poster.classList.contains('hd-decoding')).toBe(false);
  });

  it('one ready as it is set is drawn in this frame, never hidden for a frame', () => {
    const decode = vi.fn(() => Promise.resolve());
    const poster = img({ complete: true, width: 640, decode });
    posterWhenDecoded(poster);
    expect(poster.classList.contains('hd-decoding')).toBe(false);
    expect(decode).not.toHaveBeenCalled();
  });

  it('one that fails is let go clear (a broken picture with no alt draws nothing)', async () => {
    const poster = img({ complete: false, decode: () => Promise.reject(new Error('EncodingError')) });
    posterWhenDecoded(poster);
    expect(poster.classList.contains('hd-decoding')).toBe(true);
    await new Promise((r) => setTimeout(r, 0));
    expect(poster.classList.contains('hd-decoding')).toBe(false);
  });

  it('the sheet puts every poster it mounts through it: switching to a camera not yet loaded', async () => {
    const proto = globalThis.HTMLImageElement.prototype;
    const had = Object.getOwnPropertyDescriptor(proto, 'decode');
    let done;
    proto.decode = () => new Promise((resolve) => { done = resolve; });
    try {
      const cams = [{ camera: 'front_porch', label: 'Front door' }, { camera: 'patio', label: 'Patio' }];
      const built = cameraSheet({}, 'front_porch', cams, () => document.createElement('div'), (name) => `blob:x/${name}`);
      built.start();
      const [holder, switcher] = built.sections;
      [...switcher.querySelectorAll('.hd-win__chip')].find((b) => b.textContent === 'Patio').click();
      const poster = holder.querySelector('img.hd-win__camera-poster');
      expect(poster.getAttribute('src')).toBe('blob:x/patio');
      expect(poster.classList.contains('hd-decoding')).toBe(true);
      done();
      await new Promise((r) => setTimeout(r, 0));
      expect(poster.classList.contains('hd-decoding')).toBe(false);
    } finally {
      if (had) Object.defineProperty(proto, 'decode', had);
      else delete proto.decode;
    }
  });
});

describe('a blind has its own sheet', () => {
  const live = (extra = {}) => ({
    states: { 'cover.big': { state: 'open', attributes: { current_position: 83, supported_features: 15, friendly_name: 'Big Main Window', ...extra } } },
    callService: vi.fn(),
  });

  it('shows where it is and moves it, instead of a read-only card', () => {
    const l = live();
    const sheet = sheetFor(l, 'cover.big');
    expect(sheet.icon).toBe('cover');
    sheet.paint(l.states);
    const root = document.createElement('div');
    root.append(...sheet.sections);
    expect(root.querySelector('.hd-win__big-value').textContent).toBe('83% open');
    const labels = [...root.querySelectorAll('.hd-win__chip')].map((b) => b.textContent);
    expect(labels).toEqual(['Open', 'Stop', 'Close']);
    root.querySelectorAll('.hd-win__chip')[2].click();
    expect(l.callService).toHaveBeenCalledWith('cover', 'close_cover', { target: { entity_id: 'cover.big' }, serviceData: {} });
  });

  it('a garage door is still a door: its sheet is the doors sheet', () => {
    const l = live({ device_class: 'garage' });
    expect(sheetFor(l, 'cover.big').icon).not.toBe('cover');
  });

  it('a blind without positions gets open and close only', () => {
    const l = { states: { 'cover.b': { state: 'closed', attributes: { supported_features: 3 } } }, callService: vi.fn() };
    const sheet = coverSheet(l, 'cover.b');
    const root = document.createElement('div');
    root.append(...sheet.sections);
    expect(root.querySelector('.hd-slider')).toBeNull();
    expect([...root.querySelectorAll('.hd-win__chip')].map((b) => b.textContent)).toEqual(['Open', 'Close']);
  });
});

describe('a fan shows the speeds it really has', () => {
  it('preset-only speeds are buttons, the current one lit; no empty slider', () => {
    const l = { states: { 'fan.bed': { state: 'on', attributes: { preset_modes: ['1', '2', '3'], percentage: null, preset_mode: '2' } } }, callService: vi.fn() };
    const sheet = sheetFor(l, 'fan.bed');
    const root = document.createElement('div');
    root.append(...sheet.sections);
    sheet.paint(l.states);
    expect(root.querySelector('.hd-slider')).toBeNull();
    const lit = [...root.querySelectorAll('.hd-win__chip.is-solid')].map((b) => b.textContent);
    expect(lit).toEqual(['2']);
    root.querySelectorAll('.hd-win__chip')[2].click();
    expect(l.callService).toHaveBeenCalledWith('fan', 'set_preset_mode', { target: { entity_id: 'fan.bed' }, serviceData: { preset_mode: '3' } });
  });

  it('a fan with a percentage keeps its slider', () => {
    const l = { states: { 'fan.ac': { state: 'on', attributes: { percentage: 50, preset_modes: ['low', 'auto'] } } }, callService: vi.fn() };
    const root = document.createElement('div');
    root.append(...sheetFor(l, 'fan.ac').sections);
    expect(root.querySelector('.hd-slider')).not.toBeNull();
    expect([...root.querySelectorAll('.hd-win__chip')].map((b) => b.textContent)).toEqual(['Low', 'Auto']);
  });
});

describe('a garage door on a house-wide board', () => {
  it('is a door: its tile opens the doors sheet, and it is never a blind with "Open all"', async () => {
    const { default: widget } = await import('./window.js');
    const states = {
      // As the house's ratgdo reports it: no device_class at all.
      'cover.garage_door': { state: 'closed', attributes: { friendly_name: 'Garage Door', current_position: 0, supported_features: 15 } },
      'cover.blind': { state: 'open', attributes: { friendly_name: 'Big Main Window', current_position: 80 } },
      'light.k': { state: 'on', attributes: { friendly_name: 'Kitchen Lights', brightness: 40 } },
      'light.o': { state: 'off', attributes: { friendly_name: 'Office Lights' } },
    };
    const calls = [];
    const root = widget.render({
      states,
      config: {
        tiles: [
          { kind: 'cover', label: 'Garage', entity: 'cover.garage_door', entities: ['cover.garage_door'] },
          { kind: 'light', label: 'Lights', entities: ['light.k', 'light.o'] },
          { kind: 'cover', label: 'Blinds', entities: ['cover.blind'] },
        ],
      },
      api: {},
      callService: (...a) => calls.push(a),
    });
    document.body.append(root);
    const tile = (label) => [...root.querySelectorAll('.hd-win__tile')].find((t) => t.textContent.includes(label));

    tile('Garage').click();
    expect(root.querySelector('.hd-win__overlay:not(.is-closing):not(.is-under) .hd-win__section-title').textContent).toBe('Doors');
    root.querySelector('.hd-win__overlay:not(.is-closing):not(.is-under) .hd-win__close').click();

    tile('Blinds').click();
    const sheet = root.querySelector('.hd-win__overlay:not(.is-closing):not(.is-under) .hd-win__sheet');
    expect(sheet.textContent).not.toContain('Garage');
    // Every room's lights on one board: each row keeps its room.
    const names = [...sheet.querySelectorAll('.hd-win__row-open')].map((b) => b.textContent);
    expect(names.some((n) => n.startsWith('Kitchen Lights'))).toBe(true);
    expect(names.some((n) => n.startsWith('Office Lights'))).toBe(true);
    [...sheet.querySelectorAll('button')].find((b) => b.textContent === 'Open all').click();
    expect(calls.flatMap((c) => [c[2]?.target?.entity_id].flat())).not.toContain('cover.garage_door');
    root._destroy();
  });

  it('its own sheet is the doors sheet, never a blind sheet with a one-tap Open', () => {
    const live = { states: { 'cover.garage_door': { state: 'closed', attributes: { current_position: 0, supported_features: 15 } } }, callService: vi.fn() };
    const sheet = sheetFor(live, 'cover.garage_door');
    expect(sheet.icon).toBe('lock');
  });
});

describe('doors and gates', () => {
  it('a contact sensor reads as its door, open or closed, with nothing to press', () => {
    const live = { states: {
      'binary_sensor.back_gate_sensor_door': { state: 'on', attributes: { friendly_name: 'Back Gate Sensor Door', device_class: 'door' } },
      'binary_sensor.front_door_sensor_door': { state: 'off', attributes: { friendly_name: 'Front Door Sensor Door', device_class: 'door' } },
    }, callService: vi.fn() };
    const sheet = locksSheet(live, ['binary_sensor.back_gate_sensor_door', 'binary_sensor.front_door_sensor_door']);
    const root = document.createElement('div');
    root.append(...sheet.sections);
    sheet.paint(live.states);
    expect(root.textContent).toContain('Back gate');
    expect(root.textContent).toContain('Open');
    expect(root.textContent).toContain('Front door');
    expect(root.querySelectorAll('button').length).toBe(0);
  });

  it('an open gate is not "All secure" on the glance', async () => {
    const { default: widget } = await import('./window.js');
    const root = widget.render({
      states: { 'binary_sensor.back_gate_sensor_door': { state: 'on', attributes: { friendly_name: 'Back Gate Sensor Door' } },
        'lock.front': { state: 'locked', attributes: { friendly_name: 'Front Door' } } },
      config: { tiles: [], locks: { entities: ['lock.front', 'binary_sensor.back_gate_sensor_door'] } },
      api: {}, callService: () => {},
    });
    document.body.append(root);
    expect(root.querySelector('.hd-win__pill').textContent).toBe('Back gate open');
    root._destroy();
  });
});

describe('the house menu', () => {
  it('holds what the old pages had, each opening in the window with Back to the menu', async () => {
    const { default: widget } = await import('./window.js');
    const root = widget.render({
      states: {
        'todo.shopping_list': { state: '2', attributes: { friendly_name: 'Shopping List' } },
        'calendar.family': { state: 'off', attributes: {} },
        'weather.home': { state: 'sunny', attributes: { temperature: 60 } },
        'person.alex': { state: 'home', attributes: { friendly_name: 'Alex' } },
        'media_player.kitchen': { state: 'idle', attributes: {} },
      },
      config: { tiles: [], cameras: [{ camera: 'front_porch', label: 'Front door' }], speakers: ['media_player.kitchen'], weather: 'weather.home' },
      api: { getTodoItems: async () => [], musicPlayers: async () => ({ players: [] }) },
      callService: () => {},
    });
    document.body.append(root);
    root.querySelector('.hd-win__more').click();
    const labels = [...root.querySelectorAll('.hd-win__overlay:not(.is-closing):not(.is-under) .hd-win__house .hd-win__chip')].map((b) => b.textContent);
    expect(labels).toEqual(['Cameras', 'Music', 'Music mode', 'Watch', 'Shopping list', 'Recipes', 'Meals', 'Calendar', 'Weather', 'People', 'Chores']);
    const open = (label) => [...root.querySelectorAll('.hd-win__overlay:not(.is-closing):not(.is-under) .hd-win__house .hd-win__chip')].find((b) => b.textContent === label).click();
    open('Cameras');
    expect(root.querySelectorAll('.hd-win__camcell').length).toBe(1);
    root.querySelector('.hd-win__back').click();
    expect(root.querySelector('.hd-win__overlay:not(.is-closing):not(.is-under) .hd-win__house')).not.toBeNull();
    // Each opens in the window's frame, titled, with Back to the menu.
    for (const label of ['Watch', 'Calendar', 'Weather', 'People']) {
      open(label);
      // Watch's first-ever open builds it, parks it until it is still, then slides it in (window-open.js openUnbuilt).
      // Its code is on demand too (widgets/media-center-lazy.js): the open waits for it.
      if (label === 'Watch') {
        const { mediaCenterPart } = await import('../widgets/media-center-lazy.js');
        await mediaCenterPart.load();
        await new Promise((resolve) => { setTimeout(resolve, 900); });
      }
      // The calendar's code is on demand (window-calendar.js): a tap before it
      // is in opens the sheet once it is.
      if (label === 'Calendar') {
        const { calendarPart } = await import('./window-house.js');
        await calendarPart.load();
      }
      expect(root.querySelector('.hd-win__overlay:not(.is-closing):not(.is-under):not(.is-parked) .hd-win__section-title').textContent).toContain(label === 'Watch' ? 'Watch something' : label);
      root.querySelector('.hd-win__back').click();
      expect(root.querySelector('.hd-win__overlay:not(.is-closing):not(.is-under) .hd-win__house')).not.toBeNull();
    }
    // People: a row each, where they are.
    open('People');
    expect(root.querySelector('.hd-win__row--person').textContent).toContain('Alex');
    expect(root.querySelector('.hd-win__row--person').textContent).toContain('Home');
    root._destroy();
  });
});

describe('the house menu\'s Volume', () => {
  const menu = async (api) => {
    const { default: widget } = await import('./window.js');
    const root = widget.render({ states: {}, config: { tiles: [] }, panelId: 'livingroomtab', api, callService: () => {} });
    document.body.append(root);
    await new Promise((r) => setTimeout(r, 0));
    root.querySelector('.hd-win__more').click();
    return root;
  };
  const labels = (root) => [...root.querySelectorAll('.hd-win__overlay:not(.is-closing):not(.is-under) .hd-win__house .hd-win__chip')].map((b) => b.textContent);

  it('is there on a screen with a volume, and opens at its levels', async () => {
    const levels = { replies: 70, announcements: 40, calls: 90, alarms: 60 };
    const api = { volume: vi.fn(async () => ({ percent: 70, levels })), setVolume: vi.fn(async () => ({})) };
    const root = await menu(api);
    expect(labels(root)).toContain('Volume');
    [...root.querySelectorAll('.hd-win__overlay:not(.is-closing):not(.is-under) .hd-win__house .hd-win__chip')].find((b) => b.textContent === 'Volume').click();
    const shown = [...root.querySelectorAll('.hd-win__overlay:not(.is-closing):not(.is-under) .hd-sleep__level')].map((n) => n.textContent);
    expect(shown).toEqual(['70%', '40%', '90%', '60%']);
    root._destroy();
  });

  it('is not there on a Pi (no volume to set)', async () => {
    const root = await menu({ volume: vi.fn(async () => { throw new Error('409'); }) });
    expect(labels(root)).not.toContain('Volume');
    root._destroy();
  });
});

describe('a door with a lock and a contact', () => {
  it('is one row: "Locked · closed"', () => {
    const live = { states: {
      'lock.front_door_lock': { state: 'locked', attributes: { friendly_name: 'Front Door Lock' } },
      'binary_sensor.front_door_sensor_door': { state: 'off', attributes: { friendly_name: 'Front Door Sensor Door' } },
      'binary_sensor.back_gate_sensor_door': { state: 'off', attributes: { friendly_name: 'Back Gate Sensor Door' } },
    }, callService: vi.fn() };
    const sheet = locksSheet(live, ['lock.front_door_lock', 'binary_sensor.front_door_sensor_door', 'binary_sensor.back_gate_sensor_door']);
    const root = document.createElement('div');
    root.append(...sheet.sections);
    sheet.paint(live.states);
    const rowsText = [...root.querySelectorAll('.hd-win__row')].map((r) => r.textContent);
    expect(rowsText.length).toBe(2);
    expect(rowsText[0]).toContain('Locked · closed');
    expect(rowsText[1]).toContain('Back gate');
  });
});

describe('the car in People', () => {
  it('reads battery, range, locked, charging and where, with nothing to press', async () => {
    const { default: widget } = await import('./window.js');
    const root = widget.render({
      states: {
        'person.alex': { state: 'home', attributes: { friendly_name: 'Alex' } },
        'sensor.car_battery_level': { state: '31', attributes: { unit_of_measurement: '%' } },
        'sensor.car_battery_range': { state: '86.91', attributes: { unit_of_measurement: 'mi' } },
        'lock.car_lock': { state: 'locked', attributes: {} },
        'sensor.car_charging': { state: 'disconnected', attributes: {} },
        'device_tracker.car_location': { state: 'not_home', attributes: {} },
      },
      config: { tiles: [], people: { entities: ['person.alex'] }, car: { name: 'Car', battery: 'sensor.car_battery_level',
        range: 'sensor.car_battery_range', lock: 'lock.car_lock', charging: 'sensor.car_charging', location: 'device_tracker.car_location' } },
      api: {}, callService: () => {},
    });
    document.body.append(root);
    root.querySelector('.hd-win__face').click();
    const text = root.querySelector('.hd-win__overlay:not(.is-closing):not(.is-under) .hd-win__sheet').textContent;
    for (const want of ['Car', '31%', '87 mi', 'Locked', 'Disconnected', 'Away']) expect(text).toContain(want);
    root._destroy();
  });
});

describe('what the old boards had and the window lost (2026-10-29)', () => {
  const board = (states, config) => import('./window.js').then(({ default: widget }) => {
    const calls = [];
    const root = widget.render({
      states,
      config: { tiles: [], ...config },
      api: {},
      callService: (domain, service, data) => calls.push([`${domain}.${service}`, data?.target?.entity_id]),
    });
    document.body.append(root);
    const open = (label) => [...root.querySelectorAll('.hd-win__overlay:not(.is-closing):not(.is-under) .hd-win__house .hd-win__chip')].find((b) => b.textContent === label).click();
    return { root, calls, open };
  });

  it('the garage remotes: a switch in Doors, lit while they work, one tap each way', () => {
    const live = { states: {
      'cover.garage_door': { state: 'closed', attributes: {} },
      'lock.garage_door_lock': { state: 'unlocked', attributes: { friendly_name: 'Garage Door Lock' } },
    }, callService: vi.fn() };
    const sheet = locksSheet(live, ['cover.garage_door'], ['lock.garage_door_lock']);
    const root = document.createElement('div');
    root.append(...sheet.sections);
    sheet.paint(live.states);
    const remotes = [...root.querySelectorAll('.hd-win__row')].find((r) => r.textContent.includes('Garage remotes'));
    expect(remotes.textContent).toContain('Working');
    expect(remotes.textContent).not.toContain('Unlock');
    expect(remotes.querySelector('.hd-win__switch').classList.contains('is-on')).toBe(true);
    remotes.querySelector('.hd-win__switch').click();
    expect(live.callService.mock.calls[0].slice(0, 2)).toEqual(['lock', 'lock']);
    expect(remotes.textContent).toContain('Locked out');
  });

  it('Heating & cooling: every thermostat, its own sheet a tap away, and each room\'s temperature', async () => {
    const { root, open } = await board({
      'climate.main_floor': { state: 'heat', attributes: { friendly_name: 'Main Floor', temperature: 67, current_temperature: 66, hvac_modes: ['off', 'heat'] } },
      'climate.kitchen_window_air_conditioner': { state: 'off', attributes: { friendly_name: 'Window AC', hvac_modes: ['off', 'cool'] } },
      'sensor.office_temperature': { state: '72.86', attributes: { unit_of_measurement: '°F', device_class: 'temperature' } },
    }, {
      climate: { entities: ['climate.main_floor', 'climate.kitchen_window_air_conditioner'] },
      rooms: [{ label: 'Office', lights: [], sensors: ['sensor.office_temperature'] }],
    });
    root.querySelector('.hd-win__more').click();
    open('Heating & cooling');
    const text = root.querySelector('.hd-win__overlay:not(.is-closing):not(.is-under)').textContent;
    for (const want of ['Main Floor', 'Heat to 67° · now 66°', 'Window AC', 'Off', 'Office', '73°F']) expect(text).toContain(want);
    root.querySelector('.hd-win__row-open').click();
    expect(root.querySelector('.hd-win__stepper')).not.toBeNull();
    root.querySelector('.hd-win__back').click();
    expect(root.querySelector('.hd-win__overlay:not(.is-closing):not(.is-under)').textContent).toContain('Window AC');
    root._destroy();
  });

  it('Rooms: the phone\'s old room pages — each room\'s lights with its own scenes, fan, TV and readings', async () => {
    const { root, calls, open } = await board({
      'light.office_lights': { state: 'on', attributes: { friendly_name: 'Office Lights', brightness: 128 } },
      'light.office_office_wall_lights': { state: 'off', attributes: { friendly_name: 'Office Wall Lights' } },
      'scene.office_off': { state: 'scening', attributes: { friendly_name: 'Office Off' } },
      'fan.master_bedroom_fan': { state: 'on', attributes: { friendly_name: 'Ceiling Fan', preset_mode: '2' } },
      'media_player.office_tv_2': { state: 'playing', attributes: { friendly_name: 'Office TV' } },
      'binary_sensor.lr_occupancy': { state: 'on', attributes: { friendly_name: 'Living Room Presence', device_class: 'occupancy' } },
    }, {
      rooms: [
        { label: 'Office', lights: ['light.office_lights', 'light.office_office_wall_lights'], scenes: [{ entity: 'scene.office_off', label: 'Off' }],
          media: [{ entity: 'media_player.office_tv_2', tv_room: 'office' }] },
        { label: 'Bedroom', fans: ['fan.master_bedroom_fan'] },
        { label: 'Living room', sensors: ['binary_sensor.lr_occupancy'] },
      ],
    });
    root.querySelector('.hd-win__more').click();
    open('Rooms');
    expect([...root.querySelectorAll('.hd-win__overlay:not(.is-closing):not(.is-under) .hd-win__house .hd-win__chip')].map((b) => b.textContent)).toEqual(['Office', 'Bedroom', 'Living room']);
    open('Office');
    const text = root.querySelector('.hd-win__overlay:not(.is-closing):not(.is-under)').textContent;
    for (const want of ['Wall Lights', 'Off', 'All off', 'Office TV', 'Playing']) expect(text).toContain(want);
    // The room's brightness bar shows where its lights are (it sat empty at 24%).
    expect(root.querySelector('.hd-win__overlay:not(.is-closing):not(.is-under) .hd-win__master--light').getAttribute('aria-valuenow')).toBe('50');
    [...root.querySelectorAll('.hd-win__overlay:not(.is-closing):not(.is-under) .hd-win__chip')].find((b) => b.textContent === 'Off').click();
    expect(calls).toContainEqual(['scene.turn_on', 'scene.office_off']);
    // A member's own sheet comes Back to the room, the room Back to the list.
    root.querySelector('.hd-win__overlay:not(.is-closing):not(.is-under) .hd-win__row-open').click();
    root.querySelector('.hd-win__back').click();
    expect(root.querySelector('.hd-win__overlay:not(.is-closing):not(.is-under)').textContent).toContain('Office TV');
    root.querySelector('.hd-win__back').click();
    open('Bedroom');
    expect(root.querySelector('.hd-win__overlay:not(.is-closing):not(.is-under)').textContent).toContain('On · 2');
    root.querySelector('.hd-win__back').click();
    open('Living room');
    expect(root.querySelector('.hd-win__overlay:not(.is-closing):not(.is-under)').textContent).toContain('Somebody here');
    root._destroy();
  });

  it('Rooms: a room with nothing in it says so, under its name, not a blank page', async () => {
    const { root, open } = await board({}, { rooms: [{ label: 'Garage', lights: [] }] });
    root.querySelector('.hd-win__more').click();
    open('Rooms');
    open('Garage');
    const top = root.querySelector('.hd-win__overlay:not(.is-closing):not(.is-under)');
    expect(top.querySelector('.hd-win__section-title')?.textContent).toBe('Garage');
    expect(top.textContent).toContain('Nothing in this room yet');
    root._destroy();
  });

  it('People: the phones\' batteries; the car: its cable and the charge switch', async () => {
    const { root, calls } = await board({
      'person.alex': { state: 'home', attributes: { friendly_name: 'Alex' } },
      'sensor.alexs_iphone_battery_level': { state: '80', attributes: { unit_of_measurement: '%' } },
      'switch.car_charge': { state: 'off', attributes: {} },
      'binary_sensor.car_charge_cable': { state: 'on', attributes: {} },
    }, {
      people: { entities: ['person.alex'], phones: [{ person: 'person.alex', entity: 'sensor.alexs_iphone_battery_level' }] },
      car: { name: 'Car', cable: 'binary_sensor.car_charge_cable', charge_switch: 'switch.car_charge' },
    });
    root.querySelector('.hd-win__face').click();
    const sheet = root.querySelector('.hd-win__overlay:not(.is-closing):not(.is-under) .hd-win__sheet');
    expect(sheet.querySelector('.hd-win__row--person').textContent).toContain('phone 80%');
    expect(sheet.textContent).toContain('Plugged in');
    const charge = [...sheet.querySelectorAll('.hd-win__row')].find((r) => r.textContent.startsWith('Charge'));
    charge.querySelector('.hd-win__switch').click();
    expect(calls).toContainEqual(['switch.toggle', 'switch.car_charge']);
    expect(charge.textContent).toContain('On');
    root._destroy();
  });
});

describe('what the independent review found (2026-10-29)', () => {
  it('a heat/cool thermostat steps the end its chip picks, never to its minimum', async () => {
    const { climateSheet } = await import('./window-sheets.js');
    const calls = [];
    const live = { states: { 'climate.c': { state: 'heat_cool', attributes: { temperature: null, target_temp_low: 66, target_temp_high: 74, min_temp: 45, hvac_modes: ['off', 'heat_cool'] } } },
      callService: (d, s, data) => calls.push([`${d}.${s}`, data?.serviceData]) };
    const sheet = climateSheet(live, 'climate.c');
    const root = document.createElement('div');
    root.append(...sheet.sections);
    sheet.paint(live.states);
    expect(root.querySelector('.hd-win__big-value').textContent).toBe('66–74°');
    const plus = [...root.querySelectorAll('.hd-win__chip')].find((b) => b.getAttribute('aria-label') === 'Warmer');
    expect(plus.disabled).toBe(false);
    plus.click();
    // Both ends in one call, as Home Assistant wants; never `temperature`.
    expect(calls).toEqual([['climate.set_temperature', { target_temp_low: 67, target_temp_high: 74 }]]);
    [...root.querySelectorAll('.hd-win__chip')].find((b) => b.textContent === 'Cool to').click();
    const minus = [...root.querySelectorAll('.hd-win__chip')].find((b) => b.getAttribute('aria-label') === 'Cooler');
    minus.click();
    expect(calls.at(-1)).toEqual(['climate.set_temperature', { target_temp_low: 67, target_temp_high: 73 }]);
    expect(root.querySelector('.hd-win__big-value').textContent).toBe('67–73°');
  });

  it('tiles and rows say states in words', async () => {
    const { tileValue } = await import('./window.js');
    const { stateWords } = await import('./window-parts.js');
    expect(tileValue({ kind: 'climate', entity: 'climate.c' }, { 'climate.c': { state: 'off', attributes: {} } }).value).toBe('Off');
    expect(tileValue({ kind: 'climate', entity: 'climate.c' }, { 'climate.c': { state: 'heat_cool', attributes: {} } }).value).toBe('Heat & cool');
    expect(stateWords({ state: 'not_home' })).toBe('Away');
    expect(stateWords({ state: 'unavailable' })).toBe('—');
    expect(stateWords({ state: '21.5', attributes: { unit_of_measurement: '°C' } })).toBe('21.5 °C');
    expect(stateWords('some_new_state')).toBe('Some new state');
  });

  it('a quick second tap on the garage remotes undoes the first', () => {
    const live = { states: {
      'cover.garage_door': { state: 'closed', attributes: {} },
      'lock.garage_door_lock': { state: 'unlocked', attributes: {} },
    }, callService: vi.fn() };
    const sheet = locksSheet(live, ['cover.garage_door'], ['lock.garage_door_lock']);
    const root = document.createElement('div');
    root.append(...sheet.sections);
    sheet.paint(live.states);
    const sw = [...root.querySelectorAll('.hd-win__row')].find((r) => r.textContent.includes('Garage remotes')).querySelector('.hd-win__switch');
    sw.click();
    sw.click();
    expect(live.callService.mock.calls.map((c) => c[1])).toEqual(['lock', 'unlock']);
  });
});

describe('a press Home Assistant refuses', () => {
  it('says so on the glass and is not an unhandled rejection', async () => {
    const { default: widget } = await import('./window.js');
    const refused = Object.assign(new Error('Too many service calls; slow down'), { code: 'rate_limited' });
    const root = widget.render({
      states: { 'scene.k': { state: 'x', attributes: {} } },
      config: { tiles: [{ kind: 'scene', entity: 'scene.k', label: 'Relax' }] },
      api: {},
      callService: () => Promise.reject(refused),
    });
    document.body.append(root);
    root.querySelector('.hd-win__tile').click();
    await new Promise((r) => setTimeout(r, 0));
    expect(root.querySelector('.hd-win__note')?.textContent).toMatch(/a lot of presses/);
    expect(root.querySelector('.hd-win__note').classList.contains('is-low')).toBe(false);
    root._destroy();
  });

  it('names the thing that did not answer', async () => {
    const { default: widget } = await import('./window.js');
    const root = widget.render({
      states: { 'scene.k': { state: 'x', attributes: { friendly_name: 'Evening' } } },
      config: { tiles: [{ kind: 'scene', entity: 'scene.k', label: 'Relax' }] },
      api: {},
      callService: () => Promise.reject(new Error('Service call timed out')),
    });
    document.body.append(root);
    root.querySelector('.hd-win__tile').click();
    await new Promise((r) => setTimeout(r, 0));
    expect(root.querySelector('.hd-win__note')?.textContent).toBe('Evening did not respond: try again');
    root._destroy();
  });

  it('over an open sheet, the note sits at the foot, clear of Back and close', async () => {
    const { default: widget } = await import('./window.js');
    const root = widget.render({
      states: { 'light.k': { state: 'on', attributes: { friendly_name: 'K', brightness: 128 } } },
      config: { tiles: [{ kind: 'light', entities: ['light.k'], label: 'Kitchen lights', scenes: [{ entity: 'scene.r', label: 'Relax' }] }] },
      api: {},
      callService: () => Promise.reject(Object.assign(new Error('no'), { code: 'not_allowed' })),
    });
    document.body.append(root);
    root.querySelector('.hd-win__tile').click();
    [...root.querySelectorAll('.hd-win__overlay:not(.is-closing):not(.is-under) .hd-win__chip')].find((b) => b.textContent === 'Relax').click();
    await new Promise((r) => setTimeout(r, 0));
    expect(root.querySelector('.hd-win__note').classList.contains('is-low')).toBe(true);
    root._destroy();
  });
});

describe('a thermostat a floor away, read beside the room it heats (2026-11-02)', () => {
  const states = {
    'climate.main': { state: 'heat', attributes: { temperature: 70, current_temperature: 68, hvac_action: 'heating', hvac_modes: ['off', 'heat'] } },
    'sensor.bedroom_temp': { state: '67.28' },
  };

  it('the tile shows the set point and what it is here', async () => {
    const { tileValue } = await import('./window.js');
    const tile = { kind: 'climate', entity: 'climate.main', entities: ['climate.main', 'sensor.bedroom_temp'] };
    expect(tileValue(tile, states)).toEqual({ value: '70°', unit: ' · 67° here' });
  });

  it('without a room sensor the tile is as it was', async () => {
    const { tileValue } = await import('./window.js');
    expect(tileValue({ kind: 'climate', entity: 'climate.main' }, states)).toEqual({ value: '70°', unit: undefined });
  });

  it('an unavailable room sensor is simply left out', async () => {
    const { tileValue } = await import('./window.js');
    const tile = { kind: 'climate', entity: 'climate.main', entities: ['climate.main', 'sensor.bedroom_temp'] };
    expect(tileValue(tile, { ...states, 'sensor.bedroom_temp': { state: 'unavailable' } }).unit).toBeUndefined();
  });

  it('the sheet says here first, then the thermostat', async () => {
    const { climateSheet } = await import('./window-sheets.js');
    const sheet = climateSheet({ states, callService: () => {} }, 'climate.main', { reading: ['sensor.bedroom_temp'] });
    const root = document.createElement('div');
    root.append(...sheet.sections);
    sheet.paint(states);
    expect(root.textContent).toContain('Here 67° · Thermostat 68° · Heating');
  });
});

describe('the cameras grid', () => {
  it('draws each still only once it is decoded, and lets the stills go when it closes', async () => {
    const made = [];
    const revoked = [];
    const decoded = [];
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, headers: new Headers(), blob: async () => new Blob(['x']) })));
    const had = { create: URL.createObjectURL, revoke: URL.revokeObjectURL, decode: globalThis.Image.prototype.decode };
    URL.createObjectURL = () => { made.push(`blob:${made.length}`); return made.at(-1); };
    URL.revokeObjectURL = (u) => { revoked.push(u); };
    let release;
    const gate = new Promise((r) => { release = r; });
    globalThis.Image.prototype.decode = function decodeStill() {
      decoded.push(this.src);
      return gate;
    };
    const { default: widget } = await import('./window.js');
    const root = widget.render({
      states: {},
      config: { tiles: [], cameras: [{ camera: 'front_porch', label: 'Front door' }, { camera: 'yard', label: 'Yard' }] },
      frigate: { snapshotUrl: (c) => `/snap/${c}` },
      api: {},
      callService: () => {},
    });
    document.body.append(root);
    root.querySelector('.hd-win__more').click();
    [...root.querySelectorAll('.hd-win__overlay:not(.is-closing):not(.is-under) .hd-win__house .hd-win__chip')].find((b) => b.textContent === 'Cameras').click();
    const cells = () => [...root.querySelectorAll('.hd-win__overlay:not(.is-parked) .hd-win__camcell')];
    // A kept page (window-menu.js camerasPage): its fresh stills are read once
    // it has risen, not under its slide.
    expect(decoded.length).toBe(0);
    await new Promise((r) => setTimeout(r, 400));
    for (let i = 0; i < 5; i += 1) await new Promise((r) => setTimeout(r, 0));
    expect(decoded.length).toBe(2);
    // Not drawn while it decodes...
    expect(cells().map((c) => c.style.backgroundImage)).toEqual(['', '']);
    release();
    for (let i = 0; i < 5; i += 1) await new Promise((r) => setTimeout(r, 0));
    // ...drawn once it has (faded in over the placeholder, core/snapshot.js paintStill).
    await new Promise((r) => setTimeout(r, 400));
    expect(cells().every((c) => c.style.backgroundImage.startsWith('url('))).toBe(true);
    root.querySelector('.hd-win__overlay:not(.is-closing):not(.is-under) .hd-win__close').click();
    await new Promise((r) => setTimeout(r, 400));
    // Each camera's latest still stays with the registry, for the next grid's
    // first frame (freed when a newer one supersedes it); nothing else is kept.
    expect(revoked).toEqual([]);
    root.querySelector('.hd-win__more').click();
    [...root.querySelectorAll('.hd-win__overlay:not(.is-closing):not(.is-under) .hd-win__house .hd-win__chip')].find((b) => b.textContent === 'Cameras').click();
    // Opened again: the pictures are there at once, before any camera answers.
    expect(cells().map((c) => c.style.backgroundImage)).toEqual(made.map((m) => `url("${m}")`));
    root._destroy();
    URL.createObjectURL = had.create;
    URL.revokeObjectURL = had.revoke;
    globalThis.Image.prototype.decode = had.decode;
    vi.unstubAllGlobals();
  });
});

describe('a room light Home Assistant cannot reach', () => {
  it('says it is not responding, and its switch does nothing (ERR-9)', async () => {
    const { default: widget } = await import('./window.js');
    const callService = vi.fn(() => Promise.resolve());
    const root = widget.render({
      states: {
        'light.lamp': { state: 'on', attributes: { friendly_name: 'Lamp', brightness: 128 } },
        'light.fan_light': { state: 'unavailable', attributes: { friendly_name: 'Fan light' } },
      },
      config: { tiles: [{ kind: 'light', entities: ['light.lamp', 'light.fan_light'], label: 'Lights' }] },
      api: {},
      callService,
    });
    document.body.append(root);
    root.querySelector('.hd-win__tile--light').click();
    const fan = [...root.querySelectorAll('.hd-win__overlay:not(.is-closing):not(.is-under) .hd-win__row--light')]
      .find((r) => r.textContent.includes('Fan light'));
    expect(fan.textContent).toContain('Not responding');
    expect(fan.textContent).not.toContain('Off');
    const sw = fan.querySelector('.hd-win__switch');
    expect(sw.disabled).toBe(true);
    sw.click();
    expect(callService).not.toHaveBeenCalled();
    root._destroy();
  });
});

describe("a camera sheet's box follows the stream's shape (#250)", () => {
  const frame = (w, h) => {
    const layer = document.createElement('div');
    const video = document.createElement('video');
    Object.defineProperties(video, {
      videoWidth: { value: w }, videoHeight: { value: h }, readyState: { value: 4 }, paused: { value: false },
    });
    layer.appendChild(video);
    return layer;
  };
  const open = (w, h) => {
    vi.useFakeTimers();
    const raf = globalThis.requestAnimationFrame;
    globalThis.requestAnimationFrame = (fn) => setTimeout(fn, 16);
    const built = cameraSheet({}, 'den', [], () => frame(w, h), null);
    built.start();
    vi.advanceTimersByTime(100);
    globalThis.requestAnimationFrame = raf;
    const holder = built.sections[0];
    built.destroy();
    vi.useRealTimers();
    return holder;
  };

  it('stays 16:9 until a frame says otherwise, and takes a 4:3 camera\'s shape from it', () => {
    vi.useFakeTimers();
    const holder = (() => {
      const raf = globalThis.requestAnimationFrame;
      globalThis.requestAnimationFrame = (fn) => setTimeout(fn, 16);
      const built = cameraSheet({}, 'den', [], () => frame(640, 480), null, { liveAfterFrame: true });
      built.start();
      const box = built.sections[0];
      expect(box.style.getPropertyValue('--hd-cam-ratio')).toBe('');
      vi.advanceTimersByTime(100);
      globalThis.requestAnimationFrame = raf;
      built.destroy();
      return box;
    })();
    vi.useRealTimers();
    expect(holder.style.getPropertyValue('--hd-cam-ratio')).toBe('1.3333');
  });

  it('keeps 16:9 for a 16:9 stream and for one wider than that', () => {
    expect(open(1920, 1080).style.getPropertyValue('--hd-cam-ratio')).toBe('');
    expect(open(2560, 1080).style.getPropertyValue('--hd-cam-ratio')).toBe('');
  });
});
