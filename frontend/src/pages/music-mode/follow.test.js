import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';

import { _resetMusicMode, followedName, getMusicMode, setMusicMode } from '../../core/music-mode.js';
import { createMusicModeController } from './controller.js';
import { createFollow, followSentences, moveWords } from './follow.js';
import { musicModeScreen } from './index.js';
import { createMockMusicServer } from './mock.js';
import { createMusicModeView } from './view.js';

beforeAll(() => musicModeScreen.load());

const wait = (ms = 15) => new Promise((resolve) => setTimeout(resolve, ms));
const WIDE = { tier: 'high', held: '', width: 1280, height: 800 };
const ALEX = { id: 'person_alex', name: 'Alex' };

/** The session's `follow` block as the server sends it. */
const block = (over = {}) => ({
  available: true,
  people: [{ ...ALEX, signal: true }, { id: 'person_sam', name: 'Sam', signal: false }],
  on: false, person: null, by: null, status: 'off', room: null, note: null,
  paused: false, back: false, pinned: [], moves: [], ...over,
});
const following = (over = {}) => block({ on: true, person: ALEX, status: 'following', room: 'kitchen', ...over });
const session = (follow, active = true) => ({ active, rooms: [], follow });

describe('the follow control', () => {
  let controller;
  let part;

  beforeEach(() => {
    controller = { setFollow: vi.fn(), resumeFollow: vi.fn() };
    part = createFollow({ controller });
  });

  it('is not there until the household turns the feature on', () => {
    part.paint(session(null));
    expect(part.root.hidden).toBe(true);
    part.paint(session(block(), false));
    expect(part.root.hidden).toBe(true);
  });

  it('offers each person the house can place, and only them', () => {
    part.paint(session(block()));
    expect(part.root.hidden).toBe(false);
    const buttons = [...part.root.querySelectorAll('.hd-mm__followstart')];
    expect(buttons.map((b) => b.textContent)).toEqual(['Follow Alex']);
    buttons[0].click();
    expect(controller.setFollow).toHaveBeenCalledWith(true, expect.objectContaining(ALEX));
    expect(part.root.querySelector('.hd-mm__followstate').hidden).toBe(true);
  });

  it('says plainly when nobody can be followed', () => {
    part.paint(session(block({ available: false, people: [{ id: 'person_sam', name: 'Sam', signal: false }] })));
    expect(part.root.querySelectorAll('button')).toHaveLength(0);
    expect(part.root.querySelector('.hd-mm__follownote').textContent).toContain('Nobody can be followed yet');
  });

  it('shows who is followed with a one-tap stop', () => {
    part.paint(session(following()));
    expect(part.root.querySelector('.hd-mm__followstate').textContent).toBe('Following Alex');
    expect(part.root.dataset.status).toBe('following');
    expect(part.root.querySelector('.hd-mm__followresume')).toBeNull();
    part.root.querySelector('.hd-mm__followstop').click();
    expect(controller.setFollow).toHaveBeenCalledWith(false);
  });

  it('says why the music stayed, and where it still plays', () => {
    const cases = {
      no_speaker: 'No speaker to play on in Hall.',
      asleep: 'Someone is asleep in Hall.',
      busy: 'Hall is playing something else.',
      not_allowed: 'Alex may not play music in Hall.',
      night: 'Hall is a bedroom, and it is night.',
      excluded: 'The music does not follow into Hall.',
    };
    for (const [code, words] of Object.entries(cases)) {
      expect(followSentences(following({ note: { code, room: 'Hall', kept: 'Kitchen' } })))
        .toEqual([words, 'Still playing in Kitchen.']);
    }
    expect(followSentences(following({ note: { code: 'no_speaker', room: 'Hall', kept: null } }))).toHaveLength(1);
    expect(followSentences(following())).toEqual([]);
    expect(followSentences(block())).toEqual([]);
  });

  it('says it paused for someone who left, and resumes only on a tap', () => {
    part.paint(session(following({ status: 'waiting', note: { code: 'away' } })));
    expect(part.root.querySelector('.hd-mm__follownote').textContent).toContain('Alex left home');
    expect(part.root.querySelector('.hd-mm__followresume')).toBeNull();
    part.paint(session(following({ status: 'paused', paused: true, note: { code: 'paused_away' } })));
    expect(part.root.querySelector('.hd-mm__follownote').textContent).toBe('Paused, because Alex left home.');
    part.paint(session(following({ status: 'paused', paused: true, back: true, note: { code: 'paused_away' } })));
    expect(part.root.querySelector('.hd-mm__follownote').textContent).toContain('Alex is back. Tap Resume to play again.');
    expect(controller.resumeFollow).not.toHaveBeenCalled();
    part.root.querySelector('.hd-mm__followresume').click();
    expect(controller.resumeFollow).toHaveBeenCalledTimes(1);
    expect(followSentences(following({ paused: true, note: { code: 'paused_lost' } })))
      .toEqual(['Paused, because Homeframe lost track of Alex.']);
    expect(followSentences(following({ note: { code: 'left', room: 'Kitchen' } })))
      .toEqual(['Alex left, so Kitchen stopped. The other rooms play on.']);
  });

  it('lists the last moves, newest first, for the session only', () => {
    const moves = [
      { at: 1, who: 'Alex', from: null, to: 'Kitchen' },
      { at: 2, who: 'Alex', from: 'Kitchen', to: 'Office' },
      { at: 3, who: 'Alex', from: 'Office', to: 'Den' },
      { at: 4, who: 'Alex', from: 'Den', to: 'Kitchen' },
    ];
    part.paint(session(following({ moves })));
    const lines = [...part.root.querySelectorAll('.hd-mm__followlog li')].map((li) => li.textContent);
    expect(lines).toEqual(['Alex went from Den to Kitchen', 'Alex went from Office to Den', 'Alex went from Kitchen to Office']);
    expect(moveWords(moves[0])).toBe('Alex is in Kitchen');
    part.paint(session(block()));
    expect(part.root.querySelector('.hd-mm__followlog').hidden).toBe(true);
  });
});

