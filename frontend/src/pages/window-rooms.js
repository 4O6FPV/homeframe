/**
 * The window's room sheets (pages/window.js): every light with its switch and
 * level, the scenes, every blind with its position; a room of the house menu
 * with its fans, TV, speaker and readings; and heating and cooling.
 */

import { el, setText } from '../core/dom.js';
import { brightnessToPercent, friendlyName, isolate } from '../core/format.js';
import { t } from '../core/i18n.js';
import { dimTargets, gestureTargets } from '../core/levels.js';
import { createSlider } from '../core/slider.js';
import { idsOf } from './window-common.js';
import { chip, chips, label as caption, optimistic, row, rowLevel, rowName, rowOpen, rows, section as partSection, switchButton } from './window-parts.js';
import { isDoorCover as isDoorCoverOf } from './window-sheets.js';
import { tileValue } from './window-tiles.js';

/** A member Home Assistant cannot reach, in the household's words. */
const NOT_RESPONDING = 'Not responding';

/** The room-sheet part of a window face: `w` is the face's shared state (pages/window.js). */
export function installRooms(w) {
  const { config, root } = w;

  /* --- the room sheet -------------------------------------------------- */

  // "Kitchen Lights" reads "Lights" in a kitchen section, but on the phone, where a
  // section holds every room's lights, stripping left four rows called "Lights"
  // (2026-10-28): the room comes off only when every member in the section shares it.
  const ROOM_PREFIX = /^(Kitchen|Bedroom|Office|Living Room)\s+/i;
  function sharedRoom(ids) {
    const rooms = ids.map((id) => (friendlyName(w.live.states?.[id], {}, id).match(ROOM_PREFIX)?.[1] ?? '').toLowerCase());
    return rooms.length && rooms[0] && rooms.every((r) => r === rooms[0]);
  }

  function memberRow(id, domain, stripRoom = true, back = openSheet) {
    const name = rowName();
    const level = rowLevel();
    const meter = el('i');
    const hold = optimistic();
    let paintNow = () => {};
    const control = domain === 'light'
      ? switchButton(friendlyName(w.live.states?.[id], {}, id), () => {
          hold.press(!hold.shown(w.live.states?.[id]?.state === 'on'));
          paintNow();
          w.live.callService?.('light', 'toggle', { target: { entity_id: id } });
        })
      : el('span', { class: 'hd-win__meter', children: [meter] });
    // The name opens the member's own sheet, for what the room sheet leaves out (color, tilt).
    // The member's own sheet, in the window; Back returns to the room.
    const open = rowOpen([name, level], () => w.openEntity(id, { back }));
    const line = row([open, control], [`hd-win__row--${domain}`]);
    paintNow = () => paint(w.live.states);
    function paint(states) {
        const st = states?.[id];
        // A group reads as what it is: "Living Room Light Group" was a row called
        // "Light Group" on the tablet (2026-10-28).
        const isGroup = Array.isArray(st?.attributes?.entity_id);
        const full = friendlyName(st, {}, id);
        const own = stripRoom ? full.replace(ROOM_PREFIX, '') : full.replace(/\s+light\s+group$/i, ' Lights');
        setText(name, isGroup && /^(light\s+)?group$/i.test(own) ? (domain === 'light' ? 'All lights' : 'All blinds') : own);
        // A device Home Assistant cannot reach is said to be so, never "Off"
        // or "0%" (UI-STANDARDS ERR-9): the bedroom's fan light read "Off" and
        // its switch flipped on and back for nothing (2026-11-27).
        const lost = Boolean(st) && (st.state === 'unavailable' || st.state === 'unknown');
        line.classList.toggle('is-unavailable', lost);
        if (domain === 'light') control.disabled = lost;
        if (lost) {
          setText(level, NOT_RESPONDING);
          if (domain === 'light') control.classList.remove('is-on');
          return;
        }
        if (domain === 'light') {
          const real = st?.state === 'on';
          const on = hold.shown(real);
          setText(level, on ? (real ? `${brightnessToPercent(st.attributes?.brightness) || 100}%` : 'On') : 'Off');
          control.classList.toggle('is-on', on);
        } else {
          const pos = Number(st?.attributes?.current_position ?? (st?.state === 'open' ? 100 : 0));
          setText(level, `${Math.round(pos)}%`);
          if (meter.style.width !== `${pos}%`) meter.style.width = `${pos}%`;
        }
    }
    return { line, paint };
  }

  /** A garage door or gate: a door (two taps to open), never one of the blinds. */
  const isDoorCover = (id) => isDoorCoverOf(w.live.states, id);
  const tileIds = (tile) => tile.entities ?? (tile.entity ? [tile.entity] : []);

  function section(tile, domain, back = openSheet) {
    // The phone's Garage tile made a blinds section of the garage door: a position
    // slider and a one-tap "Open all" that opened it (2026-10-28).
    const ids = tileIds(tile).filter((id) => domain !== 'cover' || !isDoorCover(id));
    const strip = sharedRoom(ids);
    const members = ids.map((id) => memberRow(id, domain, strip, back));
    const lit = gestureTargets(() => dimTargets(ids, w.live.states));
    const master = createSlider({
      value: 0,
      label: tile.label ?? (domain === 'light' ? 'Lights' : 'Blinds'),
      onCommit: (value) => {
        if (domain === 'light') {
          // Dims the lights that are on; never lights the ones that are off.
          w.live.callService?.('light', 'turn_on', { target: { entity_id: lit() }, serviceData: { brightness_pct: value } });
        } else {
          w.live.callService?.('cover', 'set_cover_position', { target: { entity_id: ids }, serviceData: { position: value } });
        }
      },
    });
    master.root.classList.add('hd-win__master', `hd-win__master--${domain}`);
    const buttons = domain === 'light'
      ? [
          // A room of the house menu brings its own scenes; a panel's tiles are its room's.
          ...(tile.scenes ?? config.scenes ?? []).map((scene) => chip(scene.label ?? scene.entity,
            () => w.live.callService?.('scene', 'turn_on', { target: { entity_id: scene.entity } }))),
          chip('All off', () => w.live.callService?.('light', 'turn_off', { target: { entity_id: ids } }), { solid: true }),
        ]
      : [
          chip('Open all', () => w.live.callService?.('cover', 'open_cover', { target: { entity_id: ids } })),
          chip('Close all', () => w.live.callService?.('cover', 'close_cover', { target: { entity_id: ids } })),
        ];
    const root = partSection({
      title: tile.label ?? '',
      icon: domain === 'light' ? 'light' : 'cover',
      domain,
      children: [master.root, rows(members.map((r) => r.line)), chips(buttons)],
    });
    return {
      root,
      paint(states) {
        members.forEach((r) => r.paint(states));
        // By the section's domain, not the tile's kind: a Rooms section is built from a room,
        // not a tile, and its bar sat empty with the lights at 24% (uicrawl, 2026-10-29).
        if (domain === 'light') master.setValue(tileValue({ ...tile, kind: 'light' }, states).bar ?? 0);
        else {
          const list = ids.map((id) => Number(states?.[id]?.attributes?.current_position ?? 0));
          master.setValue(list.length ? Math.round(list.reduce((a, b) => a + b, 0) / list.length) : 0);
        }
      },
    };
  }

  /** The room's lights and blinds, from a light or blind tile. A page, not a
   *  sheet: every row opens that light's own controls, a second level, and a
   *  room of six lights and three blinds is more than a card holds at a
   *  finger's row height (docs/UI-QUALITY.md §6). Back from a light is here. */
  function openSheet() {
    // The tiles on the glass now: off the dock the tablet shows the house's, and its
    // light and blind tiles opened the room's sheet instead (review, 2026-10-29).
    const shown = root.classList.contains('is-handheld') ? (config.handheld?.tiles ?? []) : (config.tiles ?? []);
    const lights = shown.filter((t) => t.kind === 'light').map((t) => section(t, 'light'));
    const covers = shown
      .filter((t) => t.kind === 'cover' && tileIds(t).some((id) => !isDoorCover(id)))
      .map((t) => section(t, 'cover'));
    const sections = [...lights, ...covers];
    const { overlay } = w.frame({ children: sections.map((x) => x.root), split: sections.length > 1,
      label: t('window.sheet.lights') });
    w.present(overlay, { paint: (states) => sections.forEach((x) => x.paint(states)), route: 'room', page: true, house: true });
  }

  const houseClimate = () => idsOf(config.climate) ?? w.allOf('climate');
  const houseRooms = () => (Array.isArray(config.rooms) ? config.rooms : []);
  const isTemperature = (id, s) => /°|temp/i.test(`${s?.attributes?.unit_of_measurement ?? ''} ${s?.attributes?.device_class ?? ''}`)
    || /temperature/.test(id);

  /** A sheet row whose name opens that thing's own sheet: a thermostat, a fan, a TV. */
  function openRow(id, read, open, labelText = null) {
    const name = rowName();
    const level = rowLevel();
    const line = row([rowOpen([name, level], open)], ['hd-win__row--solo']);
    const paint = (states) => {
      const st = states?.[id];
      setText(name, labelText ?? friendlyName(st, {}, id));
      setText(level, st && st.state !== 'unavailable' && st.state !== 'unknown' ? read(st) : '—');
    };
    return { line, paint };
  }

  /** A reading, not a control: a room's temperature, whether anyone is in it. */
  // A room's reading by what it measures: "Living Room Sensor Temperature" in the
  // living room is its temperature.
  const READING = { temperature: 'Temperature', occupancy: 'Presence', presence: 'Presence', motion: 'Motion',
    illuminance: 'Light level', humidity: 'Humidity' };
  function readingRow(id, labelText = null) {
    const name = rowName();
    const level = rowLevel();
    const line = row([name, level], ['hd-win__row--solo']);
    const paint = (states) => {
      const st = states?.[id];
      setText(name, labelText ?? READING[st?.attributes?.device_class] ?? friendlyName(st, {}, id));
      const unit = st?.attributes?.unit_of_measurement ?? '';
      const num = Number(st?.state);
      setText(level, !st || st.state === 'unavailable' || st.state === 'unknown' ? '—'
        : st.attributes?.device_class === 'occupancy' || st.attributes?.device_class === 'presence' || st.attributes?.device_class === 'motion'
          ? (st.state === 'on' ? 'Somebody here' : 'Nobody')
          : Number.isFinite(num) ? `${Math.round(num)}${unit === '%' || unit.startsWith('°') ? '' : ' '}${unit}`.trim() : st.state);
    };
    return { line, paint };
  }

  /** Heating and cooling: every thermostat (its own sheet a tap away), then how
   *  warm each room is. The old boards' House pages had the main floor's and the
   *  kitchen's window unit; the window had one, on the bedroom wall (2026-10-29). */
  function openClimate(back = w.openHouse) {
    const again = () => openClimate(back);
    const units = houseClimate().map((id) => openRow(id, (st) => {
      const a = st.attributes ?? {};
      const mode = st.state === 'off' ? 'Off' : st.state.replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase());
      const set = st.state !== 'off' && a.temperature !== undefined && a.temperature !== null ? ` to ${Math.round(a.temperature)}°` : '';
      const now = a.current_temperature !== undefined && a.current_temperature !== null ? ` · now ${Math.round(a.current_temperature)}°` : '';
      return `${mode}${set}${now}`;
    }, () => w.openEntity(id, { back: again })));
    const temps = houseRooms().flatMap((r) => (r.sensors ?? [])
      .filter((id) => isTemperature(id, w.live.states?.[id]))
      .map((id) => readingRow(id, r.label)));
    const parts = [rows(units.map((u) => u.line))];
    if (temps.length) parts.push(caption('Rooms'), rows(temps.map((t) => t.line)));
    const lines = [...units, ...temps];
    w.openBuilt({
      title: 'Heating & cooling',
      icon: 'climate',
      wide: true,
      sections: parts,
      paint: (states) => lines.forEach((l) => l.paint(states)),
    }, { back, route: 'climate', page: true, house: true });
  }

  function openRoom(room, back) {
    const again = () => openRoom(room, back);
    const parts = [];
    if (room.lights?.length) parts.push(section({ label: `${isolate(room.label)} lights`, entities: room.lights, scenes: room.scenes ?? [] }, 'light', again));
    if (room.covers?.length) parts.push(section({ label: 'Blinds', entities: room.covers }, 'cover', again));
    const extra = [
      ...(room.fans ?? []).map((id) => openRow(id, (st) => (st.state === 'on'
        ? `On${st.attributes?.preset_mode ? ` · ${st.attributes.preset_mode}` : ''}` : 'Off'), () => w.openEntity(id, { back: again }))),
      ...(room.media ?? []).map((m) => openRow(m.entity, (st) => st.state.replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase()),
        // A house speaker opens its music sheet; a TV (with its remote, or a set's own player) its TV sheet.
        () => (m.tv_room || !w.speakers().includes(m.entity)
          ? w.openEntity(m.entity, { back: again, room: m.tv_room ?? null })
          : w.openMedia(m.entity, again)), m.label ?? null)),
      ...(room.sensors ?? []).map((id) => readingRow(id)),
    ];
    if (extra.length) {
      const node = partSection({ title: room.label, icon: 'home', children: [rows(extra.map((x) => x.line))] });
      // Beside the lights, the blinds last: a column each. Stacked two to a column,
      // the living room scrolled on the 720 and 800 px walls (uicrawl, 2026-10-29).
      parts.splice(room.lights?.length ? 1 : 0, 0, { root: node, paint: (states) => extra.forEach((x) => x.paint(states)) });
    }
    // A room with nothing in it (not set up yet, or every device gone) is a
    // page with its name and a line that says so, not a blank page with Back.
    // An empty room has nothing of Home Assistant's to hold (window-away.js).
    const empty = !parts.length;
    if (empty) {
      parts.push({
        root: partSection({ title: room.label || 'Room', icon: 'home',
          children: [el('p', { class: 'hd-win__room-empty', text: 'Nothing in this room yet' })] }),
        paint: () => {},
      });
    }
    const { overlay } = w.frame({
      children: parts.map((x) => x.root),
      split: parts.length > 1,
      // The room's page, not its first part ("Lights").
      label: room.label || t('window.sheet.room'),
      extraClass: parts.length > 2 ? 'is-three' : null,
    });
    w.present(overlay, { paint: (states) => parts.forEach((x) => x.paint(states)), route: `room:${room.label ?? ''}`, page: true, house: !empty });
  }

  Object.assign(w, { isDoorCover, tileIds, openSheet, houseClimate, houseRooms, openClimate, openRoom });
}
