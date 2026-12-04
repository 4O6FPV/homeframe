// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { _resetGlass, isRefreshing } from './glass.js';
import { _resetKeyboard, isKeyboardOpen, openKeyboardFor } from './keyboard.js';
import {
  _resetLayers, assertLayers, checkLayers, createLayer, layerHealth, layerOf, layers, layersMoving, SLACK_MS, whenLayersStill,
} from './layer.js';

/** A fake animation: running, `left` ms to go, finished when `end()` is called. */
function anim(left) {
  let end;
  const finished = new Promise((resolve) => { end = resolve; });
  return { playState: 'running', currentTime: 0, effect: { getComputedTiming: () => ({ endTime: left }) }, finished, end: () => end() };
}

describe('the layer primitive (core/layer.js)', () => {
  let host;
  let node;
  beforeEach(() => {
    vi.useFakeTimers();
    globalThis.requestAnimationFrame = (fn) => setTimeout(fn, 16);
    host = document.body.appendChild(document.createElement('div'));
    node = document.createElement('div');
    node.className = 'hd-win__overlay';
    _resetLayers();
    _resetGlass();
  });
  afterEach(() => {
    host.remove();
    _resetKeyboard();
    vi.useRealTimers();
  });

  it('one layer per node: a second createLayer is the same model', () => {
    const a = createLayer(node, { kind: 'page' });
    const b = createLayer(node, { maxMs: 50 });
    expect(b).toBe(a);
    expect(layerOf(node)).toBe(a);
    expect(a.options.maxMs).toBe(50);
    expect(a.options.kind).toBe('page');
  });

  it('shows into its host and commits after its nominal time where there is no animation API', async () => {
    const layer = createLayer(node, { host, maxMs: 300, enterClass: 'is-entering' });
    expect(layer.state).toBe('detached');
    const shown = layer.show();
    expect(node.parentNode).toBe(host);
    expect(layer.state).toBe('entering');
    expect(node.classList.contains('is-entering')).toBe(true);
    vi.advanceTimersByTime(299);
    expect(layer.state).toBe('entering');
    vi.advanceTimersByTime(1);
    expect(layer.state).toBe('shown');
    expect(node.classList.contains('is-entering')).toBe(false);
    await expect(shown).resolves.toEqual({ cancelled: false });
  });

  it('waits for its own animations, raced with their longest + slack; none running commits at once', async () => {
    const layer = createLayer(node, { host, maxMs: 1000 });
    // Nothing running: committed as soon as it is looked at. A node new to the
    // document is looked at once the frame that draws it is drawn, never in the
    // task that put it in: asked there, the browser styled and laid out the
    // whole page to answer (issue 114).
    const look = vi.fn(() => []);
    node.getAnimations = look;
    layer.show();
    expect(look).not.toHaveBeenCalled();
    expect(layer.state).toBe('entering');
    vi.advanceTimersByTime(20);
    expect(look).toHaveBeenCalledTimes(1);
    expect(layer.state).toBe('shown');
    // One running: committed when it finishes.
    const a = anim(150);
    node.getAnimations = () => [a];
    const hidden = layer.hide({ park: true, leaveClass: 'is-closing' });
    expect(layer.state).toBe('leaving');
    a.end();
    await hidden;
    expect(layer.state).toBe('parked');
    // One that never finishes (a dropped transition): its time + slack, never longer.
    const stuck = anim(150);
    node.getAnimations = () => [stuck];
    layer.show();
    vi.advanceTimersByTime(150 + SLACK_MS - 1);
    expect(layer.state).toBe('entering');
    vi.advanceTimersByTime(1);
    expect(layer.state).toBe('shown');
    // An infinite one (a spinner inside) is not waited for.
    node.getAnimations = () => [{ ...anim(0), effect: { getComputedTiming: () => ({ endTime: Infinity }) } }];
    layer.cover();
    layer.uncover();
    layer.hide({ park: true });
    expect(layer.state).toBe('parked');
  });

  it('a superseded op never commits and resolves cancelled (open, close, open inside a fade)', async () => {
    const layer = createLayer(node, { host, maxMs: 170 });
    layer.show({ instant: true });
    const onCommit = vi.fn();
    const closing = layer.hide({ park: true, leaveClass: 'is-closing', onCommit });
    const gen = node._layerGen;
    vi.advanceTimersByTime(80);
    const again = layer.show();
    expect(node._layerGen).toBe(gen + 1);
    await expect(closing).resolves.toEqual({ cancelled: true });
    vi.advanceTimersByTime(500);
    expect(onCommit).not.toHaveBeenCalled();
    expect(layer.state).toBe('shown');
    expect(node.isConnected).toBe(true);
    expect(node.classList.contains('is-closing')).toBe(false);
    expect(node.classList.contains('is-parked')).toBe(false);
    expect(node.hasAttribute('inert')).toBe(false);
    await expect(again).resolves.toEqual({ cancelled: false });
  });

  it('is idempotent: hiding while hiding is the same promise; showing while leaving turns it round', () => {
    const layer = createLayer(node, { host, maxMs: 100 });
    layer.show({ instant: true });
    const one = layer.hide({ remove: true, leaveClass: ['is-leaving', 'is-off'] });
    const two = layer.hide({ remove: true, leaveClass: ['is-leaving', 'is-off'] });
    expect(two).toBe(one);
    const gen = node._layerGen;
    const back = layer.show();
    expect(layer.show()).toBe(back);
    expect(node._layerGen).toBe(gen + 1);
    // Turned round from where it is: its leaving classes are off at once.
    expect(node.classList.contains('is-leaving')).toBe(false);
    expect(node.classList.contains('is-off')).toBe(false);
    vi.advanceTimersByTime(200);
    expect(node.isConnected).toBe(true);
    expect(layer.state).toBe('shown');
    // Shown and shown again: nothing to do.
    const gen2 = node._layerGen;
    layer.show();
    expect(node._layerGen).toBe(gen2);
  });

  it('still (low tier, reduced motion, rest): every op commits in the same task', () => {
    const layer = createLayer(node, { host, still: () => true, maxMs: 300 });
    layer.show({ enterClass: 'is-entering' });
    expect(layer.state).toBe('shown');
    expect(node.classList.contains('is-entering')).toBe(false);
    layer.cover();
    expect(node.classList.contains('is-covered')).toBe(true);
    layer.hide({ remove: true, leaveClass: 'is-closing' });
    expect(node.isConnected).toBe(false);
    expect(layer.state).toBe('detached');
  });

  it('its final state off the glass: transients stripped, inert, focus and keyboard let go, presses cleared, glass redrawn', () => {
    const layer = createLayer(node, { host, maxMs: 100 });
    layer.show({ instant: true });
    const field = document.createElement('input');
    const pressed = document.createElement('button');
    pressed.className = 'is-pressed';
    node.append(field, pressed);
    node.classList.add('is-swap', 'is-entering', 'is-under', 'is-suspended');
    field.focus();
    openKeyboardFor(field);
    expect(isKeyboardOpen()).toBe(true);
    _resetGlass();
    layer.hide({ park: true, leaveClass: 'is-closing' });
    vi.advanceTimersByTime(100);
    expect(layer.state).toBe('parked');
    for (const c of ['is-closing', 'is-swap', 'is-entering', 'is-under', 'is-suspended']) expect(node.classList.contains(c), c).toBe(false);
    expect(node.classList.contains('is-parked')).toBe(true);
    expect(node.hasAttribute('inert')).toBe(true);
    expect(document.activeElement).not.toBe(field);
    expect(isKeyboardOpen()).toBe(false);
    expect(pressed.classList.contains('is-pressed')).toBe(false);
    expect(isRefreshing()).toBe(true);
  });

  it('a swap settles in and takes is-swap off once settled (L1: it replayed on a later display change)', () => {
    const layer = createLayer(node, { host, maxMs: 300 });
    layer.swap({ maxMs: 200 });
    expect(node.classList.contains('is-swap')).toBe(true);
    vi.advanceTimersByTime(200);
    expect(node.classList.contains('is-swap')).toBe(false);
    expect(layer.state).toBe('shown');
  });

  it('covered: out of reach at once, hidden once what covers it has landed; uncovered while held stays inert (L2)', () => {
    const under = createLayer(node, { host, maxMs: 300 });
    under.show({ instant: true });
    const topNode = document.createElement('div');
    const top = createLayer(topNode, { host, maxMs: 280 });
    top.show();
    const onCover = vi.fn();
    under.cover({ until: top, onCover });
    expect(node.classList.contains('is-under')).toBe(true);
    expect(node.hasAttribute('inert')).toBe(true);
    expect(node.classList.contains('is-covered')).toBe(false);
    vi.advanceTimersByTime(280);
    // Told in the task the top landed, not a microtask later.
    expect(node.classList.contains('is-covered')).toBe(true);
    expect(onCover).toHaveBeenCalledTimes(1);
    // A popup holds the stack; Back hands the page under back: still inert under the card.
    under.hold(true);
    under.uncover();
    expect(node.classList.contains('is-under')).toBe(false);
    expect(node.hasAttribute('inert')).toBe(true);
    under.hold(false);
    expect(node.hasAttribute('inert')).toBe(false);
  });

  it('a parked page shown is reachable a frame later, only if nothing covered or held it meanwhile (L2)', () => {
    const layer = createLayer(node, { host, maxMs: 300 });
    layer.park({ host });
    expect(layer.state).toBe('parked');
    layer.show({ from: 'is-off' });
    expect(node.hasAttribute('inert')).toBe(true);
    expect(node.classList.contains('is-off')).toBe(true);
    vi.advanceTimersByTime(16);
    expect(node.classList.contains('is-off')).toBe(false);
    // Held under a card before its frame came: it stays out of reach.
    layer.hold(true);
    vi.advanceTimersByTime(40);
    expect(node.hasAttribute('inert')).toBe(true);
    vi.advanceTimersByTime(400);
    expect(node.hasAttribute('inert')).toBe(true);
    layer.hold(false);
    expect(node.hasAttribute('inert')).toBe(false);
    // Covered before its frame came: the same.
    layer.hide({ park: true, instant: true });
    layer.show();
    layer.cover();
    vi.advanceTimersByTime(100);
    expect(node.hasAttribute('inert')).toBe(true);
  });

  it('the invariant: a stable layer whose DOM disagrees with its model is reported, and thrown where strict', () => {
    const layer = createLayer(node, { host, maxMs: 100 });
    layer.show({ instant: true });
    expect(checkLayers()).toEqual([]);
    node.setAttribute('inert', '');
    node.classList.add('is-closing');
    const bad = checkLayers();
    expect(bad.join(' ')).toMatch(/left on is-closing/);
    expect(bad.join(' ')).toMatch(/inert/);
    expect(() => assertLayers()).toThrow(/layer invariant/);
    expect(globalThis.__hfLayerViolations.length).toBeGreaterThan(0);
    expect(layerHealth().violations).toBeGreaterThan(0);
    node.classList.remove('is-closing');
    layer.hide({ park: true, instant: true });
    expect(checkLayers()).toEqual([]);
    node.removeAttribute('inert');
    expect(checkLayers().join(' ')).toMatch(/parked: not inert/);
    // In flight is not a violation, until it is stuck.
    node.setAttribute('inert', '');
    layer.show();
    expect(checkLayers()).toEqual([]);
    delete globalThis.__hfLayerViolations;
  });

  it('a layer torn down with its host leaves the registry; one removed on its own is a violation', () => {
    const board = host.appendChild(document.createElement('div'));
    const a = createLayer(node, { host: board });
    a.show({ instant: true });
    board.remove();
    expect(checkLayers()).toEqual([]);
    expect(layers()).not.toContain(a);
    const lone = document.createElement('div');
    const b = createLayer(lone, { host });
    b.show({ instant: true });
    lone.remove();
    expect(checkLayers().join(' ')).toMatch(/not in the document/);
  });

  it('a starved event loop never makes an op stuck: its completion is due before its stuck timer', () => {
    const layer = createLayer(node, { host, maxMs: 300 });
    layer.park({ host });
    // A show waiting for a frame that never comes (no animation frames at all).
    globalThis.requestAnimationFrame = () => 0;
    layer.show({ from: 'is-off' });
    // Five seconds at once, as a starved loop would run them: in due order.
    vi.advanceTimersByTime(5000);
    expect(layer.state).toBe('shown');
    expect(layer.stuck).toBe(false);
    expect(checkLayers()).toEqual([]);
  });

  it('detached layers leave the registry', () => {
    const layer = createLayer(node, { host });
    layer.show({ instant: true });
    expect(layers()).toContain(layer);
    layer.detach();
    expect(node.isConnected).toBe(false);
    expect(layers()).not.toContain(layer);
  });

  it('a kept node detached and shown again comes back scrolled where it was left (GLITCH SCROLL-JUMP)', () => {
    const list = node.appendChild(document.createElement('div'));
    const layer = createLayer(node, { host });
    layer.show({ instant: true });
    list.scrollTop = 250;
    node.scrollTop = 30;
    layer.detach();
    // Out of the document a scroll box is gone: what jsdom keeps, a browser does not.
    list.scrollTop = 0;
    node.scrollTop = 0;
    layer.show({ instant: true });
    expect(list.scrollTop).toBe(250);
    expect(node.scrollTop).toBe(30);
    // Read once: a second trip starts from what is there then.
    list.scrollTop = 0;
    layer.hide({ park: true, instant: true });
    layer.show({ instant: true });
    expect(list.scrollTop).toBe(0);
  });

  it('whenLayersStill: at once when nothing moves; after the op in flight (and the busy window) otherwise', () => {
    const now = vi.fn();
    whenLayersStill(now);
    expect(now).toHaveBeenCalledTimes(1);

    const layer = createLayer(node, { host, maxMs: 300 });
    layer.show();
    expect(layersMoving()).toBe(true);
    let busy = true;
    const later = vi.fn();
    whenLayersStill(later, { busy: () => busy });
    vi.advanceTimersByTime(200);
    expect(later).not.toHaveBeenCalled();
    vi.advanceTimersByTime(150); // the show commits (300 ms, no animation API)
    expect(layersMoving()).toBe(false);
    expect(later).not.toHaveBeenCalled(); // the arbiter's window is still open
    busy = false;
    vi.advanceTimersByTime(60);
    expect(later).toHaveBeenCalledTimes(1);

    // Canceled: never. Stuck: at the latest after maxMs.
    layer.hide({ remove: true, maxMs: 5000 });
    const cancelled = vi.fn();
    whenLayersStill(cancelled)();
    const capped = vi.fn();
    whenLayersStill(capped, { maxMs: 1000 });
    vi.advanceTimersByTime(1000);
    expect(capped).toHaveBeenCalledTimes(1);
    vi.advanceTimersByTime(5000);
    expect(cancelled).not.toHaveBeenCalled();
  });

  it('whenLayersStill: the cap is judged on the frames drawn; a starved glass holds it on, at most four times maxMs (issue 94)', () => {
    // The page's clock follows the fake one here; frames at 10 Hz are a renderer starved.
    const now = vi.spyOn(performance, 'now').mockImplementation(() => Date.now());
    globalThis.requestAnimationFrame = (fn) => setTimeout(fn, 100);
    const layer = createLayer(node, { host, maxMs: 20000 });
    layer.show(); // an op that does not land on its own in this test
    const late = vi.fn();
    whenLayersStill(late, { maxMs: 1000 });
    vi.advanceTimersByTime(1000);
    expect(late).not.toHaveBeenCalled(); // ten frames in a second: the slide is still on its way
    // The frames come back at 60 Hz: capped at the next look.
    globalThis.requestAnimationFrame = (fn) => setTimeout(fn, 16);
    vi.advanceTimersByTime(250);
    expect(late).not.toHaveBeenCalled(); // 1.25 s, frames still under a third of 60 Hz overall
    vi.advanceTimersByTime(250);
    expect(late).toHaveBeenCalledTimes(1);

    // Starved for good: four times maxMs at the latest.
    globalThis.requestAnimationFrame = (fn) => setTimeout(fn, 200);
    const starved = vi.fn();
    whenLayersStill(starved, { maxMs: 1000 });
    vi.advanceTimersByTime(3999);
    expect(starved).not.toHaveBeenCalled();
    vi.advanceTimersByTime(260);
    expect(starved).toHaveBeenCalledTimes(1);

    // Frames on time: the cap is maxMs, as on a glass that keeps up.
    globalThis.requestAnimationFrame = (fn) => setTimeout(fn, 16);
    const onTime = vi.fn();
    whenLayersStill(onTime, { maxMs: 1000 });
    vi.advanceTimersByTime(1000);
    expect(onTime).toHaveBeenCalledTimes(1);
    now.mockRestore();
  });
});
