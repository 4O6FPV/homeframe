/**
 * The room rail — the house's own axis, above the board.
 *
 * Apple Home's primary navigation is rooms, and it is the right one: people ask
 * "what is on upstairs", not "what is on page two". Pages are an authoring
 * concept that leaked into the product.
 *
 * The rooms come from Home Assistant's area registry rather than being typed in
 * here, because the house already knows them and a second list would drift from
 * the first the day somebody renames a room. The rail is derived, so it needs no
 * maintenance at all: assign an area in Home Assistant and it appears.
 *
 * Which is also its weakness on this particular house, where 48% of entities and
 * five of eight cameras have no area at all. So "All" is always first and always
 * the default, and a card whose entities have no area is never hidden — it
 * simply shows in every room. Hiding what the registry has not been told about
 * would make the rail *lose* things, and a dashboard that loses the back door
 * lock because nobody tagged it is worse than one with no rail.
 */

import { NAME, el } from '../core/dom.js';

/**
 * The rooms this panel can offer, in the order they should appear.
 *
 * Derived from the entities the panel actually holds, not from the whole house:
 * a kitchen panel showing a "Garage" pill that filters to nothing is worse than
 * not offering it.
 */
export function roomsFrom(registry) {
  const byId = new Map();
  for (const info of Object.values(registry ?? {})) {
    if (!info?.area_id) continue;
    if (!byId.has(info.area_id)) {
      byId.set(info.area_id, { id: info.area_id, name: info.area_name || info.area_id });
    }
  }
  return [...byId.values()].sort((a, b) => a.name.localeCompare(b.name));
}

/**
 * Whether a card belongs in the selected room.
 *
 * True when *any* of its entities is in the room — a card holding the kitchen
 * lights and a hallway lamp is still a kitchen card — and true when none of its
 * entities has an area at all, because an untagged entity is unknown rather
 * than elsewhere.
 */
export function belongsToRoom(entityIds, registry, areaId) {
  if (!areaId) return true;
  const known = entityIds.filter((entityId) => registry?.[entityId]?.area_id);
  if (!known.length) return true;
  return known.some((entityId) => registry[entityId].area_id === areaId);
}

export default {
  type: 'rooms',
  displayName: 'Room rail',
  category: 'system',
  defaultSize: { w: 24, h: 1 },
  minSize: { w: 4, h: 1 },

  configSchema: [
    { key: 'all_label', type: 'text', label: 'Label for everything', default: 'All' },
    // An explicit list wins where a house's areas are messier than its rooms —
    // "Unnamed Room" is a real area on this instance.
    { key: 'area_ids', type: 'entity-list', label: 'Only these rooms (optional)', default: [] },
  ],

  render(ctx) {
    const root = el('div', {
      class: 'hd-rooms',
      attrs: { role: 'tablist', 'aria-label': 'Rooms' },
    });
    root._refs = { signature: null };
    this.update(root, ctx);
    return root;
  },

  update(root, ctx) {
    const wanted = ctx.config?.area_ids ?? [];
    const rooms = roomsFrom(ctx.registry).filter(
      (room) => !wanted.length || wanted.includes(room.id),
    );
    const current = ctx.roomId ?? null;

    // A rail with nothing to offer is not an empty rail, it is no rail: a lone
    // "All" pill is chrome that does nothing.
    root.hidden = rooms.length < 2;

    const signature = `${current}|${rooms.map((room) => room.id).join(',')}`;
    if (signature === root._refs.signature) return;
    root._refs.signature = signature;

    const pill = (id, name) =>
      el('button', {
        class: ['hd-room-pill', id === current ? 'is-current' : null],
        attrs: {
          type: 'button',
          role: 'tab',
          'aria-selected': id === current ? 'true' : 'false',
          'data-room': id ?? '',
          ...NAME,
        },
        text: name,
        on: { click: () => ctx.selectRoom?.(id) },
      });

    root.replaceChildren(
      pill(null, ctx.config?.all_label ?? 'All'),
      ...rooms.map((room) => pill(room.id, room.name)),
    );
  },
};
