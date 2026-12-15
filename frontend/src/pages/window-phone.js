/**
 * The window on a phone (pages/window.js): a page you scroll, not a wall face.
 *
 * A wall is read from across a room, so it is the time, the day and a few big
 * tiles fixed to the glass. A phone is in a hand, a few seconds at a time, and
 * what it is for is "is everything all right" and "do the thing": so no clock,
 * weather or calendar (the phone has its own), only the house's status and the
 * controls and cameras that make sense for where its person is (the owner,
 * 2026-11-26: "Mostly controls and video feeds that make sense for whether
 * we're home or away"). Everything else the window has stays one tap away
 * behind the ⋮ menu.
 *
 * A phone is a person's: it shows their home board while they are home and
 * their away board while they are not (docs/ADD-A-SCREEN.md, Phones). The two
 * boards lay out differently through the board's `phone` key:
 *
 *   phone: {
 *     context:  "home" (default) | "away"
 *     sections: the order, from: status, security, rooms, climate, quick,
 *               cameras, lights, car (default: by context, below)
 *     cameras:  camera names, in order (default: the board's `cameras`)
 *     quick:    tiles for the Quick grid (default: the board's `tiles` that are
 *               not lights, climate or cameras, which have their own sections)
 *     alarm:    an alarm panel entity for the Security section (read-only here)
 *   }
 *   phone: false — the wall face, even on a phone
 *
 *   home: status · rooms (lights and scenes by room) · climate · quick · cameras · car
 *   away: status · security (doors, garage, lock buttons with the house's own
 *         confirms) · cameras (front door first, as the board lists them) ·
 *         climate · lights left on · car
 *
 * The page scrolls as a web page does on a phone: the document scrolls (so iOS
 * keeps its momentum, its status-bar tap and pull to refresh), not a fixed
 * layer that clips (window.css `:root.hd-phone`). Sheets still open over it,
 * fixed to the glass and scrolling inside themselves.
 */

import { lockPageScroll, trackPageScroll } from '../core/scroll-lock.js';
import { el, NAME, setText } from '../core/dom.js';
import { onHaAway } from '../core/health.js';
import { awayReason, houseGate } from './window-away.js';
import { formatTime, friendlyName, isolate } from '../core/format.js';
import { formatList, t } from '../core/i18n.js';
import { glyph, idOf, idsOf, snapshotFor } from './window-common.js';
import { alertLine, alertsIn, alertsSheet } from '../core/weather-alerts.js';
import { leaveByLine } from './window-day.js';
import { chip, chips, optimistic, row, rowLevel, rowName, rowOpen, rows, lineWords, stateWords, switchButton } from './window-parts.js';
import { choreLine, choresIo } from './window-chores.js';
import { createMiniPlayer } from './window-phone-player.js';
import { locksSheet, setPointText } from './window-sheets.js';
import { paintTileFaces, tileButton, tileValue } from './window-tiles.js';
import { decide } from '../core/arrange.js';

export const PHONE_SECTIONS = {
  home: ['status', 'today', 'chores', 'rooms', 'climate', 'quick', 'cameras', 'car'],
  away: ['status', 'today', 'security', 'cameras', 'climate', 'lights', 'car'],
};

/** Events and chores a person's own phone lists at most; the rest are a tap away. */
const TODAY_MAX = 4;
const CHORES_MAX = 4;
/** Their day and their chores are read again this often while the page is in view. */
const DAY_REFRESH_MS = 5 * 60_000;

/** "9:30 AM · Dentist's" or "All day": an event's line under its title. */
export function eventLine(event, now = new Date()) {
  if (event?.all_day) return t('phone.today.allDay');
  const at = new Date(event?.start_ms ?? event?.start ?? NaN);
  if (Number.isNaN(at.getTime())) return '';
  const when = at <= now ? t('phone.today.now') : formatTime(at);
  return [when, event.location ? isolate(event.location) : ''].filter(Boolean).join(' · ');
}

/** This person's chores still to do today, from the chart (`/api/chores/today`). */
export function choresFor(view, personId) {
  const mine = (view?.people ?? []).find((p) => p.id === personId);
  return (mine?.chores ?? []).filter((c) => c.state !== 'done');
}

