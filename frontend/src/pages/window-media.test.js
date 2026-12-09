// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { _resetMusicMode, setMusicMode } from '../core/music-mode.js';
import { chipState, mediaSheet, mediaStage, roomName, sessionRoomFor, sourceFor } from './window-media.js';

const LR = 'media_player.living_room';
const K = 'media_player.kitchen';
const B = 'media_player.bedroom';
const SPEAKERS = [LR, K, B];

function states({ lr = 'idle', k = 'idle', b = 'idle', group = [] } = {}) {
  const mk = (state, name, extra = {}) => ({ state, attributes: { friendly_name: name, volume_level: 0.3, ...extra } });
  return {
    [LR]: mk(lr, 'Living Room Speaker', lr === 'playing' ? { media_title: '500 Miles High', media_artist: 'Enzo Orefice Trio', group_members: group } : {}),
    [K]: mk(k, 'Kitchen'),
    [B]: mk(b, 'Bedroom Speaker'),
  };
}

describe('where the music is coming from', () => {
  it('is here when here plays, else the group that has here, else anywhere playing', () => {
    expect(sourceFor(K, SPEAKERS, states({ k: 'playing' }))).toBe(K);
    expect(sourceFor(K, SPEAKERS, states({ lr: 'playing', group: [LR, K] }))).toBe(LR);
    expect(sourceFor(K, SPEAKERS, states({ lr: 'playing' }))).toBe(LR);
    expect(sourceFor(K, SPEAKERS, states({ k: 'paused' }))).toBe(K);
    expect(sourceFor(K, SPEAKERS, states())).toBeNull();
  });

  it("is this room's own paused music before anything playing elsewhere", () => {
    // The bedroom sheet opened on its paused song, then switched to the living
    // room's TV sound when that came back from a five-second idle.
    expect(sourceFor(B, SPEAKERS, states({ b: 'paused', lr: 'playing' }))).toBe(B);
    expect(sourceFor(B, SPEAKERS, states({ b: 'paused', lr: 'idle' }))).toBe(B);
  });

  it('names rooms the way people say them and labels each chip against the source', () => {
    const s = states({ lr: 'playing', group: [LR, K], b: 'paused' });
    expect(roomName(s[LR], LR)).toBe('Living room');
    expect(chipState(LR, LR, s)).toEqual({ text: 'Playing', on: true });
    expect(chipState(K, LR, s)).toEqual({ text: 'Joined', on: true });
    expect(chipState(B, LR, s)).toEqual({ text: 'Paused', on: false });
  });
});

describe('a speaker sheet', () => {
  it('offers Play here and Join when the music is elsewhere, and the chips join and leave', () => {
    const calls = [];
    const live = { callService: (d, s, o) => calls.push([d, s, o.target.entity_id, o.serviceData]), states: states({ lr: 'playing', group: [LR, B] }) };
    const sheet = mediaSheet(live, K, SPEAKERS);
    sheet.paint(live.states);
    const root = sheet.root;
    expect(root.querySelector('.hd-win__np-where').textContent).toBe('Playing in Living room · Bedroom');
    expect(root.querySelector('.hd-win__np-title').textContent).toBe('500 Miles High');
    expect(root.querySelector('.hd-win__np-away').hidden).toBe(false);

    const chip = (text) => [...root.querySelectorAll('button')].find((b) => b.textContent === text);
    chip('Play here').click();
    chip('Join').click();
    const action = (name) => [...root.querySelectorAll('.hd-win__room')]
      .find((r) => r.textContent.startsWith(name)).querySelector('.hd-win__room-action');
    expect(action('Bedroom').textContent).toBe('Leave');
    action('Bedroom').click(); // already joined: leaves
    chip('Everywhere').click();
    expect(calls).toEqual([
      ['music_assistant', 'transfer_queue', K, { source_player: LR, auto_play: true }],
      ['media_player', 'join', LR, { group_members: [K] }],
      ['media_player', 'unjoin', B, {}],
      ['media_player', 'join', LR, { group_members: [K, B] }],
    ]);

    // Here joined: the away bar goes, the chips say so.
    sheet.paint(states({ lr: 'playing', group: [LR, K] }));
    expect(root.querySelector('.hd-win__np-away').hidden).toBe(true);
    expect(root.querySelector('.hd-win__np-where').textContent).toBe('Living room · Kitchen');
  });
});

