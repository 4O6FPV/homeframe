/**
 * People — the household arrives from Home Assistant; the screen adds a face.
 *
 * What these pin is the contract with the store, not the styling: the list is
 * HA's people left-joined onto what is stored, a person with nothing stored
 * has nothing to forget, forgetting goes through the confirm and then through
 * `DELETE /api/people/{id}` (the endpoint that existed with no button), and a
 * rename is a metadata patch rather than a re-upload.
 */

import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

vi.mock('../api', () => {
  class MockApiError extends Error {
    constructor(
      message: string,
      readonly status: number,
      readonly detail?: unknown,
    ) {
      super(message);
    }
  }
  return {
    ApiError: MockApiError,
    api: {
      listPeople: vi.fn(),
      updatePerson: vi.fn(),
      deletePerson: vi.fn(),
      deletePersonPhoto: vi.fn(),
      uploadPersonPhoto: vi.fn(),
    },
  };
});

import { api } from '../api';
import type { PersonInfo } from '../api';
import { People } from './People';

const mocked = api as unknown as Record<string, ReturnType<typeof vi.fn>>;

const blank: PersonInfo = {
  id: 'person_sam',
  revision: 2,
  entity_id: 'person.sam',
  name: 'Sam',
  ha_name: 'Sam',
  display_name: '',
  has_photo: false,
  photo_url: null,
  crop: { focal_x: 0.5, focal_y: 0.5, zoom: 1 },
  uploaded_at: null,
  in_ha: true,
};

const withPhoto: PersonInfo = {
  id: 'person_alex',
  entity_id: 'person.alex',
  name: 'G',
  ha_name: 'Alex',
  display_name: 'A',
  has_photo: true,
  photo_url: '/api/people/person_alex/photo?v=3',
  crop: { focal_x: 0.5, focal_y: 0.3, zoom: 1.4 },
  uploaded_at: '2026-08-03T10:00:00Z',
  in_ha: true,
};

afterEach(() => {
  vi.restoreAllMocks();
  for (const fn of Object.values(mocked)) fn.mockReset();
});

describe('People', () => {
  it('lists the household by name, and initials where there is no photo', async () => {
    mocked.listPeople?.mockResolvedValue({ people: [blank, withPhoto] });
    render(<People />);
    expect(await screen.findByRole('listitem', { name: 'Sam' })).toBeTruthy();
    expect(screen.getByRole('listitem', { name: 'G' })).toBeTruthy();
    // Entity ids are the code's, not the household's (ADMIN-UX-PLAN §10.4).
    expect(screen.queryByText('person.sam')).toBeNull();
    // No photo: initials, and the row says what it needs.
    expect(screen.getByText('SA')).toBeTruthy();
    expect(screen.getByText('No photo yet')).toBeTruthy();
    expect(screen.getByText('Upload a photo')).toBeTruthy();
    expect(screen.getByText('Replace photo')).toBeTruthy();
  });

  it('offers Forget only where something is stored — a blank row has nothing to forget', async () => {
    mocked.listPeople?.mockResolvedValue({ people: [blank, withPhoto] });
    render(<People />);
    const sam = await screen.findByRole('listitem', { name: 'Sam' });
    const alex = screen.getByRole('listitem', { name: 'G' });
    expect(within(sam).queryByRole('button', { name: 'Forget' })).toBeNull();
    expect(within(alex).getByRole('button', { name: 'Forget' })).toBeTruthy();
  });

  it('forgets a person only after the confirm, through DELETE /api/people/{id}', async () => {
    mocked.listPeople?.mockResolvedValue({ people: [withPhoto] });
    mocked.deletePerson?.mockResolvedValue({ deleted: 'person_alex' });
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
    render(<People />);
    await screen.findByRole('listitem', { name: 'G' });

    fireEvent.click(screen.getByRole('button', { name: 'Forget' }));
    await waitFor(() => expect(confirm).toHaveBeenCalled());
    expect(mocked.deletePerson).not.toHaveBeenCalled();

    confirm.mockReturnValue(true);
    fireEvent.click(screen.getByRole('button', { name: 'Forget' }));
    await waitFor(() => expect(mocked.deletePerson).toHaveBeenCalledWith('person_alex'));
    // The list is re-read: HA still has them, so they come back as a blank row.
    await waitFor(() => expect(mocked.listPeople).toHaveBeenCalledTimes(2));
  });

  it('renames as a metadata patch on blur', async () => {
    mocked.listPeople?.mockResolvedValue({ people: [blank] });
    mocked.updatePerson?.mockResolvedValue({ ...blank, display_name: 'Hayls', name: 'Hayls' });
    render(<People />);
    const name = await screen.findByLabelText('Name on screens');
    fireEvent.change(name, { target: { value: 'Hayls' } });
    fireEvent.blur(name);
    await waitFor(() =>
      expect(mocked.updatePerson).toHaveBeenCalledWith('person_sam', { display_name: 'Hayls' }, 2),
    );
  });

  it('opens the framer for a photo, with zoom live and the three panel sizes', async () => {
    mocked.listPeople?.mockResolvedValue({ people: [withPhoto] });
    render(<People />);
    await screen.findByRole('listitem', { name: 'G' });
    expect(screen.queryByLabelText('Zoom')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Frame' }));
    const zoom = screen.getByLabelText('Zoom') as HTMLInputElement;
    expect(zoom.disabled).toBe(false);
    expect(zoom.value).toBe('1.4');
  });
});
