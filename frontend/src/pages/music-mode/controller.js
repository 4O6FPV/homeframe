/**
 * Music mode — what a tap does. Every verb draws its answer at once (a patch
 * over the session, core/music-mode.js), sends the request, and on failure
 * drops the patch — the screen falls back to what the server last said — and
 * says why. The DOM never edits itself: it repaints from the session view, so
 * an optimistic answer and a pushed one take exactly the same path.
 */

import {
  getMusicMode,
  livePosition,
  nextRepeat,
  patchMusicMode,
  scaleRooms,
  serverNow,
  sessionPhase,
  setMusicMode,
} from '../../core/music-mode.js';
import { addedWords } from '../../core/music-access.js';
import { isolate } from '../../core/format.js';
import { t } from '../../core/i18n.js';

/** A reply that is itself a session (or carries one) is taken as the newest state. */
function takeReply(reply) {
  if (!reply || typeof reply !== 'object') return;
  const body = reply.state && typeof reply.state === 'object' ? reply.state : reply;
  if ('active' in body && Array.isArray(body.rooms)) setMusicMode(body);
}

/** The track a queue item stands for, as `now_playing` would carry it. */
function nowFrom(item, state = 'playing') {
  return {
    state,
    uri: item.uri ?? '',
    title: item.title ?? item.name ?? '',
    artist: item.artist ?? '',
    album: item.album ?? '',
    image: item.image ?? null,
    duration: Number(item.duration) || 0,
    position: 0,
    position_at: serverNow(),
  };
}

/** Something from search or a playlist drawn into the queue at once. */
function queuePatch(draft, item, enqueue) {
  const entry = {
    id: `pending:${item.uri}`,
    uri: item.uri,
    title: item.name ?? item.title ?? '',
    artist: item.artist ?? '',
    image: item.image ?? null,
    duration: Number(item.duration) || 0,
    pending: true,
  };
  // Only a track has a known shape in the queue; an album or a playlist
  // is many tracks, and the server's answer brings them.
  const single = !item.kind || item.kind === 'track';
  if (enqueue === 'play' || enqueue === 'replace') {
    draft.now_playing = nowFrom(entry);
    if (enqueue === 'replace') draft.queue = { index: 0, items: single ? [entry] : [] };
  } else if (single && enqueue === 'next') {
    draft.queue.items.splice(draft.queue.index + 1, 0, entry);
    draft.queue.total += 1;
  } else if (single) {
    draft.queue.items.push(entry);
    draft.queue.total += 1;
  }
  return draft;
}

