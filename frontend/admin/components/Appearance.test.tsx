/**
 * A board's background editor: the photo background's pace.
 *
 * Pinned: picking how often the photo changes writes `rotate_minutes` on the
 * background (0 = never), and "as often as the screensaver" clears it back to
 * null so the wall's screensaver pace applies again.
 */

import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import type { Background } from '../types';

import { Editor } from './Appearance';

const ALBUM: Background = { kind: 'album', value: 'screensaver', blur: 0, dim: 0 };

describe('the photo background pace', () => {
  it('writes rotate_minutes, 0 for never, and null to follow the screensaver', () => {
    const onChange = vi.fn();
    const { rerender } = render(<Editor background={ALBUM} onChange={onChange} />);
    const pace = screen.getByLabelText(/^Change the photo/) as HTMLSelectElement;
    expect(pace.value).toBe('');

    fireEvent.change(pace, { target: { value: '60' } });
    expect(onChange).toHaveBeenLastCalledWith({ ...ALBUM, rotate_minutes: 60 });
    fireEvent.change(pace, { target: { value: '0' } });
    expect(onChange).toHaveBeenLastCalledWith({ ...ALBUM, rotate_minutes: 0 });

    rerender(<Editor background={{ ...ALBUM, rotate_minutes: 45 }} onChange={onChange} />);
    const custom = screen.getByLabelText(/^Change the photo/) as HTMLSelectElement;
    expect(custom.value).toBe('45'); // a pace set elsewhere still shows as itself
    fireEvent.change(custom, { target: { value: '' } });
    expect(onChange).toHaveBeenLastCalledWith({ ...ALBUM, rotate_minutes: null });
  });

  it('is not offered for a colour background', () => {
    render(<Editor background={{ kind: 'solid', value: '#123456', blur: 0, dim: 0 }} onChange={() => {}} />);
    expect(screen.queryByLabelText(/^Change the photo/)).toBeNull();
  });
});
