/**
 * The demo's server, in the visitor's browser (docs/DEMO.md, "In-browser
 * demo"). It answers what the real Homeframe server answers, from what the real
 * server said about the demo house (fixtures/capture.json, made by
 * tools/demo/capture.py), moved to now, with the parts that must move done
 * here: the house's states and service calls (house.js), the calendar, the
 * forecast and the sun on the visitor's own day (time.js), music mode on a
 * stand-in session that plays nothing (pages/music-mode/mock.js), and the few
 * admin changes a visitor may make (add a screen, pick a theme, switch a
 * feature), kept in memory. Anything else that would change the house is
 * refused, as the read-only hosted demo refuses it (backend core/demo.py).
 */

import { createMockMusicServer } from '../../src/pages/music-mode/mock.js';
import { createHouse } from './house.js';
import { createQueues } from './queues.js';
import { calendarEvents, eventsBetween, forecast, shifter, sunUp } from './time.js';
import { DOOR_CAMERA, eventFrames } from './events.js';
import { hear, read, tell, write } from './shared.js';
import { deviceLocales, t } from '../../src/core/i18n.js';
import { createMeals } from './meals.js';
import { forecastInUs, imperial, metricSetPoints, statesInUs } from './units.js';

export const READ_ONLY = 'This demo runs in your browser, so changes like this one are switched off. '
  + 'Run the demo on your own computer to try them (docs/DEMO.md).';

/** Each device the demo shows, as the server would describe it (models/profile.py). */
export const DEVICES = {
  wall: { label: 'Wall', profile: 'pi-15in-1080p', tier: 'high', board: 'livingroom-window', size: [1920, 1080] },
  tablet: { label: 'Tablet', profile: 'ipad', tier: 'standard', board: 'kitchen-window', size: [1280, 800],
    override: { width: 1280, height: 800, orientation: 'landscape' } },
  // An 8-inch tablet on a nightstand, landscape: the bedroom's bedside board.
  bedside: { label: 'Bedside', profile: 'ipad', tier: 'standard', board: 'bedroom-window', size: [1280, 800],
    override: { width: 1280, height: 800, orientation: 'landscape' } },
  phone: { label: 'Phone', profile: 'iphone', tier: 'standard', board: 'livingroom-window', size: [393, 852] },
  tv: { label: 'TV', profile: 'tv-35in-4k', tier: 'high', board: 'livingroom-window', size: [1920, 1080],
    override: { width: 1920, height: 1080, scale: 1 } },
};

/** The demo house's speakers, by room (demo/house.py). */
const SPEAKERS = [
  ['media_player.living_room_speaker', 'living_room', 'Living Room'],
  ['media_player.kitchen_speaker', 'kitchen', 'Kitchen'],
  ['media_player.bedroom_speaker', 'bedroom', 'Bedroom'],
];

/* --- the house without Home Assistant (docs/STANDALONE.md) ------------------
 * Its board is the house board built from Homeframe's own sources: the calendars
 * by link, the Open-Meteo weather, Homeframe's shopping list and the countdowns.
 * Here the demo family's calendars and forecast stand in for them. */
export const STANDALONE_BOARD = 'standalone-window';
/** Homeframe's own calendar ids (backend standalone/), each the demo calendar it shows, and its color. */
export const LOCAL_CALENDARS = {
  'calendar.homeframe_family': ['calendar.family', 'Family', '#4f8ef7'],
  'calendar.homeframe_school': ['calendar.school', 'School', '#e8796b'],
};

/** The standalone house's own entities, as the server's local sources state them. */
export function standaloneStates(states) {
  const weather = Object.values(states).find((s) => s?.entity_id?.startsWith('weather.'));
  const out = {
    'weather.homeframe': {
      entity_id: 'weather.homeframe', state: weather?.state ?? 'partlycloudy',
      attributes: { ...(weather?.attributes ?? {}), friendly_name: 'Springfield', source: 'open_meteo',
        attribution: 'Weather data by Open-Meteo.com' },
    },
    'todo.homeframe_shopping': {
      entity_id: 'todo.homeframe_shopping', state: '3', attributes: { friendly_name: 'Shopping', supported_features: 7 },
    },
  };
  for (const [id, [, name, colour]] of Object.entries(LOCAL_CALENDARS)) {
    out[id] = { entity_id: id, state: 'off', attributes: { friendly_name: name, colour, source: 'ics' } };
  }
  return out;
}

/** A board's window as the standalone house's starter gives it: no tiles, its own sources. */
export function standaloneBoard(dashboard) {
  const board = JSON.parse(JSON.stringify(dashboard));
  board.id = STANDALONE_BOARD;
  board.name = 'Home';
  for (const page of board.pages ?? []) {
    for (const widget of page.widgets ?? []) {
      if (widget.type !== 'window') continue;
      widget.config = {
        calendars: Object.keys(LOCAL_CALENDARS),
        weather: { entity: 'weather.homeframe' },
        todo: 'todo.homeframe_shopping',
        glance: 'full',
        rest: 'photo',
        menu_hide: ['recipes', 'meals'],
        tiles: [],
      };
    }
  }
  return board;
}

/** The household's countdowns (backend standalone/countdowns.py), from today. */
export function countdownsFrom(now) {
  const day = (n) => new Date(now.getFullYear(), now.getMonth(), now.getDate() + n);
  const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
  return [
    { id: 'birthday', title: "Mia's birthday", emoji: '🎂', days: 4, date: iso(day(4)), yearly: true, person: '' },
    { id: 'trip', title: 'Lisbon', emoji: '✈', days: 19, date: iso(day(19)), yearly: false, person: '' },
  ];
}

const json = (body, status = 200) => ({ status, body });

/** What the Watch page's YouTube part is told (backend api/youtube.py): on, no search key, made-up videos. */
export const DEMO_YOUTUBE = {
  on: true,
  search: false,
  here: false,
  screens: [{ id: 'demo-wall', name: 'Living Room', here: false }],
  recent: [
    { video_id: 'demo0000001', title: 'Rainy evening piano (made up)', channel: 'A demo channel', live: false },
    { video_id: 'demo0000002', title: 'Sunday morning DJ set (made up)', channel: 'A demo channel', live: true },
  ],
};
export const NO_YOUTUBE = 'The demo does not load YouTube. On your own Homeframe this would play on the screen, in YouTube\u2019s own player.';
const copy = (value) => (value === undefined ? undefined : JSON.parse(JSON.stringify(value)));

/** `/api/x?b=2&a=1` as capture.py keys it: the query sorted, volatile keys out. */
export function requestKey(url) {
  const pairs = [...url.searchParams.entries()].filter(([k]) => !['_', 'nonce', 't'].includes(k));
  pairs.sort((a, b) => (a[0] === b[0] ? (a[1] < b[1] ? -1 : 1) : a[0] < b[0] ? -1 : 1));
  const query = new URLSearchParams(pairs).toString();
  return url.pathname + (query ? `?${query}` : '');
}

/** Text sizes a screen can be set to (backend models/text_size.py). */
export const TEXT_SIZES = ['standard', 'large', 'larger'];

