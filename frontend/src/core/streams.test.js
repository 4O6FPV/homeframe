/**
 * Stream lifecycle — NFR-3, the M2 exit gate.
 *
 * "concurrent streams capped; off-screen/screensaver streams paused"
 */

import { beforeEach, describe, expect, it, vi } from 'vitest';
import { StreamManager, StreamState } from './streams.js';

/** Captures the IntersectionObserver so tests can drive visibility. */
let observers;

beforeEach(() => {
  observers = [];
  global.IntersectionObserver = class {
    constructor(callback) {
      this.callback = callback;
      this.observed = new Set();
      observers.push(this);
    }
    observe(target) {
      this.observed.add(target);
    }
    unobserve(target) {
      this.observed.delete(target);
    }
    disconnect() {
      this.observed.clear();
    }
    /** Test helper: simulate elements entering/leaving the viewport. */
    trigger(entries) {
      this.callback(entries.map(([target, isIntersecting]) => ({ target, isIntersecting })));
    }
  };
});

function tile() {
  return document.createElement('div');
}

function register(manager, id, element = tile()) {
  const states = [];
  const unregister = manager.register(id, element, (state) => states.push(state));
  return { id, element, states, unregister, get state() { return manager.stateOf(id); } };
}

describe('every consumer is told its state', () => {
  it('exactly once, at registration, whatever that state is', () => {
    // The contract the camera tile depends on: the callback is how a widget
    // learns what it is, so a registration that produces no callback leaves a
    // tile on screen attached to nothing.
    const manager = new StreamManager({ maxConcurrent: 1 });
    const first = register(manager, 'first');
    expect(first.states).toEqual([StreamState.LIVE]);

    // Over the cap is still an answer.
    const second = register(manager, 'second');
    expect(second.states).toEqual([StreamState.LIVE]);
    expect(first.states).toEqual([StreamState.LIVE, StreamState.SNAPSHOT]);
  });
});

describe('concurrent stream cap', () => {
  it('grants live slots up to the cap and snapshots the rest', () => {
    const manager = new StreamManager({ maxConcurrent: 2 });
    const tiles = ['a', 'b', 'c', 'd'].map((id) => register(manager, id));

    expect(manager.liveCount).toBe(2);
    const live = tiles.filter((t) => t.state === StreamState.LIVE);
    const snapshot = tiles.filter((t) => t.state === StreamState.SNAPSHOT);
    expect(live).toHaveLength(2);
    expect(snapshot).toHaveLength(2);
  });

  it('never exceeds the cap however many tiles register', () => {
    const manager = new StreamManager({ maxConcurrent: 3 });
    for (let index = 0; index < 20; index += 1) register(manager, `cam${index}`);
    expect(manager.liveCount).toBe(3);
    expect(manager.consumerCount).toBe(20);
  });

  it('the most recently registered tile wins a contested slot', () => {
    // A tile that just scrolled into view is the one being looked at.
    const manager = new StreamManager({ maxConcurrent: 1 });
    register(manager, 'first');
    const second = register(manager, 'second');
    expect(second.state).toBe(StreamState.LIVE);
    expect(manager.stateOf('first')).toBe(StreamState.SNAPSHOT);
  });

  it('releases a slot to a waiting tile when one unregisters', () => {
    const manager = new StreamManager({ maxConcurrent: 1 });
    const first = register(manager, 'first');
    const second = register(manager, 'second');
    expect(second.state).toBe(StreamState.LIVE);

    second.unregister();
    expect(first.state).toBe(StreamState.LIVE);
    expect(manager.liveCount).toBe(1);
  });

  it('honours a cap change at runtime', () => {
    const manager = new StreamManager({ maxConcurrent: 4 });
    for (const id of ['a', 'b', 'c', 'd']) register(manager, id);
    expect(manager.liveCount).toBe(4);

    manager.setMaxConcurrent(1);
    expect(manager.liveCount).toBe(1);
  });

  it('a cap of zero streams nothing', () => {
    const manager = new StreamManager({ maxConcurrent: 0 });
    const only = register(manager, 'a');
    expect(only.state).toBe(StreamState.SNAPSHOT);
    expect(manager.liveCount).toBe(0);
  });
});

describe('off-screen tiles stop streaming', () => {
  it('an off-screen tile goes idle and frees its slot', () => {
    const manager = new StreamManager({ maxConcurrent: 1 });
    const visible = register(manager, 'visible');
    const other = register(manager, 'other');
    expect(other.state).toBe(StreamState.LIVE);

    // `other` scrolls out of view.
    observers[0].trigger([[other.element, false]]);

    expect(other.state).toBe(StreamState.IDLE);
    expect(visible.state).toBe(StreamState.LIVE);
  });

  it('scrolling back into view resumes it', () => {
    const manager = new StreamManager({ maxConcurrent: 2 });
    const tileA = register(manager, 'a');
    observers[0].trigger([[tileA.element, false]]);
    expect(tileA.state).toBe(StreamState.IDLE);

    observers[0].trigger([[tileA.element, true]]);
    expect(tileA.state).toBe(StreamState.LIVE);
  });

  it('an off-screen tile never counts against the cap', () => {
    const manager = new StreamManager({ maxConcurrent: 2 });
    const tiles = ['a', 'b', 'c', 'd'].map((id) => register(manager, id));
    observers[0].trigger(tiles.slice(0, 2).map((t) => [t.element, false]));

    expect(manager.liveCount).toBe(2);
    expect(tiles[2].state).toBe(StreamState.LIVE);
    expect(tiles[3].state).toBe(StreamState.LIVE);
  });
});

