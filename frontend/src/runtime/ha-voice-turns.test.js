import { describe, expect, it, vi } from 'vitest';

import { BARGE_IN_PATH, createHaVoiceTurns } from './ha-voice-turns.js';
import { CHUNKS_OVER_ANSWER, ECHO_LEARN } from './barge-in.js';

const chunk = (level) => new Int16Array(1024).fill(level);
const flush = () => new Promise((r) => setTimeout(r, 0));

function world() {
  const win = Object.assign(new EventTarget(), { CustomEvent });
  let feed = null;
  const closed = [];
  const mic = vi.fn(async (_win, onChunk) => {
    feed = onChunk;
    const m = { close: vi.fn(() => closed.push(m)) };
    return m;
  });
  const post = vi.fn(async () => ({ ok: true }));
  const say = (state, source = 'wall') => win.dispatchEvent(new CustomEvent('homeframe-voice', { detail: { state, source } }));
  return { win, mic, post, say, closed, speak: (level) => feed(chunk(level)) };
}

describe("talking over Home Assistant's answer on a wall", () => {
  it('listens only while the satellite answers, and asks for a new turn when talked over', async () => {
    const w = world();
    const turns = createHaVoiceTurns({ win: w.win, mic: w.mic, post: w.post });
    w.say('listening');
    w.say('thinking');
    expect(w.mic).not.toHaveBeenCalled();
    w.say('replying');
    await flush();
    expect(w.mic).toHaveBeenCalledTimes(1);
    // The satellite's answer in the microphone (no echo cancellation for it): its own level.
    for (let i = 0; i < ECHO_LEARN + 20; i += 1) w.speak(5000);
    expect(w.post).not.toHaveBeenCalled();
    // Somebody talks over it.
    for (let i = 0; i < CHUNKS_OVER_ANSWER; i += 1) w.speak(20000);
    expect(w.post).toHaveBeenCalledWith(BARGE_IN_PATH, {});
    await flush();
    expect(w.closed).toHaveLength(1);
    expect(turns.listening).toBe(false);
    turns.stop();
  });

  it('closes the microphone when the answer ends, and ignores realtime and tablets', async () => {
    const w = world();
    const turns = createHaVoiceTurns({ win: w.win, mic: w.mic, post: w.post });
    w.say('replying', 'realtime');
    w.say('replying', 'tablet');
    expect(w.mic).not.toHaveBeenCalled();
    w.say('replying');
    await flush();
    w.say('idle');
    await flush();
    expect(w.closed).toHaveLength(1);
    expect(w.post).not.toHaveBeenCalled();
    turns.stop();
  });
});
