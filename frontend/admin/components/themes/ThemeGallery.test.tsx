/**
 * Design → Themes (ThemeGallery): every theme in a device frame wearing that
 * theme; the stage moves the frames by message, not by reload; a theme is used
 * for the house, a room or a screen with Undo; shipped themes are customized,
 * never edited; your own are edited, compared, reverted and deleted.
 */

import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { assignments, detail, summary, THEMES } from './fixtures.testutil';

const mocks = vi.hoisted(() => ({
  listThemes: vi.fn(),
  listRooms: vi.fn(async () => ({ rooms: [{ id: 'kitchen', name: 'Kitchen', occupancy_sources: [], board_id: 'kitchen' }] })),
  assignTheme: vi.fn(),
  revertThemeAssignment: vi.fn(),
  forkTheme: vi.fn(),
  deleteTheme: vi.fn(),
  revertThemeToOriginal: vi.fn(),
  confirmDialog: vi.fn(async () => true),
}));

vi.mock('../../api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../api')>();
  return { ...real, api: { ...real.api, ...mocks } };
});
vi.mock('../ui/confirm', () => ({ confirmDialog: mocks.confirmDialog }));

import { ThemeGallery } from './ThemeGallery';
import { UndoHost } from '../ui/UndoToast';
import { choose } from '../menu.testutil';
import { statusScreen, WithHouseStatus } from '../../lib/houseStatus.testutil';
import { registerCatalog } from '../../../src/core/i18n.js';
import adminWords from '../../../src/i18n/en/admin';

registerCatalog('en', adminWords);

const BOARDS = [
  { id: 'kitchen', name: 'Kitchen board', profile_id: 'pi', type: 'panel', version: 1, updated_at: '', published: true, widget_count: 3, kind: 'window' as const },
];

const HALL = statusScreen({ id: 'hall', name: 'Hall', state: 'working', room_id: 'kitchen' });

function gallery(go = vi.fn(), screens = [HALL]) {
  render(
    <WithHouseStatus screens={screens}>
      <UndoHost />
      <ThemeGallery dashboards={BOARDS} go={go} />
    </WithHouseStatus>,
  );
  return go;
}

const card = (name: string) => screen.getByRole('listitem', { name });

beforeEach(() => {
  vi.clearAllMocks();
  mocks.listThemes.mockResolvedValue({ themes: THEMES, assignments: assignments() });
});

