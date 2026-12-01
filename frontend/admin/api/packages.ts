/** Admin API: sharing boards and themes as `.homeframe` files (backend api/packages.py). */

import { request, requestBytes } from './http';

/** One tile of a shared board: its kind, the role the importer fills, and whether this Homeframe has it. */
export interface PackageTile {
  widget: string;
  role: string;
  describe: string;
  optional: boolean;
  supported: boolean;
}

export interface PackageSummary {
  id: string;
  name: string;
  description: string;
  author: string;
  license: string;
  release: string;
  min_homeframe: string;
  device_classes: string[];
  tiles: PackageTile[];
  scenes: string[];
}

export interface PackageOrigin {
  /** A file the admin chose, or the community gallery (then `entry` is its id). */
  source: 'file' | 'gallery';
  entry?: string;
  file_name: string;
  sha256: string;
  release: string;
  installed_at: string;
  by: string;
}

export interface TemplateEntry extends PackageSummary {
  builtin: boolean;
  origin: PackageOrigin | null;
  /** The boards its install made that still exist. */
  boards?: string[];
  previews: string[];
}

/** The privacy preview: exactly what the file holds, what it never does, and what stayed home. */
export interface Privacy {
  included: string[];
  never: string[];
  left_out: string[];
}

export interface ExportResult {
  document: Record<string, unknown> & { id: string; name: string; description: string; author: string };
  file_name: string;
  privacy: Privacy;
}

export interface Conflict {
  id: string;
  name: string;
  builtin: boolean;
}

/** What the community gallery says about an entry it staged (backend api/gallery.py). */
export interface StagedFromGallery {
  id: string;
  title: string;
  author: string;
  license: string;
  preview: string;
  preview_alt: string;
}

export interface StagedPackage {
  token: string;
  summary: PackageSummary & {
    /** Absent from servers before themes could be shared: a board. */
    kind?: 'board';
    sha256: string;
    file_name: string;
    notes: string[];
    conflict: Conflict | null;
    previews: string[];
    privacy: Privacy;
    source?: 'file' | 'gallery';
    gallery?: StagedFromGallery;
  };
}

export interface ThemeSwatchColors { paper: string; card: string; ink: string; accent: string }

/** A theme file, checked and held for its review (backend api/packages.py `_theme_summary`). */
export interface StagedTheme {
  token: string;
  summary: {
    kind: 'theme';
    id: string;
    name: string;
    description: string;
    author: string;
    license: string;
    min_homeframe: string;
    line: string;
    swatch: Record<'day' | 'evening' | 'night' | 'resting', ThemeSwatchColors>;
    contrast: { ok: boolean; failing: string[] };
    conflict: Conflict | null;
    privacy: Privacy;
    sha256: string;
    file_name: string;
    notes: string[];
    source?: 'file' | 'gallery';
    gallery?: StagedFromGallery;
  };
}

/** Whatever a `.homeframe` file turned out to be. */
export type Staged = StagedPackage | StagedTheme;

export function isStagedTheme(staged: Staged): staged is StagedTheme {
  return staged.summary.kind === 'theme';
}

/** What Share… makes a file of. */
export type ShareKind = 'template' | 'board' | 'theme';
export type ShareLicense = 'CC0-1.0' | 'CC-BY-4.0';

export interface RoleBinding {
  role: string;
  widget: string;
  describe: string;
  optional: boolean;
  supported: boolean;
  options: { key: string; label: string }[];
  suggested: string | null;
}

export interface InstallBody {
  room?: string | null;
  bindings?: Record<string, string | null>;
  on_conflict?: 'keep_both' | 'replace' | null;
  dry_run?: boolean;
}

const staged = (token: string, what: string) => `/api/packages/staged/${encodeURIComponent(token)}/${what}`;

export const packagesApi = {
  boardTemplates: () => request<{ templates: TemplateEntry[] }>('GET', '/api/packages/templates'),
  uninstallTemplate: (id: string) =>
    request<{ sentence: string; kept_boards: string[]; undo: string[] }>(
      'DELETE', `/api/packages/templates/${encodeURIComponent(id)}`),
  exportPackage: (body: {
    template?: string; board?: string; theme?: string; name?: string; description?: string; author?: string;
    license?: ShareLicense;
  }) => request<ExportResult>('POST', '/api/packages/export', body),
  /** Checks the file on the server and holds it for the next steps; a 422 says what is wrong with it. */
  inspectPackage: (file: Blob, name: string) => requestBytes<Staged>('/api/packages/inspect', file, { name }),
  packageBindings: (token: string, room: string) =>
    request<{ room: { id: string; name: string }; roles: RoleBinding[] }>('POST', staged(token, 'bindings'), { room }),
  previewPackage: (token: string, room: string, bindings: Record<string, string | null>) =>
    request<{ board_id: string; tiles: string[] }>('POST', staged(token, 'preview'), { room, bindings }),
  installPackage: (token: string, body: InstallBody) =>
    request<{
      changes: string[]; conflict?: Conflict | null; template?: { id: string; name: string };
      theme?: { id: string; name: string }; board_id?: string | null;
    }>('POST', staged(token, 'install'), body),
};
