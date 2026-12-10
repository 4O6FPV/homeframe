/**
 * The window's sheets for one thing at a time (Phase 5, Direction B).
 *
 * The window used to hand anything it had no sheet for to the classic
 * full-screen detail (`openMoreInfo`): a light's color, the climate, the fan,
 * a timer, a TV, the locks — and a camera tile jumped to the old Cameras page.
 * Each of those cut in over a black frame in a different design, which is the
 * flash the household kept seeing. Every one of them has its own sheet here,
 * in the window's language, opened in place over the picture; nothing the
 * window shows leaves it.
 *
 * A builder takes the live context and returns
 *   { title, icon, sections: [Node], paint(states), destroy?() }
 * and the window wraps it in its sheet frame (window-parts.js `sheetFrame`).
 * Painters write only what changed (setText, class toggles): a sheet is under
 * a finger, and a node pulled out mid-tap is a tap lost (window.js `changed`).
 */

import { refreshGlass } from '../core/glass.js';
import { afterDrawn } from '../core/layer.js';
import { decodeWithin } from '../core/picture-bg.js';
import { el, setText } from '../core/dom.js';
import { brightnessToPercent, friendlyName, isolate } from '../core/format.js';
import { playerPhase } from '../core/playing.js';
import { dimTarget, gestureTargets } from '../core/levels.js';
import { rangeOf, rangeServiceData, rangeText, stepRange } from '../core/setpoints.js';
import { createSlider } from '../core/slider.js';
import { createRemote } from './window-media.js';
import { HVAC_WORDS, chip, chips, hasNumber, label, optimistic, roomReadingOf, row, rowLevel, rowName, rows, section, sheetNote, stateWords, switchButton } from './window-parts.js';
import { refusalWords } from '../core/access.js';
import { formatLocale } from '../core/i18n.js';
import { getIntercom } from '../core/intercom.js';

const call = (live, domain, service, entityId, serviceData = {}) =>
  live.callService?.(domain, service, { target: { entity_id: entityId }, serviceData });

/** A big value and a caption: a set temperature, a countdown, a lock's state. */
function bigValue() {
  const value = el('div', { class: 'hd-win__big-value' });
  const caption = el('div', { class: 'hd-win__big-caption' });
  return { root: el('div', { class: 'hd-win__big', children: [value, caption] }), value, caption };
}

/** A labeled on/off switch row. */
function switchRow(text, onToggle, isOn = () => false) {
  const hold = optimistic();
  let repaint = () => {};
  const sw = switchButton(text, () => {
    // From what the switch shows: a second tap before HA answers undoes the first.
    hold.press(!hold.shown(isOn()));
    repaint();
    onToggle();
  });
  const level = rowLevel();
  return {
    row: row([rowName(text), level, sw], ['hd-win__row--solo']),
    sw,
    level,
    hold,
    onRepaint(fn) { repaint = fn; },
  };
}

function slider(text, extraClass, onCommit, { min = 0, max = 100, step = 1 } = {}) {
  const s = createSlider({ value: min, min, max, step, label: text, onCommit });
  s.root.classList.add('hd-win__master', extraClass);
  return s;
}

const SWATCHES = [
  ['Warm', [30, 70]], ['Peach', [20, 55]], ['Red', [0, 100]], ['Orange', [28, 100]],
  ['Green', [120, 80]], ['Teal', [175, 80]], ['Blue', [220, 90]], ['Purple', [275, 80]], ['Pink', [320, 70]],
];

/* --- one light: its switch, level, white and color ---------------------- */
export function lightSheet(live, id) {
  const st = () => live.states?.[id];
  const modes = st()?.attributes?.supported_color_modes ?? [];
  const toggle = switchRow('On', () => call(live, 'light', 'toggle', id), () => st()?.state === 'on');
  const targets = gestureTargets(() => dimTarget(id, live.states));
  const level = slider('Brightness', 'hd-win__master--light', (v) => call(live, 'light', 'turn_on', targets(), { brightness_pct: v }), { min: 1 });
  const children = [toggle.row, level.root];
  let white = null;
  if (modes.includes('color_temp')) {
    const a = st()?.attributes ?? {};
    const min = a.min_color_temp_kelvin ?? 2000;
    const max = a.max_color_temp_kelvin ?? 6500;
    white = slider('White', 'hd-win__master--white', (v) => call(live, 'light', 'turn_on', id, { color_temp_kelvin: v }), { min, max, step: 50 });
    children.push(label('White'), white.root);
  }
  if (modes.some((m) => ['hs', 'xy', 'rgb', 'rgbw', 'rgbww'].includes(m))) {
    children.push(label('Color'), el('div', {
      class: 'hd-win__swatches',
      children: SWATCHES.map(([name, hs]) => el('button', {
        class: 'hd-win__swatch',
        attrs: { type: 'button', 'aria-label': name, 'data-control': '' },
        style: { background: `hsl(${hs[0]} ${Math.max(45, hs[1])}% 60%)` },
        on: { click: () => call(live, 'light', 'turn_on', id, { hs_color: hs }) },
      })),
    }));
  }
  const built = {
    title: friendlyName(st(), {}, id),
    icon: 'light',
    sections: children,
    paint(states) {
      const s = states?.[id];
      const real = s?.state === 'on';
      const on = toggle.hold.shown(real);
      toggle.sw.classList.toggle('is-on', on);
      setText(toggle.level, on ? (real ? `${brightnessToPercent(s.attributes?.brightness) || 100}%` : 'On') : 'Off');
      if (real === on) level.setValue(on ? brightnessToPercent(s.attributes?.brightness) || 100 : 0);
      if (white && s?.attributes?.color_temp_kelvin) white.setValue(s.attributes.color_temp_kelvin);
    },
  };
  toggle?.onRepaint(() => built.paint(live.states));
  return built;
}