describe('the theme gallery', () => {
  it('draws each theme on the house’s board, wearing that theme, and says who wears what', async () => {
    gallery();
    const artifact = await screen.findByRole('listitem', { name: 'Artifact' });
    const frame = await within(artifact).findByTitle('Artifact on Kitchen board');
    expect(frame.getAttribute('src')).toBe('/dashboards/kitchen?phase=day&theme=artifact&device=wall');
    expect(within(artifact).getByText('House theme')).toBeTruthy();
    expect(within(artifact).getByText('1 screen')).toBeTruthy();
    expect(within(card('Linen')).getByText('No screens')).toBeTruthy();
    const wears = screen.getByRole('region', { name: 'Who wears what' });
    expect(within(wears).getByText('The house')).toBeTruthy();
    expect(within(wears).getByText('Artifact')).toBeTruthy();
  });

  it('switches every frame’s stage by message, without reloading it', async () => {
    gallery();
    const frame = await within(await screen.findByRole('listitem', { name: 'Linen' })).findByTitle('Linen on Kitchen board') as HTMLIFrameElement;
    const src = frame.getAttribute('src');
    const post = vi.fn();
    Object.defineProperty(frame, 'contentWindow', { value: { postMessage: post }, configurable: true });
    fireEvent.click(within(screen.getByRole('group', { name: 'Stage' })).getByRole('button', { name: 'Night' }));
    expect(post).toHaveBeenCalledWith({ type: 'homeframe:preview', phase: 'night', rest: false }, window.location.origin);
    fireEvent.click(within(screen.getByRole('group', { name: 'Stage' })).getByRole('button', { name: 'Resting' }));
    expect(post).toHaveBeenLastCalledWith({ type: 'homeframe:preview', rest: true }, window.location.origin);
    expect(frame.getAttribute('src')).toBe(src);
  });

  it('shows the other devices: a 16:9 wall, a TV and a phone', async () => {
    gallery();
    await within(await screen.findByRole('listitem', { name: 'Linen' })).findByTitle('Linen on Kitchen board');
    fireEvent.click(within(screen.getByRole('group', { name: 'Device' })).getByRole('button', { name: 'TV' }));
    expect(within(card('Linen')).getByTitle('Linen on Kitchen board').getAttribute('src')).toContain('device=tv');
    fireEvent.click(within(screen.getByRole('group', { name: 'Device' })).getByRole('button', { name: 'Phone' }));
    expect(within(card('Linen')).getByTitle('Linen on Kitchen board').getAttribute('src')).toContain('device=phone');
  });

  it('uses a theme for the house, and Undo puts the last one back', async () => {
    mocks.assignTheme.mockResolvedValue({ ...assignments({ house: 'linen' }), panels_reloaded: 2 });
    mocks.revertThemeAssignment.mockResolvedValue({ ...assignments(), panels_reloaded: 2 });
    gallery();
    fireEvent.click(within(await screen.findByRole('listitem', { name: 'Linen' })).getByRole('button', { name: 'Use for the house' }));
    await waitFor(() => expect(mocks.assignTheme).toHaveBeenCalledWith('house', null, 'linen'));
    expect(await screen.findByText(/Linen is the house theme now, instead of Artifact/)).toBeTruthy();
    expect(within(card('Linen')).getByText('House theme')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(mocks.revertThemeAssignment).toHaveBeenCalledWith('house', null));
    await waitFor(() => expect(within(card('Artifact')).getByText('House theme')).toBeTruthy());
  });

  it('uses a theme for one room, chosen by name', async () => {
    mocks.assignTheme.mockResolvedValue({ ...assignments({ rooms: { kitchen: 'linen' } }), panels_reloaded: 1 });
    gallery();
    const linen = await screen.findByRole('listitem', { name: 'Linen' });
    await waitFor(() => expect(mocks.listRooms).toHaveBeenCalled());
    choose(linen, 'Use for a room…');
    fireEvent.change(within(linen).getByLabelText('Room to wear Linen'), { target: { value: 'kitchen' } });
    fireEvent.click(within(linen).getByRole('button', { name: 'Use' }));
    await waitFor(() => expect(mocks.assignTheme).toHaveBeenCalledWith('room', 'kitchen', 'linen'));
    expect(await screen.findByText('Kitchen wears Linen now.')).toBeTruthy();
  });

  it('a shipped theme is customised into a copy, never edited', async () => {
    mocks.forkTheme.mockResolvedValue(detail('linen-custom-2', 'Linen (custom)'));
    const go = gallery();
    const linen = await screen.findByRole('listitem', { name: 'Linen' });
    expect(within(linen).queryByRole('button', { name: 'Edit' })).toBeNull();
    fireEvent.click(within(linen).getByRole('button', { name: 'Customize' }));
    await waitFor(() => expect(mocks.forkTheme).toHaveBeenCalledWith('linen'));
    await waitFor(() => expect(go).toHaveBeenCalledWith('themes/edit/linen-custom-2'));
  });

  it('your own theme is edited, compared, reverted to its original and deleted', async () => {
    mocks.revertThemeToOriginal.mockResolvedValue(detail('linen-custom', 'Linen (custom)'));
    mocks.deleteTheme.mockResolvedValue({ deleted: 'linen-custom' });
    const go = gallery();
    const mine = await screen.findByRole('listitem', { name: 'Linen (custom)' });
    expect(within(mine).getByText('Based on Linen')).toBeTruthy();
    fireEvent.click(within(mine).getByRole('button', { name: 'Edit' }));
    expect(go).toHaveBeenCalledWith('themes/edit/linen-custom');
    choose(mine, 'Compare with original');
    expect(go).toHaveBeenCalledWith('themes/edit/linen-custom/compare');
    choose(mine, 'Revert to original');
    await waitFor(() => expect(mocks.revertThemeToOriginal).toHaveBeenCalledWith('linen-custom'));
    choose(mine, 'Delete');
    await waitFor(() => expect(mocks.deleteTheme).toHaveBeenCalledWith('linen-custom'));
  });

  it('offers the way back for a room with its own theme, and following the house again', async () => {
    mocks.listThemes.mockResolvedValue({
      themes: THEMES,
      assignments: assignments({ house: 'linen', rooms: { kitchen: 'artifact' }, can_revert: [{ scope: 'house', target: null, previous: 'artifact', at: 1 }] }),
    });
    mocks.revertThemeAssignment.mockResolvedValue({ ...assignments({ rooms: { kitchen: 'artifact' } }), panels_reloaded: 1 });
    mocks.assignTheme.mockResolvedValue({ ...assignments(), panels_reloaded: 1 });
    gallery();
    const wears = await screen.findByRole('region', { name: 'Who wears what' });
    await waitFor(() => expect(within(wears).getByText('Kitchen')).toBeTruthy());
    fireEvent.click(within(wears).getByRole('button', { name: 'Back to Artifact' }));
    await waitFor(() => expect(mocks.revertThemeAssignment).toHaveBeenCalledWith('house', null));
    fireEvent.click(within(wears).getByRole('button', { name: 'Follow the house' }));
    await waitFor(() => expect(mocks.assignTheme).toHaveBeenCalledWith('room', 'kitchen', null));
  });

  it('lists the TVs among the screens a theme is used for, by their own key', async () => {
    mocks.assignTheme.mockResolvedValue({ ...assignments({ screens: { 'tv:garage': 'linen' } }), panels_reloaded: 0 });
    gallery(vi.fn(), [HALL, statusScreen({ id: 'garage', name: 'Garage', source: 'tv', kind: 'tv', state: 'working', room_id: 'garage' })]);
    const linen = await screen.findByRole('listitem', { name: 'Linen' });
    choose(linen, 'Use for a screen…');
    const pick = within(linen).getByLabelText('Screen to wear Linen');
    expect(within(pick).getByRole('group', { name: 'TVs' })).toBeTruthy();
    expect(within(within(pick).getByRole('group', { name: 'Wall screens' })).getByRole('option', { name: 'Hall' })).toBeTruthy();
    fireEvent.change(pick, { target: { value: 'tv:garage' } });
    fireEvent.click(within(linen).getByRole('button', { name: 'Use' }));
    await waitFor(() => expect(mocks.assignTheme).toHaveBeenCalledWith('screen', 'tv:garage', 'linen'));
    expect(await screen.findByText('Garage TV wears Linen now.')).toBeTruthy();
    // and Who wears what names it
    expect(within(screen.getByRole('region', { name: 'Who wears what' })).getByText('Garage TV')).toBeTruthy();
  });

  it('runs at most three live frames; the others show their colours until pointed at', async () => {
    const many = ['a', 'b', 'c', 'd', 'e'].map((id) => summary({ id, name: `Theme ${id.toUpperCase()}` }));
    mocks.listThemes.mockResolvedValue({ themes: many, assignments: assignments({ house: 'a' }) });
    gallery();
    await screen.findByRole('listitem', { name: 'Theme E' });
    // A frame needs its card's slot and its board, which loads on its own (#292).
    await waitFor(() => expect(document.querySelectorAll('iframe')).toHaveLength(3));
    expect(within(card('Theme D')).queryByTitle(/Theme D on/)).toBeNull();
    // pointed at, Theme E goes live in place of the frame live longest
    fireEvent.pointerEnter(card('Theme E').querySelector('.hda-theme__stage')!);
    await waitFor(() => expect(within(card('Theme E')).getByTitle('Theme E on Kitchen board')).toBeTruthy());
    expect(document.querySelectorAll('iframe')).toHaveLength(3);
    expect(within(card('Theme A')).queryByTitle(/Theme A on/)).toBeNull();
  });
});
