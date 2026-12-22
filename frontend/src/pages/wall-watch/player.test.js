import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { resetAlerts, setAlerts } from '../../core/alerts.js';
import { setIntercomCall } from '../../core/intercom.js';
import { getWatching } from '../../core/watching.js';
import {
  DOOR_WATCH_EVENT,
  DUCK_MS,
  FAILED_CLOSE_MS,
  NOTICE_MS,
  PREPARING_AFTER_MS,
  SPEAKER_SEND_MS,
  SUBTITLE_ASK_MS,
  SUBTITLE_LEAD_S,
  SUBTITLE_PART_S,
  SWITCHING_AFTER_MS,
  topCueKeeper,
  WALL_SOUND_EVENT,
  START_TIMEOUT_MS,
  TALK_EVENT,
  YOUTUBE_ORIGIN,
  clock,
  openPlayer as openOne,
  playTitle,
  playlistGoesOn,
  youtubeEmbedUrl,
} from './player.js';

const VIDEO = 'dQw4w9WgXcQ';
const PLEX = {
  kind: 'plex', ticket: 'tick', title: 'A Film', src: '/api/media/here/tick/file', hls: false,
  fallback: '/api/media/here/tick/hls/start.m3u8', poster: null, duration_ms: 5_400_000, resume_ms: 0,
};

let api;
const opened = [];
/** Every player a test opens is closed after it: one left open would take the next test's keys. */
const openPlayer = (...args) => {
  const player = openOne(...args);
  opened.push(player);
  return player;
};
let hlsNative;

/** jsdom's <video> does nothing: give it a state a test can set. */
function media(video, state) {
  for (const [key, value] of Object.entries(state)) {
    Object.defineProperty(video, key, { configurable: true, writable: true, value });
  }
}
const say = (video, name) => video.dispatchEvent(new Event(name));
const videoOf = (player) => player.node.querySelector('video');
const playing = (player) => {
  media(videoOf(player), { paused: false, readyState: 4, ended: false });
  say(videoOf(player), 'playing');
};

beforeEach(() => {
  vi.useFakeTimers();
  api = { mediaHereState: vi.fn(() => Promise.resolve({ ok: true })) };
  hlsNative = true;
  vi.spyOn(HTMLMediaElement.prototype, 'play').mockImplementation(() => Promise.resolve());
  vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(() => {});
  vi.spyOn(HTMLMediaElement.prototype, 'load').mockImplementation(() => {});
  vi.spyOn(HTMLMediaElement.prototype, 'canPlayType').mockImplementation(() => (hlsNative ? 'maybe' : ''));
});

