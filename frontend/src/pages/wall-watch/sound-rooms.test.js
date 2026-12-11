import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { openPlayer } from './player.js';
import { createSoundRooms, sourceName, whyWords } from './sound-rooms.js';

const flush = async () => { for (let i = 0; i < 30; i += 1) await Promise.resolve(); };

/** The picker's choices as the server sends them (backend music/screen_sound.py `choices`). */
const choices = (over = {}) => ({
  available: true, screen: 'kitchen-screen', name: 'Kitchen', on: false,
  rooms: [
    { id: 'kitchen', name: 'Kitchen', own: true, why: null, in: false },
    { id: 'living', name: 'Living room', own: false, why: null, in: false },
    { id: 'bedroom', name: 'Bedroom', own: false, why: 'asleep', in: false },
    { id: 'garage', name: 'Garage', own: false, why: 'tv_sound', in: false },
  ],
  own_room: { id: 'kitchen', name: 'Kitchen', keeps_speakers: false },
  ...over,
});

const PLEX = {
  kind: 'plex', ticket: 'tick', title: 'A Film', src: '/api/media/here/tick/file', hls: false,
  fallback: '/api/media/here/tick/hls/start.m3u8', poster: null, duration_ms: 5_400_000, resume_ms: 0,
};

let api;
let part;

beforeEach(() => {
  api = {
    screenSoundChoices: vi.fn(() => Promise.resolve(choices())),
    screenSoundStart: vi.fn(() => Promise.resolve({
      active: true,
      rooms: [{ id: 'kitchen', name: 'Kitchen', in: true }, { id: 'living', name: 'Living room', in: true }],
      left_out: [],
    })),
    screenSoundStop: vi.fn(() => Promise.resolve({ active: false, rooms: [] })),
    mediaHereState: vi.fn(() => Promise.resolve({ ok: true })),
  };
});

afterEach(() => {
  document.body.replaceChildren();
  vi.restoreAllMocks();
});

const mount = async (options = {}) => {
  part = createSoundRooms({ api, ...options });
  document.body.append(part.button, part.panel);
  await part.load();
  return part;
};
const chip = (id) => part.panel.querySelector(`[data-room="${id}"]`);
const act = (words) => [...part.panel.querySelectorAll('.hd-watch__rooms-act')].find((b) => b.textContent === words);

describe('the words', () => {
  it('names the source for its screen', () => {
    expect(sourceName('Kitchen')).toBe('Kitchen screen’s sound');
    expect(sourceName('Den screen')).toBe('Den screen’s sound');
  });

  it('has words for every reason the server sends, and none for one it does not know', () => {
    for (const why of ['unavailable', 'tv_sound', 'excluded', 'asleep', 'busy', 'own_speakers']) {
      expect(whyWords({ why })).not.toBe('');
      expect(whyWords({ why })).not.toContain('music.screenSound');
    }
    expect(whyWords({ why: 'something_new' })).toBe('');
  });
});

describe('the way in', () => {
  it('is hidden until the server says this screen can, and stays hidden when it cannot', async () => {
    part = createSoundRooms({ api });
    expect(part.button.hidden).toBe(true);
    api.screenSoundChoices.mockResolvedValueOnce({ available: false });
    await part.load();
    expect(part.button.hidden).toBe(true);
    await part.load();
    expect(part.button.hidden).toBe(false);
  });

  it('stays hidden when the server cannot be asked', async () => {
    api.screenSoundChoices.mockRejectedValueOnce(new Error('offline'));
    part = createSoundRooms({ api });
    expect(await part.load()).toBe(false);
    expect(part.button.hidden).toBe(true);
  });

  it('says what it does in the HTML itself', async () => {
    await mount();
    expect(part.button.getAttribute('aria-label')).toBe('Play this sound in rooms');
    expect(part.button.getAttribute('type')).toBe('button');
    part.button.click();
    for (const button of part.panel.querySelectorAll('button')) {
      expect((button.textContent.trim() || button.getAttribute('aria-label') || '')).not.toBe('');
    }
  });
});

