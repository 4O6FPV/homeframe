/**
 * Music mode — a stand-in for the backend (docs/MUSIC-MODE.md), for the
 * harness (music-harness.html) and the tests. It keeps one session, answers
 * the contract's endpoints with a little latency, and pushes the whole state
 * to every subscriber after each change — the way the panel socket does — so
 * the full screen can be built, driven and screenshotted with no server.
 *
 * Not imported by the runtime.
 */

import { sessionPhase } from '../../core/music-mode.js';

const TRACKS = [
  { title: 'Morning Tide', artist: 'The Lanterns', album: 'Harbor Lights', duration: 214 },
  { title: 'Paper Planes at Dusk', artist: 'Juniper Avenue', album: 'Low Sun', duration: 187 },
  { title: 'Slow Orbit', artist: 'Field Notes', album: 'Small Hours', duration: 243 },
  { title: 'Wildflower Static', artist: 'The Lanterns', album: 'Harbor Lights', duration: 199 },
  { title: 'Northbound', artist: 'Cedar & Pine', album: 'Overland', duration: 265 },
  { title: 'Glass Garden', artist: 'Juniper Avenue', album: 'Low Sun', duration: 176 },
];

export const MOCK_LYRICS = [
  '[00:00.00] Out where the water meets the morning',
  '[00:06.00] Lanterns on the harbor wall',
  '[00:12.00] Every boat a quiet warning',
  '[00:18.00] Every wave a slow recall',
  '[00:24.00] ',
  '[00:26.00] Hold on, hold on to the tide',
].join('\n');

// Never fetched as such: covers go through /api/media/cover, which the
// harness stubs (and a test never loads).
const art = (seed) => `https://covers.example/${encodeURIComponent(seed)}.jpg`;

export function mockRooms() {
  return [
    { id: 'kitchen', name: 'Kitchen', in: false, available: true, audio: 'speaker', tv: null, volume: 32, muted: false },
    { id: 'office', name: 'Office', in: false, available: true, audio: 'speaker', tv: 'office', volume: 28, muted: false },
    { id: 'bedroom', name: 'Bedroom', in: false, available: true, audio: 'speaker', tv: 'bedroom', volume: 18, muted: false },
    { id: 'living_room', name: 'Living Room', in: false, available: true, audio: 'speaker', tv: 'living_room', volume: 30, muted: false },
    { id: 'garage', name: 'Garage', in: false, available: false, audio: 'tv', tv: 'garage', volume: 30, muted: false },
  ];
}