/** A camera picture's refresh while the page is in view (the live picture is a tap away). */
const CAMERA_REFRESH_MS = 10_000;

/** Is this window on a phone: the board's `phone` key, else the device class the canvas carries. */
export function isPhoneFace(config = {}, doc = globalThis.document) {
  if (config.phone === false) return false;
  if (config.face === 'phone') return true;
  if (config.face === 'bedside') return false;
  return doc?.querySelector?.('.hd-canvas')?.dataset?.held === 'phone';
}

/** The phone layout for a board: its context and its sections, in order. */
export function phoneLayout(config = {}) {
  const phone = config.phone && typeof config.phone === 'object' ? config.phone : {};
  const context = phone.context === 'away' ? 'away' : 'home';
  const sections = Array.isArray(phone.sections) && phone.sections.length ? phone.sections : PHONE_SECTIONS[context];
  return { context, sections: sections.filter((s) => typeof s === 'string') };
}

/** The cameras a phone shows, in its order: the phone's own list, else the board's. */
export function phoneCameras(config = {}) {
  // Each camera once: its copy in the room's row (#149, core/arrange.js) is not a second camera here.
  const all = config.cameras ?? (config.tiles ?? [])
    .filter((t, index, list) => t.kind === 'camera' && list.findIndex((o) => o.kind === 'camera' && o.camera === t.camera) === index)
    .map((t) => ({ camera: t.camera, label: t.label }));
  const wanted = config.phone?.cameras;
  if (!Array.isArray(wanted) || !wanted.length) return all.filter((c) => c?.camera);
  return wanted.map((item) => {
    const name = typeof item === 'string' ? item : item?.camera;
    const known = all.find((c) => c.camera === name);
    return name ? { camera: name, label: (typeof item === 'object' && item.label) || known?.label || name } : null;
  }).filter(Boolean);
}

/** The Quick grid's tiles: the phone's own, else the board's that have no section of their own. */
export function quickTiles(config = {}) {
  if (Array.isArray(config.phone?.quick)) return config.phone.quick;
  const car = new Set(Object.values(config.car ?? {}).filter((v) => typeof v === 'string'));
  // A tile the board's arrangement pinned (#121) leads here too, whatever its kind.
  // Custom tiles (#42) are not drawn on the phone face in v1.
  return (config.tiles ?? []).filter((t) => t.kind !== 'custom').filter((t) => t.pinned || !['light', 'climate', 'camera'].includes(t.kind)
    && !(t.kind === 'entity' && car.has(t.entity))
    && !(t.kind === 'cover' && (t.entities ?? [t.entity]).every((id) => String(id).startsWith('cover.garage'))));
}

/** "Alex and Sam are home", "Nobody's home", "Sam is home · Alex is out". */
export function whoIsHome(people, nameOf) {
  // Each name (and a zone's) isolated from the words around it.
  const home = people.filter((p) => p.state === 'home').map((p) => isolate(nameOf(p)));
  const out = people.filter((p) => p.state && p.state !== 'home' && p.state !== 'unknown' && p.state !== 'unavailable');
  if (!people.length) return '';
  if (!home.length) return out.length ? t('phone.nobodyHome') : '';
  const here = t('people.home', { count: home.length, names: formatList(home) });
  const away = out.map((p) => (p.state === 'not_home'
    ? t('phone.out', { name: nameOf(p) }) : t('phone.at', { name: nameOf(p), place: p.state })));
  return [here, ...away].join(' · ');
}

/** A room's line: "2 of 4 lights on · 68°", "Lights off". */
export function roomSummary(room, states) {
  const lights = (room.lights ?? []).map((id) => states?.[id]).filter(Boolean);
  const on = lights.filter((s) => s.state === 'on');
  const parts = [];
  if (lights.length) parts.push(on.length ? `${on.length} of ${lights.length} on` : 'Lights off');
  const temp = (room.sensors ?? []).map((id) => states?.[id])
    .find((s) => s && /°/.test(s.attributes?.unit_of_measurement ?? '') && Number.isFinite(Number(s.state)));
  if (temp) parts.push(`${Math.round(Number(temp.state))}°`);
  const covers = (room.covers ?? []).map((id) => states?.[id]).filter(Boolean);
  const open = covers.filter((s) => Number(s.attributes?.current_position) > 0 || s.state === 'open');
  if (covers.length) parts.push(open.length ? `${open.length} blind${open.length > 1 ? 's' : ''} open` : 'Blinds closed');
  return { text: parts.join(' · '), on: on.length > 0 };
}

