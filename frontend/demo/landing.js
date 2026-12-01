/**
 * The demo's landing page: one Homeframe screen at a time, in a device frame,
 * with switches for the device, the room, the time of day and the theme.
 *
 * The screen is the real runtime (demo/app) on the demo's in-browser server
 * (demo/shim). Themes and the time of day reach it the way the admin's theme
 * gallery reaches a preview (runtime/preview-theme.js): a `?theme=` pin on its
 * URL, then `homeframe:preview` messages, so switching repaints without a
 * reload. A device, room or time-of-day switch loads that board in a second
 * frame behind the first and crossfades once it has drawn, so the glass never
 * goes blank (the time of day reloads: the wallpaper is picked for it at boot).
 *
 * `window.demoStage` drives it for the recordings (tools/media/record.py), and
 * `?stage=1` shows the screen alone, with room for a caption.
 */

import capture from './fixtures/capture.json';

const DEVICES = {
  wall: { label: 'Wall', size: [1920, 1080], room: 'living_room', themeDevice: 'wall' },
  tablet: { label: 'Tablet', size: [1280, 800], room: 'kitchen', themeDevice: 'wall' },
  phone: { label: 'Phone', size: [393, 852], room: 'living_room', themeDevice: 'phone' },
  tv: { label: 'TV', size: [1920, 1080], room: 'living_room', themeDevice: 'tv' },
  admin: { label: 'Admin', size: [1280, 800] },
};
const ROOMS = [
  ['living_room', 'Living room', 'livingroom-window'],
  ['kitchen', 'Kitchen', 'kitchen-window'],
  ['hall', 'Hall', 'hall-window'],
  ['bedroom', 'Bedroom', 'bedroom-window'],
  ['office', 'Office', 'office-window'],
];
const PHASES = [['auto', 'Now'], ['day', 'Day'], ['evening', 'Evening'], ['night', 'Night']];
const THEMES = (capture.http['/api/themes']?.body?.themes ?? []).filter((t) => t.shipped);
const compiled = (id) => capture.http[`/api/themes/${id}`]?.body?.compiled ?? null;

const params = new URLSearchParams(window.location.search);
const state = {
  device: DEVICES[params.get('device')] ? params.get('device') : 'wall',
  room: ROOMS.some(([id]) => id === params.get('room')) ? params.get('room') : null,
  theme: THEMES.some((t) => t.id === params.get('theme')) ? params.get('theme') : 'artifact',
  phase: PHASES.some(([id]) => id === params.get('phase')) ? params.get('phase') : 'auto',
  // The house without Home Assistant (docs/STANDALONE.md): its own calendars, weather, lists.
  solo: params.get('solo') === '1',
};
if (params.get('stage') === '1') document.documentElement.dataset.stageOnly = '';

const $ = (id) => document.getElementById(id);
let frame = $('frame');
let pending = null;
const device = $('device');
const stage = $('stage');
let ready = false;

// The project's GitHub page, from where Pages serves this (owner.github.io/repo/demo/).
(() => {
  const owner = window.location.hostname.match(/^([^.]+)\.github\.io$/)?.[1];
  const repo = window.location.pathname.split('/').filter(Boolean)[0];
  const link = document.querySelector('[data-repo]');
  if (link && owner && repo) link.href = `https://github.com/${owner}/${repo}`;
  else link?.remove();
})();

function roomOf() {
  return state.room ?? DEVICES[state.device].room ?? 'living_room';
}

function frameUrl() {
  if (state.device === 'admin') return './admin/#/home';
  const board = state.solo ? 'standalone-window' : ROOMS.find(([id]) => id === roomOf())?.[2] ?? 'livingroom-window';
  const query = new URLSearchParams({ as: state.device, theme: state.theme, device: DEVICES[state.device].themeDevice });
  if (state.phase !== 'auto') query.set('phase', state.phase);
  return `./dashboards/${board}?${query}`;
}

function remember() {
  const query = new URLSearchParams({ device: state.device, theme: state.theme });
  if (state.room) query.set('room', state.room);
  if (state.phase !== 'auto') query.set('phase', state.phase);
  if (state.solo) query.set('solo', '1');
  if (params.get('stage') === '1') query.set('stage', '1');
  window.history.replaceState(null, '', `?${query}`);
}

function fit() {
  const [w, h] = DEVICES[state.device].size;
  for (const f of device.querySelectorAll(`iframe[data-kind='${state.device}']`)) {
    f.style.width = `${w}px`;
    f.style.height = `${h}px`;
  }
  device.dataset.kind = state.device;
  // The frames sit on top of each other inside a box their size (landing.css).
  device.style.width = `${w}px`;
  device.style.height = `${h}px`;
  const box = stage.getBoundingClientRect();
  const pad = state.device === 'tv' ? 70 : 48;
  const scale = Math.min((box.width - pad) / (w + 36), (box.height - pad) / (h + 36), 1);
  device.style.transform = `scale(${Math.max(0.1, scale)})`;
  // The frame keeps its own size; the stage gives the scaled box room.
  device.style.margin = `${-(h + 36) * (1 - scale) / 2}px ${-(w + 36) * (1 - scale) / 2}px`;
}

