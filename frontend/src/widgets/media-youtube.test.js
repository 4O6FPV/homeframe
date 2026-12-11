/**
 * YouTube on the Watch page (#265, media-youtube.js): a link plays, words
 * search only with the household's key, the place is asked when there is more
 * than one, refusals are said plainly, and nothing here touches YouTube.
 */

import { beforeEach, describe, expect, it, vi } from 'vitest';

import { registerCatalog } from '../core/i18n.js';
import screenWords from '../i18n/en/screens.json';
import { createYoutubePart, isVideo } from './media-youtube.js';

registerCatalog('en', screenWords);

const LINK = 'https://www.youtube.com/watch?v=dQw4w9WgXcQ';
const DESK = { id: 'desk', name: 'Desk', here: false };
const KITCHEN = { id: 'kitchen', name: 'Kitchen', here: true };
const flush = async () => { for (let i = 0; i < 6; i += 1) await Promise.resolve(); };

let api;
let ask;

function mount(status = {}, { here = false } = {}) {
  const full = { on: true, search: false, screens: [], recent: [], here, ...status };
  api.youtubeStatus.mockResolvedValue(full);
  const part = createYoutubePart({ status: full, api: () => api, here: () => here, ask });
  document.body.append(part);
  return part;
}
const submit = (part, text) => {
  part._refs.input.value = text;
  part._refs.form.dispatchEvent(new Event('submit', { cancelable: true }));
};

beforeEach(() => {
  document.body.replaceChildren();
  api = {
    youtubeStatus: vi.fn(),
    youtubePlay: vi.fn(() => Promise.resolve({ ok: true })),
    youtubeSearch: vi.fn(() => Promise.resolve({ results: [] })),
    youtubeClearRecent: vi.fn(() => Promise.resolve({ ok: true })),
  };
  ask = vi.fn();
});

describe('what counts as a video', () => {
  it('a YouTube link, or a bare id where ids are taken', () => {
    expect(isVideo(LINK)).toBe(true);
    expect(isVideo('youtu.be/dQw4w9WgXcQ')).toBe(true);
    expect(isVideo('dQw4w9WgXcQ')).toBe(true);
    expect(isVideo('dQw4w9WgXcQ', { ids: false })).toBe(false);
    expect(isVideo('lofi beats to relax to')).toBe(false);
    expect(isVideo('https://example.com/watch?v=dQw4w9WgXcQ')).toBe(false);
  });
});

describe('a link', () => {
  it('plays on this screen at once when it is the only place', async () => {
    const part = mount({ screens: [KITCHEN] }, { here: true });
    submit(part, LINK);
    await flush();
    expect(api.youtubePlay).toHaveBeenCalledWith(expect.objectContaining({ url: LINK, screen: null }));
    expect(ask).not.toHaveBeenCalled();
    expect(part._refs.input.value).toBe('');
  });

  it('from a phone goes to the one screen that can, and says where', async () => {
    const part = mount({ screens: [DESK] });
    submit(part, LINK);
    await flush();
    expect(api.youtubePlay).toHaveBeenCalledWith(expect.objectContaining({ url: LINK, screen: 'desk' }));
    expect(part._refs.said.textContent).toBe('Playing on Desk.');
  });

  it('asks where with more than one place, this screen first and listed once', async () => {
    const part = mount({ screens: [DESK, KITCHEN] }, { here: true });
    submit(part, LINK);
    expect(api.youtubePlay).not.toHaveBeenCalled();
    const [heading, choices] = ask.mock.calls[0];
    expect(heading).toBe('Play on…');
    expect(choices.map((choice) => choice.name)).toEqual(['This screen', 'Desk']);
    choices[1].run();
    await flush();
    expect(api.youtubePlay).toHaveBeenCalledWith(expect.objectContaining({ screen: 'desk' }));
  });

  it('says so where no screen can play YouTube', () => {
    const part = mount();
    expect(part._refs.said.textContent).toMatch(/No screen in this house can play YouTube yet/);
    submit(part, LINK);
    expect(api.youtubePlay).not.toHaveBeenCalled();
  });

  it('says a refusal in plain words', async () => {
    const part = mount({ screens: [DESK] });
    api.youtubePlay.mockRejectedValueOnce(Object.assign(new Error('x'), { code: 'offline' }));
    submit(part, LINK);
    await flush();
    expect(part._refs.said.textContent).toBe('That screen is not connected right now.');
    expect(part._refs.said.dataset.tone).toBe('error');
  });
});

