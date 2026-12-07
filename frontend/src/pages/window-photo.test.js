// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { offerAttention } from '../core/attention.js';
import { whenFreeToShow } from '../core/greet.js';
import { nightHint, photoSheet, resultLine, targetChoices } from './window-photo.js';
import windowWidget from './window.js';
import { photoSheetPart } from './window-photo-menu.js';
import { _resetSurfaceManager } from '../core/surface-manager.js';

// One arbiter per test (core/surface-manager.js): a board a test leaves open must not stand in front of the next.
beforeEach(() => _resetSurfaceManager());

const TARGETS = {
  rooms: [
    { id: 'kitchen', name: 'Kitchen', screens: 1, night: false },
    { id: 'bedroom', name: 'Bedroom', screens: 1, night: true },
  ],
  screens: [
    { id: 'kitchen', name: 'Kitchen wall', kind: 'wall', room: 'kitchen', night: false },
    { id: 'bedroom', name: 'Bedroom wall', kind: 'wall', room: 'bedroom', night: true },
    { id: 'tv:living', name: 'Living room TV', kind: 'tv', room: 'living_room', night: false },
  ],
  family_album: 'Our family',
  max_bytes: 1000,
};

const flush = () => new Promise((resolve) => setTimeout(resolve, 0));

function photo(name = 'IMG_0001.jpg', { size = 500, type = 'image/jpeg' } = {}) {
  const file = new File(['x'.repeat(size)], name, { type });
  return file;
}

/** Choose a file the way the picker does: set the input's files and fire change. */
function choose(root, file) {
  const input = root.querySelector('.hd-win__photo-input');
  Object.defineProperty(input, 'files', { value: [file], configurable: true });
  input.dispatchEvent(new Event('change'));
}

async function openSheet(api) {
  const built = photoSheet(api);
  const root = document.createElement('div');
  root.append(...built.sections);
  document.body.append(root);
  built.start();
  await flush();
  return { built, root, send: () => [...root.querySelectorAll('.hd-win__chip')].find((c) => c.textContent === 'Send') };
}

beforeEach(() => {
  globalThis.URL.createObjectURL = vi.fn(() => 'blob:preview');
  globalThis.URL.revokeObjectURL = vi.fn();
});

afterEach(() => {
  document.body.replaceChildren();
});

describe('the keyboard', () => {
  it('keeps Send in the caption\'s own row, so a phone\'s keyboard never hides one without the other (WK-3)', async () => {
    const api = { photoTargets: vi.fn(async () => TARGETS), sendPhoto: vi.fn() };
    const { root, send } = await openSheet(api);
    const caption = root.querySelector('.hd-win__photo-caption');
    expect(caption.parentElement.classList.contains('hd-win__photo-send')).toBe(true);
    expect(send().parentElement).toBe(caption.parentElement);
  });
});

describe('the words', () => {
  it('says how many screens it is on, and where night kept it off', () => {
    expect(resultLine({ shown: 4 })).toBe('On 4 screens');
    expect(resultLine({ shown: 1 })).toBe('On 1 screen');
    expect(resultLine({ shown: 0 })).toBe('No screen could show it right now');
    expect(resultLine({ shown: 2, held: ['Bedroom wall'] })).toBe('On 2 screens. Not on Bedroom wall: it is night there');
    expect(resultLine({ shown: 1, held: ['A', 'B', 'C', 'D'] })).toBe('On 1 screen. Not on A, B and 2 more: it is night there');
  });

  it('lists everywhere, then the rooms, then each screen', () => {
    const choices = targetChoices(TARGETS);
    expect(choices.map((c) => c.value)).toEqual([
      'everywhere', 'room:kitchen', 'room:bedroom', 'screen:kitchen', 'screen:bedroom', 'screen:tv:living',
    ]);
    expect(choices[0].night).toBe(true);
  });

  it('says what night will do before you send', () => {
    const [everywhere, , bedroom, , bedroomWall] = targetChoices(TARGETS);
    expect(nightHint(everywhere)).toMatch(/stay dark/);
    expect(nightHint(bedroom)).toMatch(/stay dark/);
    expect(nightHint(bedroomWall)).toMatch(/because you picked it/);
    expect(nightHint(targetChoices(TARGETS)[1])).toBe('');
  });
});