describe('panel asleep (screensaver / blackout)', () => {
  it('stops every stream when the panel sleeps', () => {
    const manager = new StreamManager({ maxConcurrent: 4 });
    const tiles = ['a', 'b', 'c'].map((id) => register(manager, id));
    expect(manager.liveCount).toBe(3);

    manager.setAsleep(true);

    expect(manager.liveCount).toBe(0);
    for (const t of tiles) expect(t.state).toBe(StreamState.IDLE);
  });

  it('resumes on wake', () => {
    const manager = new StreamManager({ maxConcurrent: 2 });
    register(manager, 'a');
    manager.setAsleep(true);
    expect(manager.liveCount).toBe(0);

    manager.setAsleep(false);
    expect(manager.liveCount).toBe(1);
  });

  it('does not even fall back to snapshots while asleep', () => {
    // A Pi decoding into a switched-off backlight is pure waste — and so is
    // polling stills nobody can see.
    const manager = new StreamManager({ maxConcurrent: 1 });
    const tiles = ['a', 'b'].map((id) => register(manager, id));
    manager.setAsleep(true);
    for (const t of tiles) expect(t.state).toBe(StreamState.IDLE);
  });

  it('tells a tile that registers while asleep that it is idle, rather than nothing', () => {
    /* MEASURED on the kitchen wall. Frigate was down for an hour being upgraded
     * 0.16 -> 0.17; the camera tile's bootstrap retry finally resolved, and
     * landed on a panel with the screensaver up. The consumer was seeded
     * `StreamState.IDLE`, `_rebalance` computed IDLE, and `next !== state` was
     * false — so `onStateChange` was never called at all.
     *
     * The tile ended up with `data-stream-id` present and `data-stream-state`
     * ABSENT: registered, and never told what it was. No snapshot request in
     * forty seconds, no transport, and nothing in the product able to recover
     * it short of the page reload that eventually did.
     *
     * A consumer is TOLD its state; it is not merely notified when the state
     * changes from a value it was never given. */
    const manager = new StreamManager({ maxConcurrent: 2 });
    manager.setAsleep(true);

    const late = register(manager, 'late');

    expect(late.states).toEqual([StreamState.IDLE]);
    expect(late.state).toBe(StreamState.IDLE);
  });

  it('and the wake still reaches it, because idle -> snapshot is a real change', () => {
    const manager = new StreamManager({ maxConcurrent: 1 });
    manager.setAsleep(true);
    const late = register(manager, 'late');

    manager.setAsleep(false);

    expect(late.states).toEqual([StreamState.IDLE, StreamState.LIVE]);
  });

  it('follows document visibility', () => {
    const doc = {
      hidden: false,
      _handlers: {},
      addEventListener(type, handler) {
        this._handlers[type] = handler;
      },
      removeEventListener() {},
    };
    const manager = new StreamManager({ maxConcurrent: 2, doc });
    register(manager, 'a');
    expect(manager.liveCount).toBe(1);

    doc.hidden = true;
    doc._handlers.visibilitychange();
    expect(manager.liveCount).toBe(0);

    doc.hidden = false;
    doc._handlers.visibilitychange();
    expect(manager.liveCount).toBe(1);
  });
});

describe('explicit live intent', () => {
  it('a tile that gives up live drops to snapshots', () => {
    const manager = new StreamManager({ maxConcurrent: 2 });
    const tileA = register(manager, 'a');
    manager.setWantsLive('a', false);
    expect(tileA.state).toBe(StreamState.SNAPSHOT);
  });

  it('a NEW request promotes above older ones', () => {
    // The tile you just tapped is the one you are looking at. On a real board
    // a small tile sits at `wantsLive: false` (below `live_min_width`), so
    // expanding it is a genuine change of intent — which is what earns the
    // slot.
    const manager = new StreamManager({ maxConcurrent: 1 });
    const first = register(manager, 'first');
    register(manager, 'second');
    manager.setWantsLive('first', false);
    expect(first.state).toBe(StreamState.SNAPSHOT);

    manager.setWantsLive('first', true);
    expect(first.state).toBe(StreamState.LIVE);
  });

  it('re-asserting an intent it already holds does not steal the slot back', () => {
    /* USER-REPORTED: "the feed was super stutter back and forth — there is some
     * core issue." There was, and this is it.
     *
     * `requestedAt` was bumped on every call with `wantsLive: true`, including
     * a tile merely repeating an intent it already had. `_rebalance` sorts
     * newest-first, so every re-assert won — and with one slot and two eligible
     * tiles they ping-pong it forever, each swap flipping that tile between its
     * poster and its live video. Anything re-asking on a tick feeds it. */
    const manager = new StreamManager({ maxConcurrent: 1 });
    const first = register(manager, 'first');
    const second = register(manager, 'second');
    expect(second.state).toBe(StreamState.LIVE);

    for (let i = 0; i < 10; i += 1) {
      manager.setWantsLive('first', true);
      manager.setWantsLive('second', true);
    }

    // Whoever holds it keeps it. Ten rounds of re-asserting move nothing.
    expect(second.state).toBe(StreamState.LIVE);
    expect(first.state).toBe(StreamState.SNAPSHOT);
  });

  it('a re-assert produces no state changes at all, so nothing repaints', () => {
    // The churn is the visible symptom: every swap is a stopLive() then a
    // startLive() on hardware that can only decode one. Counting the callbacks
    // is counting the flickers.
    const manager = new StreamManager({ maxConcurrent: 1 });
    const first = register(manager, 'first');
    const second = register(manager, 'second');
    const before = [first.states.length, second.states.length];

    for (let i = 0; i < 20; i += 1) {
      manager.setWantsLive('first', true);
      manager.setWantsLive('second', true);
    }

    expect([first.states.length, second.states.length]).toEqual(before);
  });
});

