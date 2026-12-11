// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

vi.mock('../../api', () => ({
  api: {
    pickAlbums: vi.fn(),
    pickPhotos: vi.fn(),
  },
}));

import { api } from '../../api';
import { registerCatalog } from '../../../src/core/i18n.js';
import adminWords from '../../../src/i18n/en/admin';
import { choiceOf, photoUrl, StepPictures } from './StepPictures';

registerCatalog('en', adminWords);

const mocked = api as unknown as { pickAlbums: ReturnType<typeof vi.fn>; pickPhotos: ReturnType<typeof vi.fn> };

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe('a picture for each step of a routine (#136)', () => {
  it('reads a stored picture as the choice it was', () => {
    expect(choiceOf('')).toBe('');
    expect(choiceOf('icon:teeth')).toBe('teeth');
    expect(choiceOf('photo:u/abc.jpg')).toBe('photo');
    expect(photoUrl('u/abc.jpg')).toBe('/api/wallpapers/img/u/abc.jpg?size=sd');
  });

  it('sets a built-in drawing for a step, and asks for no photos to do it', () => {
    const onChange = vi.fn();
    render(<StepPictures steps={['Teeth', 'Story']} pictures={{ Teeth: '' }} onChange={onChange} />);
    fireEvent.change(screen.getByLabelText('Picture for Teeth'), { target: { value: 'teeth' } });
    expect(onChange).toHaveBeenCalledWith({ Teeth: 'icon:teeth' });
    expect(mocked.pickAlbums).not.toHaveBeenCalled();
  });

  it('picks a photo from the library’s own albums, never all of Immich', async () => {
    mocked.pickAlbums.mockResolvedValue({ albums: [
      { id: 'immich-all', name: 'Everything', kind: 'immich_all' },
      { id: 'family', name: 'Family', kind: 'local' },
    ] });
    mocked.pickPhotos.mockResolvedValue({ album: 'family', total: 1, offset: 0, photos: [{ ref: 'u/story.jpg', url: photoUrl('u/story.jpg'), taken: null }] });
    const onChange = vi.fn();
    render(<StepPictures steps={['Story']} pictures={{ Story: 'icon:book' }} onChange={onChange} />);
    fireEvent.change(screen.getByLabelText('Picture for Story'), { target: { value: 'photo' } });
    await waitFor(() => expect(mocked.pickPhotos).toHaveBeenCalledWith('family', 0, 24));
    expect(screen.queryByText('Everything')).toBeNull();
    fireEvent.click(await screen.findByRole('button', { name: 'Use photo 1 for Story' }));
    expect(onChange).toHaveBeenCalledWith({ Story: 'photo:u/story.jpg' });
  });

  it('takes the picture off again', () => {
    const onChange = vi.fn();
    render(<StepPictures steps={['Story']} pictures={{ Story: 'photo:u/story.jpg' }} onChange={onChange} />);
    fireEvent.change(screen.getByLabelText('Picture for Story'), { target: { value: '' } });
    expect(onChange).toHaveBeenCalledWith({ Story: '' });
  });
});
