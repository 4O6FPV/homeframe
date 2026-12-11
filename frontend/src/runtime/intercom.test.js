import { afterEach, describe, expect, it, vi } from 'vitest';

import { clearIntercomCall, getIntercom, setIntercomCall, setIntercomOverview } from '../core/intercom.js';
import { intercomSheet, missedLine, roomHint } from '../pages/window-intercom.js';
import { createIntercom } from './intercom.js';
import { fromPcm16, toPcm16, wavBytes } from './intercom-audio.js';
import { callLine, refusalLine } from './intercom-words.js';

const call = (over = {}) => ({
  id: 'c1', role: 'callee', state: 'ringing', mode: 'live', urgent: false, auto: false,
  peer: { id: 'panel:bedside', kind: 'screen', name: 'Bedside', room: 'bedroom' },
  started_ms: 1_000_000, answered_ms: null, reason: null, reply: null, ...over,
});

const flush = () => new Promise((r) => setTimeout(r, 0));

describe('the intercom', () => {
  let ui;
  afterEach(() => { ui?.destroy(); ui = null; clearIntercomCall(); vi.useRealTimers(); });

  it('says what is happening from this end', () => {
    expect(callLine(call())).toBe('Bedside is calling');
    expect(callLine(call({ urgent: true }))).toBe('Bedside is calling (urgent)');
    expect(callLine(call({ role: 'caller' }))).toBe('Calling Bedside…');
    expect(callLine(call({ state: 'live', answered_ms: 1_000_000 }), 1_062_000)).toBe('On a call with Bedside · 1:02');
    expect(callLine(call({ state: 'live', auto: true, answered_ms: 1_000_000 }), 1_005_000))
      .toBe('Intercom: Bedside is listening · 0:05');
    expect(callLine(call({ role: 'caller', state: 'ended', reason: 'no_answer' }))).toBe("Bedside didn't answer");
    expect(callLine(call({ state: 'ended', reason: 'replied', reply: 'Coming!' }))).toBe('Bedside: Coming!');
    expect(roomHint({ how: 'walkie', asleep: true })).toBe('Message to the speaker · asleep');
    expect(roomHint({ how: 'live', busy: true })).toBe('Busy');
    expect(roomHint({ target: 'everyone', how: 'walkie' })).toBe('Message to every room');
  });

  it('rings with Answer and Decline, and Answer goes to the server', async () => {
    const api = {
      intercom: vi.fn().mockResolvedValue({ can_call: true, audio: 'native', rooms: [], calls: [] }),
      intercomAction: vi.fn().mockResolvedValue(call({ state: 'live', answered_ms: Date.now() })),
    };
    ui = createIntercom({ api, win: window });
    await flush();
    expect(getIntercom().canCall).toBe(true);
    expect(ui.root.hidden).toBe(true);
    setIntercomCall(call());
    expect(ui.root.hidden).toBe(false);
    expect(ui.root.classList.contains('is-card')).toBe(true);
    const buttons = [...ui.root.querySelectorAll('button')].map((b) => b.textContent);
    expect(buttons).toEqual(['Answer', 'Decline']);
    ui.root.querySelector('button').click();
    await flush();
    expect(api.intercomAction).toHaveBeenCalledWith('c1', 'answer');
    // Live: the red bar with Hang up, no Answer.
    expect(ui.root.classList.contains('is-card')).toBe(false);
    expect([...ui.root.querySelectorAll('button')].map((b) => b.textContent)).toEqual(['Hang up']);
  });

  it("shows a wall's camera while the call is live, and the wall its own with a way to stop it", async () => {
    const tracks = [];
    const sockets = [];
    class Socket {
      constructor(url) { this.url = url; this.readyState = 1; this.bufferedAmount = 0; sockets.push(this); }

      send() {}

      close() { this.closed = true; }
    }
    const win = {
      isSecureContext: true,
      location: window.location,
      WebSocket: Socket,
      Blob: window.Blob,
      createImageBitmap: () => Promise.resolve({ width: 640, height: 360 }),
      document: { createElement: () => ({ getContext: () => null }) },
      navigator: { mediaDevices: { getUserMedia: vi.fn(() => {
        const track = { stop() { this.stopped = true; } };
        tracks.push(track);
        return Promise.resolve({ getTracks: () => [track] });
      }) } },
    };
    ui = createIntercom({ api: { intercom: () => Promise.resolve({}) }, win });
    setIntercomOverview({ can_call: true, audio: 'native', calls: [] });
    const tile = document.querySelector('.hd-intercom-video');
    // Ringing: no camera, no picture, no socket.
    setIntercomCall(call({ video: { send: true, receive: false } }));
    expect(tile.hidden).toBe(true);
    expect(win.navigator.mediaDevices.getUserMedia).not.toHaveBeenCalled();
    // Live, on the wall that shows its camera: its own picture and the words, and Stop camera.
    setIntercomCall(call({ state: 'live', answered_ms: Date.now(), video: { send: true, receive: true } }));
    await flush();
    expect(sockets.map((s) => s.url)).toEqual([expect.stringContaining('/api/intercom/video?call=c1')]);
    expect(tile.hidden).toBe(false);
    expect(tile.querySelector('.hd-intercom-video__self').hidden).toBe(false);
    expect(tile.textContent).toContain('Your camera is on');
    expect(tile.querySelector('.hd-intercom-video__peer').hidden).toBe(true);
    // Its own picture is a mirror's (the preview only: what is sent is drawn from the camera, unturned).
    expect(tile.querySelector('video.hd-intercom-video__self-picture').classList.contains('is-mirrored')).toBe(true);
    const names = () => [...ui.root.querySelectorAll('button')].map((b) => b.textContent);
    expect(names()).toEqual(['Stop camera', 'Hang up']);
    // The other end's picture arrives: shown, named, and a tap makes it big.
    sockets[0].onmessage({ data: new ArrayBuffer(4) });
    await flush();
    const peer = tile.querySelector('.hd-intercom-video__peer');
    expect(peer.hidden).toBe(false);
    expect(peer.getAttribute('aria-label')).toBe('Camera: Bedside');
    peer.click();
    expect(tile.classList.contains('is-large')).toBe(true);
    // Stop camera closes it; the words go with it.
    ui.root.querySelector('button').click();
    expect(tracks[0].stopped).toBe(true);
    expect(tile.querySelector('.hd-intercom-video__self').hidden).toBe(true);
    expect(names()).toEqual(['Start camera', 'Hang up']);
    ui.root.querySelector('button').click();
    await flush();
    expect(names()).toEqual(['Stop camera', 'Hang up']);
    // Over: the camera is closed and the pictures are gone.
    setIntercomCall(call({ state: 'ended', reason: 'hung_up', video: { send: false, receive: false } }));
    expect(tracks[1].stopped).toBe(true);
    expect(sockets[0].closed).toBe(true);
    expect(tile.hidden).toBe(true);
  });

  it('a call with no camera in it, or a camera that cannot be had, is sound only and says nothing', async () => {
    const notify = vi.fn();
    const getUserMedia = vi.fn(() => Promise.reject(new Error('NotFoundError')));
    const win = {
      isSecureContext: true,
      location: window.location,
      WebSocket: class { constructor() { this.readyState = 1; } close() {} },
      document: { createElement: () => ({ getContext: () => null }) },
      navigator: { mediaDevices: { getUserMedia } },
    };
    ui = createIntercom({ api: { intercom: () => Promise.resolve({}) }, win, notify });
    setIntercomOverview({ can_call: true, audio: 'native', calls: [] });
    const tile = document.querySelector('.hd-intercom-video');
    setIntercomCall(call({ state: 'live', answered_ms: Date.now(), video: { send: false, receive: false } }));
    await flush();
    expect(getUserMedia).not.toHaveBeenCalled();
    expect(tile.hidden).toBe(true);
    setIntercomCall(call({ id: 'c2', state: 'live', answered_ms: Date.now(), video: { send: true, receive: false } }));
    await flush();
    expect(getUserMedia).toHaveBeenCalledTimes(1);
    expect(tile.hidden).toBe(true);
    expect([...ui.root.querySelectorAll('button')].map((b) => b.textContent)).toEqual(['Hang up']);
    expect(notify).not.toHaveBeenCalled();
  });

  it("a tablet shows its app's camera: the words while it sends, Stop camera through the server, a refusal said once", async () => {
    const notify = vi.fn();
    const getUserMedia = vi.fn();
    const intercomAction = vi.fn((id, action) => Promise.resolve(call({
      state: 'live', answered_ms: Date.now(),
      video: { send: true, receive: false, native: true, off: action === 'camera_off' },
    })));
    const win = {
      isSecureContext: true,
      location: window.location,
      WebSocket: class { constructor() { this.readyState = 1; } close() {} },
      document: { createElement: () => ({ getContext: () => null }) },
      navigator: { mediaDevices: { getUserMedia } },
      addEventListener: window.addEventListener.bind(window),
      removeEventListener: window.removeEventListener.bind(window),
    };
    const say = (detail) => window.dispatchEvent(new CustomEvent('homeframe-call-camera', { detail }));
    const picture = 'data:image/jpeg;base64,/9j/4AAQ';
    ui = createIntercom({ api: { intercom: () => Promise.resolve({}), intercomAction }, win, notify });
    setIntercomOverview({ can_call: true, audio: 'native', calls: [] });
    const tile = document.querySelector('.hd-intercom-video');
    const names = () => [...ui.root.querySelectorAll('button')].map((b) => b.textContent);
    setIntercomCall(call({ state: 'live', answered_ms: Date.now(), video: { send: true, receive: false, native: true, off: false } }));
    await flush();
    // The page opens no camera, and says nothing until the app does.
    expect(getUserMedia).not.toHaveBeenCalled();
    expect(tile.hidden).toBe(true);
    expect(names()).toEqual(['Hang up']);
    say({ call: 'c1', state: 'on', picture });
    expect(tile.hidden).toBe(false);
    expect(tile.textContent).toContain('Your camera is on');
    const own = tile.querySelector('img.hd-intercom-video__self-picture');
    expect(own.hidden).toBe(false);
    expect(own.getAttribute('src')).toBe(picture);
    expect(own.classList.contains('is-mirrored')).toBe(true);
    expect(tile.querySelector('video.hd-intercom-video__self-picture').hidden).toBe(true);
    expect(names()).toEqual(['Stop camera', 'Hang up']);
    // Stop camera: gone at once, and the server is asked (the app follows its answer).
    ui.root.querySelector('button').click();
    expect(tile.hidden).toBe(true);
    expect(intercomAction).toHaveBeenCalledWith('c1', 'camera_off');
    await flush();
    expect(names()).toEqual(['Start camera', 'Hang up']);
    say({ call: 'c1', state: 'on', picture });
    expect(tile.hidden).toBe(true);
    ui.root.querySelector('button').click();
    expect(intercomAction).toHaveBeenCalledWith('c1', 'camera_on');
    await flush();
    say({ call: 'c1', state: 'on', picture });
    expect(tile.hidden).toBe(false);
    expect(notify).not.toHaveBeenCalled();
    // The person refused the app the camera: said once, and the call goes on.
    say({ call: 'c1', state: 'denied' });
    say({ call: 'c1', state: 'denied' });
    expect(tile.hidden).toBe(true);
    expect(notify).toHaveBeenCalledTimes(1);
    expect(notify.mock.calls[0][0]).toContain('sound only');
    expect(names()).toEqual(['Hang up']);
  });

  it('takes who does the audio from the call itself, when it says', () => {
    setIntercomOverview({ can_call: true, audio: 'native', calls: [] });
    setIntercomCall(call());
    expect(getIntercom().audio).toBe('native');
    setIntercomCall(call({ audio: 'browser' }));
    expect(getIntercom().audio).toBe('browser');
    setIntercomCall(call({ audio: 'something else' }));
    expect(getIntercom().audio).toBe('browser');
    setIntercomOverview({ can_call: true, audio: 'native', calls: [] });
  });

  it('an ended call says why for a moment, then goes', async () => {
    vi.useFakeTimers();
    ui = createIntercom({ api: { intercom: () => Promise.resolve({}) } });
    setIntercomCall(call({ role: 'caller', state: 'ended', reason: 'declined' }));
    expect(ui.root.textContent).toContain('Bedside said not now');
    vi.advanceTimersByTime(7000);
    expect(ui.root.hidden).toBe(true);
    // A refresh repaints the same ended call: its note does not come back.
    setIntercomOverview({ can_call: true, calls: [] });
    expect(ui.root.hidden).toBe(true);
  });

  it('a message to a speaker has Send and Cancel on a tablet, and Send asks the app', async () => {
    const api = { intercom: () => Promise.resolve({ can_call: true }), intercomAction: vi.fn().mockResolvedValue(
      call({ role: 'caller', mode: 'walkie', state: 'sending' })) };
    ui = createIntercom({ api });
    setIntercomOverview({ can_call: true, audio: 'native', calls: [] });
    setIntercomCall(call({ role: 'caller', mode: 'walkie', state: 'recording' }));
    expect([...ui.root.querySelectorAll('button')].map((b) => b.textContent)).toEqual(['Send', 'Cancel']);
    ui.root.querySelector('button').click();
    await flush();
    expect(api.intercomAction).toHaveBeenCalledWith('c1', 'send');
  });

  it('turns samples into PCM16 and back, and makes a WAV', async () => {
    const pcm = toPcm16(new Float32Array([0, 1, -1, 0.5]));
    expect([...pcm]).toEqual([0, 32767, -32768, 16383]);
    const back = fromPcm16(pcm.buffer);
    expect(back[1]).toBeCloseTo(1, 3);
    const wav = wavBytes([pcm]);
    const bytes = new Uint8Array(wav);
    expect(String.fromCharCode(...bytes.slice(0, 4))).toBe('RIFF');
    expect(String.fromCharCode(...bytes.slice(8, 12))).toBe('WAVE');
    expect(bytes.length).toBe(44 + 8);
  });

  it('plays a message for everyone once, on a screen in a room with no speaker (#197)', () => {
    vi.useFakeTimers();
    const made = [];
    class Player {
      constructor(src) { this.src = src; this.play = vi.fn(() => Promise.resolve()); this.pause = vi.fn(); made.push(this); }
    }
    const win = { Audio: Player };
    ui = createIntercom({ api: { intercom: () => Promise.resolve({}) }, win });
    const clip = `/api/intercom/clips/${'ab'.repeat(16)}.wav`;
    const message = call({ id: 'm1', mode: 'walkie', state: 'ended', reason: 'message', clip });
    setIntercomCall(message);
    expect(ui.root.hidden).toBe(false);
    expect(ui.root.textContent).toContain('Message from Bedside');
    expect(ui.root.querySelectorAll('button')).toHaveLength(0);
    vi.advanceTimersByTime(1000);
    expect(made.map((p) => p.src)).toEqual([clip]);
    expect(made[0].play).toHaveBeenCalledTimes(1);
    // Sent again (a repaint): it is not said twice.
    setIntercomCall({ ...message });
    vi.advanceTimersByTime(1000);
    expect(made).toHaveLength(1);
    vi.advanceTimersByTime(30_000);
    expect(ui.root.hidden).toBe(true);
    // Only this server's clips are ever played.
    setIntercomCall(call({ id: 'm2', mode: 'walkie', state: 'ended', reason: 'message', clip: 'https://elsewhere.example/x.wav' }));
    vi.advanceTimersByTime(1000);
    expect(made).toHaveLength(1);
  });
});