/** The phone face part of a window: `w` is the face's shared state (pages/window.js). */
export function installPhone(w, doc = globalThis.document) {
  const { config, root } = w;
  w.phone = isPhoneFace(config, doc);
  if (!w.phone) {
    Object.assign(w, { paintPhone: () => {}, releasePhone: () => {} });
    return;
  }
  const { context, sections } = phoneLayout(config);
  root.classList.add('hd-win--phone', `hd-win--${context}`);
  const html = doc?.documentElement;
  html?.classList.add('hd-phone');
  // A sheet's lock then knows where the page is without laying it out (issue 114).
  trackPageScroll(doc);
  const painters = [];
  const timers = [];

  /* While a sheet is up the page under it holds still (core/scroll-lock.js).
   * `overflow: hidden` on the root (phone.css) held Chromium but not iOS
   * Safari, where a finger past the end of a sheet scrolled the board behind
   * it (2026-11-28). The sheets are the face's own children; one is up when it
   * is neither parked nor closing. */
  let releaseSheetHold = null;
  const holdForSheets = () => {
    const up = Boolean(root.querySelector(':scope > .hd-win__overlay:not(.is-parked):not(.is-closing)'));
    if (up && !releaseSheetHold) releaseSheetHold = lockPageScroll(doc);
    else if (!up && releaseSheetHold) {
      releaseSheetHold();
      releaseSheetHold = null;
    }
  };
  // Only the face's own children matter (a sheet added, removed, parked or closing).
  const sheetWatch = typeof MutationObserver === 'function'
    ? new MutationObserver((records) => {
      if (records.some((r) => (r.type === 'childList' ? r.target === root : r.target.parentElement === root))) holdForSheets();
    })
    : null;
  sheetWatch?.observe(root, { childList: true, subtree: true, attributes: true, attributeFilter: ['class'] });

  const card = (title, iconName, children, extra = null) => el('section', {
    class: ['hd-ph__card', extra],
    attrs: title ? { 'aria-label': title } : {},
    children: [
      ...(title ? [el('h2', { class: 'hd-ph__title', children: [glyph(iconName), el('span', { text: title })] })] : []),
      ...children,
    ],
  });

  /* A card whose controls are all Home Assistant's (the doors, the rooms'
   * lights, the thermostats): grayed with the reason under its title while
   * Home Assistant is away, and a press on it says the same (window-away.js). */
  const sayAway = (text) => w.showNote?.(text, 'info');
  const houseCard = (node) => {
    if (!node) return node;
    const why = awayReason();
    why.classList.add('hd-ph__away');
    const title = node.querySelector('.hd-ph__title');
    node.insertBefore(why, title ? title.nextSibling : node.firstChild);
    const gate = houseGate(node, { reason: why, say: sayAway });
    painters.push(() => gate.paint());
    return node;
  };

  /* The official weather alerts in effect, and their sheet: the full text of
   * each, kept current while it is open (an alert that ends leaves it). */
  const officialAlerts = (states) => alertsIn(states, idOf(config.weather) ?? w.live.dashboard?.chrome?.weather_entity);
  const openAlerts = () => w.openBuilt?.(alertsSheet(officialAlerts));

  /* --- status: all secure or what needs you, who is home, the person's lines --- */
  function statusCard() {
    const who = el('div', { class: 'hd-ph__who' });
    const lines = el('div', { class: 'hd-ph__lines' });
    const node = el('section', {
      class: ['hd-ph__card', 'hd-ph__status'],
      attrs: { 'aria-label': 'Status' },
      children: [w.quietNode, who, lines],
    });
    const peopleIds = idsOf(config.people) ?? [];
    painters.push((states) => {
      const people = peopleIds.map((id) => ({ id, state: states?.[id]?.state }));
      setText(who, whoIsHome(people, (p) => w.personName?.(p.id, states?.[p.id]) ?? p.id));
      const out = [];
      // An official weather alert in effect (core/weather-alerts.js), first:
      // the phone has no weather of its own here, but this is the house's news.
      const official = officialAlerts(states);
      if (official.length) out.push(['alert', alertLine(official), 'alerts']);
      for (const extra of config.lines ?? []) {
        const s = states?.[extra.entity];
        const said = lineWords(s);
        if (said) out.push([extra.icon ?? 'clockOutline', `${extra.label ? `${isolate(extra.label)} ` : ''}${said}`]);
      }
      for (const id of idsOf(config.morning?.leave_by) ?? []) {
        const text = leaveByLine(id, states?.[id], new Date(), states);
        if (text) out.push(['car', text]);
      }
      if (w.changed('phone-lines', JSON.stringify(out))) {
        lines.replaceChildren(...out.map(([iconName, text, opens]) => (opens === 'alerts'
          // The alert's line opens every alert in full (#240): the line has
          // room for the first one's name only.
          ? el('button', {
            class: ['hd-ph__line', 'hd-ph__line--open'],
            attrs: { type: 'button', 'data-control': '', 'aria-label': t('weather.alert.open', { line: text }) },
            children: [glyph(iconName), el('span', { text })],
            on: { click: openAlerts },
          })
          : el('div', { class: 'hd-ph__line', children: [glyph(iconName), el('span', { text })] }))));
      }
    });
    return node;
  }

  /* --- today and chores: a person's own phone (#90) -----------------------
   * Whose phone it is, the server says: the brief it answers is that
   * person's (a signed-in phone, or the Homeframe app as their own). On any
   * other phone the brief names nobody and both cards stay away. Each card
   * shows only while it has something to say. */
  let whose = null;
  const dayCards = [];
  async function refreshDay() {
    if (doc?.hidden || typeof w.live.api?.brief !== 'function') return;
    let brief = null;
    try {
      brief = await w.live.api.brief();
    } catch {
      return;
    }
    whose = brief?.person ?? null;
    for (const paint of dayCards) await paint(brief);
  }

  function todayCard() {
    const list = el('div', { class: 'hd-ph__list' });
    const node = card(t('phone.today.title'), 'calendar', [list], 'hd-ph__today');
    node.hidden = true;
    dayCards.push(async (brief) => {
      const events = whose ? (brief?.events ?? []).slice(0, TODAY_MAX) : [];
      node.hidden = !events.length;
      if (!w.changed('phone-today', JSON.stringify(events.map((e) => [e.title, e.start, e.location])))) return;
      list.replaceChildren(...events.map((e) => {
        const level = rowLevel();
        setText(level, eventLine(e));
        const open = rowOpen([el('span', { class: 'hd-ph__climate-text', children: [rowName(e.title ?? ''), level] })],
          () => w.openPath?.('calendar'));
        open.classList.add('hd-ph__climate', 'hd-ph__event');
        return open;
      }));
    });
    return node;
  }

  function choresCard() {
    const list = el('div', { class: 'hd-ph__list' });
    const node = card(t('phone.chores.title'), 'checkboxMarked', [list], 'hd-ph__chores');
    node.hidden = true;
    const paint = async () => {
      let view = null;
      try {
        view = whose?.id ? await choresIo.today() : null;
      } catch {
        view = null;
      }
      const due = choresFor(view, whose?.id).slice(0, CHORES_MAX);
      node.hidden = !due.length;
      if (!w.changed('phone-chores', JSON.stringify(due.map((c) => [c.id, c.state])))) return;
      list.replaceChildren(...due.map((c) => {
        const level = rowLevel();
        setText(level, choreLine(c));
        const open = rowOpen([el('span', { class: 'hd-ph__climate-text', children: [rowName(c.name ?? ''), level] })],
          () => w.openPath?.('chores'));
        open.classList.add('hd-ph__climate');
        const done = chip(t('phone.chores.done'), async () => {
          done.disabled = true;
          try {
            await choresIo.done(c.id, true);
          } catch {
            done.disabled = false;
            return;
          }
          await paint();
        });
        return row([open, done], ['hd-ph__lightsrow']);
      }));
    };
    dayCards.push(paint);
    return node;
  }

  /* --- security: the doors with their own buttons and confirms (window-sheets.js) --- */
  function securityCard() {
    const ids = idsOf(config.locks) ?? Object.keys(w.live.states ?? {}).filter((id) => id.startsWith('lock.'));
    if (!ids.length) return null;
    // The same rows as the Doors sheet: Lock is one tap, Unlock and the garage
    // ask a second tap, a lockout is its own switch. Nothing here is new.
    const built = locksSheet(w.live, ids, idsOf(config.locks?.lockouts) ?? [], { readOnly: config.locks?.read_only === true, ask: config.locks?.ask });
    const children = [...built.sections];
    const alarm = config.phone?.alarm;
    if (alarm) {
      const level = rowLevel();
      children.unshift(rows([row([rowName('Alarm'), level], ['hd-win__row--solo'])]));
      painters.push((states) => setText(level, stateWords(states?.[alarm])));
    }
    painters.push((states) => built.paint(states));
    return houseCard(card('Security', 'shieldHome', children, 'hd-ph__security'));
  }

  /* --- rooms: lights and scenes by room ------------------------------------ */
  function roomsCard() {
    const rooms = w.houseRooms?.() ?? config.rooms ?? [];
    const withLights = rooms.filter((r) => r.lights?.length || r.covers?.length || r.scenes?.length);
    if (!withLights.length) return null;
    const items = withLights.map((room) => {
      const summary = el('span', { class: 'hd-ph__room-sub' });
      const hold = optimistic();
      const lightsOn = (states) => (room.lights ?? []).some((id) => states?.[id]?.state === 'on');
      const sw = room.lights?.length ? switchButton(`${isolate(room.label)} lights`, () => {
        const to = !hold.shown(lightsOn(w.live.states));
        hold.press(to);
        paint(w.live.states);
        w.live.callService?.('light', to ? 'turn_on' : 'turn_off', { target: { entity_id: room.lights } });
      }) : null;
      const open = el('button', {
        class: 'hd-ph__room-open',
        // Named by what it shows (the room, then what is on in it), and what a tap
        // opens said as its description: a label that dropped the visible summary
        // broke WCAG 2.5.3 (Label in Name).
        attrs: { type: 'button', 'data-control': '', 'aria-description': t('phone.rooms.open_hint') },
        children: [el('span', { class: 'hd-ph__room-name', text: room.label ?? 'Room', attrs: { ...NAME } }), summary],
        on: { click: () => w.openRoom(room, null) },
      });
      const scenes = (room.scenes ?? []).length ? chips(room.scenes.map((s) => chip(s.label ?? friendlyName(w.live.states?.[s.entity], {}, s.entity), () => {
        w.live.callService?.('scene', 'turn_on', { target: { entity_id: s.entity } });
        w.showNote?.(`${isolate(room.label)}: ${isolate(s.label ?? 'scene')}`, 'info');
      })), 'hd-ph__scenes') : null;
      const node = el('div', {
        class: 'hd-ph__room',
        children: [el('div', { class: 'hd-ph__room-head', children: [open, sw].filter(Boolean) }), scenes].filter(Boolean),
      });
      function paint(states) {
        const s = roomSummary(room, states);
        const on = hold.shown(lightsOn(states));
        setText(summary, on && !s.on ? 'Turning on…' : !on && s.on ? 'Turning off…' : s.text);
        sw?.classList.toggle('is-on', on);
        node.classList.toggle('is-on', on);
      }
      painters.push(paint);
      return node;
    });
    return houseCard(card('Rooms', 'home', items, 'hd-ph__rooms'));
  }

  /* --- climate: each thermostat, its set point and what it is now --------- */
  function climateCard() {
    const ids = w.houseClimate?.() ?? idsOf(config.climate) ?? [];
    if (!ids.length) return null;
    const items = ids.map((id) => {
      const name = rowName();
      const level = rowLevel();
      const big = el('span', { class: 'hd-ph__setpoint' });
      const node = rowOpen([el('span', { class: 'hd-ph__climate-text', children: [name, level] }), big], () => w.openEntity(id));
      node.classList.add('hd-ph__climate');
      painters.push((states) => {
        const st = states?.[id];
        setText(name, friendlyName(st, {}, id));
        if (!st || st.state === 'unavailable') {
          setText(level, 'Not answering');
          setText(big, '—');
          return;
        }
        const a = st.attributes ?? {};
        const now = Number.isFinite(Number(a.current_temperature)) ? `now ${Math.round(Number(a.current_temperature))}°` : '';
        const action = a.hvac_action && a.hvac_action !== 'idle' && a.hvac_action !== 'off' ? stateWords({ state: a.hvac_action }) : '';
        setText(level, [stateWords(st), action && action !== stateWords(st) ? action.toLowerCase() : '', now].filter(Boolean).join(' · '));
        setText(big, st.state === 'off' ? 'Off' : setPointText(a) ?? '—');
      });
      return node;
    });
    return houseCard(card('Climate', 'climate', [el('div', { class: 'hd-ph__list', children: items })]));
  }

  /* --- quick: the board's other tiles, as the wall draws them ------------- */
  function quickCard() {
    const tiles = quickTiles(config);
    if (!tiles.length) return null;
    const built = tiles.map((tile) => {
      const { node, value, gate, label } = tileButton(tile, () => w.activate(tile), 'hd-ph__tile', sayAway);
      painters.push((states) => {
        gate.paint();
        // "Only show when..." (#121), as the wall decides it; undecided keeps what it showed.
        if (tile.when) {
          const said = decide(tile.when, states);
          if (said !== null) node.hidden = !said;
        }
        const v = tileValue(tile, states, { frigate: w.live.frigate, speakers: w.speakers(), pets: w.pets });
        const text = `${v.value}${v.unit ?? ''}`;
        if (value.textContent !== text) value.replaceChildren(el('span', { text: v.value }), ...(v.unit ? [el('small', { text: v.unit })] : []));
        node.classList.toggle('is-on', Boolean(v.on));
        if (tile.kind === 'pets') paintTileFaces(label, v.faces);
      });
      return node;
    });
    return card('Quick', 'tune', [el('div', { class: 'hd-ph__grid', children: built })]);
  }

  /* --- cameras: the first one large, the rest two to a row; a tap is live --- */
  const cams = [];
  function camerasCard() {
    const list = phoneCameras(config);
    if (!list.length || !w.live.frigate) return null;
    const items = list.map((c, i) => {
      const img = el('img', { attrs: { alt: '', width: '16', height: '9', decoding: 'async' } });
      const node = el('button', {
        class: ['hd-ph__cam', i === 0 ? 'is-lead' : null],
        attrs: { type: 'button', 'data-control': '', 'aria-label': `${isolate(c.label ?? c.camera)}, live` },
        children: [img, el('span', { class: 'hd-ph__cam-label', children: [glyph('camera'), el('span', { text: c.label ?? c.camera, attrs: { ...NAME } })] })],
        on: { click: () => w.openCamera(c.camera) },
      });
      const cam = { camera: c.camera, img, node, url: null };
      cams.push(cam);
      return node;
    });
    refreshCameras();
    timers.push(setInterval(refreshCameras, CAMERA_REFRESH_MS));
    return card('Cameras', 'camera', [el('div', { class: 'hd-ph__cams', children: items })]);
  }
  function refreshCameras() {
    // Not while hidden (a phone in a pocket) or under a sheet (its own picture is live).
    if (doc?.hidden || w.sheet) return;
    const tick = Math.floor(Date.now() / CAMERA_REFRESH_MS);
    for (const cam of cams) {
      const url = snapshotFor(w.live.frigate, cam.camera, tick);
      if (!url || url === cam.url) continue;
      cam.url = url;
      // Decoded before it is shown: a picture still loading blanks the card (MOT-9).
      const next = new Image();
      next.onload = () => { if (cam.url === url) cam.img.src = url; cam.node.classList.add('is-ready'); };
      next.onerror = () => cam.node.classList.toggle('is-ready', Boolean(cam.img.src));
      next.src = url;
    }
  }

  /* --- lights left on (away): a count, and every one off in one tap ------- */
  function lightsCard() {
    const ids = [...new Set((w.houseRooms?.() ?? config.rooms ?? []).flatMap((r) => r.lights ?? []))];
    if (!ids.length) return null;
    const level = rowLevel();
    const name = rowName();
    const off = chip('Turn all off', () => {
      const on = ids.filter((id) => w.live.states?.[id]?.state === 'on');
      if (!on.length) return;
      w.live.callService?.('light', 'turn_off', { target: { entity_id: on } });
      w.showNote?.(`Turning off ${on.length} light${on.length > 1 ? 's' : ''}`, 'info');
    });
    painters.push((states) => {
      const on = ids.filter((id) => states?.[id]?.state === 'on');
      setText(name, on.length ? `${on.length} light${on.length > 1 ? 's' : ''} on` : 'All lights off');
      setText(level, on.length ? on.slice(0, 3).map((id) => isolate(friendlyName(states[id], {}, id))).join(', ') + (on.length > 3 ? '…' : '') : '');
      off.hidden = !on.length;
    });
    const open = rowOpen([el('span', { class: 'hd-ph__climate-text', children: [name, level] })], () => w.openRooms?.(null), 'Lights by room');
    return houseCard(card('Lights', 'light', [row([open, off], ['hd-ph__lightsrow'])]));
  }

  /* --- the car (a person's own board): one line, the rest a tap away ------ */
  function carCard() {
    const car = config.car;
    if (!car) return null;
    const line = rowLevel();
    const big = el('span', { class: 'hd-ph__setpoint' });
    const node = rowOpen([el('span', { class: 'hd-ph__climate-text', children: [rowName(car.name ?? 'Car'), line] }), big],
      () => w.openCar?.(), `${isolate(car.name ?? 'Car')}: battery, range, charging`);
    node.classList.add('hd-ph__climate');
    painters.push((states) => {
      const read = (id) => (id && states?.[id] && !['unavailable', 'unknown'].includes(states[id].state) ? states[id] : null);
      const battery = read(car.battery);
      const range = read(car.range);
      const where = read(car.location);
      const charging = read(car.charging);
      setText(big, battery ? `${Math.round(Number(battery.state))}%` : '—');
      setText(line, [
        range ? `${Math.round(Number(range.state))} ${range.attributes?.unit_of_measurement ?? ''}`.trim() : '',
        where ? (where.state === 'home' ? 'Home' : where.state === 'not_home' ? 'Away' : isolate(where.state)) : '',
        charging && !['off', 'disconnected', 'stopped', 'complete'].includes(charging.state) ? 'Charging' : '',
      ].filter(Boolean).join(' · '));
    });
    return houseCard(card('', 'car', [node], 'hd-ph__car'));
  }

  const builders = {
    status: statusCard, today: todayCard, chores: choresCard, security: securityCard, rooms: roomsCard,
    climate: climateCard, quick: quickCard, cameras: camerasCard, lights: lightsCard, car: carCard,
  };
  const page = el('div', {
    class: 'hd-ph',
    children: [...new Set(sections)].map((key) => builders[key]?.()).filter(Boolean),
  });

  // Music, whenever anything plays: a bar at the foot of the glass (window-phone-player.js).
  const player = createMiniPlayer(w);
  root.replaceChildren(page, player.root);

  // Their day: now, every few minutes, and when the phone comes back to it.
  const onVisible = () => { if (!doc?.hidden) refreshDay(); };
  if (dayCards.length) {
    refreshDay();
    timers.push(setInterval(refreshDay, DAY_REFRESH_MS));
    doc?.addEventListener?.('visibilitychange', onVisible);
  }

  function paintPhone(states) {
    for (const paint of painters) paint(states);
    // Frigate's address can arrive after the first paint: the pictures follow it.
    if (cams.some((c) => !c.url)) refreshCameras();
    player.paint(states);
  }

  // Home Assistant away or back: now, not on a state batch that will not come.
  const stopAway = onHaAway(() => paintPhone(w.live.states));

  function releasePhone() {
    stopAway();
    sheetWatch?.disconnect();
    releaseSheetHold?.();
    releaseSheetHold = null;
    for (const t of timers) clearInterval(t);
    doc?.removeEventListener?.('visibilitychange', onVisible);
    player.destroy();
    // A republish mounts the next window before this one goes: only the last one out clears it.
    const others = [...(doc?.querySelectorAll?.('.hd-win--phone') ?? [])].filter((n) => n !== root);
    if (!others.length) html?.classList.remove('hd-phone');
  }

  Object.assign(w, { paintPhone, releasePhone });
}
