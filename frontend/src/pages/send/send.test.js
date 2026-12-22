/**
 * "Send to a screen" (./index.js): what a share brings is read, a link goes
 * straight to "where", words search YouTube and YouTube Music where each is
 * there, and the speakers are reached through music mode's own routes.
 */

import { beforeEach, describe, expect, it, vi } from 'vitest';

import { createSendPage, sharedText } from './index.js';

const VIDEO = 'dQw4w9WgXcQ';
const flush = async () => { for (let i = 0; i < 10; i += 1) await Promise.resolve(); };

let api;
beforeEach(() => {
  document.body.replaceChildren();
  api = {
    youtubeStatus: vi.fn(() => Promise.resolve({ on: true, search: false, screens: [{ id: 'kitchen', name: 'Kitchen' }], recent: [] })),
    youtubePlay: vi.fn(() => Promise.resolve({ ok: true })),
    youtubeSearch: vi.fn(() => Promise.resolve({ results: [] })),
    musicYoutube: vi.fn(() => Promise.resolve({ available: false })),
    musicYoutubeSearch: vi.fn(() => Promise.resolve({ results: {} })),
    musicYoutubeLink: vi.fn(() => Promise.resolve({ item: { uri: `ytmusic://track/${VIDEO}`, name: 'Song' } })),
    musicMode: vi.fn(() => Promise.resolve({ active: false, rooms: [{ id: 'den', name: 'Den', available: true }] })),
    musicModeStart: vi.fn(() => Promise.resolve({})),
    musicModePlay: vi.fn(() => Promise.resolve({})),
  };
});

const page = async (search = '') => {
  const root = await createSendPage({ api, search, prepare: () => Promise.resolve() });
  document.body.append(root);
  await flush();
  return root;
};
const buttons = (root) => [...root._refs.where.querySelectorAll('button')];

describe('what a share brings', () => {
  it('the link where one is said, else the words', () => {
    expect(sharedText(`?url=${encodeURIComponent(`https://youtu.be/${VIDEO}`)}&text=hi`)).toBe(`https://youtu.be/${VIDEO}`);
    expect(sharedText('?text=Look+https%3A%2F%2Fyoutu.be%2Fx&title=T')).toBe('Look https://youtu.be/x');
    expect(sharedText('')).toBe('');
  });
});

describe('a shared link', () => {
  it('goes straight to where, and plays on the screen picked', async () => {
    const root = await page(`?text=${encodeURIComponent(`Watch https://youtu.be/${VIDEO}`)}&title=A+Song`);
    expect(root._refs.input.value).toBe(`Watch https://youtu.be/${VIDEO}`);
    expect(root._refs.chosen.textContent).toContain('A Song');
    const [kitchen] = buttons(root);
    expect(kitchen.textContent).toBe('Play on Kitchen');
    kitchen.click();
    await flush();
    expect(api.youtubePlay).toHaveBeenCalledWith(expect.objectContaining({ url: `Watch https://youtu.be/${VIDEO}`, screen: 'kitchen' }));
    expect(root._refs.said.textContent).toBe('Playing on Kitchen.');
  });

  it('plays on the speakers through music mode where YouTube Music is there', async () => {
    api.musicYoutube.mockResolvedValue({ available: true });
    const root = await page(`?url=${encodeURIComponent(`https://music.youtube.com/watch?v=${VIDEO}`)}`);
    const den = buttons(root).find((button) => button.textContent === 'Play in Den');
    den.click();
    await flush();
    expect(api.musicYoutubeLink).toHaveBeenCalledWith(`https://music.youtube.com/watch?v=${VIDEO}`);
    expect(api.musicModeStart).toHaveBeenCalledWith(['den'], { uri: `ytmusic://track/${VIDEO}` });
  });

  it('adds to the music that is playing, and says a refusal in the server’s words', async () => {
    api.musicYoutube.mockResolvedValue({ available: true });
    api.musicMode.mockResolvedValue({ active: true, rooms: [] });
    api.musicModePlay.mockRejectedValue(Object.assign(new Error('Guests can add songs to a room that is already playing'), { code: 'not_permitted' }));
    const root = await page(`?url=https://youtu.be/${VIDEO}`);
    expect(buttons(root).map((button) => button.textContent)).toEqual(['Play on Kitchen', 'Play now on the speakers', 'Play next', 'Add to the queue']);
    buttons(root)[3].click();
    await flush();
    expect(api.musicModePlay).toHaveBeenCalledWith(`ytmusic://track/${VIDEO}`, 'add');
    expect(root._refs.said.textContent).toBe('Guests can add songs to a room that is already playing');
  });
});

describe('words', () => {
  it('without a key or YouTube Music, say what is needed and ask nothing', async () => {
    const root = await page('?text=lofi+beats');
    expect(api.youtubeSearch).not.toHaveBeenCalled();
    expect(root._refs.said.textContent).toMatch(/Searching needs a YouTube API key/);
  });

  it('search YouTube’s videos and playlists and YouTube Music, each a group with pictures', async () => {
    api.youtubeStatus.mockResolvedValue({ on: true, search: true, screens: [{ id: 'kitchen', name: 'Kitchen' }] });
    api.musicYoutube.mockResolvedValue({ available: true });
    api.youtubeSearch.mockImplementation((q, kind) => Promise.resolve({ results: kind === 'video'
      ? [{ video_id: VIDEO, title: 'A Video', channel: 'Ch', thumbnail: `https://i.ytimg.com/vi/${VIDEO}/mqdefault.jpg` }]
      : [{ list_id: 'PLrAXtmErZgOeiKm4sgNOknGvNjby9efdf', title: 'A List' }] }));
    api.musicYoutubeSearch.mockResolvedValue({ results: { tracks: [{ uri: 'ytmusic://track/a', name: 'A Song', artist: 'Band', image: 'https://img.test/a.jpg' }] } });
    const root = await page('?text=lofi');
    const headings = [...root._refs.results.querySelectorAll('h2')].map((h) => h.textContent);
    expect(headings).toEqual(['Videos', 'Playlists', 'YouTube Music']);
    expect(root._refs.results.querySelector('img.hd-yt__thumb').getAttribute('src')).toContain('/api/media/youtube/picture?url=');
    const song = [...root._refs.results.querySelectorAll('.hd-send__row')].find((row) => row.textContent.includes('A Song'));
    song.click();
    await flush();
    // A YouTube Music song plays on the speakers only.
    expect(buttons(root).map((button) => button.textContent)).toEqual(['Play in Den']);
    buttons(root)[0].click();
    await flush();
    expect(api.musicYoutubeLink).not.toHaveBeenCalled();
    expect(api.musicModeStart).toHaveBeenCalledWith(['den'], { uri: 'ytmusic://track/a' });
  });
});