/** What a wall's sound section is told in the demo (backend panels/av.py `view`). */
export function demoAv(panel) {
  const microphone = { id: 'alsa_input.usb-demo-microphone', name: 'USB microphone', bus: 'usb' };
  const speaker = { id: 'alsa_output.usb-demo-speaker', name: 'USB speaker', bus: 'usb' };
  const hdmi = { id: 'alsa_output.hdmi-demo', name: 'Screen (HDMI)', bus: 'hdmi' };
  const camera = { id: 'usb-demo-camera-video-index0', name: 'USB camera', bus: 'usb' };
  const voice = panel.tablet_voice ?? { enabled: false, wake_word: 'okay_nabu', second_wake_word: 'hey_jarvis', name: null };
  return {
    settings: panel.av ?? {
      microphone: null, speaker: null, camera: null, speaker_volume: null, microphone_volume: null, voice_muted: false,
    },
    devices: {
      audio: { ok: true, why: null, inputs: [microphone], outputs: [hdmi, speaker], hardware: [] },
      cameras: [camera],
      picked: {
        microphone: microphone.id, microphone_auto: true,
        speaker: speaker.id, speaker_auto: true,
        camera: camera.id, camera_auto: true,
      },
    },
    devices_at: null,
    // Not connected: the demo has no screen to test, and the section says so.
    connected: false,
    voice: { ...voice, device_name: `homeframe-${String(panel.id).replace(/_/g, '-')}`, status: null },
    test: null,
  };
}

/**
 * What a screen's "Look inside this screen" section is told in the demo
 * (backend panels/support.py `view`): no report yet, remote access off, and
 * not connected, since the demo has no screen to ask.
 */
export function demoSupport() {
  return {
    connected: false,
    supported: true,
    report: null,
    ssh: { state: 'off', until: null, user: 'homeframe-support' },
    max_hours: 24,
  };
}

/**
 * A room's board from the room editor's pick (backend api/window.py
 * compose_board, the parts a visitor can change): each picked candidate
 * becomes a tile with its label, the scenes chosen become the board's
 * scenes, and a template's face comes with it. Everything else on the board
 * (its idle screen, its night, its theme) stays as it was, as there.
 */
export function composeWindow(dashboard, plan, pick) {
  const board = JSON.parse(JSON.stringify(dashboard));
  const candidates = Object.fromEntries((plan?.candidates ?? []).map((c) => [c.key, c]));
  const scenes = Object.fromEntries((plan?.scenes ?? []).map((s) => [s.entity, s]));
  for (const page of board.pages ?? []) {
    for (const widget of page.widgets ?? []) {
      if (widget.type !== 'window') continue;
      const config = widget.config ?? {};
      const before = config.tiles ?? [];
      const tiles = [];
      for (const { key, label } of pick.tiles ?? []) {
        const c = candidates[key];
        if (!c) continue;
        const tile = { kind: c.kind, label: label || c.label || c.name || key };
        for (const field of ['entity', 'entities', 'camera', 'tv_room']) if (c[field]) tile[field] = c[field];
        // A tile the board already has keeps its own make-up (its chosen lights, its camera).
        const had = before.find((old) => old.kind === tile.kind && (old.entity ?? old.camera) === (tile.entity ?? tile.camera));
        for (const field of ['entities', 'camera', 'tv_room']) if (had?.[field]) tile[field] = had[field];
        tiles.push(tile);
      }
      config.tiles = tiles.slice(0, 6);
      config.scenes = (pick.scenes ?? []).filter((id) => scenes[id]).map((id) => ({ entity: id, label: scenes[id].label ?? scenes[id].name ?? id }));
      // A template names the board's job (board_templates.apply_settings); the bedside
      // template is the bedside face, resting dark. Any other face stays as it was.
      if (pick.template) config.job = pick.template;
      if (pick.template === 'bedside') Object.assign(config, { face: 'bedside', rest: 'dark' });
      widget.config = config;
    }
  }
  board.version = (board.version ?? 1) + 1;
  return board;
}

/**
 * `night`: the landing page's Night (the window's own night, held). `awake`: its
 * Day or Evening, asked for outright: the board is not in its own night and the
 * sun is where the time of day says, whatever the visitor's hour (a demo opened
 * at midnight on "Day" showed a dark, dimmed board).
 */
