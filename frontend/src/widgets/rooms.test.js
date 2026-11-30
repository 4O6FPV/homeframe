/**
 * The room rail.
 *
 * The rule that matters most on this house is the one about *untagged*
 * entities. Forty-eight per cent of them have no area, and a rail that hid what
 * the registry had not been told about would lose the back door lock because
 * nobody tagged it — which is worse than having no rail at all.
 */

import { describe, expect, it, vi } from 'vitest';

import widget, { belongsToRoom, roomsFrom } from './rooms.js';

const REGISTRY = {
  'light.kitchen': { area_id: 'kitchen', area_name: 'Kitchen' },
  'light.kitchen_2': { area_id: 'kitchen', area_name: 'Kitchen' },
  'cover.living': { area_id: 'living', area_name: 'Living Room' },
  'lock.back_door': {},
};

function ctx(overrides = {}) {
  return {
    config: {},
    registry: REGISTRY,
    roomId: null,
    selectRoom: vi.fn(),
    states: {},
    ...overrides,
  };
}

const pills = (root) => [...root.querySelectorAll('.hd-room-pill')].map((n) => n.textContent);

describe('finding the rooms', () => {
  it('takes them from the registry, not from a list somebody typed', () => {
    // The house already knows its rooms, and a second list drifts from the
    // first the day somebody renames one.
    expect(roomsFrom(REGISTRY).map((room) => room.name)).toEqual(['Kitchen', 'Living Room']);
  });

  it('names each room once however many entities are in it', () => {
    expect(roomsFrom(REGISTRY)).toHaveLength(2);
  });

  it('falls back to the id for an area with no name', () => {
    expect(roomsFrom({ 'light.a': { area_id: 'attic' } })[0].name).toBe('attic');
  });

  it('offers nothing when nothing has an area', () => {
    expect(roomsFrom({ 'light.a': {} })).toEqual([]);
    expect(roomsFrom(undefined)).toEqual([]);
  });
});

describe('deciding what a room contains', () => {
  it('shows everything when no room is selected', () => {
    expect(belongsToRoom(['light.kitchen'], REGISTRY, null)).toBe(true);
  });

  it('keeps a card whose entity is in the room', () => {
    expect(belongsToRoom(['light.kitchen'], REGISTRY, 'kitchen')).toBe(true);
    expect(belongsToRoom(['cover.living'], REGISTRY, 'kitchen')).toBe(false);
  });

  it('keeps a card that spans rooms', () => {
    // A card holding the kitchen lights and a hallway lamp is still a kitchen
    // card, and hiding it from the kitchen would be surprising.
    expect(belongsToRoom(['light.kitchen', 'cover.living'], REGISTRY, 'kitchen')).toBe(true);
    expect(belongsToRoom(['light.kitchen', 'cover.living'], REGISTRY, 'living')).toBe(true);
  });

  it('never hides a card whose entities have no area', () => {
    // The important one. An untagged entity is *unknown*, not elsewhere, and a
    // dashboard that loses the back door lock because nobody tagged it is worse
    // than one with no rail.
    expect(belongsToRoom(['lock.back_door'], REGISTRY, 'kitchen')).toBe(true);
    expect(belongsToRoom(['lock.back_door'], REGISTRY, 'living')).toBe(true);
  });

  it('treats a card with no entities at all as everywhere', () => {
    expect(belongsToRoom([], REGISTRY, 'kitchen')).toBe(true);
  });

  it('ignores an entity the registry has never heard of', () => {
    expect(belongsToRoom(['light.ghost'], REGISTRY, 'kitchen')).toBe(true);
  });
});

describe('the rail', () => {
  it('always offers everything, first', () => {
    const root = widget.render(ctx());
    expect(pills(root)[0]).toBe('All');
  });

  it('names each room after it', () => {
    expect(pills(widget.render(ctx()))).toEqual(['All', 'Kitchen', 'Living Room']);
  });

  it('marks the room in view', () => {
    const root = widget.render(ctx({ roomId: 'kitchen' }));
    const current = root.querySelector('.hd-room-pill.is-current');
    expect(current.textContent).toBe('Kitchen');
    expect(current.getAttribute('aria-selected')).toBe('true');
  });

  it('asks for the room when one is pressed', () => {
    const c = ctx();
    const root = widget.render(c);
    root.querySelector('[data-room="kitchen"]').click();
    expect(c.selectRoom).toHaveBeenCalledWith('kitchen');
  });

  it('asks for the whole house when All is pressed', () => {
    const c = ctx({ roomId: 'kitchen' });
    const root = widget.render(c);
    root.querySelector('[data-room=""]').click();
    expect(c.selectRoom).toHaveBeenCalledWith(null);
  });

  it('hides itself rather than showing a lone All', () => {
    // A rail with nothing to offer is not an empty rail, it is no rail.
    const root = widget.render(ctx({ registry: { 'light.a': {} } }));
    expect(root.hidden).toBe(true);
  });

  it('shows only the rooms it was told to, where a house has messy areas', () => {
    // "Unnamed Room" is a real area on this instance.
    const root = widget.render(ctx({ config: { area_ids: ['kitchen'] } }));
    expect(pills(root)).toEqual(['All', 'Kitchen']);
  });

  it('lets the everything label be renamed', () => {
    expect(pills(widget.render(ctx({ config: { all_label: 'Whole house' } })))[0]).toBe(
      'Whole house',
    );
  });

  it('does not rebuild when nothing about it changed', () => {
    const c = ctx();
    const root = widget.render(c);
    const first = root.querySelector('.hd-room-pill');
    widget.update(root, c);
    expect(root.querySelector('.hd-room-pill')).toBe(first);
  });

  it('rebuilds when the room changes', () => {
    const c = ctx();
    const root = widget.render(c);
    widget.update(root, { ...c, roomId: 'kitchen' });
    expect(root.querySelector('.hd-room-pill.is-current').textContent).toBe('Kitchen');
  });
});
