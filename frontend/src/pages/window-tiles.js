/**
 * The window's tiles (pages/window.js): what each one says from live state, and
 * the face's part that builds them, swaps the room's for the house's off the
 * dock, and paints them without rebuilding what has not changed.
 */

import { tileAllowed } from '../core/features.js';
import { WALL_ROW, decide, hasTime, outsideTime } from '../core/arrange.js';
import { levelViz } from './window-viz.js';
import { el, NAME } from '../core/dom.js';
import { decodeWithin } from '../core/picture-bg.js';
import {
  cachedStill, heldStill, heldStillStale, heldStillTaken, holdStill, loadSnapshot, markNoPicture, markStale, paintStill, releaseStill,
} from '../core/snapshot.js';
import { brightnessToPercent, formatTime, isolate } from '../core/format.js';
import { t as tr } from '../core/i18n.js';
import { petMeal } from '../core/pets.js';
import { avatarStyle } from '../core/people.js';
import { getJson, postJson } from '../runtime/api.js';
import { groupOf, playerPhase } from '../core/playing.js';
import { glyph, idOf, isTvTile, snapshotFor } from './window-common.js';
import { roomName, shareable } from './window-media.js';
import { roomReadingOf, stateWords } from './window-parts.js';
import { clockText, remainingSeconds, setPointText } from './window-sheets.js';
import { onHaAway } from '../core/health.js';
import { awayReason, awayWords, houseGate, tileNeedsHouse } from './window-away.js';
import { customTile } from './window-custom.js';

const TILE_ICON = {
  light: 'light', cover: 'cover', media: 'music', climate: 'climate', fan: 'fan', scene: 'tune',
  camera: 'camera', page: 'list', timer: 'timer', entity: 'sensor', pets: 'food',
};

/** How long a speaker tile that was playing waits before it says the music stopped. */
const MEDIA_GAP_MS = 12_000;

/** How long a tile's "only show when..." must say no before the tile goes (#121).
 *  Showing is at once; going waits, so a motion sensor blinking off between
 *  two movements does not make the row jump. A closed time window is at once. */
export const HIDE_HOLD_MS = 60_000;

const SIZED = new Set(['s', 'l']);

/** How long after the tile marks a pet fed a second tap takes it back (#136). */
export const PET_UNDO_MS = 10_000;
/** The pets' photos a Pets fed tile shows in place of its icon. */
const PET_FACES = 3;

/** How often a board with the Pets fed tile reads the feedings again. */
const PETS_REFRESH_MS = 3 * 60_000;
/** A feeding inside this long of the last one is asked for twice (the server's rule too). */
const FED_RECENTLY_MS = 2 * 3600_000;