export function createMusicModeController({ api, notify = () => {} } = {}) {
  /* One request per verb key on the wire at a time where repeating would be
   * wrong (a second Next while the first is unanswered skips two). */
  const busy = new Set();

  async function run(label, patch, call, { key = '', onError = null } = {}) {
    if (key && busy.has(key)) return null;
    if (key) busy.add(key);
    const handle = patch ? patchMusicMode(patch) : null;
    try {
      const reply = await call();
      takeReply(reply);
      handle?.done();
      return reply ?? {};
    } catch (error) {
      handle?.fail();
      if (onError) onError(error);
      else notify(error?.message || `${label} did not work`, 'error');
      return null;
    } finally {
      if (key) busy.delete(key);
    }
  }

  const findRoom = (draft, id) => draft.rooms.find((room) => room.id === id);

  return {
    /** Read the session now (a screen opening; a reconnect). */
    async refresh() {
      try {
        setMusicMode(await api.musicMode(), Date.now(), { fresh: true });
        return true;
      } catch {
        // The push is the authority; a failed read just waits for it.
        return false;
      }
    },

    start(rooms, { uri, enqueue } = {}) {
      return run('Starting music mode', (draft) => {
        draft.active = true;
        const wanted = rooms === 'all' ? null : new Set(rooms);
        for (const room of draft.rooms) {
          if (room.available && (!wanted || wanted.has(room.id))) room.in = true;
        }
        return draft;
      }, () => api.musicModeStart(rooms, { uri, enqueue }), { key: 'start' });
    },

    /** Add or drop one room, without stopping the music. */
    setRoom(id, on) {
      return run(on ? 'Adding the room' : 'Dropping the room', (draft) => {
        const room = findRoom(draft, id);
        if (room) room.in = on;
        return draft;
      }, () => api.musicModeRooms(on ? { add: [id] } : { remove: [id] }));
    },

    toggle() {
      const now = getMusicMode().now_playing;
      const playing = sessionPhase(now) === 'playing';
      return run(playing ? 'Pausing' : 'Playing', (draft) => {
        if (!draft.now_playing) return draft;
        draft.now_playing.position = livePosition(now);
        draft.now_playing.position_at = serverNow();
        draft.now_playing.state = playing ? 'paused' : 'playing';
        return draft;
      }, () => api.musicModeTransport(playing ? 'pause' : 'play'), { key: 'toggle' });
    },

    /* Skips draw the next track from the queue the session already holds, so
     * the art and the title move with the finger rather than a beat later. */
    next() {
      return run('Skipping', (draft) => {
        const items = draft.queue.items;
        const index = draft.queue.index + 1;
        if (index < items.length) {
          draft.queue.index = index;
          draft.now_playing = nowFrom(items[index]);
        }
        return draft;
      }, () => api.musicModeTransport('next'), { key: 'skip' });
    },

    previous() {
      const now = getMusicMode().now_playing;
      // A press a few seconds in restarts the track, as every player does.
      const restart = livePosition(now) > 3;
      return run('Going back', (draft) => {
        if (restart && draft.now_playing) {
          draft.now_playing.position = 0;
          draft.now_playing.position_at = serverNow();
          return draft;
        }
        const index = draft.queue.index - 1;
        if (index >= 0 && draft.queue.items[index]) {
          draft.queue.index = index;
          draft.now_playing = nowFrom(draft.queue.items[index]);
        }
        return draft;
      }, () => api.musicModeTransport('previous'), { key: 'skip' });
    },

    seek(position) {
      return run('Seeking', (draft) => {
        if (!draft.now_playing) return draft;
        draft.now_playing.position = position;
        draft.now_playing.position_at = serverNow();
        return draft;
      }, () => api.musicModeTransport('seek', position));
    },

    setShuffle(shuffle) {
      return run('Shuffle', (draft) => {
        draft.shuffle = shuffle;
        return draft;
      }, () => api.musicModeSetMode({ shuffle }));
    },

    cycleRepeat() {
      const repeat = nextRepeat(getMusicMode().repeat);
      return run('Repeat', (draft) => {
        draft.repeat = repeat;
        return draft;
      }, () => api.musicModeSetMode({ repeat }));
    },

    /** One room's level, or every room's (no `room`) keeping their balance. */
    setVolume(level, room) {
      const value = Math.max(0, Math.min(100, Math.round(level)));
      return run('Volume', (draft) => {
        if (room) {
          const target = findRoom(draft, room);
          if (target) target.volume = value;
        } else {
          draft.rooms = scaleRooms(draft.rooms, draft.volume, value);
          draft.volume = value;
        }
        return draft;
      }, () => api.musicModeVolume(value, room));
    },

    setMute(muted, room) {
      return run(muted ? 'Muting' : 'Unmuting', (draft) => {
        for (const target of draft.rooms) {
          if (room ? target.id === room : target.in) target.muted = muted;
        }
        return draft;
      }, () => api.musicModeMute(muted, room));
    },

    /**
     * Something from search or a playlist into the session's queue.
     * `play` plays it now; `next` puts it after this track; `add` at the end.
     */
    play(item, enqueue = 'play') {
      return run('Playing that', (draft) => queuePatch(draft, item, enqueue), () => api.musicModePlay(item.uri, enqueue));
    },

    /**
     * A guest's add ("queue only", #67): the end of the queue, or next where
     * the screen allows it. Answers in words for the row it was pressed on
     * rather than a toast: `{ ok, words }`, "Added · 3rd in line", or why not
     * ("The queue already has 3 songs from guests…").
     */
    async add(item, enqueue = 'add') {
      let failed = null;
      const reply = await run(t('music.guest.addingThat'), (draft) => queuePatch(draft, item, enqueue),
        () => api.musicModePlay(item.uri, enqueue), { onError: (error) => { failed = error; } });
      if (reply) return { ok: true, words: addedWords(reply) };
      return { ok: false, words: failed?.message || t('music.guest.couldNotAdd') };
    },

    playIndex(itemId) {
      return run('Playing that', (draft) => {
        const index = draft.queue.items.findIndex((item) => item.id === itemId);
        if (index >= 0) {
          draft.queue.index = index;
          draft.now_playing = nowFrom(draft.queue.items[index]);
        }
        return draft;
      }, () => api.musicModeQueue('play_index', { itemId }));
    },

    remove(itemId) {
      return run('Removing', (draft) => {
        const index = draft.queue.items.findIndex((item) => item.id === itemId);
        if (index >= 0) {
          draft.queue.items.splice(index, 1);
          draft.queue.total = Math.max(0, draft.queue.total - 1);
          if (index < draft.queue.index) draft.queue.index -= 1;
        }
        return draft;
      }, () => api.musicModeQueue('remove', { itemId }));
    },

    /** `to` is the item's new position within the queue window the session sent (`queue.items`, 0-based), as the backend's `move` takes it. */
    move(itemId, to) {
      return run('Moving', (draft) => {
        const items = draft.queue.items;
        const from = items.findIndex((item) => item.id === itemId);
        if (from < 0) return draft;
        const target = Math.max(0, Math.min(items.length - 1, to));
        const current = items[draft.queue.index];
        const [item] = items.splice(from, 1);
        items.splice(target, 0, item);
        if (current) draft.queue.index = items.indexOf(current);
        return draft;
      }, () => api.musicModeQueue('move', { itemId, to }));
    },

    clearQueue() {
      return run('Clearing', (draft) => {
        const current = draft.queue.items[draft.queue.index];
        draft.queue = current ? { index: 0, items: [current] } : { index: -1, items: [] };
        return draft;
      }, () => api.musicModeQueue('clear'));
    },

    /**
     * "Follow <name>" on (a person from the session's `follow.people`) or off
     * for this session. Drawn at once; the server's answer is the truth.
     */
    setFollow(on, person) {
      return run(t('music.follow.failed'), (draft) => {
        if (!draft.follow) return draft;
        draft.follow = on
          ? { ...draft.follow, on: true, person: { id: person.id, name: person.name }, status: 'following', note: null, paused: false, back: false, moves: [] }
          : { ...draft.follow, on: false, person: null, status: 'off', note: null, paused: false, back: false, moves: [] };
        return draft;
      }, () => api.musicModeFollow(on, on ? person?.id : undefined), { key: 'follow', onError: (error) => notify(error?.message || t('music.follow.failed'), 'error') });
    },

    /** Play again after following paused for someone who left. */
    resumeFollow() {
      return run(t('music.follow.resumeFailed'), (draft) => {
        if (draft.follow) draft.follow = { ...draft.follow, paused: false, back: false, status: 'following', note: null };
        if (draft.now_playing) {
          draft.now_playing.position_at = serverNow();
          draft.now_playing.state = 'playing';
        }
        return draft;
      }, () => api.musicModeFollowResume(), { key: 'follow', onError: (error) => notify(error?.message || t('music.follow.resumeFailed'), 'error') });
    },

    /**
     * A wall screen's sound as the session's source (#265), in the rooms the
     * session already has. Drawn at once; the server's answer is the truth.
     *
     * With `rooms` (the start view: no session yet) it starts one in those
     * rooms. Nothing is drawn ahead there: the screen has to answer first,
     * and a start view that turned into a player and back would say "Music
     * mode ended" over a session that never was. A room the server left out
     * (somebody asleep, its speaker busy) is said by name.
     */
    async playScreenSound(source, rooms = null) {
      const fresh = Array.isArray(rooms) && rooms.length > 0;
      const reply = await run(t('music.screenSound.failed'), fresh ? null : (draft) => {
        if (draft.screen_sound) draft.screen_sound = { ...draft.screen_sound, on: { screen: source.screen, name: source.name, silenced: false, left_out: [] } };
        return draft;
      }, () => api.screenSoundStart(fresh ? rooms : null, source.screen), { key: 'screen-sound', onError: (error) => notify(error?.message || t('music.screenSound.failed'), 'error') });
      const out = (reply?.left_out ?? []).filter((entry) => entry?.name);
      if (fresh && out.length) {
        notify(t('music.screenSound.leftOut', { rooms: out.map((entry) => isolate(entry.name)).join(', ') }), 'info');
      }
      return reply;
    },

    /** Stop it: the session it was the source of ends. */
    stopScreenSound() {
      return run(t('music.screenSound.stopFailed'), (draft) => {
        if (draft.screen_sound) draft.screen_sound = { ...draft.screen_sound, on: null };
        return draft;
      }, () => api.screenSoundStop(), { key: 'screen-sound', onError: (error) => notify(error?.message || t('music.screenSound.stopFailed'), 'error') });
    },

    end() {
      return run('Ending music mode', (draft) => {
        draft.active = false;
        for (const room of draft.rooms) room.in = false;
        draft.now_playing = null;
        draft.queue = { index: -1, items: [] };
        return draft;
      }, () => api.musicModeEnd(), { key: 'end' });
    },
  };
}
