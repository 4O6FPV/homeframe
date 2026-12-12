/** The demo's living house, its in-memory admin and its words (docs/DEMO.md, "In-browser demo"). */
import { readFileSync, readdirSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';
import { composeWindow, createServer } from './server.js';
import { EVENTS, ON_SCREEN, doorbellRing, eventFrames, houseAlert, sampleWeatherAlert } from './events.js';
import { okWakeStage } from '../../src/core/okwake.js';
import { isNightFor } from '../../src/pages/window-day.js';
import words from '../../src/i18n/en/demo.json';

const here = import.meta.dirname;
const read = (path) => readFileSync(resolve(here, path), 'utf8');

const board = {
  id: 'kitchen-window',
  version: 3,
  pages: [{ id: 'home', widgets: [{ id: 'window', type: 'window', config: { tiles: [], scenes: [], weather: { entity: 'weather.home' } } }] }],
};
const plan = {
  board_id: 'kitchen-window',
  candidates: [
    { key: 'light:kitchen', kind: 'light', label: 'Kitchen lights', entity: 'light.kitchen', entities: ['light.kitchen', 'light.counter'] },
    { key: 'cover:blind', kind: 'cover', label: 'Blind', entity: 'cover.kitchen_blind' },
  ],
  scenes: [{ entity: 'scene.dinner', label: 'Dinner' }],
};

describe('building a board in the demo admin (api/window.py compose_board)', () => {
  it('makes the picked candidates the tiles, as the server does (window_plan.py tile)', () => {
    const made = composeWindow(board, plan, { tiles: [{ key: 'cover:blind', label: 'Window' }, { key: 'light:kitchen' }], scenes: ['scene.dinner', 'scene.gone'] });
    const config = made.pages[0].widgets[0].config;
    expect(config.tiles).toEqual([
      { kind: 'cover', label: 'Window', entity: 'cover.kitchen_blind' },
      { kind: 'light', label: 'Kitchen lights', entity: 'light.kitchen', entities: ['light.kitchen', 'light.counter'] },
    ]);
    expect(config.scenes).toEqual([{ entity: 'scene.dinner', label: 'Dinner' }]);
    expect(config.weather).toEqual({ entity: 'weather.home' });
    expect(made.version).toBe(4);
    expect(board.pages[0].widgets[0].config.tiles).toEqual([]);
  });

  it('gives the bedside template its face', () => {
    const made = composeWindow(board, plan, { tiles: [], scenes: [], template: 'bedside' });
    expect(made.pages[0].widgets[0].config).toMatchObject({ face: 'bedside', rest: 'dark', job: 'bedside' });
  });

  it('names another template\'s job and keeps the face and a tile\'s own lights', () => {
    const own = JSON.parse(JSON.stringify(board));
    Object.assign(own.pages[0].widgets[0].config, { face: 'bedside', tiles: [{ kind: 'light', entity: 'light.kitchen', entities: ['light.kitchen'] }] });
    const made = composeWindow(own, plan, { tiles: [{ key: 'light:kitchen' }], scenes: [], template: 'kitchen' });
    const config = made.pages[0].widgets[0].config;
    expect(config).toMatchObject({ face: 'bedside', job: 'kitchen' });
    expect(config.tiles[0].entities).toEqual(['light.kitchen']);
  });
});

describe('the living house (events.js)', () => {
  it('sends a house alert in the shape the server sends it (alerts/house.py HouseAlert.to_wire)', () => {
    const source = readFileSync(resolve(here, '../../../backend/homeframe/alerts/house.py'), 'utf8');
    const wire = source.slice(source.indexOf('def to_wire'), source.indexOf('def _action'));
    const keys = [...wire.matchAll(/^ {12}"(\w+)":/gm)].map((m) => m[1]);
    expect(keys.length).toBeGreaterThan(8);
    expect(Object.keys(houseAlert({ key: 'k', title: 'T' })).sort()).toEqual([...keys].sort());
  });

  it('rings the doorbell as a call from the door, with the front door\'s camera', () => {
    const [frame] = eventFrames('doorbell');
    expect(frame.type).toBe('intercom');
    expect(frame.call).toMatchObject({ mode: 'doorbell', state: 'ringing', role: 'callee',
      door: { camera: 'front_door', who: null } });
    expect(frame.call.peer.kind).toBe('doorbell');
  });

  it('matches the doorbell the real server sent (capture.json events)', () => {
    const capture = JSON.parse(read('../fixtures/capture.json'));
    const real = capture.events?.doorbell?.find((f) => f.type === 'intercom')?.call;
    if (!real) return;
    const made = doorbellRing();
    expect(Object.keys(made).sort()).toEqual(Object.keys(real).sort());
    expect(Object.keys(made.door).sort()).toEqual(Object.keys(real.door).sort());
    expect(Object.keys(made.peer).sort()).toEqual(Object.keys(real.peer).sort());
    expect(real.door.camera).toBe(made.door.camera);
  });

  it('an ok-to-wake clock is the rest the server sends, on a schedule that passes while somebody watches', () => {
    const now = new Date(2026, 6, 27, 23, 58, 40).getTime();
    const [rest] = eventFrames('okwake', { now });
    expect(rest).toMatchObject({ type: 'screensaver', state: 'on', mode: 'black' });
    // The shape the server sends (backend rules/okwake.py `schedule`, with its stage and time).
    expect(Object.keys(rest.okwake).sort()).toEqual(['almost_minutes', 'now', 'ok_minutes', 'stage', 'start', 'weekday', 'weekend']);
    expect(rest.okwake).toMatchObject({ start: '23:57', weekday: '00:00', weekend: '00:00', almost_minutes: 1 });
    // Across midnight too: the moon now, the rising sun and the sun within two minutes.
    expect(okWakeStage(rest.okwake, now)).toBe('night');
    expect(okWakeStage(rest.okwake, now + 30_000)).toBe('almost');
    expect(okWakeStage(rest.okwake, now + 90_000)).toBe('ok');
  });

  it('a sample weather alert goes on the weather entity and the attention card, and says it is not real', async () => {
    const alert = sampleWeatherAlert();
    // The shape the server puts on a weather entity (backend standalone/weather_alerts.py `_WIRE`).
    expect(Object.keys(alert).sort()).toEqual(['area', 'certainty', 'description', 'event', 'headline', 'id',
      'instruction', 'onset', 'sender', 'sent', 'severity', 'until', 'urgency']);
    expect(new Date(alert.until).getTime()).toBeGreaterThan(Date.now());
    expect(`${alert.headline} ${alert.description} ${alert.instruction}`).toMatch(/demo/i);
    expect(alert.area).toBe('Example County');
    const [onEntity, card] = eventFrames('weather');
    expect(onEntity).toMatchObject({ type: 'weather_alerts', alerts: [{ id: 'demo-weather-alert', severity: 'severe' }] });
    expect(card.alerts[0]).toMatchObject({ key: 'weather-alert-demo', kind: 'weather', severity: 'warning', name: alert.event });

    const capture = { captured_at: new Date().toISOString(), http: {}, sockets: {} };
    const server = createServer({ capture });
    expect(await server.fire('weather')).toBe(true);
    const live = await server.request('GET', new URL('http://demo/api/alerts/live'), '');
    expect(live.body.alerts.map((a) => a.key)).toEqual(['weather-alert-demo']);
  });

  it('music mode offers Follow, and the followed person walks on by a script', async () => {
    const capture = { captured_at: new Date().toISOString(), http: {}, sockets: {} };
    const server = createServer({ capture });
    const url = (path) => new URL(`http://demo${path}`);
    await server.fire('music');
    const mode = async () => (await server.request('GET', url('/api/music/mode'), '')).body;
    const before = await mode();
    expect(before.active).toBe(true);
    expect(before.follow).toMatchObject({ on: false, available: true, people: [{ id: 'person_alex', name: 'Alex', signal: true }] });
    expect((await server.request('POST', url('/api/music/mode/follow'), '{"on":true,"person":"person_alex"}')).status).toBe(200);
    const on = await mode();
    expect(on.follow).toMatchObject({ on: true, status: 'following', person: { name: 'Alex' } });
    expect((await server.request('POST', url('/api/music/mode/follow/resume'), '{}')).status).toBe(200);
    expect((await server.request('POST', url('/api/music/mode/follow'), '{"on":false}')).status).toBe(200);
    expect((await mode()).follow.on).toBe(false);
    await server.request('POST', url('/api/music/mode/end'), '{}');
  });

  it('the screen takes the ring or dismisses it, and each press rings anew', async () => {
    const capture = { captured_at: new Date().toISOString(), http: {}, sockets: {} };
    const server = createServer({ capture });
    const url = (path) => new URL(`http://demo${path}`);
    const ringing = async () => (await server.request('GET', url('/api/intercom'), '')).body.calls;
    expect(await ringing()).toEqual([]);
    await server.fire('doorbell');
    const [first] = await ringing();
    expect(first).toMatchObject({ mode: 'doorbell', state: 'ringing' });
    const took = await server.request('POST', url(`/api/intercom/calls/${first.id}/answer`), '{}');
    expect(took.body).toMatchObject({ id: first.id, state: 'ended', reason: 'answered' });
    expect(took.body.door.by).toBeTruthy();
    expect(await ringing()).toEqual([]);
    // Taken already: there is no such call to answer again.
    expect((await server.request('POST', url(`/api/intercom/calls/${first.id}/answer`), '{}')).status).toBe(404);
    await server.fire('doorbell');
    const [second] = await ringing();
    expect(second.id).not.toBe(first.id);
    const gone = await server.request('POST', url(`/api/intercom/calls/${second.id}/decline`), '{}');
    expect(gone.body).toMatchObject({ state: 'ended', reason: 'declined' });
  });

  it('runs a timer out as a timer alert, with its Stop', () => {
    const [frame] = eventFrames('timer');
    expect(frame.type).toBe('alerts');
    expect(frame.alerts[0]).toMatchObject({ kind: 'timer', rule_id: 'house:ha-timer-kitchen' });
  });

  it('adds a note to the notes the screen holds, and says it over the board', () => {
    const frames = eventFrames('note', { notes: [{ id: 'a', text: 'Old' }], text: 'Back at six', now: 1_000_000 });
    expect(frames[0].notes.map((n) => n.text)).toEqual(['Old', 'Back at six']);
    expect(frames[1]).toMatchObject({ type: 'toast', message: 'Back at six' });
  });

  it('sends no frame for what a person presses on the screen itself (Dinner\'s ready, Chores, the morning)', () => {
    for (const name of ON_SCREEN) {
      expect(EVENTS).toContain(name);
      expect(eventFrames(name)).toEqual([]);
    }
  });

  it('prefers the frames the real server sent when the capture has them', () => {
    const captured = { timer: [{ type: 'alerts', alerts: [{ rule_id: 'house:real' }] }] };
    expect(eventFrames('timer', { captured })).toBe(captured.timer);
  });
});

describe('the time of day a visitor asks for (the landing page opens at Day)', () => {
  const capture = JSON.parse(read('../fixtures/capture.json'));
  const midnight = () => new Date(2026, 5, 12, 0, 30);

  /** The board a screen is given when it opens its socket. */
  async function boardAt(options, board = 'kitchen-window') {
    const server = createServer({ capture, clock: midnight, ...options });
    const frames = [];
    const session = server.socket(new URL(`http://demo/ws/panel?dashboard_id=${board}`), { receive: (f) => frames.push(f) });
    await new Promise((done) => setTimeout(done, 120));
    session.close();
    const hello = frames.find((f) => f.type === 'hello');
    const states = frames.find((f) => f.type === 'states').states;
    const windows = hello.dashboard.pages.flatMap((page) => page.widgets).filter((w) => w.type === 'window');
    return { windows, sun: states['sun.sun']?.state, frames, hello };
  }

  it('Day at half past midnight is a day board: no night of its own, the sun up', async () => {
    const { windows, sun, frames } = await boardAt({ awake: 'day' });
    expect(windows.length).toBeGreaterThan(0);
    for (const w of windows) expect(isNightFor(w.config, {}, midnight())).toBe(false);
    expect(sun).toBe('above_horizon');
    expect(frames.some((f) => f.type === 'preview')).toBe(false);
  });

  it('Evening is awake with the sun down; Now follows the visitor\'s own hour', async () => {
    const evening = await boardAt({ awake: 'evening' });
    for (const w of evening.windows) expect(isNightFor(w.config, {}, midnight())).toBe(false);
    expect(evening.sun).toBe('below_horizon');
    const now = await boardAt({});
    for (const w of now.windows) expect(isNightFor(w.config, {}, midnight())).toBe(true);
  });

  it('Day holds on the house without Home Assistant too (it was the dim night face at midnight)', async () => {
    const { windows } = await boardAt({ awake: 'day' }, 'standalone-window');
    expect(windows.length).toBeGreaterThan(0);
    for (const w of windows) expect(isNightFor(w.config, {}, midnight())).toBe(false);
  });

  it('tells the screen a person is looking at it, not that it is a wall panel: the pointer stays', async () => {
    // runtime/boot-connection.js hides the cursor on a hello without `preview`.
    for (const board of ['kitchen-window', 'standalone-window']) {
      expect((await boardAt({}, board)).hello.preview).toBe(true);
    }
  });
});

describe('pairing a screen by its code, between two frames (shared.js)', () => {
  const capture = { captured_at: new Date().toISOString(), http: { '/api/panels': { status: 200, body: { panels: [] } } }, sockets: {} };

  it('shows a code on the new screen, finds it in the admin, and pairs it', async () => {
    sessionStorage.clear();
    const screen = createServer({ capture });
    const admin = createServer({ capture });
    const url = (path) => new URL(`http://demo${path}`);
    const started = (await screen.request('POST', url('/api/pair/start'), '{"kind":"browser"}')).body;
    expect(started.code).toMatch(/^[ACDEFGHJKMNPRTUVWXY34679]{3}-[ACDEFGHJKMNPRTUVWXY34679]{3}$/);
    const waiting = (await admin.request('GET', url('/api/pair/waiting'), '')).body.waiting;
    expect(waiting).toHaveLength(1);
    expect(waiting[0]).not.toHaveProperty('code');
    expect((await admin.request('POST', url('/api/pair/lookup'), '{"code":"AAA-AAA"}')).status).toBe(404);
    const found = await admin.request('POST', url('/api/pair/lookup'), JSON.stringify({ code: started.code.toLowerCase() }));
    expect(found.status).toBe(200);
    const claimed = await admin.request('POST', url('/api/pair/claim'), JSON.stringify({ code: started.code, id: 'counter', name: 'Counter', room_id: 'kitchen' }));
    expect(claimed.body).toMatchObject({ ok: true, id: 'counter', name: 'Counter' });
    const done = (await screen.request('POST', url('/api/pair/wait'), JSON.stringify({ pair_id: started.pair_id }))).body;
    expect(done.status).toBe('paired');
    expect(done.next).toContain('/dashboards/');
  });
});

describe('the demo pages', () => {
  it('shows the server\'s own pairing page (backend pages/pair.html)', () => {
    const main = (html) => html.slice(html.indexOf('<main'), html.indexOf('</main>')).replace(/\s+/g, ' ');
    expect(main(read('../pair/index.html'))).toBe(main(read('../../../backend/homeframe/pages/pair.html')));
  });

  it('has every word it says in its catalog (src/i18n/en/demo.json)', () => {
    const files = ['../landing.js', '../index.html', 'events.js', 'server.js', ...readdirSync(resolve(here, '../landing')).map((f) => `../landing/${f}`)];
    const used = new Set();
    for (const file of files) {
      const text = read(file);
      for (const m of text.matchAll(/(?:t\(|data-t(?:-label)?=)['"`](demo\.[\w.-]+)['"`]/g)) used.add(m[1]);
    }
    expect(used.size).toBeGreaterThan(60);
    const missing = [...used].filter((id) => !(id in words));
    expect(missing).toEqual([]);
    // The ids built from a name: every device, time, event and tour step has its words.
    for (const id of ['wall', 'tablet', 'bedside', 'phone', 'tv', 'eink', 'admin', 'setup', 'build']) expect(words[`demo.device.${id}`]).toBeTruthy();
    expect(EVENTS).toEqual(expect.arrayContaining(['doorbell', 'dinner', 'chores', 'morning']));
    for (const id of EVENTS) {
      expect(words[`demo.event.${id}.button`]).toBeTruthy();
      expect(words[`demo.event.${id}.toast`]).toBeTruthy();
    }
    // The tour is the pitch: the doorbell second, then Dinner's ready and the family's chores.
    const tour = [...read('../landing.js').matchAll(/\{ id: '(\w+)', target:/g)].map((m) => m[1]);
    expect(tour.slice(0, 4)).toEqual(['glance', 'doorbell', 'dinner', 'family']);
    expect(tour).toHaveLength(9);
    for (const id of tour) {
      expect(words[`demo.tour.${id}.title`]).toBeTruthy();
      expect(words[`demo.tour.${id}.body`]).toBeTruthy();
    }
  });

  it('writes US English', () => {
    const all = Object.values(words).join(' ');
    expect(all).not.toMatch(/\b(colour|centre|favourite|grey|behaviour|organis|cancelled|licence|film|tick)/i);
  });
});

describe('YouTube on wall screens in the demo (#265)', () => {
  it('shows the Watch page its YouTube part, and never plays or loads anything from YouTube', async () => {
    const capture = { captured_at: new Date().toISOString(), http: {}, sockets: {} };
    const server = createServer({ capture });
    const url = (path) => new URL(`http://demo${path}`);
    const status = (await server.request('GET', url('/api/media/youtube'), '')).body;
    expect(status).toMatchObject({ on: true, search: false, screens: [{ name: 'Living Room' }] });
    expect(status.recent.every((video) => /made up/.test(video.title))).toBe(true);
    const played = await server.request('POST', url('/api/media/youtube/play'), '{"url":"demo0000001","screen":"demo-wall"}');
    expect(played.status).toBe(409);
    expect(played.body.detail.error).toMatch(/demo does not load YouTube/);
    expect(read('./server.js')).not.toMatch(/youtube(-nocookie)?\.com|ytimg|googleapis/);
  });
});

describe('checking a chore off in the demo (chores/service.py, in memory)', () => {
  const today = () => ({
    people: [{
      id: 'person_jamie', points: 0, due: 2,
      chores: [{ id: 'feed-the-cat', points: 2, state: 'late' }, { id: 'homework', points: 3, state: 'later' }],
      routines: [{ id: 'bedtime', points: 1, done: false, steps: [{ text: 'Brush teeth', done: false }] }],
      unlocks: [{ id: 'screen-time', state: 'locked' }],
      goal: { cost: 10, have: 0, to_go: 10, reached: false },
    }],
  });
  const url = (path) => new URL(`http://demo${path}`);

  it('keeps the check, counts the points toward the goal, and unlocks when the day is done', async () => {
    const capture = { captured_at: new Date().toISOString(), http: { '/api/chores/today': { status: 200, body: today() } }, sockets: {} };
    const server = createServer({ capture });
    const jamie = async (method, path, body = '') => (await server.request(method, url(path), body)).body.people[0];
    let now = await jamie('POST', '/api/chores/feed-the-cat/done', '{"done":true}');
    expect(now).toMatchObject({ points: 2, due: 1, goal: { have: 2, to_go: 8 } });
    expect(now.chores[0].state).toBe('done');
    expect(now.unlocks[0].state).toBe('locked');
    await jamie('POST', '/api/chores/homework/done', '{"done":true}');
    now = await jamie('POST', '/api/chores/routines/bedtime/steps/0', '{"done":true}');
    expect(now).toMatchObject({ points: 6, due: 0 });
    expect(now.unlocks[0].state).toBe('unlocked');
    // Unchecked again: the chore is as it was, and the day is no longer done.
    now = await jamie('POST', '/api/chores/feed-the-cat/done', '{"done":false}');
    expect(now.chores[0].state).toBe('late');
    expect(now).toMatchObject({ points: 4, due: 1 });
    expect(now.unlocks[0].state).toBe('locked');
    expect((await jamie('GET', '/api/chores/today')).points).toBe(4);
    expect(server.misses).toEqual([]);
  });

  it('refuses a chore the demo house does not have', async () => {
    const capture = { captured_at: new Date().toISOString(), http: { '/api/chores/today': { status: 200, body: today() } }, sockets: {} };
    const server = createServer({ capture });
    expect((await server.request('POST', url('/api/chores/nope/done'), '{}')).status).toBe(404);
  });
});

describe("the morning brief's events in the demo", () => {
  it('are the calendar\'s own, at the same hours, whenever the visitor comes', async () => {
    const capturedAt = '2026-12-01T14:04:06.000+00:00';
    const brief = { brief: { events: [
      { title: 'Dentist (Sam)', start: '2026-12-01T15:30:00-05:00', all_day: false, calendar: 'calendar.family', uid: 'f1' },
      { title: 'Dinner with the neighbors', start: '2026-12-01T19:00:00-05:00', all_day: false, calendar: 'calendar.family', uid: 'f2' },
    ] } };
    const capture = { captured_at: capturedAt, http: { '/api/brief/here': { status: 200, body: brief } }, sockets: {} };
    // Three days and 37 minutes on: the captured hours, moved to now, would be 37 minutes off.
    const later = () => new Date('2026-12-04T09:41:00');
    const server = createServer({ capture, clock: later });
    const { body } = await server.request('GET', new URL('http://demo/api/brief/here'), '');
    const hours = body.brief.events.map((event) => [event.title, new Date(event.start).getHours(), new Date(event.start).getMinutes(), new Date(event.start).getDate()]);
    expect(hours).toEqual([['Dentist (Sam)', 15, 30, 4], ['Dinner with the neighbors', 19, 0, 4]]);
  });
});
