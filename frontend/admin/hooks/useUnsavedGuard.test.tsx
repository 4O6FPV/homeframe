import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const confirm = vi.hoisted(() => vi.fn());
vi.mock('../components/ui/confirm', () => ({ confirmDialog: confirm }));

import { _resetUnsaved, installUnsavedGuard, okToLeave, useUnsaved } from './useUnsavedGuard';

function Form({ dirty }: { dirty: boolean }) {
  useUnsaved(dirty, 'the night settings');
  return <a href="#/rooms">Rooms</a>;
}

let uninstall: () => void = () => undefined;
beforeEach(() => { window.location.hash = '#/screens'; uninstall = installUnsavedGuard(); confirm.mockReset(); });
afterEach(() => { uninstall(); _resetUnsaved(); });

describe('the unsaved-changes guard', () => {
  it('lets a clean page go without asking', async () => {
    expect(await okToLeave()).toBe(true);
    expect(confirm).not.toHaveBeenCalled();
  });

  it('asks before a link leaves unsaved changes, and stays when told to', async () => {
    confirm.mockResolvedValue(false);
    render(<Form dirty />);
    fireEvent.click(screen.getByRole('link', { name: 'Rooms' }));
    await waitFor(() => expect(confirm).toHaveBeenCalledWith(expect.objectContaining({
      body: expect.stringContaining('the night settings'),
    })));
    expect(window.location.hash).toBe('#/screens');
  });

  it('goes when told to leave', async () => {
    confirm.mockResolvedValue(true);
    render(<Form dirty />);
    fireEvent.click(screen.getByRole('link', { name: 'Rooms' }));
    await waitFor(() => expect(window.location.hash).toBe('#/rooms'));
  });

  it('forgets a form that is saved or gone', async () => {
    const { rerender, unmount } = render(<Form dirty />);
    rerender(<Form dirty={false} />);
    expect(await okToLeave()).toBe(true);
    rerender(<Form dirty />);
    unmount();
    await act(async () => { expect(await okToLeave()).toBe(true); });
  });
});