describe('sending a photo from the phone', () => {
  it('picks a photo, a screen, a caption and the family album, and shows the progress and the result', async () => {
    let finish;
    const api = {
      photoTargets: vi.fn(async () => TARGETS),
      sendPhoto: vi.fn((file, fields, onProgress) => new Promise((resolve) => {
        onProgress(0.5);
        finish = () => resolve({ shown: 1, held: [], kept: true, walls: ['kitchen'], tvs: [] });
      })),
    };
    const { root, send } = await openSheet(api);

    // The picker takes any picture, and the camera too (no `capture`, which would force it).
    const input = root.querySelector('.hd-win__photo-input');
    expect(input.getAttribute('accept')).toBe('image/*');
    expect(input.hasAttribute('capture')).toBe(false);
    expect(send().disabled).toBe(true);
    expect(root.textContent).toContain('Also keep in Our family');

    choose(root, photo());
    expect(root.querySelector('.hd-win__photo-preview').getAttribute('src')).toBe('blob:preview');
    expect(send().disabled).toBe(false);

    const kitchenWall = root.querySelector('[data-target="screen:kitchen"]');
    kitchenWall.click();
    expect(root.querySelector('[data-target="screen:kitchen"]').classList.contains('is-solid')).toBe(true);
    expect(root.querySelector('[data-target="everywhere"]').classList.contains('is-solid')).toBe(false);
    root.querySelector('.hd-win__photo-caption').value = '  First snow  ';
    root.querySelector('.hd-win__switch').click();

    send().click();
    expect(api.sendPhoto).toHaveBeenCalledTimes(1);
    const [file, fields] = api.sendPhoto.mock.calls[0];
    expect(file.name).toBe('IMG_0001.jpg');
    expect(fields).toEqual({ target: 'screen:kitchen', caption: 'First snow', keep: 'true' });
    // Going up: the bar and the words, and no second send.
    expect(root.querySelector('.hd-win__photo-progress').hidden).toBe(false);
    expect(root.querySelector('.hd-win__photo-progress i').style.transform).toBe('scaleX(0.5)');
    expect(root.querySelector('.hd-win__photo-status').textContent).toBe('Sending… 50%');
    expect(send().disabled).toBe(true);

    finish();
    await flush();
    expect(root.querySelector('.hd-win__photo-status').textContent).toBe('On 1 screen. Kept in the family album');
    expect(root.querySelector('.hd-win__photo-caption').value).toBe('');
    // Ready for the next one: a new photo is needed first.
    expect(send().disabled).toBe(true);
  });

  it('warns before sending where night will keep it dark', async () => {
    const api = { photoTargets: async () => TARGETS, sendPhoto: vi.fn() };
    const { root } = await openSheet(api);
    expect(root.querySelector('.hd-win__photo-where + .hd-win__photo-note').textContent).toMatch(/stay dark/);
    root.querySelector('[data-target="room:kitchen"]').click();
    expect(root.querySelector('.hd-win__photo-where + .hd-win__photo-note').textContent).toBe('');
  });

  it('refuses a file that is not a photo, or too large, before sending anything', async () => {
    const api = { photoTargets: async () => TARGETS, sendPhoto: vi.fn() };
    const { root, send } = await openSheet(api);
    choose(root, photo('notes.txt', { type: 'text/plain' }));
    expect(root.querySelector('.hd-win__photo-status').textContent).toBe('That is not a photo');
    expect(send().disabled).toBe(true);
    choose(root, photo('huge.jpg', { size: 5000 }));
    expect(root.querySelector('.hd-win__photo-status').textContent).toMatch(/larger than/);
    expect(send().disabled).toBe(true);
    expect(api.sendPhoto).not.toHaveBeenCalled();
  });

  it('says what went wrong, in words, and lets you try again', async () => {
    const api = {
      photoTargets: async () => TARGETS,
      sendPhoto: vi.fn(async () => { throw Object.assign(new Error('x'), { status: 429 }); }),
    };
    const { root, send } = await openSheet(api);
    choose(root, photo());
    send().click();
    await flush();
    const status = root.querySelector('.hd-win__photo-status');
    expect(status.textContent).toMatch(/a lot of photos/);
    expect(status.classList.contains('is-error')).toBe(true);
    expect(root.querySelector('.hd-win__photo-progress').hidden).toBe(true);
    expect(send().disabled).toBe(false);
  });

  it('says so when the house cannot be reached, or has no screens', async () => {
    const down = await openSheet({ photoTargets: async () => { throw new Error('down'); }, sendPhoto: vi.fn() });
    expect(down.root.textContent).toContain('Could not reach the house');
    choose(down.root, photo());
    expect(down.send().disabled).toBe(true);

    const empty = await openSheet({ photoTargets: async () => ({ rooms: [], screens: [] }), sendPhoto: vi.fn() });
    expect(empty.root.textContent).toContain('There are no screens to send to yet');
  });
});