/** What a tile says, from live state. */
export function tileValue(tile, states, ctx = {}) {
  const frigate = ctx.frigate ?? null;
  const ids = tile.entities ?? (tile.entity ? [tile.entity] : []);
  const list = ids.map((id) => states?.[id]).filter(Boolean);
  switch (tile.kind) {
    case 'light': {
      const on = list.filter((s) => s.state === 'on');
      if (!list.length) return { value: '—' };
      if (!on.length) return { value: 'Off' };
      const levels = on.map((s) => brightnessToPercent(s.attributes?.brightness)).filter((v) => v > 0);
      const level = levels.length ? Math.round(levels.reduce((a, b) => a + b, 0) / levels.length) : 100;
      return { value: `${level}`, unit: '%', on: true, bar: level };
    }
    case 'cover': {
      // Open by where it is, not by which way it is going: a blind being trimmed
      // reports opening, open, closing within a second, and counting the word
      // made the kitchen's "6 open" read 5, 4, 5, 6 every few minutes (recorded
      // 2026-10-28). Without a position, anything but closed counts.
      const open = list.filter((s) => {
        const at = Number(s.attributes?.current_position);
        return Number.isFinite(at) ? at > 0 : s.state !== 'closed' && s.state !== 'unavailable' && s.state !== 'unknown';
      });
      return { value: open.length ? `${open.length} open` : 'Closed' };
    }
    case 'media': {
      const s = list[0];
      if (!s) return { value: '—' };
      // The house's one definition of playing (core/playing.js): buffering counts.
      const phase = playerPhase(s);
      // A soundbar on the TV input reports "playing TV Audio" with the TV off as
      // much as on: say what it is, unlit, rather than music playing.
      // (Speakers only: a TV tile playing an app is its title.)
      const speaker = (ctx.speakers ?? []).includes(tile.entity);
      if (phase === 'playing' && speaker && !shareable(s)) return { value: 'TV sound' };
      if (phase === 'playing') return { value: isolate(s.attributes?.media_title) || 'Playing', on: true };
      // Joined to a group led elsewhere: the leader has the title.
      // Only a speaker is "playing elsewhere": a TV tile is about its TV.
      // Music elsewhere is music that could come here: another room's TV sound
      // made the kitchen say "Living room playing" with the TV off.
      const others = !speaker ? [] : (ctx.speakers ?? []).filter((id) => id !== tile.entity && playerPhase(states?.[id]) === 'playing' && shareable(states?.[id]));
      const leader = others.find((id) => groupOf(states[id], id).includes(tile.entity));
      if (leader) return { value: isolate(states[leader].attributes?.media_title) || 'Playing', on: true };
      const shown = others.find((id) => shareable(states[id])) ?? others[0];
      if (shown && phase !== 'paused') return { value: isolate(roomName(states[shown], shown)), unit: ' playing' };
      return { value: { paused: 'Paused', idle: 'Ready', off: 'Off' }[phase] ?? '—' };
    }
    case 'climate': {
      const s = list[0];
      // A room sensor after the thermostat (`entities: [climate, sensor]`): what it is in
      // *this* room. The bedside's "Heat 70°" was the set point of a thermostat a floor
      // away; beside it now, "67° here" from the bedroom's own sensor (2026-11-02).
      const here = roomReadingOf(list.slice(1));
      const unit = here === null ? undefined : ` · ${here}° here`;
      // "Off", the set point ("68°", a range "66–74°"), else the mode in words, never "heat_cool".
      if (!s || s.state === 'off') return { value: s ? 'Off' : '—', unit };
      return { value: setPointText(s.attributes) ?? stateWords(s), unit };
    }
    case 'fan': {
      const s = list[0];
      if (!s || s.state !== 'on') return { value: 'Off' };
      const pct = s.attributes?.percentage;
      const step = s.attributes?.percentage_step;
      return { value: pct && step ? `Speed ${Math.round(pct / step)}` : 'On', on: true };
    }
    case 'timer': {
      const s = list[0];
      if (!s || s.state === 'idle') return { value: 'Start' };
      // Counted from when it finishes, as the timer's sheet does: Home
      // Assistant's `remaining` is the duration it started with and does not
      // move, so the kitchen's tile said 01:00 for the whole minute while its
      // sheet counted down (2026-11-27). The tile repaints every second while
      // one runs (installTiles).
      const secs = remainingSeconds(s, ctx.now ?? Date.now());
      const remaining = secs === null ? '' : clockText(secs);
      return { value: s.state === 'paused' ? `Paused ${remaining}` : remaining || 'Running', on: true, ticking: s.state === 'active' };
    }
    case 'camera':
      // Refreshed every fifteen seconds (ctx.snapTick): a fixed URL is a
      // picture the browser keeps — the front door showed 9 AM at 9 PM.
      return { value: 'Live', image: frigate && tile.camera ? snapshotFor(frigate, tile.camera, ctx.snapTick) : null };
    case 'pets': {
      // Pets fed (#157): the house's pets and today's feedings (chores/), as
      // the face last read them (`ctx.pets`); null until the first read.
      const pets = ctx.pets;
      if (!Array.isArray(pets)) return { value: '—' };
      if (!pets.length) return { value: tr('pets.tile.none') };
      const now = new Date(ctx.now ?? Date.now());
      const meals = pets.map((pet) => petMeal(pet, now));
      // Their photos (#136), from People, in place of the bowl; none without one.
      const faces = pets.filter((pet) => pet.photo_url).slice(0, PET_FACES)
        .map((pet) => ({ url: pet.photo_url, crop: pet.crop ?? null }));
      const withFaces = (value) => (faces.length ? { ...value, faces } : value);
      if (pets.length > 1) {
        const fed = meals.filter((meal) => meal.fed).length;
        return withFaces({ value: tr('pets.tile.count', { fed, count: pets.length }), on: fed === pets.length });
      }
      const [meal] = meals;
      if (meal.fed) {
        const by = meal.last.by_name ? ` · ${isolate(meal.last.by_name)}` : undefined;
        return withFaces({ value: tr('pets.tile.fed', { time: formatTime(new Date(meal.last.at)) }), unit: by, on: true });
      }
      if (meal.waiting && meal.next) {
        const [h, m] = meal.next.split(':').map(Number);
        return withFaces({ value: tr('pets.tile.next', { time: formatTime(new Date(2000, 0, 1, h, m)) }) });
      }
      return withFaces({ value: tr('pets.tile.notFed') });
    }
    case 'scene':
      return { value: tile.value ?? 'Set' };
    case 'page':
      return { value: tile.value ?? 'Open' };
    default: {
      return { value: stateWords(list[0]) };
    }
  }
}

