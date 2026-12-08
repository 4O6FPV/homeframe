/**
 * The brief's notes about each person's own sensors say what is true: "Add a
 * travel-time sensor" only when Home Assistant has none; when it has some and
 * a person has none picked, "Pick Sam's travel time sensor" with the ones
 * found, one tap to use; nothing once one is picked. Made-up people and
 * sensors throughout.
 */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import type { PersonInfo } from '../../api';
import type { EntityInfo } from '../../types';

vi.mock('../../api', () => {
  class MockApiError extends Error {
    constructor(message: string, readonly status: number) { super(message); }
  }
  return {
    ApiError: MockApiError,
    api: {
      searchEntities: vi.fn(),
      updatePerson: vi.fn(),
      features: vi.fn(async () => ({ features: [], dependencies: [] })),
    },
  };
});

import { api } from '../../api';
import { BriefSensorNotes, isSleepSensor, isTravelSensor } from './BriefSensors';
import { registerCatalog } from '../../../src/core/i18n.js';
import adminWords from '../../../src/i18n/en/admin';

registerCatalog('en', adminWords);

const mocked = api as unknown as Record<string, ReturnType<typeof vi.fn>>;

function sensor(entity_id: string, name: string, unit: string | null = 'min', device_class: string | null = 'duration'): EntityInfo {
  return {
    entity_id, domain: 'sensor', name, area_id: null, area_name: null, device_id: null, device_name: null,
    device_class, unit_of_measurement: unit, icon: null, entity_category: null, disabled: false, hidden: false,
  };
}

const HOUSE = [
  sensor('sensor.office_tower_travel_time', 'Sam - Office Tower Travel Time'),
  sensor('sensor.clinic_travel_time', 'Sam - Clinic Travel Time'),
  sensor('sensor.sam_leave_by', 'Sam Leave By', null, null),
  sensor('sensor.alex_sleep', 'Alex Sleep', null, null),
  sensor('sensor.alexs_phone_rem_sleep', 'Alex’s Phone REM Sleep'),
  sensor('sensor.alex_slept_last_night', 'Alex Slept Last Night'),
];

function person(slug: string, brief: Partial<PersonInfo['brief']> = {}): PersonInfo {
  return {
    id: `person_${slug}`, entity_id: `person.${slug}`, name: slug[0]!.toUpperCase() + slug.slice(1), revision: 3,
    brief: { travel_time: null, sleep_duration: null, everywhere: false, ...brief },
  } as PersonInfo;
}

function searchIn(entities: EntityInfo[]) {
  mocked.searchEntities!.mockImplementation(async ({ q }: { q: string }) => {
    const hits = entities.filter((e) => `${e.entity_id} ${e.name.toLowerCase()}`.includes(q));
    return { total: hits.length, entities: hits };
  });
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe('which sensors are offered', () => {
  it('a drive time, not a leave-by time', () => {
    expect(HOUSE.filter(isTravelSensor).map((e) => e.entity_id)).toEqual(['sensor.office_tower_travel_time', 'sensor.clinic_travel_time']);
  });

  it('how long they slept, not a sleep stage or asleep/awake', () => {
    expect(HOUSE.filter(isSleepSensor).map((e) => e.entity_id)).toEqual(['sensor.alex_slept_last_night']);
  });

  it('a distance is not a drive time', () => {
    expect(isTravelSensor(sensor('sensor.office_tower_travel_time', 'Office Tower', 'km', 'distance'))).toBe(false);
  });
});

describe('the notes', () => {
  it('asks to pick the person’s travel time sensor when Home Assistant has some, and saves the one tapped', async () => {
    searchIn(HOUSE);
    const sam = person('sam');
    mocked.updatePerson!.mockResolvedValue({ ...sam, brief: { ...sam.brief!, travel_time: 'sensor.office_tower_travel_time' } });
    const saved = vi.fn();
    render(<BriefSensorNotes people={[sam]} wants={{ travel_time: true, sleep_duration: false }} onPersonSaved={saved} />);
    expect(await screen.findByText(/Pick Sam’s travel time sensor so the brief can say when to leave\./)).toBeTruthy();
    expect(screen.queryByText(/Add a travel-time sensor/)).toBeNull();
    expect(screen.queryByRole('button', { name: /Leave By/ })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Use Sam - Office Tower Travel Time' }));
    await waitFor(() => expect(saved).toHaveBeenCalled());
    expect(mocked.updatePerson).toHaveBeenCalledWith(
      'person_sam',
      { brief: { travel_time: 'sensor.office_tower_travel_time', sleep_duration: null, everywhere: false }, entity_id: 'person.sam' },
      3,
    );
    expect(await screen.findByText('Sam’s brief says when to leave, from Sam - Office Tower Travel Time.')).toBeTruthy();
  });

  it('says to add one only when Home Assistant has none', async () => {
    searchIn([]);
    render(<BriefSensorNotes people={[person('sam'), person('alex')]} wants={{ travel_time: true, sleep_duration: false }} onPersonSaved={() => undefined} />);
    expect(await screen.findByText(/Add a travel-time sensor in Home Assistant/)).toBeTruthy();
    expect(screen.queryByText(/Pick/)).toBeNull();
    expect(screen.getAllByText(/Add a travel-time sensor/)).toHaveLength(1);
  });

  it('says nothing for a sensor already picked', async () => {
    searchIn(HOUSE);
    const { container } = render(
      <BriefSensorNotes
        people={[person('sam', { travel_time: 'sensor.clinic_travel_time' }), person('alex', { sleep_duration: 'sensor.alex_slept_last_night' })]}
        wants={{ travel_time: true, sleep_duration: true }}
        onPersonSaved={() => undefined}
      />,
    );
    // Alex has no drive time picked; Sam no sleep sensor.
    expect(await screen.findByText(/Pick Alex’s travel time sensor/)).toBeTruthy();
    expect(await screen.findByText(/Pick Sam’s sleep sensor/)).toBeTruthy();
    expect(screen.queryByText(/Pick Sam’s travel time sensor/)).toBeNull();
    expect(screen.queryByText(/Pick Alex’s sleep sensor/)).toBeNull();
    expect(container.querySelectorAll('[data-brief-sensor]')).toHaveLength(2);
  });

  it('offers the sensors that name the person first', async () => {
    searchIn([sensor('sensor.alex_work_travel_time', 'Alex - Work Travel Time'), ...HOUSE]);
    render(<BriefSensorNotes people={[person('sam')]} wants={{ travel_time: true, sleep_duration: false }} onPersonSaved={() => undefined} />);
    await screen.findByText(/Pick Sam’s travel time sensor/);
    expect(screen.getAllByRole('button').map((b) => b.textContent)).toEqual([
      'Use Sam - Office Tower Travel Time', 'Use Sam - Clinic Travel Time', 'Use Alex - Work Travel Time',
    ]);
  });
});