afterEach(() => {
  for (const player of opened.splice(0)) player.close({ quiet: true });
  document.body.replaceChildren();
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe('the small things', () => {
  it('writes a position as a clock', () => {
    expect(clock(7)).toBe('0:07');
    expect(clock(754)).toBe('12:34');
    expect(clock(3723)).toBe('1:02:03');
    expect(clock(-5)).toBe('0:00');
  });

  it('embeds from the privacy-enhanced host, by the id alone', () => {
    const url = new URL(youtubeEmbedUrl(VIDEO, { start: 30, origin: 'http://homeframe.test' }));
    expect(url.origin).toBe('https://www.youtube-nocookie.com');
    expect(url.pathname).toBe(`/embed/${VIDEO}`);
    expect(url.searchParams.get('enablejsapi')).toBe('1');
    expect(url.searchParams.get('start')).toBe('30');
    expect(youtubeEmbedUrl('not an id')).toBeNull();
    expect(youtubeEmbedUrl(`${VIDEO}?autoplay=0&x=`)).toBeNull();
  });

  it('embeds a playlist, alone or from one of its videos, and it ends after its last video', () => {
    const LIST = 'PLrAXtmErZgOeiKm4sgNOknGvNjby9efdf';
    const alone = new URL(youtubeEmbedUrl(undefined, { list: LIST }));
    expect(alone.pathname).toBe('/embed/videoseries');
    expect(alone.searchParams.get('list')).toBe(LIST);
    const within = new URL(youtubeEmbedUrl(VIDEO, { list: LIST }));
    expect(within.pathname).toBe(`/embed/${VIDEO}`);
    expect(within.searchParams.get('list')).toBe(LIST);
    expect(youtubeEmbedUrl(undefined, { list: 'bad&list' })).toBeNull();
    expect(playlistGoesOn({ playlist: ['a', 'b', 'c'], playlistIndex: 1 })).toBe(true);
    expect(playlistGoesOn({ playlist: ['a', 'b', 'c'], playlistIndex: 2 })).toBe(false);
    expect(playlistGoesOn({ playlist: null, playlistIndex: -1 })).toBe(false);
  });
});

describe('a film from Plex', () => {
  it('opens over the board at the screen’s volume and plays the ticket’s address', () => {
    const player = openPlayer(PLEX, { api, volume: 35 });
    const video = videoOf(player);
    expect(player.node.isConnected).toBe(true);
    expect(player.node.dataset.mode).toBe('full');
    expect(video.getAttribute('src')).toBe('/api/media/here/tick/file');
    expect(video.volume).toBeCloseTo(0.35);
    expect(player.node.querySelector('.hd-watch__message').textContent).toBe('Starting…');
    playing(player);
    expect(player.node.dataset.state).toBe('playing');
    expect(player.node.querySelector('.hd-watch__message').textContent).toBe('');
  });

  it('picks up where Plex says it was left', () => {
    const player = openPlayer({ ...PLEX, resume_ms: 600_000 }, { api });
    media(videoOf(player), { currentTime: 0 });
    say(videoOf(player), 'loadedmetadata');
    expect(videoOf(player).currentTime).toBe(600);
  });

  it('tells the house what it plays, and when it stops', () => {
    const player = openPlayer(PLEX, { api, volume: 40 });
    media(videoOf(player), { currentTime: 61 });
    playing(player);
    expect(api.mediaHereState).toHaveBeenLastCalledWith(expect.objectContaining({
      kind: 'plex', state: 'playing', title: 'A Film', position_s: 61, ticket: 'tick', ended: false,
    }));
    player.close();
    expect(api.mediaHereState).toHaveBeenLastCalledWith(expect.objectContaining({ state: 'idle', ended: false }));
  });

  it('closes itself when the film ends, and says it was watched to the end', () => {
    const onClose = vi.fn();
    const player = openPlayer(PLEX, { api, onClose });
    playing(player);
    say(videoOf(player), 'ended');
    expect(player.node.isConnected).toBe(false);
    expect(onClose).toHaveBeenCalledWith(player);
    expect(api.mediaHereState).toHaveBeenLastCalledWith(expect.objectContaining({ state: 'idle', ended: true }));
  });

  it('falls back to Plex’s converted stream when the browser refuses the file', () => {
    const player = openPlayer(PLEX, { api });
    say(videoOf(player), 'error');
    expect(videoOf(player).getAttribute('src')).toBe('/api/media/here/tick/hls/start.m3u8');
    expect(player.node.dataset.state).not.toBe('failed');
  });

  describe('a title Plex converts (HLS)', () => {
    const HLS = { ...PLEX, hls: true, src: PLEX.fallback, fallback: null };
    const last = () => api.mediaHereState.mock.calls.at(-1)[0];

    it('is as long as the film, whatever the stream says while it is still being converted', () => {
      const player = openPlayer(HLS, { api });
      playing(player);
      // Ten minutes converted so far, of a 90 minute film.
      media(videoOf(player), { currentTime: 60, duration: 600 });
      say(videoOf(player), 'timeupdate');
      expect(player.node.querySelector('.hd-watch__time').textContent).toBe('1:00 / 1:30:00');
      expect(last()).toEqual(expect.objectContaining({ duration_s: 5400 }));
    });

    it('a seek past what is converted asks for that place in the film, and reports it', () => {
      const player = openPlayer(HLS, { api });
      playing(player);
      media(videoOf(player), { currentTime: 60, duration: 600 });
      player.command('seek', 3000);
      // The film's own time: the stream starts at the film's start, so the
      // browser asks Plex for that part and Plex converts from there.
      expect(videoOf(player).currentTime).toBe(3000);
      expect(last()).toEqual(expect.objectContaining({ position_s: 3000, duration_s: 5400 }));
      // While that part is fetched it is loading, at the same place.
      media(videoOf(player), { readyState: 1 });
      say(videoOf(player), 'waiting');
      expect(last()).toEqual(expect.objectContaining({ state: 'loading', position_s: 3000 }));
      // Past the film's end is its last second, never beyond.
      player.command('seek', 99_999);
      expect(videoOf(player).currentTime).toBe(5399);
    });

    it('the seek bar spans the film', () => {
      const player = openPlayer(HLS, { api });
      playing(player);
      media(videoOf(player), { currentTime: 0, duration: 600 });
      const bar = player.node.querySelector('.hd-watch__seek');
      bar.value = '500';
      bar.dispatchEvent(new Event('change'));
      expect(videoOf(player).currentTime).toBe(2700);
    });

    it('a file that fell back to the converted stream is still the film’s length', () => {
      const player = openPlayer(PLEX, { api });
      say(videoOf(player), 'error');
      media(videoOf(player), { currentTime: 30, duration: 120 });
      playing(player);
      expect(last()).toEqual(expect.objectContaining({ position_s: 30, duration_s: 5400 }));
    });
  });

  it('a seek asked for before the video has loaded is where it starts, not the resume point', () => {
    const player = openPlayer({ ...PLEX, resume_ms: 600_000 }, { api });
    media(videoOf(player), { readyState: 0, currentTime: 0 });
    player.command('seek', 1200);
    say(videoOf(player), 'loadedmetadata');
    expect(videoOf(player).currentTime).toBe(1200);
  });

  it('says so and closes itself when nothing can play it: never a black screen', () => {
    hlsNative = false;
    const player = openPlayer(PLEX, { api });
    say(videoOf(player), 'error');
    expect(player.node.dataset.state).toBe('failed');
    expect(player.node.querySelector('.hd-watch__message').textContent).toMatch(/needs converting/);
    expect(player.node.querySelector('.hd-watch__stage').hidden).toBe(true);
    vi.advanceTimersByTime(FAILED_CLOSE_MS);
    expect(player.node.isConnected).toBe(false);
  });

  it('does not ask for a converted stream this browser cannot play', () => {
    hlsNative = false;
    const player = openPlayer({ ...PLEX, hls: true, src: PLEX.fallback, fallback: null }, { api });
    expect(player.node.dataset.state).toBe('failed');
    expect(videoOf(player).getAttribute('src')).toBeNull();
  });

  it('gives up on a playback that never starts', () => {
    const player = openPlayer(PLEX, { api });
    vi.advanceTimersByTime(START_TIMEOUT_MS);
    expect(player.node.dataset.state).toBe('failed');
    expect(player.node.querySelector('.hd-watch__message').textContent).toMatch(/did not start/);
    vi.advanceTimersByTime(FAILED_CLOSE_MS);
    expect(player.node.isConnected).toBe(false);
  });

  it('has big controls with names, and they work', () => {
    const player = openPlayer(PLEX, { api });
    playing(player);
    const named = (name) => player.node.querySelector(`button[aria-label="${name}"]`);
    for (const name of ['Pause', 'Back 10 seconds', 'Forward 30 seconds', 'Mute', 'Shrink to the corner', 'Close']) {
      expect(named(name), name).not.toBeNull();
    }
    named('Pause').click();
    expect(HTMLMediaElement.prototype.pause).toHaveBeenCalled();
    named('Shrink to the corner').click();
    expect(player.node.dataset.mode).toBe('mini');
    expect(named('Full screen')).not.toBeNull();
    named('Close').click();
    expect(player.node.isConnected).toBe(false);
  });

  it('answers the keyboard', () => {
    const player = openPlayer(PLEX, { api, volume: 40 });
    playing(player);
    media(videoOf(player), { currentTime: 100, duration: 5400 });
    const key = (name) => document.dispatchEvent(new KeyboardEvent('keydown', { key: name, bubbles: true, cancelable: true }));
    key('ArrowRight');
    expect(videoOf(player).currentTime).toBe(130);
    key('ArrowLeft');
    expect(videoOf(player).currentTime).toBe(120);
    key('ArrowUp');
    expect(videoOf(player).volume).toBeCloseTo(0.45);
    key(' ');
    expect(HTMLMediaElement.prototype.pause).toHaveBeenCalled();
    key('Escape');
    expect(player.node.isConnected).toBe(false);
  });

  it('takes pause, seek, volume and stop from elsewhere', () => {
    const player = openPlayer(PLEX, { api });
    playing(player);
    media(videoOf(player), { duration: 5400 });
    player.command('volume', 20);
    expect(videoOf(player).volume).toBeCloseTo(0.2);
    player.command('seek', 900);
    expect(videoOf(player).currentTime).toBe(900);
    player.command('pause');
    expect(HTMLMediaElement.prototype.pause).toHaveBeenCalled();
    player.command('stop');
    expect(player.node.isConnected).toBe(false);
  });
});

describe('the house’s moments', () => {
  it('a call pauses it and moves it out of the way, and it carries on after', async () => {
    const player = openPlayer(PLEX, { api });
    playing(player);
    HTMLMediaElement.prototype.play.mockClear();

    setIntercomCall({ id: 'c1', state: 'ringing' });
    expect(HTMLMediaElement.prototype.pause).toHaveBeenCalled();
    expect(player.node.dataset.mode).toBe('mini');

    setIntercomCall({ id: 'c1', state: 'ended', reason: 'hung_up' });
    await Promise.resolve();
    expect(player.node.dataset.mode).toBe('full');
    expect(HTMLMediaElement.prototype.play).toHaveBeenCalledTimes(1);
  });

  it('a ringing alarm does the same; one that was paused already stays paused', () => {
    const player = openPlayer(PLEX, { api });
    media(videoOf(player), { paused: true, readyState: 4, ended: false });
    HTMLMediaElement.prototype.play.mockClear();
    window.dispatchEvent(new CustomEvent('homeframe-alarm', { detail: { ringing: true } }));
    expect(player.node.dataset.mode).toBe('mini');
    window.dispatchEvent(new CustomEvent('homeframe-alarm', { detail: { ringing: false } }));
    expect(player.node.dataset.mode).toBe('full');
    expect(HTMLMediaElement.prototype.play).not.toHaveBeenCalled();
  });
});

describe('the door answered on this screen', () => {
  it('waits in its corner while somebody talks to a camera from this screen, then carries on', () => {
    const player = openPlayer(PLEX, { api });
    playing(player);
    player.setMode('mini');
    HTMLMediaElement.prototype.play.mockClear();
    HTMLMediaElement.prototype.pause.mockClear();

    window.dispatchEvent(new CustomEvent(TALK_EVENT, { detail: { talking: true } }));
    expect(HTMLMediaElement.prototype.pause).toHaveBeenCalled();
    expect(HTMLMediaElement.prototype.play).not.toHaveBeenCalled();
    window.dispatchEvent(new CustomEvent(TALK_EVENT, { detail: { talking: false } }));
    expect(HTMLMediaElement.prototype.play).toHaveBeenCalledTimes(1);
    expect(player.node.dataset.mode).toBe('mini');
  });

  it('a film somebody paused stays paused after the talking', () => {
    const player = openPlayer(PLEX, { api });
    playing(player);
    media(videoOf(player), { paused: true });
    say(videoOf(player), 'pause');
    HTMLMediaElement.prototype.play.mockClear();
    window.dispatchEvent(new CustomEvent(TALK_EVENT, { detail: { talking: true } }));
    window.dispatchEvent(new CustomEvent(TALK_EVENT, { detail: { talking: false } }));
    expect(HTMLMediaElement.prototype.play).not.toHaveBeenCalled();
  });

  it('waits for the door’s camera to go, not only for the ring', async () => {
    const player = openPlayer(PLEX, { api });
    playing(player);
    HTMLMediaElement.prototype.play.mockClear();

    setIntercomCall({ id: 'd1', mode: 'doorbell', state: 'ringing' });
    expect(player.node.dataset.mode).toBe('mini');
    // Answered here: the call is over, and its card says the camera stays up.
    setIntercomCall({ id: 'd1', mode: 'doorbell', state: 'ended', reason: 'answered' });
    window.dispatchEvent(new CustomEvent(DOOR_WATCH_EVENT, { detail: { watching: true } }));
    await Promise.resolve();
    expect(player.node.dataset.mode).toBe('mini');
    expect(HTMLMediaElement.prototype.play).not.toHaveBeenCalled();

    // Done.
    window.dispatchEvent(new CustomEvent(DOOR_WATCH_EVENT, { detail: { watching: false } }));
    expect(player.node.dataset.mode).toBe('full');
    expect(HTMLMediaElement.prototype.play).toHaveBeenCalledTimes(1);
  });
});

/** The promises a send goes through, settled. */
const settle = async () => { for (let i = 0; i < 5; i += 1) await Promise.resolve(); };

describe('subtitles', () => {
  const SUBS = [
    { id: '11', kind: 'text', src: '/api/media/here/tick/subtitles/11.vtt', label: 'English', lang: 'en', on: false },
    { id: '15', kind: 'text', src: '/api/media/here/tick/subtitles/15.vtt', label: '', lang: '', forced: true, on: false },
    { id: '13', kind: 'picture', src: null, label: 'Deutsch', lang: 'de', on: false },
  ];
  const BURNED = { src: '/api/media/here/tick/hls/start.m3u8', hls: true, fallback: null, restart: true };
  const DIRECT = { src: PLEX.src, hls: false, fallback: PLEX.fallback, restart: true };
  const cc = (player) => player.node.querySelector('.hd-watch__btn--cc');
  const sheet = (player) => player.node.querySelector('.hd-watch__sheet');
  const choices = (player) => [...player.node.querySelectorAll('.hd-watch__choice')];
  const read = (player) => choices(player).map((choice) => [choice.textContent, choice.getAttribute('aria-checked')]);
  const modes = (player) => [...player.node.querySelectorAll('track')].map((track) => track.dataset.mode);
  const message = (player) => player.node.querySelector('.hd-watch__message').textContent;
  const key = (name) => document.dispatchEvent(new KeyboardEvent('keydown', { key: name, bubbles: true }));

  beforeEach(() => {
    api.mediaHereSubtitles = vi.fn(() => Promise.resolve({ ...DIRECT, restart: false }));
  });

  it('has no button for a film without subtitles', () => {
    const player = openPlayer(PLEX, { api });
    playing(player);
    expect(cc(player).hidden).toBe(true);
    expect(player.node.querySelectorAll('track')).toHaveLength(0);
    key('c');
    expect(sheet(player).hidden).toBe(true);
  });

  it('lists the film’s tracks and Off in a picker, off until one is chosen', async () => {
    const player = openPlayer({ ...PLEX, subtitles: SUBS }, { api });
    playing(player);
    const tracks = [...player.node.querySelectorAll('track')];
    expect(tracks.map((track) => [track.getAttribute('src'), track.getAttribute('kind'), track.getAttribute('label'), track.getAttribute('srclang')]))
      .toEqual([[SUBS[0].src, 'subtitles', 'English', 'en'], [SUBS[1].src, 'subtitles', 'Track 2', null]]);
    expect(cc(player).hidden).toBe(false);
    expect(cc(player).getAttribute('aria-label')).toBe('Subtitles');
    expect(cc(player).dataset.on).toBe('false');
    expect(modes(player)).toEqual(['disabled', 'disabled']);
    expect(sheet(player).hidden).toBe(true);

    cc(player).click();
    expect(sheet(player).hidden).toBe(false);
    expect(cc(player).getAttribute('aria-expanded')).toBe('true');
    // A track without a name is numbered; a forced one says so.
    expect(read(player)).toEqual([['Off', 'true'], ['English', 'false'], ['Track 2 (forced)', 'false'], ['Deutsch', 'false']]);
    expect(document.activeElement).toBe(choices(player)[0]);

    choices(player)[1].click();
    expect(sheet(player).hidden).toBe(true);
    expect(modes(player)).toEqual(['showing', 'disabled']);
    expect(cc(player).dataset.on).toBe('true');
    // The choice is saved for the title, and the picture is left alone.
    expect(api.mediaHereSubtitles).toHaveBeenCalledWith('tick', '11');
    await settle();
    expect(videoOf(player).getAttribute('src')).toBe(PLEX.src);

    cc(player).click();
    expect(read(player)[1]).toEqual(['English', 'true']);
    choices(player)[0].click();
    expect(modes(player)).toEqual(['disabled', 'disabled']);
    expect(api.mediaHereSubtitles).toHaveBeenLastCalledWith('tick', null);
  });

  it('is worked by keys: C opens it, the arrows move, Enter chooses, Escape puts it away', () => {
    const player = openPlayer({ ...PLEX, subtitles: SUBS }, { api });
    playing(player);
    media(videoOf(player), { currentTime: 100, duration: 5400 });
    key('c');
    expect(sheet(player).hidden).toBe(false);
    // The arrows are the picker's while it is open: no seek, no volume.
    key('ArrowDown');
    expect(document.activeElement).toBe(choices(player)[1]);
    key('ArrowUp');
    key('ArrowUp');
    expect(document.activeElement).toBe(choices(player)[3]);
    key('ArrowRight');
    expect(videoOf(player).currentTime).toBe(100);
    // Escape closes the picker, not the film.
    key('Escape');
    expect(sheet(player).hidden).toBe(true);
    expect(player.node.isConnected).toBe(true);
    expect(document.activeElement).toBe(cc(player));

    key('c');
    key('ArrowDown');
    document.activeElement.click(); // what Enter does on a button
    expect(modes(player)).toEqual(['showing', 'disabled']);
    expect(sheet(player).hidden).toBe(true);
  });

  it('keeps the controls up while the picker is open, and a touch beside it closes it', () => {
    const player = openPlayer({ ...PLEX, subtitles: SUBS }, { api });
    playing(player);
    cc(player).click();
    vi.advanceTimersByTime(20_000);
    expect(player.node.classList.contains('is-quiet')).toBe(false);
    player.node.querySelector('.hd-watch__stage').click();
    expect(sheet(player).hidden).toBe(true);
    expect(HTMLMediaElement.prototype.pause).not.toHaveBeenCalled();
    // Shrunk to its corner there is no picker.
    cc(player).click();
    player.setMode('mini');
    expect(sheet(player).hidden).toBe(true);
  });

  it('starts with the one Plex has selected', () => {
    const player = openPlayer({ ...PLEX, subtitles: [SUBS[0], { ...SUBS[1], on: true }] }, { api });
    playing(player);
    expect(cc(player).dataset.on).toBe('true');
    expect(modes(player)).toEqual(['disabled', 'showing']);
    expect(api.mediaHereSubtitles).not.toHaveBeenCalled();
  });

  it('says "Preparing subtitles" only when a track takes a while, and when it cannot be shown', () => {
    const player = openPlayer({ ...PLEX, subtitles: SUBS }, { api });
    playing(player);
    cc(player).click();
    choices(player)[1].click();
    expect(message(player)).toBe('');
    vi.advanceTimersByTime(PREPARING_AFTER_MS + 50);
    expect(message(player)).toBe('Preparing subtitles…');
    const track = player.node.querySelector('track');
    track.dispatchEvent(new Event('load'));
    expect(message(player)).toBe('');

    // The server could not read the other one out of the film.
    cc(player).click();
    choices(player)[2].click();
    player.node.querySelectorAll('track')[1].dispatchEvent(new Event('error'));
    expect(message(player)).toBe('These subtitles could not be shown.');
    expect(modes(player)).toEqual(['disabled', 'disabled']);
    expect(cc(player).dataset.on).toBe('false');
    vi.advanceTimersByTime(NOTICE_MS + 50);
    expect(message(player)).toBe('');
  });

  it('plays the converted stream from where it was for a picture track, and the file again after', async () => {
    api.mediaHereSubtitles = vi.fn((_ticket, id) => Promise.resolve(id === '13' ? BURNED : DIRECT));
    const player = openPlayer({ ...PLEX, subtitles: SUBS }, { api });
    playing(player);
    const video = videoOf(player);
    media(video, { currentTime: 754, duration: 5400 });
    cc(player).click();
    choices(player)[3].click();
    await settle();
    expect(api.mediaHereSubtitles).toHaveBeenCalledWith('tick', '13');
    expect(video.getAttribute('src')).toBe(BURNED.src);
    say(video, 'loadedmetadata');
    expect(video.currentTime).toBe(754);
    // It says so until the new picture is there.
    vi.advanceTimersByTime(PREPARING_AFTER_MS + 50);
    expect(message(player)).toBe('Preparing subtitles…');
    say(video, 'playing');
    expect(message(player)).toBe('');
    cc(player).click();
    expect(read(player)[3]).toEqual(['Deutsch', 'true']);

    // A text track instead: the film as it was, with that track over it.
    media(video, { currentTime: 800 });
    choices(player)[1].click();
    await settle();
    expect(video.getAttribute('src')).toBe(PLEX.src);
    say(video, 'loadedmetadata');
    expect(video.currentTime).toBe(800);
    expect(modes(player)).toEqual(['showing', 'disabled']);
  });

  it('keeps what was showing when a picture track cannot be had', async () => {
    api.mediaHereSubtitles = vi.fn((_ticket, id) => (id === '13' ? Promise.reject(new Error('502')) : Promise.resolve({ ...DIRECT, restart: false })));
    const player = openPlayer({ ...PLEX, subtitles: SUBS }, { api });
    playing(player);
    cc(player).click();
    choices(player)[1].click();
    await settle();
    cc(player).click();
    choices(player)[3].click();
    await settle();
    expect(videoOf(player).getAttribute('src')).toBe(PLEX.src);
    expect(modes(player)).toEqual(['showing', 'disabled']);
    expect(message(player)).toBe('These subtitles could not be shown.');
  });

  it('starts in the converted stream when Plex has a picture track selected', async () => {
    api.mediaHereSubtitles = vi.fn(() => Promise.resolve(BURNED));
    const player = openPlayer({ ...PLEX, subtitles: [SUBS[0], { ...SUBS[2], on: true }] }, { api });
    await settle();
    expect(api.mediaHereSubtitles).toHaveBeenCalledWith('tick', '13');
    expect(videoOf(player).getAttribute('src')).toBe(BURNED.src);
    playing(player);
    expect(cc(player).dataset.on).toBe('true');
  });

  it('does not offer picture tracks where the browser plays no converted stream', () => {
    hlsNative = false;
    const player = openPlayer({ ...PLEX, subtitles: [SUBS[0], { ...SUBS[2], on: true }] }, { api });
    playing(player);
    cc(player).click();
    expect(read(player)).toEqual([['Off', 'true'], ['English', 'false']]);
    expect(videoOf(player).getAttribute('src')).toBe(PLEX.src);
    expect(api.mediaHereSubtitles).not.toHaveBeenCalled();
    // It says which picture tracks the film has, and where they can be seen.
    const note = player.node.querySelector('.hd-watch__part:last-child .hd-watch__only');
    expect(note.hidden).toBe(false);
    expect(note.textContent).toBe('This screen cannot show picture subtitles (Deutsch). To see them, play it on a TV.');
  });

  it('says so where a film has only picture subtitles and the browser plays no converted stream', () => {
    hlsNative = false;
    const player = openPlayer({ ...PLEX, subtitles: [SUBS[2], { ...SUBS[2], id: '14', label: '' }] }, { api });
    playing(player);
    expect(cc(player).hidden).toBe(false);
    expect(cc(player).getAttribute('aria-label')).toBe('Subtitles');
    cc(player).click();
    expect(read(player)).toEqual([]);
    expect(player.node.querySelector('.hd-watch__part:last-child .hd-watch__only').textContent)
      .toBe('This screen cannot show picture subtitles (Deutsch, Track 2). To see them, play it on a TV.');
  });

  it('has no picture line where the browser plays the converted stream', () => {
    const player = openPlayer({ ...PLEX, subtitles: SUBS }, { api });
    playing(player);
    cc(player).click();
    expect(player.node.querySelector('.hd-watch__part:last-child .hd-watch__only').hidden).toBe(true);
  });
});

describe('subtitles still being read out of a large film (#242)', () => {
  const BASE = '/api/media/here/tick/subtitles/12.vtt';
  const SLOW = [
    { id: '11', kind: 'text', src: '/api/media/here/tick/subtitles/11.vtt', label: 'English', lang: 'en', on: false },
    { id: '12', kind: 'text', src: BASE, label: 'French', lang: 'fr', on: false, slow: true },
  ];
  const cc = (player) => player.node.querySelector('.hd-watch__btn--cc');
  const choices = (player) => [...player.node.querySelectorAll('.hd-watch__choice')];
  const message = (player) => player.node.querySelector('.hd-watch__message').textContent;
  const slowTrack = (player) => player.node.querySelectorAll('track')[1];
  const pick = (player, at) => { cc(player).click(); choices(player)[at].click(); };
  let state;

  beforeEach(() => {
    state = { ready: false, reading: true };
    api.mediaHereSubtitles = vi.fn(() => Promise.resolve({ src: PLEX.src, hls: false, fallback: PLEX.fallback, restart: false }));
    api.mediaHereSubtitleState = vi.fn(() => Promise.resolve(state));
  });

  it('shows the part around where the film is at once, then the whole track when it is read', async () => {
    const player = openPlayer({ ...PLEX, subtitles: SLOW }, { api });
    playing(player);
    const video = videoOf(player);
    media(video, { currentTime: 1200.7, duration: 5400 });
    // Not asked for until it is chosen.
    expect(slowTrack(player).getAttribute('src')).toBe(BASE);
    pick(player, 2);
    expect(slowTrack(player).getAttribute('src')).toBe(`${BASE}?at=1200`);
    expect(slowTrack(player).dataset.mode).toBe('showing');
    // A part is a second or two: said only if it takes longer.
    expect(message(player)).toBe('');
    vi.advanceTimersByTime(PREPARING_AFTER_MS + 50);
    expect(message(player)).toBe('Preparing subtitles…');
    slowTrack(player).dispatchEvent(new Event('load'));
    expect(message(player)).toBe('');
    // The film plays on all the while.
    expect(video.getAttribute('src')).toBe(PLEX.src);
    expect(HTMLMediaElement.prototype.pause).not.toHaveBeenCalled();

    // Asked now and then whether the whole track is there.
    await vi.advanceTimersByTimeAsync(SUBTITLE_ASK_MS + 50);
    expect(api.mediaHereSubtitleState).toHaveBeenCalledWith('tick', '12');
    expect(slowTrack(player).getAttribute('src')).toBe(`${BASE}?at=1200`);
    state = { ready: true, reading: false };
    await vi.advanceTimersByTimeAsync(SUBTITLE_ASK_MS);
    expect(slowTrack(player).getAttribute('src')).toBe(BASE);
    // It is like any other track from here: nothing more is asked, wherever the film goes.
    const asked = api.mediaHereSubtitleState.mock.calls.length;
    media(video, { currentTime: 4000 });
    say(video, 'seeked');
    await vi.advanceTimersByTimeAsync(SUBTITLE_ASK_MS * 3);
    expect(api.mediaHereSubtitleState.mock.calls.length).toBe(asked);
    expect(slowTrack(player).getAttribute('src')).toBe(BASE);
  });

  it('asks for another part when the film is sought out of this one, or nears its end', () => {
    const player = openPlayer({ ...PLEX, subtitles: SLOW }, { api });
    playing(player);
    const video = videoOf(player);
    media(video, { currentTime: 600, duration: 5400, seeking: false });
    pick(player, 2);
    slowTrack(player).dispatchEvent(new Event('load'));
    // Inside the part: nothing is asked again.
    media(video, { currentTime: 600 + 60 });
    say(video, 'timeupdate');
    expect(slowTrack(player).getAttribute('src')).toBe(`${BASE}?at=600`);
    // Sought far ahead, and back before it.
    media(video, { currentTime: 3000 });
    say(video, 'seeked');
    expect(slowTrack(player).getAttribute('src')).toBe(`${BASE}?at=3000`);
    slowTrack(player).dispatchEvent(new Event('load'));
    media(video, { currentTime: 100 });
    say(video, 'seeked');
    expect(slowTrack(player).getAttribute('src')).toBe(`${BASE}?at=100`);
    // While that part is on its way, playing on does not ask again and again.
    media(video, { currentTime: 100 + SUBTITLE_PART_S });
    say(video, 'timeupdate');
    expect(slowTrack(player).getAttribute('src')).toBe(`${BASE}?at=100`);
    slowTrack(player).dispatchEvent(new Event('load'));
    // Played to near the part's end: the next one.
    const near = 100 - SUBTITLE_LEAD_S + SUBTITLE_PART_S - 10;
    media(video, { currentTime: near });
    say(video, 'timeupdate');
    expect(slowTrack(player).getAttribute('src')).toBe(`${BASE}?at=${near}`);
  });

  it('goes on with parts when the whole read failed, and stops asking when turned off', async () => {
    state = { ready: false, reading: false };
    const player = openPlayer({ ...PLEX, subtitles: SLOW }, { api });
    playing(player);
    media(videoOf(player), { currentTime: 50, duration: 5400, seeking: false });
    pick(player, 2);
    await vi.advanceTimersByTimeAsync(SUBTITLE_ASK_MS * 4);
    expect(api.mediaHereSubtitleState).toHaveBeenCalledTimes(1);
    media(videoOf(player), { currentTime: 2000 });
    say(videoOf(player), 'seeked');
    expect(slowTrack(player).getAttribute('src')).toBe(`${BASE}?at=2000`);

    // Chosen again, it asks again; Off, and nothing is asked.
    state = { ready: false, reading: true };
    pick(player, 2);
    await vi.advanceTimersByTimeAsync(SUBTITLE_ASK_MS + 50);
    expect(api.mediaHereSubtitleState).toHaveBeenCalledTimes(2);
    pick(player, 0);
    await vi.advanceTimersByTimeAsync(SUBTITLE_ASK_MS * 4);
    expect(api.mediaHereSubtitleState).toHaveBeenCalledTimes(2);
    expect(slowTrack(player).dataset.mode).toBe('disabled');
  });

  it('a slow track Plex has selected starts from where the film resumes', () => {
    const subtitles = [SLOW[0], { ...SLOW[1], on: true }];
    const player = openPlayer({ ...PLEX, resume_ms: 754_000, subtitles }, { api });
    expect(slowTrack(player).getAttribute('src')).toBe(`${BASE}?at=754`);
    expect(slowTrack(player).dataset.mode).toBe('showing');
  });

  it('a track read before is asked for whole, as it always was', () => {
    const player = openPlayer({ ...PLEX, subtitles: [SLOW[0], { ...SLOW[1], slow: false }] }, { api });
    playing(player);
    media(videoOf(player), { currentTime: 1200, duration: 5400 });
    pick(player, 2);
    expect(slowTrack(player).getAttribute('src')).toBe(BASE);
    expect(api.mediaHereSubtitleState).not.toHaveBeenCalled();
  });
});

describe('subtitles placed at the top', () => {
  /** A stand-in for the <video>: one track on show, with the cues given. */
  function fakeVideo(cues) {
    const video = document.createElement('video');
    const track = { mode: 'showing', activeCues: cues };
    Object.defineProperty(video, 'textTracks', { value: [track, { mode: 'disabled', activeCues: [{ line: 0, snapToLines: true }] }] });
    return { video, track };
  }

  it('moves a top cue down while the controls are up and puts it back after', () => {
    const top = { line: 0, snapToLines: true };
    const high = { line: 10, snapToLines: false };
    const usual = { line: 'auto', snapToLines: true };
    const low = { line: 85, snapToLines: false };
    const fromFoot = { line: -2, snapToLines: true };
    const { video } = fakeVideo([top, high, usual, low, fromFoot]);
    const keeper = topCueKeeper(video);
    keeper.set(20);
    expect(top).toEqual({ line: 20, snapToLines: false });
    expect(high).toEqual({ line: 30, snapToLines: false });
    // The ones at the foot are the stylesheet's to lift: left as they are.
    expect(usual).toEqual({ line: 'auto', snapToLines: true });
    expect(low.line).toBe(85);
    expect(fromFoot.line).toBe(-2);
    // Said again: not moved twice.
    keeper.set(20);
    expect(top.line).toBe(20);
    keeper.set(0);
    expect(top).toEqual({ line: 0, snapToLines: true });
    expect(high).toEqual({ line: 10, snapToLines: false });
  });

  it('places a cue that comes on while the controls are up', () => {
    const { video, track } = fakeVideo([]);
    document.body.append(video);
    const node = document.createElement('track');
    video.append(node);
    const keeper = topCueKeeper(video);
    keeper.set(15);
    const late = { line: 1, snapToLines: true };
    track.activeCues = [late];
    // The track's own event, which does not bubble.
    node.dispatchEvent(new Event('cuechange'));
    expect(late.snapToLines).toBe(false);
    expect(late.line).toBeCloseTo(20.5);
    keeper.set(0);
    expect(late).toEqual({ line: 1, snapToLines: true });
    // With the controls away nothing is touched.
    node.dispatchEvent(new Event('cuechange'));
    expect(late).toEqual({ line: 1, snapToLines: true });
  });
});

describe('audio tracks', () => {
  const AUDIO = [
    { id: '21', label: 'English', lang: 'en', format: 'AAC', channels: 2, default: true, on: true, direct: true },
    { id: '22', label: 'Japanese', lang: 'ja', format: 'Dolby Digital', channels: 6, default: false, on: false, direct: false },
    { id: '23', label: '', lang: '', format: 'Opus', channels: 1, default: false, on: false, direct: false },
  ];
  const SUBS = [{ id: '11', kind: 'text', src: '/api/media/here/tick/subtitles/11.vtt', label: 'English', lang: 'en', on: false }];
  const CONVERTED = { src: '/api/media/here/tick/hls/start.m3u8', hls: true, fallback: null, restart: true };
  const DIRECT = { src: PLEX.src, hls: false, fallback: PLEX.fallback, restart: true };
  const cc = (player) => player.node.querySelector('.hd-watch__btn--cc');
  const sheet = (player) => player.node.querySelector('.hd-watch__sheet');
  const parts = (player) => [...player.node.querySelectorAll('.hd-watch__part')].filter((part) => !part.hidden)
    .map((part) => [part.querySelector('.hd-watch__sheet-title').textContent,
      [...part.querySelectorAll('.hd-watch__choice')].map((choice) => [
        choice.querySelector('.hd-watch__choice-label').textContent,
        choice.querySelector('.hd-watch__choice-detail')?.textContent ?? null,
        choice.getAttribute('aria-checked'),
      ])]);
  const choice = (player, label) => [...player.node.querySelectorAll('.hd-watch__choice')]
    .find((each) => each.querySelector('.hd-watch__choice-label').textContent === label);
  const message = (player) => player.node.querySelector('.hd-watch__message').textContent;
  const key = (name) => document.dispatchEvent(new KeyboardEvent('keydown', { key: name, bubbles: true }));

  beforeEach(() => {
    api.mediaHereAudio = vi.fn((_ticket, id) => Promise.resolve(id === '21' ? DIRECT : CONVERTED));
    api.mediaHereSubtitles = vi.fn(() => Promise.resolve({ ...DIRECT, restart: false }));
  });

  it('one track is no choice: no button, no list', () => {
    const player = openPlayer({ ...PLEX, audio: [AUDIO[0]] }, { api });
    playing(player);
    expect(cc(player).hidden).toBe(true);
    key('a');
    expect(sheet(player).hidden).toBe(true);
    // With subtitles the picker is theirs alone, as it was.
    const other = openPlayer({ ...PLEX, audio: [AUDIO[0]], subtitles: SUBS }, { api });
    playing(other);
    expect(cc(other).getAttribute('aria-label')).toBe('Subtitles');
    cc(other).click();
    expect(parts(other).map(([title]) => title)).toEqual(['Subtitles']);
  });

  it('lists the film’s tracks above the subtitles, with what tells them apart', () => {
    const player = openPlayer({ ...PLEX, audio: AUDIO, subtitles: SUBS }, { api });
    playing(player);
    expect(cc(player).hidden).toBe(false);
    expect(cc(player).getAttribute('aria-label')).toBe('Audio and subtitles');
    expect(cc(player).querySelector('svg').hasAttribute('hidden')).toBe(false);
    cc(player).click();
    expect(parts(player)).toEqual([
      ['Audio', [
        ['English', 'Stereo · AAC · Default', 'true'],
        ['Japanese', '5.1 · Dolby Digital', 'false'],
        // A track without a name is numbered.
        ['Track 3', 'Mono · Opus', 'false'],
      ]],
      ['Subtitles', [['Off', null, 'true'], ['English', null, 'false']]],
    ]);
    // The CC button opens it at the subtitles; each part is a group of its own.
    expect(document.activeElement).toBe(choice(player, 'Off'));
    expect([...sheet(player).querySelectorAll('[role="radiogroup"]')].map((group) => group.getAttribute('aria-label'))).toEqual(['Audio', 'Subtitles']);
    // The button is lit for subtitles showing, not for a choice of audio.
    expect(cc(player).dataset.on).toBe('false');
  });

  it('a film with audio tracks and no subtitles has the button too, named for what it opens', () => {
    const player = openPlayer({ ...PLEX, audio: AUDIO }, { api });
    playing(player);
    expect(cc(player).hidden).toBe(false);
    expect(cc(player).getAttribute('aria-label')).toBe('Audio');
    expect(cc(player).querySelector('span').hidden).toBe(true);
    cc(player).click();
    expect(parts(player).map(([title]) => title)).toEqual(['Audio']);
    expect(document.activeElement).toBe(choice(player, 'English'));
  });

  it('is worked by keys: A opens it at the audio, the arrows run through both parts', () => {
    const player = openPlayer({ ...PLEX, audio: AUDIO, subtitles: SUBS }, { api });
    playing(player);
    key('a');
    expect(sheet(player).hidden).toBe(false);
    expect(document.activeElement).toBe(choice(player, 'English'));
    key('ArrowUp');
    expect(document.activeElement.textContent).toBe('English'); // the subtitle track, at the list's end
    key('ArrowDown');
    key('ArrowDown');
    expect(document.activeElement).toBe(choice(player, 'Japanese'));
    key('ArrowDown');
    key('ArrowDown');
    expect(document.activeElement).toBe(choice(player, 'Off'));
    key('a');
    expect(sheet(player).hidden).toBe(true);
    expect(player.node.isConnected).toBe(true);
  });

  it('plays another track from the converted stream, from where the film was, and the file’s own from the file', async () => {
    const player = openPlayer({ ...PLEX, audio: AUDIO }, { api });
    playing(player);
    const video = videoOf(player);
    media(video, { currentTime: 754, duration: 5400 });
    cc(player).click();
    choice(player, 'Japanese').click();
    expect(sheet(player).hidden).toBe(true);
    await settle();
    expect(api.mediaHereAudio).toHaveBeenCalledWith('tick', '22');
    expect(video.getAttribute('src')).toBe(CONVERTED.src);
    say(video, 'loadedmetadata');
    expect(video.currentTime).toBe(754);
    // It says so once the new sound has taken a moment, until it plays.
    expect(message(player)).toBe('');
    vi.advanceTimersByTime(SWITCHING_AFTER_MS + 50);
    expect(message(player)).toBe('Switching audio…');
    say(video, 'playing');
    expect(message(player)).toBe('');
    cc(player).click();
    expect(parts(player)[0][1].map(([label, , on]) => [label, on])).toEqual([['English', 'false'], ['Japanese', 'true'], ['Track 3', 'false']]);

    // The one playing is not asked for again.
    choice(player, 'Japanese').click();
    expect(api.mediaHereAudio).toHaveBeenCalledTimes(1);

    // The file's own track: the file as it is, from where the film was.
    media(video, { currentTime: 800 });
    cc(player).click();
    choice(player, 'English').click();
    await settle();
    expect(api.mediaHereAudio).toHaveBeenLastCalledWith('tick', '21');
    expect(video.getAttribute('src')).toBe(PLEX.src);
    say(video, 'loadedmetadata');
    expect(video.currentTime).toBe(800);
  });

  it('a paused film stays paused with its new sound', async () => {
    const player = openPlayer({ ...PLEX, audio: AUDIO }, { api });
    playing(player);
    const video = videoOf(player);
    media(video, { paused: true, readyState: 4, currentTime: 60 });
    say(video, 'pause');
    HTMLMediaElement.prototype.play.mockClear();
    cc(player).click();
    choice(player, 'Japanese').click();
    await settle();
    expect(video.getAttribute('src')).toBe(CONVERTED.src);
    expect(HTMLMediaElement.prototype.play).not.toHaveBeenCalled();
  });

  it('keeps the sound it had when the track cannot be had, and says so', async () => {
    api.mediaHereAudio = vi.fn(() => Promise.reject(new Error('502')));
    const player = openPlayer({ ...PLEX, audio: AUDIO }, { api });
    playing(player);
    cc(player).click();
    choice(player, 'Japanese').click();
    await settle();
    expect(videoOf(player).getAttribute('src')).toBe(PLEX.src);
    expect(message(player)).toBe('The audio could not be switched.');
    cc(player).click();
    expect(parts(player)[0][1][0]).toEqual(['English', 'Stereo · AAC · Default', 'true']);
    vi.advanceTimersByTime(NOTICE_MS + 50);
    expect(message(player)).toBe('');
  });

  it('starts in the converted stream when Plex has another track selected', async () => {
    const audio = [{ ...AUDIO[0], on: false }, { ...AUDIO[1], on: true }];
    const player = openPlayer({ ...PLEX, audio }, { api });
    await settle();
    expect(api.mediaHereAudio).toHaveBeenCalledWith('tick', '22');
    expect(videoOf(player).getAttribute('src')).toBe(CONVERTED.src);
    playing(player);
    cc(player).click();
    expect(parts(player)[0][1].map(([label, , on]) => [label, on])).toEqual([['English', 'false'], ['Japanese', 'true']]);
  });

  it('where the browser plays no converted stream and lists no tracks, the picker says which one plays', async () => {
    hlsNative = false;
    const audio = [{ ...AUDIO[0], on: false }, { ...AUDIO[1], on: true }];
    const player = openPlayer({ ...PLEX, audio }, { api });
    await settle();
    say(videoOf(player), 'loadedmetadata');
    playing(player);
    expect(videoOf(player).getAttribute('src')).toBe(PLEX.src);
    expect(api.mediaHereAudio).not.toHaveBeenCalled();
    // The button is there, named for the audio, and opens one honest line: no rows to tap.
    expect(cc(player).hidden).toBe(false);
    expect(cc(player).getAttribute('aria-label')).toBe('Audio');
    key('a');
    expect(sheet(player).hidden).toBe(false);
    expect(parts(player)).toEqual([['Audio', []]]);
    const line = player.node.querySelector('.hd-watch__only');
    expect(line.hidden).toBe(false);
    expect(line.textContent).toBe('This screen plays only one of this film\'s audio tracks: English. To hear another, play it on a TV.');
    key('a');
    expect(sheet(player).hidden).toBe(true);
  });

  it('a film with one audio track says nothing of it there either', async () => {
    hlsNative = false;
    const player = openPlayer({ ...PLEX, audio: [AUDIO[0]] }, { api });
    await settle();
    say(videoOf(player), 'loadedmetadata');
    playing(player);
    expect(cc(player).hidden).toBe(true);
  });

  it('where the browser lists the file’s tracks itself, it switches them itself and Plex is not asked', async () => {
    hlsNative = false;
    // Three tracks, two a browser decodes (the second is Dolby Digital: not listed by it).
    const audio = [
      { ...AUDIO[0], plays: true },
      { ...AUDIO[1], plays: false },
      { ...AUDIO[2], label: 'Commentary', plays: true },
    ];
    const player = openPlayer({ ...PLEX, audio }, { api });
    await settle();
    const own = [{ enabled: true }, { enabled: false }];
    media(videoOf(player), { audioTracks: own });
    say(videoOf(player), 'loadedmetadata');
    playing(player);
    expect(cc(player).hidden).toBe(false);
    key('a');
    expect(parts(player)).toEqual([['Audio', [
      ['English', 'Stereo · AAC · Default', 'true'],
      ['Commentary', 'Mono · Opus', 'false'],
    ]]]);
    expect(player.node.querySelector('.hd-watch__only').hidden).toBe(true);
    choice(player, 'Commentary').click();
    await settle();
    expect(own.map((each) => each.enabled)).toEqual([false, true]);
    // The film is not started again, and nothing is asked of the server.
    expect(videoOf(player).getAttribute('src')).toBe(PLEX.src);
    expect(api.mediaHereAudio).not.toHaveBeenCalled();
    cc(player).click();
    expect(parts(player)[0][1].map(([label, , on]) => [label, on])).toEqual([['English', 'false'], ['Commentary', 'true']]);
  });

  it('a browser’s list that does not line up with the film’s tracks is not guessed at', async () => {
    hlsNative = false;
    const audio = [{ ...AUDIO[0], plays: true }, { ...AUDIO[1], plays: false }];
    const player = openPlayer({ ...PLEX, audio }, { api });
    await settle();
    media(videoOf(player), { audioTracks: [{ enabled: true }, { enabled: false }] });
    say(videoOf(player), 'loadedmetadata');
    playing(player);
    key('a');
    expect(parts(player)).toEqual([['Audio', []]]);
    expect(player.node.querySelector('.hd-watch__only').hidden).toBe(false);
  });

  it('a browser that plays converted streams and lists tracks: its own switch where it decodes one, Plex for the rest', async () => {
    const audio = AUDIO.map((track) => ({ ...track, plays: track.id !== '22' }));
    const player = openPlayer({ ...PLEX, audio }, { api });
    await settle();
    const own = [{ enabled: true }, { enabled: false }];
    media(videoOf(player), { audioTracks: own });
    say(videoOf(player), 'loadedmetadata');
    playing(player);
    cc(player).click();
    expect(parts(player)[0][1].map(([label]) => label)).toEqual(['English', 'Japanese', 'Track 3']);
    expect(player.node.querySelector('.hd-watch__only').hidden).toBe(true);
    // Track 3 is one the browser decodes: switched in place, Plex not asked.
    choice(player, 'Track 3').click();
    await settle();
    expect(own.map((each) => each.enabled)).toEqual([false, true]);
    expect(api.mediaHereAudio).not.toHaveBeenCalled();
    expect(videoOf(player).getAttribute('src')).toBe(PLEX.src);
    // Japanese (Dolby Digital) is not: Plex's conversion has it.
    cc(player).click();
    choice(player, 'Japanese').click();
    await settle();
    expect(api.mediaHereAudio).toHaveBeenCalledWith('tick', '22');
    expect(videoOf(player).getAttribute('src')).toBe(CONVERTED.src);
  });

  it('a track Plex has selected that the browser decodes is switched to by the browser, not converted', async () => {
    const audio = [
      { ...AUDIO[0], on: false, plays: true },
      { ...AUDIO[2], label: 'Commentary', on: true, plays: true },
    ];
    const own = [{ enabled: true }, { enabled: false }];
    Object.defineProperty(HTMLMediaElement.prototype, 'audioTracks', { configurable: true, get: () => own });
    try {
      const player = openPlayer({ ...PLEX, audio }, { api });
      await settle();
      expect(api.mediaHereAudio).not.toHaveBeenCalled();
      expect(videoOf(player).getAttribute('src')).toBe(PLEX.src);
      say(videoOf(player), 'loadedmetadata');
      expect(own.map((each) => each.enabled)).toEqual([false, true]);
      playing(player);
      cc(player).click();
      expect(parts(player)[0][1].map(([label, , on]) => [label, on])).toEqual([['English', 'false'], ['Commentary', 'true']]);
    } finally {
      delete HTMLMediaElement.prototype.audioTracks;
    }
  });

  it('a selected track the browser was to switch to goes to Plex when its list does not line up', async () => {
    const audio = [
      { ...AUDIO[0], on: false, plays: true },
      { ...AUDIO[2], label: 'Commentary', on: true, plays: true },
    ];
    Object.defineProperty(HTMLMediaElement.prototype, 'audioTracks', { configurable: true, get: () => [{ enabled: true }] });
    try {
      const player = openPlayer({ ...PLEX, audio }, { api });
      await settle();
      expect(api.mediaHereAudio).not.toHaveBeenCalled();
      say(videoOf(player), 'loadedmetadata');
      await settle();
      expect(api.mediaHereAudio).toHaveBeenCalledWith('tick', '23');
      expect(videoOf(player).getAttribute('src')).toBe(CONVERTED.src);
    } finally {
      delete HTMLMediaElement.prototype.audioTracks;
    }
  });

  it('a film Plex converts whole starts with Plex’s track, and another restarts its stream', async () => {
    const audio = AUDIO.map((track) => ({ ...track, direct: false, on: track.id === '22' }));
    const player = openPlayer({ ...PLEX, ...CONVERTED, audio }, { api });
    await settle();
    expect(api.mediaHereAudio).not.toHaveBeenCalled();
    playing(player);
    cc(player).click();
    expect(parts(player)[0][1].map(([, , on]) => on)).toEqual(['false', 'true', 'false']);
    choice(player, 'English').click();
    await settle();
    expect(api.mediaHereAudio).toHaveBeenCalledWith('tick', '21');
  });
});

describe('the screen’s own speaker', () => {
  const slider = (player) => player.node.querySelector('.hd-watch__volume');

  it('is the player’s volume: read, set once the drag stands, and reported', async () => {
    const set = vi.fn(() => Promise.resolve());
    const player = openPlayer(PLEX, { api, volume: 35, speaker: { level: 60, set } });
    playing(player);
    // The player adds no level of its own on top of the speaker's.
    expect(videoOf(player).volume).toBe(1);
    expect(slider(player).value).toBe('60');

    player.command('volume', 30);
    player.command('volume', 25);
    expect(slider(player).value).toBe('25');
    expect(videoOf(player).volume).toBe(1);
    expect(set).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(SPEAKER_SEND_MS);
    await settle();
    expect(set).toHaveBeenCalledTimes(1);
    expect(set).toHaveBeenLastCalledWith(25);
    expect(api.mediaHereState).toHaveBeenLastCalledWith(expect.objectContaining({ volume: 25 }));
  });

  it('follows a level set in the board’s Volume sheet', () => {
    const player = openPlayer(PLEX, { api, speaker: { level: 60, set: vi.fn() } });
    playing(player);
    window.dispatchEvent(new CustomEvent(WALL_SOUND_EVENT, { detail: { speaker: { volume: 45 }, microphone: null, voice: null } }));
    expect(slider(player).value).toBe('45');
    expect(videoOf(player).volume).toBe(1);
  });

  it('follows a level set in the admin mid-film, and says the new volume at once', () => {
    const player = openPlayer(PLEX, { api, speaker: { level: 60, set: vi.fn() } });
    playing(player);
    api.mediaHereState.mockClear();
    player.command('speaker', 30);
    expect(slider(player).value).toBe('30');
    expect(videoOf(player).volume).toBe(1);
    expect(api.mediaHereState).toHaveBeenLastCalledWith(expect.objectContaining({ volume: 30 }));
    // A level nobody knows is not a level of zero.
    player.command('speaker', null);
    window.dispatchEvent(new CustomEvent(WALL_SOUND_EVENT, { detail: { speaker: { volume: null } } }));
    expect(slider(player).value).toBe('30');
  });

  it('a level from elsewhere does not pull the slider out of a drag of its own', async () => {
    const set = vi.fn(() => Promise.resolve());
    const player = openPlayer(PLEX, { api, speaker: { level: 60, set } });
    playing(player);
    player.command('volume', 20);
    player.command('speaker', 80);
    expect(slider(player).value).toBe('20');
    await vi.advanceTimersByTimeAsync(SPEAKER_SEND_MS);
    expect(set).toHaveBeenCalledWith(20);
  });

  it('a mute from elsewhere shows on the mute button', () => {
    const player = openPlayer(PLEX, { api, speaker: { level: 60, set: vi.fn() } });
    playing(player);
    player.command('mute', true);
    expect(videoOf(player).muted).toBe(true);
    expect(player.node.querySelector('[aria-label="Unmute"]')).not.toBeNull();
    expect(api.mediaHereState).toHaveBeenLastCalledWith(expect.objectContaining({ muted: true }));
    player.command('mute', false);
    expect(player.node.querySelector('[aria-label="Mute"]')).not.toBeNull();
  });

  it('goes back to the speaker’s level when a new one could not be saved', async () => {
    const set = vi.fn(() => Promise.reject(new Error('offline')));
    const player = openPlayer(PLEX, { api, speaker: { level: 60, set } });
    playing(player);
    player.command('volume', 20);
    await vi.advanceTimersByTimeAsync(SPEAKER_SEND_MS);
    await settle();
    expect(set).toHaveBeenCalledWith(20);
    expect(slider(player).value).toBe('60');
  });

  it('without one the player keeps a volume of its own, and the sheet does not move it', () => {
    const player = openPlayer(PLEX, { api, volume: 35 });
    playing(player);
    window.dispatchEvent(new CustomEvent(WALL_SOUND_EVENT, { detail: { speaker: { volume: 90 } } }));
    expect(videoOf(player).volume).toBeCloseTo(0.35);
    expect(slider(player).value).toBe('35');
  });

  it('an alert still ducks the film under the speaker’s level', () => {
    resetAlerts();
    const player = openPlayer(PLEX, { api, speaker: { level: 60, set: vi.fn() } });
    playing(player);
    setAlerts([]);
    setAlerts([{ id: 'a1', entity_id: 'binary_sensor.side_door', rule_id: 'r1', text: 'Side door open' }]);
    expect(videoOf(player).volume).toBeCloseTo(0.25);
    expect(slider(player).value).toBe('60');
    vi.advanceTimersByTime(DUCK_MS);
    expect(videoOf(player).volume).toBe(1);
    resetAlerts();
  });
});

describe('what the board is told', () => {
  it('publishes what plays here for the Now Playing card, and takes it back', () => {
    expect(getWatching()).toBeNull();
    const player = openPlayer({ ...PLEX, poster: '/api/media/here/tick/poster' }, { api, volume: 35 });
    media(videoOf(player), { currentTime: 61, duration: 5400 });
    playing(player);
    expect(getWatching()).toEqual(expect.objectContaining({
      kind: 'plex', title: 'A Film', poster: '/api/media/here/tick/poster', state: 'playing', playing: true,
      position: 61, duration: 5400, volume: 35, muted: false, mode: 'full',
    }));
    const first = getWatching();
    // Time passing is not news: the card moves its own line.
    vi.advanceTimersByTime(1000);
    media(videoOf(player), { currentTime: 62 });
    say(videoOf(player), 'timeupdate');
    expect(getWatching()).toBe(first);
    // A seek is.
    media(videoOf(player), { currentTime: 900 });
    say(videoOf(player), 'seeked');
    expect(getWatching().position).toBe(900);

    getWatching().command('pause');
    media(videoOf(player), { paused: true });
    say(videoOf(player), 'pause');
    expect(getWatching()).toEqual(expect.objectContaining({ state: 'paused', playing: false }));
    player.setMode('mini');
    expect(getWatching().mode).toBe('mini');
    getWatching().expand();
    expect(player.node.dataset.mode).toBe('full');

    player.close();
    expect(getWatching()).toBeNull();
  });

  it('a playback that failed is not playing', () => {
    const player = openPlayer(PLEX, { api });
    playing(player);
    expect(getWatching()).not.toBeNull();
    player.fail('file');
    expect(getWatching()).toBeNull();
  });

  it('the house hears a failure when it happens, once, and not when the words close (#260)', () => {
    const player = openPlayer(PLEX, { api });
    playing(player);
    api.mediaHereState.mockClear();
    player.fail('convert');
    expect(api.mediaHereState).toHaveBeenCalledTimes(1);
    expect(api.mediaHereState).toHaveBeenLastCalledWith(expect.objectContaining({
      state: 'idle', ticket: PLEX.ticket, ended: false,
    }));
    // The words stay a while; nothing more is said about a playback that is over
    // (a film started meanwhile is not ended by this one closing).
    vi.advanceTimersByTime(FAILED_CLOSE_MS);
    expect(player.node.isConnected).toBe(false);
    expect(api.mediaHereState).toHaveBeenCalledTimes(1);
  });
});

describe('a YouTube video', () => {
  const open = () => {
    const player = openPlayer({ kind: 'youtube', video_id: VIDEO, start_s: 0 }, { api, volume: 40 });
    const frame = player.node.querySelector('iframe');
    const posted = [];
    Object.defineProperty(frame, 'contentWindow', {
      configurable: true,
      value: { postMessage: (data, origin) => posted.push({ data: JSON.parse(data), origin }) },
    });
    const hear = (data, { origin = YOUTUBE_ORIGIN, source = frame.contentWindow } = {}) =>
      window.dispatchEvent(new MessageEvent('message', { data: JSON.stringify(data), origin, source }));
    return { player, frame, posted, hear };
  };

  it('is YouTube’s own embedded player, in a frame that cannot leave', () => {
    const { frame } = open();
    expect(frame.getAttribute('src').startsWith(`https://www.youtube-nocookie.com/embed/${VIDEO}?`)).toBe(true);
    const sandbox = frame.getAttribute('sandbox').split(' ');
    expect(sandbox).toEqual(['allow-scripts', 'allow-same-origin', 'allow-presentation']);
    for (const leak of ['allow-top-navigation', 'allow-popups', 'allow-forms', 'allow-downloads']) {
      expect(sandbox.some((token) => token.startsWith(leak))).toBe(false);
    }
  });

  it('leaves YouTube’s controls alone: its own bar is below the frame', () => {
    const { player, frame } = open();
    expect(new URL(frame.src).searchParams.has('controls')).toBe(false);
    expect(player.node.classList.contains('hd-watch--youtube')).toBe(true);
  });

  it('follows the player’s own reports, and only from YouTube’s frame', () => {
    const { player, hear } = open();
    hear({ event: 'infoDelivery', info: { playerState: 1, currentTime: 12, duration: 200 } }, { origin: 'https://evil.test' });
    expect(player.node.dataset.state).toBe('loading');
    hear({ event: 'infoDelivery', info: { playerState: 1, currentTime: 12, duration: 200, videoData: { title: 'A Clip' } } });
    expect(player.node.dataset.state).toBe('playing');
    expect(api.mediaHereState).toHaveBeenLastCalledWith(expect.objectContaining({
      kind: 'youtube', state: 'playing', title: 'A Clip', ticket: null,
    }));
  });

  it('is driven by the IFrame Player API’s commands', () => {
    const { player, posted, hear } = open();
    hear({ event: 'initialDelivery', info: { playerState: 1, duration: 200 } });
    posted.length = 0;
    player.command('pause');
    player.command('seek', 90);
    player.command('volume', 30);
    expect(posted.map((p) => [p.data.func, p.data.args, p.origin])).toEqual([
      ['pauseVideo', [], YOUTUBE_ORIGIN],
      ['seekTo', [90, true], YOUTUBE_ORIGIN],
      ['setVolume', [30], YOUTUBE_ORIGIN],
    ]);
  });

  it('closes itself when the video ends, and says so when YouTube refuses it', () => {
    const first = open();
    first.hear({ event: 'infoDelivery', info: { playerState: 1 } });
    first.hear({ event: 'onStateChange', info: 0 });
    expect(first.player.node.isConnected).toBe(false);

    const second = open();
    second.hear({ event: 'onError', info: 150 });
    expect(second.player.node.dataset.state).toBe('failed');
    expect(second.player.node.querySelector('.hd-watch__message').textContent).toMatch(/does not allow it to play outside YouTube/);
  });

  it('says which kind of refusal it was, by YouTube’s own error number (#265)', () => {
    const said = (code) => {
      const { player, hear } = open();
      hear({ event: 'onError', info: code });
      return player.node.querySelector('.hd-watch__message').textContent;
    };
    expect(said(101)).toMatch(/does not allow/);
    expect(said(100)).toMatch(/not available/);
    expect(said(2)).toMatch(/not a YouTube video/);
    expect(said(5)).toMatch(/cannot play this video in an embedded player/);
    expect(said(153)).toMatch(/could not tell which page asked/);
    // A number the reference does not list is still said plainly.
    expect(said(999)).toMatch(/YouTube could not play this video here/);
  });

  it('says so when YouTube answered but never started the video (age-restricted, a sign-in)', () => {
    const { player, hear } = open();
    hear({ event: 'initialDelivery', info: { playerState: -1 } });
    vi.advanceTimersByTime(START_TIMEOUT_MS);
    expect(player.node.dataset.state).toBe('failed');
    expect(player.node.querySelector('.hd-watch__message').textContent).toMatch(/age-restricted or need a sign-in/);
  });

  it('a live stream has a LIVE mark and nothing to seek in (#265)', () => {
    const { player, posted, hear } = open();
    const bar = (name) => player.node.querySelector(`.hd-watch__${name}`);
    hear({ event: 'infoDelivery', info: { playerState: 1, currentTime: 40, duration: 3600, videoData: { title: 'A Set', isLive: true } } });
    expect(bar('live').hidden).toBe(false);
    expect(bar('seek').hidden).toBe(true);
    expect(bar('time').hidden).toBe(true);
    posted.length = 0;
    player.command('seek', 90);
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight' }));
    expect(posted.filter((p) => p.data.func === 'seekTo')).toEqual([]);
    // The house is not told a length that is only "how long it has been on".
    expect(api.mediaHereState).toHaveBeenLastCalledWith(expect.objectContaining({ kind: 'youtube', duration_s: 0 }));
    // Pause and volume still work.
    player.command('pause');
    expect(posted.map((p) => p.data.func)).toContain('pauseVideo');
  });

  it('a video that is not live keeps its seek bar, and a search result’s words show at once', () => {
    const player = openPlayer({ kind: 'youtube', video_id: VIDEO, start_s: 0, title: 'Found by search', live: true }, { api, volume: 40 });
    expect(player.node.querySelector('.hd-watch__title').textContent).toBe('Found by search');
    const frame = player.node.querySelector('iframe');
    Object.defineProperty(frame, 'contentWindow', { configurable: true, value: { postMessage: () => {} } });
    window.dispatchEvent(new MessageEvent('message', {
      data: JSON.stringify({ event: 'infoDelivery', info: { playerState: 1, duration: 200, videoData: { isLive: false } } }),
      origin: YOUTUBE_ORIGIN, source: frame.contentWindow,
    }));
    expect(player.node.querySelector('.hd-watch__live').hidden).toBe(true);
    expect(player.node.querySelector('.hd-watch__seek').hidden).toBe(false);
  });

  it('asks YouTube for no suggestions from elsewhere, and closes at the end instead of following one', () => {
    const { player, frame, hear } = open();
    expect(new URL(frame.src).searchParams.get('rel')).toBe('0');
    hear({ event: 'infoDelivery', info: { playerState: 1 } });
    hear({ event: 'infoDelivery', info: { playerState: 0 } });
    expect(player.node.isConnected).toBe(false);
    expect(api.mediaHereState).toHaveBeenLastCalledWith(expect.objectContaining({ state: 'idle', ended: true }));
  });

  it('gives up when YouTube never answers (no internet)', () => {
    const { player } = open();
    vi.advanceTimersByTime(START_TIMEOUT_MS);
    expect(player.node.dataset.state).toBe('failed');
    expect(player.node.querySelector('.hd-watch__message').textContent).toMatch(/did not answer/);
  });
});

describe('playing a title here', () => {
  it('asks for the title’s ticket and plays it', async () => {
    vi.useRealTimers();
    const play = vi.fn(() => Promise.resolve(true));
    const hooks = { api: { mediaPlayHere: vi.fn(() => Promise.resolve(PLEX)) }, play, status: document.createElement('div') };
    expect(await playTitle({ title: 'A Film', year: '2020', media_type: 'movie' }, hooks)).toBe(true);
    expect(play).toHaveBeenCalledWith(PLEX);
    expect(hooks.api.mediaPlayHere).toHaveBeenCalledWith('movie', 'A Film', 2020);
  });

  it('says a refusal in the screen’s own words, and a failure on the card', async () => {
    vi.useRealTimers();
    const notify = vi.fn();
    const status = document.createElement('div');
    const refuse = (error) => ({ mediaPlayHere: vi.fn(() => Promise.reject(error)) });
    expect(await playTitle({ title: 'A Film', media_type: 'movie' }, {
      api: refuse(Object.assign(new Error('Not TV time right now'), { code: 'not_permitted' })), play: vi.fn(), status, notify,
    })).toBe(false);
    expect(notify).toHaveBeenCalledWith('Not TV time right now', 'info');

    await playTitle({ title: 'A Film', media_type: 'movie' }, {
      api: refuse(Object.assign(new Error('x'), { code: 'not_found' })), play: vi.fn(), status, notify,
    });
    expect(status.textContent).toBe('A Film is not in the Plex library');
    expect(status.dataset.tone).toBe('error');
  });
});
