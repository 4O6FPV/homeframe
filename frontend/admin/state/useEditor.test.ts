/**
 * Editor state — FR-B-1.
 *
 * "Each operation works and serializes to dashboard JSON; undo reverts the
 *  last op." A window board's editor edits its settings; the window's own
 *  tiles are picked in Rooms.
 */

import { act, renderHook } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { useEditor } from './useEditor';
import type { Dashboard } from '../types';

function dashboard(name = 'Kitchen'): Dashboard {
  return {
    id: 'kitchen-window',
    name,
    profile_id: 'pi-15in-1080p',
    type: 'standard',
    background: { kind: 'solid', value: '', blur: 0, dim: 0 },
    pages: [
      {
        id: 'home',
        name: 'Home',
        layout: 'grid',
        grid_columns: 1,
        grid_rows: 1,
        widgets: [
          {
            id: 'window',
            type: 'window',
            x: 0,
            y: 0,
            w: 1,
            h: 1,
            z: 0,
            config: { tiles: [{ kind: 'light', entity: 'light.kitchen_main' }] },
            actions: {},
            visibility: [],
          },
        ],
      },
    ],
    version: 1,
    revision: 0,
    updated_at: '2026-01-01T00:00:00Z',
    schema_version: 1,
  };
}

const setup = (initial = dashboard()) => renderHook(() => useEditor(initial));

describe('undo / redo', () => {
  it('undo reverts the last edit', () => {
    const { result } = setup();
    act(() => result.current.setMeta({ name: 'Galley' }));
    expect(result.current.dashboard.name).toBe('Galley');
    expect(result.current.dirty).toBe(true);

    act(() => result.current.undo());
    expect(result.current.dashboard.name).toBe('Kitchen');
  });

  it('redo reapplies it', () => {
    const { result } = setup();
    act(() => result.current.setMeta({ name: 'Galley' }));
    act(() => result.current.undo());
    act(() => result.current.redo());
    expect(result.current.dashboard.name).toBe('Galley');
  });

  it('unwinds a whole sequence in order', () => {
    const { result } = setup();
    act(() => result.current.setMeta({ name: 'Galley' }));
    act(() => result.current.setMeta({ theme: 'dark' }));
    act(() => result.current.setMeta({ profile_id: 'iphone' }));

    act(() => result.current.undo());
    expect(result.current.dashboard.profile_id).toBe('pi-15in-1080p');
    act(() => result.current.undo());
    expect(result.current.dashboard.theme).toBeUndefined();
    act(() => result.current.undo());
    expect(result.current.dashboard.name).toBe('Kitchen');
  });

  it('a new edit after undo discards the redo branch', () => {
    const { result } = setup();
    act(() => result.current.setMeta({ name: 'Galley' }));
    act(() => result.current.undo());
    expect(result.current.canRedo).toBe(true);

    act(() => result.current.setMeta({ name: 'Scullery' }));
    expect(result.current.canRedo).toBe(false);
  });

  it('undo at the beginning is a no-op, not a crash', () => {
    const { result } = setup();
    act(() => result.current.undo());
    act(() => result.current.redo());
    expect(result.current.dashboard.name).toBe('Kitchen');
  });

  it('snapshots are independent — mutating after undo cannot corrupt history', () => {
    // The reason the stack holds documents rather than inverse operations.
    const { result } = setup();
    act(() => result.current.setMeta({ phases: ['day'] }));
    act(() => result.current.undo());
    act(() =>
      result.current.commit((draft) => {
        draft.phases?.push('night');
        return draft;
      }),
    );
    act(() => result.current.undo());
    expect(result.current.dashboard.phases).toBeUndefined();
    expect(result.current.dashboard.pages[0]!.widgets[0]!.type).toBe('window');
  });
});

describe('document lifecycle', () => {
  it('markSaved clears the dirty flag', () => {
    const { result } = setup();
    act(() => result.current.setMeta({ name: 'Galley' }));
    expect(result.current.dirty).toBe(true);

    act(() => result.current.markSaved(result.current.dashboard));
    expect(result.current.dirty).toBe(false);
  });

  it('replaceDocument clears history — a rollback is not undoable', () => {
    const { result } = setup();
    act(() => result.current.setMeta({ name: 'Galley' }));
    act(() => result.current.replaceDocument(dashboard('Rolled back')));

    expect(result.current.canUndo).toBe(false);
    expect(result.current.dashboard.name).toBe('Rolled back');
  });

  it('setMeta changes the profile, which is undoable', () => {
    const { result } = setup();
    act(() => result.current.setMeta({ profile_id: 'iphone' }));
    expect(result.current.dashboard.profile_id).toBe('iphone');

    act(() => result.current.undo());
    expect(result.current.dashboard.profile_id).toBe('pi-15in-1080p');
  });

  it('leaves the window itself alone: its tiles are picked in Rooms', () => {
    const { result } = setup();
    act(() => result.current.setMeta({ name: 'Galley', theme: 'dark' }));
    expect(result.current.dashboard.pages).toEqual(dashboard().pages);
  });
});