describe('the room picker', () => {
  it('opens with nothing picked, and says the rooms run behind the picture', async () => {
    await mount();
    part.button.click();
    expect(part.isOpen()).toBe(true);
    expect(part.button.getAttribute('aria-expanded')).toBe('true');
    expect(part.panel.textContent).toContain('a second or two behind the picture');
    expect(act('Play in these rooms').disabled).toBe(true);
    expect(act('Stop playing in rooms').hidden).toBe(true);
  });

  it('a room that cannot play stands disabled, with why', async () => {
    await mount();
    part.button.click();
    expect(chip('bedroom').disabled).toBe(true);
    expect(chip('garage').disabled).toBe(true);
    expect(chip('living').disabled).toBe(false);
    const why = part.panel.querySelector('.hd-watch__rooms-why').textContent;
    expect(why).toContain('Bedroom: somebody is in bed or asleep');
    expect(why).toContain('Garage: its sound is the TV');
  });

  it('says what happens in the screen’s own room, either way', async () => {
    await mount();
    part.button.click();
    expect(part.panel.textContent).toContain('In Kitchen, the room’s speaker plays and this screen’s own speakers are muted');
    api.screenSoundChoices.mockResolvedValue(choices({
      own_room: { id: 'kitchen', name: 'Kitchen', keeps_speakers: true },
      rooms: choices().rooms.map((room) => (room.own ? { ...room, why: 'own_speakers' } : room)),
    }));
    await part.load();
    expect(part.panel.textContent).toContain('this screen keeps its own speakers. They run ahead of the other rooms');
    expect(chip('kitchen').disabled).toBe(true);
  });

  it('plays in the rooms picked, and then offers to stop', async () => {
    await mount();
    part.button.click();
    chip('kitchen').click();
    chip('living').click();
    expect(chip('living').getAttribute('aria-pressed')).toBe('true');
    api.screenSoundChoices.mockResolvedValue(choices({
      on: true, rooms: choices().rooms.map((room) => ({ ...room, in: !room.why })),
    }));
    act('Play in these rooms').click();
    await flush();
    expect(api.screenSoundStart).toHaveBeenCalledWith(['kitchen', 'living']);
    expect(part.panel.querySelector('[role="status"]').textContent).toBe('Playing in Kitchen, Living room');
    expect(act('Stop playing in rooms').hidden).toBe(false);
    expect(part.button.dataset.on).toBe('true');

    api.screenSoundChoices.mockResolvedValue(choices());
    act('Stop playing in rooms').click();
    await flush();
    expect(api.screenSoundStop).toHaveBeenCalledTimes(1);
    expect(act('Stop playing in rooms').hidden).toBe(true);
    expect(part.button.dataset.on).toBe('false');
  });

  it('a refusal is said in the server’s words', async () => {
    await mount();
    part.button.click();
    chip('living').click();
    api.screenSoundStart.mockRejectedValueOnce(new Error('The screen did not start sharing its sound'));
    act('Play in these rooms').click();
    await flush();
    expect(part.panel.querySelector('[role="status"]').textContent).toBe('The screen did not start sharing its sound');
  });

  it('Close puts it away and gives the focus back', async () => {
    await mount();
    part.button.click();
    act('Close').click();
    expect(part.isOpen()).toBe(false);
    expect(part.button.getAttribute('aria-expanded')).toBe('false');
    expect(document.activeElement).toBe(part.button);
  });
});

describe('in the player', () => {
  const rooms = (player) => player.node.querySelector('.hd-watch__btn--rooms');

  beforeEach(() => {
    vi.spyOn(HTMLMediaElement.prototype, 'play').mockImplementation(() => Promise.resolve());
    vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(() => {});
    vi.spyOn(HTMLMediaElement.prototype, 'load').mockImplementation(() => {});
    vi.spyOn(HTMLMediaElement.prototype, 'canPlayType').mockImplementation(() => 'maybe');
  });

  it('is not there, and the server is not asked, where the household has it off', async () => {
    const player = openPlayer(PLEX, { api });
    await flush();
    expect(rooms(player)).toBeNull();
    expect(player.node.querySelector('.hd-watch__rooms')).toBeNull();
    expect(api.screenSoundChoices).not.toHaveBeenCalled();
    player.close({ quiet: true });
  });

  it('is there where it is on and this screen can', async () => {
    const player = openPlayer(PLEX, { api, soundRooms: true });
    expect(rooms(player).hidden).toBe(true);
    await flush();
    expect(rooms(player).hidden).toBe(false);
    player.close({ quiet: true });
  });

  it('stays hidden on a screen that cannot share its sound', async () => {
    api.screenSoundChoices.mockResolvedValue({ available: false });
    const player = openPlayer(PLEX, { api, soundRooms: true });
    await flush();
    expect(rooms(player).hidden).toBe(true);
    player.close({ quiet: true });
  });

  it('never pauses, hides or closes the picture: picking rooms and starting leave it playing', async () => {
    const player = openPlayer(PLEX, { api, soundRooms: true });
    await flush();
    const video = player.node.querySelector('video');
    const pauses = HTMLMediaElement.prototype.pause.mock.calls.length;
    rooms(player).click();
    const panel = player.node.querySelector('.hd-watch__rooms');
    expect(panel.hidden).toBe(false);
    panel.querySelector('[data-room="living"]').click();
    [...panel.querySelectorAll('.hd-watch__rooms-act')].find((b) => b.textContent === 'Play in these rooms').click();
    await flush();
    expect(api.screenSoundStart).toHaveBeenCalledWith(['living']);
    expect(HTMLMediaElement.prototype.pause.mock.calls.length).toBe(pauses);
    expect(video.isConnected).toBe(true);
    expect(player.node.isConnected).toBe(true);
    expect(player.node.querySelector('.hd-watch__stage').hidden).toBe(false);
    // Escape puts the picker away, not the film.
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }));
    expect(panel.hidden).toBe(true);
    expect(player.node.isConnected).toBe(true);
    player.close({ quiet: true });
  });
});
