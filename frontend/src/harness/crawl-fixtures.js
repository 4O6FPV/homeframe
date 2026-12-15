/**
 * The fixture house the UI crawl gate runs every board on (tools/uiqa/crawl).
 *
 * A made-up home — no real names, entities or pictures — shaped like the boards
 * the product serves: a kitchen wall, a bedroom wall, a low-tier desk, a bedside
 * tablet, a living-room tablet and a phone at home and away. Every list is long
 * enough to scroll and every name long enough to wrap, so fit is tested, and the
 * pictures are drawn here (no network): the gate must not depend on a house.
 */

import FRAME_FIT from './frame-fit.json';

const CAMERAS = [
  { camera: 'front', label: 'Front door' },
  { camera: 'yard', label: 'Back yard' },
  { camera: 'garden', label: 'Garden' },
  { camera: 'hall', label: 'Hallway' },
];

const ROOMS = [
  {
    label: 'Living room', lights: ['light.living_main', 'light.living_lamp'], covers: ['cover.living_left', 'cover.living_right', 'cover.living_big'],
    media: [{ entity: 'media_player.living_tv', label: 'TV', tv_room: 'living_room' }, { entity: 'media_player.living', label: 'Speaker' }],
    scenes: [{ entity: 'scene.living_relax', label: 'Relax' }, { entity: 'scene.living_bright', label: 'Bright' }],
    sensors: ['sensor.living_temperature'],
  },
  {
    label: 'Kitchen', lights: ['light.kitchen_main', 'light.kitchen_counter', 'light.kitchen_cabinets_with_a_long_name'],
    media: [{ entity: 'media_player.kitchen', label: 'Speaker' }],
    scenes: [{ entity: 'scene.kitchen_cook', label: 'Cooking' }, { entity: 'scene.kitchen_dim', label: 'Dimmed' }],
  },
  {
    label: 'Bedroom', lights: ['light.bed_left', 'light.bed_right', 'light.bed_fan_light'], fans: ['fan.bedroom'],
    media: [{ entity: 'media_player.bedroom', label: 'Speaker' }],
    scenes: [{ entity: 'scene.bed_read', label: 'Read' }, { entity: 'scene.bed_night', label: 'Nightlight' }],
  },
  {
    label: 'Office', lights: ['light.office_desk', 'light.office_ceiling'],
    media: [{ entity: 'media_player.office', label: 'Speaker' }],
  },
];

const SPEAKERS = { entities: ['media_player.kitchen', 'media_player.living', 'media_player.bedroom', 'media_player.office'] };

const COMMON = {
  calendars: ['calendar.family'],
  cameras: CAMERAS,
  climate: { entities: ['climate.main', 'climate.window_ac'] },
  locks: { entities: ['lock.front_door', 'binary_sensor.back_gate'] },
  people: { entities: ['person.alex', 'person.sam'] },
  rooms: ROOMS,
  speakers: SPEAKERS,
  weather: { entity: 'weather.home' },
  todo: { entity: 'todo.shopping' },
  // Night by the house's sleep state only (the night variant sets it), never by
  // the clock: from = until is no hours at all. By the clock (23:00-06:00 UTC
  // when unsaid) the "day" crawl ran at night for a third of every day.
  night: { entity: 'input_select.sleep_state', states: ['asleep'], from: '00:00', until: '00:00' },
};

const WALL_TILES = [
  { kind: 'light', label: 'Kitchen lights', entity: 'light.kitchen_main', entities: ['light.kitchen_main', 'light.kitchen_counter'] },
  { kind: 'cover', label: 'Blinds', entity: 'cover.living_left', entities: ['cover.living_left', 'cover.living_right'] },
  { kind: 'camera', label: 'Front door', camera: 'front' },
  { kind: 'timer', label: 'Timer', entity: 'timer.kitchen' },
  { kind: 'media', label: 'Kitchen speaker', entity: 'media_player.kitchen' },
];

