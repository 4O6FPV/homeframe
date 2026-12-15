/**
 * Official weather alerts (#62): what the server read for the house's place
 * (backend standalone/weather_alerts.py: the US National Weather Service;
 * standalone/eu_alerts.py: DWD and MeteoAlarm, #240; standalone/ha_alerts.py:
 * Home Assistant) and put on the weather entity as `attributes.alerts`, most
 * severe first.
 * A screen never asks the service itself.
 *
 * The alert's own words (event, headline, description, instruction) are the
 * service's, shown as given, always as text. Homeframe's words are the
 * severity, "until" and the count.
 */

import { NAME, el, icon } from './dom.js';
import { isolate, shortTime } from './format.js';
import { formatLocale, t } from './i18n.js';
import { ICONS } from './icons.js';

const SEVERITIES = ['extreme', 'severe', 'moderate', 'minor'];

/** The alerts in effect on a weather state; one that has ended since it was read is left out. */
export function alertsOf(state, now = Date.now()) {
  const list = state?.attributes?.alerts;
  return Array.isArray(list) ? list.filter((a) => a && !(a.until && new Date(a.until) <= now)) : [];
}

/**
 * The alerts for a face that has no weather tile (the phone, a Frame, the
 * resting wall): on the weather entity it names, else on the first weather
 * entity in view that carries any.
 */
export function alertsIn(states, weatherId = null, now = Date.now()) {
  const named = weatherId ? alertsOf(states?.[weatherId], now) : [];
  if (named.length) return named;
  for (const id of Object.keys(states ?? {}).filter((key) => key.startsWith('weather.')).sort()) {
    const found = alertsOf(states[id], now);
    if (found.length) return found;
  }
  return [];
}

/** "Severe · until 2 PM" (another day: "until Fri 2 PM"), with what is known. */
function facts(alert, now = new Date()) {
  const at = alert.until ? new Date(alert.until) : null;
  const day = at && at.toDateString() !== now.toDateString()
    ? `${at.toLocaleDateString(formatLocale(), { weekday: 'short' })} ` : '';
  return [
    SEVERITIES.includes(alert.severity) ? t(`weather.alert.${alert.severity}`) : '',
    at && !Number.isNaN(at.getTime()) ? t('weather.alert.until', { when: isolate(`${day}${shortTime(at)}`) }) : '',
  ];
}

/** "Winter Storm Warning · Severe · until 2 PM · +1 more"; '' with no alert. */
export function alertLine(alerts, now = new Date()) {
  const [lead] = alerts ?? [];
  if (!lead) return '';
  return [
    isolate(lead.event || lead.headline),
    ...facts(lead, now),
    alerts.length > 1 ? t('weather.alert.more', { count: alerts.length - 1 }) : '',
  ].filter(Boolean).join(' · ');
}

/** The banner on a weather tile: the first alert in a line; null with none. */
export function alertBanner(alerts) {
  if (!alerts?.length) return null;
  return el('div', {
    class: ['hd-wxalert', `is-${alerts[0].severity}`],
    attrs: { role: 'status' },
    children: [icon(ICONS.alert), el('span', { text: alertLine(alerts) })],
  });
}

/** Every alert in full, for a sheet: headline, severity and until, who sent it, what it says, what to do. */
export function alertDetails(alerts) {
  return el('div', {
    class: 'hd-wxalert__list',
    children: (alerts ?? []).map((alert) => el('article', {
      class: ['hd-wxalert__full', `is-${alert.severity}`],
      children: [
        el('h3', { text: alert.headline || alert.event, attrs: { ...NAME } }),
        el('p', { class: 'hd-wxalert__meta', text: [...facts(alert), isolate(alert.sender)].filter(Boolean).join(' · ') }),
        alert.description ? el('p', { text: alert.description, attrs: { ...NAME } }) : null,
        alert.instruction ? el('h4', { text: t('weather.alert.instruction') }) : null,
        alert.instruction ? el('p', { text: alert.instruction, attrs: { ...NAME } }) : null,
      ],
    })),
  });
}

/** DWD's UV index bands (the WHO's), highest first. */
const UV_BANDS = [[11, 'extreme'], [8, 'veryHigh'], [6, 'high'], [3, 'moderate'], [0, 'low']];
const HEAT_LEVELS = ['none', 'low', 'moderate', 'strong', 'extreme'];

/**
 * DWD's UV index and heat stress near the house (#240, backend
 * standalone/eu_alerts.py `Levels`), on the weather entity as
 * `attributes.health_levels` when the household turned DWD on; null without.
 */
export function healthLevelsOf(state) {
  const levels = state?.attributes?.health_levels;
  return levels && (levels.uv || levels.heat) ? levels : null;
}

function uvValue(value) {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '';
  const [, band] = UV_BANDS.find(([floor]) => value >= floor) ?? UV_BANDS[UV_BANDS.length - 1];
  return t('weather.levels.uvValue', { value, band: t(`weather.levels.uvBand.${band}`) });
}

function heatValue(value) {
  return HEAT_LEVELS.includes(value) ? t(`weather.levels.heatLevel.${value}`) : '';
}

/** "Today 7 (high) · Tomorrow 8 (very high)", with what is known. */
function days(item, word) {
  return [
    word(item?.today) ? t('weather.levels.today', { value: word(item.today) }) : '',
    word(item?.tomorrow) ? t('weather.levels.tomorrow', { value: word(item.tomorrow) }) : '',
  ].filter(Boolean).join(' · ');
}

/** The UV index and heat stress, for the weather sheet: a row each, and where they are from. */
export function levelsDetails(levels) {
  const rows = [
    [t('weather.levels.uv'), days(levels?.uv, uvValue)],
    [t('weather.levels.heat'), days(levels?.heat, heatValue)],
  ].filter(([, value]) => value);
  const near = levels?.uv?.near || levels?.heat?.near || '';
  return el('div', {
    class: 'hd-wxlevels',
    children: [
      el('dl', {
        children: rows.flatMap(([label, value]) => [el('dt', { text: label }), el('dd', { text: value })]),
      }),
      el('p', {
        class: 'hd-wxalert__meta',
        text: near
          ? t('weather.levels.source', { sender: isolate(levels.sender || ''), near: isolate(near) })
          : isolate(levels?.sender || ''),
      }),
    ],
  });
}

/**
 * The alerts by themselves in a sheet (pages/window-open.js `openBuilt`), for
 * a face with no weather sheet of its own (the phone's alert line, #240).
 * `find(states)` gives the alerts in effect; with none left it says so.
 */
export function alertsSheet(find) {
  const body = el('div');
  let last = null;
  const paint = (states) => {
    const alerts = find(states) ?? [];
    const key = JSON.stringify(alerts);
    if (key === last) return;
    last = key;
    body.replaceChildren(alerts.length
      ? alertDetails(alerts)
      : el('p', { text: t('weather.alert.none') }));
  };
  return { title: t('weather.alert.title'), icon: 'alert', wide: true, sections: [body], paint };
}