describe('the tablet stage', () => {
  it('is on while this room plays or its TV is in an app, and the remote presses keys', async () => {
    const pressed = [];
    let tv = { online: true, home: true, screensaver: false, foreground: 'com.google.android.tvlauncher', apps: [] };
    const live = {
      callService: () => {},
      api: { roomTv: async () => tv, roomTvKey: async (room, key) => pressed.push([room, key]) },
    };
    const stage = mediaStage(live, { entity: LR, tv_room: 'living_room' }, SPEAKERS, {});
    await stage.refresh();
    expect(stage.active(states())).toBe(false);
    expect(stage.active(states({ lr: 'playing' }))).toBe(true);
    expect(stage.active(states({ k: 'playing' })), 'music in another room is not this room\'s').toBe(false);
    const tvSound = states({ lr: 'playing' });
    tvSound[LR].attributes = { ...tvSound[LR].attributes, media_title: 'TV Audio', app_id: 'com.sonos.tv' };
    expect(stage.active(tvSound), 'the soundbar on the TV input, TV off').toBe(false);
    tv = { ...tv, home: false, foreground: 'com.plexapp.android', foreground_label: 'Plex', apps: [{ package: 'com.plexapp.android', label: 'Plex' }] };
    await stage.refresh();
    expect(stage.active(states())).toBe(true);
    expect(stage.root.querySelector('.hd-win__tv-status').textContent).toBe('Plex');
    stage.root.querySelector('.hd-win__dpad-key.is-ok').click();
    expect(pressed).toEqual([['living_room', 'ok']]);
  });
});

describe('music that cannot move', () => {
  it('a speaker playing the TV offers no Play here, Join or Everywhere, and says why', async () => {
    const live = { callService: () => {}, states: {
      [LR]: { state: 'playing', attributes: { friendly_name: 'Living Room Speaker', app_id: 'tv', media_title: 'TV Audio', group_members: [] } },
      [K]: { state: 'idle', attributes: { friendly_name: 'Kitchen' } },
      [B]: { state: 'idle', attributes: { friendly_name: 'Bedroom Speaker' } },
    } };
    // From the kitchen: its own headline, nothing offered for the TV's sound.
    const sheet = mediaSheet(live, K, SPEAKERS);
    sheet.paint(live.states);
    expect(sheet.root.querySelector('.hd-win__np-away').hidden).toBe(true);
    expect(sheet.root.querySelector('.hd-win__np-where').textContent).toBe('Kitchen');
    expect(sheet.root.querySelector('.hd-win__np-title').textContent).toBe('Nothing playing');
    // From the living room itself: it says why it cannot be shared.
    const own = mediaSheet(live, LR, SPEAKERS);
    own.paint(live.states);
    // The sentence is in the speaker words (i18n/<tag>/speaker.json), which arrive after the first paint.
    await vi.waitFor(() => expect(own.root.querySelector('.hd-win__np-hint').textContent)
      .toBe("Living room is playing the TV, which can't be shared to other rooms."));
    expect([...own.root.querySelectorAll('.hd-win__chip')].filter((c) => !c.closest('[hidden]')).map((c) => c.textContent))
      .not.toContain('Everywhere');
  });
});

describe('several rooms playing', () => {
  it('the music that can come here wins over TV audio that cannot', () => {
    const states = {
      [LR]: { state: 'playing', attributes: { app_id: 'tv' } },
      [K]: { state: 'idle', attributes: {} },
      [B]: { state: 'playing', attributes: { app_id: 'music_assistant' } },
    };
    expect(sourceFor(K, SPEAKERS, states)).toBe(B);
    // Only the TV's sound left: not this room's headline (the rows show it).
    states[B] = { state: 'paused', attributes: { app_id: 'music_assistant' } };
    expect(sourceFor(K, SPEAKERS, states)).toBeNull();
  });
});

describe('a room in a group', () => {
  it('follows its own group, even while the leader reads idle as the group forms', () => {
    const states = {
      [LR]: { state: 'playing', attributes: { app_id: 'tv' } },
      [K]: { state: 'idle', attributes: { group_members: [B, K] } },
      [B]: { state: 'idle', attributes: { app_id: 'music_assistant', group_members: [B, K] } },
    };
    expect(sourceFor(K, SPEAKERS, states)).toBe(B);
  });

  it('leaves the group from its chip, and never joins a TV’s audio', () => {
    const calls = [];
    const live = { callService: (d, s, o) => calls.push([d, s, o.target.entity_id]), states: {
      [LR]: { state: 'playing', attributes: { app_id: 'tv', friendly_name: 'Living Room Speaker' } },
      [K]: { state: 'idle', attributes: { friendly_name: 'Kitchen', group_members: [B, K] } },
      [B]: { state: 'idle', attributes: { app_id: 'music_assistant', friendly_name: 'Bedroom Speaker', group_members: [B, K] } },
    } };
    const sheet = mediaSheet(live, K, SPEAKERS);
    sheet.paint(live.states);
    const action = (root, name) => [...root.querySelectorAll('.hd-win__room')]
      .find((r) => r.textContent.startsWith(name)).querySelector('.hd-win__room-action');
    expect(action(sheet.root, 'Kitchen').textContent).toBe('Leave');
    action(sheet.root, 'Kitchen').click();
    expect(calls).toEqual([['media_player', 'unjoin', K]]);
    const tvOnly = { ...live.states, [K]: { state: 'idle', attributes: { friendly_name: 'Kitchen' } },
      [B]: { state: 'idle', attributes: { friendly_name: 'Bedroom Speaker' } } };
    const other = mediaSheet({ ...live, states: tvOnly }, K, SPEAKERS);
    other.paint(tvOnly);
    // The TV's audio as the only thing playing: nothing to join.
    expect(action(other.root, 'Kitchen').hidden).toBe(true);
    expect(action(other.root, 'Bedroom').hidden).toBe(true);
    action(other.root, 'Kitchen').click();
    expect(calls).toEqual([['media_player', 'unjoin', K]]);
  });
});