/** Boards by name: the config, the device it is served to, its tier. */
export const BOARDS = {
  kitchen: { config: { ...COMMON, glance: 'full', tiles: WALL_TILES }, tier: 'high' },
  bedroom: {
    config: {
      ...COMMON, glance: 'full', menu_hide: ['recipes', 'meals'],
      tiles: [
        { kind: 'light', label: 'Bedroom lights', entity: 'light.bed_left', entities: ['light.bed_left', 'light.bed_right'] },
        { kind: 'climate', label: 'Heat', entity: 'climate.main', entities: ['climate.main', 'sensor.living_temperature'] },
        { kind: 'fan', label: 'Ceiling fan', entity: 'fan.bedroom' },
        { kind: 'media', label: 'Bedroom speaker', entity: 'media_player.bedroom' },
      ],
    },
    tier: 'high',
  },
  desk: { config: { ...COMMON, job: 'office', menu_hide: ['recipes', 'meals', 'shopping', 'chores'], tiles: WALL_TILES.slice(0, 4) }, tier: 'low' },
  bedside: {
    config: { ...COMMON, face: 'bedside', job: 'bedside', glance: 'full', rest: 'photo', menu_hide: ['recipes', 'meals', 'shopping', 'chores'], tiles: WALL_TILES.slice(0, 4) },
    tier: 'standard',
  },
  livingtab: { config: { ...COMMON, glance: 'full', tiles: WALL_TILES }, tier: 'standard' },
  phone: { config: { ...COMMON, phone: { context: 'home', cameras: ['front', 'yard'] } }, tier: 'standard', held: 'phone' },
  'phone-away': { config: { ...COMMON, menu_hide: ['recipes', 'meals', 'chores'], phone: { context: 'away', cameras: ['front'] } }, tier: 'standard', held: 'phone' },
  // A Frame (pages/frame.js): display only, photos with every corner extra on,
  // on a portrait monitor (a landscape still gets the blurred fill).
  frame: {
    widget: 'frame',
    config: {
      interval_seconds: 30, transition: 'crossfade', fit: 'auto', corner: 'bottom_left',
      extras: { time: true, date: true, weather: true, next_event: true, caption: true, caption_place: true },
      calendars: ['calendar.family'], page_dims: true, brightness: 100,
    },
    tier: 'standard',
  },
  // A portrait Frame on "Only photos that fit" (#83): the photos the server
  // keeps for it (frame-fit.json, checked against pictures/shape.py), each
  // with its shape; the crawl checks none is shown over the blurred fill.
  'frame-fit': {
    widget: 'frame',
    config: {
      interval_seconds: 30, transition: 'crossfade', fit: 'auto', fit_to_screen: 'only', pair_portraits: true,
      corner: 'bottom_left', extras: { time: true }, page_dims: true, brightness: 100,
    },
    tier: 'standard',
    photos: async () => ({
      interval_seconds: 30,
      photos: FRAME_FIT.photos.filter((p) => FRAME_FIT.only.includes(p.ref)).map((p) => ({
        id: p.ref.replace('/', '_'), url: `/__still/${p.still}.svg`, aspect: Math.round((p.w / p.h) * 1000) / 1000,
      })),
    }),
  },
  // A house without Home Assistant (docs/STANDALONE.md): Homeframe's own
  // calendars, weather and list (backend standalone/), and nothing to control.
  // A family calendar (#57): each grown-up's calendar is theirs, the family's
  // own is everyone's (STANDALONE_PEOPLE), and the school's is a feed in its
  // own name and color (#129: `own_lane`). The family's calendar may be
  // changed here, so the event editor and its repeats are crawled too.
  standalone: {
    people: () => STANDALONE_PEOPLE,
    config: {
      calendars: ['calendar.homeframe_family', 'calendar.homeframe_school', 'calendar.homeframe_alex', 'calendar.homeframe_sam'],
      weather: { entity: 'weather.homeframe' },
      todo: 'todo.homeframe_shopping',
      glance: 'full',
      rest: 'photo',
      // Meals stay: the calendar shows each day's dinner beside it (#129), and
      // the Meals page with dinners planned is crawled too (#153).
      menu_hide: ['recipes'],
      tiles: [],
    },
    tier: 'standard',
    standalone: true,
  },
};

/* A room's board on a phone (#89): the tablet app on a phone, the board it was
 * made for on a 412 x 915 glass, upright or on its side (pages/window-pocket.js).
 * The tablet app's own device class (`held: 'tablet'`), the wall face, not the
 * phone's page. The kitchen's board, the bedside clock and the family calendar
 * of a house without Home Assistant: the boards a phone can show. */
BOARDS.pocket = { ...BOARDS.kitchen, tier: 'standard', held: 'tablet' };
BOARDS['pocket-land'] = BOARDS.pocket;
BOARDS['pocket-bedside'] = { ...BOARDS.bedside, held: 'tablet' };
BOARDS['pocket-family'] = { ...BOARDS.standalone, held: 'tablet' };

/* The household as /api/people answers it in a house without Home Assistant:
 * people kept by Homeframe alone (no entity id), each with a color and the
 * calendars that are theirs (People in the admin). */
export const STANDALONE_PEOPLE = [
  { id: 'local_alex', entity_id: '', name: 'Alex', colour: '#4f8ef7', calendars: ['calendar.homeframe_alex'], local: true },
  // A nurse's rotation (#129): two days, two nights, four off, from three days ago.
  { id: 'local_sam', entity_id: '', name: 'Sam', colour: '#d9822b', calendars: ['calendar.homeframe_sam'], local: true,
    rotation: { start: new Date(Date.now() - 3 * 86400_000).toISOString().slice(0, 10), steps: [{ label: 'Days', days: 2 }, { label: 'Nights', days: 2 }, { label: 'Off', days: 4 }] } },
  { id: 'local_mia', entity_id: '', name: 'Mia', colour: '#2f9e6a', calendars: [], kid: true, local: true },
];

const on = (attributes = {}) => ({ state: 'on', attributes });
const off = (attributes = {}) => ({ state: 'off', attributes });

