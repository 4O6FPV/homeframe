import { afterEach, describe, expect, it, vi } from 'vitest';

import { clearIntercomCall, getIntercom, setIntercomCall, setIntercomOverview } from '../core/intercom.js';
import { lazyPart } from '../core/lazy.js';
import { intercomPart, RETRY_MS, wireIntercom } from './intercom-boot.js';
import * as intercomModule from './intercom.js';

const call = (over = {}) => ({
  id: 'c1', role: 'callee', state: 'ringing', mode: 'live', urgent: false, auto: false,
  peer: { id: 'panel:bedside', kind: 'screen', name: 'Bedside', room: 'bedroom' },
  started_ms: 1_000_000, answered_ms: null, reason: null, reply: null, ...over,
});

const flush = () => new Promise((r) => setTimeout(r, 0));
const overview = () => ({ can_call: true, audio: 'native', rooms: [], calls: [], missed: [] });

/** A part whose chunk arrives when the test says so. */
function slowPart() {
  let arrive;
  let fail;
  const load = vi.fn(() => new Promise((resolve, reject) => { arrive = resolve; fail = reject; }));
  return { part: lazyPart('intercom (test)', load), load, arrive: () => arrive(intercomModule), fail: () => fail(new Error('offline')) };
}

describe('the intercom, loaded on demand', () => {
  let wired;
  afterEach(() => {
    wired?.destroy();
    wired = null;
    clearIntercomCall();
    setIntercomOverview({ calls: [], missed: [] });
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  const buttons = () => [...wired.root.querySelectorAll('button')].map((b) => b.textContent);

  it('at start-up asks who may call and mounts nothing: no card, no chunk asked for', async () => {
    const api = { intercom: vi.fn().mockResolvedValue(overview()) };
    const slow = slowPart();
    wired = wireIntercom({ api, part: slow.part });
    await flush();
    expect(api.intercom).toHaveBeenCalledTimes(1);
    expect(getIntercom().canCall).toBe(true);
    expect(wired.root).toBeNull();
    expect(slow.load).not.toHaveBeenCalled();
    expect(document.querySelector('.hd-intercom')).toBeNull();
  });

  it('asks again at once when the server says this screen\'s intercom changed', async () => {
    const api = { intercom: vi.fn().mockResolvedValueOnce({ ...overview(), can_call: false }).mockResolvedValue(overview()) };
    wired = wireIntercom({ api, part: slowPart().part });
    await flush();
    expect(getIntercom().canCall).toBe(false);
    wired.heard({ type: 'intercom', refresh: true });
    await flush();
    expect(api.intercom).toHaveBeenCalledTimes(2);
    expect(getIntercom().canCall).toBe(true);
    expect(getIntercom().call).toBeNull();
    // A call's news goes where it always did.
    wired.heard({ type: 'intercom', call: call() });
    expect(getIntercom().call?.id).toBe('c1');
  });

  it('a ring that beats the chunk still rings: fetched then, and painted as the call stands', async () => {
    const api = { intercom: vi.fn().mockResolvedValue(overview()) };
    const slow = slowPart();
    wired = wireIntercom({ api, part: slow.part });
    setIntercomCall(call());
    expect(slow.load).toHaveBeenCalledTimes(1);
    expect(wired.root).toBeNull();
    // More word of the same call while it loads asks for the chunk once.
    setIntercomCall(call({ urgent: true }));
    expect(slow.load).toHaveBeenCalledTimes(1);
    slow.arrive();
    await flush();
    expect(wired.root.hidden).toBe(false);
    expect(wired.root.classList.contains('is-card')).toBe(true);
    expect(wired.root.dataset.state).toBe('ringing');
    expect(buttons()).toEqual(['Answer', 'Decline']);
    // Mounted by the boot half: it does not ask the server a second time.
    expect(api.intercom).toHaveBeenCalledTimes(1);
    // And it follows the call from here on.
    setIntercomCall(call({ state: 'live', answered_ms: Date.now() }));
    expect(buttons()).toEqual(['Hang up']);
  });

  it('a call another screen answered while the chunk loaded arrives as its quiet line, not a ring', async () => {
    const slow = slowPart();
    wired = wireIntercom({ api: { intercom: () => Promise.resolve(overview()) }, part: slow.part });
    setIntercomCall(call());
    setIntercomCall(call({ state: 'ended', reason: 'answered_elsewhere' }));
    slow.arrive();
    await flush();
    expect(wired.root.dataset.state).toBe('ended');
    expect(wired.root.classList.contains('is-card')).toBe(false);
    expect(buttons()).toEqual([]);
  });

  it('with the chunk already in memory (fetched ahead), the ring card is there at once', () => {
    const part = { loaded: intercomModule, load: vi.fn() };
    wired = wireIntercom({ api: { intercom: () => Promise.resolve(overview()) }, part });
    expect(wired.root).toBeNull();
    setIntercomCall(call());
    expect(part.load).not.toHaveBeenCalled();
    expect(buttons()).toEqual(['Answer', 'Decline']);
  });

  it('a call already in flight when the page starts is mounted too', () => {
    setIntercomCall(call({ role: 'caller' }));
    const part = { loaded: intercomModule, load: vi.fn() };
    wired = wireIntercom({ api: { intercom: () => Promise.resolve(overview()) }, part });
    expect(buttons()).toEqual(['Hang up']);
  });

  it('a chunk that fails to load is fetched again while the call still rings', async () => {
    vi.useFakeTimers();
    vi.spyOn(console, 'error').mockImplementation(() => {});
    const load = vi.fn()
      .mockImplementationOnce(() => Promise.reject(new Error('offline')))
      .mockImplementation(() => Promise.resolve(intercomModule));
    const part = lazyPart('intercom (flaky)', load);
    wired = wireIntercom({ api: { intercom: () => Promise.resolve(overview()) }, part });
    setIntercomCall(call());
    await vi.advanceTimersByTimeAsync(0);
    expect(wired.root).toBeNull();
    expect(load).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(RETRY_MS);
    await vi.advanceTimersByTimeAsync(0);
    expect(load).toHaveBeenCalledTimes(2);
    expect(buttons()).toEqual(['Answer', 'Decline']);
  });

  it('is the real part: runtime/intercom.js, with createIntercom', async () => {
    expect(intercomPart.name).toBe('intercom');
    const module = await intercomPart.load();
    expect(module.createIntercom).toBe(intercomModule.createIntercom);
  });
});
