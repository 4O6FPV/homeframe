import { afterEach, describe, expect, it, vi } from 'vitest';

import { clearIntercomCall, getIntercom, setIntercomCall, setIntercomOverview } from '../core/intercom.js';
import { intercomSheet, missedLine } from '../pages/window-intercom.js';
import { doorLine, doorNote } from './doorbell.js';
import { createIntercom } from './intercom.js';

/* The doorbell is a call from the door (#135, backend intercom/calls.py
 * `ring_door`): the intercom's card with the door's camera and who is there. */

const ring = (over = {}) => ({
  id: 'd1', role: 'callee', state: 'ringing', mode: 'doorbell', urgent: false, auto: false,
  peer: { id: 'doorbell:event.front_door_doorbell', kind: 'doorbell', name: 'the front door', room: null },
  door: { place: 'the front door', camera: 'front_door', who: null, by: null },
  started_ms: 1_000_000, answered_ms: null, reason: null, reply: null, ring_seconds: 60, ...over,
});
const withDoor = (door, over = {}) => ring({ door: { ...ring().door, ...door }, ...over });

const flush = () => new Promise((r) => setTimeout(r, 0));
const strip = (text) => text.replace(/[⁦-⁩]/g, '');

/** A page's audio that counts the notes it was asked for. */
function countingAudio() {
  const notes = [];
  class AudioContext {
    constructor() { this.currentTime = 0; this.destination = {}; }
    createOscillator() {
      const osc = { frequency: {}, connect: () => ({ connect() {} }), start() {}, stop() {} };
      notes.push(osc);
      return osc;
    }
    createGain() {
      return { gain: { setValueAtTime() {}, exponentialRampToValueAtTime() {} } };
    }
  }
  return { win: { AudioContext }, notes };
}