const PANEL_PEOPLE = [['person.jo', 'Jo', 'home'], ['person.kit', 'Kit', 'home'], ['person.lee', 'Lee', 'not_home'],
  ['person.max', 'Max', 'home'], ['person.noa', 'Noa', 'not_home']];

/* A 5-inch 800 x 480 touch panel on a Pi (#206): the kitchen's tiles under a
 * day with more lines than that glass has room for (the weather, what plays,
 * and three of the board's own), on the tier such a Pi is served. The tiles
 * stay on the glass and under a finger (tools/uiqa/crawl/sequences.py
 * `tiles-reach`). */
BOARDS.panel5 = {
  config: {
    ...COMMON, tiles: WALL_TILES,
    // Seven people (#208): the top row holds as many faces as the glass has room for, and a +N.
    people: { entities: ['person.alex', 'person.sam', ...PANEL_PEOPLE.map(([id]) => id)] },
    lines: [
      { entity: 'sensor.living_temperature', label: 'Living room' },
      { entity: 'lock.front_door', label: 'Front door', icon: 'lock' },
      { entity: 'climate.main', label: 'Heating' },
    ],
  },
  tier: 'standard',
};

// The same panel upright, for the theme layouts' tile values at 480 px wide, and with the
// bedside face on it (#208): judged for their tiles by the same sequence.
// Four tiles upright: two rows of two on a 480 px glass, the second whole above the glass's
// foot in every look (#216; it ended below it under the default look, Clear and Linen).
BOARDS['panel5-tall'] = { ...BOARDS.panel5, config: { ...BOARDS.panel5.config, tiles: WALL_TILES.slice(0, 4) } };
// A kitchen's wall on that glass (`glance: full`, so six faces and a +N where there is room): the
// top row's own width judged at 800 px (#208).
BOARDS['panel5-crowd'] = { ...BOARDS.panel5, config: { ...BOARDS.panel5.config, glance: 'full' } };
/* The same panel with a house's six cameras behind a "Cameras" tile (#245): the
 * camera sheet's picture is as large as that glass allows and its six chips are
 * one row (tools/uiqa/crawl/sequences.py `camera-fit`). Upright too (480 x 800). */
BOARDS['panel5-cams'] = {
  ...BOARDS.panel5,
  config: {
    ...BOARDS.panel5.config,
    cameras: [...CAMERAS, { camera: 'side', label: 'Side gate' }, { camera: 'garage', label: 'Garage' }],
    tiles: WALL_TILES.map((t) => (t.kind === 'camera' ? { ...t, label: 'Cameras' } : t)),
  },
};
BOARDS['panel5-cams-tall'] = BOARDS['panel5-cams'];
// The same six cameras on the bigger glasses (#250): a desk's 1280 x 720, a kitchen's 1920 x 1080 and a tablet upright (768 x 1024),
// where the sheet is a card whose picture's box keeps the picture's shape.
BOARDS['desk-cams'] = BOARDS['panel5-cams'];
BOARDS['kitchen-cams'] = BOARDS['panel5-cams'];
BOARDS['tablet-cams-tall'] = BOARDS['panel5-cams'];
BOARDS['panel5-bedside'] = {
  config: { ...BOARDS.panel5.config, face: 'bedside', job: 'bedside', rest: 'photo', menu_hide: ['recipes', 'meals', 'shopping', 'chores'] },
  tier: 'standard',
};