/* --- climate: the set point, big, with a step either side ------------------ */
const HVAC_LABEL = HVAC_WORDS;

/** "68°", or a range unit's "66–74°", or null when the unit has no set point to show. */
export function setPointText(attributes = {}) {
  if (hasNumber(attributes.temperature)) return `${Math.round(attributes.temperature)}°`;
  if (hasNumber(attributes.target_temp_low) && hasNumber(attributes.target_temp_high)) {
    return `${Math.round(attributes.target_temp_low)}–${Math.round(attributes.target_temp_high)}°`;
  }
  return null;
}

export function climateSheet(live, id, { reading = [] } = {}) {
  const st = () => live.states?.[id];
  const big = bigValue();
  const stepOf = () => Number(st()?.attributes?.target_temp_step) || 1;
  // The set point and the mode answer the finger, not the round trip (0.5-0.7 s
  // to Home Assistant and back read as a missed tap; uicrawl, 2026-10-29).
  let wanted = null;
  let wantedMode = null;
  let built = null;
  // A heat/cool unit's two set points: which one the steps move ('low' heat to,
  // 'high' cool to), chosen by the chips under the number.
  let side = 'low';
  let wantedRange = null;
  const nudgeRange = (dir, a, range) => {
    const from = wantedRange?.until > Date.now() ? wantedRange.value : range;
    const next = stepRange(from, side, dir, stepOf(), a);
    wantedRange = { value: next, until: Date.now() + 4000 };
    built?.paint(live.states);
    call(live, 'climate', 'set_temperature', id, rangeServiceData(next));
  };
  const sides = chips([]);
  const nudge = (dir) => {
    const a = st()?.attributes ?? {};
    const range = rangeOf(a);
    if (range) {
      nudgeRange(dir, a, range);
      return;
    }
    // Only a single set point steps: Number(null) is 0, and a range unit or one just
    // switched on (no set point yet) stepped to its minimum (review, 2026-10-29).
    const from = wanted?.until > Date.now() ? wanted.value : a.temperature;
    if (!hasNumber(from)) return;
    const current = Number(from);
    const next = Math.min(Number(a.max_temp ?? 90), Math.max(Number(a.min_temp ?? 45), current + dir * stepOf()));
    wanted = { value: next, until: Date.now() + 4000 };
    built?.paint(live.states);
    call(live, 'climate', 'set_temperature', id, { temperature: next });
  };
  const stepper = el('div', {
    class: 'hd-win__stepper',
    children: [chip('−', () => nudge(-1), { label: 'Cooler' }), big.root, chip('+', () => nudge(1), { label: 'Warmer' })],
  });
  const modes = chips([]);
  let drawnModes = null;
  built = {
    title: friendlyName(st(), {}, id),
    icon: 'climate',
    sections: [stepper, sides, label('Mode'), modes],
    paint(states) {
      const s = states?.[id];
      const a = s?.attributes ?? {};
      if (wanted && (Date.now() > wanted.until || Number(a.temperature) === wanted.value)) wanted = null;
      if (wantedMode && (Date.now() > wantedMode.until || [s?.state].includes(wantedMode.value))) wantedMode = null;
      const mode = String(wantedMode?.value ?? s?.state ?? '');
      const off = mode === 'off';
      const single = hasNumber(wanted?.value ?? a.temperature);
      const range = rangeOf(a);
      if (wantedRange && Date.now() > wantedRange.until) wantedRange = null;
      // Off has no set point: the unit reads Off. The steps work a single set point
      // or a heat/cool range (the side chips pick which end); a unit not yet
      // reporting one waits.
      setText(big.value, off ? 'Off' : wanted ? `${Math.round(wanted.value)}°`
        : wantedRange ? rangeText(wantedRange.value) : setPointText(a) ?? '—');
      stepper.querySelectorAll('.hd-win__chip').forEach((c) => { c.disabled = off || !(single || range); });
      sides.hidden = off || !range;
      sides.replaceChildren(...(range ? [['low', 'Heat to'], ['high', 'Cool to']] : []).map(([key, word]) =>
        chip(word, () => { side = key; built.paint(live.states); }, { solid: side === key })));
      // With a room sensor: what it is here first, then the thermostat's own reading.
      const here = reading.length ? roomReadingOf(reading.map((r) => states?.[r])) : null;
      setText(big.caption, [
        here === null ? '' : `Here ${here}°`,
        hasNumber(a.current_temperature) ? `${here === null ? 'Now' : 'Thermostat'} ${Math.round(a.current_temperature)}°` : '',
        off || !a.hvac_action ? '' : stateWords(a.hvac_action)].filter(Boolean).join(' · '));
      const sig = JSON.stringify([a.hvac_modes, mode]);
      if (sig !== drawnModes) {
        drawnModes = sig;
        // A climate entity's state is its HVAC mode.
        modes.replaceChildren(...(a.hvac_modes ?? []).map((m) =>
          chip(HVAC_LABEL[m] ?? m.replace(/_/g, ' '), () => {
            wantedMode = { value: m, until: Date.now() + 4000 };
            built.paint(live.states);
            call(live, 'climate', 'set_hvac_mode', id, { hvac_mode: m });
          }, { solid: mode === m })));
      }
    },
  };
  return built;
}

