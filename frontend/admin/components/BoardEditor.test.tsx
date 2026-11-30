/**
 * The board editor's frame: what the screens show, or this board's saved
 * draft for this tab only (the runtime's `?draft=1`), reloaded after a save.
 */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import type { Dashboard } from '../types';

vi.mock('../api', () => {
  class MockApiError extends Error {
    constructor(message: string, readonly status: number, readonly detail?: unknown) { super(message); }
  }
  return {
    ApiError: MockApiError,
    // What the frame test reads; anything else the editor's settings ask
    // for stays pending, as a slow server would.
    api: new Proxy({
      saveDashboard: vi.fn(async (board: Dashboard) => ({ ...board, revision: (board.revision ?? 0) + 1 })),
      getDashboard: vi.fn(),
      listVersions: vi.fn(async () => ({ versions: [] })),
      listAlerts: vi.fn(async () => ({ alerts: [] })),
      publishDashboard: vi.fn(),
      rollback: vi.fn(),
      validate: vi.fn(),
      listPeople: vi.fn(async () => ({ people: [] })),
      searchEntities: vi.fn(async () => ({ entities: [], total: 0 })),
      listAreas: vi.fn(async () => ({ areas: [] })),
      listDomains: vi.fn(async () => ({ domains: [] })),
      listHaGroups: vi.fn(async () => ({ groups: {} })),
      listDashboards: vi.fn(async () => ({ dashboards: [] })),
      listRooms: vi.fn(async () => ({ rooms: [] })),
    } as Record<string, unknown>, {
      get: (target, key: string) => target[key] ?? (() => new Promise(() => undefined)),
    }),
  };
});

import { BoardEditor } from './BoardEditor';

const BOARD = {
  id: 'kitchen', name: 'Kitchen board', profile_id: 'p', revision: 1, version: 1,
  pages: [{ id: 'home', name: 'Home', layout: 'grid', grid_columns: 1, grid_rows: 1, widgets: [] }],
} as unknown as Dashboard;

describe('the board editor frame', () => {
  it('shows the screens’ board, or the saved draft for this tab only', async () => {
    render(<BoardEditor initial={BOARD} profiles={[]} onClose={() => undefined} />);
    const live = screen.getByTitle('Kitchen board, as the screens show it now');
    expect(live.getAttribute('src')).toBe('/dashboards/kitchen?phase=day');
    fireEvent.click(screen.getByRole('button', { name: 'Your draft' }));
    const draft = screen.getByTitle('Kitchen board, your saved draft');
    expect(draft.getAttribute('src')).toBe('/dashboards/kitchen?phase=day&draft=1');
    expect(screen.getByText('Your draft, here only. No screen shows it until you publish.')).toBeTruthy();
  });

  it('reloads the draft frame after a save', async () => {
    render(<BoardEditor initial={BOARD} profiles={[]} onClose={() => undefined} />);
    fireEvent.click(screen.getByRole('button', { name: 'Your draft' }));
    const before = screen.getByTitle('Kitchen board, your saved draft');
    fireEvent.keyDown(window, { key: 's', metaKey: true });
    fireEvent.keyDown(window, { key: 's', ctrlKey: true });
    await waitFor(() => expect(screen.getByTitle('Kitchen board, your saved draft')).not.toBe(before));
  });
});