describe('on the house menu and on the walls', () => {
  async function mountWindow(extra = {}) {
    const ctx = {
      states: {}, config: { tiles: [] },
      api: { photoTargets: async () => TARGETS, sendPhoto: vi.fn() },
      ...extra,
    };
    const root = windowWidget.render(ctx);
    document.body.append(root);
    return root;
  }

  it('a phone (no screen token) has Send a photo in the house menu; a wall does not', async () => {
    // The sheet is loaded on demand (window-photo-menu.js); in memory, as after the prefetch.
    await photoSheetPart.load();
    const phone = await mountWindow({ panelId: null });
    phone.querySelector('.hd-win__more').click();
    const entry = [...phone.querySelectorAll('.hd-win__overlay:not(.is-closing):not(.is-under) .hd-win__house .hd-win__chip')].find((c) => c.textContent === 'Send a photo');
    expect(entry).toBeTruthy();
    entry.click();
    await flush();
    // Pushed over the menu: the top page is the photo's, with Back to the menu.
    const top = phone.querySelector('.hd-win__overlay:not(.is-closing):not(.is-under)');
    expect(top.querySelector('.hd-win__section-title').textContent).toBe('Send a photo');
    expect(top.querySelector('.hd-win__back').hidden).toBe(false);
    phone._destroy();

    const wall = await mountWindow({ panelId: 'kitchen' });
    wall.querySelector('.hd-win__more').click();
    expect([...wall.querySelectorAll('.hd-win__overlay:not(.is-closing):not(.is-under) .hd-win__house .hd-win__chip')].map((c) => c.textContent)).not.toContain('Send a photo');
    wall._destroy();
  });

  it('a sent photo is the attention card with the picture, dismissible, for its seconds', async () => {
    vi.useFakeTimers();
    const root = await mountWindow({ panelId: 'kitchen' });
    expect(offerAttention({ type: 'photo', image: '/api/wallpapers/img/u/abc?size=hd', title: 'From Sam',
      message: 'First snow', seconds: 30 })).toBe(true);
    // The card is built once its picture has decoded (window-attention.js, MOT-9).
    for (let i = 0; i < 6; i += 1) await Promise.resolve();
    const card = root.querySelector('.hd-win__attn');
    expect(card.classList.contains('is-photo')).toBe(true);
    expect(card.querySelector('.hd-win__attn-photo').getAttribute('src')).toBe('/api/wallpapers/img/u/abc?size=hd');
    expect(card.querySelector('.hd-win__attn-what b').textContent).toBe('From Sam');
    expect(card.textContent).toContain('First snow');
    vi.advanceTimersByTime(31_000);
    expect(root.querySelector('.hd-win__overlay:not(.is-closing):not(.is-under) .hd-win__attn')).toBeNull();

    offerAttention({ type: 'photo', image: '/x.webp', title: 'From Sam', seconds: 60 });
    for (let i = 0; i < 6; i += 1) await Promise.resolve();
    [...root.querySelectorAll('.hd-win__attn .hd-win__chip')].find((c) => c.textContent === 'Dismiss').click();
    expect(root.querySelector('.hd-win__overlay:not(.is-closing):not(.is-under) .hd-win__attn')).toBeNull();
    root._destroy();
    vi.useRealTimers();
  });
});

describe('the directive waits for a free screen', () => {
  it('shows at once on an idle screen, after the sheet closes on a busy one, and never late', async () => {
    const shown = [];
    const waits = [];
    const activity = { whenIdle: (key, fn, options) => { waits.push({ key, fn, options }); return () => {}; } };
    whenFreeToShow(activity, 'photo', { type: 'photo', seconds: 30 }, (d) => shown.push(d));
    expect(waits[0].key).toBe('photo');
    expect(waits[0].options).toEqual({ quietMs: 1, maxWaitMs: 30_000 });
    waits[0].fn({ overdue: true });
    expect(shown).toEqual([]);
    waits[0].fn({ overdue: false });
    expect(shown).toHaveLength(1);
    whenFreeToShow(null, 'photo', { type: 'photo' }, (d) => shown.push(d));
    expect(shown).toHaveLength(2);
  });
});

