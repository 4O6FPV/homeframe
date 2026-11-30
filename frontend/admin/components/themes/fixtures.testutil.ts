/** Tests: a small theme library as /api/themes serves it. */

import type { ThemeAssignments, ThemeDetail, ThemeFile, ThemeSummary } from '../../api';

const swatch = { paper: '#eeeeee', card: '#ffffff', ink: '#111111', accent: '#c97a10' };
const notes = { line: '', signature: '', tv: '', phone: '', low: '' };

export function summary(over: Partial<ThemeSummary> & { id: string; name: string }): ThemeSummary {
  return {
    description: `${over.name}, described.`, shipped: true, from: null,
    swatch: { day: swatch, evening: swatch, night: swatch, resting: swatch },
    attrs: { world: over.id }, notes: { ...notes, line: `${over.name} in a line.` },
    ...over,
  };
}

export const THEMES: ThemeSummary[] = [
  summary({ id: 'artifact', name: 'Artifact' }),
  summary({ id: 'linen', name: 'Linen' }),
  summary({ id: 'linen-custom', name: 'Linen (custom)', shipped: false, from: 'linen' }),
];

export function assignments(over: Partial<ThemeAssignments> = {}): ThemeAssignments {
  return { house: 'artifact', rooms: {}, screens: {}, can_revert: [], ...over };
}

const hues = { light: 'oklch(55% 0.12 75)', cover: 'oklch(52% 0.15 290)', presence: 'oklch(52% 0.09 175)', camera: 'oklch(52% 0.15 30)', climate: 'oklch(55% 0.14 45)', media: 'oklch(52% 0.14 260)' };
const stage = {
  paper: 'oklch(91% 0.014 82)', card: 'oklch(97% 0.008 85)', ink: 'oklch(25% 0.025 55)', dim: 'oklch(46% 0.025 55)',
  accent: 'oklch(47% 0.08 235)', on_accent: 'oklch(97% 0.008 85)', alert: 'oklch(48% 0.14 28)', ok: 'oklch(47% 0.08 155)', hues,
};

export function themeFile(id: string, name: string): ThemeFile {
  return {
    id, name, description: '',
    tokens: {
      type: { body: 'plus-jakarta-sans', display: 'plus-jakarta-sans', display_weight: 300, display_tracking: -0.04 },
      density: 'comfortable', radius: { tile: 12 }, motion: 'calm',
      switches: { tile_tint: 0, border_width: 1, type_scale: 1, value_text: 'hue', icon_disc: true },
      stages: { day: { ...stage }, evening: { ...stage }, night: { ...stage, paper: 'oklch(14% 0.014 60)' }, resting: { ...stage } },
    },
    variants: { chrome: 'outlined', surface: 'solid', window: 'theme' },
  };
}

export const PASS = { ok: true, pairs: [{ stage: 'day' as const, name: 'Ink on paper', token: 'ink', ratio: 11.9, need: 7, ok: true, warn: false }] };
export const FAIL = {
  ok: false,
  pairs: [
    { stage: 'day' as const, name: 'Ink on paper', token: 'ink', ratio: 11.9, need: 7, ok: true, warn: false },
    { stage: 'day' as const, name: 'Accent as text', token: 'accent_text', ratio: 3.9, need: 4.5, ok: false, warn: false },
  ],
};

export function detail(id: string, name: string, over: Partial<ThemeDetail> = {}): ThemeDetail {
  const shipped = !id.endsWith('-custom');
  return {
    theme: themeFile(id, name), shipped,
    origin: shipped ? null : { kind: 'fork', from: 'linen', original_changed: false, original_name: 'Linen' },
    contrast: PASS,
    compiled: { id, name, attrs: { world: id }, base: {}, stages: { day: {}, evening: {}, night: {}, resting: {} } },
    ...over,
  };
}
