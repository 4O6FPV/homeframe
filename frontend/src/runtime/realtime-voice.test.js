import { afterEach, describe, expect, it, vi } from 'vitest';

import { createRealtimeVoice, PLAY_RATE, startRealtime } from './realtime-voice.js';

/** A page with a pretend socket, speaker and microphone. */
function world() {
  const sockets = [];
  const nodes = [];
  const states = [];
  let feed = null;
  class Socket {
    constructor(url) { this.url = url; this.readyState = 0; this.sent = []; sockets.push(this); }
    send(data) { this.sent.push(data); }
    close() { this.readyState = 3; this.closed = true; }
    open() { this.readyState = 1; this.onopen?.(); }
    hear(data) { this.onmessage?.({ data }); }
  }
  class Speaker {
    constructor(options) { this.rate = options.sampleRate; this.currentTime = 0; this.destination = {}; }
    createBuffer(_c, length, rate) {
      return { duration: length / rate, copyToChannel() {} };
    }
    createBufferSource() {
      const node = { started: null, stopped: false, connect() {}, start(at) { node.started = at; }, stop() { node.stopped = true; } };
      nodes.push(node);
      return node;
    }
    close() { this.closed = true; }
  }
  const win = Object.assign(new EventTarget(), {
    location: { protocol: 'https:', host: 'screen.example' },
    WebSocket: Socket,
    AudioContext: Speaker,
    CustomEvent,
    setTimeout: (fn, ms) => setTimeout(fn, ms),
    clearTimeout: (id) => clearTimeout(id),
  });
  win.addEventListener('homeframe-voice', (e) => states.push(e.detail));
  const mic = vi.fn(async (_win, onChunk) => {
    feed = onChunk;
    return { close: vi.fn() };
  });
  return { win, sockets, nodes, states, mic, speak: (chunk) => feed(chunk) };
}

const pcm = (samples, value = 0) => new Int16Array(samples).fill(value);
const flush = () => new Promise((r) => setTimeout(r, 0));

describe('realtime voice on a wall screen', () => {
  afterEach(() => vi.useRealTimers());

  it('listens, sends what was said first once open, plays the answer and stops it when talked over', async () => {
    const w = world();
    const voice = createRealtimeVoice({ win: w.win, mic: w.mic });
    await voice.start();
    const [socket] = w.sockets;
    expect(socket.url).toBe('wss://screen.example/api/voice/realtime/session');
    expect(w.states.at(-1)).toEqual({ state: 'listening', source: 'realtime' });
    // Spoken before the socket opened: kept, then sent first.
    w.speak(pcm(1024, 5000));
    expect(socket.sent).toEqual([]);
    socket.open();
    expect(socket.sent).toHaveLength(1);
    w.speak(pcm(1024));
    expect(socket.sent).toHaveLength(2);
    expect(socket.sent[1].byteLength).toBe(2048);
    // The answer: 24 kHz, played back to back.
    socket.hear(JSON.stringify({ type: 'said', text: 'The kitchen light is on.' }));
    socket.hear(pcm(2400, 100).buffer);
    socket.hear(pcm(2400, 100).buffer);
    expect(w.states.at(-1).state).toBe('replying');
    expect(w.nodes).toHaveLength(2);
    expect(w.nodes[1].started).toBeCloseTo(w.nodes[0].started + 2400 / PLAY_RATE);
    // Talked over: everything stops at once, and it listens again.
    socket.hear(JSON.stringify({ type: 'interrupt' }));
    expect(w.nodes.every((n) => n.stopped)).toBe(true);
    expect(w.states.at(-1)).toEqual({ state: 'listening', source: 'realtime' });
    // A second wake word while it talks starts nothing new.
    await voice.start();
    expect(w.sockets).toHaveLength(1);
    voice.stop();
    expect(socket.closed).toBe(true);
    expect(w.states.at(-1).state).toBe('idle');
  });

  it('ends after a quiet spell, and says bye', async () => {
    vi.useFakeTimers();
    const w = world();
    const voice = createRealtimeVoice({ win: w.win, mic: w.mic, quietMs: 1000 });
    await voice.start();
    w.sockets[0].open();
    vi.advanceTimersByTime(1100);
    expect(w.sockets[0].sent.at(-1)).toBe(JSON.stringify({ type: 'bye' }));
    expect(voice.active).toBe(false);
    expect(w.states.at(-1).state).toBe('idle');
  });

  it('steps aside when the server refuses (it has handed the request to Home Assistant)', async () => {
    const w = world();
    const voice = createRealtimeVoice({ win: w.win, mic: w.mic });
    await voice.start();
    w.sockets[0].onclose({ code: 4409 });
    expect(voice.active).toBe(false);
    expect(w.states.at(-1).state).toBe('idle');
  });

  it('asks the server to hand back when the page has no microphone', async () => {
    const w = world();
    const voice = createRealtimeVoice({ win: w.win, mic: async () => { throw new Error('NotAllowedError'); } });
    await voice.start();
    w.sockets[0].open();
    expect(w.sockets[0].sent).toEqual([JSON.stringify({ type: 'handback' })]);
    expect(voice.active).toBe(false);
  });

  it('starts only on the agent\'s word', async () => {
    const w = world();
    expect(startRealtime({ action: 'other' }, { win: w.win })).toBeNull();
    await flush();
    expect(w.sockets).toHaveLength(0);
  });
});

