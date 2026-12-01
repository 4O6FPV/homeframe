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
import { eventsBetween, forecast, shifter, sunUp } from './time.js';

export const READ_ONLY = 'This demo runs in your browser, so changes like this one are switched off. '
  + 'Run the demo on your own computer to try them (docs/DEMO.md).';

/** Each device the demo shows, as the server would describe it (models/profile.py). */
export const DEVICES = {
  wall: { label: 'Wall', profile: 'pi-15in-1080p', tier: 'high', board: 'livingroom-window', size: [1920, 1080] },
  tablet: { label: 'Tablet', profile: 'ipad', tier: 'standard', board: 'kitchen-window', size: [1280, 800],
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
/** Homeframe's own calendar ids (backend standalone/), each the demo calendar it shows, and its colour. */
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
const copy = (value) => (value === undefined ? undefined : JSON.parse(JSON.stringify(value)));

/** `/api/x?b=2&a=1` as capture.py keys it: the query sorted, volatile keys out. */
export function requestKey(url) {
  const pairs = [...url.searchParams.entries()].filter(([k]) => !['_', 'nonce', 't'].includes(k));
  pairs.sort((a, b) => (a[0] === b[0] ? (a[1] < b[1] ? -1 : 1) : a[0] < b[0] ? -1 : 1));
  const query = new URLSearchParams(pairs).toString();
  return url.pathname + (query ? `?${query}` : '');
}

export function createServer({ capture, base = '', device = 'wall', clock = () => new Date() }) {
  const shift = shifter(capture.captured_at, clock().getTime());
  const http = {};
  for (const [key, entry] of Object.entries(capture.http)) http[key] = { status: entry.status, body: shift(entry.body) };
  const sockets = {};
  for (const [key, frames] of Object.entries(capture.sockets)) sockets[key] = shift(frames);
  const misses = [];

  // Every board's states, in one house.
  const initial = {};
  for (const frames of Object.values(sockets)) {
    for (const frame of frames) if (frame.type === 'states') Object.assign(initial, frame.states);
  }
  const house = createHouse({ states: initial, sunUp: () => sunUp(clock()) });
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
    out.dashboard = enrich(captured.dashboard);
    out.profile = { ...profile, resolved_tier: spec.tier, ppi: null, touch_min_px: profile.touch_min_px ?? 44 };
    out.capabilities = { ...captured.capabilities, tier: spec.tier, blur: spec.tier === 'high' };
    const theme = themeFor(captured.dashboard);
    if (theme) out.appearance = { ...out.appearance, theme };
    out.build = 'demo';
    out.ha_connected = true;
    if (solo) {
      out.dashboard = standaloneBoard(out.dashboard);
      out.mode = 'standalone';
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
          if (Object.keys(mine).length) peer.receive({ type: 'state_changed', states: mine });
        },
        send() {},
        close: () => open.delete(session),
      };
      open.add(session);
      setTimeout(() => peer.receive({ type: 'states', states: Object.fromEntries(ids.map((id) => [id, house.states[id]]).filter(([, s]) => s)) }), 20);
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
    const statesNow = () => ({
      ...Object.fromEntries([...mine].filter((id) => house.states[id]).map((id) => [id, house.states[id]])),
      ...own,
    });
    const session = {
      kind: 'panel',
      push: (m) => peer.receive(m),
      changed(states) {
        const ours = Object.fromEntries(Object.entries(states).filter(([id]) => mine.has(id)));
        if (Object.keys(ours).length) peer.receive({ type: 'state_changed', states: ours });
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
          house.call(message.domain, message.service, message.target ?? {}, message.service_data ?? {});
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
      { type: 'notes', notes: http['/api/notes/here']?.body?.notes ?? [] },
      { type: 'music_mode', state: music.state },
    ];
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
    ['Morning Tide', 'The Lanterns', 'Harbour Lights'], ['Paper Planes at Dusk', 'Juniper Avenue', 'Low Sun'],
    ['Slow Orbit', 'Field Notes', 'Small Hours'], ['Wildflower Static', 'The Lanterns', 'Harbour Lights'],
    ['Northbound', 'Cedar & Pine', 'Overland'], ['Glass Garden', 'Juniper Avenue', 'Low Sun'],
    ['Morning Light', 'The Demo Band', 'Quiet Hours'], ['Kitchen Radio', 'Cedar & Pine', 'Overland'],
  ];
  const cover = (album) => `https://covers.example/${encodeURIComponent(album)}.jpg`;
  const library = () => ({ shelves: {
    recent: TRACKS.map(([name, artist, album], i) => ({ uri: `library://track/r${i}`, name, kind: 'track', artist, album, image: cover(album) })),
    playlists: ['Sunday Kitchen', 'Focus', 'Dinner Party', 'Rainy Day'].map((name, i) => ({ uri: `library://playlist/${i}`, name, kind: 'playlist', image: cover(name) })),
    albums: ['Harbour Lights', 'Low Sun', 'Overland', 'Quiet Hours', 'Small Hours'].map((name, i) => ({ uri: `library://album/${i}`, name, kind: 'album', artist: TRACKS[i][1], image: cover(name) })),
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

  const ROUTES = [
    ['GET', /^\/api\/provision\/found$/, () => json(copy(FOUND))],
    ['GET', /^\/api\/ha\/calendar$/, (u) => {
      const asked = (u.searchParams.get('entity_ids') ?? '').split(',').filter(Boolean);
      // Homeframe's own calendars show the demo calendar each stands for, in its colour.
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
      type: u.searchParams.get('forecast_type') ?? 'daily', forecast: forecast(u.searchParams.get('forecast_type'), clock()) })],
    ['GET', /^\/api\/ha\/todo$/, () => json({ items: house.todoItems() })],
    ['GET', /^\/api\/ha\/state$/, (u) => {
      const st = house.states[u.searchParams.get('entity_id')];
      return st ? json(st) : json({ detail: 'Not found' }, 404);
    }],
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
    ['POST', /^\/api\/music\/mode\/(\w+)$/, async (u, b, m) => {
      const run = MUSIC_MODE[m[1]];
      return run ? json(await run(b)) : json({ detail: 'Not found' }, 404);
    }],
    ['POST', /^\/api\/music\/play$/, (u, b) => {
      // A speaker plays it (no sound in the demo): its tile and the dock follow.
      const ids = b.player_ids ?? [b.player_id];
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
    ['POST', /^\/api\/alerts\/house\/[^/]+\/(dismiss|action)$/, () => json({ ok: true })],
    ['POST', /^\/api\/panels\/keyboard$/, () => json({ ok: true })],
  ];

  async function request(method, url, bodyText) {
    try {
      return await answer(method, url, bodyText);
    } catch (error) {
      misses.push(`${method} ${url.pathname}: ${error}`);
      return json({ detail: 'The demo could not answer that.' }, 500);
    }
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

  return {
    request,
    socket,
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