/* --- fan: on/off and speed ---------------------------------------------------- */
export function fanSheet(live, id) {
  const st = () => live.states?.[id];
  const toggle = switchRow('On', () => call(live, 'fan', 'toggle', id), () => st()?.state === 'on');
  const a = st()?.attributes ?? {};
  // A fan that reports a percentage gets the slider; one whose speeds are presets
  // only ("1".."6", percentage null: the bedroom fan) gets those as buttons. Its
  // slider sat empty while the fan ran at speed 2 (2026-10-28).
  const hasPercent = a.percentage !== null && a.percentage !== undefined;
  const presets = Array.isArray(a.preset_modes) ? a.preset_modes : [];
  const step = Number(a.percentage_step) || 1;
  const speed = hasPercent
    ? slider('Speed', 'hd-win__master--white', (v) => call(live, 'fan', 'set_percentage', id, { percentage: v }), { min: 0, max: 100, step })
    : null;
  const presetLabel = (p) => (/^\d+$/.test(p) ? p : p.charAt(0).toUpperCase() + p.slice(1).replace(/_/g, ' '));
  const presetChips = presets.map((p) => {
    const b = chip(presetLabel(p), () => call(live, 'fan', 'set_preset_mode', id, { preset_mode: p }));
    b.dataset.preset = p;
    return b;
  });
  const sections = [toggle.row];
  if (speed || presetChips.length) sections.push(label('Speed'));
  if (speed) sections.push(speed.root);
  if (presetChips.length) sections.push(chips(presetChips));
  const built = {
    title: friendlyName(st(), {}, id),
    icon: 'fan',
    sections,
    paint(states) {
      const s = states?.[id];
      const on = toggle.hold.shown(s?.state === 'on');
      toggle.sw.classList.toggle('is-on', on);
      const pct = Number(s?.attributes?.percentage) || 0;
      const preset = s?.attributes?.preset_mode;
      setText(toggle.level, on ? (pct ? `${pct}%` : preset ? `Speed ${presetLabel(preset)}` : 'On') : 'Off');
      speed?.setValue(on ? pct : 0);
      for (const b of presetChips) b.classList.toggle('is-solid', on && b.dataset.preset === preset);
    },
  };
  toggle?.onRepaint(() => built.paint(live.states));
  return built;
}

/* --- a timer: a live countdown, quick starts, pause, cancel ------------------ */
function secondsOf(hms) {
  const parts = String(hms ?? '').split(':').map(Number);
  if (parts.length !== 3 || parts.some((n) => !Number.isFinite(n))) return null;
  return parts[0] * 3600 + parts[1] * 60 + parts[2];
}

export function remainingSeconds(state, now = Date.now()) {
  const a = state?.attributes ?? {};
  if (state?.state === 'active' && a.finishes_at) {
    return Math.max(0, Math.round((Date.parse(a.finishes_at) - now) / 1000));
  }
  return secondsOf(a.remaining);
}

export function clockText(seconds) {
  if (seconds === null || seconds === undefined) return '—';
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  const s = seconds % 60;
  return h ? `${h}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}` : `${m}:${String(s).padStart(2, '0')}`;
}

export function timerSheet(live, id) {
  const st = () => live.states?.[id];
  const big = bigValue();
  const start = (minutes) => call(live, 'timer', 'start', id, { duration: `00:${String(minutes).padStart(2, '0')}:00` });
  const quick = chips([1, 3, 5, 10, 15, 30].map((m) => chip(`${m} min`, () => start(m))));
  const pause = chip('Pause', () => call(live, 'timer', 'pause', id));
  const resume = chip('Resume', () => call(live, 'timer', 'start', id), { solid: true });
  const cancel = chip('Cancel', () => call(live, 'timer', 'cancel', id));
  const controls = chips([pause, resume, cancel]);
  const tick = setInterval(() => paint(live.states), 1000);
  function paint(states) {
    const s = states?.[id];
    const phase = s?.state ?? 'idle';
    setText(big.value, phase === 'idle' ? 'Ready' : clockText(remainingSeconds(s)));
    setText(big.caption, phase === 'active' ? 'Running' : phase === 'paused' ? 'Paused' : 'Start one');
    pause.hidden = phase !== 'active';
    resume.hidden = phase !== 'paused';
    cancel.hidden = phase === 'idle';
  }
  return {
    title: friendlyName(st(), {}, id),
    icon: 'timer',
    sections: [big.root, controls, label('Start'), quick],
    paint,
    destroy: () => clearInterval(tick),
  };
}