describe('talking over an answer, decided on the screen', () => {
  it('stops the answer and tells the server, whatever the provider noticed', async () => {
    const w = world();
    const voice = createRealtimeVoice({ win: w.win, mic: w.mic });
    await voice.start();
    const [socket] = w.sockets;
    socket.open();
    socket.hear(pcm(2400, 100).buffer);
    socket.hear(pcm(2400, 100).buffer);
    expect(w.states.at(-1).state).toBe('replying');
    // The answer's echo, quieter than speech over it: nothing happens.
    for (let i = 0; i < 5; i += 1) w.speak(pcm(1024, 2000));
    expect(w.nodes.some((n) => n.stopped)).toBe(false);
    // Somebody talks over it.
    for (let i = 0; i < 3; i += 1) w.speak(pcm(1024, 9000));
    expect(w.nodes.every((n) => n.stopped)).toBe(true);
    expect(socket.sent).toContain(JSON.stringify({ type: 'stop' }));
    expect(w.states.at(-1)).toEqual({ state: 'listening', source: 'realtime' });
    // The old answer's last pieces still on the way are not played.
    socket.hear(pcm(2400, 100).buffer);
    expect(w.nodes).toHaveLength(2);
    // Once the provider says it ended, the next answer plays.
    socket.hear(JSON.stringify({ type: 'done' }));
    socket.hear(pcm(2400, 100).buffer);
    expect(w.nodes).toHaveLength(3);
    voice.stop();
  });
});

describe('the follow-up setting, the same as Home Assistant\'s pipeline', () => {
  afterEach(() => vi.useRealTimers());

  async function answered(followUp, text) {
    vi.useFakeTimers();
    const w = world();
    const voice = createRealtimeVoice({ win: w.win, mic: w.mic, quietMs: 8000 });
    await voice.start();
    const [socket] = w.sockets;
    socket.open();
    socket.hear(JSON.stringify({ type: 'hello', follow_up: followUp }));
    socket.hear(JSON.stringify({ type: 'said', text }));
    socket.hear(pcm(2400, 100).buffer);
    socket.hear(JSON.stringify({ type: 'done' }));
    w.nodes.forEach((n) => n.onended?.());
    return { w, voice, socket };
  }

  it('asked: an answer that asks nothing back ends the conversation', async () => {
    const { voice, socket } = await answered('asked', 'The kitchen light is on.');
    vi.advanceTimersByTime(2000);
    expect(socket.sent.at(-1)).toBe(JSON.stringify({ type: 'bye' }));
    expect(voice.active).toBe(false);
  });

  it('asked: a question keeps listening for the follow-up window', async () => {
    const { voice } = await answered('asked', 'Which light, the main one or the lamp?');
    vi.advanceTimersByTime(2000);
    expect(voice.active).toBe(true);
    voice.stop();
  });

  it('always: every answer keeps listening', async () => {
    const { voice } = await answered('always', 'The kitchen light is on.');
    vi.advanceTimersByTime(2000);
    expect(voice.active).toBe(true);
    voice.stop();
  });
});