/** The house's states: something on, something off, something unavailable. */
export function houseStates() {
  const states = {
    'light.living_main': on({ friendly_name: 'Living room main', brightness: 160, supported_color_modes: ['brightness'] }),
    'light.living_lamp': off({ friendly_name: 'Living room lamp', supported_color_modes: ['brightness'] }),
    'light.kitchen_main': on({ friendly_name: 'Kitchen main', brightness: 200, supported_color_modes: ['brightness'] }),
    'light.kitchen_counter': off({ friendly_name: 'Kitchen counter', supported_color_modes: ['brightness'] }),
    'light.kitchen_cabinets_with_a_long_name': off({ friendly_name: 'Kitchen cabinets above the window on the left', supported_color_modes: ['brightness'] }),
    'light.bed_left': off({ friendly_name: 'Bedside left', supported_color_modes: ['brightness'] }),
    'light.bed_right': on({ friendly_name: 'Bedside right', brightness: 40, supported_color_modes: ['brightness'] }),
    'light.bed_fan_light': { state: 'unavailable', attributes: { friendly_name: 'Fan light' } },
    'light.office_desk': off({ friendly_name: 'Desk', supported_color_modes: ['brightness'] }),
    'light.office_ceiling': off({ friendly_name: 'Ceiling', supported_color_modes: ['onoff'] }),
    'cover.living_left': { state: 'open', attributes: { friendly_name: 'Left window', current_position: 100 } },
    'cover.living_right': { state: 'closed', attributes: { friendly_name: 'Right window', current_position: 0 } },
    'cover.living_big': { state: 'open', attributes: { friendly_name: 'Big window', current_position: 40 } },
    'fan.bedroom': off({ friendly_name: 'Ceiling fan', percentage: 0, percentage_step: 16.666 }),
    'media_player.living_tv': { state: 'off', attributes: { friendly_name: 'Living room TV' } },
    'media_player.living': { state: 'idle', attributes: { friendly_name: 'Living room', volume_level: 0.3 } },
    'media_player.kitchen': { state: 'idle', attributes: { friendly_name: 'Kitchen', volume_level: 0.2 } },
    'media_player.bedroom': { state: 'idle', attributes: { friendly_name: 'Bedroom', volume_level: 0.2 } },
    'media_player.office': { state: 'idle', attributes: { friendly_name: 'Office', volume_level: 0.2 } },
    'climate.main': { state: 'heat', attributes: { friendly_name: 'Main floor', temperature: 68, current_temperature: 69, hvac_modes: ['off', 'heat', 'cool'] } },
    'climate.window_ac': { state: 'off', attributes: { friendly_name: 'Window AC', current_temperature: 64, hvac_modes: ['off', 'cool'] } },
    'sensor.living_temperature': { state: '69', attributes: { friendly_name: 'Living temperature', unit_of_measurement: '°F' } },
    'lock.front_door': { state: 'locked', attributes: { friendly_name: 'Front door' } },
    'binary_sensor.back_gate': off({ friendly_name: 'Back gate', device_class: 'door' }),
    'person.alex': { state: 'home', attributes: { friendly_name: 'Alex' } },
    'person.sam': { state: 'not_home', attributes: { friendly_name: 'Sam' } },
    ...Object.fromEntries(PANEL_PEOPLE.map(([id, name, state]) => [id, { state, attributes: { friendly_name: name } }])),
    'timer.kitchen': { state: 'idle', attributes: { friendly_name: 'Kitchen timer', duration: '0:05:00' } },
    'weather.home': { state: 'partlycloudy', attributes: { friendly_name: 'Home', temperature: 54 } },
    'calendar.family': off({ friendly_name: 'Family' }),
    'todo.shopping': { state: '3', attributes: { friendly_name: 'Shopping list' } },
    'input_select.sleep_state': { state: 'awake', attributes: { options: ['awake', 'asleep'] } },
    // Homeframe's own (backend standalone/hub.py), as a house without Home Assistant has them.
    'weather.homeframe': { state: 'rainy', attributes: { friendly_name: 'Springfield', temperature: 11.5, temperature_unit: '°C', wind_speed: 14, wind_speed_unit: 'km/h', source: 'open_meteo' } },
    'calendar.homeframe_family': off({ friendly_name: 'Family', colour: '#4f8ef7', source: 'ics' }),
    // A school's feed (#129): nobody's, its own lane; read an hour ago, and not just now.
    'calendar.homeframe_school': off({ friendly_name: 'Lincoln Elementary', colour: '#e8796b', source: 'ics', own_lane: true,
      error: 'The calendar server did not answer.', read_at: new Date(Date.now() - 3600_000).toISOString() }),
    'calendar.homeframe_alex': off({ friendly_name: 'Alex', colour: '#4f8ef7', source: 'caldav' }),
    'calendar.homeframe_sam': off({ friendly_name: 'Sam', colour: '#d9822b', source: 'ics' }),
    'todo.homeframe_shopping': { state: '2', attributes: { friendly_name: 'Shopping', supported_features: 7 } },
  };
  for (const [id, st] of Object.entries(states)) st.entity_id = id;
  return states;
}

/** A drawn picture over a slow link (tools/uiqa/crawl/gate.py serve): late, so
 *  one put on the glass before it loaded pops in where the crawl sees it. */
export const slowPicture = (name, ms = 300) => `/__slow/${ms}/__still/${name}.svg`;

const RECIPES = Array.from({ length: 14 }, (_, i) => ({
  slug: `r${i}`, name: ['Roast vegetables', 'Lentil soup with a very long name that wraps', 'Tomato pasta', 'Fish tacos'][i % 4], servings: 4,
  // Every other one has its photograph (Mealie's own, in the house).
  ...(i % 2 ? {} : { image: slowPicture(['front', 'yard', 'garden', 'hall'][i % 4]) }),
}));