describe('showing a photo from the library (#122)', () => {
  const library = () => ({
    photoTargets: vi.fn(async () => TARGETS),
    sendPhoto: vi.fn(),
    photoPickAlbums: vi.fn(async () => ({ albums: [
      { id: 'family', name: 'Family', kind: 'immich' },
      { id: 'trips', name: 'Trips', kind: 'upload' },
    ] })),
    photoPickPhotos: vi.fn(async (album, offset) => (album === 'family'
      ? { album, total: 3, offset, photos: offset ? [{ ref: 'i/c', url: '/api/wallpapers/img/i/c?size=sd', taken: null }] : [
        { ref: 'i/a', url: '/api/wallpapers/img/i/a?size=sd', taken: '2025-05-01' },
        { ref: 'i/b', url: '/api/wallpapers/img/i/b?size=sd', taken: null },
      ] }
      : { album, total: 1, offset, photos: [{ ref: 'u/t', url: '/api/wallpapers/img/u/t?size=sd', taken: null }] })),
    showPhoto: vi.fn(async () => ({ shown: 1, held: ['Bedroom wall'], walls: ['kitchen'], tvs: [] })),
  });
  const chipNamed = (root, text) => [...root.querySelectorAll('.hd-win__chip')].find((c) => c.textContent === text);

  it('offers the library only where the server has one', async () => {
    const { root } = await openSheet({ photoTargets: vi.fn(async () => TARGETS), sendPhoto: vi.fn() });
    expect(chipNamed(root, 'From the library')).toBeUndefined();
  });

  it('picks an album and a photo, and shows it without sending anything up', async () => {
    const api = library();
    const { root } = await openSheet(api);
    chipNamed(root, 'From the library').click();
    await flush();
    // The first album is open, its photos newest first as the server gave them.
    expect(root.querySelector('[data-album="family"]').getAttribute('aria-pressed')).toBe('true');
    expect([...root.querySelectorAll('.hd-win__photo-cell')].map((cell) => cell.dataset.ref)).toEqual(['i/a', 'i/b']);
    expect(root.querySelector('.hd-win__photo-cell').getAttribute('aria-label')).toBe('Photo 1, 2025-05-01');
    // The rest of the album, a page at a time.
    chipNamed(root, '1 more').click();
    await flush();
    expect(api.photoPickPhotos).toHaveBeenLastCalledWith('family', 2);
    expect(root.querySelectorAll('.hd-win__photo-cell')).toHaveLength(3);

    root.querySelector('[data-album="trips"]').click();
    await flush();
    root.querySelector('[data-ref="u/t"]').click();
    expect(root.querySelector('.hd-win__photo-preview').getAttribute('src')).toBe('/api/wallpapers/img/u/t?size=sd');
    expect(root.querySelector('[data-ref="u/t"]').getAttribute('aria-pressed')).toBe('true');
    // It is in the library already: nothing to keep, and the button says Show.
    expect(root.querySelector('.hd-win__switch').closest('.hd-win__row').hidden).toBe(true);
    root.querySelector('[data-target="room:kitchen"]').click();
    root.querySelector('.hd-win__photo-caption').value = ' Remember? ';
    chipNamed(root, 'Show').click();
    await flush();
    expect(api.showPhoto).toHaveBeenCalledWith({ ref: 'u/t', album: 'trips', target: 'room:kitchen', caption: 'Remember?' });
    expect(api.sendPhoto).not.toHaveBeenCalled();
    expect(root.querySelector('.hd-win__photo-status').textContent).toBe('On 1 screen. Not on Bedroom wall: it is night there');
  });

  it('goes back to sending when a photo is chosen from the phone instead', async () => {
    const api = library();
    const { root, send } = await openSheet(api);
    chipNamed(root, 'From the library').click();
    await flush();
    root.querySelector('[data-ref="i/a"]').click();
    choose(root, photo());
    expect(send()).toBeDefined();
    expect(root.querySelector('[data-ref="i/a"]').getAttribute('aria-pressed')).toBe('false');
    expect(root.querySelector('.hd-win__switch').closest('.hd-win__row').hidden).toBe(false);
  });

  it('says so when the house cannot be reached', async () => {
    const api = { ...library(), photoPickAlbums: vi.fn(async () => { throw new Error('offline'); }) };
    const { root } = await openSheet(api);
    chipNamed(root, 'From the library').click();
    await flush();
    expect(root.textContent).toContain('Could not reach the house');
  });
});
