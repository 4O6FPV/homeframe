import { afterEach, describe, expect, it, vi } from 'vitest';

import { createVoiceIndicator, VOICE_EVENT } from './voice-indicator.js';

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
});