/**
 * The pets' round photos in a tile's label, in place of its icon (#136): drawn
 * again only when the photos change; none puts the icon back. A photo that
 * fails to load is left out.
 */
export function paintTileFaces(label, faces) {
  const list = Array.isArray(faces) ? faces : [];
  const key = list.map((face) => face.url).join('|');
  if ((label.dataset.faces ?? '') === key) return;
  label.dataset.faces = key;
  label.querySelector('.hd-win__tile-faces')?.remove();
  label.classList.toggle('has-faces', Boolean(list.length));
  if (!list.length) return;
  const row = el('span', {
    class: 'hd-win__tile-faces',
    attrs: { 'aria-hidden': 'true' },
    children: list.map((face) => el('span', {
      class: 'hd-win__tile-face',
      children: [el('img', {
        attrs: { alt: '', decoding: 'async', src: face.url },
        style: avatarStyle(face),
        on: { error: (event) => event.target.parentElement?.remove() },
      })],
    })),
  });
  label.prepend(row);
}

/** One tile: its icon and label, its value, its bar (a phone's Quick grid builds them too).
 *  A tile that needs Home Assistant carries its reason line and its gate
 *  (window-away.js): the caller paints `gate` with the tile, and `say` is where
 *  a press on a grayed tile says why. */
export function tileButton(tile, onClick, extraClass = null, say = null) {
  const iconName = tile.icon ?? (isTvTile(tile) ? 'mediaPlayer' : TILE_ICON[tile.kind] ?? TILE_ICON.entity);
  const label = el('div', { class: 'hd-win__tile-label', children: [glyph(iconName), el('span', { text: tile.label ?? '', attrs: { ...NAME } })] });
  const value = el('div', { class: 'hd-win__tile-value' });
  const bar = el('div', { class: 'hd-win__tile-bar' });
  const why = awayReason();
  let gate = null;
  const node = el('button', {
    class: ['hd-win__tile', `hd-win__tile--${tile.kind}`, extraClass],
    attrs: { type: 'button', 'data-control': '' },
    children: [label, value, why, bar, levelViz()],
    on: {
      click: (event) => {
        // Grayed: the press is answered with the reason, and goes nowhere.
        if (gate.blocked()) say?.(awayWords());
        else onClick(event);
      },
    },
  });
  // A small tile has room for two words; the sentence is its description.
  gate = houseGate(node, { reason: why, needs: tileNeedsHouse(tile), own: true, short: tile.size === 's' });
  return { tile, node, value, bar, label, gate };
}