/** The server's answers, by API method; anything else answers empty. */
export function apiFor(extra = {}) {
  const answers = {
    musicStatus: async () => ({ available: true }),
    // Named as Home Assistant names them, so the face pairs each with its entity.
    musicPlayers: async () => ({ players: [['kitchen', 'Kitchen'], ['living', 'Living room'], ['bedroom', 'Bedroom'], ['office', 'Office']]
      .map(([id, name]) => ({ id: `ma-${id}`, name, available: true, playing: false })) }),
    musicLibrary: async () => ({ shelves: {
      recent: Array.from({ length: 8 }, (_, i) => ({ uri: `t://${i}`, name: `Track ${i + 1}`, kind: 'tracks', artist: 'An artist' })),
      playlists: Array.from({ length: 10 }, (_, i) => ({ uri: `p://${i}`, name: `Playlist ${i + 1}`, kind: 'playlists' })),
    } }),
    musicSearch: async () => ({ results: {} }),
    recipeSearch: async () => ({ items: RECIPES }),
    recipe: async (slug) => ({ ...RECIPES.find((r) => r.slug === slug), ingredients: ['2 onions', '1 tin tomatoes', 'salt'],
    // As the server sends them (mealie/client.py): strings drew empty steps.
    steps: [{ title: '', text: 'Chop.' }, { title: 'Cook', text: 'Cook for 20 minutes.' }, { title: '', text: 'Serve.' }] }),
    mealWeek: async () => ({ start: '2026-01-12', end: '2026-01-18', days: [] }),
    getTodoItems: async () => [{ summary: 'Milk', status: 'needs_action', uid: '1' }, { summary: 'Eggs', status: 'needs_action', uid: '2' }],
    // Share list and Sort by aisle on the list's sheet (#136).
    groceryShare: async () => ({ name: 'Shopping list', groups: [{ aisle: 'dairy', items: ['Milk', 'Eggs'] }] }),
    grocerySort: async () => ({ count: 2, moved: 1, name: 'Shopping list' }),
    getCalendarEvents: async () => [],
    // The api's own shape (runtime/api.js getForecast): the list, not the reply.
    getForecast: async () => [],
    mediaStatus: async () => ({ available: false }),
    // A Frame's photos (pages/frame.js): the gate's drawn stills, with tone.
    getPhotoManifest: async () => ({
      interval_seconds: 30,
      photos: ['garden', 'front', 'hall'].map((name) => ({
        id: `u_${name}`, url: `/__still/${name}.svg`, tone: { bl: [0.05, 0.1, '#10181e', '#e8eef2'] },
      })),
    }),
    getPhotoInfo: async () => ({ taken: '2024-07-04', place: 'A long place name, Somewhere' }),
    // Music mode's endpoints, when the harness runs a stand-in session (?mm=).
    ...extra,
  };
  return new Proxy(answers, {
    get(target, name) {
      if (name in target) return target[name];
      if (name === 'then') return undefined;
      return async () => ({});
    },
  });
}

/** Frigate's half: a snapshot URL per camera. The gate serves a drawn still
 *  for each at /__still/<camera>.svg (tools/uiqa/crawl/gate.py). */
export function frigateFor() {
  return {
    cameras: CAMERAS.map((c) => c.camera),
    snapshotUrl: (camera) => `/__still/${camera}.svg`,
  };
}

export const CAMERA_NAMES = CAMERAS.map((c) => c.camera);

/* --- the edge house (?data=edge): the data a real home throws at a board ----
 * Long and unbroken names, emoji, CJK and right-to-left text, states Home
 * Assistant reports when a device is gone (unknown, unavailable, None), a room
 * of thirty lights, seven people, a scene with no label, pictures that do not
 * load, forty things on the list, a full calendar, a song title in three
 * scripts. Every check the gate makes (FIT, TCH, TXT raw words) holds on it. */
const LONG = 'Kitchen cabinets above the window on the left side by the pantry door';
const UNBROKEN = 'Supercalifragilisticexpialidociouslightstrip';
// Right-to-left names carry the digits and brackets that reorder when a name
// is not isolated from the sentence around it (audit.js bidi): "שירה (אורחת)",
// "غرفة المعيشة 2".
const EDGE_NAMES = ['🐶 Rex', '王小明', 'سارة', 'Zoë-Åsa Ñúñez-Øberg the Third', '👩‍👩‍👧 Family', UNBROKEN, 'שירה (אורחת)'];

export function edgeBoard(board) {
  // A Frame has no rooms or names of its own: its edge is its photos.
  if (board.widget === 'frame') return board;
  const config = { ...board.config };
  // A house without Home Assistant has no rooms, no person entities and no
  // sensors to say a line (#116): its edge is its household's names, its
  // calendars and its list (edgeApi), and the rest of its board as it is.
  if (board.config.rooms) {
    const rooms = board.config.rooms.map((room, i) => (i === 1
      ? { ...room, label: `${room.label} and the long breakfast nook 🍳`, lights: [...room.lights, ...EDGE_LIGHTS],
        scenes: [...(room.scenes ?? []), { entity: 'scene.edge_unlabelled' }, { entity: 'scene.edge_long', label: `Dinner party ${UNBROKEN}` }] }
      : room));
    rooms.push({ label: 'Empty room', lights: [] });
    rooms.push({ label: '書斎 · مكتب', lights: ['light.edge_rtl'] });
    rooms.push({ label: 'غرفة المعيشة 2', lights: ['light.edge_he', 'light.edge_rtl'] });
    config.rooms = rooms;
  }
  if (board.config.people) config.people = { entities: [...(board.config.people.entities ?? []), ...EDGE_PEOPLE] };
  if (board.config.tiles) config.tiles = board.config.tiles.map((t, i) => (i === 0 ? { ...t, label: `${t.label} ${UNBROKEN}` } : t));
  if (!board.standalone) config.lines = [{ entity: 'sensor.edge_none', label: 'Dryer' }, { entity: 'sensor.edge_iso', label: 'Next pickup' }];
  const edged = { ...board, config };
  // The household Homeframe keeps itself (a board's `people`): the same names, nobody's calendar.
  if (board.people) {
    edged.people = () => [...board.people(),
      ...EDGE_NAMES.map((name, i) => ({ id: `local_edge_${i}`, entity_id: '', name, colour: EDGE_COLORS[i % EDGE_COLORS.length], calendars: [], local: true }))];
  }
  return edged;
}

