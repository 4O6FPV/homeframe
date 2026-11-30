/**
 * The ignore list.
 *
 * Narrow on purpose. It hides an entity from the surfaces that *derive* their
 * own contents, and from nothing else — placing a tile is an explicit statement
 * that you want to see the thing.
 */

import { beforeEach, expect, it, vi } from 'vitest';

import { _resetIgnored, isIgnored, loadIgnored, withoutIgnored } from './ignored.js';

const TESLA = 'media_player.car';

function withList(entityIds) {
  return loadIgnored(() =>
    Promise.resolve({ ok: true, json: () => Promise.resolve({ entity_ids: entityIds }) }),
  );
}

beforeEach(() => {
  _resetIgnored();
});

it('hides nothing before it has loaded', () => {
  expect(isIgnored(TESLA)).toBe(false);
  expect(withoutIgnored({ [TESLA]: {} })).toEqual({ [TESLA]: {} });
});

it('hides what it was told to', async () => {
  await withList([TESLA]);
  expect(isIgnored(TESLA)).toBe(true);
  expect(isIgnored('media_player.kitchen')).toBe(false);
});

it('drops ignored entries from a state map and keeps the rest', async () => {
  await withList([TESLA]);
  expect(withoutIgnored({ [TESLA]: 1, 'media_player.kitchen': 2 })).toEqual({
    'media_player.kitchen': 2,
  });
});

it('returns the same map untouched when nothing is ignored', async () => {
  // The overwhelmingly common case must cost nothing.
  await withList([]);
  const states = { 'light.a': 1 };
  expect(withoutIgnored(states)).toBe(states);
});

it('hides nothing when it cannot reach the server', async () => {
  // Showing everything is the behaviour without this feature.
  await loadIgnored(() => Promise.reject(new Error('offline')));
  expect(isIgnored(TESLA)).toBe(false);
});

it('does not retry on every render after a failure', async () => {
  const fetcher = vi.fn(() => Promise.reject(new Error('offline')));
  await loadIgnored(fetcher);
  await loadIgnored(fetcher);
  expect(fetcher).toHaveBeenCalledTimes(1);
});

it('copes with a missing or empty map', async () => {
  await withList([TESLA]);
  expect(withoutIgnored(undefined)).toEqual({});
  expect(withoutIgnored({})).toEqual({});
});
