import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { ConfirmHost, confirmDialog } from './confirm';

describe('the confirm dialog', () => {
  it('opens a destructive confirm on Cancel, so Enter cannot delete', async () => {
    render(<ConfirmHost />);
    let answer: Promise<boolean> | undefined;
    act(() => { answer = confirmDialog({ title: 'Delete Garage?', action: 'Delete room' }); });
    const cancel = await screen.findByRole('button', { name: 'Cancel' });
    await waitFor(() => expect(document.activeElement).toBe(cancel));
    fireEvent.click(cancel);
    await expect(answer).resolves.toBe(false);
  });

  it('a non-destructive confirm keeps the default focus', async () => {
    render(<ConfirmHost />);
    act(() => { void confirmDialog({ title: 'Replace it?', action: 'Replace', tone: 'default' }); });
    const replace = await screen.findByRole('button', { name: 'Replace' });
    await waitFor(() => expect(document.activeElement).toBe(replace));
  });
});
