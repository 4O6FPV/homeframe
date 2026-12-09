import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ updatePanel: vi.fn() }));
vi.mock('../api', async (original) => ({ ...(await original<typeof import('../api')>()), api: mocks }));

import { WhoIsLooking } from './WhoIsLooking';
import type { PanelInfo } from '../api';
import { registerCatalog } from '../../src/core/i18n.js';
import adminWords from '../../src/i18n/en/admin';

registerCatalog('en', adminWords);

const PANEL = { id: 'hall', name: 'Hall', dashboard_id: null, has_token: true } as unknown as PanelInfo;

describe("who's looking, on a screen", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mocks.updatePanel.mockResolvedValue({});
  });

  it('saves the face camera with its score and cooldown', async () => {
    render(<WhoIsLooking panel={PANEL} />);
    const save = screen.getByRole('button', { name: "Save who's looking" }) as HTMLButtonElement;
    fireEvent.click(screen.getByRole('checkbox'));
    // On without a camera is nothing to look with.
    expect(save.disabled).toBe(true);
    fireEvent.change(screen.getByPlaceholderText('frigate_camera'), { target: { value: 'hall_tablet' } });
    expect(save.disabled).toBe(false);
    fireEvent.click(save);
    await waitFor(() => expect(mocks.updatePanel).toHaveBeenCalledWith('hall', {
      looking: { enabled: true, face_camera: 'hall_tablet', min_score: 0.85, cooldown_minutes: 10, own_camera: false },
    }));
    // No camera of its own, so its own camera is not offered.
    expect(screen.queryByLabelText(/This screen’s camera/)).toBeNull();
  });

  it('offers a wall screen its own camera only when it has one, off until ticked', async () => {
    render(<WhoIsLooking panel={{ ...PANEL, kind: 'agent', has_camera: true } as PanelInfo} />);
    const own = screen.getByLabelText(/This screen’s camera/) as HTMLInputElement;
    expect(own.checked).toBe(false);
    const save = screen.getByRole('button', { name: "Save who's looking" }) as HTMLButtonElement;
    fireEvent.click(screen.getAllByRole('checkbox')[0] as HTMLElement);
    expect(save.disabled).toBe(true);
    // Its own camera is a camera: no Frigate camera needs naming.
    fireEvent.click(own);
    expect(save.disabled).toBe(false);
    fireEvent.click(save);
    await waitFor(() => expect(mocks.updatePanel).toHaveBeenCalledWith('hall', {
      looking: { enabled: true, face_camera: null, min_score: 0.85, cooldown_minutes: 10, own_camera: true },
    }));
    expect(await screen.findByText('This screen’s camera greets people here.')).toBeTruthy();
  });

  it('keeps the choice in view when the camera is unplugged, and says what the watch is doing', () => {
    const looking = { enabled: true, face_camera: null, min_score: 0.85, cooldown_minutes: 10, own_camera: true };
    render(<WhoIsLooking panel={{ ...PANEL, has_camera: false, looking, looking_state: 'no_camera' } as PanelInfo} />);
    expect((screen.getByLabelText(/This screen’s camera/) as HTMLInputElement).checked).toBe(true);
    expect(screen.getByText('This screen has no camera right now.')).toBeTruthy();
  });

  it('says the watch stands down while the screen’s camera streams as a house camera', () => {
    const looking = { enabled: true, face_camera: null, min_score: 0.85, cooldown_minutes: 10, own_camera: true };
    render(<WhoIsLooking panel={{ ...PANEL, has_camera: true, looking, looking_state: 'house_camera' } as PanelInfo} />);
    expect(screen.getByText(/streaming as a house camera, so Frigate recognizes faces from the stream/)).toBeTruthy();
  });

  it('refuses a camera name Frigate would not have', () => {
    render(<WhoIsLooking panel={{ ...PANEL, looking: { enabled: true, face_camera: 'hall', min_score: 0.9, cooldown_minutes: 5 } }} />);
    fireEvent.change(screen.getByPlaceholderText('frigate_camera'), { target: { value: 'hall/#' } });
    expect((screen.getByRole('button', { name: "Save who's looking" }) as HTMLButtonElement).disabled).toBe(true);
  });
});