const EDGE_COLORS = ['#4f8ef7', '#e8796b', '#d9822b', '#2f9e6a'];
const EDGE_LIGHTS = Array.from({ length: 30 }, (_, i) => `light.edge_${i}`);
const EDGE_PEOPLE = EDGE_NAMES.map((_, i) => `person.edge_${i}`);

export function edgeStates(states) {
  const out = { ...states };
  const put = (id, st) => { out[id] = { entity_id: id, ...st }; };
  EDGE_LIGHTS.forEach((id, i) => put(id, i % 7 === 3 ? { state: 'unknown', attributes: { friendly_name: `${EDGE_NAMES[i % EDGE_NAMES.length]} lamp ${i}` } }
    : i % 7 === 5 ? { state: 'unavailable', attributes: {} }
      : { state: i % 2 ? 'on' : 'off', attributes: { friendly_name: i === 0 ? LONG : `${EDGE_NAMES[i % EDGE_NAMES.length]} ${i}`, brightness: 120, supported_color_modes: ['brightness'] } }));
  put('light.edge_rtl', { state: 'on', attributes: { friendly_name: 'مصباح القراءة الطويل جداً بجانب النافذة', brightness: 200, supported_color_modes: ['brightness'] } });
  put('light.edge_he', { state: 'on', attributes: { friendly_name: 'מנורת קריאה 3 (ליד החלון)', brightness: 90, supported_color_modes: ['brightness'] } });
  // A song in two right-to-left scripts, playing in the office.
  put('media_player.office', { state: 'playing', attributes: { friendly_name: 'מטבח 2', volume_level: 0.3,
    media_title: 'شمس 2 (نسخة حية)', media_artist: 'להקת הים', media_album_name: 'ألبوم 1999', media_duration: 240, media_position: 30,
    media_position_updated_at: new Date().toISOString() } });
  EDGE_PEOPLE.forEach((id, i) => put(id, { state: ['home', 'not_home', 'Work', 'unknown', 'home', 'not_home', 'home'][i],
    attributes: { friendly_name: EDGE_NAMES[i], ...(i === 1 ? { entity_picture: '/__broken/avatar.jpg' } : {}) } }));
  put('scene.edge_unlabelled', { state: '2026-11-28T10:00:00+00:00', attributes: { friendly_name: 'Movie night' } });
  put('scene.edge_long', { state: 'scening', attributes: { friendly_name: `Dinner party ${UNBROKEN}` } });
  put('sensor.edge_none', { state: 'None', attributes: { friendly_name: 'Dryer status' } });
  put('sensor.edge_iso', { state: '2026-11-29T06:00:00+00:00', attributes: { friendly_name: 'Trash pickup', device_class: 'timestamp' } });
  out['climate.window_ac'] = { entity_id: 'climate.window_ac', state: 'unavailable', attributes: { friendly_name: 'Window AC' } };
  out['lock.front_door'] = { entity_id: 'lock.front_door', state: 'unknown', attributes: { friendly_name: 'Front door' } };
  out['sensor.living_temperature'] = { entity_id: 'sensor.living_temperature', state: '-0.0', attributes: { friendly_name: 'Living temperature', unit_of_measurement: '°F' } };
  out['todo.shopping'] = { entity_id: 'todo.shopping', state: '40', attributes: { friendly_name: 'Shopping list' } };
  return out;
}

