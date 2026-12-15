import { afterEach, describe, expect, it, vi } from 'vitest';
import { setCapabilities } from '../core/capabilities.js';

vi.mock('../pages/wall-watch/player.js', () => {
  const players = [];
  return {
    players,
    styles: vi.fn(() => Promise.resolve()),
    openPlayer: vi.fn((item, deps) => {
      const player = { item, deps, close: vi.fn(), command: vi.fn() };
      players.push(player);
      return player;
    }),
    playTitle: vi.fn(() => Promise.resolve(true)),
  };
});

import * as playerModule from '../pages/wall-watch/player.js';
import { SPEAKER_ASK_MS, _resetWallWatch, onWatchDirective, playHere, playTitleHere, watchHere, wireWallWatch } from './wall-watch.js';

const YOUTUBE = { kind: 'youtube', video_id: 'dQw4w9WgXcQ', start_s: 0 };

function boot(watch, capabilities = { onscreen_video: true }) {
  setCapabilities(capabilities);
  const handlers = {};
  const rt = {
    api: {},
    notify: vi.fn(),
    activity: { touch: vi.fn() },
    screensaver: { active: true, exit: vi.fn() },
    connection: { on: (name, fn) => { handlers[name] = fn; }, noteActivity: vi.fn() },
  };
  wireWallWatch(rt);
  handlers.hello({ watch });
  return rt;
}

afterEach(() => {
  _resetWallWatch();
  setCapabilities(null);
  playerModule.players.length = 0;
  vi.clearAllMocks();
});

describe('whether this screen may watch', () => {
  it('needs the capability and the screen’s own switch, both', () => {
    boot({ youtube: true, volume: 35 });
    expect(watchHere()).toEqual({ youtube: true, volume: 35 });
    boot(null);
    expect(watchHere()).toBeNull();
    boot({ youtube: true, volume: 35 }, { onscreen_video: false });
    expect(watchHere()).toBeNull();
  });

  it('a screen that may not never fetches the player', async () => {
    boot(null);
    expect(await playHere(YOUTUBE)).toBe(false);
    expect(await playTitleHere({ title: 'A Film' })).toBe(false);
    onWatchDirective({ type: 'watch', action: 'play', item: YOUTUBE });
    await Promise.resolve();
    expect(playerModule.styles).not.toHaveBeenCalled();
    expect(playerModule.openPlayer).not.toHaveBeenCalled();
  });

  it('YouTube needs its own switch', async () => {
    boot({ youtube: false, volume: 40 });
    expect(await playHere(YOUTUBE)).toBe(false);
    expect(playerModule.openPlayer).not.toHaveBeenCalled();
  });
});

describe('playing here', () => {
  it('wakes the screen and opens the player at the screen’s volume', async () => {
    const rt = boot({ youtube: true, volume: 35 });
    expect(await playHere(YOUTUBE)).toBe(true);
    expect(rt.screensaver.exit).toHaveBeenCalledWith({ via: 'watch' });
    const [player] = playerModule.players;
    expect(player.item).toBe(YOUTUBE);
    expect(player.deps.volume).toBe(35);
    player.deps.keepAwake();
    expect(rt.activity.touch).toHaveBeenCalledTimes(2);
    expect(rt.connection.noteActivity).toHaveBeenCalled();
  });

  it('plays at the screen’s own speaker level where it has one, and sets that level', async () => {
    const rt = boot({ youtube: true, volume: 35 });
    rt.panelId = 'kitchen';
    rt.api.wallSound = vi.fn(async () => ({ speaker: { volume: 60 }, microphone: null, voice: null }));
    rt.api.setWallSound = vi.fn(async () => ({}));
    await playHere(YOUTUBE);
    expect(rt.api.wallSound).toHaveBeenCalledWith('kitchen');
    const { speaker } = playerModule.openPlayer.mock.calls[0][1];
    expect(speaker.level).toBe(60);
    await speaker.set(40);
    expect(rt.api.setWallSound).toHaveBeenCalledWith('kitchen', { speaker_volume: 40 });
  });

  it('opens with the captions the server keeps for this screen, and saves a change there (#240)', async () => {
    const rt = boot({ youtube: true, volume: 35, youtube_captions: true });
    rt.api.mediaHereYoutubeCaptions = vi.fn(async (on) => ({ on }));
    await playHere(YOUTUBE);
    const { captions, saveCaptions } = playerModule.openPlayer.mock.lastCall[1];
    expect(captions).toBe(true);
    await saveCaptions(false);
    expect(rt.api.mediaHereYoutubeCaptions).toHaveBeenCalledWith(false);
    // The next video, before any new hello, opens as it was left.
    await playHere(YOUTUBE);
    expect(playerModule.openPlayer.mock.lastCall[1].captions).toBe(false);
  });

  it('keeps the player’s own volume where the screen has no speaker level to follow', async () => {
    const rt = boot({ youtube: true, volume: 35 });
    rt.panelId = 'kitchen';
    // No speaker; a level nobody knows yet; a tablet's refusal.
    for (const answer of [
      async () => ({ speaker: null, microphone: null, voice: null }),
      async () => ({ speaker: { volume: null } }),
      async () => { throw new Error('409'); },
    ]) {
      rt.api.wallSound = vi.fn(answer);
      await playHere(YOUTUBE);
      expect(playerModule.openPlayer.mock.lastCall[1].speaker).toBeNull();
      expect(playerModule.openPlayer.mock.lastCall[1].volume).toBe(35);
    }
  });

  it('does not wait on a slow answer about the speaker', async () => {
    vi.useFakeTimers();
    try {
      const rt = boot({ youtube: true, volume: 35 });
      rt.panelId = 'kitchen';
      rt.api.wallSound = vi.fn(() => new Promise(() => {}));
      const opening = playHere(YOUTUBE);
      await vi.advanceTimersByTimeAsync(SPEAKER_ASK_MS);
      expect(await opening).toBe(true);
      expect(playerModule.openPlayer.mock.lastCall[1].speaker).toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });

  it('a second play replaces the first', async () => {
    boot({ youtube: true, volume: 35 });
    await playHere(YOUTUBE);
    await playHere({ kind: 'plex', ticket: 't', src: '/x' });
    expect(playerModule.players[0].close).toHaveBeenCalledWith({ quiet: true });
    expect(playerModule.players).toHaveLength(2);
  });

  it('passes commands to what is playing, and stops when switched off', async () => {
    boot({ youtube: true, volume: 35 });
    onWatchDirective({ type: 'watch', action: 'play', item: YOUTUBE });
    await vi.waitFor(() => expect(playerModule.players).toHaveLength(1));
    const [player] = playerModule.players;
    onWatchDirective({ type: 'watch', action: 'volume', value: 20 });
    expect(player.command).toHaveBeenCalledWith('volume', 20);
    onWatchDirective({ type: 'watch', action: 'settings', settings: null });
    expect(player.close).toHaveBeenCalled();
    expect(watchHere()).toBeNull();
  });
});
