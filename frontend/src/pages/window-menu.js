/**
 * The window's house menu (pages/window.js): what the old boards' other pages
 * held, one tap away: every camera, music, Watch, the shopping list, recipes,
 * the calendar, the forecast, the people and the car, heating, the rooms; and
 * on a phone, sending a photo to the screens.
 */

import {
  adoptStill, cachedStill, heldStill, heldStillStale, holdStill, loadSnapshot, markStale, paintStill,
} from '../core/snapshot.js';
import { el, NAME, setText } from '../core/dom.js';
import { friendlyName, firstChars } from '../core/format.js';
import { getIntercom, onIntercom } from '../core/intercom.js';
import { getMusicMode, musicModeLabel } from '../core/music-mode.js';
import { decodeWithin, isDecoded, noteDecoded } from '../core/picture-bg.js';
import { isResting } from '../core/rest.js';
import { musicModePress, openMusicMode } from './music-mode/index.js';
import { avatarStyle, personFor } from '../core/people.js';
import { pictureFor } from '../widgets/people.js';
import { todoListFace } from '../widgets/tier2.js';
import { kitchen, mealsWidget, recipesWidget } from './kitchen.js';
import { choresIo, choresSheet } from './window-chores.js';
import { t } from '../core/i18n.js';
import { getJson } from '../runtime/api.js';
import { canOpenAppSettings, openAppSettings } from '../core/app-bridge.js';
import { callDinner } from './window-dinner.js';
import { hasWifiCard } from '../core/wifi-card.js';
import { hasVolume, volumeSheet } from './window-volume.js';
import { glyph, idOf, idsOf, snapshotFor } from './window-common.js';
import { dayWeatherLine } from './window-day.js';
import { calendarPart, peopleSection, weatherSheet } from './window-house.js';
import { lazyPart } from '../core/lazy.js';
import { awayReason, awayWords, houseGate } from './window-away.js';
import { chip, optimistic, row, rowLevel, rowName, rows, section as partSection, switchButton } from './window-parts.js';

/* The Intercom sheet (window-intercom.js: rooms, people, missed calls) is code
 * loaded on demand: opened by a person, fetched ahead in idle time (core/lazy.js). */
export const intercomSheetPart = lazyPart('intercom sheet', () => import('./window-intercom.js'));
/* A wall screen's own Volume sheet (window-sound.js): only a Pi or PC screen
 * with a speaker or a microphone of its own ever opens it. */
export const wallSoundPart = lazyPart('wall sound sheet', () => import('./window-sound.js'));
/* The Timers and Wi-Fi sheets (window-menu-sheets.js): opened by a person from
 * the menu, on few screens and seldom; fetched ahead in idle time like the rest. */
export const menuSheetsPart = lazyPart('menu sheets', () => import('./window-menu-sheets.js'));
/** How long an answer about the wall's sound stands before the menu asks again. */
const WALL_SOUND_ASK_MS = 30_000;
/** How often, at most, a wall asks whether the household inbox is offered here. */
const INBOX_ASK_MS = 60_000;

