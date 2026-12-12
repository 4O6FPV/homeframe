/**
 * Editor state — FR-B-1 ("undo/redo").
 *
 * A window board's settings: its name, profile, theme and the Appearance
 * sheet. What the window shows — its tiles, scenes and speakers — is picked
 * per room (Rooms → Window, api/window.py), and the grid-board builder this
 * hook used to drive is retired with the grid boards themselves.
 *
 * The undo stack holds whole dashboard documents rather than inverse
 * operations. Documents here are small and snapshotting removes an entire
 * category of bug: with inverse operations, every new editing action needs a
 * correct inverse, and the one that is subtly wrong corrupts the document only
 * after a specific sequence. A snapshot cannot be subtly wrong.
 *
 * `commit` is the only way to change the document, so nothing can mutate state
 * without becoming undoable.
 */

import { useCallback, useRef, useState } from 'react';
import type { Dashboard } from '../types';

/** Deep enough history to undo a bad afternoon, bounded so it cannot grow forever. */
const MAX_HISTORY = 100;

export function useEditor(initial: Dashboard) {
  const [dashboard, setDashboard] = useState<Dashboard>(initial);
  const [dirty, setDirty] = useState(false);

  const undoStack = useRef<Dashboard[]>([]);
  const redoStack = useRef<Dashboard[]>([]);
  // Bumped on undo/redo so components depending on history re-render.
  const [historyTick, setHistoryTick] = useState(0);

  /** The single mutation entry point. Every change passes through here. */
  const commit = useCallback(
    (mutate: (draft: Dashboard) => Dashboard, { undoable = true } = {}) => {
      setDashboard((current) => {
        const next = mutate(structuredClone(current));
        if (undoable) {
          undoStack.current.push(current);
          if (undoStack.current.length > MAX_HISTORY) undoStack.current.shift();
          redoStack.current.length = 0;
        }
        return next;
      });
      setDirty(true);
      setHistoryTick((tick) => tick + 1);
    },
    [],
  );

  const undo = useCallback(() => {
    setDashboard((current) => {
      const previous = undoStack.current.pop();
      if (!previous) return current;
      redoStack.current.push(current);
      return previous;
    });
    setDirty(true);
    setHistoryTick((tick) => tick + 1);
  }, []);

  const redo = useCallback(() => {
    setDashboard((current) => {
      const next = redoStack.current.pop();
      if (!next) return current;
      undoStack.current.push(current);
      return next;
    });
    setDirty(true);
    setHistoryTick((tick) => tick + 1);
  }, []);

  const canUndo = undoStack.current.length > 0;
  const canRedo = redoStack.current.length > 0;

  /**
   * The board's facts — everything the Appearance sheet edits.
   *
   * The list used to stop at `ambient`, and the omissions were not cosmetic:
   * `phases` is the gate on the entire night tier, `ambient_light_entity` is
   * the phase's second input, and the three dock fields are the only per-board
   * say over the now-playing bar. None of them could be written, so none of
   * them could be authored, so a schema that had been complete for months was
   * unreachable from the only place a person edits a board. They survived a
   * round trip at all by `structuredClone` accident — the draft carried fields
   * this function could not name — which is exactly the kind of accident that
   * stops working the first time somebody rebuilds the record field by field.
   */
  const setMeta = useCallback(
    (patch: Partial<
      Pick<
        Dashboard,
        | 'custom_tiles'
        | 'name'
        | 'profile_id'
        | 'type'
        | 'theme'
        | 'background'
        | 'night_mode'
        | 'phases'
        | 'ambient_light_entity'
        | 'chrome'
        | 'ambient'
        | 'dock_enabled'
        | 'dock_while_paused'
        | 'calendar_edits'
        | 'calendar_hidden'
        | 'dock_players'
        | 'presence_rules'
        | 'arrange'
      >
    >) => {
      commit((draft) => Object.assign(draft, patch));
    },
    [commit],
  );

  // The document as it stands, for markSaved to compare against what was sent.
  const latest = useRef(dashboard);
  latest.current = dashboard;

  /**
   * Called after a successful save so the dirty flag reflects reality.
   *
   * `sent` is the document the save carried. If it is still the one on screen,
   * the server's copy replaces it and nothing is unsaved. If somebody kept
   * typing while the save was in flight, their edits stay — only the revision
   * moves on, so the next save is not a 409 against itself — and it is still
   * dirty, because those edits are not saved yet.
   */
  const markSaved = useCallback((saved: Dashboard, sent?: Dashboard) => {
    if (sent === undefined || latest.current === sent) {
      setDashboard(saved);
      setDirty(false);
      return;
    }
    setDashboard((current) => ({ ...current, revision: saved.revision, version: saved.version }));
  }, []);

  const replaceDocument = useCallback((next: Dashboard) => {
    undoStack.current.length = 0;
    redoStack.current.length = 0;
    setDashboard(next);
    setDirty(false);
  }, []);

  return {
    dashboard,
    dirty,
    historyTick,

    commit,
    undo,
    redo,
    canUndo,
    canRedo,

    setMeta,
    markSaved,
    replaceDocument,
  };
}

export type Editor = ReturnType<typeof useEditor>;