export function edgeApi(api, board) {
  // A house without Home Assistant shows only its own calendars, each event in
  // its calendar's color, and reads them where it may edit (standaloneApi).
  const own = board?.standalone ? board.config.calendars ?? [] : [];
  const events = Array.from({ length: 30 }, (_, i) => {
    const start = new Date(Date.now() + (i + 1) * 3 * 3600_000);
    const summary = i === 1 ? 'יום הולדת לשירה (18:00)' : i === 2 ? 'عشاء مع سارة 7' : i % 3 ? `${EDGE_NAMES[i % EDGE_NAMES.length]}: ${LONG}` : UNBROKEN;
    return { summary, start: start.toISOString(),
      end: new Date(start.getTime() + 3600_000).toISOString(),
      ...(own.length ? { entity_id: own[i % own.length], colour: EDGE_COLORS[i % own.length % EDGE_COLORS.length] } : { entity_id: 'calendar.family' }) };
  });
  return new Proxy({
    ...(own.length ? { getCalendarEditable: async () => ({ events, editable: { [own[0]]: ['create', 'delete', 'update'] } }) } : {}),
    getTodoItems: async () => Array.from({ length: 40 }, (_, i) => ({ summary: i % 5 ? `${EDGE_NAMES[i % EDGE_NAMES.length]} ${i}` : `${LONG} ${i}`, status: 'needs_action', uid: `e${i}` })),
    getCalendarEvents: async () => events,
    // Recipes with right-to-left names, a number and brackets beside them.
    recipeSearch: async () => ({ items: [{ slug: 'rtl1', name: 'شوربة عدس 2 (حارة)', servings: 4 }, { slug: 'rtl2', name: 'שקשוקה (מהירה) 15', servings: 2 },
      ...Array.from({ length: 6 }, (_, i) => ({ slug: `e${i}`, name: `${EDGE_NAMES[i % EDGE_NAMES.length]} stew ${i}`, servings: 4 }))] }),
    recipe: async (slug) => ({ slug, name: slug === 'rtl2' ? 'שקשוקה (מהירה) 15' : 'شوربة عدس 2 (حارة)', servings: 4,
      ingredients: ['2 בצלים', '1 علبة طماطم', 'salt'], steps: [{ title: 'לבשל', text: 'לבשל 20 דקות.' }, { title: '', text: 'Serve.' }] }),
    musicLibrary: async () => ({ shelves: {
      recent: Array.from({ length: 8 }, (_, i) => ({ uri: `t://${i}`, name: i % 2 ? `${UNBROKEN} (Remastered 2026) 🎵` : '夜に駆ける — Yoru ni Kakeru', kind: 'tracks', artist: i % 2 ? 'محمد عبده' : EDGE_NAMES[i % EDGE_NAMES.length], image: '/__broken/art.jpg' })),
      playlists: Array.from({ length: 10 }, (_, i) => ({ uri: `p://${i}`, name: `${EDGE_NAMES[i % EDGE_NAMES.length]} mix ${i}`, kind: 'playlists' })),
    } }),
  }, { get: (target, name) => (name in target ? target[name] : api[name]) });
}

/** What a house without Home Assistant's server answers (backend standalone/):
 *  its linked calendars' events with their colors, the Open-Meteo forecast,
 *  the countdowns. Times are relative to now, so the glance always has them. */
export function standaloneApi() {
  const at = (hours) => new Date(Date.now() + hours * 3600_000).toISOString();
  const day = (days) => new Date(Date.now() + days * 86400_000).toISOString().slice(0, 10);
  // The next Friday (today, when it is one): a long weekend from there runs
  // across the week's edge, so the month view draws one bar in two weeks (#81).
  const friday = (5 - new Date().getDay() + 7) % 7;
  const events = [
    // Every week (#129): its repeat mark, and the editor's repeat when opened.
    { summary: 'Swim lessons', start: at(2), end: at(3), location: 'Community pool', entity_id: 'calendar.homeframe_family', colour: '#4f8ef7',
      uid: 'swim', recurrence_id: 'swim-1', rrule: 'FREQ=WEEKLY;BYDAY=MO,WE' },
    // All day (#129): the band at the top of today, the school's color.
    { summary: 'Spirit week: pajama day', start: day(0), end: day(1), entity_id: 'calendar.homeframe_school', colour: '#e8796b' },
    { summary: 'Parents evening', start: at(5), end: at(6), entity_id: 'calendar.homeframe_school', colour: '#e8796b' },
    { summary: 'Grandma visiting', start: day(1), end: day(3), entity_id: 'calendar.homeframe_family', colour: '#4f8ef7', uid: 'grandma' },
    { summary: 'Dentist', start: at(3), end: at(4), entity_id: 'calendar.homeframe_alex', colour: '#4f8ef7' },
    { summary: 'Team offsite in the city', start: at(1), end: at(7), location: 'Downtown', entity_id: 'calendar.homeframe_sam', colour: '#d9822b' },
    // On both grown-ups' calendars: one event, across their columns.
    { summary: 'Dinner with friends', start: at(8), end: at(10), entity_id: 'calendar.homeframe_alex', colour: '#4f8ef7' },
    { summary: 'Dinner with friends', start: at(8), end: at(10), entity_id: 'calendar.homeframe_sam', colour: '#d9822b' },
    // The rest of the month (#81): a long weekend both grown-ups share, the
    // school's week, practice, and what has been.
    { summary: 'Cabin weekend', start: day(friday), end: day(friday + 4), entity_id: 'calendar.homeframe_alex', colour: '#4f8ef7' },
    { summary: 'Cabin weekend', start: day(friday), end: day(friday + 4), entity_id: 'calendar.homeframe_sam', colour: '#d9822b' },
    { summary: 'Book fair', start: day(friday + 5), end: day(friday + 8), entity_id: 'calendar.homeframe_school', colour: '#e8796b' },
    { summary: 'Soccer practice', start: at(24 * (friday + 6) + 4), end: at(24 * (friday + 6) + 5), entity_id: 'calendar.homeframe_school', colour: '#e8796b' },
    { summary: 'Piano recital', start: at(-24 * 4 + 6), end: at(-24 * 4 + 7), entity_id: 'calendar.homeframe_family', colour: '#4f8ef7' },
    { summary: 'Recycling day', start: day(-2), end: day(-1), entity_id: 'calendar.homeframe_family', colour: '#4f8ef7' },
  ];
  return {
    getCalendarEvents: async () => events,
    // The full calendar reads its events this way where it may also edit
    // (window-house.js): the family's calendar may be changed (#129).
    getCalendarEditable: async () => ({ events, editable: { 'calendar.homeframe_family': ['create', 'delete', 'update'] } }),
    createCalendarEvent: async () => ({ ok: true }),
    updateCalendarEvent: async () => ({ ok: true }),
    deleteCalendarEvent: async () => ({ ok: true }),
    // The week's dinners beside the calendar's days (#129), from today.
    mealWeek: async () => ({
      start: day(0),
      end: day(6),
      days: Array.from({ length: 7 }, (_, i) => ({
        date: day(i),
        meals: i === 2 ? [] : [{ slot: 'dinner', title: ['Tacos', 'Lentil soup', '', 'Roast chicken', 'Pizza night', 'Stir fry', 'Pancakes'][i] }],
      })),
    }),
    getForecast: async (_id, kind) => (kind === 'hourly'
      ? Array.from({ length: 12 }, (_, i) => ({ datetime: at(i), condition: i > 3 ? 'rainy' : 'cloudy', temperature: 11 + (i % 4), precipitation_probability: i > 3 ? 70 : 10 }))
      : Array.from({ length: 7 }, (_, i) => ({ datetime: day(i), condition: ['rainy', 'cloudy', 'sunny'][i % 3], temperature: 13 + i, templow: 6 + i, precipitation_probability: [70, 20, 0][i % 3] }))),
    countdowns: async () => [
      { id: 'a', title: "Mia's birthday", emoji: '🎂', days: 4, date: day(4) },
      { id: 'b', title: 'Lisbon', emoji: '✈', days: 19, date: day(19) },
    ],
  };
}

