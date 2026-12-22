/** Music mode's YouTube (find.js): a filter where Music Assistant has YouTube Music, and a pasted link's row. */

import { beforeEach, describe, expect, it, vi } from 'vitest';

import { createSearch, hasYoutubeLink } from './find.js';
import '../music/words.js';

const flush = async () => { for (let i = 0; i < 10; i += 1) await Promise.resolve(); };

let api;
let controller;
beforeEach(() => {
  document.body.replaceChildren();
  api = {
    musicSearch: vi.fn(() => Promise.resolve({ results: { tracks: [{ uri: 'spotify://x', name: 'House', kind: 'track' }] } })),
    musicYoutube: vi.fn(() => Promise.resolve({ available: true })),
    musicYoutubeSearch: vi.fn(() => Promise.resolve({ results: { tracks: [{ uri: 'ytmusic://track/a', name: 'From YouTube', kind: 'track' }] } })),
    musicYoutubeLink: vi.fn(() => Promise.resolve({ item: { uri: 'ytmusic://track/dQw4w9WgXcQ', name: 'Linked', kind: 'track' } })),
  };
  controller = { play: vi.fn() };
});

const mount = async () => {
  const search = createSearch({ api, controller, chooser: { open: vi.fn() } });
  document.body.append(search.root);
  await flush();
  return search;
};

describe('music mode’s YouTube', () => {
  it('knows a YouTube link', () => {
    expect(hasYoutubeLink('https://youtu.be/dQw4w9WgXcQ')).toBe(true);
    expect(hasYoutubeLink('listen https://music.youtube.com/playlist?list=PLx')).toBe(true);
    expect(hasYoutubeLink('youtube songs')).toBe(false);
  });

  it('offers a YouTube filter that searches YouTube Music alone', async () => {
    const search = await mount();
    const chip = [...search.root.querySelectorAll('.hd-mm__kind')].find((b) => b.textContent === 'YouTube');
    expect(chip).toBeTruthy();
    search._field.value = 'song';
    chip.click();
    await flush();
    expect(api.musicYoutubeSearch).toHaveBeenCalledWith('song');
    expect(search.root.textContent).toContain('From YouTube');
    expect(search.root.textContent).not.toContain('House');
  });

  it('has no YouTube filter without YouTube Music', async () => {
    api.musicYoutube.mockResolvedValue({ available: false });
    const search = await mount();
    expect([...search.root.querySelectorAll('.hd-mm__kind')].map((b) => b.textContent)).not.toContain('YouTube');
  });

  it('a pasted link is one row that plays it', async () => {
    const search = await mount();
    await search._search('https://youtu.be/dQw4w9WgXcQ');
    await flush();
    expect(api.musicSearch).not.toHaveBeenCalled();
    expect(search.root.textContent).toContain('From the link');
    expect(search.root.textContent).toContain('Linked');
  });

  it('says plainly when the speakers cannot play YouTube links', async () => {
    api.musicYoutubeLink.mockRejectedValue(Object.assign(new Error('x'), { code: 'no_youtube_music' }));
    const search = await mount();
    await search._search('https://youtu.be/dQw4w9WgXcQ');
    await flush();
    expect(search.root.textContent).toContain('needs YouTube Music in Music Assistant');
  });
});