/* Calls to a room, a person or everyone ring several screens at once; the
 * server gives the call to the first Answer (backend intercom/calls.py). */
describe('a call that rings on several screens', () => {
  let ui;
  afterEach(() => { ui?.destroy(); ui = null; clearIntercomCall(); setIntercomOverview({ calls: [], missed: [] }); vi.useRealTimers(); });

  const strip = (text) => text.replace(/[\u2066-\u2069]/g, '');
  const buttons = () => [...ui.root.querySelectorAll('button')].map((b) => b.textContent);

  it('says who answered, who missed it and who gave up', () => {
    const room = { id: 'room:living_room', kind: 'room', name: 'Living room', room: 'living_room' };
    expect(strip(callLine(call({ role: 'caller', peer: room })))).toBe('Calling Living room…');
    expect(strip(callLine(call({ state: 'ended', reason: 'answered_elsewhere' })))).toBe('Answered on another screen');
    expect(strip(callLine(call({ state: 'ended', reason: 'no_answer' })))).toBe('Missed call from Bedside');
    expect(strip(callLine(call({ state: 'ended', reason: 'withdrawn' })))).toBe('Missed call from Bedside');
    expect(strip(callLine(call({ role: 'caller', state: 'ended', reason: 'withdrawn' })))).toBe('Call canceled');
    expect(strip(callLine(call({ role: 'caller', state: 'ended', reason: 'no_answer' })))).toBe("Bedside didn't answer");
  });

  it('stops ringing here when another screen answers, with a quiet line and no buttons', () => {
    vi.useFakeTimers();
    const api = { intercom: vi.fn().mockResolvedValue({ can_call: true, calls: [], missed: [] }) };
    ui = createIntercom({ api });
    setIntercomCall(call());
    expect(ui.root.classList.contains('is-card')).toBe(true);
    expect(buttons()).toEqual(['Answer', 'Decline']);
    expect(ui.root.dataset.state).toBe('ringing');
    // The directive every other ringing screen gets the moment one answers.
    setIntercomCall(call({ state: 'ended', reason: 'answered_elsewhere' }));
    expect(ui.root.classList.contains('is-card')).toBe(false);
    expect(ui.root.dataset.state).toBe('ended');
    expect(buttons()).toEqual([]);
    expect(strip(ui.root.textContent)).toContain('Answered on another screen');
    // Not a missed call: nothing is asked of the server beyond the first load.
    expect(api.intercom).toHaveBeenCalledTimes(1);
    vi.advanceTimersByTime(7000);
    expect(ui.root.hidden).toBe(true);
  });

  it('an Answer that lost the race says so and leaves the call to the other screen', async () => {
    const lost = Object.assign(new Error('Conflict'), { detail: { error: 'Answered on another screen', code: 'answered_elsewhere' } });
    const api = {
      intercom: vi.fn().mockResolvedValue({ can_call: true, calls: [], missed: [] }),
      intercomAction: vi.fn().mockRejectedValue(lost),
    };
    const notify = vi.fn();
    ui = createIntercom({ api, notify });
    setIntercomCall(call());
    ui.root.querySelector('button').click();
    await flush();
    expect(api.intercomAction).toHaveBeenCalledWith('c1', 'answer');
    expect(notify).toHaveBeenCalledWith('Answered on another screen', 'warning');
    // Still the ring card until the server's word arrives; then it goes.
    expect(ui.root.dataset.state).toBe('ringing');
    setIntercomCall(call({ state: 'ended', reason: 'answered_elsewhere' }));
    expect(buttons()).toEqual([]);
  });

  it('the caller sees the room while it rings, then the screen that answered', () => {
    ui = createIntercom({ api: { intercom: () => Promise.resolve({}) } });
    const room = { id: 'room:living_room', kind: 'room', name: 'Living room', room: 'living_room' };
    setIntercomCall(call({ role: 'caller', peer: room }));
    expect(strip(ui.root.textContent)).toContain('Calling Living room…');
    expect(ui.root.classList.contains('is-card')).toBe(false);
    expect(buttons()).toEqual(['Hang up']);
    setIntercomCall(call({ role: 'caller', state: 'live', answered_ms: Date.now(),
                           peer: { id: 'panel:lounge2', kind: 'screen', name: 'Lounge', room: 'living_room' } }));
    expect(strip(ui.root.textContent)).toContain('On a call with Lounge');
    expect(ui.root.dataset.state).toBe('live');
  });

  it('a ring nobody took is a missed call here, and the missed calls are asked for once', async () => {
    const missed = [{ id: 'c1', from: { name: 'Bedside' }, target: 'room:bedroom', why: 'no_answer', at_ms: 1_000_000 }];
    const api = { intercom: vi.fn()
      .mockResolvedValueOnce({ can_call: true, calls: [], missed: [] })
      .mockResolvedValue({ can_call: true, calls: [], missed }) };
    ui = createIntercom({ api });
    await flush();
    setIntercomCall(call());
    setIntercomCall(call({ state: 'ended', reason: 'no_answer' }));
    expect(strip(ui.root.textContent)).toContain('Missed call from Bedside');
    expect(buttons()).toEqual([]);
    await flush();
    expect(api.intercom).toHaveBeenCalledTimes(2);
    expect(getIntercom().missed).toEqual(missed);
    // The refresh repaints the same ended call: it does not ask again.
    await flush();
    expect(api.intercom).toHaveBeenCalledTimes(2);
    expect(strip(ui.root.textContent)).toContain('Missed call from Bedside');
  });
});

