/**
 * Official weather alerts on the screens (#62, core/weather-alerts.js): the
 * line on the window's glance, the banner on the weather card, and the full
 * text in the weather sheet and the card's detail screen. The alerts here are
 * made up, in the shape the server sends (backend standalone/weather_alerts.py).
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { closeAllDetails } from '../detail/screen.js';
import { openEntityDetail } from '../detail/entity.js';
import { weatherSheet } from '../pages/window-house.js';
import { tier2Widgets } from '../widgets/tier2.js';
import { createCorner } from '../pages/frame-corner.js';
import {
  alertBanner, alertDetails, alertLine, alertsIn, alertsOf, alertsSheet, healthLevelsOf, levelsDetails,
} from './weather-alerts.js';

const now = new Date();
const at = (hours, minutes = 0) => new Date(now.getFullYear(), now.getMonth(), now.getDate(), hours, minutes);
const morning = at(10);
const tomorrow = new Date(now.getTime() + 86400_000);

const STORM = {
  id: 'urn:oid:2.49.0.1.840.0.example0001.001.1',
  event: 'Winter Storm Warning',
  headline: 'Winter Storm Warning issued by NWS Example Office',
  severity: 'severe',
  urgency: 'expected',
  certainty: 'likely',
  onset: at(12).toISOString(),
  until: new Date(now.getTime() + 6 * 3600_000).toISOString(),
  sent: at(9).toISOString(),
  area: 'Example County',
  sender: 'NWS Example Office',
  description: '* WHAT...Heavy snow expected.\n\n* WHERE...Example County. <img src=x onerror="window.pwned=1"><b>bold</b>',
  instruction: 'Travel only in an emergency.',
};
const WIND = {
  ...STORM, id: 'urn:oid:2.49.0.1.840.0.example0002.001.1', event: 'Wind Advisory',
  headline: 'Wind Advisory issued by NWS Example Office', severity: 'minor', until: null, instruction: '',
};

const sky = (alerts) => ({
  entity_id: 'weather.homeframe',
  state: 'snowy',
  attributes: { friendly_name: 'Washington', temperature: 30, ...(alerts ? { alerts } : {}) },
});

beforeEach(() => document.body.replaceChildren());
afterEach(() => closeAllDetails());

describe('the alerts on a weather state', () => {
  it('are the server’s list, in its order, less what has ended since', () => {
    const over = { ...WIND, id: 'over', until: new Date(Date.now() - 60_000).toISOString() };
    expect(alertsOf(sky([STORM, over, WIND])).map((a) => a.event)).toEqual(['Winter Storm Warning', 'Wind Advisory']);
    expect(alertsOf(sky())).toEqual([]);
    expect(alertsOf(sky('odd'))).toEqual([]);
    expect(alertsOf(undefined)).toEqual([]);
  });

  it('say the first one in a line: what, how severe, until when, and how many more', () => {
    expect(alertLine([{ ...STORM, until: at(14).toISOString() }], morning)).toMatch(/^Winter Storm Warning · Severe · until 2.*PM$/);
    expect(alertLine([{ ...STORM, until: at(23, 59).toISOString() }, WIND, WIND], morning)).toMatch(/^Winter Storm Warning · Severe · until 11:59.*PM · \+2 more$/);
    // Another day names the day; no end and an unknown severity say nothing.
    expect(alertLine([{ ...STORM, until: tomorrow.toISOString() }], morning)).toMatch(/ · until \S+ \d/);
    expect(alertLine([{ ...WIND, severity: 'unknown' }], morning)).toBe('Wind Advisory');
    expect(alertLine([{ ...WIND, event: '' }], morning)).toBe('Wind Advisory issued by NWS Example Office · Minor');
    expect(alertLine([], morning)).toBe('');
  });

  it('show the service’s words in full as text, never as markup', () => {
    expect(alertBanner([])).toBeNull();
    const list = alertDetails([STORM, WIND]);
    document.body.append(list);
    const [storm, wind] = list.querySelectorAll('.hd-wxalert__full');
    expect(storm.classList.contains('is-severe')).toBe(true);
    expect(storm.querySelector('h3').textContent).toBe('Winter Storm Warning issued by NWS Example Office');
    expect(storm.querySelector('.hd-wxalert__meta').textContent).toMatch(/^Severe · until .* · NWS Example Office$/);
    expect(storm.textContent).toContain('* WHAT...Heavy snow expected.\n\n* WHERE...Example County. <img src=x');
    expect(storm.querySelector('img, b')).toBeNull();
    expect(window.pwned).toBeUndefined();
    expect(storm.querySelector('h4').textContent).toBe('What to do');
    expect(storm.textContent).toContain('Travel only in an emergency.');
    // No instruction: no heading for one.
    expect(wind.querySelector('h4')).toBeNull();
    expect(wind.querySelector('.hd-wxalert__meta').textContent).toBe('Minor · NWS Example Office');
  });
});

describe('the weather card', () => {
  const widget = tier2Widgets.find((w) => w.type === 'weather');
  const card = (state) => {
    const ctx = {
      config: { entity_id: 'weather.homeframe', forecast: 'none' },
      state,
      states: { 'weather.homeframe': state },
      actions: {},
      callService: vi.fn(),
      notify: vi.fn(),
      openMoreInfo: vi.fn(),
      api: { getForecast: vi.fn().mockResolvedValue([]) },
    };
    const root = widget.render(ctx);
    document.body.append(root);
    return { root, ctx };
  };

  it('carries a banner while an alert is in effect, with the count, and none otherwise', () => {
    const { root, ctx } = card(sky([STORM, WIND]));
    const banner = root.querySelector('.hd-weather__official .hd-wxalert');
    expect(banner.classList.contains('is-severe')).toBe(true);
    expect(banner.getAttribute('role')).toBe('status');
    expect(banner.textContent).toMatch(/^Winter Storm Warning · Severe · until .* · \+1 more$/);
    // The same alerts again leave the banner as it is; lifted, it goes.
    widget.update(root, ctx);
    expect(root.querySelector('.hd-wxalert')).toBe(banner);
    const clear = sky();
    widget.update(root, { ...ctx, state: clear, states: { 'weather.homeframe': clear } });
    expect(root.querySelector('.hd-wxalert')).toBeNull();
    expect(root.querySelector('.hd-weather__official').children).toHaveLength(0);
    root._destroy();
  });

  it('shows nothing for a weather entity with no alerts', () => {
    const { root } = card(sky());
    expect(root.querySelector('.hd-wxalert')).toBeNull();
    root._destroy();
  });

  it('opens to the full text in its detail screen, out of the attribute list', async () => {
    const state = sky([STORM]);
    openEntityDetail('weather.homeframe', {
      states: { 'weather.homeframe': state },
      api: {
        getHistory: vi.fn().mockResolvedValue({ history: [] }),
        getLogbook: vi.fn().mockResolvedValue({ entries: [] }),
      },
      callService: vi.fn().mockResolvedValue({}),
      notify: vi.fn(),
    });
    const official = document.querySelector('.hd-entity__official');
    expect(official.querySelector('.hd-detail__label').textContent).toBe('Official alerts');
    expect(official.querySelector('.hd-wxalert__full').textContent).toContain('Travel only in an emergency.');
    expect([...document.querySelectorAll('.hd-attrs__key')].map((n) => n.textContent.toLowerCase())).not.toContain('alerts');
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
});

describe('the window', () => {
  it('the weather sheet has the alerts in full between now and the next days, and no section with none', () => {
    const sheet = weatherSheet('weather.homeframe', () => ({ daily: [], hourly: [] }), () => '');
    const [, official] = sheet.sections;
    sheet.paint({ 'weather.homeframe': sky() });
    expect(official.hidden).toBe(true);
    sheet.paint({ 'weather.homeframe': sky([STORM, WIND]) });
    expect(official.hidden).toBe(false);
    expect(official.querySelector('.hd-win__section-title').textContent).toBe('Official alerts');
    expect(official.querySelectorAll('.hd-wxalert__full')).toHaveLength(2);
    expect(official.textContent).toContain('* WHAT...Heavy snow expected.');
    sheet.paint({ 'weather.homeframe': sky() });
    expect(official.hidden).toBe(true);
    expect(official.querySelector('.hd-wxalert__full')).toBeNull();
  });

  it('the glance says the alert in a line of its own, and nothing without one', async () => {
    const { default: widget } = await import('../pages/window.js');
    const lines = (state) => {
      const root = widget.render({
        states: { 'weather.homeframe': state },
        config: { tiles: [], weather: { entity: 'weather.homeframe' } },
        callService: () => {},
      });
      document.body.append(root);
      const said = [...root.querySelectorAll('.hd-win__line')].map((line) => line.textContent);
      root._face.destroy();
      root.remove();
      return said;
    };
    const said = lines(sky([STORM, WIND]));
    expect(said.filter((text) => /^Winter Storm Warning · Severe · until .* · \+1 more$/.test(text))).toHaveLength(1);
    expect(lines(sky()).some((text) => text.includes('Warning'))).toBe(false);
  });
});

describe('a face with no weather tile (#240)', () => {
  it('finds the alerts on the weather entity it names, else on any weather entity in view', () => {
    const states = { 'weather.homeframe': sky([STORM]), 'weather.elsewhere': sky(), 'light.desk': { state: 'on' } };
    expect(alertsIn(states, 'weather.homeframe').map((a) => a.event)).toEqual(['Winter Storm Warning']);
    expect(alertsIn(states, 'weather.elsewhere').map((a) => a.event)).toEqual(['Winter Storm Warning']);
    expect(alertsIn(states).map((a) => a.event)).toEqual(['Winter Storm Warning']);
    expect(alertsIn({ 'weather.elsewhere': sky() })).toEqual([]);
    expect(alertsIn(undefined)).toEqual([]);
  });

  it('a Frame says the alert in a line under its weather, and no line without one', () => {
    const corner = createCorner({ weather: true });
    const line = corner.root.querySelector('.hd-frame__alert');
    corner.states({ 'weather.homeframe': sky([STORM, WIND]) }, {});
    expect(line.textContent).toMatch(/^Winter Storm Warning · Severe · until .* · \+1 more$/);
    expect(line.classList.contains('is-blank')).toBe(false);
    corner.states({ 'weather.homeframe': sky() }, {});
    expect(line.textContent).toBe('');
    expect(line.classList.contains('is-blank')).toBe(true);
    // A Frame that shows no weather shows no alert line either.
    expect(createCorner({ time: true }).root.querySelector('.hd-frame__alert')).toBeNull();
  });
});

describe('the phone\'s alert line (#240)', () => {
  const phone = async (state) => {
    const { default: widget } = await import('../pages/window.js');
    const root = widget.render({
      states: { 'weather.homeframe': state },
      config: { tiles: [], face: 'phone', weather: { entity: 'weather.homeframe' } },
      callService: () => {},
    });
    document.body.append(root);
    return root;
  };

  it('is a button that opens every alert in full, as text', async () => {
    const root = await phone(sky([STORM, WIND]));
    const line = root.querySelector('.hd-ph__lines .hd-ph__line');
    expect(line.tagName).toBe('BUTTON');
    expect(line.getAttribute('type')).toBe('button');
    expect(line.textContent).toMatch(/^Winter Storm Warning · Severe · until .* · \+1 more$/);
    expect(line.getAttribute('aria-label')).toMatch(/^Winter Storm Warning .*\. Read the full alert$/);
    expect(root.querySelector('.hd-wxalert__full')).toBeNull();
    line.click();
    const full = [...root.querySelectorAll('.hd-win__overlay .hd-wxalert__full')];
    expect(full.map((node) => node.querySelector('h3').textContent)).toEqual([STORM.headline, WIND.headline]);
    expect(full[0].textContent).toContain('Travel only in an emergency.');
    expect(full[0].querySelector('img, b')).toBeNull();
    expect(window.pwned).toBeUndefined();
    root._face.destroy();
  });

  it('is not there without an alert', async () => {
    const root = await phone(sky());
    expect(root.querySelector('.hd-ph__line--open')).toBeNull();
    root._face.destroy();
  });

  it('the sheet follows the alerts while it is open, and says when none is left', () => {
    let alerts = [STORM];
    const sheet = alertsSheet(() => alerts);
    sheet.paint({});
    const [body] = sheet.sections;
    expect(sheet.title).toBe('Official alerts');
    expect(body.querySelectorAll('.hd-wxalert__full')).toHaveLength(1);
    const first = body.firstChild;
    sheet.paint({});
    expect(body.firstChild).toBe(first);
    alerts = [];
    sheet.paint({});
    expect(body.querySelector('.hd-wxalert__full')).toBeNull();
    expect(body.textContent).toBe('No official alerts in effect now.');
  });
});

describe('DWD\u2019s UV and heat levels (#240)', () => {
  const LEVELS = {
    uv: { today: 7, tomorrow: 8, near: 'Berlin' },
    heat: { today: 'strong', tomorrow: null, near: 'Berlin' },
    sender: 'Deutscher Wetterdienst',
  };
  const levelSky = (levels) => ({ ...sky(), attributes: { ...sky().attributes, health_levels: levels } });

  it('are read off the weather state only when there is something to show', () => {
    expect(healthLevelsOf(levelSky(LEVELS))).toEqual(LEVELS);
    expect(healthLevelsOf(levelSky({ uv: null, heat: null, sender: 'Deutscher Wetterdienst' }))).toBeNull();
    expect(healthLevelsOf(sky())).toBeNull();
  });

  it('say the UV index with its band and the heat stress, by day, and where they are from', () => {
    const shown = levelsDetails(LEVELS);
    const rows = [...shown.querySelectorAll('dt')].map((dt) => `${dt.textContent}: ${dt.nextSibling.textContent}`);
    expect(rows).toEqual(['UV index: Today 7 (high) · Tomorrow 8 (very high)', 'Heat stress: Today strong']);
    expect(shown.querySelector('.hd-wxalert__meta').textContent).toContain('Deutscher Wetterdienst');
    expect(shown.querySelector('.hd-wxalert__meta').textContent).toContain('Berlin');
    // A heat word the screens do not know is left out, not shown raw.
    const odd = levelsDetails({ ...LEVELS, uv: null, heat: { today: 'boiling', tomorrow: 'low', near: 'Berlin' } });
    expect(odd.querySelector('dd').textContent).toBe('Tomorrow low');
  });

  it('have a section of their own in the window\u2019s weather sheet and the weather entity\u2019s sheet', () => {
    const sheet = weatherSheet('weather.homeframe', () => ({ daily: [], hourly: [] }), () => '');
    const part = sheet.sections[3];
    sheet.paint({ 'weather.homeframe': sky() });
    expect(part.hidden).toBe(true);
    sheet.paint({ 'weather.homeframe': levelSky(LEVELS) });
    expect(part.hidden).toBe(false);
    expect(part.querySelector('.hd-win__section-title').textContent).toBe('UV and heat');
    openEntityDetail('weather.homeframe', {
      states: { 'weather.homeframe': levelSky(LEVELS) },
      api: {
        getHistory: vi.fn().mockResolvedValue({ history: [] }),
        getLogbook: vi.fn().mockResolvedValue({ entries: [] }),
      },
      callService: vi.fn().mockResolvedValue({}),
      notify: vi.fn(),
    });
    const official = document.querySelector('.hd-entity__official');
    expect(official.querySelector('.hd-wxlevels').textContent).toContain('Today 7 (high)');
    expect([...document.querySelectorAll('.hd-attrs__key')].map((n) => n.textContent.toLowerCase())).not.toContain('health levels');
  });
});