describe('every room from any panel', () => {
  it('plays or pauses a room, sets its volume, and brings its music here, each in its own row', () => {
    const calls = [];
    const live = { callService: (d, s, o) => calls.push([d, s, o.target.entity_id, o.serviceData]),
      states: states({ lr: 'playing', b: 'paused' }) };
    live.states[B].attributes.volume_level = 0.2;
    const sheet = mediaSheet(live, K, SPEAKERS);
    sheet.paint(live.states);
    const row = (name) => [...sheet.root.querySelectorAll('.hd-win__room')].find((r) => r.textContent.startsWith(name));
    // Built once: a second paint keeps the same rows.
    const before = row('Bedroom');
    sheet.paint(live.states);
    expect(row('Bedroom')).toBe(before);
    expect(row('Living room').querySelector('span').textContent).toBe('Playing · 500 Miles High');
    expect(row('Kitchen').textContent).toContain('here');
    row('Bedroom').querySelector('.hd-win__chip.is-round').click();
    row('Living room').querySelector('.hd-win__room-action').click();
    expect(row('Living room').querySelector('.hd-win__room-action').textContent).toBe('Here');
    expect(calls).toEqual([
      ['media_player', 'media_play_pause', B, {}],
      ['music_assistant', 'transfer_queue', K, { source_player: LR, auto_play: true }],
    ]);
    expect(row('Bedroom').querySelector('.hd-win__room-volume').hidden).toBe(false);
  });
});

describe('a soundbar on its TV input', () => {
  it('reads "TV sound" with no pause button, as its tile does', () => {
    const s = states();
    s[LR] = { state: 'playing', attributes: { friendly_name: 'Living Room Speaker', volume_level: 0.4, app_id: 'TV', media_title: 'TV Audio' } };
    const sheet = mediaSheet({ states: s, callService: () => {} }, B, SPEAKERS);
    sheet.paint(s);
    const row = [...sheet.root.querySelectorAll('.hd-win__room')].find((r) => r.textContent.startsWith('Living room'));
    expect(row.textContent).toContain('TV sound');
    const play = row.querySelector('button[aria-label="Play or pause"]');
    expect(play).not.toBeNull();
    expect(play.hidden).toBe(true);
  });
});

