/**
 * The theme library and who wears what, read once per page and again after
 * every change; and the one way a theme is applied, so every place that
 * applies one offers the same Undo.
 */

import { useCallback, useEffect, useState } from 'react';

import { api, type ApiError, type ThemeAssignments, type ThemeScope, type ThemeSummary } from '../../api';
import { showUndo } from '../ui/UndoToast';

export interface ThemeLibrary {
  themes: ThemeSummary[];
  assignments: ThemeAssignments;
}

export function useThemes(): {
  library: ThemeLibrary | null;
  error: string | null;
  refresh: () => Promise<void>;
  setLibrary: (next: ThemeLibrary) => void;
} {
  const [library, setLibrary] = useState<ThemeLibrary | null>(null);
  const [error, setError] = useState<string | null>(null);
  const refresh = useCallback(async () => {
    try {
      setLibrary(await api.listThemes());
      setError(null);
    } catch (cause) {
      setError((cause as ApiError).message || 'Could not read the themes.');
    }
  }, []);
  useEffect(() => { void refresh(); }, [refresh]);
  return { library, error, refresh, setLibrary };
}

export const themeName = (themes: ThemeSummary[] | undefined, id: string | null | undefined): string =>
  (id && themes?.find((theme) => theme.id === id)?.name) || 'the house theme';

/** The latest change one click can put back, for this house, room or screen. */
export function revertible(assignments: ThemeAssignments | undefined, scope: ThemeScope, target: string | null) {
  const mine = (assignments?.can_revert ?? []).filter((entry) => entry.scope === scope && (entry.target ?? null) === target);
  return mine.length ? mine[mine.length - 1]! : null;
}

/**
 * Apply `theme` (null: follow the room or house) and say so, with Undo for
 * ten seconds; after that the page's own "Back to …" button stays for 30 days.
 */
export async function applyTheme({ scope, target, theme, said, onChanged }: {
  scope: ThemeScope;
  target: string | null;
  theme: string | null;
  said: string;
  onChanged: (next: ThemeAssignments) => void;
}): Promise<ThemeAssignments> {
  const next = await api.assignTheme(scope, target, theme);
  onChanged(next);
  showUndo(said, async () => {
    onChanged(await api.revertThemeAssignment(scope, target));
  });
  return next;
}

/** Which theme a screen wears, and from where: its own, its room's, or the house's. */
export function wornBy(assignments: ThemeAssignments, screenId: string | null, roomId: string | null): { theme: string; from: 'screen' | 'room' | 'house' } {
  if (screenId && assignments.screens[screenId]) return { theme: assignments.screens[screenId]!, from: 'screen' };
  if (roomId && assignments.rooms[roomId]) return { theme: assignments.rooms[roomId]!, from: 'room' };
  return { theme: assignments.house, from: 'house' };
}

/** A screen a theme can be worn by: its key among the assignments, its name, its room. */
export interface ThemeTarget {
  /** The panel's id, or a TV's "tv:<id>" (the server's themes/store.py tv_screen). */
  id: string;
  name: string;
  room_id: string | null;
  kind: 'panel' | 'tv';
}

/** The key a TV wears its own theme under (themes/store.py tv_screen). */
export const tvTarget = (tvId: string): string => `tv:${tvId}`;

/**
 * The screens that wear a theme, from the house's status list: the panels by
 * id and the TVs by "tv:<id>" (a TV and a panel may share an id). E-ink
 * displays wear their room's or the house's theme and are not listed.
 */
export function themeTargets(screens: Array<{ id: string; source: string; name: string; room_id: string | null }>): ThemeTarget[] {
  const out: ThemeTarget[] = [];
  for (const screen of screens) {
    if (screen.source === 'panel') out.push({ id: screen.id, name: screen.name, room_id: screen.room_id, kind: 'panel' });
    else if (screen.source === 'tv') {
      const name = /\btv\b/i.test(screen.name) ? screen.name : `${screen.name} TV`;
      out.push({ id: tvTarget(screen.id), name, room_id: screen.room_id, kind: 'tv' });
    }
  }
  return out;
}
