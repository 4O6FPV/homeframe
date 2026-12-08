/**
 * "An assistant proposed changes" (#71): the note says what would change and
 * why, a person reviews it in the draft, publishes it through the board's own
 * publish, or discards it.
 */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import type { BoardProposal } from '../api';
import type { Dashboard } from '../types';

const LIGHTS = { kind: 'light', entity: 'light.kitchen', label: 'Lights' };
const MUSIC = { kind: 'media', entity: 'media_player.kitchen', label: 'Music' };

const PROPOSAL: BoardProposal = {
  by: { key: 'Laptop assistant', via: 'mcp', client: 'test' },
  reasons: ['Music within reach while cooking'],
  created_at: '2026-01-01T10:00:00+00:00',
  updated_at: '2026-01-01T10:00:00+00:00',
  summary: {
    added: ['Music'], removed: [], moved: ['Lights'], resized: [{ tile: 'Music', size: 'l' }],
    hidden: [], shown: [], pinned: [], unpinned: [], count: 3,
  },
  outdated: false,
  in_draft: false,
  tiles: [LIGHTS, MUSIC],
  arrange: { order: ['media:media_player.kitchen', 'light'], tiles: { 'media:media_player.kitchen': { size: 'l' } } },
};

const mocks = vi.hoisted(() => ({
  getBoardProposal: vi.fn(),
  discardBoardProposal: vi.fn(async () => ({ ok: true })),
  saveDashboard: vi.fn(async (board: { revision?: number }) => ({ ...board, revision: (board.revision ?? 0) + 1 })),
  publishDashboard: vi.fn(async () => ({ ok: true, version: 2, dashboard: {} })),
}));

vi.mock('../api', () => {
  class MockApiError extends Error {
    constructor(message: string, readonly status: number, readonly detail?: unknown) { super(message); }
  }
  return {
    ApiError: MockApiError,
    // Anything else the editor's settings ask for stays pending, as a slow server would.
    api: new Proxy(mocks as Record<string, unknown>, {
      get: (target, key: string) => target[key] ?? (() => new Promise(() => undefined)),
    }),
  };
});

import { registerCatalog } from '../../src/core/i18n.js';
import adminWords from '../../src/i18n/en/admin';
import { BoardEditor } from './BoardEditor';
import { BoardProposalNote, proposalContent, withProposal } from './BoardProposal';

registerCatalog('en', adminWords);

const BOARD = {
  id: 'kitchen', name: 'Kitchen board', profile_id: 'p', revision: 1, version: 1, theme: 'auto',
  pages: [{
    id: 'home', name: 'Home', layout: 'grid', grid_columns: 1, grid_rows: 1,
    widgets: [{ id: 'window', type: 'window', x: 0, y: 0, w: 1, h: 1, config: { tiles: [LIGHTS], scenes: ['kept'] } }],
  }],
} as unknown as Dashboard;

const configOf = (board: Dashboard) => board.pages[0]?.widgets[0]?.config as { tiles: unknown[]; scenes: string[] };
const tilesOf = (board: Dashboard) => configOf(board).tiles;

beforeEach(() => {
  vi.clearAllMocks();
  mocks.getBoardProposal.mockResolvedValue({ proposal: PROPOSAL });
  vi.spyOn(window, 'confirm').mockReturnValue(true);
});

