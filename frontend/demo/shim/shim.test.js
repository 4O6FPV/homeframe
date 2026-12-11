/** The demo's stand-in server (demo/shim): its pure parts. */
import { describe, expect, it } from 'vitest';
import { eventsBetween, forecast, shifter, sunUp } from './time.js';
import { nextState } from './house.js';
import { requestKey } from './server.js';

describe('shifter', () => {
  const shift = shifter('2026-01-01T00:00:00+00:00', Date.parse('2026-01-03T00:00:00Z'));

  it('moves timestamps by how long ago the capture was', () => {
    expect(shift({ seen: '2026-01-01T10:00:00+00:00' }).seen).toBe('2026-01-03T10:00:00.000+00:00');
    expect(shift('2026-01-01T10:00:00Z')).toBe('2026-01-03T10:00:00.000Z');
    expect(shift({ d: '2026-01-01' }).d).toBe('2026-01-03');
  });

  it('moves epoch seconds and milliseconds near the capture, and nothing else', () => {
    const at = Date.parse('2026-01-01T00:00:00Z');
    expect(shift(at)).toBe(at + 2 * 86_400_000);
    expect(shift(at / 1000)).toBe(at / 1000 + 2 * 86_400);
    expect(shift(42)).toBe(42);
    expect(shift('Kitchen')).toBe('Kitchen');
  });
});

describe('the house', () => {
  const light = { entity_id: 'light.a', state: 'off', attributes: { brightness: 10 } };

  it('answers a call the way Home Assistant would (demo/house.py)', () => {
    expect(nextState('light', 'toggle', {}, light).state).toBe('on');
    expect(nextState('light', 'turn_off', {}, { ...light, state: 'on' }).attributes.brightness).toBeUndefined();
    const blind = { entity_id: 'cover.b', state: 'open', attributes: { current_position: 70 } };
    expect(nextState('cover', 'close_cover', {}, blind)).toMatchObject({ state: 'closed', attributes: { current_position: 0 } });
    expect(nextState('lock', 'unlock', {}, { entity_id: 'lock.f', state: 'locked', attributes: {} }).state).toBe('unlocked');
    expect(nextState('light', 'set_cover_position', {}, light)).toBeNull();
  });
});

describe('the visitor\'s day', () => {
  const noon = new Date(2026, 5, 12, 12, 0);

  it('puts the calendar on today, filtered by calendar and window', () => {
    const today = eventsBetween(['calendar.family'], new Date(2026, 5, 12, 0, 0).toISOString(),
      new Date(2026, 5, 13, 0, 0).toISOString(), noon);
    expect(today.map((e) => e.uid)).toEqual(['f1', 'f2']);
    expect(new Date(today[0].start).getHours()).toBe(15);
  });

  it('has a week of forecast and a sun that sets', () => {
    expect(forecast('daily', noon)).toHaveLength(7);
    expect(forecast('hourly', noon)).toHaveLength(24);
    expect(sunUp(noon)).toBe(true);
    expect(sunUp(new Date(2026, 5, 12, 23, 0))).toBe(false);
  });
});

describe('requestKey', () => {
  it('sorts the query and drops the volatile keys, as tools/demo/capture.py does', () => {
    expect(requestKey(new URL('http://x/api/a?b=2&a=1&_=9'))).toBe('/api/a?a=1&b=2');
    expect(requestKey(new URL('http://x/api/a'))).toBe('/api/a');
  });
});