/* --- a TV: power, input, volume, and its room's remote ------------------------ */

/** What an app is called on a screen: never a package id ("app.homeframe.tv"). */
export function appLabel(app) {
  if (!app) return '';
  if (/homeframe/i.test(app)) return 'Home screen';
  if (!/^[a-z0-9_]+(\.[a-z0-9_]+)+$/i.test(app)) return app;
  const generic = new Set(['com', 'org', 'net', 'io', 'tv', 'android', 'app', 'apps', 'mobile', 'google', 'amazon']);
  const word = app.split('.').find((part) => !generic.has(part.toLowerCase()) && part.length > 2) ?? '';
  return word ? word.charAt(0).toUpperCase() + word.slice(1) : '';
}
export function tvSheet(live, id, { room = null } = {}) {
  const st = () => live.states?.[id];
  const big = bigValue();
  const power = chip('Turn on', () => call(live, 'media_player', isOff() ? 'turn_on' : 'turn_off', id), { solid: true });
  const sources = chips([]);
  let drawnSources = null;
  const remote = room ? createRemote(live, room, null) : null;
  const volume = chips([
    label('Volume'),
    chip('−', () => call(live, 'media_player', 'volume_down', id), { label: 'Quieter' }),
    chip('+', () => call(live, 'media_player', 'volume_up', id), { label: 'Louder' }),
  ], 'hd-win__tv-volume');
  /* One answer to "is it on, what is on": the TV box's own when it can say
   * (asleep, home screen, the app), else Home Assistant's. The sheet said Off on
   * one side and On on the other, and its left column was a lone status with
   * the remote crammed beside it (desk, 2026-10-28). Now: what is on and what
   * to put on (power, volume, apps) on the left; the remote's keys on the right. */
  const box = () => remote?.last ?? null;
  function isOff() {
    const b = box();
    if (b) return !b.online || b.asleep;
    const s = st();
    return !s || s.state === 'off' || s.state === 'unavailable';
  }
  function paint(states) {
    const s = states?.[id];
    const a = s?.attributes ?? {};
    const b = box();
    const off = isOff();
    const showing = b && !off
      ? (b.screensaver ? 'Showing photos' : b.home ? 'Home screen' : b.foreground_label || 'On')
      : (a.media_title || appLabel(a.app_name || a.app_id) || a.source || 'On');
    setText(big.value, off ? 'Off' : isolate(showing));
    setText(big.caption, off ? '' : [playerPhase(s) === 'playing' ? 'Playing' : playerPhase(s) === 'paused' ? 'Paused' : '', isolate(a.source)].filter(Boolean).join(' · '));
    setText(power.querySelector('span'), off ? 'Turn on' : 'Turn off');
    const sig = JSON.stringify([off, a.source_list, a.source]);
    if (sig !== drawnSources) {
      drawnSources = sig;
      // A TV with the box's app buttons does not also list HA's inputs.
      sources.replaceChildren(...(off || remote ? [] : (a.source_list ?? []).slice(0, 6).map((src) =>
        chip(src, () => call(live, 'media_player', 'select_source', id, { source: src }), { solid: src === a.source }))));
    }
  }
  const refresh = () => remote?.refresh().then(() => paint(live.states));
  refresh();
  const poll = remote ? setInterval(refresh, 10_000) : null;
  const keys = remote
    ? el('section', { class: 'hd-win__tv-keys', children: [remote.parts.pad, remote.parts.nav] })
    : null;
  // A room's TV is that room's TV ("Living room TV"), not its box's name ("Living Room ADB").
  const title = room ? `${room.replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase())} TV` : friendlyName(st(), {}, id);
  const body = [big.root, chips([power]), sources, ...(remote ? [label('Apps'), remote.parts.apps] : []), volume];
  return {
    title,
    icon: 'mediaPlayer',
    split: Boolean(remote),
    // Unsplit, the window's frame titles the sheet: a section of its own here said
    // "LG Living Room TV" twice, one over the other.
    sections: remote ? [section({ title, icon: 'mediaPlayer', children: body }), keys] : body,
    paint,
    destroy: () => clearInterval(poll),
  };
}

/* --- the locks: each one, Lock at a tap, Unlock at two ------------------------ */
/** "Front Door Sensor Door" -> "Front door": a contact sensor read as the door it watches. */
export function contactName(state, id) {
  const name = friendlyName(state, {}, id).replace(/\s+sensor(\s+(door|opening|contact))?$/i, '').replace(/\s+open(\s+debounced)?$/i, '');
  return name.charAt(0) + name.slice(1).toLowerCase();
}

