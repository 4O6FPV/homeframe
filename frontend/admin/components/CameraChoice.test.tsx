/**
 * Which cameras a TV shows (TvEditor's CameraChoice): all of Frigate's, followed as
 * cameras are added, or only the ticked ones; and its favourites, set on the TV,
 * reordered or cleared here.
 */

import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { CameraChoice } from './TvEditor';

const CAMERAS: [string, string][] = [['porch', 'Front door'], ['yard', 'Yard'], ['den', 'Den']];

describe('CameraChoice', () => {
  it('shows all cameras with no checklist, and "Only these" starts with every one ticked', () => {
    const onChange = vi.fn();
    render(<CameraChoice cameras={CAMERAS} mode="all" chosen={[]} favorites={[]} onChange={onChange} />);
    expect((screen.getByRole('radio', { name: /All cameras/ }) as HTMLInputElement).checked).toBe(true);
    expect(screen.queryByRole('checkbox')).toBeNull();
    fireEvent.click(screen.getByRole('radio', { name: /Only these/ }));
    expect(onChange).toHaveBeenCalledWith({ cameras_mode: 'chosen', cameras: ['porch', 'yard', 'den'] });
  });

  it('lists the cameras to tick, keeping a ticked one Frigate no longer has', () => {
    const onChange = vi.fn();
    render(<CameraChoice cameras={CAMERAS} mode="chosen" chosen={['yard', 'old']} favorites={[]} onChange={onChange} />);
    expect((screen.getByRole('checkbox', { name: 'Yard' }) as HTMLInputElement).checked).toBe(true);
    expect((screen.getByRole('checkbox', { name: 'old (not in Frigate)' }) as HTMLInputElement).checked).toBe(true);
    fireEvent.click(screen.getByRole('checkbox', { name: 'Den' }));
    expect(onChange).toHaveBeenCalledWith({ cameras: ['yard', 'old', 'den'] });
    fireEvent.click(screen.getByRole('radio', { name: /All cameras/ }));
    expect(onChange).toHaveBeenLastCalledWith({ cameras_mode: 'all' });
  });

  it('reorders and clears the favourites', () => {
    const onChange = vi.fn();
    render(<CameraChoice cameras={CAMERAS} mode="all" chosen={[]} favorites={['den', 'porch']} onChange={onChange} />);
    fireEvent.click(screen.getByRole('button', { name: 'Move Front door earlier' }));
    expect(onChange).toHaveBeenLastCalledWith({ camera_favorites: ['porch', 'den'] });
    fireEvent.click(screen.getByRole('button', { name: 'Remove Den from favourites' }));
    expect(onChange).toHaveBeenLastCalledWith({ camera_favorites: ['porch'] });
    fireEvent.click(screen.getByRole('button', { name: 'Clear favourites' }));
    expect(onChange).toHaveBeenLastCalledWith({ camera_favorites: [] });
  });
});
