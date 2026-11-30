/** Admin API: sharing boards as `.homeframe` files (backend api/packages.py). */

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
  source: 'file';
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

export interface StagedPackage {
  token: string;
  summary: PackageSummary & {
    sha256: string;
    file_name: string;
    notes: string[];
    conflict: Conflict | null;
    previews: string[];
    privacy: Privacy;
  };
}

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
  exportPackage: (body: { template?: string; board?: string; name?: string; description?: string; author?: string }) =>
    request<ExportResult>('POST', '/api/packages/export', body),
  /** Checks the file on the server and holds it for the next steps; a 422 says what is wrong with it. */
  inspectPackage: (file: Blob, name: string) => requestBytes<StagedPackage>('/api/packages/inspect', file, { name }),
  packageBindings: (token: string, room: string) =>
    request<{ room: { id: string; name: string }; roles: RoleBinding[] }>('POST', staged(token, 'bindings'), { room }),
  previewPackage: (token: string, room: string, bindings: Record<string, string | null>) =>
    request<{ board_id: string; tiles: string[] }>('POST', staged(token, 'preview'), { room, bindings }),
  installPackage: (token: string, body: InstallBody) =>
    request<{ changes: string[]; conflict?: Conflict | null; template?: { id: string; name: string }; board_id?: string | null }>(
      'POST', staged(token, 'install'), body),
};