export function createMockMusicServer({
  latency = 120,
  now = () => Date.now() / 1000,
  images = true,
  // The house's rooms, as mockRooms() shapes them (the in-browser demo's own).
  rooms: roomsOf = mockRooms,
  // "Follow me": off (no `follow` in the state, as in a house that never
  // turned it on), or the made-up person who can be followed and how often
  // (seconds) the script walks them to the next room.
  follow: followWho = null,
  followEvery = 8,
} = {}) {
  let failing = null;
  const subscribers = new Set();
  let ids = 0;
  const item = (track) => {
    ids += 1;
    return {
      id: `q${ids}`,
      uri: `library://track/${ids}`,
      ...track,
      image: images ? art(track.album) : null,
    };
  };
  let playlists = [
    { id: 'p1', name: 'Sunday Kitchen', image: images ? art('Sunday Kitchen') : null, track_count: 3, editable: true },
    { id: 'p2', name: 'Focus', image: images ? art('Focus') : null, track_count: 2, editable: true },
    { id: 'p3', name: 'All favorited tracks', image: null, track_count: 6, editable: false },
  ];
  const playlistTracks = {
    p1: TRACKS.slice(0, 3).map((t, i) => ({ ...t, uri: `library://track/p1-${i}`, position: i, image: images ? art(t.album) : null })),
    p2: TRACKS.slice(3, 5).map((t, i) => ({ ...t, uri: `library://track/p2-${i}`, position: i, image: images ? art(t.album) : null })),
    p3: TRACKS.map((t, i) => ({ ...t, uri: `library://track/p3-${i}`, position: i, image: images ? art(t.album) : null })),
  };

  let session = {
    active: false,
    rooms: roomsOf(),
    volume: 0,
    now_playing: null,
    queue: { index: -1, items: [] },
    shuffle: false,
    repeat: 'off',
    started_at: 0,
    updated_at: now(),
  };

  /* Follow me, scripted: the person walks to the next room with a speaker
   * every `followEvery` seconds. Its room joins, the one following brought
   * leaves, and the move is logged, as the server does it. */
  let followTimer = 0;
  const followOff = () => (followWho ? {
    available: true, people: [{ ...followWho, signal: true }], on: false, person: null, by: null,
    status: 'off', room: null, note: null, paused: false, back: false, pinned: [], moves: [],
  } : null);
  session.follow = followOff();
  const stopFollow = () => {
    clearTimeout(followTimer);
    followTimer = 0;
    session.follow = followOff();
  };
  const stepFollow = () => {
    const f = session.follow;
    if (!f?.on || !session.active) return;
    const able = session.rooms.filter((r) => r.available && r.audio === 'speaker');
    const next = able[(able.findIndex((r) => r.id === f.room) + 1) % able.length];
    if (next && next.id !== f.room) {
      const from = session.rooms.find((r) => r.id === f.room);
      next.in = true;
      if (from && !f.pinned.includes(from.id)) from.in = false;
      f.moves = [...f.moves, { at: Math.round(now()), who: f.person.name, from: from?.name ?? null, to: next.name }].slice(-20);
      f.room = next.id;
      commit();
    }
    followTimer = setTimeout(stepFollow, followEvery * 1000);
  };

  const position = () => {
    const np = session.now_playing;
    if (!np) return 0;
    return sessionPhase(np) === 'playing' ? Math.min(np.duration, np.position + (now() - np.position_at)) : np.position;
  };
  const setNow = (entry, state = 'playing') => {
    session.now_playing = {
      state,
      uri: entry.uri,
      title: entry.title,
      artist: entry.artist,
      album: entry.album,
      image: entry.image ? `/api/media/cover?w=1024&url=${encodeURIComponent(entry.image)}` : null,
      duration: entry.duration,
      position: 0,
      position_at: now(),
      ...(entry.lyrics ? { lyrics: entry.lyrics } : {}),
    };
  };
  const globalOf = () => {
    const rooms = session.rooms.filter((r) => r.in);
    // The backend's: the loudest room in the session.
    return rooms.length ? Math.max(...rooms.map((r) => r.volume)) : 0;
  };
  const commit = () => {
    session.volume = globalOf();
    session.queue.offset = 0;
    session.queue.total = session.queue.items.length;
    for (const room of session.rooms) room.playing = room.in && sessionPhase(session.now_playing) === 'playing';
    session.updated_at = now();
    const copy = JSON.parse(JSON.stringify(session));
    for (const fn of subscribers) setTimeout(() => fn(copy), Math.round(latency / 2));
    return copy;
  };
  const answer = (fn) => new Promise((resolve, reject) => {
    setTimeout(() => {
      if (failing) {
        const error = Object.assign(new Error(failing), { status: 502 });
        failing = null;
        reject(error);
        return;
      }
      try {
        resolve(fn());
      } catch (error) {
        reject(error);
      }
    }, latency);
  });
  const ok = () => ({ ok: true });

  const api = {
    musicMode: () => answer(() => JSON.parse(JSON.stringify(session))),
    musicModeStart: (rooms, { uri } = {}) => answer(() => {
      const wanted = rooms === 'all' ? null : new Set(rooms);
      session.active = true;
      session.started_at = now();
      for (const room of session.rooms) room.in = room.available && (!wanted || wanted.has(room.id));
      if (!session.queue.items.length) {
        session.queue = { index: 0, items: TRACKS.map(item) };
        session.queue.items[0].lyrics = MOCK_LYRICS;
      }
      const first = uri ? { ...session.queue.items[0], ...item({ ...TRACKS[2], title: 'Started from search' }), uri } : session.queue.items[0];
      setNow(first);
      commit();
      return ok();
    }),
    musicModeRooms: ({ add = [], remove = [] } = {}) => answer(() => {
      for (const room of session.rooms) {
        if (add.includes(room.id) && room.available) room.in = true;
        if (remove.includes(room.id)) room.in = false;
      }
      commit();
      return ok();
    }),
    musicModeTransport: (action, at) => answer(() => {
      const np = session.now_playing;
      const q = session.queue;
      if (action === 'seek' && np) { np.position = at; np.position_at = now(); }
      if ((action === 'pause' || (action === 'toggle' && sessionPhase(np) === 'playing')) && np) {
        np.position = position(); np.position_at = now(); np.state = 'paused';
      } else if ((action === 'play' || action === 'toggle') && np) {
        np.position_at = now(); np.state = 'playing';
      }
      if (action === 'next' && q.index + 1 < q.items.length) { q.index += 1; setNow(q.items[q.index]); }
      if (action === 'previous') {
        if (position() > 3) { np.position = 0; np.position_at = now(); }
        else if (q.index > 0) { q.index -= 1; setNow(q.items[q.index]); }
      }
      commit();
      return ok();
    }),
    musicModeSetMode: ({ shuffle, repeat } = {}) => answer(() => {
      if (shuffle !== undefined) session.shuffle = shuffle;
      if (repeat !== undefined) session.repeat = repeat;
      commit();
      return ok();
    }),
    musicModeVolume: (level, roomId) => answer(() => {
      if (roomId) {
        const room = session.rooms.find((r) => r.id === roomId);
        if (room) room.volume = level;
      } else {
        const from = globalOf();
        for (const room of session.rooms.filter((r) => r.in)) {
          room.volume = Math.max(0, Math.min(100, from ? Math.round((room.volume * level) / from) : level));
        }
      }
      commit();
      return ok();
    }),
    musicModeMute: (muted, roomId) => answer(() => {
      for (const room of session.rooms) if (roomId ? room.id === roomId : room.in) room.muted = muted;
      commit();
      return ok();
    }),
    musicModePlay: (uri, enqueue) => answer(() => {
      const entry = item({ ...TRACKS[ids % TRACKS.length], title: `Added ${uri.split('/').pop()}` });
      entry.uri = uri;
      const q = session.queue;
      if (enqueue === 'next') q.items.splice(q.index + 1, 0, entry);
      else if (enqueue === 'add') q.items.push(entry);
      else { q.items.splice(q.index + 1, 0, entry); q.index += 1; setNow(entry); }
      commit();
      // Where an added song landed, as the server says it (api/music_mode.py `guest_add`).
      if (enqueue === 'next' || enqueue === 'add') {
        const position = q.items.indexOf(entry) - q.index;
        return { ...ok(), added: { position, in_line: null } };
      }
      return ok();
    }),
    musicModeQueue: (action, { itemId, to } = {}) => answer(() => {
      const q = session.queue;
      const at = q.items.findIndex((i) => i.id === itemId);
      const current = q.items[q.index];
      if (action === 'play_index' && at >= 0) { q.index = at; setNow(q.items[at]); }
      if (action === 'remove' && at >= 0) { q.items.splice(at, 1); q.index = q.items.indexOf(current); }
      if (action === 'move' && at >= 0) {
        const [moved] = q.items.splice(at, 1);
        q.items.splice(Math.max(0, Math.min(q.items.length, to)), 0, moved);
        q.index = q.items.indexOf(current);
      }
      if (action === 'clear') session.queue = current ? { index: 0, items: [current] } : { index: -1, items: [] };
      commit();
      return ok();
    }),
    musicModeFollow: (on, person) => answer(() => {
      if (!session.follow) throw Object.assign(new Error('Follow me is turned off for this home'), { status: 409 });
      if (!session.active) throw Object.assign(new Error('Music mode is not on'), { status: 409 });
      stopFollow();
      if (on) {
        const who = session.follow.people.find((p) => p.id === person) ?? session.follow.people[0];
        const inside = session.rooms.filter((r) => r.in);
        Object.assign(session.follow, {
          on: true, person: { id: who.id, name: who.name }, by: '', status: 'following',
          room: inside[0]?.id ?? null, pinned: inside.slice(1).map((r) => r.id),
        });
        followTimer = setTimeout(stepFollow, followEvery * 1000);
      }
      commit();
      return ok();
    }),
    musicModeFollowResume: () => answer(() => {
      if (session.follow?.on) Object.assign(session.follow, { paused: false, back: false, status: 'following', note: null });
      commit();
      return ok();
    }),
    /* A screen's sound in rooms (#265): off in this made-up house, as in a
     * real one that never turned it on (no `screen_sound` in the state). */
    screenSoundChoices: () => answer(() => ({ available: false })),
    screenSoundStart: () => answer(() => {
      throw Object.assign(new Error('Playing a screen’s sound in rooms is turned off'), { status: 403 });
    }),
    screenSoundStop: () => answer(() => ok()),
    musicModeEnd: () => answer(() => {
      stopFollow();
      session = { ...session, active: false, now_playing: null, queue: { index: -1, items: [] }, rooms: roomsOf() };
      commit();
      return ok();
    }),
    musicSearch: (query) => answer(() => ({
      results: {
        tracks: TRACKS.slice(0, 5).map((t, i) => ({ uri: `library://track/s${i}`, name: t.title, kind: 'track', artist: t.artist, album: t.album, image: images ? art(t.album) : null })),
        albums: ['Harbor Lights', 'Low Sun', 'Overland'].map((name, i) => ({ uri: `library://album/${i}`, name, kind: 'album', artist: TRACKS[i].artist, image: images ? art(name) : null })),
        artists: ['The Lanterns', 'Juniper Avenue'].map((name, i) => ({ uri: `library://artist/${i}`, name, kind: 'artist', image: images ? art(name) : null })),
        playlists: [{ uri: 'library://playlist/s1', name: `${query} mix`, kind: 'playlist', image: null }],
      },
    })),
    musicPlaylists: () => answer(() => ({ playlists: JSON.parse(JSON.stringify(playlists)) })),
    musicPlaylistTracks: (id) => answer(() => ({ tracks: JSON.parse(JSON.stringify(playlistTracks[id] ?? [])) })),
    musicPlaylistCreate: (name) => answer(() => {
      const made = { id: `p${playlists.length + 1}`, name, image: null, track_count: 0, editable: true };
      playlists = [...playlists, made];
      playlistTracks[made.id] = [];
      return made;
    }),
    musicPlaylistAdd: (id, uris) => answer(() => {
      const list = playlistTracks[id] ?? [];
      for (const uri of uris) list.push({ ...TRACKS[0], uri, position: list.length });
      playlistTracks[id] = list;
      return ok();
    }),
    musicPlaylistRemove: (id, positions) => answer(() => {
      playlistTracks[id] = (playlistTracks[id] ?? []).filter((t) => !positions.includes(t.position))
        .map((t, i) => ({ ...t, position: i }));
      return ok();
    }),
  };

  return {
    api,
    /** Every push goes to `fn(state)`, the way the panel socket delivers one. */
    subscribe(fn) {
      subscribers.add(fn);
      setTimeout(() => fn(JSON.parse(JSON.stringify(session))), 0);
      return () => subscribers.delete(fn);
    },
    /** Start a session synchronously, for a harness that opens on a running one. */
    seed({ rooms = ['kitchen', 'office'], lyrics = true, paused = false, queue = 'normal', titles = 'normal' } = {}) {
      session.active = true;
      session.started_at = now();
      for (const room of session.rooms) room.in = rooms.includes(room.id);
      /* The fit fixtures (UI-STANDARDS FIT-9): a 90-character title, nothing
       * after the current track, or a long queue. */
      const LONG = ' and the Very Long Subtitle of the Extended Anniversary Remaster (Live)';
      let tracks = titles === 'long'
        ? TRACKS.map((t) => ({ ...t, title: `${t.title}${LONG}`, artist: `${t.artist} featuring the Northern Harbor Choir` }))
        : TRACKS;
      if (queue === 'empty') tracks = tracks.slice(0, 2);
      if (queue === 'long') tracks = Array.from({ length: 60 }, (_, i) => ({ ...tracks[i % tracks.length], title: `${tracks[i % tracks.length].title}${i >= tracks.length ? ` ${i + 1}` : ''}` }));
      session.queue = { index: 1, items: tracks.map(item) };
      if (lyrics) session.queue.items[1].lyrics = MOCK_LYRICS;
      setNow(session.queue.items[1], paused ? 'paused' : 'playing');
      session.now_playing.position = 42;
      session.now_playing.position_at = now();
      return commit();
    },
    /**
     * Push the way production does while a session plays (measured 2026-11-26):
     * a push every 0.4-3 s for things that are not the clock (a room's volume or
     * state), each carrying the position re-read from the speakers, which is off
     * the true timeline by up to `wobble` seconds either way (Sonos reports whole
     * seconds; Music Assistant stamps them when it hears them). Returns a stop.
     */
    prodlike({ wobble = 0.45, min = 0.4, max = 3, random = Math.random } = {}) {
      let timer = 0;
      const step = () => {
        const np = session.now_playing;
        if (np && sessionPhase(np) === 'playing') {
          const exact = position();
          np.position = Math.max(0, exact + (random() * 2 - 1) * wobble);
          np.position_at = now();
          const room = session.rooms.find((r) => r.in);
          if (room) room.volume = Math.max(0, Math.min(100, room.volume + (random() < 0.5 ? -1 : 1)));
          commit();
        }
        timer = setTimeout(step, 1000 * (min + random() * (max - min)));
      };
      timer = setTimeout(step, 1000 * min);
      return () => clearTimeout(timer);
    },
    /** The next request fails with this message (to see a rollback). */
    failNext(message = 'Music Assistant is not answering') { failing = message; },
    get state() { return session; },
  };
}
