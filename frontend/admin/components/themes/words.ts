/**
 * The words the theme pages use for a theme's parts. A theme file names its
 * tokens and axes for code (`on_accent`, `chrome`); people choose "Text on
 * the accent" and "Cards". One table, so the gallery, the editor, Compare and
 * the contrast list never name the same thing two ways.
 */

import type { ThemeStage } from '../../api/themes';
import { t } from '../../../src/core/i18n.js';

export const STAGE_WORDS: Record<ThemeStage, string> = {
  day: 'Day', evening: 'Evening', night: 'Night', resting: 'Resting',
};

/** The bundled faces (backend themes/schema.py FONTS), closed. */
export const FONTS: Array<{ value: string; label: string }> = [
  { value: 'plus-jakarta-sans', label: 'Plus Jakarta Sans' },
  { value: 'geist', label: 'Geist' },
  { value: 'geist-mono', label: 'Geist Mono' },
  { value: 'newsreader', label: 'Newsreader' },
  { value: 'atkinson-hyperlegible-next', label: 'Atkinson Hyperlegible' },
  { value: 'fredoka', label: 'Fredoka' },
  { value: 'cormorant-garamond', label: 'Cormorant Garamond' },
];

/** A stage's colors, in the order the editor lists them. */
export const COLOUR_WORDS: Record<string, string> = {
  paper: 'Background',
  card: 'Cards',
  ink: 'Text',
  dim: 'Quiet text',
  accent: 'Accent',
  on_accent: 'Text on the accent',
  accent_text: 'Accent as text',
  alert: 'Alert',
  ok: 'All clear',
  band: 'Band',
  band_ink: 'Text on the band',
  field_1: 'Background glow 1',
  field_2: 'Background glow 2',
  art_1: 'Art 1',
  art_2: 'Art 2',
  art_3: 'Art 3',
  photo_tint: 'Photo tint',
  paper_2: 'Second background',
  card_2: 'Second card',
  card_raised: 'Raised card',
  border: 'Outline',
  rule: 'Lines',
};

export const MAIN_COLOURS = ['paper', 'card', 'ink', 'dim', 'accent', 'on_accent', 'accent_text', 'alert', 'ok'] as const;

export const HUE_WORDS: Record<string, string> = {
  light: 'Lights', cover: 'Blinds', presence: 'People', camera: 'Cameras', climate: 'Heating', media: 'Music',
};

type Options = Array<{ value: string; label: string }>;
const opts = (pairs: Array<[string, string]>): Options => pairs.map(([value, label]) => ({ value, label }));

/** The closed axes (§16.4), each with its plain name and its choices. */
export const AXES: Array<{ key: string; label: string; options: Options; hint?: string }> = [
  { key: 'chrome', label: 'Cards', options: opts([['flat', 'Flat'], ['outlined', 'Outlined'], ['raised', 'Raised'], ['glass', 'Glass'], ['paper', 'Paper'], ['borderless', 'No edge']]) },
  { key: 'surface', label: 'Background', options: opts([['solid', 'Solid'], ['gradient', 'Glow'], ['texture', 'Texture'], ['photo', 'Photo'], ['ambient', 'Art']]) },
  { key: 'art', label: 'Art behind the board', options: opts([['none', 'None'], ['bloom', 'Bloom'], ['horizon', 'Horizon']]) },
  { key: 'layout', label: 'Layout', options: opts([['grid', 'Grid'], ['hero', 'One big tile'], ['dense', 'Dense'], ['shelf', 'Shelf'], ['roomy', 'Roomy']]) },
  { key: 'icons', label: 'Icons', options: opts([['line', 'Line'], ['filled', 'Filled'], ['duotone', 'Two-tone']]) },
  { key: 'icon_weight', label: 'Icon weight', options: opts([['light', 'Light'], ['regular', 'Regular'], ['bold', 'Bold']]) },
  { key: 'clock', label: 'Clock', options: opts([['numeric', 'Numbers'], ['editorial', 'Editorial'], ['analog', 'Hands'], ['instrument', 'Instrument'], ['minimal', 'Minimal']]) },
  { key: 'viz', label: 'Levels', options: opts([['bars', 'Bars'], ['rings', 'Rings'], ['numeric', 'Numbers'], ['dials', 'Dials']]) },
  { key: 'status', label: 'Status', options: opts([['pill', 'Pill'], ['dot', 'Dot'], ['underline', 'Underline'], ['field', 'Color field']]) },
  { key: 'night_face', label: 'At night', options: opts([['dimmed', 'Dimmed board'], ['clock', 'Clock'], ['photo', 'Photo'], ['ambient', 'Art']]) },
  { key: 'rest_face', label: 'At rest', options: opts([['dimmed', 'Dimmed board'], ['clock', 'Clock'], ['photo', 'Photo'], ['ambient', 'Art']]) },
  { key: 'window', label: 'Photo boards', options: opts([['photos', 'Over the photos'], ['theme', 'On the theme']]), hint: 'Whether a photo board keeps its pictures behind the tiles, or wears this theme’s own background.' },
  { key: 'sheets', label: 'Menus on photo boards', options: opts([['theme', 'In the theme’s colors'], ['window', 'Neutral glass']]), hint: 'The House menu, sheets and overlays: in this theme’s colors, or the neutral glass photo boards had before themes.' },
  { key: 'tv_look', label: 'On the TVs', options: opts([['theme', 'This theme'], ['app', 'The TV’s own look']]), hint: 'Whether the TVs wear this theme’s colors, type and focus, or keep the look the TV app had before themes.' },
];

