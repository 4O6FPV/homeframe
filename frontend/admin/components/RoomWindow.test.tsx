import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ roomWindow: vi.fn(), publishRoomWindow: vi.fn(), windowTemplates: vi.fn() }));
vi.mock('../api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../api')>();
  return { ...real, api: { ...real.api, ...mocks } };
});

import { RoomWindow } from './RoomWindow';

const PLAN = {
  room: { id: 'kitchen', name: 'Kitchen' },
  board_id: 'kitchen-window',
  exists: false,
  candidates: [
    { key: 'lights', kind: 'light', label: 'Kitchen lights', entity: 'light.kitchen', entities: ['light.a', 'light.b'] },
    { key: 'speaker:media_player.kitchen', kind: 'media', label: 'Kitchen speaker', entity: 'media_player.kitchen' },
    { key: 'camera:frontdoor', kind: 'camera', label: 'Frontdoor', camera: 'frontdoor', default: false },
  ],
  scenes: [{ entity: 'scene.kitchen_relax', label: 'Relax' }, { entity: 'scene.kitchen_read', label: 'Read' }],
  pick: { tiles: [{ key: 'lights', label: 'Kitchen lights' }, { key: 'speaker:media_player.kitchen', label: 'Kitchen speaker' }],
    scenes: ['scene.kitchen_relax'] },
  unmatched: [],
  panels: [{ id: 'kitchen', name: 'Kitchen wall', dashboard_id: 'kitchen' }],
};

describe('a room’s window in the admin', () => {
  beforeEach(() => {
    mocks.roomWindow.mockReset();
    mocks.roomWindow.mockResolvedValue(PLAN);
    mocks.windowTemplates.mockResolvedValue({ templates: [
      { id: 'kitchen', name: 'Kitchen', description: 'Timers and music first.' },
      { id: 'kids', name: "Kids' room", description: 'Simple.' },
      { id: 'bedroom', name: 'Bedroom', description: 'Dark early.' },
      { id: 'bedside', name: 'Bedside', description: 'A bedside clock.' },
    ] });
    mocks.publishRoomWindow.mockResolvedValue({ ok: true, board_id: 'kitchen-window', version: 1, assigned: ['kitchen'] });
  });

  it('adds, reorders, renames and publishes, moving the room’s panels', async () => {
    render(<RoomWindow roomId="kitchen" />);
    fireEvent.click(await screen.findByRole('button', { name: '+ Frontdoor' }));
    fireEvent.change(screen.getByLabelText('Label for camera:frontdoor'), { target: { value: 'Front door' } });
    fireEvent.click(screen.getAllByRole('button', { name: 'Move up' })[2]!);
    fireEvent.click(screen.getByRole('button', { name: 'Read' }));
    fireEvent.click(screen.getByRole('button', { name: 'Create and publish' }));
    await waitFor(() => expect(mocks.publishRoomWindow).toHaveBeenCalled());
    expect(mocks.publishRoomWindow).toHaveBeenCalledWith('kitchen', {
      tiles: [
        { key: 'lights', label: 'Kitchen lights' },
        { key: 'camera:frontdoor', label: 'Front door' },
        { key: 'speaker:media_player.kitchen', label: 'Kitchen speaker' },
      ],
      scenes: ['scene.kitchen_relax', 'scene.kitchen_read'],
      assign: true,
    });
    expect(await screen.findByText("Kitchen's board is published. Kitchen wall shows it now.")).toBeTruthy();
  });

  it('says which job the board has now', async () => {
    mocks.roomWindow.mockImplementation(async () => ({ ...PLAN, job: 'bedside', suggested_template: 'bedroom' }));
    render(<RoomWindow roomId="kitchen" />);
    const now = await screen.findByRole('button', { name: 'Bedside (now)' });
    expect(now.getAttribute('aria-pressed')).toBe('true');
    expect(screen.getByRole('button', { name: 'Bedroom' })).toBeTruthy();
  });

  it('starts from a template: the template’s pick from this room, published with its settings', async () => {
    mocks.roomWindow.mockImplementation(async (_id: string, template?: string) => (template === 'kids'
      ? { ...PLAN, template: 'kids', pick: { tiles: [{ key: 'lights', label: 'Kitchen lights' }], scenes: ['scene.kitchen_read'] } }
      : { ...PLAN, suggested_template: 'kitchen' }));
    render(<RoomWindow roomId="kitchen" />);
    expect(await screen.findByRole('button', { name: 'Kitchen (suggested)' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: "Kids' room" }));
    await waitFor(() => expect(mocks.roomWindow).toHaveBeenCalledWith('kitchen', 'kids'));
    expect(await screen.findByText(/Simple\. Publishing gives the screen/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Create and publish' }));
    await waitFor(() => expect(mocks.publishRoomWindow).toHaveBeenCalledWith('kitchen', {
      tiles: [{ key: 'lights', label: 'Kitchen lights' }],
      scenes: ['scene.kitchen_read'],
      assign: true,
      template: 'kids',
    }));
  });
});