/** The tiles part of a window face: `w` is the face's shared state (pages/window.js). */
export function installTiles(w) {
  const { config, root, tilesNode } = w;

  // A size the board's arrangement gave it (#121, core/arrange.js): small and
  // large against the row's medium. A board with no sizes keeps the row as it was.
  const buildTile = (tile) => {
    // A custom tile (#42) is a card with a sandboxed frame, not a button.
    if (tile.kind === 'custom') {
      const made = customTile(tile, w);
      if (tile.when) Object.assign(made, { rule: tile.when, shown: null, noSince: null });
      return made;
    }
    const built = tileButton(tile, () => w.activate(tile), SIZED.has(tile.size) ? `hd-win__tile--size-${tile.size}` : null,
      (text) => w.showNote?.(text, 'info'));
    if (tile.when) Object.assign(built, { rule: tile.when, shown: null, noSince: null });
    return built;
  };
  // A tile whose feature the house switched off is not drawn (core/features.js).
  w.roomTiles = (config.tiles ?? []).filter(tileAllowed).slice(0, WALL_ROW).map((tile) => buildTile(tile));
  w.handTiles = (config.handheld?.tiles ?? []).filter((tile) => tileAllowed(tile) && tile.kind !== 'custom').slice(0, 8).map((tile) => buildTile(tile));
  w.tiles = w.roomTiles;
  tilesNode.classList.toggle('is-sized', w.roomTiles.some((t) => SIZED.has(t.tile.size)));
  // A rule with a time window is decided again on the minute (pages/window.js).
  w.timedTiles = [...w.roomTiles, ...w.handTiles].some((t) => hasTime(t.rule));
  /* "Only show when..." (#121): decided before the first paint, from the
   * states the face mounts with, so a tile a rule hides is never drawn and
   * then taken away. Undecided (its entity missing or unavailable, as while
   * Home Assistant restarts) keeps what the tile showed; first time, it shows. */
  function applyRules(list, states, now = new Date()) {
    let wait = Infinity;
    for (const t of list) {
      if (!t.rule) continue;
      const said = decide(t.rule, states, now);
      let show = said === null ? (t.shown ?? true) : said;
      if (show || t.shown === null || outsideTime(t.rule, now)) t.noSince = null;
      else if (t.shown) {
        t.noSince ??= Date.now();
        const left = HIDE_HOLD_MS - (Date.now() - t.noSince);
        if (left > 0) {
          show = true;
          wait = Math.min(wait, left);
        }
      }
      if (t.shown !== show) {
        t.shown = show;
        t.node.hidden = !show;
      }
    }
    clearTimeout(w.ruleTimer);
    if (wait !== Infinity) w.ruleTimer = setTimeout(() => paintTiles(w.live.states), wait + 50);
  }
  /* A phone-sized glass draws the tiles two to a row and gives one left alone
   * at the end the whole row (pages/pocket.css `is-odd-out`). Counted among the
   * tiles that show: a tile a rule hides takes no place (#149), and a large
   * tile is a row of its own. */
  function markOdd(list) {
    let alone = null;
    let column = 0;
    for (const t of list) {
      if (t.node.hidden) continue;
      if (t.tile.size === 'l') {
        alone = null;
        column = 0;
      } else {
        alone = column === 0 ? t : null;
        column = 1 - column;
      }
    }
    for (const t of list) t.node.classList.toggle('is-odd-out', t === alone);
  }
  applyRules([...w.roomTiles, ...w.handTiles], w.live?.states ?? {});
  markOdd(w.roomTiles);
  markOdd(w.handTiles);


  function paintHandheld(states) {
    const entity = idOf(config.handheld);
    // The tablet app's own word on its charger first (`ownPlugged`): at once,
    // and without Home Assistant. The entity is for a tablet that cannot say
    // (Fully), or a board that names another sensor.
    const own = ownPlugged();
    const unplugged = own !== undefined ? !own : Boolean(entity && states?.[entity]?.state === 'off');
    const off = Boolean(w.handTiles.length && unplugged);
    root.classList.toggle('is-handheld', off);
    w.tiles = off ? w.handTiles : w.roomTiles;
  }

  function paintTiles(states) {
    applyRules(w.tiles, states);
    markOdd(w.tiles);
    for (const t of w.tiles) {
      // A custom tile hears of its own entities through its bridge, and draws itself.
      if (t.custom) {
        t.custom.paint(states);
        continue;
      }
      // Home Assistant away: grayed, with why (window-away.js); back by itself.
      t.gate.paint();
      const v = holdThroughGap(t, tileValue(t.tile, states, { frigate: w.live.frigate, speakers: w.speakers(), snapTick: w.snapTick, pets: w.pets }));
      t.ticking = Boolean(v.ticking);
      if (t.last !== `${v.value}|${v.unit ?? ''}`) {
        t.last = `${v.value}|${v.unit ?? ''}`;
        t.value.replaceChildren(el('span', { text: v.value }), ...(v.unit ? [el('small', { text: v.unit })] : []));
      }
      t.node.classList.toggle('is-on', Boolean(v.on));
      if (t.tile.kind === 'pets') paintTileFaces(t.label, v.faces);
      const width = v.bar ? `${v.bar}%` : '0';
      if (t.bar.style.width !== width) {
        t.bar.style.width = width;
        // The same level for a theme's ring or dial (window-viz.js).
        t.node.style.setProperty('--hd-win-level', String((v.bar || 0) / 100));
        t.node.classList.toggle('has-level', Boolean(v.bar));
      }
      if (v.image && t.image !== v.image) {
        // Decoded off-screen first: swapping a background to a URL still
        // loading blanks the tile until it lands — a blink every refresh.
        // Fetched, not set as a URL: the answer says when the picture was
        // taken when it is an old copy (core/snapshot.js), and the tile says so.
        t.image = v.image;
        const want = v.image;
        /* Nothing on the tile yet (a board just mounted, a page just loaded):
         * the still this panel already holds, else the service worker's last
         * one, at once; the fresh one cross-fades over it when it comes. An
         * empty tile waited ~300-500 ms for the camera (uiqa crawl, 2026-11-27). */
        if (!t.node.style.backgroundImage) {
          const held = heldStill(want);
          if (held) {
            paintStill(t.node, held, { instant: true });
            // How old it is, in the same frame as the picture (not a fetch later).
            const taken = heldStillTaken(want);
            if (Number.isFinite(taken)) t.shownAt = taken;
            markStale(t.node, heldStillStale(want));
          } else {
            cachedStill(want).then((copy) => {
              if (!copy || t.image !== want || t.node.style.backgroundImage) return;
              paintStill(t.node, copy.src);
              t.shownAt = copy.stale ?? Date.now();
              markStale(t.node, copy.stale);
            });
          }
        }
        loadSnapshot(want).then(({ src, stale }) => {
          if (t.image !== want) {
            URL.revokeObjectURL(src);
            return;
          }
          /* Decoded, not merely loaded, before it is drawn (MOT-9): `onload`
           * let the cross-fade start on a picture still being decoded. */
          const next = new Image();
          next.src = src;
          decodeWithin(next).then(() => {
            if (t.image !== want) {
              URL.revokeObjectURL(src);
              return;
            }
            const old = t.objectUrl;
            t.objectUrl = src;
            // When this picture was taken: now, or the old copy's own time.
            t.shownAt = stale ?? Date.now();
            paintStill(t.node, src);
            holdStill(want, src, { taken: t.shownAt });
            if (old) {
              releaseStill(old);
              URL.revokeObjectURL(old);
            }
            markStale(t.node, stale);
          }, () => {
            // A picture that does not decode: the one shown stays.
            URL.revokeObjectURL(src);
          });
        }, () => {
          // No picture: the last one stays, said to be old, while it is
          // recent; after that the tile says the camera is not answering
          // rather than showing an old still as live (core/snapshot.js).
          if (t.image !== want) return;
          if (markNoPicture(t.node, t.objectUrl ? t.shownAt : NaN) && t.objectUrl) {
            releaseStill(t.objectUrl);
            URL.revokeObjectURL(t.objectUrl);
            t.objectUrl = null;
            t.shownAt = null;
          }
        });
      }
    }
    // A running timer counts down on the tile: one repaint a second while any runs.
    clearTimeout(w.tileTick);
    if (w.tiles.some((t) => t.tile.kind === 'timer' && t.ticking)) {
      w.tileTick = setTimeout(() => paintTiles(w.live.states), 1000 - (Date.now() % 1000) + 20);
    }
    // The set only changes on and off the dock; never re-insert the same nodes.
    if (w.changed('tiles', w.tiles === w.handTiles ? 'hand' : 'room')) tilesNode.replaceChildren(...w.tiles.map((t) => t.node));
  }

  /* Music going quiet for a moment is not music stopping. The living room's
   * speaker drops to idle for five seconds every ten minutes on its own
   * (recorded 2026-10-28), and between tracks players do the same, so the
   * speaker tile flipped "Living room playing" -> "Ready" -> back. A tile that
   * was playing keeps saying so until the quiet has lasted MEDIA_GAP_MS. */
  function holdThroughGap(t, v) {
    if (t.tile.kind !== 'media') return v;
    const playing = Boolean(v.on) || v.unit === ' playing';
    if (playing) {
      t.playing = v;
      t.quietSince = null;
      return v;
    }
    if (!t.playing) return v;
    const now = Date.now();
    t.quietSince ??= now;
    if (now - t.quietSince >= MEDIA_GAP_MS) {
      t.playing = null;
      return v;
    }
    clearTimeout(t.gapTimer);
    t.gapTimer = setTimeout(() => paintTiles(w.live.states), MEDIA_GAP_MS - (now - t.quietSince) + 50);
    return t.playing;
  }

  /* Pets fed (#157): a board with the tile reads the pets and today's
   * feedings from the chores (the same answer the chores sheet draws), on
   * mount, every few minutes and after a tap. A board without the tile asks
   * nothing. The minute's repaint (`timedTiles`) moves it on at a meal time. */
  const petsIo = w.petsIo ?? {
    today: () => getJson('/api/chores/today'),
    fed: (petId, again) => postJson(`/api/chores/pets/${encodeURIComponent(petId)}/fed`, { again }),
    undo: (petId) => postJson(`/api/chores/pets/${encodeURIComponent(petId)}/fed`, { undo: true }),
  };
  const hasPetsTile = [...w.roomTiles, ...w.handTiles].some((t) => t.tile.kind === 'pets')
    || (Array.isArray(config.phone?.quick) && config.phone.quick.some((tile) => tile?.kind === 'pets'));
  let armedPet = null;
  let armedTimer = null;
  // The pet this tile just marked fed, and until when a tap takes it back (#136).
  let undoable = null;
  // A phone draws the board's tiles in its own Quick card (window-phone.js).
  const repaintPets = () => (w.phone ? w.paintPhone?.(w.live.states) : paintTiles(w.live.states));
  async function refreshPets() {
    if (!hasPetsTile) return;
    try {
      const view = await petsIo.today();
      w.pets = Array.isArray(view?.pets) ? view.pets : [];
    } catch {
      // What was last read stays: a feeding from this morning is still true.
      w.pets ??= null;
    }
    repaintPets();
  }
  /** A press on the tile. One pet: it is fed (a second feeding soon after
   *  the last is asked for twice, as on the chores sheet), and a tap in the
   *  few seconds after takes that back (#136). Several: the chores sheet,
   *  where each has its row. */
  async function feedPets() {
    const pets = Array.isArray(w.pets) ? w.pets : [];
    if (pets.length !== 1) {
      if (pets.length) w.openPath?.('chores');
      else void refreshPets();
      return;
    }
    const [pet] = pets;
    if (undoable && undoable.id === pet.id && Date.now() < undoable.until) {
      undoable = null;
      try {
        const view = await petsIo.undo(pet.id);
        if (Array.isArray(view?.pets)) w.pets = view.pets;
        w.showNote?.(tr('pets.tile.undone', { name: pet.name }), 'info');
      } catch (error) {
        w.showNote?.(error?.message && error.status < 500 ? error.message : tr('chores.notSaved'), 'info');
      }
      repaintPets();
      return;
    }
    undoable = null;
    const last = pet.fed?.[pet.fed.length - 1];
    const recent = last && Date.now() - new Date(last.at).getTime() < FED_RECENTLY_MS;
    if (recent && armedPet !== pet.id) {
      armedPet = pet.id;
      clearTimeout(armedTimer);
      armedTimer = setTimeout(() => { armedPet = null; }, 4000);
      w.showNote?.(tr('pets.tile.again', { name: pet.name, time: formatTime(new Date(last.at)) }), 'info');
      return;
    }
    const again = armedPet === pet.id;
    armedPet = null;
    try {
      const view = await petsIo.fed(pet.id, again);
      if (Array.isArray(view?.pets)) w.pets = view.pets;
      undoable = { id: pet.id, until: Date.now() + PET_UNDO_MS };
      w.showNote?.(tr('pets.tile.marked', { name: pet.name }), 'info');
    } catch (error) {
      w.showNote?.(error?.message && error.status < 500 ? error.message : tr('chores.notSaved'), 'info');
    }
    repaintPets();
  }
  if (hasPetsTile) {
    w.timedTiles = true;
    w.petsTimer = setInterval(refreshPets, PETS_REFRESH_MS);
    void refreshPets();
  }

  Object.assign(w, { paintHandheld, paintTiles, feedPets, refreshPets });

  // A dock change repaints now, not on the next state batch.
  const onPower = () => {
    paintHandheld(w.live.states);
    paintTiles(w.live.states);
  };
  globalThis.addEventListener?.(POWER_EVENT, onPower);
  // Home Assistant going away or coming back repaints now too: with it away
  // there is no state batch to wait for.
  const stopAway = onHaAway(() => paintTiles(w.live.states));
  w.stopPower = () => {
    stopAway();
    clearTimeout(w.tileTick);
    clearTimeout(w.ruleTimer);
    clearInterval(w.petsTimer);
    clearTimeout(armedTimer);
    globalThis.removeEventListener?.(POWER_EVENT, onPower);
  };
}

/**
 * The Homeframe tablet app says whether it is on its charger: it sets
 * `window.__hfPlugged` and raises `homeframe-power` (KioskActivity) when the
 * page loads and on every plug change. Seconds sooner than the report that
 * reaches Home Assistant (every 30 s) and back. `undefined` anywhere else.
 */
export const POWER_EVENT = 'homeframe-power';

export function ownPlugged() {
  const v = globalThis.__hfPlugged;
  return typeof v === 'boolean' ? v : undefined;
}
