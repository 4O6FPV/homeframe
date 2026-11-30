/**
 * Admin API: themes (backend api/themes.py). The library, Customise (fork),
 * edit, revert to the original, and who wears what. Writes carry the CSRF
 * header through `request`.
 */

import { request } from './http';

export type ThemeStage = 'day' | 'evening' | 'night' | 'resting';
export const THEME_STAGES: ThemeStage[] = ['day', 'evening', 'night', 'resting'];
export type ThemeScope = 'house' | 'room' | 'screen';

export interface ThemeSwatch { paper: string; card: string; ink: string; accent: string }

export interface ThemeNotes { line: string; signature: string; tv: string; phone: string; low: string }

/** One row of the library. */
export interface ThemeSummary {
  id: string;
  name: string;
  description: string;
  shipped: boolean;
  /** The shipped theme a custom one was made from. */
  from: string | null;
  swatch: Record<ThemeStage, ThemeSwatch>;
  attrs: Record<string, string>;
  /** What a TV takes of it: its Frame arrangement, and whether it keeps the TV's photo. */
  tv?: { layout: ThemeTvLayout; window: 'photos' | 'theme'; look?: 'theme' | 'app' };
  notes: ThemeNotes;
}

export type ThemeTvLayout = 'grid' | 'hero' | 'dense' | 'shelf' | 'roomy';

export interface ThemeAssignments {
  house: string;
  rooms: Record<string, string>;
  screens: Record<string, string>;
  /** What one click puts back, per house, room or screen (kept 30 days). */
  can_revert: Array<{ scope: ThemeScope; target: string | null; previous: string | null; at: number }>;
}

export interface ContrastPair {
  stage: ThemeStage;
  name: string;
  token: string;
  ratio: number;
  need: number;
  ok: boolean;
  warn: boolean;
}
export interface ContrastReport { ok: boolean; pairs: ContrastPair[] }

/** A compiled theme: what a screen is sent (backend themes/derive.py). */
export interface CompiledTheme {
  id: string;
  name: string;
  attrs: Record<string, string>;
  base: Record<string, string>;
  stages: Record<ThemeStage, Record<string, string>>;
  [key: string]: unknown;
}

export interface Hues { light: string; cover: string; presence: string; camera: string; climate: string; media: string }

export interface StageTokens {
  paper: string; card: string; ink: string; dim: string; accent: string; on_accent: string;
  accent_text?: string; alert: string; ok: string; hues: Hues;
  [key: string]: string | Hues | undefined;
}

/** The theme file, homeframe-theme/v1 (backend themes/schema.py). */
export interface ThemeFile {
  $schema?: string;
  kind?: 'homeframe-theme';
  version?: 1;
  id: string;
  name: string;
  description?: string;
  author?: string;
  license?: string;
  min_homeframe?: string;
  tokens: {
    type: { body: string; display: string; display_weight: number; display_tracking: number; body_weight?: number };
    density: 'compact' | 'comfortable' | 'spacious';
    radius: { tile: number; ladder?: number[] };
    motion: 'calm' | 'snappy' | 'minimal';
    switches: { tile_tint: number; border_width: number; type_scale: number; value_text: 'hue' | 'dim' | 'ink'; icon_disc: boolean };
    stages: Record<ThemeStage, StageTokens>;
    seasons?: unknown;
  };
  variants: Record<string, string | boolean>;
  devices?: unknown;
  photo?: string | null;
  notes?: Partial<ThemeNotes>;
}

export interface ThemeDetail {
  theme: ThemeFile;
  shipped: boolean;
  origin: null | { kind: string; from: string | null; original_changed: boolean; original_name: string | null };
  contrast: ContrastReport;
  compiled: CompiledTheme;
  revision?: number;
}

export interface ContrastMove { stage: ThemeStage; token: string; before: string; after: string }

const id = (themeId: string) => encodeURIComponent(themeId);

export const themesApi = {
  listThemes: () => request<{ themes: ThemeSummary[]; assignments: ThemeAssignments }>('GET', '/api/themes'),
  getTheme: (themeId: string) => request<ThemeDetail>('GET', `/api/themes/${id(themeId)}`),
  compareTheme: (themeId: string) =>
    request<{ changes: Array<{ path: string; original: unknown; custom: unknown }> }>('GET', `/api/themes/${id(themeId)}/compare`),
  forkTheme: (themeId: string, name?: string) =>
    request<ThemeDetail>('POST', `/api/themes/${id(themeId)}/fork`, name ? { name } : {}),
  saveTheme: (theme: ThemeFile) =>
    request<ThemeDetail & { panels_reloaded: number }>('PUT', `/api/themes/${id(theme.id)}`, theme),
  revertThemeToOriginal: (themeId: string) =>
    request<ThemeDetail & { panels_reloaded: number }>('POST', `/api/themes/${id(themeId)}/revert`),
  deleteTheme: (themeId: string) => request<{ deleted: string }>('DELETE', `/api/themes/${id(themeId)}`),
  checkTheme: (theme: ThemeFile) =>
    request<{ contrast: ContrastReport; compiled: CompiledTheme }>('POST', '/api/themes/check', theme),
  fixThemeContrast: (theme: ThemeFile) =>
    request<{ theme: ThemeFile; moves: ContrastMove[]; contrast: ContrastReport }>('POST', '/api/themes/fix-contrast', theme),
  assignTheme: (scope: ThemeScope, target: string | null, theme: string | null) =>
    request<ThemeAssignments & { panels_reloaded: number }>('PUT', '/api/themes/assignments', { scope, target, theme }),
  revertThemeAssignment: (scope: ThemeScope, target: string | null) =>
    request<ThemeAssignments & { panels_reloaded: number }>('POST', '/api/themes/assignments/revert', { scope, target }),
};