/**
 * `?chores=house` (#145): what /api/chores would answer in a house that knows
 * itself. Robin is at home with a chore the dishwasher made, one of Sam's that
 * is up for grabs (Sam is away) and screen time to unlock; the dog was fed at
 * 7:12 by Sam. Every press is answered with the same chart: the crawl reads
 * the page, it does not keep score.
 */
export function houseChores() {
  const today = new Date();
  const fedAt = new Date(today.getFullYear(), today.getMonth(), today.getDate(), 7, 12).toISOString();
  const plants = { id: 'plants', name: 'Water the plants', points: 4, state: 'open', window: { start: null, end: null } };
  const view = {
    date: today.toISOString().slice(0, 10),
    adult_here: false,
    people: [
      {
        id: 'local_robin', name: 'Robin', kid: true, local: true, photo_url: null, crop: {}, colour: '#e4572e',
        points: 14, due: 2, missed_yesterday: 0, away: false, routines: [],
        chores: [
          // Goes round Robin and Sam (#136): "Swap turn" under the rows, then who, then a grown-up's PIN.
          { id: 'dishwasher', name: 'Empty the dishwasher', points: 2, window: { start: null, end: '18:00' }, state: 'open', once: false, sensor: true, rotation: true,
            turn: { next_name: 'Sam' }, swap_with: [{ id: 'person_sam', name: 'Sam' }] },
          { id: 'feed-biscuit', name: 'Feed Biscuit', points: 1, window: { start: null, end: '08:00' }, state: 'done', once: false, pet: 'Biscuit' },
          { id: 'homework', name: 'Homework', points: 3, window: { start: null, end: '19:00' }, state: 'open', once: false },
        ],
        grabs: [{ ...plants, from: 'person_sam', from_name: 'Sam' }],
        unlocks: [{ id: 'screen-time', name: 'Screen time', state: 'locked', off_at: '20:00' }],
      },
      {
        id: 'person_sam', name: 'Sam', kid: false, local: false, photo_url: null, crop: {}, colour: '#3a7ca5',
        points: 6, due: 1, missed_yesterday: 0, away: true, routines: [], grabs: [], unlocks: [],
        chores: [{ ...plants, once: false, offered: true }],
      },
    ],
    rewards: [{ id: 'film', name: 'Pick the film', cost: 10, people: ['local_robin'], active: true }],
    pets: [{ id: 'biscuit', name: 'Biscuit', species: 'dog', fed: [{ at: fedAt, by: 'person_sam', by_name: 'Sam' }] }],
  };
  const answer = async () => structuredClone(view);
  return { today: answer, done: answer, step: answer, claim: answer, fed: answer, redeem: answer, swap: answer };
}