describe('the Intercom sheet', () => {
  afterEach(() => { clearIntercomCall(); setIntercomOverview({ calls: [], missed: [] }); });

  const strip = (text) => text.replace(/[\u2066-\u2069]/g, '');

  it('says how a person is reached, and what everyone means in this house', () => {
    const person = { kind: 'person', target: 'person:person.sam', name: 'Sam', how: 'live' };
    expect(strip(roomHint({ ...person, via: 'room', where: 'Kitchen' }))).toBe('Call · in Kitchen');
    expect(strip(roomHint({ ...person, via: 'phone' }))).toBe('Call · on their phone');
    expect(strip(roomHint({ ...person, how: 'walkie', via: 'speaker', where: 'Kitchen' }))).toBe('Message to the speaker in Kitchen');
    expect(strip(roomHint({ ...person, via: 'room', where: 'Kitchen', asleep: true }))).toBe('Call · in Kitchen · asleep');
    expect(roomHint({ ...person, via: 'room', where: 'Kitchen', busy: true })).toBe('Busy');
    expect(strip(roomHint({ target: 'everyone', how: 'live' }))).toBe('Rings every screen');
    const at = new Date(2026, 0, 5, 7, 42).getTime();
    expect(strip(missedLine({ from: { name: 'Kitchen' }, why: 'quiet', at_ms: at }))).toMatch(/^Kitchen · .*7.42.* · during quiet hours$/);
    expect(strip(missedLine({ from: { name: 'Kitchen' }, why: 'no_answer', at_ms: at }))).toMatch(/^Kitchen · .*7.42[^·]*$/);
  });

  it('lists the missed calls, calls one back and forgets them', async () => {
    const at = new Date(2026, 0, 5, 7, 42).getTime();
    const api = {
      intercom: vi.fn().mockResolvedValue({
        can_call: true, calls: [],
        rooms: [
          { target: 'room:kitchen', kind: 'room', name: 'Kitchen', how: 'live', busy: false, asleep: false },
          { target: 'person:person.sam', kind: 'person', name: 'Sam', how: 'live', via: 'room', where: 'Kitchen', busy: false, asleep: false },
        ],
        missed: [{ id: 'm1', from: { name: 'Kitchen' }, target: 'room:kitchen', why: 'quiet', at_ms: at }],
      }),
      intercomCall: vi.fn().mockResolvedValue(call({ id: 'c9', role: 'caller' })),
      intercomMissedSeen: vi.fn().mockResolvedValue({ missed: [] }),
    };
    const w = { live: { api }, showNote: vi.fn(), closeSheet: vi.fn() };
    const sheet = intercomSheet(w);
    const [body] = sheet.sections;
    sheet.start();
    await flush();
    expect(getIntercom().missed).toHaveLength(1);
    const texts = () => [...body.querySelectorAll('button')].map((b) => strip(b.textContent));
    expect(texts()[0]).toMatch(/^Kitchen · .* · during quiet hours$/);
    expect(texts()).toEqual(expect.arrayContaining(['Clear', 'Kitchen · Call', 'Sam · Call · in Kitchen']));
    // Urgent is a switch above the list, not a person to call.
    const urgentSwitch = body.querySelector('.hd-intercom-sheet__urgent [role="switch"]');
    expect(urgentSwitch.getAttribute('aria-checked')).toBe('false');
    expect(texts()).not.toContain('Urgent');
    // A tap on the missed call calls back, and the missed calls are seen.
    body.querySelector('.hd-intercom-sheet__missed button').click();
    await flush();
    expect(api.intercomCall).toHaveBeenCalledWith('room:kitchen', false);
    expect(api.intercomMissedSeen).toHaveBeenCalledTimes(1);
    expect(getIntercom().missed).toEqual([]);
    expect(getIntercom().call.id).toBe('c9');
    expect(w.closeSheet).toHaveBeenCalled();
  });

  it('Clear forgets the missed calls without calling anyone', async () => {
    const api = {
      intercom: vi.fn().mockResolvedValue({
        can_call: true, calls: [], rooms: [],
        missed: [{ id: 'm1', from: { name: 'Kitchen' }, target: 'room:kitchen', why: 'withdrawn', at_ms: 1_000_000 }],
      }),
      intercomCall: vi.fn(),
      intercomMissedSeen: vi.fn().mockResolvedValue({ missed: [] }),
    };
    const sheet = intercomSheet({ live: { api }, showNote: vi.fn(), closeSheet: vi.fn() });
    const [body] = sheet.sections;
    sheet.start();
    await flush();
    const clear = [...body.querySelectorAll('button')].find((b) => b.textContent === 'Clear');
    clear.click();
    await flush();
    expect(api.intercomMissedSeen).toHaveBeenCalledTimes(1);
    expect(api.intercomCall).not.toHaveBeenCalled();
    expect(body.querySelector('.hd-intercom-sheet__missed')).toBeNull();
    expect(getIntercom().missed).toEqual([]);
  });

  it('says a refusal in its own words, by the code the server gave', () => {
    const strip = (text) => text.replace(/[\u2066-\u2069]/g, '');
    const refused = (detail) => strip(refusalLine({ detail }));
    expect(refused({ code: 'busy', name: 'Kitchen', error: 'x' })).toBe('Kitchen is busy');
    expect(refused({ code: 'asleep', name: 'Bedroom', error: 'x' })).toBe('Bedroom is asleep');
    expect(refused({ code: 'asleep', error: 'x' })).toBe('Every room is asleep');
    expect(refused({ code: 'not_permitted', error: 'x' })).toBe("This profile doesn't place that call");
    expect(refused({ code: 'nobody', error: 'x' })).toBe("There's nobody to call there");
    // A person nobody can ring now, whose phone was told.
    expect(refused({ code: 'away', name: 'Sam', error: 'x', notified: true })).toBe('Sam is away. Their phone got a missed call.');
    // A code this page does not know, or one with no name: the server's own words.
    expect(refused({ code: 'no_base', error: 'Speakers cannot reach Homeframe.' })).toBe('Speakers cannot reach Homeframe.');
    expect(refused({ code: 'busy', error: 'Somebody is busy' })).toBe('Somebody is busy');
    expect(strip(refusalLine(new Error('offline')))).toBe('offline');
    // As the API raises it (runtime/api.js): the code and the detail ride on the error.
    expect(strip(refusalLine(Object.assign(new Error('Kitchen is busy'), { code: 'busy', status: 409, detail: { code: 'busy', name: 'Kitchen' } }))))
      .toBe('Kitchen is busy');
    expect(strip(refusalLine(Object.assign(new Error('x'), { code: 'caller_busy', status: 409, detail: null })))).toBe("You're already on a call");
    expect(strip(refusalLine(null))).toBe('That did not go through');
  });
});