describe('an assistant’s proposal on a board (#71)', () => {
  it('puts the proposal’s tiles and arrangement on a board and leaves the rest', () => {
    const next = withProposal(BOARD, PROPOSAL);
    expect(tilesOf(next)).toEqual([LIGHTS, MUSIC]);
    expect(next.arrange?.order[0]).toBe('media:media_player.kitchen');
    expect(configOf(next).scenes).toEqual(['kept']);
    expect(tilesOf(BOARD)).toEqual([LIGHTS]);
    expect(proposalContent(BOARD)).toEqual({ tiles: [LIGHTS], arrange: null });
  });

  it('says who asked, why and what would change, with the three things a person can do', () => {
    const onReview = vi.fn();
    render(
      <BoardProposalNote
        proposal={PROPOSAL} reviewing={false} busy={false} className="" bodyClassName="" listClassName=""
        onReview={onReview} onPublish={() => undefined} onDiscard={() => undefined}
      />,
    );
    const note = screen.getByRole('region', { name: 'An assistant proposed changes' });
    expect(note.textContent).toContain('An assistant proposed changes');
    expect(note.textContent).toContain('Laptop assistant');
    expect(note.textContent).toMatch(/Add: .*Music/);
    expect(note.textContent).toMatch(/Move: .*Lights/);
    expect(note.textContent).toMatch(/Resize: .*Music \(L\)/);
    expect(note.textContent).toMatch(/Why: .*Music within reach while cooking/);
    fireEvent.click(screen.getByRole('button', { name: 'Review' }));
    expect(onReview).toHaveBeenCalled();
    expect(screen.getByRole('button', { name: 'Publish' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Discard' })).toBeTruthy();
  });

  it('once in the draft, leaves publishing to the editor’s own Publish', () => {
    render(
      <BoardProposalNote
        proposal={{ ...PROPOSAL, outdated: true }} reviewing busy={false} className="" bodyClassName="" listClassName=""
        onReview={() => undefined} onPublish={() => undefined} onDiscard={() => undefined}
      />,
    );
    expect(screen.queryByRole('button', { name: 'Review' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Publish' })).toBeNull();
    expect(screen.getByText(/Now in your draft/)).toBeTruthy();
  });

  it('Review puts it in the editor’s draft, unsaved, and saves nothing', async () => {
    render(<BoardEditor initial={BOARD} profiles={[]} onClose={() => undefined} />);
    const note = await screen.findByRole('region', { name: 'An assistant proposed changes' });
    fireEvent.click(screen.getByRole('button', { name: 'Review' }));
    expect(await screen.findByText(/Now in your draft/)).toBeTruthy();
    expect(note).toBeTruthy();
    expect(mocks.saveDashboard).not.toHaveBeenCalled();
    expect(mocks.publishDashboard).not.toHaveBeenCalled();
    expect((screen.getByRole('button', { name: 'Undo' }) as HTMLButtonElement).disabled).toBe(false);
  });

  it('Publish asks, then saves the proposal into the draft and publishes it the board’s own way', async () => {
    render(<BoardEditor initial={BOARD} profiles={[]} onClose={() => undefined} />);
    const note = await screen.findByRole('region', { name: 'An assistant proposed changes' });
    mocks.getBoardProposal.mockResolvedValue({ proposal: null });
    fireEvent.click(Array.from(note.querySelectorAll('button')).find((b) => b.textContent === 'Publish') as HTMLButtonElement);
    await waitFor(() => expect(mocks.publishDashboard).toHaveBeenCalledWith('kitchen'));
    expect(window.confirm).toHaveBeenCalled();
    const sent = mocks.saveDashboard.mock.calls[0] as unknown as [Dashboard, number];
    expect(tilesOf(sent[0])).toEqual([LIGHTS, MUSIC]);
    expect(sent[0].arrange?.order[0]).toBe('media:media_player.kitchen');
    expect(sent[1]).toBe(1);
    // The publish that carried it closed it: the note goes.
    await waitFor(() => expect(screen.queryByRole('region', { name: 'An assistant proposed changes' })).toBeNull());
  });

  it('Discard drops it, and the board is saved nowhere', async () => {
    render(<BoardEditor initial={BOARD} profiles={[]} onClose={() => undefined} />);
    await screen.findByRole('region', { name: 'An assistant proposed changes' });
    fireEvent.click(screen.getByRole('button', { name: 'Discard' }));
    await waitFor(() => expect(mocks.discardBoardProposal).toHaveBeenCalledWith('kitchen'));
    await waitFor(() => expect(screen.queryByRole('region', { name: 'An assistant proposed changes' })).toBeNull());
    expect(mocks.saveDashboard).not.toHaveBeenCalled();
  });
});
