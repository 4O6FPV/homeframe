/**
 * YouTube on the Watch page (#265, media-youtube.js): a link plays, words
 * search only with the household's key, the place is asked when there is more
 * than one, refusals are said plainly, and nothing here touches YouTube but
 * a search result's picture, from YouTube's picture host alone.
 */

import { beforeEach, describe, expect, it, vi } from 'vitest';

import { registerCatalog } from '../core/i18n.js';
import screenWords from '../i18n/en/screens.json';
import { createYoutubePart, isVideo, linkOf, thumbnail } from './media-youtube.js';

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
    expect(api.youtubeSearch).toHaveBeenCalledWith('live dj set', 'video');
    const rows = [...part._refs.results.children];
    expect(rows.map((row) => row.querySelector('.hd-yt__title').textContent)).toEqual(['A DJ Set', 'Another']);
    expect(rows[0].querySelector('.hd-yt__live').textContent).toBe('LIVE');
    expect(rows[1].querySelector('.hd-yt__live')).toBeNull();
    expect(part._refs.resultsHost.querySelector('.hd-yt__sub span').textContent).toBe('Results from YouTube');
    rows[0].click();
    await flush();
    expect(api.youtubePlay).toHaveBeenCalledWith({
      url: 'aaaaaaaaaaa', screen: 'desk', title: 'A DJ Set', channel: 'Some Channel', live: true,
    });
  });

  it('shows each result’s picture through this server, lazily, and the row is still one button', async () => {
    const picture = 'https://i.ytimg.com/vi/aaaaaaaaaaa/mqdefault.jpg';
    api.youtubeSearch.mockResolvedValue({ results: [
      { video_id: 'aaaaaaaaaaa', title: 'A DJ Set', channel: 'Some Channel', live: false, thumbnail: picture },
      { video_id: 'bbbbbbbbbbb', title: 'No picture', channel: '', live: false, thumbnail: null },
      { video_id: 'ccccccccccc', title: 'Elsewhere', channel: '', live: false, thumbnail: 'https://example.com/x.jpg' },
    ] });
    const part = mount({ search: true, screens: [DESK] });
    submit(part, 'live dj set');
    await flush();
    const rows = [...part._refs.results.children];
    const img = rows[0].querySelector('img.hd-yt__thumb');
    // The server fetches it from YouTube (#240): the screen asks YouTube nothing.
    expect(img.getAttribute('src')).toBe(`/api/media/youtube/picture?url=${encodeURIComponent(picture)}`);
    // Fetched only as the row nears the view, decoded off the main thread,
    // and nobody is told which page asked.
    expect(img.getAttribute('loading')).toBe('lazy');
    expect(img.getAttribute('decoding')).toBe('async');
    expect(img.getAttribute('referrerpolicy')).toBe('no-referrer');
    // Its size is said ahead (16:9), so the list does not jump when it arrives.
    expect(Number(img.getAttribute('width')) / Number(img.getAttribute('height'))).toBeCloseTo(16 / 9);
    // The title beside it names the video: the picture adds nothing to read out.
    expect(img.getAttribute('alt')).toBe('');
    expect(rows[1].querySelector('img')).toBeNull();
    expect(rows[2].querySelector('img')).toBeNull();
    // Focus and a press are the row's, as before: one button, nothing focusable inside.
    for (const row of rows) {
      expect(row.tagName).toBe('BUTTON');
      expect(row.querySelector('a, button, [tabindex]')).toBeNull();
    }
    rows[0].focus();
    expect(document.activeElement).toBe(rows[0]);
    img.click();
    await flush();
    expect(api.youtubePlay).toHaveBeenCalledWith(expect.objectContaining({ url: 'aaaaaaaaaaa', screen: 'desk' }));
  });

  it('a picture that does not load leaves the row as words', async () => {
    api.youtubeSearch.mockResolvedValue({ results: [
      { video_id: 'aaaaaaaaaaa', title: 'A DJ Set', channel: '', live: false, thumbnail: 'https://i.ytimg.com/vi/aaaaaaaaaaa/mqdefault.jpg' },
    ] });
    const part = mount({ search: true, screens: [DESK] });
    submit(part, 'live dj set');
    await flush();
    const row = part._refs.results.children[0];
    row.querySelector('img').dispatchEvent(new Event('error'));
    expect(row.querySelector('img')).toBeNull();
    expect(row.querySelector('.hd-yt__title').textContent).toBe('A DJ Set');
  });

  it('asks the server for nothing but one of YouTube’s pictures of a video', () => {
    expect(thumbnail('https://i.ytimg.com/vi/aaaaaaaaaaa/mqdefault.jpg')).not.toBeNull();
    expect(thumbnail('https://i9.ytimg.com/vi_webp/aaaaaaaaaaa/hqdefault_live.webp')).not.toBeNull();
    for (const bad of [
      'http://i.ytimg.com/vi/aaaaaaaaaaa/mqdefault.jpg', 'https://example.com/i.ytimg.com/x.jpg',
      'https://ytimg.com.example.com/x.jpg', 'https://evil-ytimg.com/x.jpg',
      'https://i.ytimg.com/vi/x/mqdefault.jpg', 'https://yt3.ggpht.com/vi/aaaaaaaaaaa/x.jpg',
      'https://i.ytimg.com/vi/aaaaaaaaaaa/mqdefault.jpg?x=1',
      'javascript:alert(1)', 'data:image/png;base64,AAAA', '', null, undefined, 7,
    ]) expect(thumbnail(bad)).toBeNull();
  });

  it('the recent row has no pictures: nothing is loaded from YouTube until somebody searches', () => {
    const part = mount({ search: true, screens: [DESK], recent: [{ video_id: 'aaaaaaaaaaa', title: 'Before', channel: '', live: false }] });
    expect(part._refs.recent.children).toHaveLength(1);
    expect(part.querySelector('img')).toBeNull();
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

describe('playlists and shared links', () => {
  const LIST = 'PLrAXtmErZgOeiKm4sgNOknGvNjby9efdf';

  it('takes a playlist, YouTube Music’s links and a link inside a share’s words', () => {
    expect(isVideo(`https://www.youtube.com/playlist?list=${LIST}`)).toBe(true);
    expect(isVideo('https://music.youtube.com/watch?v=dQw4w9WgXcQ')).toBe(true);
    expect(isVideo('Check this out https://youtu.be/dQw4w9WgXcQ?si=x', { ids: false })).toBe(true);
  });

  it('plays a result by its link, its list or its id', () => {
    expect(linkOf({ list_id: LIST })).toBe(`https://www.youtube.com/playlist?list=${LIST}`);
    expect(linkOf({ video_id: 'dQw4w9WgXcQ', list_id: LIST })).toBe(`https://www.youtube.com/watch?v=dQw4w9WgXcQ&list=${LIST}`);
    expect(linkOf({ video_id: 'dQw4w9WgXcQ' })).toBe('dQw4w9WgXcQ');
  });

  it('searches playlists when Playlists is picked, and marks them', async () => {
    api.youtubeSearch.mockResolvedValue({ results: [{ list_id: LIST, title: 'Road trip', channel: 'Me' }] });
    const part = mount({ search: true, screens: [DESK] });
    submit(part, 'road trip');
    await flush();
    const chips = [...part._refs.kinds.querySelectorAll('button')];
    expect(chips.map((chip) => chip.textContent)).toEqual(['Videos', 'Playlists']);
    chips[1].click();
    await flush();
    expect(api.youtubeSearch).toHaveBeenLastCalledWith('road trip', 'playlist');
    const row = part._refs.results.querySelector('.hd-yt__row');
    expect(row.textContent).toContain('PLAYLIST');
    row.click();
    await flush();
    expect(api.youtubePlay).toHaveBeenCalledWith(expect.objectContaining({ url: `https://www.youtube.com/playlist?list=${LIST}`, screen: 'desk' }));
  });
});
