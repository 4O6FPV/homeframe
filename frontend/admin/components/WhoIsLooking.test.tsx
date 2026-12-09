import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ updatePanel: vi.fn(), getPanel: vi.fn() }));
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
    mocks.getPanel.mockResolvedValue({});
  });

  afterEach(() => {
    vi.useRealTimers();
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

  it('says how the last picture went, so a missing hello has a reason', () => {
    const looking = { enabled: true, face_camera: null, min_score: 0.8, cooldown_minutes: 10, own_camera: true };
    const at = '2026-12-09T18:04:00+00:00';
    const wall = { ...PANEL, has_camera: true, looking, looking_state: 'watching' };
    const { rerender } = render(<WhoIsLooking panel={{ ...wall, last_look: { at, outcome: 'low_score', score: 0.62, needed: 0.8, name: null } } as PanelInfo} />);
    const line = () => screen.getByText(/^Last picture/).textContent ?? '';
    expect(line()).toMatch(/^Last picture, .+: Frigate was 62% sure of the face\. This screen asks for 80%\.$/);
    rerender(<WhoIsLooking panel={{ ...wall, last_look: { at, outcome: 'not_household', score: 0.9, needed: null, name: 'lodger' } } as PanelInfo} />);
    expect(line()).toContain('Frigate said “lodger”');
    rerender(<WhoIsLooking panel={{ ...wall, last_look: { at, outcome: 'no_face', score: null, needed: null, name: null } } as PanelInfo} />);
    expect(line()).toContain('no face in it');
    // Nothing yet, an outcome a newer server added, or a time that is not one: no line.
    for (const last_look of [null, { at, outcome: 'dancing' }, { at: 'soon', outcome: 'no_face' }]) {
      rerender(<WhoIsLooking panel={{ ...wall, last_look } as unknown as PanelInfo} />);
      expect(screen.queryByText(/^Last picture/)).toBeNull();
    }
    // A look from before its own camera was turned off says nothing of today.
    rerender(<WhoIsLooking panel={{ ...PANEL, last_look: { at, outcome: 'greeted', score: 0.9, needed: null, name: null } } as PanelInfo} />);
    expect(screen.queryByText(/^Last picture/)).toBeNull();
  });

  it('asks for the last picture again while the page is open, and only for a screen that looks itself', async () => {
    vi.useFakeTimers();
    const looking = { enabled: true, face_camera: null, min_score: 0.8, cooldown_minutes: 10, own_camera: true };
    const at = '2026-12-09T18:04:00+00:00';
    const wall = { ...PANEL, has_camera: true, looking, looking_state: 'watching', last_look: null } as unknown as PanelInfo;
    mocks.getPanel.mockResolvedValue({ ...wall, last_look: { at, outcome: 'no_face', score: null, needed: null, name: null } });
    const { unmount } = render(<WhoIsLooking panel={wall} />);
    expect(screen.queryByText(/^Last picture/)).toBeNull();
    await act(async () => { await vi.advanceTimersByTimeAsync(5000); });
    expect(mocks.getPanel).toHaveBeenCalledWith('hall');
    expect(screen.getByText(/^Last picture/).textContent).toContain('no face in it');
    // The next one replaces it.
    mocks.getPanel.mockResolvedValue({ ...wall, last_look: { at, outcome: 'greeted', score: 0.91, needed: null, name: null } });
    await act(async () => { await vi.advanceTimersByTimeAsync(5000); });
    expect(screen.getByText(/^Last picture/).textContent).toContain('recognized and greeted');
    // A server that does not answer leaves the line as it was.
    mocks.getPanel.mockRejectedValue(new Error('offline'));
    await act(async () => { await vi.advanceTimersByTimeAsync(5000); });
    expect(screen.getByText(/^Last picture/).textContent).toContain('recognized and greeted');
    // Closed: nothing more is asked.
    const asked = mocks.getPanel.mock.calls.length;
    unmount();
    await act(async () => { await vi.advanceTimersByTimeAsync(15000); });
    expect(mocks.getPanel.mock.calls.length).toBe(asked);
    // A screen that does not look with its own camera is never asked about.
    render(<WhoIsLooking panel={PANEL} />);
    await act(async () => { await vi.advanceTimersByTimeAsync(15000); });
    expect(mocks.getPanel.mock.calls.length).toBe(asked);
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