/** A door or gate contact: whether it is open. Nothing to press. */
function contactLine(id) {
  const name = rowName();
  const status = rowLevel();
  const line = row([name, status], ['hd-win__row--solo']);
  function paint(states) {
    const s = states?.[id];
    setText(name, contactName(s, id));
    setText(status, s?.state === 'on' ? 'Open' : s?.state === 'off' ? 'Closed' : stateWords(s));
    line.classList.toggle('is-attention', s?.state === 'on');
  }
  return { line, paint };
}

/** `readOnly` (a starter board's `locks.read_only`): each door's status and
 *  nothing to press; the server refuses the commands too (models/dashboard.py).
 *  `ask`: a kid's or a guest's screen (docs/PERMISSIONS.md) says why, calmly. */
export function locksSheet(live, ids, lockouts = [], { readOnly = false, ask = null } = {}) {
  const st = live.states ?? {};
  const lockName = (id) => friendlyName(st[id], {}, id).replace(/ lock$/i, '').toLowerCase();
  // A contact whose door has a lock of the same name rides on that lock's row.
  const contactFor = new Map();
  for (const c of ids.filter((id) => id.startsWith('binary_sensor.'))) {
    const lock = ids.find((id) => id.startsWith('lock.') && lockName(id) === contactName(st[c], c).toLowerCase());
    if (lock) contactFor.set(lock, c);
  }
  const merged = new Set(contactFor.values());
  const lines = ids.filter((id) => !merged.has(id)).map((id) => (id.startsWith('cover.') ? garageLine(live, id, readOnly)
    : id.startsWith('binary_sensor.') ? contactLine(id) : lockLine(live, id, contactFor.get(id), readOnly)));
  if (!readOnly) lines.push(...lockouts.map((id) => lockoutLine(live, id)));
  return {
    // Locks and the garage door: the doors a wall can act on.
    title: 'Doors',
    icon: 'lock',
    sections: [rows(lines.map((r) => r.line)), ...(ask ? [sheetNote(refusalWords({ code: 'not_permitted', reason: ask }))] : [])],
    paint: (states) => lines.forEach((r) => r.paint(states)),
  };
}

function lockLine(live, id, contact = null, readOnly = false) {
  const name = rowName();
  const status = rowLevel();
  let armed = null;
  const act = chip('Lock', () => {
    const s = live.states?.[id]?.state;
    if (s === 'unlocked' || s === 'open') {
      call(live, 'lock', 'lock', id);
      return;
    }
    // Unlocking a door from a wall: the second tap within four seconds.
    if (armed) {
      clearTimeout(armed);
      armed = null;
      call(live, 'lock', 'unlock', id);
      return;
    }
    setText(act.querySelector('span'), 'Tap again to unlock');
    act.classList.add('is-armed');
    armed = setTimeout(() => { armed = null; act.classList.remove('is-armed'); paint(live.states); }, 4000);
  });
  const line = row(readOnly ? [name, status] : [name, status, act], ['hd-win__row--solo']);
  function paint(states) {
    const s = states?.[id];
    setText(name, friendlyName(s, {}, id).replace(/ lock$/i, ''));
    // The same door's contact, when there is one: "locked · closed" on one row
    // rather than "Front Door  locked" over "Front door  Closed" (2026-10-28).
    const door = contact ? states?.[contact]?.state : null;
    const doorText = door === 'on' ? 'open' : door === 'off' ? 'closed' : null;
    setText(status, [stateWords(s), doorText].filter(Boolean).join(' · '));
    line.classList.toggle('is-attention', s?.state === 'unlocked' || s?.state === 'open' || s?.state === 'jammed' || door === 'on');
    if (!armed) setText(act.querySelector('span'), s?.state === 'unlocked' || s?.state === 'open' ? 'Lock' : 'Unlock');
  }
  return { line, paint };
}

/**
 * A garage opener's lockout (ratgdo "lock remotes"): locked, the car remotes and
 * the wall button do nothing. Under Locks it read "Garage Door  Unlock", a door to
 * unlock (2026-10-28), so the window dropped it, and with it the old boards' way
 * to switch the remotes off. Here it says what it is, and both ways are one tap.
 */
function lockoutLine(live, id) {
  const status = rowLevel();
  const hold = optimistic();
  // The switch is lit while the remotes work, as every other switch is lit when on.
  const known = (s) => s && s.state !== 'unavailable' && s.state !== 'unknown';
  const sw = switchButton('Garage remotes', () => {
    if (!known(live.states?.[id])) return;
    // From what the switch shows, so a quick second tap undoes the first rather than repeating it.
    const working = hold.shown(live.states?.[id]?.state !== 'locked');
    hold.press(!working);
    paint(live.states);
    call(live, 'lock', working ? 'lock' : 'unlock', id);
  });
  const line = row([rowName('Garage remotes'), status, sw], ['hd-win__row--solo']);
  function paint(states) {
    const s = states?.[id];
    const working = hold.shown(s?.state !== 'locked');
    setText(status, !known(s) ? '—' : working ? 'Working' : 'Locked out');
    sw.classList.toggle('is-on', known(s) && working);
  }
  return { line, paint };
}