/** The two on/off axes. */
export const AXIS_SWITCHES: Array<{ key: string; label: string }> = [
  { key: 'sparklines', label: 'Small trend lines on readings' },
  { key: 'night_framed', label: 'A frame around the night face' },
];

export const DENSITY = opts([['compact', 'Compact'], ['comfortable', 'Comfortable'], ['spacious', 'Spacious']]);
export const MOTION = opts([['calm', 'Calm'], ['snappy', 'Snappy'], ['minimal', 'Minimal']]);
export const VALUE_TEXT = opts([['hue', 'Its color'], ['dim', 'Quiet text'], ['ink', 'Text color']]);

/** "tokens.stages.night.ink" → "Night: Text". For Compare with original. */
export function changeWords(path: string): string {
  const parts = path.split('.');
  if (parts[0] === 'tokens' && parts[1] === 'stages' && parts[2]) {
    const stage = STAGE_WORDS[parts[2] as ThemeStage] ?? parts[2];
    if (parts[3] === 'hues' && parts[4]) return `${stage}: ${HUE_WORDS[parts[4]] ?? parts[4]} color`;
    return `${stage}: ${COLOUR_WORDS[parts[3] ?? ''] ?? parts[3]}`;
  }
  if (parts[0] === 'tokens' && parts[1] === 'type') {
    return ({ body: 'Body typeface', display: 'Heading typeface', display_weight: 'Heading weight', display_tracking: 'Heading spacing', body_weight: 'Body weight' } as Record<string, string>)[parts[2] ?? ''] ?? 'Type';
  }
  if (parts[0] === 'tokens' && parts[1] === 'switches') {
    return ({ tile_tint: 'Tile tint', border_width: 'Outline width', type_scale: 'Text size', value_text: 'Readings in', icon_disc: 'Icons on a disc' } as Record<string, string>)[parts[2] ?? ''] ?? 'Details';
  }
  if (parts[0] === 'tokens' && parts[1] === 'density') return 'Spacing';
  if (parts[0] === 'tokens' && parts[1] === 'radius') return 'Corners';
  if (parts[0] === 'tokens' && parts[1] === 'motion') return 'Motion';
  if (parts[0] === 'tokens' && parts[1] === 'seasons') return 'Seasons';
  if (parts[0] === 'variants') {
    return AXES.find((axis) => axis.key === parts[1])?.label ?? AXIS_SWITCHES.find((axis) => axis.key === parts[1])?.label ?? 'Structure';
  }
  if (parts[0] === 'devices') return ({ tv: 'On a TV', phone: 'On a phone', eink: 'On e-ink' } as Record<string, string>)[parts[1] ?? ''] ?? 'Devices';
  if (parts[0] === 'photo') return 'Picture';
  return 'Other';
}

/** A changed value, said plainly (a color shows as its swatch beside this). */
export function valueWords(value: unknown): string {
  if (value === undefined || value === null) return 'none';
  if (typeof value === 'boolean') return value ? 'on' : 'off';
  if (typeof value === 'string') {
    const axis = AXES.flatMap((a) => a.options).find((o) => o.value === value);
    const font = FONTS.find((f) => f.value === value);
    return font?.label ?? axis?.label ?? value;
  }
  if (typeof value === 'number') return String(value);
  return 'changed';
}

/** A contrast pair's name, in the editor's words ("Lights hue" → "Lights color"). */
export function pairWords(name: string): string {
  const hue = /^(\w+) hue$/i.exec(name);
  if (hue) return `${HUE_WORDS[hue[1]!.toLowerCase()] ?? hue[1]} color on a card`;
  const glyph = /^Glyph on the (\w+) hue$/.exec(name);
  if (glyph) return `Icon on the ${(HUE_WORDS[glyph[1]!] ?? glyph[1]!).toLowerCase()} color`;
  // Ink on photos (#100): its three pairs, a bright and a dark photograph.
  const photo = /^(Quiet ink|Ink) on a (white|black) photo$/.exec(name);
  if (photo) {
    if (photo[2] === 'black') return t('admin.themes.pair.inkOnDarkPhoto');
    return t(photo[1] === 'Ink' ? 'admin.themes.pair.inkOnBrightPhoto' : 'admin.themes.pair.quietOnBrightPhoto');
  }
  return ({
    'Ink on paper': 'Text on the background',
    'Ink on card': 'Text on a card',
    'Dim ink': 'Quiet text',
    'Accent as text': 'Accent as text',
    'Text on the accent': 'Text on the accent',
    'Alert as text': 'Alert as text',
    'OK as text': 'All clear as text',
    'Ink on a tinted tile': 'Text on a tinted tile',
    'Ink on the band': 'Text on the band',
    'Ink on glass over the photo': 'Text on glass over the photo',
    'Night ink no brighter than 70%': 'Night text no brighter than 70%',
  } as Record<string, string>)[name] ?? name;
}

/** Which color a pair's "Fix" moves, in words. */
export function tokenWords(token: string): string {
  if (token.startsWith('hues.')) return `${HUE_WORDS[token.slice(5)] ?? token.slice(5)} color`;
  return colourWords(token);
}

/** A stage color's name, by its key. */
export function colourWords(key: string): string {
  if (key === 'on_photo') return t('admin.themes.colour.onPhoto');
  return COLOUR_WORDS[key] ?? key;
}
