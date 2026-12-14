/**
 * Captions for a YouTube video on the wall's player (#265, ./captions.js and
 * the CC button in ./player.js): asked of YouTube's own player, on or off,
 * and remembered on this screen.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { CAPTIONS_KEY, captionLanguage, captionsRemembered, rememberCaptions } from './captions.js';
import { NOTICE_MS, YOUTUBE_ORIGIN, openPlayer as openOne, youtubeEmbedUrl } from './player.js';

const VIDEO = 'dQw4w9WgXcQ';
const FILM = {
  kind: 'plex', ticket: 'tick', title: 'A Film', src: '/api/media/here/tick/file', hls: false,
  fallback: null, poster: null, duration_ms: 5_400_000, resume_ms: 0,
};
const opened = [];
let api;

function open(item = { kind: 'youtube', video_id: VIDEO, start_s: 0 }) {
  const player = openOne(item, { api, volume: 40 });
  opened.push(player);
  const frame = player.node.querySelector('iframe');
  const posted = [];
  if (frame) {
    Object.defineProperty(frame, 'contentWindow', {
      configurable: true,
      value: { postMessage: (data, origin) => posted.push({ data: JSON.parse(data), origin }) },
    });
  }
  const commands = () => posted.filter((sent) => sent.data.event === 'command').map((sent) => [sent.data.func, ...sent.data.args]);
  const button = player.node.querySelector('.hd-watch__btn--cc:not([aria-haspopup])');
  const hear = (data) => window.dispatchEvent(new MessageEvent('message', {
    data: JSON.stringify(data), origin: YOUTUBE_ORIGIN, source: frame.contentWindow,
  }));
  return { player, frame, posted, commands, button, hear };
}

beforeEach(() => {
  vi.useFakeTimers();
  globalThis.localStorage.clear();
  api = { mediaHereState: vi.fn(() => Promise.resolve({})) };
  // jsdom's <video> does nothing (the film in the last test).
  vi.spyOn(HTMLMediaElement.prototype, 'play').mockImplementation(() => Promise.resolve());
  vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(() => {});
  vi.spyOn(HTMLMediaElement.prototype, 'load').mockImplementation(() => {});
  vi.spyOn(HTMLMediaElement.prototype, 'canPlayType').mockImplementation(() => 'maybe');
});

afterEach(() => {
  for (const player of opened.splice(0)) player.close({ quiet: true });
  document.body.replaceChildren();
  globalThis.localStorage.clear();
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe('what the screen remembers', () => {
  it('is off until somebody turns them on, and off again once turned off', () => {
    expect(captionsRemembered()).toBe(false);
    rememberCaptions(true);
    expect(captionsRemembered()).toBe(true);
    expect(globalThis.localStorage.getItem(CAPTIONS_KEY)).toBe('1');
    rememberCaptions(false);
    expect(captionsRemembered()).toBe(false);
    expect(globalThis.localStorage.getItem(CAPTIONS_KEY)).toBeNull();
  });

  it('a screen whose storage cannot be read or written is simply off', () => {
    const broken = {
      getItem() { throw new Error('denied'); },
      setItem() { throw new Error('denied'); },
      removeItem() { throw new Error('denied'); },
    };
    expect(captionsRemembered(broken)).toBe(false);
    expect(() => rememberCaptions(true, broken)).not.toThrow();
    expect(() => rememberCaptions(false, broken)).not.toThrow();
  });

  it('asks for captions in the screen\'s language, where that is a plain code', () => {
    expect(captionLanguage('en-US')).toBe('en');
    expect(captionLanguage('ar')).toBe('ar');
    expect(captionLanguage('pt-BR')).toBe('pt');
    expect(captionLanguage('')).toBe('');
    expect(captionLanguage('x_y')).toBe('');
    expect(captionLanguage(null)).toBe('');
  });
});

describe('the embed\'s address', () => {
  const params = (options) => new URL(youtubeEmbedUrl(VIDEO, { origin: 'http://homeframe.test', ...options })).searchParams;

  it('says nothing of captions where they are off', () => {
    expect(params({}).has('cc_load_policy')).toBe(false);
    expect(params({}).has('cc_lang_pref')).toBe(false);
  });

  it('uses the player\'s own parameters where they are on', () => {
    const on = params({ captions: true, language: 'en' });
    expect(on.get('cc_load_policy')).toBe('1');
    expect(on.get('cc_lang_pref')).toBe('en');
    // The language alone only says which captions when they are shown.
    expect(params({ language: 'ar' }).has('cc_load_policy')).toBe(false);
    expect(params({ language: 'ar' }).get('cc_lang_pref')).toBe('ar');
  });

  it('takes nothing but a language code into the address', () => {
    expect(params({ captions: true, language: 'en&autoplay=0' }).has('cc_lang_pref')).toBe(false);
  });
});

describe('the CC button on a YouTube video', () => {
  it('starts off on a screen that never turned them on', () => {
    const { frame, button } = open();
    expect(new URL(frame.src).searchParams.has('cc_load_policy')).toBe(false);
    expect(button.getAttribute('aria-label')).toBe('Captions');
    expect(button.getAttribute('aria-pressed')).toBe('false');
    expect(button.hidden).toBe(false);
  });

  it('turns them on in YouTube\'s own player, says so, and remembers', () => {
    const { player, commands, button, hear } = open();
    hear({ event: 'infoDelivery', info: { playerState: 1, currentTime: 3, duration: 200 } });
    button.click();
    expect(commands()).toContainEqual(['loadModule', 'captions']);
    expect(button.getAttribute('aria-pressed')).toBe('true');
    expect(button.dataset.on).toBe('true');
    expect(captionsRemembered()).toBe(true);
    const message = player.node.querySelector('.hd-watch__message');
    expect(message.textContent).toBe('Captions on. They show when the video has them.');
    vi.advanceTimersByTime(NOTICE_MS);
    expect(message.textContent).not.toMatch(/Captions/);
  });

  it('the next video on this screen opens with them on, and one press turns them off for good', () => {
    rememberCaptions(true);
    const { player, frame, commands, button, posted } = open();
    expect(new URL(frame.src).searchParams.get('cc_load_policy')).toBe('1');
    expect(button.getAttribute('aria-pressed')).toBe('true');
    button.click();
    expect(commands()).toContainEqual(['unloadModule', 'captions']);
    expect(posted.every((sent) => sent.origin === YOUTUBE_ORIGIN)).toBe(true);
    expect(button.getAttribute('aria-pressed')).toBe('false');
    expect(captionsRemembered()).toBe(false);
    player.close({ quiet: true });
    const again = open();
    expect(new URL(again.frame.src).searchParams.has('cc_load_policy')).toBe(false);
  });

  it('C on a keyboard does the same', () => {
    const { commands, button } = open();
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'c', bubbles: true, cancelable: true }));
    expect(commands()).toContainEqual(['loadModule', 'captions']);
    expect(button.getAttribute('aria-pressed')).toBe('true');
  });

  it('is reached by Tab like the bar\'s other buttons', () => {
    const { button } = open();
    expect(button.tagName).toBe('BUTTON');
    expect(button.tabIndex).toBe(0);
    button.focus();
    expect(document.activeElement).toBe(button);
  });

  it('is hidden for a video YouTube says has no captions, and C does nothing there (#240)', () => {
    const { button, commands } = open({ kind: 'youtube', video_id: VIDEO, start_s: 0, captions: false });
    expect(button.hidden).toBe(true);
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'c', bubbles: true, cancelable: true }));
    expect(commands()).not.toContainEqual(['loadModule', 'captions']);
    expect(captionsRemembered()).toBe(false);
  });

  it('is there for a video that has them, and where nobody could say', () => {
    expect(open({ kind: 'youtube', video_id: VIDEO, start_s: 0, captions: true }).button.hidden).toBe(false);
    expect(open({ kind: 'youtube', video_id: VIDEO, start_s: 0, captions: 'yes' }).button.hidden).toBe(false);
  });

  it('comes back when YouTube\'s own player says the video has captions after all', () => {
    const { button, hear } = open({ kind: 'youtube', video_id: VIDEO, start_s: 0, captions: false });
    hear({ event: 'apiInfoDelivery', info: { namespaces: ['player'] } });
    expect(button.hidden).toBe(true);
    hear({ event: 'apiInfoDelivery', info: { namespaces: ['captions'] } });
    expect(button.hidden).toBe(false);
  });

  it('is not on a film: its subtitles are the picker\'s, and nothing is remembered here', () => {
    const { player } = open(FILM);
    expect(player.node.querySelectorAll('.hd-watch__btn--cc')).toHaveLength(1);
    expect(player.node.querySelector('.hd-watch__btn--cc').getAttribute('aria-haspopup')).toBe('true');
    expect(player.node.querySelector('[aria-label="Captions"]')).toBeNull();
  });
});