/** A garage door opens and closes; opening it from a wall takes a second tap. */
function garageLine(live, id, readOnly = false) {
  const name = rowName();
  const status = rowLevel();
  let armed = null;
  const shut = (s) => s === 'closed' || s === 'closing';
  const act = chip('Close', () => {
    const s = live.states?.[id]?.state;
    if (!shut(s)) {
      call(live, 'cover', 'close_cover', id);
      return;
    }
    if (armed) {
      clearTimeout(armed);
      armed = null;
      call(live, 'cover', 'open_cover', id);
      return;
    }
    setText(act.querySelector('span'), 'Tap again to open');
    act.classList.add('is-armed');
    armed = setTimeout(() => { armed = null; act.classList.remove('is-armed'); paint(live.states); }, 4000);
  });
  const line = row(readOnly ? [name, status] : [name, status, act], ['hd-win__row--solo']);
  function paint(states) {
    const s = states?.[id];
    setText(name, friendlyName(s, {}, id).replace(/^garage door garage door$/i, 'Garage door'));
    setText(status, stateWords(s));
    line.classList.toggle('is-attention', !shut(s?.state) && s?.state !== 'unavailable');
    if (!armed) setText(act.querySelector('span'), shut(s?.state) ? 'Open' : 'Close');
  }
  return { line, paint };
}

/* --- a garage door is a door ------------------------------------------------ */
/**
 * Is this cover a door that opens (garage, gate) rather than a blind? The same
 * rule as the server's window plan: its class, or, with no class at all, its
 * id. The house's garage door (ratgdo) reports no device_class, and a class-only
 * test let it into a blind's sheet with a one-tap Open (2026-10-28).
 */
export function isDoorCover(states, id) {
  if (!String(id).startsWith('cover.')) return false;
  const cls = states?.[id]?.attributes?.device_class;
  return cls ? cls === 'garage' || cls === 'gate' : String(id).includes('garage') || String(id).includes('gate');
}

/* --- one blind: where it is, and the controls to move it ----------------------- */
const COVER_SET_POSITION = 4;
const COVER_STOP = 8;
const COVER_MOVING = new Set(['opening', 'closing']);

/** A blind's own sheet. Reached from a blinds row's name, where it was a read-only
 *  "open since…" card with a thermometer and no way to move the blind (2026-10-28). */
export function coverSheet(live, id) {
  const st = () => live.states?.[id];
  const features = Number(st()?.attributes?.supported_features ?? 0);
  const positioned = Boolean(features & COVER_SET_POSITION) || st()?.attributes?.current_position !== undefined;
  const big = bigValue();
  const level = positioned
    ? slider('Position', 'hd-win__master--cover', (v) => call(live, 'cover', 'set_cover_position', id, { position: v }))
    : null;
  const buttons = chips([
    chip('Open', () => call(live, 'cover', 'open_cover', id)),
    ...(features & COVER_STOP ? [chip('Stop', () => call(live, 'cover', 'stop_cover', id))] : []),
    chip('Close', () => call(live, 'cover', 'close_cover', id)),
  ]);
  return {
    title: friendlyName(st(), {}, id).replace(/^(Kitchen|Bedroom|Office|Living Room)\s+/i, ''),
    icon: 'cover',
    sections: [big.root, ...(level ? [level.root] : []), buttons],
    paint(states) {
      const s = states?.[id];
      const pos = s?.attributes?.current_position;
      const moving = COVER_MOVING.has(s?.state);
      setText(big.value, positioned && hasNumber(pos) && !moving ? `${Math.round(Number(pos))}% open` : stateWords(s));
      setText(big.caption, moving ? '' : s?.state === 'closed' ? 'Closed' : '');
      if (level && pos !== undefined) level.setValue(Math.round(Number(pos)));
    },
  };
}

/* --- anything else: what it is, and a switch when it has one ------------------ */
const TOGGLES = new Set(['switch', 'input_boolean', 'light', 'fan', 'automation', 'siren', 'humidifier']);

export function entitySheet(live, id) {
  const st = () => live.states?.[id];
  const domain = id.split('.')[0];
  const big = bigValue();
  const toggle = TOGGLES.has(domain)
    ? switchRow('On', () => call(live, domain === 'light' ? 'light' : 'homeassistant', 'toggle', id), () => st()?.state === 'on')
    : null;
  const built = {
    title: friendlyName(st(), {}, id),
    icon: 'sensor',
    sections: [big.root, ...(toggle ? [toggle.row] : [])],
    paint(states) {
      const s = states?.[id];
      // A text helper's state is somebody's words.
      setText(big.value, isolate(stateWords(s)));
      setText(big.caption, s?.last_changed ? `since ${new Date(s.last_changed).toLocaleString(formatLocale(), { weekday: 'short', hour: 'numeric', minute: '2-digit' })}` : '');
      if (toggle) toggle.sw.classList.toggle('is-on', toggle.hold.shown(s?.state === 'on'));
    },
  };
  toggle?.onRepaint(() => built.paint(live.states));
  return built;
}