describe('following, against the stand-in server', () => {
  let server;
  let stop;
  let view;

  beforeEach(async () => {
    _resetMusicMode();
    document.body.replaceChildren();
    server = createMockMusicServer({ latency: 1, images: false, follow: ALEX, followEvery: 0.03 });
    stop = server.subscribe((state) => setMusicMode(state));
    server.seed({ rooms: ['kitchen'] });
    await wait();
  });

  afterEach(async () => {
    view?.destroy();
    view = null;
    await server.api.musicModeEnd();
    stop();
  });

  it('turns on from the screen, follows a scripted move and turns off in one tap', async () => {
    view = createMusicModeView({ api: server.api, surface: WIDE });
    document.body.append(view.root);
    await wait();
    const part = view.root.querySelector('.hd-mm__follow');
    expect(part.hidden).toBe(false);
    part.querySelector('.hd-mm__followstart').click();
    // drawn at once, before the server answers
    expect(part.querySelector('.hd-mm__followstate').textContent).toBe('Following Alex');
    expect(followedName(getMusicMode())).toBe('Alex');
    await wait(120);
    const session = getMusicMode();
    expect(session.follow.moves.length).toBeGreaterThan(0);
    expect(session.follow.moves[0]).toMatchObject({ who: 'Alex', from: 'Kitchen', to: 'Office' });
    expect(part.querySelector('.hd-mm__followlog li')).not.toBeNull();
    // the room following brought is in; the one it left is out
    expect(session.rooms.filter((room) => room.in)).toHaveLength(1);
    part.querySelector('.hd-mm__followstop').click();
    await wait();
    expect(getMusicMode().follow.on).toBe(false);
    expect(followedName(getMusicMode())).toBe('');
    expect(part.querySelector('.hd-mm__followstate').hidden).toBe(true);
  });

  it('keeps a room chosen by hand and ends with the session', async () => {
    await server.api.musicModeRooms({ add: ['office'] });
    const controller = createMusicModeController({ api: server.api });
    await controller.setFollow(true, ALEX);
    await wait(120);
    const rooms = getMusicMode().rooms.filter((room) => room.in).map((room) => room.id);
    expect(rooms).toContain('office');
    await controller.end();
    await wait();
    expect(getMusicMode().follow.on).toBe(false);
    expect(getMusicMode().follow.moves).toEqual([]);
  });

  it('says why when the server refuses', async () => {
    const notify = vi.fn();
    const controller = createMusicModeController({ api: server.api, notify });
    server.failNext('Homeframe does not know which room Alex is in, so the music cannot follow them');
    await controller.setFollow(true, ALEX);
    expect(notify).toHaveBeenCalledWith(expect.stringContaining('does not know which room'), 'error');
    expect(getMusicMode().follow.on).toBe(false);
  });
});

describe('a house that never turned it on', () => {
  it('has no follow control on the screen', async () => {
    _resetMusicMode();
    document.body.replaceChildren();
    const server = createMockMusicServer({ latency: 1, images: false });
    const stop = server.subscribe((state) => setMusicMode(state));
    server.seed({ rooms: ['kitchen'] });
    await wait();
    const view = createMusicModeView({ api: server.api, surface: WIDE });
    document.body.append(view.root);
    await wait();
    expect(getMusicMode().follow ?? null).toBeNull();
    expect(view.root.querySelector('.hd-mm__follow').hidden).toBe(true);
    await expect(server.api.musicModeFollow(true)).rejects.toThrow('turned off');
    view.destroy();
    stop();
  });
});
