import { afterEach, describe, expect, it, vi } from 'vitest';

import { createVoiceIndicator, VOICE_EVENT } from './voice-indicator.js';
import { setLocale } from '../core/i18n.js';
import arabic from '../i18n/ar/screens.json';

const say = (detail) => window.dispatchEvent(new CustomEvent(VOICE_EVENT, { detail }));

describe('the voice indicator', () => {
  let ind;
  afterEach(() => { ind?.destroy(); delete window.__hfVoice; vi.useRealTimers(); });

  it('shows listening, then the words heard, then the answer, and goes at idle', () => {
    ind = createVoiceIndicator();
    expect(ind.root.hidden).toBe(true);
    say({ state: 'listening' });
    expect(ind.root.hidden).toBe(false);
    expect(ind.root.textContent).toBe('Listening…');
    say({ state: 'thinking', text: 'what time is it' });
    expect(ind.root.textContent).toBe('Thinking…what time is it');
    say({ state: 'replying', text: 'It is 7:30.' });
    expect(ind.root.dataset.state).toBe('replying');
    expect(ind.root.textContent).toBe('It is 7:30.');
    say({ state: 'idle' });
    expect(ind.root.hidden).toBe(true);
    // An announcement says nothing of its words: the pill still says what it does.
    say({ state: 'replying' });
    expect(ind.root.textContent).toBe('Speaking…');
  });

  it('picks up a run already under way, and an error clears itself', () => {
    vi.useFakeTimers();
    window.__hfVoice = { state: 'listening' };
    ind = createVoiceIndicator();
    expect(ind.root.hidden).toBe(false);
    say({ state: 'error' });
    expect(ind.root.hidden).toBe(false);
    vi.advanceTimersByTime(5000);
    expect(ind.root.hidden).toBe(true);
  });

  it('keeps an error up for its few seconds when idle comes in the same moment (a wall screen)', () => {
    vi.useFakeTimers();
    const lights = [];
    const presence = { add() {}, update() {}, setLight: (_who, state) => lights.push(state) };
    ind = createVoiceIndicator({ presence });
    say({ state: 'thinking', text: 'turn on the' });
    say({ state: 'error', source: 'wall' });
    say({ state: 'idle', source: 'wall' });
    expect(ind.root.hidden).toBe(false);
    expect(ind.root.dataset.state).toBe('error');
    expect(ind.root.textContent).toBe('Sorry, that didn\'t work');
    expect(lights.at(-1)).toBe('error');
    vi.advanceTimersByTime(4000);
    expect(ind.root.hidden).toBe(true);
    expect(lights.at(-1)).toBe('idle');
    // A new run does not wait for the error to be read.
    say({ state: 'error' });
    say({ state: 'listening' });
    expect(ind.root.dataset.state).toBe('listening');
    vi.advanceTimersByTime(5000);
    expect(ind.root.hidden).toBe(false);
    say({ state: 'idle' });
    expect(ind.root.hidden).toBe(true);
  });

  it('says its own words in the screen\'s language', async () => {
    await setLocale('ar');
    try {
      ind = createVoiceIndicator();
      say({ state: 'listening' });
      expect(ind.root.textContent).toBe(arabic['voice.listening']);
      say({ state: 'thinking', text: 'كم الساعة' });
      expect(ind.root.querySelector('.hd-voice__label').textContent).toBe(arabic['voice.thinking']);
      say({ state: 'replying' });
      expect(ind.root.textContent).toBe(arabic['voice.speaking']);
      say({ state: 'error' });
      expect(ind.root.textContent).toBe(arabic['voice.error']);
      for (const id of ['voice.listening', 'voice.thinking', 'voice.speaking', 'voice.error']) {
        expect(arabic[id]).toMatch(/[\u0600-\u06ff]/);
      }
    } finally {
      await setLocale('en');
    }
  });

  it('says an error in the satellite\'s own words when it gives some', () => {
    ind = createVoiceIndicator();
    say({ state: 'error' });
    expect(ind.root.textContent).toBe('Sorry, that didn\'t work');
    say({ state: 'error', text: 'Sorry, I didn\'t catch that' });
    expect(ind.root.textContent).toBe('Sorry, I didn\'t catch that');
  });

  it('wears a small tag when the voice is limited, and none when it is the house\'s own', () => {
    ind = createVoiceIndicator();
    say({ state: 'listening', scope: 'kid' });
    expect(ind.root.querySelector('.hd-voice__scope').textContent).toBe('Voice: kid-safe');
    say({ state: 'thinking', text: 'lights on', scope: 'guest' });
    expect(ind.root.querySelector('.hd-voice__scope').textContent).toBe('Voice: guest');
    say({ state: 'listening' });
    expect(ind.root.querySelector('.hd-voice__scope').textContent).toBe('');
    say({ state: 'listening', scope: 'something_else' });
    expect(ind.root.querySelector('.hd-voice__scope').textContent).toBe('');
  });
});