/** The sheet for one entity, by what it is. */
export function sheetFor(live, id, opts = {}) {
  const domain = String(id).split('.')[0];
  if (domain === 'light') return lightSheet(live, id);
  if (domain === 'climate') return climateSheet(live, id, opts);
  if (domain === 'fan') return fanSheet(live, id);
  if (domain === 'timer') return timerSheet(live, id);
  if (domain === 'lock') return locksSheet(live, [id]);
  if (domain === 'media_player') return tvSheet(live, id, opts);
  if (domain === 'cover') {
    // A garage door is a door: opened from a wall only at a second tap.
    return isDoorCover(live.states, id) ? locksSheet(live, [id]) : coverSheet(live, id);
  }
  return entitySheet(live, id);
}

/* --- a camera: live, in the sheet, with the house's other cameras a tap away -- */

/** Has this camera node painted a picture (its poster, or video playing)? */
function hasPicture(node) {
  const still = node.querySelector('.hd-camera__still');
  if (still?.complete && still.naturalWidth > 0 && still.getAttribute('src')) return true;
  const video = node.querySelector('video');
  return Boolean(video && video.readyState >= 2 && !video.paused);
}

/** The width / height of the picture a camera node has painted, or null while there is none (#250). */
function pictureShape(node) {
  const still = node.querySelector('.hd-camera__still');
  if (still?.complete && still.naturalWidth > 0 && still.naturalHeight > 0 && still.getAttribute('src')) {
    return still.naturalWidth / still.naturalHeight;
  }
  const video = node.querySelector('video');
  return video && video.videoWidth > 0 && video.videoHeight > 0 ? video.videoWidth / video.videoHeight : null;
}

/** The widest shape the sheet's box has: 16:9, as it always was. A wider stream keeps bars above and below. */
const WIDEST_SHAPE = 16 / 9;

/**
 * The poster drawn whole or not at all (UI-STANDARDS MOT-9). One ready as its
 * `src` was set (a still in the page's memory cache) is drawn in this frame,
 * as the sheet always did. One still loading stays clear (motion.css
 * `hd-decoding`) until this element has decoded it: a held still is an object
 * URL, which the browser reads asynchronously, and on a busy host it was not
 * there for the sheet's first frames and popped in under the switched-to
 * camera's live layer (uiqa crawl IMG-POP, livingtab@stage "Front door#1 >
 * Back yard", only under host load, 2026-11-30). A picture that fails is let
 * go clear (a broken <img> with no alt draws nothing).
 */
export function posterWhenDecoded(img) {
  if ((img.complete && img.naturalWidth > 0) || typeof img.decode !== 'function') return img;
  img.classList.add('hd-decoding');
  const shown = () => img.classList.remove('hd-decoding');
  decodeWithin(img).then(shown, shown);
  return img;
}

/** How long a camera's live picture must have been up before the snapshot behind it goes. */
const LIVE_SETTLE_MS = 500;

/**
 * Switching cameras never shows black: the picture on screen stays on top
 * until the next camera has painted its first frame (poster or video), then
 * fades out over it. Measured on the kitchen wall: a bare swap was half a
 * second of black and "Connecting…". The first open starts from the snapshot
 * the tile already holds (same URL, so it comes from the browser's cache).
 *
 * `liveAfterFrame`: the first camera's live layer (the camera widget, its
 * player and its observers) is built once the sheet's first frame is drawn,
 * not in the tap's task. The sheet rises on the poster, which is the same
 * picture; built in the tap, the widget was a sixth of the long task the crawl
 * measured on a camera's first open on a phone (issue 114).
 */
