// @vitest-environment jsdom
/**
 * Now Playing on a wall or a tablet (#128): which player a screen follows,
 * what the card is in each state (playing, paused, nothing, Home Assistant
 * away, no Music Assistant, no permission), and the card itself. Made-up
 * rooms and songs throughout.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { _resetHealth, setHaConnected } from '../core/health.js';
import { setMusicAccess } from '../core/music-access.js';
import { _resetMusicMode, setMusicMode } from '../core/music-mode.js';
import { setResting } from '../core/rest.js';
import { setWatching } from '../core/watching.js';
import {
  cardState, cardWords, createNowPlayingCard, followPlayer, followWatching, inSession, PAUSED_HOLD_MS, upNext,
  watchingTimeline,
} from './window-nowplaying.js';

const DEN = 'media_player.den';
const KITCHEN = 'media_player.kitchen';
const TABLET = 'media_player.homeframe_den_tablet';
const TV = 'media_player.den_tv';

const speaker = (state, name, extra = {}) => ({
  state,
  attributes: { friendly_name: name, volume_level: 0.3, ...(state === 'playing' || state === 'paused' ? { media_title: 'Blue Hour', media_artist: 'The Lanterns' } : {}), ...extra },
});

function house({ den = 'idle', kitchen = 'idle', tablet = 'idle', denExtra = {}, kitchenExtra = {} } = {}) {
  return {
    [DEN]: speaker(den, 'Den Speaker', denExtra),
    [KITCHEN]: speaker(kitchen, 'Kitchen', kitchenExtra),
    [TABLET]: speaker(tablet, 'Den tablet'),
  };
}

const SESSION = {
  active: true,
  rooms: [{ id: 'den', name: 'Den', in: true, available: true }, { id: 'kitchen', name: 'Kitchen', in: false, available: true }],
  now_playing: { title: 'Blue Hour', artist: 'The Lanterns', state: 'playing', duration: 200, position: 20, position_at: 0 },
  queue: {
    index: 1,
    items: [
      { id: 'a', title: 'Before', artist: 'Someone' },
      { id: 'b', title: 'Blue Hour', artist: 'The Lanterns' },
      { id: 'c', title: 'Paper Boats', artist: 'The Lanterns' },
      { id: 'd', title: 'Night Bus', artist: 'Field Notes' },
      { id: 'e', title: 'Low Tide', artist: '' },
      { id: 'f', title: 'Far Shore', artist: 'Field Notes' },
    ],
    offset: 0,
    total: 6,
  },
};

describe('which player a screen follows', () => {
  it('follows nothing when nothing plays, or when it has no speaker of its own', () => {
    expect(followPlayer(house(), { here: DEN })).toBeNull();
    expect(followPlayer(house({ den: 'playing' }), {})).toBeNull();
    expect(followPlayer(undefined, { here: DEN })).toBeNull();
    expect(followPlayer({}, { here: DEN, own: [TABLET], room: [KITCHEN] })).toBeNull();
  });

  it("follows the room's speaker while it plays", () => {
    expect(followPlayer(house({ den: 'playing' }), { here: DEN, speakers: [DEN, KITCHEN] }))
      .toEqual({ entity: DEN, here: DEN, own: false, playing: true });
  });

  it('follows the leader of a group the room is in', () => {
    const states = house({ kitchen: 'playing', kitchenExtra: { group_members: [KITCHEN, DEN] }, denExtra: { group_members: [KITCHEN, DEN] } });
    expect(followPlayer(states, { here: DEN, speakers: [DEN, KITCHEN] }))
      .toEqual({ entity: KITCHEN, here: DEN, own: false, playing: true });
  });

  it("leaves another room's music to that room", () => {
    expect(followPlayer(house({ kitchen: 'playing' }), { here: DEN, speakers: [DEN, KITCHEN] })).toBeNull();
  });

  it('follows the tablet itself before the room', () => {
    const states = house({ den: 'playing', tablet: 'playing' });
    expect(followPlayer(states, { here: DEN, own: [TABLET] }))
      .toEqual({ entity: TABLET, here: TABLET, own: true, playing: true });
    // A silent tablet leaves the room's speaker the card.
    expect(followPlayer(house({ den: 'playing' }), { here: DEN, own: [TABLET] })).toMatchObject({ entity: DEN, own: false });
  });

  it("follows the room's players the server names when the board names none", () => {
    expect(followPlayer(house({ kitchen: 'playing' }), { room: [DEN, KITCHEN] }))
      .toEqual({ entity: KITCHEN, here: KITCHEN, own: false, playing: true });
  });

  it('does not take a TV for music', () => {
    const states = { [TV]: speaker('playing', 'Den TV', { device_class: 'tv' }) };
    expect(followPlayer(states, { here: TV })).toBeNull();
    // Nor a soundbar on its TV input.
    expect(followPlayer({ [DEN]: speaker('playing', 'Den Speaker', { app_id: 'com.example.tv' }) }, { here: DEN })).toBeNull();
  });

  it('keeps a track it showed while it is paused, for a while, and never at night', () => {
    const now = 1_000_000;
    const kept = { entity: DEN, here: DEN, own: false, since: now - 1000 };
    const states = house({ den: 'paused' });
    // Paused music it never showed is not news (a panel booting into last night's pause).
    expect(followPlayer(states, { here: DEN, now })).toBeNull();
    expect(followPlayer(states, { here: DEN, kept, now })).toEqual({ entity: DEN, here: DEN, own: false, playing: false });
    expect(followPlayer(states, { here: DEN, kept: { ...kept, since: now - PAUSED_HOLD_MS - 1 }, now })).toBeNull();
    expect(followPlayer(states, { here: DEN, kept, now, night: true })).toBeNull();
    // Stopped, not paused: gone.
    expect(followPlayer(house(), { here: DEN, kept, now })).toBeNull();
  });
});

describe('the states of the card', () => {
  const playing = { entity: DEN, here: DEN, own: false, playing: true };
  const paused = { ...playing, playing: false };

  it('is playing or paused with live controls for a screen with full control', () => {
    expect(cardState({ followed: playing })).toEqual({ show: 'playing', controls: 'live' });
    expect(cardState({ followed: paused })).toEqual({ show: 'paused', controls: 'live' });
  });

  it('is nothing when nothing is followed, and at rest', () => {
    expect(cardState({})).toEqual({ show: 'nothing', controls: 'none' });
    expect(cardState({ followed: playing, resting: true })).toEqual({ show: 'nothing', controls: 'none' });
  });

  it('grays its controls while Home Assistant is away, except for a session of its own', () => {
    expect(cardState({ followed: playing, away: true })).toEqual({ show: 'playing', controls: 'away' });
    expect(cardState({ followed: playing, away: true, bound: true })).toEqual({ show: 'playing', controls: 'live' });
  });

  it('has no controls on a screen that may not control the music', () => {
    expect(cardState({ followed: playing, access: { level: 'queue' } })).toEqual({ show: 'playing', controls: 'none' });
    expect(cardState({ followed: playing, access: { level: 'none' } })).toEqual({ show: 'playing', controls: 'none' });
    // Refused before it is gray: there is nothing to gray.
    expect(cardState({ followed: playing, access: { level: 'none' }, away: true }).controls).toBe('none');
  });

  it('has no queue without Music Assistant, and one from the session with it', () => {
    const states = house({ den: 'playing' });
    // No Music Assistant: there is never a session.
    expect(inSession(null, states, playing)).toBe(false);
    expect(upNext(null, false)).toEqual([]);
    expect(upNext({ active: false }, true)).toEqual([]);
    expect(inSession(SESSION, states, playing)).toBe(true);
    expect(upNext(SESSION, true)).toEqual([
      { id: 'c', title: 'Paper Boats', artist: 'The Lanterns' },
      { id: 'd', title: 'Night Bus', artist: 'Field Notes' },
      { id: 'e', title: 'Low Tide', artist: '' },
    ]);
    // A speaker playing something else is not the session's: no queue to show.
    const other = { [KITCHEN]: speaker('playing', 'Kitchen', { media_title: 'Something Else' }) };
    expect(inSession(SESSION, other, { entity: KITCHEN, here: KITCHEN, own: false, playing: true })).toBe(false);
    expect(upNext(SESSION, false)).toEqual([]);
    // The last song has nothing after it.
    expect(upNext({ ...SESSION, queue: { ...SESSION.queue, index: 5 } }, true)).toEqual([]);
  });

  it('says the track, the artist and where', () => {
    const states = house({ kitchen: 'playing', kitchenExtra: { group_members: [KITCHEN, DEN] } });
    expect(cardWords(states, { entity: KITCHEN, here: DEN, own: false, playing: true }))
      .toMatchObject({ title: 'Blue Hour', artist: 'The Lanterns', picture: null });
    expect(cardWords(house({ tablet: 'playing' }), { entity: TABLET, here: TABLET, own: true, playing: true }).where).toBe('This tablet');
    const untitled = { [DEN]: { state: 'playing', attributes: { friendly_name: 'Den Speaker' } } };
    expect(cardWords(untitled, playing).title).toBe('Playing');
  });
});

describe('the card on a wall or a tablet', () => {
  let calls;
  let opened;
  let notes;
  let w;
  let card;

  const mount = ({ here = DEN, api = null, night = false } = {}) => {
    const root = document.createElement('div');
    root.className = night ? 'hd-win is-night' : 'hd-win';
    document.body.append(root);
    w = {
      root,
      live: {
        states: {},
        callService: (domain, service, options) => calls.push([domain, service, options.target.entity_id, options.serviceData]),
        ...(api ? { api } : {}),
      },
      roomSpeaker: () => here,
      speakers: () => [DEN, KITCHEN],
      openMedia: (entity) => opened.push(entity),
      showNote: (text) => notes.push(text),
      awayPainters: new Set(),
    };
    card = createNowPlayingCard(w);
    root.append(card.root);
    return card;
  };
  const q = (selector) => card.card.querySelector(selector);
  const label = (selector) => q(selector).getAttribute('aria-label');

  beforeEach(() => {
    calls = [];
    opened = [];
    notes = [];
    _resetMusicMode();
    _resetHealth();
    setMusicAccess({ music: 'full' });
    setResting(false);
  });

  afterEach(() => {
    setWatching(null);
    card?.destroy();
    card = null;
    document.body.replaceChildren();
    setResting(false);
    setMusicAccess({ music: 'full' });
    _resetMusicMode();
    _resetHealth();
    vi.useRealTimers();
  });

  it('draws nothing while nothing plays, and leaves when the music stops', () => {
    mount();
    card.paint(house());
    expect(card.root.hidden).toBe(true);
    expect(card.card.hidden).toBe(true);
    expect(card.followed).toBeNull();

    card.paint(house({ den: 'playing' }));
    expect(card.root.hidden).toBe(false);
    card.paint(house());
    expect(card.root.hidden).toBe(true);
    expect(calls).toEqual([]);
  });

  it('shows the track, the artist, the room and labeled controls', () => {
    mount();
    card.paint(house({ den: 'playing' }));
    expect(card.card.getAttribute('role')).toBe('region');
    expect(card.card.getAttribute('aria-label')).toBe('Now playing');
    expect(q('.hd-win__now-title').textContent).toBe('Blue Hour');
    expect(q('.hd-win__now-sub').textContent).toContain('The Lanterns');
    expect(q('.hd-win__now-sub').textContent).toContain('Den');
    expect(label('.hd-win__now-open')).toContain('Blue Hour');
    expect(label('.hd-win__now-btn--play')).toBe('Pause');
    expect(label('.hd-win__now-btn--previous')).toBe('Previous track');
    expect(label('.hd-win__now-btn--next')).toBe('Next track');
    expect(q('[role="slider"]').getAttribute('aria-label')).toBe('Volume in this room');
    expect(q('[role="slider"]').getAttribute('aria-valuenow')).toBe('30');
    // Every control is a real button or a focusable slider: reachable by keyboard and by touch.
    for (const node of card.card.querySelectorAll('.hd-win__now-btn, .hd-win__now-open')) {
      expect(node.tagName).toBe('BUTTON');
      expect(node.getAttribute('type')).toBe('button');
    }
    expect(q('[role="slider"]').getAttribute('tabindex')).toBe('0');
    // No queue to read from a plain speaker: no button for one.
    expect(q('.hd-win__now-btn--queue').hidden).toBe(true);
  });

  it('plays, pauses and skips the speaker it follows, and opens the room’s music', () => {
    mount();
    card.paint(house({ den: 'playing' }));
    q('.hd-win__now-btn--play').click();
    // Seen at once: the glyph does not wait for Home Assistant.
    expect(label('.hd-win__now-btn--play')).toBe('Play');
    q('.hd-win__now-btn--next').click();
    q('.hd-win__now-btn--previous').click();
    expect(calls).toEqual([
      ['media_player', 'media_play_pause', DEN, {}],
      ['media_player', 'media_next_track', DEN, {}],
      ['media_player', 'media_previous_track', DEN, {}],
    ]);
    q('.hd-win__now-open').click();
    expect(opened).toEqual([DEN]);
  });

  it('controls the leader of the group, and the volume of its own room', () => {
    mount();
    card.paint(house({ kitchen: 'playing', kitchenExtra: { group_members: [KITCHEN, DEN] }, denExtra: { group_members: [KITCHEN, DEN] } }));
    q('.hd-win__now-btn--next').click();
    expect(calls).toEqual([['media_player', 'media_next_track', KITCHEN, {}]]);
    // The arrow keys move the slider, and the level goes to this room's speaker.
    calls.length = 0;
    q('[role="slider"]').dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowUp', bubbles: true }));
    expect(calls).toHaveLength(1);
    expect(calls[0].slice(0, 3)).toEqual(['media_player', 'volume_set', DEN]);
    expect(calls[0][3].volume_level).toBeCloseTo(0.31, 5);
  });

  it('keeps a paused track, saying so, with play to press', () => {
    mount();
    card.paint(house({ den: 'playing' }));
    card.paint(house({ den: 'paused' }));
    expect(card.root.hidden).toBe(false);
    expect(card.state).toEqual({ show: 'paused', controls: 'live' });
    expect(q('.hd-win__now-sub').textContent).toContain('Paused');
  });

  it('at night gives the card up as soon as the music pauses', () => {
    mount({ night: true });
    card.paint(house({ den: 'playing' }));
    expect(card.root.hidden).toBe(false);
    card.paint(house({ den: 'paused' }));
    expect(card.root.hidden).toBe(true);
  });

  it('shows no card on a resting screen, and brings it back on the wake', () => {
    mount();
    card.paint(house({ den: 'playing' }));
    setResting(true);
    expect(card.root.hidden).toBe(true);
    setResting(false);
    expect(card.root.hidden).toBe(false);
  });

  it('follows the tablet itself when the server says it is a speaker', () => {
    mount({ here: null });
    card.paint(house({ tablet: 'playing' }));
    expect(card.root.hidden).toBe(true);
    // Hello's players, as the runtime hands them to the board; anything that is not a player is ignored.
    w.live.players = { own: [TABLET, 'light.den', 7], room: [] };
    card.paint(house({ tablet: 'playing' }));
    expect(card.root.hidden).toBe(false);
    expect(card.followed).toMatchObject({ entity: TABLET, own: true });
    expect(q('.hd-win__now-sub').textContent).toContain('This tablet');
    q('.hd-win__now-btn--play').click();
    expect(calls).toEqual([['media_player', 'media_play_pause', TABLET, {}]]);
  });

  it('shows what plays and nothing to press on a screen that may not control the music', () => {
    mount();
    setMusicAccess({ music: 'queue' });
    card.paint(house({ den: 'playing' }));
    expect(card.root.hidden).toBe(false);
    expect(q('.hd-win__now-title').textContent).toBe('Blue Hour');
    expect(q('.hd-win__now-transport').hidden).toBe(true);
    expect(card.card.classList.contains('is-view-only')).toBe(true);
    // Full control given back (a profile change): the controls return.
    setMusicAccess({ music: 'full' });
    expect(q('.hd-win__now-transport').hidden).toBe(false);
    setMusicAccess({ music: 'none' });
    expect(q('.hd-win__now-transport').hidden).toBe(true);
    expect(calls).toEqual([]);
  });

  it('grays its controls with the reason while Home Assistant is away', () => {
    vi.useFakeTimers();
    mount();
    card.paint(house({ den: 'playing' }));
    setHaConnected(true);
    setHaConnected(false);
    vi.advanceTimersByTime(60 * 60_000);
    for (const paint of w.awayPainters) paint();

    expect(card.state).toEqual({ show: 'playing', controls: 'away' });
    expect(card.card.classList.contains('is-house-away')).toBe(true);
    const why = q('.hd-win__now-away');
    expect(why.hidden).toBe(false);
    expect(why.textContent).toBe("Home Assistant isn't answering");
    const play = q('.hd-win__now-btn--play');
    expect(play.getAttribute('aria-disabled')).toBe('true');
    expect(play.getAttribute('aria-describedby')).toBe(why.id);
    play.click();
    expect(calls).toEqual([]);
    expect(notes).toEqual(["Home Assistant isn't answering"]);

    // Back: live again, no reason.
    setHaConnected(true);
    for (const paint of w.awayPainters) paint();
    expect(card.card.classList.contains('is-house-away')).toBe(false);
    expect(play.getAttribute('aria-disabled')).not.toBe('true');
    play.click();
    expect(calls).toEqual([['media_player', 'media_play_pause', DEN, {}]]);
  });

  it('lists what is up next from the music mode session, and plays through it', () => {
    const sent = [];
    const api = {
      musicMode: async () => SESSION,
      musicModeTransport: async (action) => { sent.push(action); return SESSION; },
      musicModeVolume: async () => SESSION,
      musicModeRooms: async () => SESSION,
    };
    mount({ api });
    setMusicMode(SESSION);
    card.paint(house({ den: 'playing' }));

    const toggle = q('.hd-win__now-btn--queue');
    const list = q('.hd-win__now-next');
    expect(toggle.hidden).toBe(false);
    expect(toggle.getAttribute('aria-expanded')).toBe('false');
    expect(toggle.getAttribute('aria-controls')).toBe(list.id);
    expect(label('.hd-win__now-btn--queue')).toBe('Show what is up next');
    expect(list.hidden).toBe(true);

    toggle.click();
    expect(list.hidden).toBe(false);
    expect(toggle.getAttribute('aria-expanded')).toBe('true');
    expect(label('.hd-win__now-btn--queue')).toBe('Hide what is up next');
    expect(q('.hd-win__now-next-title').textContent).toBe('Up next');
    expect([...list.querySelectorAll('li b')].map((b) => b.textContent)).toEqual(['Paper Boats', 'Night Bus', 'Low Tide']);

    // Escape closes it.
    list.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
    expect(list.hidden).toBe(true);
    expect(toggle.getAttribute('aria-expanded')).toBe('false');

    // The session's transport is music mode's own, not a speaker call.
    q('.hd-win__now-btn--play').click();
    expect(sent).toEqual(['pause']);
    expect(calls).toEqual([]);
  });

  it('degrades to a plain speaker card without Music Assistant: no queue, no session calls, no errors', () => {
    // No music mode in the API at all, and no session was ever heard of.
    mount({ api: {} });
    expect(() => card.paint(house({ den: 'playing' }))).not.toThrow();
    expect(card.root.hidden).toBe(false);
    expect(q('.hd-win__now-btn--queue').hidden).toBe(true);
    expect(q('.hd-win__now-next').hidden).toBe(true);
    q('.hd-win__now-btn--play').click();
    expect(calls).toEqual([['media_player', 'media_play_pause', DEN, {}]]);
    // And a house with no speakers at all draws nothing.
    expect(() => card.paint({})).not.toThrow();
    expect(card.root.hidden).toBe(true);
  });

  /* --- a video on this screen itself (#234, core/watching.js) --- */

  const film = (over = {}) => ({
    kind: 'plex', title: 'A Film', poster: null, state: 'playing', playing: true, position: 600, duration: 5400,
    atMs: Date.now(), volume: 45, muted: false, mode: 'mini', command: vi.fn(), expand: vi.fn(), ...over,
  });

  it('shows a video playing on this screen like other playback, before the room’s music', () => {
    mount();
    card.paint(house({ den: 'playing' }));
    expect(q('.hd-win__now-title').textContent).toBe('Blue Hour');

    const watching = film();
    setWatching(watching);
    expect(card.root.hidden).toBe(false);
    expect(card.followed).toEqual({ entity: null, here: null, own: true, local: watching, playing: true });
    expect(q('.hd-win__now-title').textContent).toBe('A Film');
    expect(q('.hd-win__now-sub').textContent).toBe('This screen');
    expect(label('.hd-win__now-open')).toMatch(/^Show the video: .*A Film/);
    expect(q('.hd-win__now-line').hidden).toBe(false);
    // A video has no previous, next or queue.
    expect(q('.hd-win__now-btn--previous').hidden).toBe(true);
    expect(q('.hd-win__now-btn--next').hidden).toBe(true);
    expect(q('.hd-win__now-btn--queue').hidden).toBe(true);
    expect(q('.hd-win__now-volume').hidden).toBe(false);

    // It ends: the room's music has the card again, with its own buttons.
    setWatching(null);
    expect(q('.hd-win__now-title').textContent).toBe('Blue Hour');
    expect(q('.hd-win__now-btn--next').hidden).toBe(false);
  });

  it('asks the player on this glass, never Home Assistant', () => {
    mount();
    const watching = film();
    setWatching(watching);
    card.paint(house());
    q('.hd-win__now-btn--play').click();
    expect(watching.command).toHaveBeenLastCalledWith('pause');
    expect(label('.hd-win__now-btn--play')).toBe('Play');
    q('.hd-win__now-open').click();
    expect(watching.expand).toHaveBeenCalledTimes(1);
    expect(calls).toEqual([]);
    expect(opened).toEqual([]);

    const paused = film({ state: 'paused', playing: false });
    setWatching(paused);
    expect(q('.hd-win__now-sub').textContent).toBe('Paused · This screen');
    q('.hd-win__now-btn--play').click();
    expect(paused.command).toHaveBeenLastCalledWith('resume');
  });

  it('keeps its controls live while Home Assistant is away, and leaves at rest', () => {
    vi.useFakeTimers();
    mount();
    setHaConnected(true);
    setHaConnected(false);
    vi.advanceTimersByTime(60 * 60_000);
    setWatching(film());
    for (const paint of w.awayPainters) paint();
    expect(card.state).toEqual({ show: 'playing', controls: 'live' });
    expect(q('.hd-win__now-transport').hidden).toBe(false);
    setResting(true);
    expect(card.root.hidden).toBe(true);
  });

  it('leaves when the video stops and nothing else plays', () => {
    mount();
    setWatching(film());
    expect(card.root.hidden).toBe(false);
    setWatching(null);
    expect(card.root.hidden).toBe(true);
  });
});

describe('this screen’s own video, as what the card follows', () => {
  it('is followed while it is there, playing unless paused', () => {
    expect(followWatching(null)).toBeNull();
    const loading = { state: 'loading', title: 'A Film' };
    expect(followWatching(loading)).toEqual({ entity: null, here: null, own: true, local: loading, playing: true });
    expect(followWatching({ state: 'paused' }).playing).toBe(false);
  });

  it('has a line only when its length is known', () => {
    expect(watchingTimeline({ kind: 'youtube', title: 'Live', position: 5, duration: 0, playing: true, atMs: 1 })).toBeNull();
    expect(watchingTimeline({ kind: 'plex', title: 'A Film', position: 600, duration: 5400, playing: true, atMs: 1000 }))
      .toEqual({ key: 'here|plex|A Film', position: 600, atMs: 1000, playing: true, duration: 5400 });
  });
});
