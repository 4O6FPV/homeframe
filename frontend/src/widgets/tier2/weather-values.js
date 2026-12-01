/**
 * The weather card's readings and labels — pure helpers shared by its face
 * and its fit plan. Split out of `tier2.js` with the weather widget.
 */

import { formatLocale } from '../../core/i18n.js';



/**
 * The room's own thermometer, as a number rather than a block.
 *
 * It used to build its own little element to sit beside the hero. The card is
 * two equal labelled columns now — the artifact's shape — so the caller
 * composes both the same way and this only has to answer "what does the room
 * say", or nothing at all where no sensor was named.
 */
export function insideReadingValue(ctx) {
  const insideId = ctx?.config?.inside_entity;
  const inside = insideId ? ctx.states?.[insideId] : null;
  const value = Number(inside?.state);
  return Number.isFinite(value) ? value : null;
}

export function formatForecastLabel(datetime, hourly) {
  if (!datetime) return '';
  const date = new Date(datetime);
  if (Number.isNaN(date.getTime())) return '';
  return hourly
    ? date.toLocaleTimeString(formatLocale(), { hour: 'numeric' })
    : date.toLocaleDateString(formatLocale(), { weekday: 'short' });
}

export function formatDegrees(value) {
  return isNumber(value) ? `${Math.round(value)}°` : '—';
}

export function isNumber(value) {
  return typeof value === 'number' && Number.isFinite(value);
}