/** The house-menu part of a window face: `w` is the face's shared state (pages/window.js). */
export function installMenu(w) {
  const { config } = w;

  /* --- the house menu: what the old boards' other pages held ----------- */
  // The window replaced boards of four to six pages; what only those pages had
  // (every camera at once, music, the shopping list, recipes, the calendar,
  // the forecast, where everyone is) is one tap away here (2026-10-28).

  /** An old widget hosted in a window sheet: its own face, the window's frame.
   *  Kept between opens under `key`, its sheet parked while closed
   *  (window-open.js openKept): a reopen shows the page as it was left and
   *  refreshes its data under it. */
  function hosted(key, widget, config, title, icon, part = null) {
    const stateOf = (states) => (config.entity_id ? states?.[config.entity_id] : undefined);
    return { key, className: 'hd-win__hosted', title, icon, part, build: () => {
      const ctx = { ...w.live, config, state: stateOf(w.live.states), pageId: null, widgetId: null };
      const node = widget.render(ctx);
      return {
        node,
        paint: (states) => widget.update?.(node, { ...ctx, states, state: stateOf(states) }),
        destroy: () => node._destroy?.(),
      };
    } };
  }
  // Both are loaded on demand (pages/kitchen.js): `part` makes an open wait for
  // the chunk rather than keep a stand-in (window-open.js openKept).
  const recipesPage = () => hosted('recipes', recipesWidget, { todo: shoppingList() }, 'Recipes', 'list', kitchen);
  // Its shopping button feeds this board's list; a different list is a different page.
  const mealsPage = () => hosted(`meals:${shoppingList() ?? ''}`, mealsWidget, { todo: shoppingList() }, 'Meals', 'food', kitchen);

  function openHosted(title, icon, parts, back = openHouse, route = null, house = false) {
    w.openBuilt({
      title,
      icon,
      wide: true,
      sections: parts.map((p) => p.node),
      paint: (states) => parts.forEach((p) => p.paint?.(states)),
      destroy: () => parts.forEach((p) => p.destroy?.()),
    }, { back, route, page: true, house });
  }

  // The faces drawn so far, by person and picture (faceImage).
  const faceImages = new Map();
  const personName = (id, s) => personFor(id)?.name || friendlyName(s, {}, id);
  /** A person's face: the household's own photograph (admin > People), else
   *  HA's avatar through the picture proxy, else the initial (widgets/people.js).
   *  The same <img> for the same picture: rebuilt on every lock or presence
   *  change, a fresh async-decoded image blinked the avatars each time. */
  function faceImage(id, s) {
    const picture = pictureFor(id, s);
    const stored = personFor(id);
    // A name's first letter, in its own direction (a lone Hebrew letter is still a name).
    const initial = () => el('span', { text: firstChars(personName(id, s)), attrs: { ...NAME } });
    if (!picture) return initial();
    const key = `${id}|${picture}`;
    const kept = faceImages.get(key);
    if (kept) return kept;
    const img = el('img', {
      attrs: { alt: '', decoding: 'async', src: picture },
      style: stored?.photo_url ? avatarStyle(stored) : {},
      on: { error: (event) => event.target.replaceWith(initial()) },
    });
    /* Decoded before it is placed (UI-STANDARDS MOT-9): put in still loading,
     * the circle drew empty and the face popped in a few frames later. Until
     * then the initial holds the circle, and is traded for the face in place. */
    if (isDecoded(picture)) {
      faceImages.set(key, img);
      return img;
    }
    const standIn = initial();
    faceImages.set(key, standIn);
    decodeWithin(img).then(() => {
      noteDecoded(picture);
      if (faceImages.get(key) !== standIn) return;
      faceImages.set(key, img);
      if (standIn.isConnected) standIn.replaceWith(img);
    }, () => {
      // No picture: the initial it already shows is the fallback.
    });
    return standIn;
  }

  const allOf = (domain) => Object.keys(w.live.states ?? {}).filter((id) => id.startsWith(`${domain}.`)).sort();
  const houseCameras = () => config.cameras ?? (config.tiles ?? []).filter((t) => t.kind === 'camera')
    .map((t) => ({ camera: t.camera, label: t.label }));
  const shoppingList = () => idOf(config.todo)
    ?? (w.live.states?.['todo.shopping_list'] ? 'todo.shopping_list' : allOf('todo')[0]);
  const houseCalendars = () => idsOf(config.calendars) ?? allOf('calendar');
  const houseWeather = () => idOf(config.weather) ?? w.live.dashboard?.chrome?.weather_entity ?? allOf('weather')[0];
  const housePeople = () => idsOf(config.people) ?? allOf('person');

  /* The house's camera stills, fetched ahead in idle time and kept (one per
   * camera, core/snapshot.js), so the Cameras grid opens on pictures, not on
   * empty cells filling one by one (~570 ms on the kitchen, uiqa crawl
   * 2026-11-27). Again every two minutes while idle and awake, so what the
   * grid opens on is recent (STALE_AFTER_MS); never at rest. */
  const STILLS_EVERY_MS = 2 * 60 * 1000;
  const STILLS_RETRY_MS = 30 * 1000;
  let stillsAt = 0;
  let stopStills = null;
  let stillsTimer = null;
  function armStillsIn(ms) {
    clearTimeout(stillsTimer);
    stillsTimer = setTimeout(() => { stillsTimer = null; armStills(); }, ms);
  }
  function prefetchStills() {
    stopStills = null;
    // Not now: asked again when it can be (the grid closed, the rest over, the
    // two minutes up), not on the next idle tick.
    if (isResting() || gridOpen) return armStillsIn(STILLS_RETRY_MS);
    const left = STILLS_EVERY_MS - (Date.now() - stillsAt);
    if (left > 0) return armStillsIn(left);
    stillsAt = Date.now();
    for (const c of houseCameras()) {
      const url = snapshotFor(w.live.frigate, c.camera, w.snapTick);
      if (!url) continue;
      loadSnapshot(url).then(async ({ src, stale }) => {
        const still = new Image();
        still.src = src;
        await decodeWithin(still).catch(() => {});
        holdStill(url, src, { adopt: true, taken: stale ?? Date.now() });
      }, () => {});
    }
    armStills();
  }
  let stillsGone = false;
  function armStills() {
    const clock = w.live.activity;
    if (stillsGone || stopStills || !clock?.whenIdle || !houseCameras().length) return;
    stopStills = clock.whenIdle('camera-stills', prefetchStills, { quietMs: 4000 });
  }
  let gridOpen = false;
  w.armStills = armStills;
  // With the window: its idle wait is keyed, and a board mounted after it would
  // otherwise have its own wait replaced by this one's, back and forth.
  w.releaseStills = () => {
    stillsGone = true;
    if (typeof stopStills === 'function') stopStills();
    stopStills = null;
    clearTimeout(stillsTimer);
  };

  /** Every camera's still at once, as a kept page (window-open.js openKept):
   *  built ahead, its sheet parked and primed with the stills this panel
   *  holds. Built fresh on each open, its stills were decoded for the GPU and
   *  its grid rastered in the slide's first frames: 45-50 ms frames on both
   *  walls (2026-11-28). Parked, it is painted from the held stills when put
   *  away (rastered ahead in idle time); opened, fresh stills are fetched once
   *  it has risen and cross-fade in. */
  const camerasPage = () => ({ key: 'cameras', className: 'hd-win__camgrid', title: 'Cameras', icon: 'camera', light: true, build: () => {
    // Each still is decoded before it is drawn (a Pi 3 painted a half-decoded
    // picture top-down, MOT-9); an object URL is let go when it is replaced.
    const cells = houseCameras().map((c) => ({
      c,
      src: null,
      cell: el('button', {
        class: 'hd-win__camcell',
        attrs: { type: 'button', 'data-control': '' },
        children: [el('span', { text: c.label ?? c.camera, attrs: { ...NAME } })],
        // Back from the live camera returns to the grid.
        on: { click: () => w.openCamera(c.camera, openCameraGrid) },
      }),
    }));
    let gone = false;
    const letGo = (src) => {
      if (src && src.startsWith('blob:') && !adoptStill(src)) URL.revokeObjectURL?.(src);
    };
    const show = (x, src, { instant = false, stale } = {}) => {
      if (x.src === src) return;
      const old = x.src;
      x.src = src;
      paintStill(x.cell, src, { instant });
      if (stale !== undefined) markStale(x.cell, stale);
      if (old && old !== src) letGo(old);
    };
    /* What this panel already holds (core/snapshot.js), at once: the grid
     * opens on pictures, never on empty cells (~570 ms filling them one by
     * one, uiqa crawl, kitchen, 2026-11-27). */
    const paintHeld = () => {
      for (const x of cells) {
        const url = snapshotFor(w.live.frigate, x.c.camera, w.snapTick);
        const held = url && heldStill(url);
        if (held) show(x, held, { instant: true, stale: heldStillStale(url) });
        else if (url && !x.src) {
          cachedStill(url).then((copy) => {
            if (!copy || gone || x.src) return;
            show(x, copy.src, { instant: true, stale: copy.stale });
          });
        }
      }
    };
    /* Fresh stills, read once it has risen: each cross-fades over the one
     * shown, with its age. */
    const fetchFresh = () => {
      gridOpen = true;
      for (const x of cells) {
        const url = snapshotFor(w.live.frigate, x.c.camera, w.snapTick);
        if (!url) continue;
        loadSnapshot(url).then(async ({ src, stale }) => {
          if (gone) return letGo(src);
          const still = new Image();
          still.src = src;
          await decodeWithin(still).catch(() => {});
          if (gone) return letGo(src);
          holdStill(url, src, { taken: stale ?? Date.now() });
          show(x, src, { stale });
          return undefined;
        }, () => markStale(x.cell, 'unavailable'));
      }
    };
    paintHeld();
    return {
      node: el('div', { children: cells.map((x) => x.cell) }),
      paint: () => {},
      refresh: fetchFresh,
      // Put away: the stills it will open on next, painted while nobody sees them.
      home: () => {
        gridOpen = false;
        paintHeld();
      },
      destroy: () => {
        gone = true;
        gridOpen = false;
        for (const x of cells) letGo(x.src);
      },
    };
  } });

  function openCameraGrid() {
    if (!houseCameras().length) return;
    w.openKept(camerasPage());
  }

  /** The car, as the old Away page had it: battery, range, locked, charging,
   *  where, the cable, and the charge switch. Nothing here unlocks a car from a wall. */
  function carPart() {
    const car = config.car;
    if (!car) return null;
    const lines = [
      ['Battery', car.battery, (s) => `${Math.round(Number(s.state))}%`],
      ['Range', car.range, (s) => `${Math.round(Number(s.state))} ${s.attributes?.unit_of_measurement ?? ''}`.trim()],
      ['Doors', car.lock, (s) => (s.state === 'locked' ? 'Locked' : s.state === 'unlocked' ? 'Unlocked' : s.state)],
      ['Charging', car.charging, (s) => s.state.replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase())],
      ['Where', car.location, (s) => (s.state === 'home' ? 'Home' : s.state === 'not_home' ? 'Away' : s.state)],
      ['Cable', car.cable, (s) => (s.state === 'on' ? 'Plugged in' : s.state === 'off' ? 'Unplugged' : s.state)],
    ].filter(([, id]) => id).map(([label, id, read]) => {
      const level = rowLevel();
      return { id, read, level, line: row([rowName(label), level], ['hd-win__row--solo']) };
    });
    // Starting or stopping a charge: the old Away page's one control (its toggle).
    if (car.charge_switch) {
      const id = car.charge_switch;
      const hold = optimistic();
      const level = rowLevel();
      const sw = switchButton('Charge', () => {
        hold.press(!hold.shown(w.live.states?.[id]?.state === 'on'));
        paintCharge(w.live.states);
        w.live.callService?.('switch', 'toggle', { target: { entity_id: id } });
      });
      const paintCharge = (states) => {
        const on = hold.shown(states?.[id]?.state === 'on');
        sw.classList.toggle('is-on', on);
        setText(level, on ? 'On' : 'Off');
      };
      lines.push({ id, read: null, level, paintSelf: paintCharge, line: row([rowName('Charge'), level, sw], ['hd-win__row--solo']) });
    }
    const node = partSection({ title: car.name ?? 'Car', icon: 'car', children: [rows(lines.map((l) => l.line))] });
    const paint = (states) => lines.forEach((l) => {
      if (l.paintSelf) return l.paintSelf(states);
      const st = states?.[l.id];
      setText(l.level, st && st.state !== 'unavailable' && st.state !== 'unknown' ? l.read(st) : '—');
    });
    paint(w.live.states);
    return { node, paint };
  }

  // A face is one node: the quiet row keeps its own, the sheet a copy of it, made
  // once per picture. A fresh copy each paint swapped every avatar on every state
  // batch (the blink faceImages exists to stop), and lost its fallback (review).
  // Kept across opens too: a copy made per open was a new <img> each time, and
  // the avatars decoded in after the sheet had risen (2026-11-02).
  const copies = new Map();

  function openPeople(back = null) {
    const people = housePeople();
    // Their phones' batteries, as the old Away page's gauges had them.
    const phones = new Map((config.people?.phones ?? []).map((p) => [p.person, p.entity]));
    const copyOf = (id, s) => {
      const source = faceImage(id, s);
      const key = source.tagName === 'IMG' ? source : source.textContent;
      const kept = copies.get(id);
      if (kept?.key === key) return kept.node;
      const node = source.cloneNode(true);
      if (node.tagName === 'IMG') node.addEventListener('error', () => node.replaceWith(el('span', { text: firstChars(personName(id, s)), attrs: { ...NAME } })));
      copies.set(id, { key, node });
      return node;
    };
    const family = peopleSection(people, personName, copyOf, (id) => phones.get(id));
    // The old map tile was this list again ("Who is home"); the rows say where.
    const parts = [family, carPart()].filter(Boolean);
    openHosted('People', 'person', parts, back, 'people');
  }

  function openShopping() {
    const id = shoppingList();
    const face = todoListFace({ ...w.live, config: { entity_id: id, name: 'Shopping list' }, state: w.live.states?.[id] });
    if (!face) return;
    face.root.classList.add('hd-win__hosted');
    w.openBuilt({ title: face.title, icon: 'checkboxMarked', wide: true, sections: [face.root], paint: () => {} }, { back: openHouse, route: 'shopping' });
  }

  /** Every room from anywhere: the phone's old room pages (lights with their
   *  members and scenes, blinds, a fan, the TV and speaker, its readings). */
  function openRooms(back = openHouse) {
    const list = el('div', {
      class: 'hd-win__house',
      children: w.houseRooms().map((r) => chip(r.label || 'Room', () => w.openRoom(r, () => openRooms(back)), { iconName: 'home' })),
    });
    w.openBuilt({ title: 'Rooms', icon: 'home', sections: [list], paint: () => {} }, { back, route: 'rooms', page: true, house: true });
  }

  /** The calendar, where events are also added and changed (window-event.js):
   *  the event sheet's Back comes here, and so does a save. */
  /* The Intercom sheet (window-intercom.js) is code on demand as well: in
   * memory by now unless the tap beat the fetch ahead; then it opens once. */
  let intercomWaiting = false;
  function openIntercom() {
    if (!intercomSheetPart.loaded) {
      if (intercomWaiting) return;
      intercomWaiting = true;
      intercomSheetPart.load().then(() => openIntercom(), (error) => console.error('homeframe: the intercom sheet could not be loaded', error))
        .finally(() => { intercomWaiting = false; });
      return;
    }
    w.openBuilt(intercomSheetPart.loaded.intercomSheet(w), { back: openHouse, route: 'intercom' });
  }

  let calendarWaiting = false;
  function openCalendar() {
    // Its code is on demand (window-calendar.js), and in memory by now unless
    // the tap beat the fetch ahead: then it opens once the code is here, once.
    if (!calendarPart.loaded) {
      if (calendarWaiting) return;
      calendarWaiting = true;
      calendarPart.load().then(() => openCalendar(), (error) => console.error('homeframe: the calendar could not be loaded', error))
        .finally(() => { calendarWaiting = false; });
      return;
    }
    const { calendarSheet } = calendarPart.loaded;
    const nameOf = (id) => friendlyName(w.live.states?.[id], {}, id);
    w.openBuilt(calendarSheet(w.live.api, houseCalendars(), nameOf, {
      open: (built) => w.openBuilt(built, { back: openCalendar, route: 'event' }),
      // A save goes back to the calendar (the stack's, rebuilt with the change), not a second one on top.
      reopen: openCalendar,
      // What this board hides at first, and what this screen has hidden since (core/calendar-owners.js).
      board: w.live.dashboard,
      // A phone has the list: columns a person do not fit its width.
      sideBySide: !w.phone,
      // Its calendars' own states: a school feed's lane, and a feed that could not be read (#129).
      states: () => w.live.states ?? {},
      // The day's meal beside it, where the board offers meals (#129).
      meals: !hidden.has('meals'),
    }), { back: openHouse, route: 'calendar' });
  }

  // Chores (window-chores.js): offered once the server says this house has some.
  // Asked as the menu is set up, not on the first open: offering it until the
  // answer came made the entry appear and then vanish (the kitchen, 2026-11-03).
  // A failed ask offers it, as before, and asks again next time.
  let hasChores = null;
  const askChores = () => {
    choresIo.today().then((v) => { hasChores = (v?.people?.length ?? 0) + (v?.pets?.length ?? 0) > 0; }, () => { hasChores = null; });
  };
  const choresHere = () => {
    if (hasChores === null) askChores();
    return hasChores !== false;
  };
  const openChores = () => w.openBuilt(choresSheet(choresIo, { say: (text) => w.showNote?.(text, 'info') }), { back: openHouse, route: 'chores' });

  // Kitchen timers with no recipe (window-timers.js): on every screen that has the menu.
  // Its code is on demand (`menuSheetsPart`), and in memory by now unless the
  // tap beat the fetch ahead: then the sheet opens once the code is here, once.
  let menuSheetWaiting = false;
  const withMenuSheets = (open) => {
    if (menuSheetsPart.loaded) {
      open(menuSheetsPart.loaded);
      return;
    }
    if (menuSheetWaiting) return;
    menuSheetWaiting = true;
    menuSheetsPart.load().then(open, (error) => console.error('homeframe: the sheet could not be loaded', error))
      .finally(() => { menuSheetWaiting = false; });
  };
  const openTimers = () => withMenuSheets(({ timersSheet }) => w.openBuilt(timersSheet(w.live.api, { say: (text) => w.showNote?.(text, 'info') }), { back: openHouse, route: 'timers' }));

  // The household inbox on this wall (window-inbox.js): offered only in a house
  // that turned its wall approvals on. Asked as the menu is set up and, at most
  // once a minute, as it opens; a failed ask offers nothing. The sheet's code
  // is on demand, so the ask is a plain GET here.
  let inboxWaiting = null; // null: not offered; else how many proposals wait
  let inboxAsked = 0;
  const askInbox = () => {
    if (w.phone || Date.now() - inboxAsked < INBOX_ASK_MS) return;
    inboxAsked = Date.now();
    getJson('/api/wall-inbox').then((v) => { inboxWaiting = v?.enabled ? Number(v.count) || 0 : null; }, () => { inboxWaiting = null; });
  };
  const openInbox = () => withMenuSheets(({ inboxSheet, inboxWallIo }) => w.openBuilt(
    inboxSheet(inboxWallIo, { say: (text) => w.showNote?.(text, 'info'), onCount: (n) => { inboxWaiting = n; } }), { back: openHouse, route: 'inbox' }));

  // Entries this board leaves out of the menu (window.js `menu_hide`).
  const hidden = new Set(config.menu_hide ?? []);
  const shown = (key) => !hidden.has(key);
  if (shown('chores')) askChores();
  askInbox();

  // A screen with a volume (the tablet app; a Pi's answer is a 409) gets it in
  // the menu: in an enclosure its own buttons are out of reach (2026-11-03).
  let volumeNow = null;
  // A wall screen with a speaker or a microphone of its own (a Pi or a PC
  // with a USB speakerphone) gets the same entry, over its own levels and its
  // voice assistant's mute (window-sound.js). Asked once the tablet's answer
  // says this is not one, and again as the menu opens: a speaker can be
  // plugged in, and the admin can change a level, while the board runs.
  let wallSound = null;
  let wallAsked = 0;
  const askWallSound = () => {
    if (volumeNow !== null || !w.live.panelId || !w.live.api?.wallSound || Date.now() - wallAsked < WALL_SOUND_ASK_MS) return;
    wallAsked = Date.now();
    w.live.api.wallSound(w.live.panelId).then((reply) => { wallSound = reply ?? null; }, () => {});
  };
  if (w.live.panelId) {
    const asked = w.live.api?.volume?.(w.live.panelId);
    if (asked) {
      asked.then((reply) => {
        if (hasVolume(reply)) volumeNow = reply.levels ?? {};
        else askWallSound();
      }, askWallSound);
    } else askWallSound();
  }
  let wallSoundWaiting = false;
  function openWallSound() {
    if (!wallSoundPart.loaded) {
      if (wallSoundWaiting) return;
      wallSoundWaiting = true;
      wallSoundPart.load().then(() => openWallSound(), (error) => console.error('homeframe: the volume sheet could not be loaded', error))
        .finally(() => { wallSoundWaiting = false; });
      return;
    }
    w.openBuilt(wallSoundPart.loaded.wallSoundSheet(w, { sound: wallSound, onChange: (s) => { wallSound = s; } }), { back: openHouse, route: 'volume' });
  }
  const hasWallSound = () => Boolean(wallSound && (wallSound.speaker || wallSound.microphone));
  const openWifi = () => withMenuSheets(({ wifiSheet }) => w.openBuilt(wifiSheet(w), { back: openHouse, route: 'wifi' }));

  const openVolume = () => w.openBuilt(
    volumeSheet(w, { levels: volumeNow, onChange: (l) => { volumeNow = l; } }), { back: openHouse, route: 'volume' });

  /** What the house menu offers now, in order: `[label, icon, open, key]`. */
  function houseEntries() {
    askWallSound();
    askInbox();
    const entry = (label, iconName, open, key = null, extra = {}) => ({ label, iconName, open, key: key ?? label.toLowerCase().replace(/[^a-z]+/g, '-'), ...extra });
    // What music mode's entry opens: asked on the press (built ahead) and on the click.
    const musicModeRequest = () => {
      const here = w.roomSpeaker?.() ?? null;
      const name = here ? friendlyName(w.live.states?.[here], {}, here) : '';
      return [w.live, { preferRooms: [name].filter(Boolean) }];
    };
    return [
      // A Guest screen's Wi-Fi card, first: it is what a guest looks for (backend moments/guest.py).
      hasWifiCard() && entry(t('wifi.title'), 'wifi', openWifi, 'wifi'),
      // A phone's own: a photo from its camera roll onto the screens (window-photo.js).
      w.canSendPhoto?.() && entry('Send a photo', 'camera', () => w.openSendPhoto(openHouse), 'photo'),
      houseCameras().length && entry('Cameras', 'camera', openCameraGrid),
      // Music and music mode stay live with Home Assistant away: Homeframe talks to the music server itself.
      w.speakers().length && entry('Music', 'music', () => w.openFindMusic(w.roomSpeaker() ?? w.speakers()[0]), 'music'),
      // Music mode, full screen: the running session, or a new one with this
      // room's speaker preselected. Opt-in — nothing opens it but a tap. It is
      // a detail screen over this menu (the surface arbiter covers the menu and
      // hands it back when music mode closes).
      w.speakers().length && entry(getMusicMode().active ? musicModeLabel() : 'Music mode', 'music',
        () => openMusicMode(...musicModeRequest()), 'music-mode', { intent: musicModeRequest }),
      entry('Watch', 'mediaPlayer', () => w.openWatch(), 'watch'),
      // Where this screen has a microphone to call with (the tablet app, a phone), or missed the doorbell.
      (getIntercom().canCall || getIntercom().missed?.length) && entry(getIntercom().missed?.length ? t('intercom.menu.missed', { count: getIntercom().missed.length }) : t('intercom.title'), 'phone', openIntercom, 'intercom'),
      shown('dinner') && w.live.api?.dinnerReady && housePeople().length > 1 && entry(t('dinner.menu'), 'food', () => callDinner(w), 'dinner'),
      volumeNow !== null && entry(t('sound.title'), 'volumeHigh', openVolume, 'volume'),
      volumeNow === null && hasWallSound() && entry(t('sound.title'), 'volumeHigh', openWallSound, 'volume'),
      shown('shopping') && shoppingList() && entry('Shopping list', 'checkboxMarked', openShopping, 'shopping'),
      shown('recipes') && entry('Recipes', 'list', () => w.openKept(recipesPage()), 'recipes'),
      // The week's meals; its shopping button feeds this board's list.
      shown('meals') && entry('Meals', 'food', () => w.openKept(mealsPage()), 'meals'),
      houseCalendars().length && entry('Calendar', 'calendar', () => openCalendar(), 'calendar'),
      houseWeather() && entry('Weather', 'weather', openWeather, 'weather'),
      housePeople().length && entry('People', 'person', () => openPeople(openHouse), 'people'),
      shown('chores') && choresHere() && entry('Chores', 'checkboxMarked', openChores, 'chores'),
      // What the inbox's reader proposed, for a grown-up's PIN: only where the house turned it on.
      inboxWaiting !== null && entry(inboxWaiting ? t('inboxWall.menu', { count: inboxWaiting }) : t('inboxWall.title'), 'list', openInbox, 'inbox'),
      shown('timers') && w.live.api?.cookTimerStart && entry(t('timers.title'), 'timer', openTimers, 'timers'),
      // `house`: what it opens is all Home Assistant's, so it grays while that is away (window-away.js).
      w.houseClimate().length && entry('Heating & cooling', 'climate', () => w.openClimate(), 'climate', { house: true }),
      w.houseRooms().length && entry('Rooms', 'home', () => openRooms(), 'rooms', { house: true }),
      // Someone's own Homeframe app only (core/app-bridge.js): its Settings screen,
      // last and quiet. A room's screen has no bridge, so never this entry.
      canOpenAppSettings() && entry(t('app.settings'), 'tune', () => openAppSettings(), 'app-settings'),
    ].filter(Boolean);
  }

  /** The menu's chips, made again only when what it offers changed (a label,
   *  an entry come or gone): the same nodes otherwise, so its parked sheet
   *  keeps its tiles. `data-entry` names each for the probes and the deep
   *  links (openPath). */
  function fillHouse(list) {
    const entries = houseEntries();
    const sig = entries.map((e) => `${e.key}:${e.label}`).join('|');
    if (list._sig === sig) {
      paintHouseAway(list);
      return;
    }
    list._sig = sig;
    /* Home Assistant away (window-away.js): the entries that open only its
     * things gray, each marked disabled and answering a press with why, under
     * one line at the top of the menu that says it. The rest stay live. */
    const why = awayReason('hd-win__away--menu');
    const gates = [];
    list.replaceChildren(why, ...entries.map((e) => {
      let gate = null;
      const node = chip(e.label, () => (gate?.blocked() ? w.showNote?.(awayWords(), 'info') : e.open()), { iconName: e.iconName });
      node.dataset.entry = e.key;
      if (e.house) gates.push(gate = houseGate(node, { own: true }));
      // A press on its way to a tap builds what it opens ahead (music mode: ./music-mode/intent.js).
      if (e.intent) musicModePress(node, e.intent);
      return node;
    }));
    list._away = { why, gates };
    houseList = list;
    paintHouseAway(list);
  }

  let houseList = null;
  function paintHouseAway(list) {
    const { why, gates } = list._away ?? {};
    if (!why) return;
    for (const gate of gates) gate.paint();
    const on = gates.some((gate) => gate.blocked());
    if (on) setText(why, t('house.away.some'));
    why.hidden = !on;
  }
  w.awayPainters?.add(() => houseList && paintHouseAway(houseList));

  /* A menu that is already open: the Intercom entry comes or goes when this
   * screen's switch changes (the backend's `intercom` refresh), without a
   * reopen. `fillHouse` leaves the chips alone when nothing changed; when
   * something did, focus goes back to the same entry. */
  onIntercom(() => {
    const list = houseList;
    if (!list?.isConnected) return;
    const focused = list.contains(document.activeElement) ? document.activeElement.dataset?.entry : null;
    fillHouse(list);
    if (focused && !list.contains(document.activeElement)) list.querySelector(`[data-entry="${focused}"]`)?.focus?.();
  });

  /** The house menu as a kept page (window-open.js openKept): built once
   *  (ahead, in idle time), its sheet parked and rastered while closed.
   *  Built fresh on every open, its 1728x972 sheet of chips over a
   *  full-screen backdrop was laid out and rastered in the open's first
   *  frame: a 100-150 ms gap right after it, every open, on the kitchen Pi 5
   *  (GPU tasks of 45/22/21 ms, 2026-11-27). `light`: cheap to build, so an
   *  open before it was built ahead builds it then, never an empty sheet. */
  const housePage = () => ({ key: 'house', className: 'hd-win__house', title: 'House', icon: 'home', extraClass: 'is-entity', light: true,
    build: () => {
      const node = el('div', { class: 'hd-win__house' });
      fillHouse(node);
      // Put back while parked: what it offers now, rastered ahead.
      return { node, paint: () => {}, home: () => fillHouse(node) };
    } });

  function openHouse() {
    // The root of every task the menu holds: a page, so each entry slides in over it and Back is here.
    w.openKept(housePage(), { then: (page) => fillHouse(page.node) });
  }

  const openWeather = () => w.openBuilt(weatherSheet(houseWeather(),
    () => ({ daily: w.daily, hourly: w.hourly }), dayWeatherLine), { back: openHouse, route: 'weather' });

  /* Deep links within the panel (UI-QUALITY §6): a path of routes, opened level
   * by level so Back walks it ("house/rooms" is the menu with Rooms over it).
   * `?nav=house/calendar` on the panel's URL opens it once at mount (window.js). */
  const routes = {
    house: () => openHouse(),
    cameras: () => openCameraGrid(),
    music: () => w.speakers().length && w.openFindMusic(w.roomSpeaker() ?? w.speakers()[0]),
    watch: () => w.openWatch(),
    shopping: () => shown('shopping') && shoppingList() && openShopping(),
    recipes: () => w.openKept(recipesPage()),
    meals: () => w.openKept(mealsPage()),
    calendar: () => openCalendar(),
    weather: () => houseWeather() && openWeather(),
    people: () => openPeople(openHouse),
    chores: () => openChores(),
    timers: () => openTimers(),
    inbox: () => inboxWaiting !== null && openInbox(),
    climate: () => w.openClimate(),
    rooms: () => openRooms(),
    wifi: () => hasWifiCard() && openWifi(),
  };
  function openPath(path) {
    const parts = String(path ?? '').split('/').map((p) => p.trim()).filter(Boolean);
    for (const part of parts) {
      const [name, arg] = part.split(':');
      if (name === 'room' && arg) {
        const room = w.houseRooms().find((r) => r.label === decodeURIComponent(arg));
        if (room) w.openRoom(room, () => openRooms());
      } else if (name === 'camera' && arg) {
        w.openCamera(decodeURIComponent(arg), openCameraGrid);
      } else routes[name]?.();
    }
  }

  // Built ahead in idle time (window-open.js warmNext), first what the kitchen
  // opens most: the menu, the meal plan, then the recipe book.
  // Not on a board that hides them.
  // The house menu first of all: every way into the rest is through it.
  w.warmers.unshift(() => housePage(), ...[shown('meals') && (() => mealsPage()), shown('recipes') && (() => recipesPage()),
    houseCameras().length > 0 && (() => camerasPage())].filter(Boolean));

  const moreButton = el('button', {
    class: 'hd-win__more',
    attrs: { type: 'button', 'data-control': '', 'aria-label': 'More' },
    children: [glyph('dotsVertical')],
    on: { click: () => openHouse() },
  });

  /** The car on its own (a phone's car card): what the People sheet has under the family. */
  function openCar() {
    const part = carPart();
    // Every line and the charge switch are Home Assistant's: held while it is away.
    if (part) openHosted(config.car?.name ?? 'Car', 'car', [part], null, null, true);
  }

  Object.assign(w, { allOf, openHouse, openPeople, openRooms, openCar, openPath, personName, faceImage, moreButton });
}