describe('the house without Home Assistant', () => {
  it('has its own calendars, weather and list, and a board with nothing to control', async () => {
    const { standaloneBoard, standaloneStates, countdownsFrom, STANDALONE_BOARD } = await import('./server.js');
    const states = standaloneStates({ 'weather.forecast_home': { entity_id: 'weather.forecast_home', state: 'rainy', attributes: { temperature: 9 } } });
    expect(states['weather.homeframe']).toMatchObject({ state: 'rainy', attributes: { temperature: 9, source: 'open_meteo' } });
    expect(states['calendar.homeframe_family'].attributes.colour).toMatch(/^#/);
    const board = standaloneBoard({ id: 'livingroom-window', pages: [{ widgets: [{ type: 'window', config: { tiles: [{ kind: 'light' }] } }] }] });
    expect(board.id).toBe(STANDALONE_BOARD);
    expect(board.pages[0].widgets[0].config).toMatchObject({ tiles: [], todo: 'todo.homeframe_shopping', weather: { entity: 'weather.homeframe' } });
    const soon = countdownsFrom(new Date(2026, 11, 1));
    expect(soon.map((c) => [c.title, c.days, c.date])).toEqual([["Mia's birthday", 4, '2026-12-05'], ['Lisbon', 19, '2026-12-20']]);
  });
});

describe('the house in the screen\'s units (#88)', () => {
  it('reads °F for a US screen, and the house\'s own unit when it sets one', async () => {
    const { imperial } = await import('./units.js');
    expect(imperial({ locale: 'en-US', temperature_unit: 'auto' }, null)).toBe(true);
    expect(imperial({ locale: 'en-US' }, 'de-DE')).toBe(false);
    expect(imperial({ locale: 'auto' }, null, ['en-GB'])).toBe(false);
    expect(imperial({ locale: 'auto' }, null, ['en'])).toBe(true);
    expect(imperial({ locale: 'en-GB', temperature_unit: 'F' }, null)).toBe(true);
  });

  it('reports the weather, thermostat and sensors as a US Home Assistant would', async () => {
    const { statesInUs, forecastInUs, metricSetPoints } = await import('./units.js');
    const us = statesInUs({
      'weather.forecast_home': { entity_id: 'weather.forecast_home', state: 'rainy',
        attributes: { temperature: 12.4, wind_speed: 14, pressure: 1016, temperature_unit: '°C', wind_speed_unit: 'km/h' } },
      'climate.living_room': { entity_id: 'climate.living_room', state: 'heat', attributes: { temperature: 21, current_temperature: 20.5, target_temp_step: 0.5 } },
      'sensor.office_temperature': { entity_id: 'sensor.office_temperature', state: '20.1', attributes: { unit_of_measurement: '°C' } },
      'light.a': { entity_id: 'light.a', state: 'on', attributes: {} },
    });
    expect(us['weather.forecast_home'].attributes).toMatchObject({ temperature: 54.3, wind_speed: 8.7, temperature_unit: '°F', wind_speed_unit: 'mph', pressure_unit: 'inHg' });
    expect(us['climate.living_room'].attributes).toMatchObject({ temperature: 70, current_temperature: 69, target_temp_step: 1 });
    expect(us['sensor.office_temperature']).toMatchObject({ state: '68.2', attributes: { unit_of_measurement: '°F' } });
    expect(us['light.a'].state).toBe('on');
    expect(forecastInUs({ temperature: 13, templow: 5 })).toEqual({ temperature: 55.4, templow: 41 });
    expect(metricSetPoints({ temperature: 72, entity_id: 'x' }).temperature).toBeCloseTo(22.2, 1);
  });
});

describe('the demo house\'s meals (#88)', () => {
  const at = (meals, method, path, body = {}) => {
    const url = new URL(`http://x${path}`);
    for (const [verb, pattern, handler] of meals.routes) {
      const m = verb === method && url.pathname.match(pattern);
      if (m) return handler(url, body, m);
    }
    return null;
  };

  it('has recipes, a week planned from today and tonight\'s dinner', async () => {
    const { createMeals } = await import('./meals.js');
    const meals = createMeals({ clock: () => new Date(2026, 11, 2, 9, 0) });
    expect(at(meals, 'GET', '/api/mealie/status').body.available).toBe(true);
    const list = at(meals, 'GET', '/api/mealie/recipes?q=&limit=20').body.items;
    expect(list.length).toBeGreaterThan(5);
    expect(list[0].image).toMatch(/^\/api\/mealie\/image\//);
    expect(at(meals, 'GET', '/api/mealie/recipes?q=pasta&limit=20').body.items.map((r) => r.slug)).toEqual(['tomato-basil-pasta']);
    const recipe = at(meals, 'GET', `/api/mealie/recipes/${list[0].slug}`).body;
    expect(recipe.ingredients.length).toBeGreaterThan(0);
    expect(recipe.steps[0].text).toBeTruthy();
    const week = at(meals, 'GET', '/api/mealie/mealplan?start=2026-12-02&days=7').body;
    expect(week).toMatchObject({ available: true, start: '2026-12-02', end: '2026-12-08' });
    expect(week.days).toHaveLength(7);
    expect(week.days[0].meals[0]).toMatchObject({ slot: 'dinner', recipe: { slug: 'sheet-pan-lemon-chicken' } });
    expect(at(meals, 'GET', '/api/mealie/tonight?date=2026-12-02').body.dinner.title).toBe('Sheet-pan lemon chicken');
  });

  it('plans, clears and shops for meals, and keeps cook mode\'s steps', async () => {
    const { createMeals } = await import('./meals.js');
    const pushed = [];
    const meals = createMeals({ clock: () => new Date(2026, 11, 2, 9, 0), push: (m) => pushed.push(m), addToList: (lines) => lines.slice(0, 2) });
    const made = at(meals, 'POST', '/api/mealie/mealplan', { date: '2026-12-05', slot: 'dinner', recipe_id: 'turkey-chili' }).body;
    expect(made.ok).toBe(true);
    let week = at(meals, 'GET', '/api/mealie/mealplan?start=2026-12-02&days=7').body;
    expect(week.days[3].meals.map((m) => m.recipe?.slug)).toContain('turkey-chili');
    at(meals, 'POST', '/api/mealie/mealplan/clear', { id: made.id });
    week = at(meals, 'GET', '/api/mealie/mealplan?start=2026-12-02&days=7').body;
    expect(week.days[3].meals).toHaveLength(0);
    const shop = at(meals, 'POST', '/api/mealie/mealplan/shopping', { start: '2026-12-02', days: 7 }).body;
    expect(shop.added).toHaveLength(2);
    // Meals to groceries: a review by aisle, then the list reads with aisles.
    expect(meals.listed([{ summary: 'Bananas' }])).toEqual({ items: [{ summary: 'Bananas' }] });
    const review = at(meals, 'POST', '/api/groceries/review', { recipe: 'turkey-chili' }).body;
    expect(review.items.find((i) => i.key === 'onion')).toMatchObject({ aisle: 'produce', checked: true });
    expect(review.items.map((i) => i.aisle)).toEqual([...review.items.map((i) => i.aisle)].sort((a, b) => review.aisles.indexOf(a) - review.aisles.indexOf(b)));
    const sent = at(meals, 'POST', '/api/groceries/add', { list: 'todo.shopping_list', items: [{ text: '1 onion', key: 'onion', aisle: 'produce' }, { text: '1 tsp cumin', key: 'cumin', aisle: 'pantry' }] }).body;
    expect(sent.added).toEqual(['1 onion', '1 tsp cumin']);
    expect(meals.listed([{ summary: 'Bananas' }, { summary: '1 tsp cumin' }]).items.map((i) => i.aisle)).toEqual(['produce', 'pantry']);
    const cook = at(meals, 'POST', '/api/cook/progress/apple-crisp/step', { step: 1, done: true }).body;
    expect(cook.progress['apple-crisp'].done).toEqual([1]);
    expect(pushed.at(-1).type).toBe('cook');
  });
});

describe('a wall\'s microphone, speaker and camera in the demo', () => {
  it('has the shape the admin\'s sound section reads (backend panels/av.py)', async () => {
    const { demoAv } = await import('./server.js');
    const view = demoAv({ id: 'living_room' });
    expect(Object.keys(view).sort()).toEqual(['connected', 'devices', 'devices_at', 'settings', 'test', 'voice']);
    expect(Object.keys(view.settings).sort()).toEqual(
      ['camera', 'microphone', 'microphone_volume', 'speaker', 'speaker_volume', 'voice_muted']);
    expect(view.devices.picked.speaker).toBe(view.devices.audio.outputs[1].id);
    expect(view.voice).toMatchObject({ enabled: false, device_name: 'homeframe-living-room' });
    // No screen to test in a browser.
    expect(view.connected).toBe(false);
  });
});

describe('look inside a screen in the demo (#235)', () => {
  it('has the shape the admin\'s support section reads (backend panels/support.py)', async () => {
    const { demoSupport } = await import('./server.js');
    const view = demoSupport();
    expect(Object.keys(view).sort()).toEqual(['connected', 'max_hours', 'report', 'ssh', 'supported']);
    expect(view.ssh).toEqual({ state: 'off', until: null, user: 'homeframe-support' });
    // No screen to ask in a browser.
    expect(view.connected).toBe(false);
    expect(view.report).toBeNull();
  });
});
