/**
 * Voice search's mic button (core/voice-search.js): shown only where something
 * can listen, nothing listens before the press, listening shows at once, the
 * words fill the field and search, nothing heard is said and the typed text
 * stays, and the press again / Escape / leaving stop it.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { _resetVoiceStatus, createVoiceSearch } from './voice-search.js';

const flush = () => new Promise((resolve) => setTimeout(resolve, 0));

function fakeApi(status, listen) {
  return {
    voiceStatus: vi.fn(async () => status),
    voiceListen: vi.fn(listen ?? (async () => ({ text: 'something by the beatles', room: 'den' }))),
    voiceCancel: vi.fn(async () => ({ cancelled: true })),
  };
}

function mount(api) {
  const field = document.createElement('input');
  field.setAttribute('placeholder', 'Search music');
  const note = document.createElement('p');
  const onText = vi.fn();
  const voice = createVoiceSearch({ api, field, note, onText });
  document.body.append(field, voice.button, voice.rooms, note);
  return { field, note, onText, voice };
}

beforeEach(() => {
  _resetVoiceStatus();
  delete globalThis.SpeechRecognition;
  delete globalThis.webkitSpeechRecognition;
  try { localStorage.clear(); } catch { /* none */ }
});

afterEach(() => {
  document.body.replaceChildren();
});

describe('a screen in a room with a satellite', () => {
  it('nothing listens until the press; then listening at once, and the words search', async () => {
    let answer;
    const api = fakeApi({ available: true, who: 'screen', room: 'den' },
      () => new Promise((resolve) => { answer = resolve; }));
    const { field, note, onText, voice } = mount(api);
    await voice.ready;
    expect(voice.button.hidden).toBe(false);
    expect(voice.button.getAttribute('aria-label')).toBe('Search by voice');
    expect(api.voiceListen).not.toHaveBeenCalled();

    voice.button.click();
    // listening shows synchronously with the press (VOX-2)
    expect(voice.button.dataset.state).toBe('listening');
    expect(voice.button.getAttribute('aria-pressed')).toBe('true');
    expect(field.getAttribute('placeholder')).toBe('Listening…');
    expect(note.textContent).toMatch(/Listening/);
    expect(api.voiceListen).toHaveBeenCalledTimes(1);
    // a screen never names a room: the server uses its own
    expect(api.voiceListen.mock.calls[0][0].room).toBeUndefined();

    answer({ text: 'something by the beatles' });
    await flush();
    expect(field.value).toBe('something by the beatles');
    expect(onText).toHaveBeenCalledWith('something by the beatles');
    expect(voice.button.dataset.state).toBe('idle');
    expect(field.getAttribute('placeholder')).toBe('Search music');
  });

  it('nothing heard is said, and what was typed stays', async () => {
    const api = fakeApi({ available: true, who: 'screen' }, async () => {
      throw Object.assign(new Error("Didn't catch that"), { code: 'nothing_heard' });
    });
    const { field, note, onText, voice } = mount(api);
    await voice.ready;
    field.value = 'abba';
    voice.button.click();
    await flush();
    expect(note.textContent).toBe("Didn't catch that");
    expect(note.dataset.tone).toBe('error');
    expect(field.value).toBe('abba');
    expect(onText).not.toHaveBeenCalled();
  });

  it('the press again, Escape, or leaving stops it and drops the words', async () => {
    const pending = () => new Promise(() => {});
    const api = fakeApi({ available: true, who: 'screen' }, pending);
    const { field, onText, voice } = mount(api);
    await voice.ready;

    voice.button.click();
    voice.button.click();
    expect(voice.button.dataset.state).toBe('idle');
    expect(api.voiceCancel).toHaveBeenCalledTimes(1);
    expect(api.voiceListen.mock.calls[0][0].signal.aborted).toBe(true);

    voice.button.click();
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
    expect(voice.button.dataset.state).toBe('idle');
    expect(api.voiceCancel).toHaveBeenCalledTimes(2);

    voice.button.click();
    voice.destroy();
    expect(api.voiceCancel).toHaveBeenCalledTimes(3);
    await flush();
    expect(field.value).toBe('');
    expect(onText).not.toHaveBeenCalled();
  });
});

describe('where nothing can listen', () => {
  it('a screen with no satellite in its room shows no button', async () => {
    const { voice } = mount(fakeApi({ available: false, who: 'screen' }));
    await voice.ready;
    expect(voice.button.hidden).toBe(true);
  });
});

describe('a phone', () => {
  it("uses the browser's own speech recognition when it has one", async () => {
    const started = vi.fn();
    globalThis.SpeechRecognition = class {
      start() {
        started();
        setTimeout(() => this.onresult?.({ results: [[{ transcript: 'blue in green' }]] }), 0);
      }
      stop() {}
      abort() {}
    };
    const api = fakeApi({ available: false, who: 'person', rooms: [{ id: 'den', name: 'Den' }] });
    const { field, onText, voice } = mount(api);
    await voice.ready;
    voice.button.click();
    expect(started).toHaveBeenCalled();
    await flush();
    expect(field.value).toBe('blue in green');
    expect(onText).toHaveBeenCalledWith('blue in green');
    expect(api.voiceListen).not.toHaveBeenCalled();
  });

  it('without one, picks a room with a satellite once and remembers it', async () => {
    const api = fakeApi({ available: false, who: 'person', rooms: [{ id: 'den', name: 'Den' }] });
    const { voice } = mount(api);
    await voice.ready;
    expect(voice.button.hidden).toBe(false);
    voice.button.click();
    expect(api.voiceListen).not.toHaveBeenCalled();
    expect(voice.rooms.hidden).toBe(false);
    voice.rooms.querySelector('button').click();
    expect(api.voiceListen.mock.calls[0][0]).toMatchObject({ room: 'den', surface: 'phone' });
    await flush();

    _resetVoiceStatus();
    const again = mount(api);
    await again.voice.ready;
    again.voice.button.click();
    expect(api.voiceListen).toHaveBeenCalledTimes(2);
    expect(api.voiceListen.mock.calls[1][0].room).toBe('den');
  });
});