describe('robustness', () => {
  it('a throwing consumer does not stop the others updating', () => {
    const manager = new StreamManager({ maxConcurrent: 4 });
    vi.spyOn(console, 'error').mockImplementation(() => {});
    manager.register('bad', tile(), () => {
      throw new Error('boom');
    });
    const good = register(manager, 'good');
    expect(good.state).toBe(StreamState.LIVE);
  });

  it('unregistering an unknown id is a no-op', () => {
    const manager = new StreamManager();
    expect(() => manager.unregister('nope')).not.toThrow();
  });

  it('works without IntersectionObserver, capping only', () => {
    delete global.IntersectionObserver;
    const manager = new StreamManager({ maxConcurrent: 2 });
    for (const id of ['a', 'b', 'c']) register(manager, id);
    // Degrades to "cap only" rather than "nothing ever streams".
    expect(manager.liveCount).toBe(2);
  });

  it('destroy releases everything', () => {
    const manager = new StreamManager({ maxConcurrent: 2 });
    register(manager, 'a');
    manager.destroy();
    expect(manager.consumerCount).toBe(0);
  });
});

describe('the stream budget comes from the panel, not a constant', () => {
  /**
   * `DEFAULT_MAX_CONCURRENT` is a guess that has to be wrong for somebody: four
   * simultaneous streams is generous on a Pi 5 and more than the desk's Pi 3 can
   * decode while still answering touches. The server knows which board this is,
   * so it sends the number — one table rather than a constant on every panel.
   */
  it('takes the cap from the served capabilities', () => {
    const manager = new StreamManager();
    manager.applyCapabilities({ max_live_streams: 1, live_streams: true });
    expect(manager.maxConcurrent).toBe(1);
    expect(manager.liveAllowed).toBe(true);
  });

  it('can be told this board may not stream at all', () => {
    // Not "no cameras" — no *streams*, which is a very different and much
    // cheaper thing. A tile still shows refreshing stills.
    const manager = new StreamManager();
    manager.applyCapabilities({ max_live_streams: 0, live_streams: false });
    expect(manager.liveAllowed).toBe(false);
  });

  it('live_streams: false actually stops live, not merely records the opinion', () => {
    // `liveAllowed` was stored by applyCapabilities and read by nothing —
    // only the cap limited grants, so a board forbidden to stream kept
    // decoding under a cap it never hit. Forbidden means snapshots.
    const manager = new StreamManager({ maxConcurrent: 4 });
    const tiles = ['a', 'b'].map((id) => register(manager, id));
    expect(manager.liveCount).toBe(2);

    manager.applyCapabilities({ live_streams: false });
    expect(manager.liveCount).toBe(0);
    for (const t of tiles) expect(t.state).toBe(StreamState.SNAPSHOT);

    // And the demotion is not one-way: a reassigned profile can hand the
    // board its streams back without a reload.
    manager.applyCapabilities({ live_streams: true });
    expect(manager.liveCount).toBe(2);
  });

  it('ignores a partial or absent payload rather than zeroing the budget', () => {
    // A panel talking to an older server gets no capabilities at all, and a cap
    // of zero would silently kill every camera on it.
    const manager = new StreamManager();
    const before = manager.maxConcurrent;
    manager.applyCapabilities({});
    manager.applyCapabilities(undefined);
    manager.applyCapabilities({ max_live_streams: null });
    expect(manager.maxConcurrent).toBe(before);
    expect(manager.liveAllowed).toBe(true);
  });

  it('applies a new cap live, because a panel can be reassigned', () => {
    const manager = new StreamManager();
    manager.applyCapabilities({ max_live_streams: 6 });
    expect(manager.maxConcurrent).toBe(6);
    manager.applyCapabilities({ max_live_streams: 1 });
    expect(manager.maxConcurrent).toBe(1);
  });
});
