import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ updatePanel: vi.fn() }));
vi.mock('../api', async (original) => ({ ...(await original<typeof import('../api')>()), api: mocks }));

import { WhoIsLooking } from './WhoIsLooking';
import type { PanelInfo } from '../api';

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
      looking: { enabled: true, face_camera: 'hall_tablet', min_score: 0.85, cooldown_minutes: 10 },
    }));
  });

  it('refuses a camera name Frigate would not have', () => {
    render(<WhoIsLooking panel={{ ...PANEL, looking: { enabled: true, face_camera: 'hall', min_score: 0.9, cooldown_minutes: 5 } }} />);
    fireEvent.change(screen.getByPlaceholderText('frigate_camera'), { target: { value: 'hall/#' } });
    expect((screen.getByRole('button', { name: "Save who's looking" }) as HTMLButtonElement).disabled).toBe(true);
  });
});