describe('the speaker sheet and music mode (the kitchen tile, 2026-11-26)', () => {
  const session = (inRooms) => ({
    active: true,
    updated_at: 1,
    rooms: [
      { id: 'kitchen', name: 'Kitchen', in: inRooms.includes('kitchen'), available: true, volume: 30 },
      { id: 'living_room', name: 'Living Room', in: inRooms.includes('living_room'), available: true, volume: 30 },
      { id: 'bedroom', name: 'Bedroom', in: inRooms.includes('bedroom'), available: true, volume: 20 },
    ],
    now_playing: { state: 'playing', title: '500 Miles High', duration: 200, position: 10, position_at: 1 },
  });
  const api = () => {
    const sent = [];
    return {
      sent,
      musicModeRooms: async (body) => { sent.push(['rooms', body]); return null; },
      musicModeStart: async (rooms) => { sent.push(['start', rooms]); return null; },
      musicModeVolume: async (level, room) => { sent.push(['volume', level, room]); return null; },
    };
  };
  const button = (root, text) => [...root.querySelectorAll('button')].find((b) => b.textContent === text);

  beforeEach(() => _resetMusicMode());
  afterEach(() => _resetMusicMode());

  it('offers a way into music mode, saying so when one runs', () => {
    const live = { callService: () => {}, api: api(), states: states({ lr: 'playing', group: [LR, K] }) };
    const sheet = mediaSheet(live, K, SPEAKERS);
    sheet.paint(live.states);
    expect(button(sheet.root, 'Music mode')).toBeTruthy();
    setMusicMode(session(['kitchen', 'living_room']));
    // Repainted by the push, not the next state batch.
    expect(button(sheet.root, 'Music mode · 2 rooms')).toBeTruthy();
    expect(sheet.root.querySelector('.hd-win__np-where').textContent).toBe('Music mode · Kitchen · Living Room');
    sheet.destroy();
  });

  it('joins, leaves and sets levels through the session, never around it', async () => {
    const a = api();
    const calls = [];
    const live = { callService: (...args) => calls.push(args), api: a, states: states({ lr: 'playing', group: [LR, K] }) };
    setMusicMode(session(['kitchen', 'living_room']));
    const sheet = mediaSheet(live, K, SPEAKERS);
    sheet.paint(live.states);
    const row = (name) => [...sheet.root.querySelectorAll('.hd-win__room')].find((r) => r.textContent.startsWith(name));
    expect(row('Living room').querySelector('.hd-win__room-action').textContent).toBe('Leave');
    expect(row('Bedroom').querySelector('.hd-win__room-action').textContent).toBe('Join');
    expect(row('Living room').textContent).toMatch(/Music mode/);
    row('Living room').querySelector('.hd-win__room-action').click();
    row('Bedroom').querySelector('.hd-win__room-action').click();
    button(sheet.root, 'Everywhere').click();
    await Promise.resolve();
    expect(a.sent).toEqual([
      ['rooms', { remove: ['living_room'] }],
      ['rooms', { add: ['bedroom'] }],
      ['start', 'all'],
    ]);
    // No Home Assistant join or unjoin went past the session.
    expect(calls.filter(([, service]) => /join/.test(service))).toEqual([]);
    // "Play here" would pull the house's queue out of the session.
    expect(sheet.root.querySelector('.hd-win__np-away').hidden).toBe(true);
    sheet.destroy();
  });

  it('a session room is matched by the name people know it by', () => {
    const s = session(['kitchen']);
    expect(sessionRoomFor({ attributes: { friendly_name: 'Kitchen speaker' } }, K, s)?.id).toBe('kitchen');
    expect(sessionRoomFor({ attributes: { friendly_name: 'Living Room Speaker' } }, LR, s)?.id).toBe('living_room');
    expect(sessionRoomFor({ attributes: { friendly_name: 'Garage' } }, 'media_player.garage', s)).toBeNull();
    expect(sessionRoomFor({ attributes: { friendly_name: 'Kitchen' } }, K, { ...s, active: false })).toBeNull();
  });
});

describe('rooms as a group', () => {
  const row = (root, name) => [...root.querySelectorAll('.hd-win__room')].find((r) => r.textContent.startsWith(name));

  it('shows the group as one thing and each room as in or out of it', async () => {
    const live = { callService: () => {}, states: states({ lr: 'playing', group: [LR, K] }) };
    const sheet = mediaSheet(live, B, SPEAKERS);
    sheet.paint(live.states);
    await vi.waitFor(() => expect(sheet.root.querySelector('.hd-win__room-group').hidden).toBe(false));
    expect(sheet.root.querySelector('.hd-win__room-group').textContent).toBe('Playing together in 2 rooms');
    const inGroup = row(sheet.root, 'Kitchen').querySelector('.hd-win__room-action');
    expect(inGroup.getAttribute('aria-pressed')).toBe('true');
    expect(inGroup.getAttribute('aria-label')).toBe('Take Kitchen out of the group');
    const out = row(sheet.root, 'Bedroom').querySelector('.hd-win__room-action');
    expect(out.getAttribute('aria-pressed')).toBe('false');
    expect(out.getAttribute('aria-label')).toBe('Add Bedroom to the group');
  });

  it('explains a room that cannot join instead of hiding it, and does nothing when pressed', async () => {
    const calls = [];
    const s = states({ k: 'playing' });
    s[LR] = { state: 'playing', attributes: { friendly_name: 'Living Room Speaker', app_id: 'tv' } };
    s[B] = { state: 'unavailable', attributes: { friendly_name: 'Bedroom Speaker' } };
    const live = { callService: (...a) => calls.push(a), states: s };
    const sheet = mediaSheet(live, K, SPEAKERS);
    sheet.paint(s);
    await vi.waitFor(() => expect(row(sheet.root, 'Living room').textContent).toContain('which can\u2019t be shared'.replace('\u2019', "'")));
    const tv = row(sheet.root, 'Living room').querySelector('.hd-win__room-action');
    expect(tv.hidden).toBe(false);
    expect(tv.textContent).toBe("Can't join");
    expect(tv.getAttribute('aria-disabled')).toBe('true');
    tv.click();
    const gone = row(sheet.root, 'Bedroom');
    expect(gone.textContent).toContain('Not available right now');
    gone.querySelector('.hd-win__room-action').click();
    expect(calls).toEqual([]);
  });
});