describe('search', () => {
  it('is not offered without the household’s key: words ask for a link', () => {
    const part = mount({ screens: [DESK] });
    expect(part._refs.input.placeholder).toBe('Paste a YouTube link…');
    submit(part, 'live dj set');
    expect(api.youtubeSearch).not.toHaveBeenCalled();
    expect(part._refs.said.textContent).toMatch(/Searching needs a YouTube API key/);
  });

  it('lists YouTube’s results as they came, live ones marked, and plays the one pressed', async () => {
    api.youtubeSearch.mockResolvedValue({ results: [
      { video_id: 'aaaaaaaaaaa', title: 'A DJ Set', channel: 'Some Channel', live: true },
      { video_id: 'bbbbbbbbbbb', title: 'Another', channel: '', live: false },
    ] });
    const part = mount({ search: true, screens: [DESK] });
    submit(part, 'live dj set');
    await flush();
    expect(api.youtubeSearch).toHaveBeenCalledWith('live dj set');
    const rows = [...part._refs.results.children];
    expect(rows.map((row) => row.querySelector('.hd-yt__title').textContent)).toEqual(['A DJ Set', 'Another']);
    expect(rows[0].querySelector('.hd-yt__live').textContent).toBe('LIVE');
    expect(rows[1].querySelector('.hd-yt__live')).toBeNull();
    expect(part._refs.resultsHost.querySelector('.hd-yt__sub').textContent).toBe('Results from YouTube');
    rows[0].click();
    await flush();
    expect(api.youtubePlay).toHaveBeenCalledWith({
      url: 'aaaaaaaaaaa', screen: 'desk', title: 'A DJ Set', channel: 'Some Channel', live: true,
    });
  });

  it('says when the day’s searches are used up', async () => {
    api.youtubeSearch.mockRejectedValue(Object.assign(new Error('x'), { code: 'quota' }));
    const part = mount({ search: true, screens: [DESK] });
    submit(part, 'anything');
    await flush();
    expect(part._refs.said.textContent).toMatch(/searches are used up/);
  });
});

describe('recently played', () => {
  it('is a row that plays again, and can be cleared', async () => {
    const part = mount({ screens: [DESK], recent: [{ video_id: 'ccccccccccc', title: 'Last Night', channel: 'Ch', live: false }] });
    expect(part._refs.recentHost.hidden).toBe(false);
    part._refs.recent.firstElementChild.click();
    await flush();
    expect(api.youtubePlay).toHaveBeenCalledWith(expect.objectContaining({ url: 'ccccccccccc', screen: 'desk' }));
    part._refs.clear.click();
    await flush();
    expect(api.youtubeClearRecent).toHaveBeenCalled();
    expect(part._refs.recentHost.hidden).toBe(true);
  });

  it('a video with no title yet is still a row', () => {
    const part = mount({ screens: [DESK], recent: [{ video_id: 'ccccccccccc', title: '', channel: '', live: false }] });
    expect(part._refs.recent.textContent).toBe('YouTube video');
  });
});

describe('the feature switched off while the page is open', () => {
  it('hides the part at the next refresh', async () => {
    const part = mount({ screens: [DESK] });
    api.youtubeStatus.mockResolvedValue({ on: false });
    await part._refs.refresh();
    expect(part.hidden).toBe(true);
  });
});
