/**
 * Each person's commutes in the brief's settings: added, saved on the person
 * (keeping the rest of their brief), refused until each has a place and an
 * entity id. Made-up people and sensors throughout.
 */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeAll, describe, expect, it, vi } from 'vitest';

import type { PersonInfo } from '../../api';
import { registerCatalog } from '../../../src/core/i18n.js';
import adminWords from '../../../src/i18n/en/admin.json';

vi.mock('../../api', () => ({
  api: { updatePerson: vi.fn(async (_id: string, body: Partial<PersonInfo>) => ({ ...PERSON, ...body, revision: 4 })) },
}));

import { api } from '../../api';
import { BriefCommutes } from './BriefCommutes';

const PERSON = {
  id: 'person_sam', entity_id: 'person.sam', name: 'Sam', revision: 3,
  brief: { travel_time: 'sensor.sam_travel', sleep_duration: null, everywhere: true },
} as PersonInfo;

beforeAll(() => registerCatalog('en', adminWords));

describe('commutes', () => {
  it('adds two places and saves them on the person, the rest of the brief kept', async () => {
    const onSaved = vi.fn();
    render(<BriefCommutes people={[PERSON]} onPersonSaved={onSaved} />);
    expect(screen.getByText('No commutes yet.')).toBeTruthy();
    const save = screen.getByRole('button', { name: 'Save commutes' }) as HTMLButtonElement;
    for (const [place, sensor] of [['Office', 'sensor.office_travel'], ['Studio', 'sensor.studio_travel']]) {
      fireEvent.click(screen.getByRole('button', { name: /Add a commute/ }));
      const places = screen.getAllByLabelText('Place');
      fireEvent.change(places[places.length - 1]!, { target: { value: place } });
      expect(save.disabled, 'no sensor yet').toBe(true);
      const sensors = screen.getAllByLabelText('Travel time sensor');
      fireEvent.change(sensors[sensors.length - 1]!, { target: { value: sensor } });
    }
    const words = screen.getAllByLabelText('Calendar words (comma separated)');
    fireEvent.change(words[1]!, { target: { value: 'shoot, Pier 3' } });
    fireEvent.click(save);
    await waitFor(() => expect(onSaved).toHaveBeenCalled());
    expect(api.updatePerson).toHaveBeenCalledWith('person_sam', {
      entity_id: 'person.sam',
      brief: {
        travel_time: 'sensor.sam_travel', sleep_duration: null, everywhere: true,
        commutes: [
          { name: 'Office', sensor: 'sensor.office_travel', keywords: [] },
          { name: 'Studio', sensor: 'sensor.studio_travel', keywords: ['shoot', 'Pier 3'] },
        ],
      },
    }, 3);
  });
});