describe('the doorbell rings on the glass', () => {
  let ui;
  const cameras = [];
  const renderCamera = (name) => {
    const node = document.createElement('div');
    node.className = 'the-live-picture';
    // The sheet clears `_destroy` once it has run it: the spy is kept here.
    const stopped = vi.fn();
    node._destroy = stopped;
    cameras.push({ name, node, stopped });
    return node;
  };
  const mount = (options = {}) => {
    ui = createIntercom({ api: { intercom: vi.fn().mockResolvedValue({ calls: [], missed: [] }) }, renderCamera, ...options });
    return ui;
  };
  const buttons = () => [...ui.root.querySelectorAll('button')].map((b) => b.textContent);
  afterEach(() => {
    ui?.destroy();
    ui = null;
    cameras.length = 0;
    clearIntercomCall();
    setIntercomOverview({ calls: [], missed: [] });
    vi.useRealTimers();
  });

  it('says who is there, with what Frigate knows and without it', () => {
    expect(strip(doorLine(ring()))).toBe('Someone is at the front door');
    // A person Frigate sees but does not know is still "someone".
    expect(strip(doorLine(withDoor({ who: { names: [], person: true, package: false } })))).toBe('Someone is at the front door');
    expect(strip(doorLine(withDoor({ who: { names: ['Sam'], person: true, package: false } })))).toBe('Sam is at the front door');
    expect(strip(doorLine(withDoor({ who: { names: ['Sam', 'Alex'], person: true, package: false } }))))
      .toBe('Sam and Alex are at the front door');
    expect(doorNote(ring())).toBe('');
    expect(doorNote(withDoor({ who: { names: [], person: false, package: true } }))).toBe('A package is at the door');
    // How it ended, on the screens that did not take it.
    expect(strip(doorLine(withDoor({ by: 'Kitchen' }, { state: 'ended', reason: 'answered_elsewhere' })))).toBe('Kitchen is getting the door');
    expect(strip(doorLine(ring({ state: 'ended', reason: 'answered_elsewhere' })))).toBe('Answered on another screen');
    expect(strip(doorLine(ring({ state: 'ended', reason: 'no_answer' })))).toBe('Missed doorbell at the front door');
    // Dismissed here, or taken back by the house: no line at all.
    expect(doorLine(ring({ state: 'ended', reason: 'declined' }))).toBe('');
    expect(doorLine(ring({ state: 'ended', reason: 'cancelled' }))).toBe('');
    // A call between rooms is not the door's to say.
    expect(doorLine({ ...ring(), mode: 'live' })).toBe('');
  });

  it('rings as a card with the camera at once, one ding-dong, and who is there as Frigate learns it', () => {
    const { win, notes } = countingAudio();
    mount({ win });
    setIntercomCall(ring());
    expect(ui.root.hidden).toBe(false);
    expect(ui.root.classList.contains('is-card')).toBe(true);
    expect(ui.root.classList.contains('is-door')).toBe(true);
    expect(strip(ui.root.textContent)).toContain('Someone is at the front door');
    expect(buttons()).toEqual(["I'll get it", 'Dismiss']);
    // The camera is on the card, started with the ring: nothing waits for a tap.
    expect(cameras.map((c) => c.name)).toEqual(['front_door']);
    expect(ui.root.querySelector('.hd-intercom__door-cam .the-live-picture')).not.toBeNull();
    expect(ui.root.firstChild.classList.contains('hd-intercom__door-cam')).toBe(true);
    expect(notes).toHaveLength(2);
    // Frigate knows the face a few seconds later: the line changes, the
    // camera is not started again, and the door does not ring again.
    setIntercomCall(withDoor({ who: { names: ['Sam'], person: true, package: true } }));
    expect(strip(ui.root.querySelector('.hd-intercom__line').textContent)).toBe('Sam is at the front door');
    expect(ui.root.querySelector('.hd-intercom__door-who').textContent).toBe('A package is at the door');
    expect(cameras).toHaveLength(1);
    expect(notes).toHaveLength(2);
  });

  it("I'll get it takes the door: the camera stays here until Done", async () => {
    const api = {
      intercom: vi.fn().mockResolvedValue({ calls: [], missed: [] }),
      intercomAction: vi.fn().mockResolvedValue(withDoor({ by: 'Kitchen' }, { state: 'ended', reason: 'answered' })),
    };
    mount({ api });
    setIntercomCall(ring());
    ui.root.querySelector('button').click();
    await flush();
    expect(api.intercomAction).toHaveBeenCalledWith('d1', 'answer');
    // Answered here: still the card and its camera, no microphone, one way out.
    expect(ui.root.hidden).toBe(false);
    expect(ui.root.classList.contains('is-door')).toBe(true);
    expect(ui.root.querySelector('.hd-intercom__door-cam')).not.toBeNull();
    expect(cameras).toHaveLength(1);
    expect(ui.root.querySelector('.hd-intercom__door-who').textContent).toBe("You're getting the door");
    expect(buttons()).toEqual(['Done']);
    expect(getIntercom().call.state).toBe('ended');
    ui.root.querySelector('button').click();
    expect(ui.root.hidden).toBe(true);
    // The stream is stopped with the card.
    expect(ui.root.querySelector('.hd-intercom__door-cam')).toBeNull();
    expect(cameras[0].stopped).toHaveBeenCalled();
  });

  it('the camera left up goes by itself after two minutes', () => {
    vi.useFakeTimers();
    mount();
    setIntercomCall(ring());
    setIntercomCall(ring({ state: 'ended', reason: 'answered' }));
    vi.advanceTimersByTime(119_000);
    expect(ui.root.hidden).toBe(false);
    vi.advanceTimersByTime(2_000);
    expect(ui.root.hidden).toBe(true);
    expect(ui.root.querySelector('.hd-intercom__door-cam')).toBeNull();
  });

  it('stops ringing when another screen takes it, and says who has the door', () => {
    vi.useFakeTimers();
    mount();
    setIntercomCall(ring());
    setIntercomCall(withDoor({ by: 'Kitchen' }, { state: 'ended', reason: 'answered_elsewhere' }));
    expect(ui.root.classList.contains('is-card')).toBe(false);
    expect(ui.root.classList.contains('is-door')).toBe(false);
    expect(ui.root.querySelector('.hd-intercom__door-cam')).toBeNull();
    expect(buttons()).toEqual([]);
    expect(strip(ui.root.textContent)).toContain('Kitchen is getting the door');
    vi.advanceTimersByTime(7000);
    expect(ui.root.hidden).toBe(true);
  });

  it('Dismiss takes it off this screen at once, with nothing said', async () => {
    const api = {
      intercom: vi.fn().mockResolvedValue({ calls: [], missed: [] }),
      intercomAction: vi.fn().mockResolvedValue(ring({ state: 'ended', reason: 'declined' })),
    };
    mount({ api });
    setIntercomCall(ring());
    ui.root.querySelectorAll('button')[1].click();
    await flush();
    expect(api.intercomAction).toHaveBeenCalledWith('d1', 'decline');
    expect(ui.root.hidden).toBe(true);
    expect(ui.root.querySelector('.hd-intercom__door-cam')).toBeNull();
    // Not a missed ring: nothing more is asked of the server.
    expect(api.intercom).toHaveBeenCalledTimes(1);
  });

  it('a ring nobody took says so and is a missed call here', async () => {
    const api = { intercom: vi.fn().mockResolvedValue({ calls: [], missed: [] }) };
    mount({ api });
    await flush();
    setIntercomCall(ring());
    setIntercomCall(ring({ state: 'ended', reason: 'no_answer' }));
    expect(strip(ui.root.textContent)).toContain('Missed doorbell at the front door');
    expect(ui.root.querySelector('.hd-intercom__door-cam')).toBeNull();
    // The missed calls are asked for again, once.
    expect(api.intercom).toHaveBeenCalledTimes(2);
  });

  it('rings with the words alone where there is no camera to show', () => {
    mount();
    // No camera found for the doorbell, or a profile that may not see cameras.
    setIntercomCall(withDoor({ camera: '' }));
    expect(ui.root.classList.contains('is-door')).toBe(true);
    expect(cameras).toEqual([]);
    expect(ui.root.querySelector('.hd-intercom__door-cam')).toBeNull();
    expect(buttons()).toEqual(["I'll get it", 'Dismiss']);
  });

  it('a page with no board to draw a camera with still rings', () => {
    // No runtime handed in (and no test camera): the card and its buttons, no picture.
    ui = createIntercom({ api: { intercom: vi.fn().mockResolvedValue({}) } });
    setIntercomCall(ring());
    expect(ui.root.hidden).toBe(false);
    expect(ui.root.querySelector('.hd-intercom__door-cam')).toBeNull();
    expect(strip(ui.root.textContent)).toContain('Someone is at the front door');
  });

  it('a call between rooms is drawn as it always was', () => {
    mount();
    setIntercomCall({ ...ring(), mode: 'live', door: undefined, peer: { id: 'panel:bedside', kind: 'screen', name: 'Bedside' } });
    expect(ui.root.classList.contains('is-door')).toBe(false);
    expect(buttons()).toEqual(['Answer', 'Decline']);
    expect(cameras).toEqual([]);
  });
});

