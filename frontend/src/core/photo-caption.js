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

/**
 * "Mia · March 2024" for a child's drawing (#240, backend pictures/drawings.py:
 * `{ by, month: "2024-03" }`); the name alone without a month, '' for no drawing.
 */
export function drawingText(drawing, locale = formatLocale()) {
  const by = typeof drawing?.by === 'string' ? drawing.by.trim() : '';
  if (!by) return '';
  const month = /^(\d{4})-(\d{2})$/.exec(drawing.month ?? '');
  if (!month) return by;
  const at = new Date(Number(month[1]), Number(month[2]) - 1, 15, 12);
  return `${by} · ${at.toLocaleDateString(locale, { year: 'numeric', month: 'long' })}`;
}

/**
 * Whose drawing, the memory and the caption as one line, each alone when the
 * others are missing. A drawing says its own month, so it takes no caption.
 */
export function photoLine(memory, info, locale = formatLocale(), drawing = null) {
  const whose = drawingText(drawing, locale);
  return [whose, memoryText(memory), whose ? '' : captionText(info, locale)].filter(Boolean).join(' · ');
}