/** The new board in a frame behind the old one; `swap` brings it forward. */
function load() {
  ready = false;
  pending?.remove();
  const next = document.createElement('iframe');
  next.className = 'stage-frame is-next';
  next.id = 'frame-next';
  next.title = frame.title;
  next.src = frameUrl();
  next.dataset.kind = state.device;
  // Another device: the old glass goes at once (it is the wrong shape for the box).
  if (frame.dataset.kind !== state.device) frame.style.opacity = '0';
  device.append(next);
  pending = next;
  if (state.device === 'admin') next.addEventListener('load', () => setTimeout(() => swap(next), 900), { once: true });
  // Never left behind: a board that never says it is ready still comes forward.
  setTimeout(() => { if (pending === next) swap(next); }, 12000);
  $('open-full').href = frameUrl();
  fit();
  paint();
  remember();
}

function swap(next) {
  if (pending !== next) return;
  pending = null;
  const old = frame;
  old.id = 'frame-old';
  next.id = 'frame';
  next.classList.remove('is-next');
  frame = next;
  ready = true;
  if (old !== next) setTimeout(() => old.remove(), 450);
  old.classList.add('is-leaving');
  post({ theme: compiled(state.theme), ...(state.phase !== 'auto' ? { phase: state.phase } : {}) });
}

function post(message) {
  if (!ready || state.device === 'admin') return;
  frame.contentWindow?.postMessage({ type: 'homeframe:preview', ...message }, window.location.origin);
}

window.addEventListener('message', (event) => {
  if (!pending || event.source !== pending.contentWindow || event.origin !== window.location.origin
    || event.data?.type !== 'homeframe:preview-ready') return;
  const next = pending;
  // A beat for its first paint (the wallpaper, the tiles), then forward.
  next.contentWindow.postMessage({ type: 'homeframe:preview', theme: compiled(state.theme),
    ...(state.phase !== 'auto' ? { phase: state.phase } : {}) }, window.location.origin);
  setTimeout(() => swap(next), 900);
});

function radio(host, items, current, onPick, attr) {
  host.replaceChildren(...items.map(([id, label]) => {
    const button = document.createElement('button');
    button.type = 'button';
    button.setAttribute('role', 'radio');
    button.setAttribute('aria-checked', String(id === current));
    button.dataset[attr] = id;
    button.textContent = label;
    button.addEventListener('click', () => onPick(id));
    return button;
  }));
}

function paint() {
  radio($('devices'), Object.entries(DEVICES).map(([id, d]) => [id, d.label]), state.device, setDevice, 'device');
  radio($('phases'), PHASES, state.phase, setPhase, 'phase');
  const room = $('room');
  if (!room.options.length) {
    for (const [id, label] of ROOMS) room.add(new Option(label, id));
    room.addEventListener('change', () => setRoom(room.value));
  }
  room.value = roomOf();
  const screen = state.device !== 'admin';
  $('room-group').hidden = !screen || state.solo;
  $('solo-group').hidden = !screen;
  const solo = $('solo');
  solo.checked = state.solo;
  if (!solo.dataset.bound) {
    solo.dataset.bound = '1';
    solo.addEventListener('change', () => { state.solo = solo.checked; load(); });
  }
  $('solo-about').hidden = !state.solo;
  $('phase-group').hidden = !screen;
  $('theme-group').hidden = !screen;
  const themes = $('themes');
  themes.replaceChildren(...THEMES.map((theme) => {
    const button = document.createElement('button');
    button.type = 'button';
    button.setAttribute('role', 'radio');
    button.setAttribute('aria-checked', String(theme.id === state.theme));
    button.dataset.themeId = theme.id;
    const swatch = document.createElement('span');
    swatch.className = 'swatch';
    const day = theme.swatch?.day ?? {};
    const evening = theme.swatch?.evening ?? day;
    swatch.style.setProperty('--a', day.paper ?? '#eee');
    swatch.style.setProperty('--b', evening.paper ?? '#111');
    swatch.style.setProperty('--c', day.accent ?? '#eda63f');
    const name = document.createElement('span');
    name.textContent = theme.name;
    button.append(swatch, name);
    button.addEventListener('click', () => setTheme(theme.id));
    return button;
  }));
  $('theme-about').textContent = THEMES.find((t) => t.id === state.theme)?.description ?? '';
}

function setDevice(id, { room } = {}) {
  state.device = id;
  if (room !== undefined) state.room = room;
  load();
}

function setRoom(id) {
  state.room = id;
  load();
}

function setTheme(id) {
  state.theme = id;
  paint();
  remember();
  if (ready) post({ theme: compiled(id) });
  else load();
}

function setPhase(id) {
  state.phase = id;
  paint();
  remember();
  // A fresh board for the hour: the wallpaper and the face are chosen at boot.
  load();
}

$('reset').addEventListener('click', () => {
  try {
    for (const key of Object.keys(sessionStorage)) if (key.startsWith('homeframe-demo')) sessionStorage.removeItem(key);
  } catch {
    // Nothing kept.
  }
  load();
});