export function cameraSheet(live, camera, cameras = [], renderCamera, posterFor = null, { liveAfterFrame = false, talk = false } = {}) {
  const holder = el('div', { class: 'hd-win__camera' });
  // Talk (issue 135), from its own code, fetched when the sheet may use it.
  let talker = null;
  const talkTo = (name) => {
    talker ??= import('../runtime/camera-talk.js').then((m) => m.addTalk(holder, live));
    talker.then((m) => m.show(name)).catch(() => {});
  };
  const titleOf = (name) => cameras.find((c) => c.camera === name)?.label ?? name.replace(/_/g, ' ');
  let current = null;
  let waiting = 0;
  const built = { title: titleOf(camera), icon: 'camera', kind: 'camera', wide: true, setTitle: null };
  // On a small glass the chips are one row that scrolls sideways (#245): the
  // chosen camera's chip is brought to the middle of it. Only that row moves,
  // and only when it has more chips than room.
  const showChosen = () => {
    const chosen = switcher.querySelector('.hd-win__chip.is-solid');
    if (!chosen || switcher.scrollWidth <= switcher.clientWidth + 1) { markMore(); return; }
    const row = switcher.getBoundingClientRect();
    const at = chosen.getBoundingClientRect();
    switcher.scrollLeft += at.left - row.left - (row.width - at.width) / 2;
    markMore();
  };
  // A row that scrolls says so (#250): `has-more-left` / `has-more-right` (the
  // glass's own sides, whichever way the text runs) while chips are out of
  // sight on that side; the stylesheet fades that edge. Neither when it fits.
  const markMore = () => {
    const room = switcher.scrollWidth - switcher.clientWidth;
    const fits = room <= 1;
    const rtl = !fits && getComputedStyle(switcher).direction === 'rtl';
    const at = rtl ? -switcher.scrollLeft : switcher.scrollLeft; // distance from the row's start
    const startSide = rtl ? 'right' : 'left';
    const endSide = rtl ? 'left' : 'right';
    switcher.classList.toggle(`has-more-${startSide}`, !fits && at > 2);
    switcher.classList.toggle(`has-more-${endSide}`, !fits && at < room - 2);
  };
  const mount = (name, { later = false } = {}) => {
    const leaving = current;
    // The camera that was showing goes at once, showing the new one's snapshot:
    // left on top until the new stream drew (up to 4 s), it was the front door
    // under the title "Patio" (uicrawl, 2026-10-29).
    if (leaving) {
      current = null;
      leaving.classList.add('is-leaving');
      // Torn down once: by this, or by the sheet's destroy if it closes first.
      leaving._leaveTimer = setTimeout(() => { leaving.remove(); refreshGlass(); leaving._destroy?.(); leaving._destroy = null; }, 260);
      holder.classList.remove('is-live');
    }
    built.setTitle?.(titleOf(name));
    switcher.querySelectorAll('.hd-win__chip').forEach((c) => c.classList.toggle('is-solid', c.dataset.camera === name));
    showChosen();
    // Behind every layer, the newest snapshot this panel already holds, as an
    // <img> decoded in the frame that shows it: a CSS background decodes
    // afterwards, so the sheet's first frame was a black box (wallcheck,
    // 2026-10-28). The tile shows the same URL, so it is already in the cache.
    const snap = posterFor?.(name) ?? live.frigate?.snapshotUrl?.(name);
    if (snap) {
      const poster = el('img', { class: 'hd-win__camera-poster', attrs: { alt: '', decoding: 'sync', src: snap } });
      holder.querySelector('.hd-win__camera-poster')?.remove();
      holder.appendChild(poster);
      posterWhenDecoded(poster);
    }
    const token = ++waiting;
    const layer = () => {
      // Switched or closed before it was built: nothing to build.
      if (token !== waiting) return;
      const next = renderCamera(name, snap);
      next.classList.add('hd-win__camera-layer');
      // The first camera's chip: the sheet was not on the glass when it was chosen.
      showChosen();
      holder.insertBefore(next, holder.firstChild);
      current = next;
      if (talk && getIntercom().canCall) talkTo(name);
      const started = performance.now();
      let seen = 0;
      const check = () => {
        if (token !== waiting) return;
        const now = performance.now();
        const has = hasPicture(next);
        seen = has ? (seen || now) : 0;
        // The box takes the stream's real shape once a frame says it (a 4:3 camera
        // is not barred at its sides); until then 16:9, so nothing moves under it.
        const shape = has ? pictureShape(next) : null;
        if (shape) {
          const ratio = Math.min(WIDEST_SHAPE, Math.max(0.5, shape));
          if (Math.abs(ratio - (Number(holder.dataset.shape) || WIDEST_SHAPE)) > 0.01) {
            holder.dataset.shape = String(ratio);
            holder.style.setProperty('--hd-cam-ratio', ratio.toFixed(4));
          }
        }
        // Settled: the layer's picture has been there half a second. "Loaded" is not
        // "painted": removing the snapshot the moment the image reported complete
        // showed one black frame on the Pi before the picture drew (2026-10-28).
        // The snapshot is behind the layer, so keeping it a little longer is free.
        if (!(has && now - seen >= LIVE_SETTLE_MS) && now - started < 4000) {
          requestAnimationFrame(check);
          return;
        }
        // The layer has its own picture: the snapshot behind it goes. Left there,
        // a live picture fitted inside the box showed the snapshot's edges round
        // it — two pictures, one frozen (the desk, 2026-10-28).
        if (has) {
          holder.querySelector('.hd-win__camera-poster')?.remove();
          holder.classList.add('is-live');
        }
      };
      requestAnimationFrame(check);
    };
    if (later) afterDrawn(layer);
    else layer();
  };
  const switcher = chips(cameras.map((c) => {
    const b = chip(c.label ?? c.camera, () => { if (current?.dataset.camera !== c.camera) mount(c.camera); });
    b.dataset.camera = c.camera;
    return b;
  }));
  switcher.addEventListener('scroll', markMore, { passive: true });
  // The row's width changes with the glass (a turn, a theme's chip size) and is nothing until the sheet is laid out.
  const watch = typeof ResizeObserver === 'function' ? new ResizeObserver(markMore) : null;
  watch?.observe(switcher);
  Object.assign(built, {
    sections: [holder, ...(cameras.length > 1 ? [switcher] : [])],
    paint: (states) => current?._update?.(states),
    destroy: () => {
      waiting += 1;
      watch?.disconnect();
      talker?.then((m) => m.destroy()).catch(() => {});
      holder.querySelectorAll('.hd-win__camera-layer').forEach((n) => {
        clearTimeout(n._leaveTimer);
        n._destroy?.();
        n._destroy = null;
      });
    },
    start: () => mount(camera, { later: liveAfterFrame }),
  });
  return built;
}
