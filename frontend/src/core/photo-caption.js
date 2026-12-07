/**
 * What a photo says about itself on a Frame or a resting wall (#122): that it
 * is one of today's memories (backend pictures/rules.py: taken on this day in
 * an earlier year, or of somebody whose birthday it is), and, when the screen
 * asks for captions, when and where it was taken (backend api/frames.py).
 */

import { formatLocale, t } from './i18n.js';

/** "On this day · 2021", "This week in 2021", "Sam's birthday"; '' for no memory. */
export function memoryText(memory) {
  if (!memory || typeof memory !== 'object') return '';
  if (memory.kind === 'birthday' && memory.name) return t('frame.memory.birthday', { name: String(memory.name) });
  const year = Number(memory.year);
  if (!Number.isFinite(year) || year <= 0) return '';
  // The year as it is written, never grouped ("2,021").
  if (memory.kind === 'this_day') return t('frame.memory.thisDay', { year: String(year) });
  if (memory.kind === 'this_week') return t('frame.memory.thisWeek', { year: String(year) });
  return '';
}

/** "July 4, 2024 · Portland, Oregon" from a photo's info (api/frames.py). */
export function captionText(info, locale = formatLocale()) {
  if (!info) return '';
  const parts = [];
  if (info.taken) {
    const at = new Date(`${info.taken}T12:00:00`);
    if (!Number.isNaN(at.getTime())) {
      parts.push(at.toLocaleDateString(locale, { year: 'numeric', month: 'long', day: 'numeric' }));
    }
  }
  if (info.place) parts.push(String(info.place));
  return parts.join(' · ');
}

/** The memory and the caption as one line, either alone when the other is missing. */
export function photoLine(memory, info, locale = formatLocale()) {
  return [memoryText(memory), captionText(info, locale)].filter(Boolean).join(' · ');
}