window.addEventListener('resize', fit);

/* The recordings' remote (tools/media/record.py). */
let captionTimer = 0;
window.demoStage = {
  device: (id, options) => setDevice(id, options),
  /** Several switches at once, one load: {device, room, theme, phase}. */
  go(next) {
    if (DEVICES[next.device]) state.device = next.device;
    if (next.room !== undefined) state.room = next.room;
    if (THEMES.some((t) => t.id === next.theme)) state.theme = next.theme;
    if (PHASES.some(([id]) => id === next.phase)) state.phase = next.phase;
    load();
  },
  room: setRoom,
  theme: setTheme,
  phase: setPhase,
  get ready() {
    return ready || state.device === 'admin';
  },
  /** A title card over the stage (the recordings' opening and closing), or null to lift it. */
  card(card) {
    let box = document.getElementById('card');
    if (!card) {
      box?.classList.remove('is-on');
      return;
    }
    if (!box) {
      box = document.createElement('div');
      box.id = 'card';
      box.className = 'card';
      document.body.append(box);
    }
    const logo = document.createElement('img');
    logo.src = './brand/lockup-dark.svg';
    logo.alt = 'Homeframe';
    const title = document.createElement('p');
    title.className = 'card-title';
    title.textContent = card.title ?? '';
    const sub = document.createElement('p');
    sub.className = 'card-sub';
    sub.textContent = card.sub ?? '';
    const extra = [];
    // The promo's "problem" beat: screens that each do their own thing.
    if (card.kind === 'screens') {
      const row = document.createElement('div');
      row.className = 'card-screens';
      for (const kind of ['tablet', 'phone', 'wall', 'tv']) {
        const s = document.createElement('div');
        s.className = `card-screen card-screen--${kind}`;
        row.append(s);
      }
      extra.push(row);
    }
    if (card.badges?.length) {
      const row = document.createElement('div');
      row.className = 'card-badges';
      for (const text of card.badges) {
        const b = document.createElement('span');
        b.textContent = text;
        row.append(b);
      }
      extra.push(row);
    }
    if (card.kind === 'screens') box.replaceChildren(...extra, title, sub);
    else box.replaceChildren(...(card.logo === false ? [] : [logo]), title, sub, ...extra);
    box.dataset.kind = card.kind ?? '';
    requestAnimationFrame(() => box.classList.add('is-on'));
  },
  /** A finger's touch at a point of the page, so a recording shows what was pressed. */
  tap(x, y) {
    const dot = document.createElement('div');
    dot.className = 'tap';
    dot.style.left = `${x}px`;
    dot.style.top = `${y}px`;
    document.body.append(dot);
    setTimeout(() => dot.remove(), 900);
  },
  caption(text, sub = '') {
    const box = $('caption');
    clearTimeout(captionTimer);
    if (!text) {
      box.classList.remove('is-on');
      captionTimer = setTimeout(() => { box.hidden = true; }, 400);
      return;
    }
    box.hidden = false;
    box.replaceChildren(document.createTextNode(text));
    if (sub) {
      const small = document.createElement('small');
      small.textContent = sub;
      box.append(small);
    }
    requestAnimationFrame(() => box.classList.add('is-on'));
  },
  /**
   * The promo's kinetic captions (tools/media/promo.json): lines that arrive word
   * by word, the newest bright and the ones before it dimmed, in the lower third.
   * `parts` is [{text, at (ms from now), strong}]; [] clears.
   */
  kinetic(parts) {
    const box = $('kinetic') ?? (() => {
      const made = document.createElement('div');
      made.id = 'kinetic';
      made.className = 'kinetic';
      stage.append(made);
      return made;
    })();
    for (const t of kineticTimers) clearTimeout(t);
    kineticTimers = [];
    if (!parts?.length) {
      box.classList.add('is-leaving');
      kineticTimers.push(setTimeout(() => box.replaceChildren(), 400));
      return;
    }
    box.classList.remove('is-leaving');
    box.replaceChildren();
    for (const part of parts) {
      kineticTimers.push(setTimeout(() => {
        for (const old of box.children) old.classList.add('is-before');
        const line = document.createElement('div');
        line.className = `kinetic-line${part.strong ? ' is-strong' : ''}`;
        part.text.split(/(\s+)/).forEach((word, i) => {
          if (!word.trim()) {
            line.append(word);
            return;
          }
          const span = document.createElement('span');
          span.textContent = word;
          span.style.animationDelay = `${i * 45}ms`;
          line.append(span);
        });
        box.append(line);
        while (box.children.length > 2) box.firstElementChild.remove();
      }, Math.max(0, part.at ?? 0)));
    }
  },
  /** A slow push-in (or pull-back) on the device: to `scale` over `ms`. */
  push(scale = 1, ms = 0) {
    const push = $('push');
    push.style.transition = ms ? `transform ${ms}ms cubic-bezier(0.25, 0.1, 0.25, 1)` : 'none';
    push.style.transform = `scale(${scale})`;
  },
};
let kineticTimers = [];

load();