export function createServer({ capture, base = '', device = 'wall', clock = () => new Date(), textSize = null, fresh = false, newRooms = false, night = false, awake = null }) {
  const shift = shifter(capture.captured_at, clock().getTime());
  const http = {};
  for (const [key, entry] of Object.entries(capture.http)) http[key] = { status: entry.status, body: shift(entry.body) };
  const sockets = {};
  for (const [key, frames] of Object.entries(capture.sockets)) sockets[key] = shift(frames);
  const misses = [];
  // The living house's frames as the server sent them, moved to now like the rest.
  const capturedEvents = capture.events ? shift(capture.events) : null;

  // Every board's states, in one house.
  const initial = {};
  for (const frames of Object.values(sockets)) {
    for (const frame of frames) if (frame.type === 'states') Object.assign(initial, frame.states);
  }
  const house = createHouse({ states: initial, sunUp: () => (awake ? awake === 'day' : sunUp(clock())) });
  // The demo's speakers are Music Assistant's, so the Now Playing card has a queue to list.
  for (const [entity] of SPEAKERS) {
    const st = house.states[entity];
    if (st) st.attributes = { ...(st.attributes ?? {}), mass_player_type: 'player' };
  }
  // The house is kept as captured (metric); a screen in a °F language sees it in US units (units.js).
  const appearance = Object.values(sockets).flat().find((f) => f.type === 'hello')?.appearance;
  const us = imperial(appearance, new URLSearchParams(globalThis.location?.search ?? '').get('locale'), deviceLocales());
  const view = (states) => (us ? statesInUs(states) : states);
  setInterval(() => house.tick(), 60_000);

  /* Music: the stand-in session (it keeps time, plays nothing), on the demo
   * house's own speakers. Every change reaches every open screen, as the
   * server's `music_mode` push does. */
  const music = createMockMusicServer({
    latency: 60,
    rooms: () => SPEAKERS.map(([, id, name], i) => ({
      id, name, in: false, available: true, audio: 'speaker', tv: id === 'living_room' ? 'living_room' : null,
      volume: [30, 25, 18][i], muted: false,
    })),
    // "Follow me" is on in the demo house: a made-up person the music can
    // follow, walked to the next room every few seconds (mock.js).
    follow: { id: 'person_alex', name: 'Alex' },
    followEvery: 7,
  });
  const open = new Set();
  music.subscribe((state) => {
    for (const socket of open) if (socket.kind === 'panel') socket.push({ type: 'music_mode', state });
  });
  house.onChange((changed) => {
    for (const socket of open) socket.changed?.(changed);
  });

  /* --- the boards, as each device is sent them ------------------------- */
  const profiles = Object.fromEntries((http['/api/profiles']?.body?.profiles ?? []).map((p) => [p.id, p]));
  const assignments = () => http['/api/themes']?.body?.assignments ?? { house: 'artifact', rooms: {}, screens: {} };

  function themeFor(board) {
    const a = assignments();
    const room = board?.id?.replace(/-window$/, '').replace('livingroom', 'living_room');
    const id = a.rooms?.[room] ?? a.house;
    return http[`/api/themes/${id}`]?.body?.compiled ?? null;
  }

  function enrich(dashboard) {
    const board = copy(dashboard);
    for (const page of board.pages ?? []) {
      for (const widget of page.widgets ?? []) {
        if (widget.type !== 'window') continue;
        // The demo house's speakers, so the menu has Music and music mode.
        widget.config.speakers = { entities: SPEAKERS.map(([id]) => id) };
      }
    }
    return board;
  }

  function hello(boardId) {
    const solo = boardId === STANDALONE_BOARD;
    const frames = (!solo && sockets[boardId]) || sockets[DEVICES[device].board] || sockets['livingroom-window'];
    const captured = frames.find((f) => f.type === 'hello');
    const spec = DEVICES[device] ?? DEVICES.wall;
    const profile = { ...(profiles[spec.profile] ?? captured.profile), ...(spec.override ?? {}) };
    const out = copy(captured);
    // A board the visitor built in the admin (composeWindow), in any frame of this tab.
    const built = read('boards', {})[captured.dashboard?.id];
    out.dashboard = enrich(built ?? captured.dashboard);
    if (device === 'bedside') {
      // The bedside screen is the bedside face (backend board_templates `bedside`).
      for (const page of out.dashboard.pages ?? []) {
        for (const widget of page.widgets ?? []) {
          if (widget.type === 'window' && !widget.config.face) Object.assign(widget.config, { face: 'bedside', rest: 'dark' });
        }
      }
    }
    if (TEXT_SIZES.includes(textSize)) out.text_size = { screen: textSize, person: null };
    out.profile = { ...profile, resolved_tier: spec.tier, ppi: null, touch_min_px: profile.touch_min_px ?? 44 };
    out.capabilities = { ...captured.capabilities, tier: spec.tier, blur: spec.tier === 'high' };
    const theme = themeFor(captured.dashboard);
    if (theme) out.appearance = { ...out.appearance, theme };
    out.build = 'demo';
    out.ha_connected = true;
    // A visitor looking at a screen in a web page, with a mouse as often as a
    // finger: the side of the glass an admin's preview is on, not a wall panel.
    // Without it the runtime took the page for a kiosk and hid the pointer over
    // every screen (runtime/boot-connection.js, `data-device`).
    out.preview = true;
    if (solo) {
      out.dashboard = standaloneBoard(out.dashboard);
      out.mode = 'standalone';
    }
    // After the house without Home Assistant is made: it writes the window's settings anew,
    // and Day on it at a visitor's midnight was the dim night face.
    if (awake) {
      // No hours of its own night (pages/window-day.js isNightFor: from === until is never).
      for (const page of out.dashboard.pages ?? []) {
        for (const widget of page.widgets ?? []) {
          if (widget.type === 'window') widget.config.night = { ...(widget.config.night ?? {}), entity: null, from: '00:00', until: '00:00' };
        }
      }
    }
    return { out, frames, solo };
  }

  /* --- sockets ---------------------------------------------------------- */
  const local = (pathname) => (base && pathname.startsWith(`${base}/`) ? pathname.slice(base.length) : pathname);

  function socket(url, peer) {
    const path = local(url.pathname);
    if (path === '/ws/panel') return panelSocket(url, peer);
    if (path === '/ws/admin') return replaySocket(sockets['/ws/admin:admin'] ?? [], peer, 'admin');
    if (path === '/ws/preview') {
      const ids = (url.searchParams.get('entity_ids') ?? '').split(',').filter(Boolean);
      const session = {
        kind: 'preview',
        push: (m) => peer.receive(m),
        changed: (states) => {
          const mine = Object.fromEntries(Object.entries(states).filter(([id]) => ids.includes(id)));
          if (Object.keys(mine).length) peer.receive({ type: 'state_changed', states: view(mine) });
        },
        send() {},
        close: () => open.delete(session),
      };
      open.add(session);
      setTimeout(() => peer.receive({ type: 'states', states: view(Object.fromEntries(ids.map((id) => [id, house.states[id]]).filter(([, s]) => s))) }), 20);
      return session;
    }
    return null;
  }

  function replaySocket(frames, peer, kind) {
    const session = { kind, push: (m) => peer.receive(m), send() {}, close: () => open.delete(session) };
    open.add(session);
    frames.forEach((frame, i) => setTimeout(() => peer.receive(frame), 20 + i * 10));
    return session;
  }

  function panelSocket(url, peer) {
    const boardId = url.searchParams.get('dashboard_id') ?? DEVICES[device].board;
    const { out, frames, solo } = hello(boardId);
    const mine = new Set(solo ? [] : Object.keys(frames.find((f) => f.type === 'states')?.states ?? {}));
    if (!solo) for (const [id] of SPEAKERS) mine.add(id);
    if (!solo) mine.add('todo.shopping_list');
    const own = solo ? standaloneStates(house.states) : {};
    const statesNow = () => view({
      ...Object.fromEntries([...mine].filter((id) => house.states[id]).map((id) => [id, house.states[id]])),
      ...own,
    });
    const session = {
      kind: 'panel',
      push: (m) => peer.receive(m),
      changed(states) {
        const ours = Object.fromEntries(Object.entries(states).filter(([id]) => mine.has(id)));
        if (Object.keys(ours).length) peer.receive({ type: 'state_changed', states: view(ours) });
      },
      send(text) {
        let message;
        try {
          message = JSON.parse(text);
        } catch {
          return;
        }
        if (message.type === 'ping') {
          peer.receive({ type: 'pong', now: Date.now() / 1000 });
        } else if (message.type === 'call_service') {
          const data = us && message.domain === 'climate' ? metricSetPoints(message.service_data ?? {}) : message.service_data ?? {};
          house.call(message.domain, message.service, message.target ?? {}, data);
          setTimeout(() => peer.receive({ type: 'result', id: message.id, success: true }), 40);
        } else if (message.type === 'subscribe_template') {
          peer.receive({ type: 'template_result', widget_id: message.widget_id, result: '' });
        } else if (message.type === 'refresh') {
          peer.receive({ type: 'states', states: statesNow() });
        }
      },
      close: () => open.delete(session),
    };
    open.add(session);
    const opening = [
      out,
      { type: 'states', states: statesNow() },
      // Awake: the visitor is standing in front of it.
      { type: 'screen_power', on: true },
      ...frames.filter((f) => !['hello', 'states', 'screensaver', 'screen_power'].includes(f.type)),
      { type: 'notes', notes: copy(notes) },
      { type: 'alerts', alerts: copy(liveAlerts) },
      { type: 'music_mode', state: music.state },
    ];
    // Night asked for (the landing page's Night): the window's own night, the
    // way the admin's "Test the night face" shows it (api/admin_test.py), held.
    if (night) {
      const dark = { type: 'preview', what: 'night', seconds: 600 };
      opening.push(dark);
      session.nightTimer = setInterval(() => peer.receive(copy(dark)), 540_000);
      const close = session.close;
      session.close = () => { clearInterval(session.nightTimer); close(); };
    }
    opening.forEach((frame, i) => setTimeout(() => peer.receive(copy(frame)), 10 + i * 5));
    return session;
  }

  /* --- HTTP ------------------------------------------------------------- */
  const pushAll = (message) => {
    for (const s of open) if (s.kind === 'panel') s.push(message);
  };

  const players = () => SPEAKERS.map(([entity, , name]) => {
    const st = house.states[entity];
    return { id: `demo-${entity.split('.')[1]}`, name, available: true, playing: st?.state === 'playing', entity_id: entity };
  });

  const TRACKS = [
    ['Morning Tide', 'The Lanterns', 'Harbor Lights'], ['Paper Planes at Dusk', 'Juniper Avenue', 'Low Sun'],
    ['Slow Orbit', 'Field Notes', 'Small Hours'], ['Wildflower Static', 'The Lanterns', 'Harbor Lights'],
    ['Northbound', 'Cedar & Pine', 'Overland'], ['Glass Garden', 'Juniper Avenue', 'Low Sun'],
    ['Morning Light', 'The Demo Band', 'Quiet Hours'], ['Kitchen Radio', 'Cedar & Pine', 'Overland'],
  ];
  // What is up next on each speaker (shim/queues.js, #241).
  const queues = createQueues({ tracks: TRACKS, stateOf: (entity) => house.states[entity], push: (m) => pushAll(m) });
  const cover = (album) => `https://covers.example/${encodeURIComponent(album)}.jpg`;
  const library = () => ({ shelves: {
    recent: TRACKS.map(([name, artist, album], i) => ({ uri: `library://track/r${i}`, name, kind: 'track', artist, album, image: cover(album) })),
    playlists: ['Sunday Kitchen', 'Focus', 'Dinner Party', 'Rainy Day'].map((name, i) => ({ uri: `library://playlist/${i}`, name, kind: 'playlist', image: cover(name) })),
    albums: ['Harbor Lights', 'Low Sun', 'Overland', 'Quiet Hours', 'Small Hours'].map((name, i) => ({ uri: `library://album/${i}`, name, kind: 'album', artist: TRACKS[i][1], image: cover(name) })),
  } });

  const MUSIC_MODE = {
    start: (b) => music.api.musicModeStart(b.rooms ?? 'all', { uri: b.uri }),
    rooms: (b) => music.api.musicModeRooms({ add: b.add ?? [], remove: b.remove ?? [] }),
    transport: (b) => music.api.musicModeTransport(b.action, b.position),
    mode: (b) => music.api.musicModeSetMode(b),
    volume: (b) => music.api.musicModeVolume(b.level, b.room),
    mute: (b) => music.api.musicModeMute(b.muted, b.room),
    play: (b) => music.api.musicModePlay(b.uri, b.enqueue),
    queue: (b) => music.api.musicModeQueue(b.action, { itemId: b.item_id, to: b.to }),
    follow: (b) => music.api.musicModeFollow(Boolean(b.on), b.person),
    'follow/resume': () => music.api.musicModeFollowResume(),
    end: () => music.api.musicModeEnd(),
  };

  function feature(id, body) {
    const list = http['/api/features']?.body?.features;
    const item = list?.find((f) => f.id === id);
    if (!item) return json({ detail: 'No such feature' }, 404);
    if (typeof body.enabled === 'boolean') item.enabled = body.enabled;
    return json(item);
  }

  function addScreen(body) {
    const list = http['/api/panels']?.body;
    const panels = Array.isArray(list) ? list : list?.panels;
    const id = String(body.id || (body.name ?? 'screen').toLowerCase().replace(/[^a-z0-9]+/g, '-')).slice(0, 40) || 'screen';
    const template = copy(panels?.find((p) => p.id === 'bedroom') ?? {});
    const made = { ...template, id, name: body.name ?? 'New screen', room_id: body.room_id ?? null };
    if (panels && !panels.some((p) => p.id === id)) panels.push(made);
    http[`/api/panels/${id}`] = json(made);
    return json({ panel: made, token: 'demo', kiosk_url: `${base}/dashboards/livingroom-window`, note: '' });
  }

  function assignTheme(body) {
    const a = assignments();
    if (body.scope === 'house') a.house = body.theme;
    else if (body.scope === 'room') a.rooms = { ...a.rooms, [body.target]: body.theme };
    else if (body.scope === 'screen') a.screens = { ...a.screens, [body.target]: body.theme };
    return json({ ...a, can_revert: [], panels_reloaded: 0 });
  }

  function revertTheme(body) {
    const a = assignments();
    if (body.scope === 'house') a.house = 'artifact';
    else if (body.scope === 'room') delete a.rooms?.[body.target];
    else if (body.scope === 'screen') delete a.screens?.[body.target];
    return json({ ...a, can_revert: [], panels_reloaded: 0 });
  }

  /* A screen waiting on the network, so "Add a screen" has something to show
   * (the capture's server ran in a container and could hear nothing). An
   * address from the documentation range (RFC 5737): nobody's. */
  const FOUND = {
    devices: [{
      address: '192.0.2.41', name: 'Raspberry Pi 5', kind: 'screen', flow: 'pi', model: 'Raspberry Pi 5 Model B',
      services: ['_homeframe-agent._tcp'], adb: '', pairing_open: false, known: null, found_by: ['mdns'],
      key: 'screen@192.0.2.41',
    }],
    hidden: [],
    network_mode: 'host',
    subnets: [],
    note: '',
  };

  /* --- the living house (events.js) -------------------------------------
   * The alerts and notes every open screen holds, so a Dismiss or a Stop on
   * one takes the card off, and a note sent stays under the weather. */
  let liveAlerts = copy(http['/api/alerts/live']?.body?.alerts ?? []);
  let notes = copy(http['/api/notes/here']?.body?.notes ?? []);
  const pushAlerts = () => pushAll({ type: 'alerts', alerts: copy(liveAlerts) });

  /** Something happens in the house: `doorbell`, `timer`, `reminder`, `weather`, `note`, `music`. */
  async function fire(name, { text = '' } = {}) {
    if (name === 'music') {
      // A new playlist everywhere, as music mode starts it (docs/MUSIC-MODE.md).
      const playlists = library().shelves.playlists;
      const next = playlists[(musicTurn += 1) % playlists.length];
      await music.api.musicModeStart('all', { uri: next.uri });
      const track = TRACKS[musicTurn % TRACKS.length];
      const speaker = house.states['media_player.living_room_speaker'];
      if (speaker) {
        Object.assign(speaker.attributes, { media_title: track[0], media_artist: track[1], media_album_name: track[2],
          media_duration: 200, media_position: 0, entity_picture: null });
        house.call('media_player', 'media_play', { entity_id: speaker.entity_id }, {});
      }
      return true;
    }
    const frames = eventFrames(name, { captured: capturedEvents, notes, now: clock().getTime(), text });
    if (!frames.length) return false;
    for (const frame of frames) {
      if (frame.type === 'intercom' && frame.call?.mode === 'doorbell') {
        // Each press is a ring of its own, now: it dings again, and the screen can take it.
        doorCall = { ...copy(frame.call), id: `demo-doorbell-${(doorRings += 1)}`, started_ms: clock().getTime() };
        pushAll({ type: 'intercom', call: copy(doorCall) });
      } else if (frame.type === 'weather_alerts') {
        // Not a frame of the server's: it puts them on the weather entity, and the screens hear that.
        house.weatherAlerts(copy(frame.alerts));
      } else if (frame.type === 'alerts') {
        const keys = new Set(frame.alerts.map((a) => a.key ?? a.rule_id));
        liveAlerts = [...frame.alerts, ...liveAlerts.filter((a) => !keys.has(a.key ?? a.rule_id))];
        pushAlerts();
      } else {
        if (frame.type === 'notes') notes = copy(frame.notes);
        pushAll(copy(frame));
      }
    }
    return true;
  }
  let musicTurn = 0;
  // The doorbell's ring in flight (a call from the door, intercom/calls.py), and how it ends here.
  let doorCall = null;
  let doorRings = 0;
  function endDoorCall(id, action) {
    if (!doorCall || doorCall.id !== id) return json({ detail: { error: 'No such call', code: 'no_call' } }, 404);
    const answered = action === 'answer';
    const ended = { ...doorCall, state: 'ended', reason: answered ? 'answered' : 'declined',
      door: { ...doorCall.door, by: answered ? t('demo.event.doorbell.by') : null } };
    doorCall = null;
    return json(ended);
  }

  function dismissAlert(key) {
    liveAlerts = liveAlerts.filter((a) => a.key !== key && a.rule_id !== `house:${key}`);
    pushAlerts();
    return json({ ok: true });
  }

  /* --- the admin's changes a visitor may make, kept in this tab ----------
   * A room's board (the room editor), the setup guide's answers, a screen
   * paired by its code. Shared with the other frames (shared.js), so a board
   * built in the admin is the one the screens beside it show. */
  const boardsBuilt = () => read('boards', {});

  function roomBoardId(roomId) {
    const plan = http[`/api/window/rooms/${roomId}`]?.body;
    return plan?.board_id ?? `${roomId.replace('_', '')}-window`;
  }

  function roomWindow(u, roomId) {
    const template = u.searchParams.get('template');
    const hit = http[requestKey(u)] ?? http[`/api/window/rooms/${roomId}`];
    if (!hit) return json({ detail: 'Not in the demo house' }, 404);
    const plan = copy(hit.body);
    const built = boardsBuilt()[plan.board_id];
    if (built && !template) {
      const config = built.pages?.[0]?.widgets?.find((w) => w.type === 'window')?.config ?? {};
      const byEntity = Object.fromEntries((plan.candidates ?? []).map((c) => [c.entity ?? c.camera ?? c.key, c.key]));
      plan.pick = {
        tiles: (config.tiles ?? []).map((tile) => ({ key: byEntity[tile.entity ?? tile.camera] ?? tile.entity, label: tile.label })),
        scenes: (config.scenes ?? []).map((sc) => sc.entity),
      };
    }
    return json(plan);
  }

  function publishRoom(roomId, body) {
    const plan = http[`/api/window/rooms/${roomId}`]?.body;
    const boardId = roomBoardId(roomId);
    const current = boardsBuilt()[boardId] ?? http[`/api/dashboards/${boardId}`]?.body;
    if (!plan || !current) return json({ detail: 'Not in the demo house' }, 404);
    let pick = { tiles: body.tiles ?? [], scenes: body.scenes ?? [], template: body.template ?? null };
    if (body.template && !pick.tiles.length) {
      const fromTemplate = http[`/api/window/rooms/${roomId}?template=${body.template}`]?.body?.pick;
      if (fromTemplate) pick = { ...fromTemplate, template: body.template };
    }
    const board = composeWindow(current, plan, pick);
    write('boards', { ...boardsBuilt(), [boardId]: board });
    tell({ kind: 'board', id: boardId, room: roomId });
    return json({ ok: true, board_id: boardId, version: board.version, panels_reloaded: 0, assigned: [], warnings: [] });
  }

  function saveBoard(id, body, publish) {
    const current = boardsBuilt()[id] ?? http[`/api/dashboards/${id}`]?.body;
    if (!current) return json({ detail: 'Not in the demo house' }, 404);
    const board = publish ? current : { ...current, ...body, id, version: (current.version ?? 1) + 1 };
    write('boards', { ...boardsBuilt(), [id]: board });
    if (publish) tell({ kind: 'board', id });
    return json(publish ? { ok: true, version: board.version, panels_reloaded: 0, warnings: [] } : board);
  }

  // The setup guide (frontend admin SetupGuide.tsx): where it is, and its answers.
  const progress = () => read('setup-progress', null) ?? {
    ...copy(http['/api/setup/progress']?.body ?? {}),
    current_step: new URLSearchParams(globalThis.location?.search ?? '').get('step') ?? 'welcome',
    finished: false,
  };
  function saveProgress(patch) {
    const next = { ...progress(), ...patch, updated_at: clock().toISOString() };
    if (patch.finished) next.finished_at = clock().toISOString();
    write('setup-progress', next);
    return json(next);
  }
  const have = () => read('have', null) ?? copy(http['/api/setup/have']?.body ?? { items: [], basics: [], saved: false, steps: [] });
  function saveHave(chosen) {
    const list = have();
    for (const item of list.items ?? []) item.chosen = chosen.includes(item.id);
    list.saved = true;
    write('have', list);
    const turnedOn = (list.items ?? []).filter((i) => i.chosen).flatMap((i) => i.features ?? []);
    return json({ chosen, turned_on: turnedOn, steps: (list.items ?? []).filter((i) => i.chosen).flatMap((i) => i.steps ?? []) });
  }
  // `fresh`: the admin as a new install sees it (the landing page's setup walk-through):
  // Home Assistant not set up yet, so the guide asks "Do you use Home Assistant?".
  const standalone = () => {
    const state = copy(http['/api/standalone']?.body ?? {});
    const mode = read('standalone-mode');
    if (mode) Object.assign(state, { mode, effective_mode: mode });
    if (fresh) state.ha_configured = false;
    return state;
  };

  /* Pairing by code (backend api/pairing.py): the new screen's page (demo/pair)
   * asks for a code and waits; the admin looks the code up and claims it. */
  const pending = () => read('pairing', null);
  // The server's own codes (panels/pairing.py): six letters a person cannot misread, shown ACD-3FG.
  const CODE_ALPHABET = 'ACDEFGHJKMNPRTUVWXY34679';
  const plainCode = (typed) => String(typed ?? '').toUpperCase().replace(/[^A-Z0-9]/g, '');
  function pairStart(body) {
    const raw = Array.from({ length: 6 }, () => CODE_ALPHABET[Math.floor(Math.random() * CODE_ALPHABET.length)]).join('');
    const code = `${raw.slice(0, 3)}-${raw.slice(3)}`;
    const entry = { pair_id: `demo-${raw}`, secret: 'demo', code: raw, shown: code, expires_in: 600, kind: body.kind ?? 'browser',
      label: body.label ?? '', started: clock().getTime(), status: 'waiting' };
    write('pairing', entry);
    tell({ kind: 'pairing', code });
    return json({ pair_id: entry.pair_id, secret: 'demo', code, expires_in: 600 });
  }
  async function pairWait(body) {
    // Held, as the server holds it, but briefly: the page asks again.
    for (let i = 0; i < 10; i += 1) {
      const entry = pending();
      if (!entry || entry.pair_id !== body.pair_id) return json({ status: 'expired' });
      if (entry.status === 'paired') return json({ status: 'paired', next: entry.next });
      await new Promise((resolve) => setTimeout(resolve, 300));
    }
    return json({ status: 'waiting' });
  }
  const waitingEntry = (entry) => ({
    kind: 'agent', kind_label: t('demo.pair.kind'), label: t('demo.pair.label'), address: '192.0.2.41', expires_in: 600,
    waiting_s: Math.round((clock().getTime() - entry.started) / 1000), shown: true,
  });
  function pairLookup(body) {
    const entry = pending();
    const code = plainCode(body.code);
    if (!entry || entry.status !== 'waiting' || entry.code !== code) {
      return json({ detail: t('demo.pair.unknown') }, 404);
    }
    return json(waitingEntry(entry));
  }
  function pairClaim(body) {
    const entry = pending();
    const code = plainCode(body.code);
    if (!entry || entry.code !== code) return json({ detail: t('demo.pair.expired') }, 404);
    const room = body.room_id || 'kitchen';
    const board = body.dashboard_id || roomBoardId(room);
    const id = body.existing || body.id || String(body.name ?? 'new-screen').toLowerCase().replace(/[^a-z0-9]+/g, '-');
    const name = body.name || t('demo.pair.name');
    addScreen({ id, name, room_id: room });
    const next = `${base}/dashboards/${board}?as=tablet&device=wall&theme=${assignments().house ?? 'artifact'}`;
    write('pairing', { ...entry, status: 'paired', next, panel: id });
    tell({ kind: 'paired', id, name, room, board });
    return json({ ok: true, kind: 'agent', id, name, new: !body.existing });
  }

  // Recipes, the meal plan and cook mode (meals.js): the demo house has made-up ones.
  const meals = createMeals({
    clock,
    push: (message) => pushAll(message),
    addToList: (lines) => {
      const have = new Set(house.todoItems().map((item) => String(item.summary ?? '').toLowerCase()));
      const added = lines.filter((line) => !have.has(line.toLowerCase()));
      for (const line of added) house.todo('add_item', { item: line });
      return added;
    },
    listItems: () => house.todoItems().filter((item) => item.status !== 'completed').map((item) => String(item.summary ?? '')),
  });

  const ROUTES = [
    ...meals.routes,
    ['GET', /^\/api\/provision\/found$/, () => json(copy(FOUND))],
    ['GET', /^\/api\/ha\/calendar$/, (u) => {
      const asked = (u.searchParams.get('entity_ids') ?? '').split(',').filter(Boolean);
      // Homeframe's own calendars show the demo calendar each stands for, in its color.
      const behind = Object.fromEntries(Object.entries(LOCAL_CALENDARS).map(([id, [demo]]) => [demo, id]));
      const ids = asked.map((id) => LOCAL_CALENDARS[id]?.[0] ?? id);
      const events = eventsBetween(ids, u.searchParams.get('start'), u.searchParams.get('end'), clock()).map((event) => {
        const local = asked.includes(behind[event.entity_id]) ? behind[event.entity_id] : null;
        return local ? { ...event, entity_id: local, colour: LOCAL_CALENDARS[local][2] } : event;
      });
      return json({ events });
    }],
    ['GET', /^\/api\/standalone\/countdowns\/next$/, () => json({ countdowns: countdownsFrom(clock()) })],
    ['GET', /^\/api\/ha\/weather\/forecast$/, (u) => json({ entity_id: u.searchParams.get('entity_id'),
      type: u.searchParams.get('forecast_type') ?? 'daily',
      forecast: forecast(u.searchParams.get('forecast_type'), clock()).map((entry) => (us ? forecastInUs(entry) : entry)) })],
    // The board's morning brief: its weather in the screen's units, as the server says it.
    ['GET', /^\/api\/brief\/here$/, (u) => {
      const hit = http[requestKey(u)] ?? http['/api/brief/here'];
      if (!hit) return json({ detail: 'Not in the demo house' }, 404);
      const body = copy(hit.body);
      const w = body?.brief?.weather;
      if (us && w) for (const key of ['temperature', 'high', 'low']) if (typeof w[key] === 'number') w[key] = Math.round(w[key] * 9 / 5 + 32);
      // Its events are the calendar's own, on the visitor's day (time.js): the captured
      // ones, moved to now, said the dentist was at another hour than the calendar did.
      if (Array.isArray(body?.brief?.events)) {
        const now = clock();
        const today = (iso) => new Date(iso).toDateString() === now.toDateString();
        const kept = new Set(body.brief.events.map((event) => event.uid));
        body.brief.events = calendarEvents(now)
          .filter((event) => kept.has(event.uid) && event.start.includes('T') && today(event.start))
          .map((event) => ({
            title: event.summary, start: event.start, start_ms: Date.parse(event.start), all_day: false,
            ...(event.location ? { location: event.location } : {}), calendar: event.entity_id, uid: event.uid,
          }));
      }
      return { status: hit.status, body };
    }],
    ['GET', /^\/api\/ha\/todo$/, () => json(meals.listed(house.todoItems()))],
    ['GET', /^\/api\/ha\/state$/, (u) => {
      const st = house.states[u.searchParams.get('entity_id')];
      return st ? json(view({ [st.entity_id]: st })[st.entity_id]) : json({ detail: 'Not found' }, 404);
    }],
    // The chore chart (pages/window-chores.js): a check sticks until the page is
    // loaded again, the points and the goal count up, and a day that is all done
    // unlocks what it was holding, as chores/service.py does.
    ['GET', /^\/api\/chores\/today$/, () => json(choresToday())],
    ['POST', /^\/api\/chores\/([^/]+)\/done$/, (u, b, m) => choreDone(decodeURIComponent(m[1]), b.done !== false)],
    ['POST', /^\/api\/chores\/routines\/([^/]+)\/steps\/(\d+)$/, (u, b, m) => choreStep(decodeURIComponent(m[1]), Number(m[2]), b.done !== false)],
    ['POST', /^\/api\/ha\/todo\/(add|update|remove)$/, (u, b, m) => {
      const service = { add: 'add_item', update: 'update_item', remove: 'remove_item' }[m[1]];
      house.todo(service, { item: b.item, status: b.status, rename: b.rename });
      return json({ ok: true });
    }],
    ['GET', /^\/api\/music\/status$/, () => json({ available: true, server: 'Music Assistant' })],
    ['GET', /^\/api\/music\/players$/, () => json({ players: players() })],
    ['GET', /^\/api\/music\/library$/, () => json(library())],
    ['GET', /^\/api\/music\/search$/, async (u) => json(await music.api.musicSearch(u.searchParams.get('q') ?? ''))],
    ['GET', /^\/api\/music\/playlists$/, async () => json(await music.api.musicPlaylists())],
    ['GET', /^\/api\/music\/playlists\/([^/]+)\/tracks$/, async (u, b, m) => json(await music.api.musicPlaylistTracks(decodeURIComponent(m[1])))],
    ['GET', /^\/api\/music\/mode$/, async () => json(await music.api.musicMode())],
    ['POST', /^\/api\/music\/mode\/(\w+(?:\/\w+)?)$/, async (u, b, m) => {
      const run = MUSIC_MODE[m[1]];
      return run ? json(await run(b)) : json({ detail: 'Not found' }, 404);
    }],
    ['GET', /^\/api\/music\/up-next$/, (u) => json(queues.read(u.searchParams.get('entity'), Number(u.searchParams.get('limit')) || 3))],
    ['POST', /^\/api\/music\/play$/, (u, b) => {
      // A speaker plays it (no sound in the demo): its tile and the dock follow.
      const ids = b.player_ids ?? [b.player_id];
      if (b.enqueue === 'add' || b.enqueue === 'next') {
        for (const id of ids) {
          const entity = SPEAKERS.find(([e]) => `demo-${e.split('.')[1]}` === id)?.[0];
          if (entity) queues.edit(entity, b.enqueue, b.uri);
        }
        return json({ ok: true });
      }
      const track = TRACKS[Math.abs([...String(b.uri)].reduce((h, c) => (h * 31 + c.charCodeAt(0)) | 0, 7)) % TRACKS.length];
      for (const id of ids) {
        const entity = SPEAKERS.find(([e]) => `demo-${e.split('.')[1]}` === id)?.[0];
        if (!entity) continue;
        Object.assign(house.states[entity].attributes, {
          media_title: track[0], media_artist: track[1], media_album_name: track[2], media_duration: 200,
          media_position: 0, entity_picture: null,
        });
        house.call('media_player', 'media_play', { entity_id: entity }, {});
      }
      return json({ ok: true });
    }],
    ['GET', /^\/api\/themes\/([a-z0-9-]+)$/, (u, b, m) => http[`/api/themes/${m[1]}`] ?? json({ detail: 'Not found' }, 404)],
    ['PUT', /^\/api\/themes\/assignments$/, (u, b) => assignTheme(b)],
    ['POST', /^\/api\/themes\/assignments\/revert$/, (u, b) => revertTheme(b)],
    ['PUT', /^\/api\/features\/([\w-]+)$/, (u, b, m) => feature(m[1], b)],
    ['POST', /^\/api\/panels$/, (u, b) => addScreen(b)],
    ['POST', /^\/api\/auth\/(login|logout)$/, () => json({ ok: true, user: http['/api/auth/me']?.body?.user, csrf_token: 'demo' })],
    ['POST', /^\/api\/panels\/[^/]+\/heartbeat$/, () => json({ ok: true })],
    ['POST', /^\/api\/alerts\/house\/([^/]+)\/(dismiss|action)$/, (u, b, m) => dismissAlert(decodeURIComponent(m[1]))],
    // "Dinner's ready" (backend moments/dinner.py): the demo house's two people
    // at home are told; nothing leaves the page.
    ['POST', /^\/api\/moments\/dinner$/, () => json({ ok: true, said: 'Told Alex and Jamie.', to: ['Alex', 'Jamie'], ids: [], why: null })],
    // The doorbell's ring (events.js): this screen takes it or dismisses it; there is nobody to call.
    ['GET', /^\/api\/intercom$/, () => json({ can_call: false, can_answer: true, audio: 'browser', rooms: [],
      calls: doorCall ? [copy(doorCall)] : [], missed: [] })],
    ['POST', /^\/api\/intercom\/calls\/([\w-]+)\/(answer|decline|hangup)$/, (u, b, m) => endDoorCall(m[1], m[2])],
    ['GET', /^\/api\/alerts\/live$/, () => json({ alerts: copy(liveAlerts) })],
    ['GET', /^\/api\/notes\/here$/, () => json({ notes: copy(notes) })],
    // The made-up front door camera (pictures.js paints its picture); no stream.
    ['GET', /^\/api\/frigate\/cameras$/, () => json({ cameras: [{ camera: DOOR_CAMERA, name: DOOR_CAMERA, label: t('demo.camera.front') }] })],
    ['POST', /^\/api\/frigate\/webrtc$/, () => json({ detail: 'The demo has no camera stream.' }, 503)],
    ['GET', /^\/api\/frigate\/events$/, () => json({ events: [] })],
    // The room editor (admin RoomWindow.tsx), in memory.
    ['GET', /^\/api\/window\/rooms\/([\w-]+)$/, (u, b, m) => roomWindow(u, m[1])],
    ['PUT', /^\/api\/window\/rooms\/([\w-]+)$/, (u, b, m) => publishRoom(m[1], b)],
    ['GET', /^\/api\/dashboards\/([\w-]+)$/, (u, b, m) => {
      const built = boardsBuilt()[m[1]];
      return built ? json(copy(built)) : http[`/api/dashboards/${m[1]}`] ?? json({ detail: 'Not found' }, 404);
    }],
    ['PUT', /^\/api\/dashboards\/([\w-]+)$/, (u, b, m) => saveBoard(m[1], b, false)],
    ['POST', /^\/api\/dashboards\/([\w-]+)\/publish$/, (u, b, m) => saveBoard(m[1], b, true)],
    ['GET', /^\/api\/ha\/status$/, () => json({ ...copy(http['/api/ha/status']?.body ?? {}), ...(fresh ? { connected: false } : {}) })],
    ['GET', /^\/api\/setup\/ha$/, () => json({ ...copy(http['/api/setup/ha']?.body ?? {}), ...(fresh ? { configured: false, via: null } : {}) })],
    // The setup guide, its "What do you have?" and the Home Assistant choice.
    ['GET', /^\/api\/setup\/progress$/, () => json(progress())],
    ['PUT', /^\/api\/setup\/progress$/, (u, b) => saveProgress(b)],
    ['DELETE', /^\/api\/setup\/progress$/, () => { write('setup-progress', null); return json(progress()); }],
    ['GET', /^\/api\/setup\/have$/, () => json(have())],
    ['PUT', /^\/api\/setup\/have$/, (u, b) => saveHave(b.chosen ?? [])],
    ['GET', /^\/api\/standalone$/, () => json(standalone())],
    ['PUT', /^\/api\/standalone\/mode$/, (u, b) => {
      write('standalone-mode', b.mode === 'standalone' ? 'standalone' : 'full');
      tell({ kind: 'standalone', mode: b.mode });
      return json(standalone());
    }],
    // Starter boards (api/starter.py). In the setup walk-through (`newRooms`) every room is
    // still without a board, so the preview offers Use this board.
    ['GET', /^\/api\/starter\/(house|rooms\/[\w-]+)$/, (u, b, m) => {
      const hit = http[requestKey(u)] ?? http[`/api/starter/${m[1]}?choice=starter`];
      if (!hit) return json({ detail: 'Not in the demo house' }, 404);
      const preview = copy(hit.body);
      const made = read('starters', {})[m[1]];
      if (made) Object.assign(preview, { state: 'starter', accepted: true, choice: made, can_make: true });
      else if (newRooms) Object.assign(preview, { state: 'none', can_make: true, current_board: null, accepted: false });
      return json(preview);
    }],
    ['POST', /^\/api\/starter\/(house|rooms\/[\w-]+)$/, (u, b, m) => {
      const choice = b.choice === 'blank' ? 'blank' : 'starter';
      const preview = http[`/api/starter/${m[1]}?choice=${choice}`]?.body ?? {};
      const room = m[1].startsWith('rooms/') ? m[1].slice(6) : null;
      write('starters', { ...read('starters', {}), [m[1]]: choice });
      if (room) {
        // The starter board is the room's board as the server made it; a blank one has no tiles.
        const id = preview.board_id ?? roomBoardId(room);
        const built = { ...boardsBuilt() };
        const current = http[`/api/dashboards/${id}`]?.body;
        if (choice === 'blank' && current) built[id] = composeWindow(current, { candidates: [], scenes: [] }, { tiles: [], scenes: [] });
        else delete built[id];
        write('boards', built);
        tell({ kind: 'board', id, room });
      }
      return json({ ...preview, ok: true, state: 'starter', choice, version: 1, assigned: [] });
    }],
    // Pairing a screen by its code.
    ['POST', /^\/api\/pair\/start$/, (u, b) => pairStart(b)],
    ['POST', /^\/api\/pair\/wait$/, (u, b) => pairWait(b)],
    ['POST', /^\/api\/pair\/cancel$/, () => { write('pairing', null); return json({ ok: true }); }],
    // The QR code on Add a screen (#108): a made-up invite; no app can reach the demo.
    ['POST', /^\/api\/pair\/invite$/, () => json({ invite_id: 'demo', token: 'demo-invite-not-for-real-use', expires_in: 600 })],
    ['GET', /^\/api\/pair\/waiting$/, () => {
      const entry = pending();
      return json({ waiting: entry && entry.status === 'waiting' ? [waitingEntry(entry)] : [] });
    }],
    ['POST', /^\/api\/pair\/lookup$/, (u, b) => pairLookup(b)],
    ['POST', /^\/api\/pair\/claim$/, (u, b) => pairClaim(b)],
    // A screen's larger text (admin Screens → a screen → Text size).
    ['PATCH', /^\/api\/panels\/([\w-]+)$/, (u, b, m) => {
      const panel = http[`/api/panels/${m[1]}`]?.body;
      if (!panel) return json({ detail: 'Not found' }, 404);
      if (TEXT_SIZES.includes(b.text_size)) panel.text_size = b.text_size;
      return json(copy(panel));
    }],
    // A wall's microphone, speaker and camera (admin Screens → a screen →
    // Device, #232): a made-up USB set, so the section has something to show.
    // Nothing is tested in a browser: the tests answer as any other change does.
    ['GET', /^\/api\/panels\/([\w-]+)\/av$/, (u, b, m) => {
      const panel = http[`/api/panels/${m[1]}`]?.body;
      if (!panel) return json({ detail: 'Not found' }, 404);
      return json(demoAv(panel));
    }],
    // Look inside a screen (admin Screens → a screen → Device, #235): nothing
    // to ask in a browser, so the section shows its resting state.
    ['GET', /^\/api\/panels\/([\w-]+)\/support$/, (u, b, m) => {
      if (!http[`/api/panels/${m[1]}`]?.body) return json({ detail: 'Not found' }, 404);
      return json(demoSupport());
    }],
    ['POST', /^\/api\/panels\/keyboard$/, () => json({ ok: true })],
    // YouTube on wall screens (#265): the Watch page shows its part, with a
    // made-up recent row. The demo never loads YouTube: a press says so.
    ['GET', /^\/api\/media\/youtube$/, () => json(copy(DEMO_YOUTUBE))],
    ['POST', /^\/api\/media\/youtube\/play$/, () => json({ detail: { error: NO_YOUTUBE, code: 'demo' } }, 409)],
  ];

  async function request(method, url, bodyText) {
    try {
      return await answer(method, url, bodyText);
    } catch (error) {
      misses.push(`${method} ${url.pathname}: ${error}`);
      return json({ detail: 'The demo could not answer that.' }, 500);
    }
  }

  let chart = null;
  function choresToday() {
    chart ??= copy(http['/api/chores/today']?.body ?? { people: [] });
    return chart;
  }
  function choresSettle(person, points) {
    person.points = Math.max(0, (person.points ?? 0) + points);
    if (person.goal) {
      person.goal.have = person.points;
      person.goal.to_go = Math.max(0, person.goal.cost - person.points);
      person.goal.reached = person.goal.to_go === 0;
    }
    person.due = (person.chores ?? []).filter((c) => c.state !== 'done').length;
    const all = person.due === 0 && (person.routines ?? []).every((r) => r.done);
    for (const unlock of person.unlocks ?? []) unlock.state = all ? 'unlocked' : 'locked';
  }
  function choreDone(id, done) {
    const today = choresToday();
    for (const person of today.people ?? []) {
      const chore = (person.chores ?? []).find((c) => c.id === id);
      if (!chore) continue;
      if ((chore.state === 'done') !== done) {
        chore.was = done ? chore.state : chore.was;
        chore.state = done ? 'done' : (chore.was ?? 'open');
        choresSettle(person, done ? chore.points ?? 0 : -(chore.points ?? 0));
      }
      return json(today);
    }
    return json({ detail: 'Not in the demo house' }, 404);
  }
  function choreStep(id, index, done) {
    const today = choresToday();
    for (const person of today.people ?? []) {
      const routine = (person.routines ?? []).find((r) => r.id === id);
      const step = routine?.steps?.[index];
      if (!step) continue;
      const was = routine.done;
      step.done = done;
      routine.done = routine.steps.every((each) => each.done);
      choresSettle(person, routine.done === was ? 0 : (routine.done ? 1 : -1) * (routine.points ?? 0));
      return json(today);
    }
    return json({ detail: 'Not in the demo house' }, 404);
  }

  async function answer(method, url, bodyText) {
    const path = local(url.pathname) || '/';
    const here = new URL(url);
    here.pathname = path;
    let body = {};
    try {
      body = (bodyText ? JSON.parse(bodyText) : {}) ?? {};
    } catch {
      body = {};
    }
    for (const [verb, pattern, handler] of ROUTES) {
      const match = method === verb && path.match(pattern);
      if (match) return handler(here, body, match);
    }
    if (method === 'GET' || method === 'HEAD') {
      const hit = http[requestKey(here)] ?? http[path];
      if (hit) return { status: hit.status, body: copy(hit.body) };
      // The same path with other parameters: the closest answer the server gave.
      const near = Object.keys(http).find((key) => key.split('?')[0] === path);
      if (near) return { status: http[near].status, body: copy(http[near].body) };
      misses.push(`${method} ${requestKey(here)}`);
      return json({ detail: 'Not in the demo house' }, 404);
    }
    misses.push(`${method} ${path}`);
    return json({ detail: READ_ONLY, demo: 'read-only' }, 403);
  }

  // Another frame of this tab changed what is shared: a reset forgets the house too.
  hear((message) => {
    if (message.kind === 'reset') house.reset();
  });

  return {
    request,
    socket,
    fire,
    /** A screen's board socket is open here (the landing page waits for it before an event). */
    panelOpen: () => [...open].some((session) => session.kind === 'panel'),
    house,
    music,
    misses,
    pushAll,
    device,
    /** Back to the house as it was captured (the landing page's "Reset"). */
    reset() {
      house.reset();
    },
  };
}