describe('a missed doorbell in the Intercom sheet', () => {
  afterEach(() => { clearIntercomCall(); setIntercomOverview({ calls: [], missed: [] }); });

  const at = new Date(2026, 0, 5, 7, 42).getTime();
  const door = { id: 'doorbell:event.front_door_doorbell', kind: 'doorbell', name: 'the front door', room: null };

  it('is said as the doorbell, with the time', () => {
    expect(strip(missedLine({ from: door, why: 'no_answer', at_ms: at }))).toMatch(/^Doorbell at the front door · .*7.42[^·]*$/);
    expect(strip(missedLine({ from: door, why: 'quiet', at_ms: at }))).toMatch(/^Doorbell at the front door · .* · during quiet hours$/);
  });

  it('is listed with the missed calls, and is not something to call back', async () => {
    const api = {
      // A screen with no microphone: nobody to call, and the doorbell it missed.
      intercom: vi.fn().mockResolvedValue({
        can_call: false, calls: [], rooms: [],
        missed: [{ id: 'm1', from: door, target: door.id, why: 'no_answer', at_ms: at }],
      }),
      intercomCall: vi.fn(),
      intercomMissedSeen: vi.fn().mockResolvedValue({ missed: [] }),
    };
    const sheet = intercomSheet({ live: { api }, showNote: vi.fn(), closeSheet: vi.fn() });
    const [body] = sheet.sections;
    sheet.start();
    await flush();
    const missed = body.querySelector('.hd-intercom-sheet__missed');
    expect(strip(missed.textContent)).toContain('Doorbell at the front door');
    // Its line is not a button; Clear is the only thing to press there.
    expect([...missed.querySelectorAll('button')].map((b) => b.textContent)).toEqual(['Clear']);
    expect(body.textContent).not.toContain('Nobody to call right now');
    missed.querySelector('button').click();
    await flush();
    expect(api.intercomMissedSeen).toHaveBeenCalledTimes(1);
    expect(api.intercomCall).not.toHaveBeenCalled();
  });
});
