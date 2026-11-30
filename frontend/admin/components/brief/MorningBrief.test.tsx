/**
 * Household → Morning brief: briefs as objects, in shadow mode. What these pin:
 * the empty state brings the brief in from Home Assistant; the editor is an
 * explicit form (Save, the Saved tick only after a 2xx, the unsaved guard);
 * "Run it now" is there and disabled while Home Assistant speaks; the words
 * and the shadow log sit beside it. Made-up people throughout.
 */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import type { Brief } from '../../api';

vi.mock('../../api', () => {
  class MockApiError extends Error {
    constructor(message: string, readonly status: number, readonly detail?: unknown) { super(message); }
  }
  return {
    ApiError: MockApiError,
    api: {
      listBriefs: vi.fn(),
      listPeople: vi.fn(async () => ({ people: [{ id: 'person_alex', entity_id: 'person.alex', name: 'Alex' }] })),
      listRooms: vi.fn(async () => ({ rooms: [{ id: 'kitchen', name: 'Kitchen', occupancy_sources: [], board_id: 'kitchen' }] })),
      listPanels: vi.fn(async () => ({ panels: [{ id: 'hall', name: 'Hall screen', room_id: 'kitchen', dashboard_id: null }] })),
      importBriefs: vi.fn(),
      createBrief: vi.fn(),
      saveBrief: vi.fn(),
      deleteBrief: vi.fn(),
      briefPreview: vi.fn(async () => ({
        person: 'person.alex', voice: 'short',
        words: { short: 'Good morning, Alex. 52° and rainy.', full: 'Good morning, Alex. 52° and rainy, high 58°.' },
        facts: [], now: { would: false, reason: 'it is after 11:00', sentence: 'Right now it would not: it is after 11:00.' },
      })),
      briefShadow: vi.fn(async () => ({
        entries: [
          { kind: 'home_assistant', at: '2026-11-02T06:44:00-05:00', date: '2026-11-02', person: 'person.alex', name: 'Alex', sentence: 'Home Assistant briefed Alex at 6:44.' },
          { kind: 'homeframe', at: '2026-11-02T06:42:00-05:00', date: '2026-11-02', person: 'person.alex', name: 'Alex', would: true, sentence: 'Would brief Alex in the Kitchen at 6:42.' },
        ],
        summary: { mornings: 1, matched: 1 },
      })),
      features: vi.fn(async () => ({ features: [], dependencies: [] })),
      searchEntities: vi.fn(async () => ({ entities: [], total: 0 })),
      listAreas: vi.fn(async () => ({ areas: [] })),
      listDomains: vi.fn(async () => ({ domains: [] })),
      listHaGroups: vi.fn(async () => ({ groups: {} })),
    },
  };
});

import { api } from '../../api';
import { ConfirmHost } from '../ui/confirm';
import { MorningBrief } from './MorningBrief';

const mocked = api as unknown as Record<string, ReturnType<typeof vi.fn>>;

function brief(over: Partial<Brief> = {}): Brief {
  return {
    id: 'alex-mornings', name: 'Alex’s mornings', on: true, people: ['person.alex'],
    sections: (['weather', 'events', 'leave_by', 'doors', 'car', 'bins', 'reminders', 'sleep'] as const).map((id) => ({ id, on: id === 'weather' || id === 'events' })),
    speaks: { on: true, voice: 'short' },
    when: { start: '05:00', end: '11:00', days: 'workdays', workday_entity: null, once_a_day: true, triggers: [], never_when: [], follow_entity: null },
    where: { screens: true, screen_rooms: [], tv_minutes: null, speakers: false, speaker_rooms: [], default_room: null, speak_for: {}, room_from: [], phones: false },
    mode: 'shadow', source: null, revision: 1,
    ...over,
  };
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe('the list', () => {
  it('offers to bring the brief in from Home Assistant when there is none', async () => {
    mocked.listBriefs!.mockResolvedValueOnce({ briefs: [] }).mockResolvedValueOnce({ briefs: [brief()] });
    mocked.importBriefs!.mockResolvedValue({ added: [brief()], kept: [] });
    render(<MorningBrief route={['brief']} go={() => undefined} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Bring in from Home Assistant' }));
    expect(await screen.findByText('Brought in one brief from Home Assistant. Home Assistant still speaks them.')).toBeTruthy();
    expect(await screen.findByText('Alex’s mornings')).toBeTruthy();
    expect(screen.getByText(/For Alex · 05:00–11:00 on workdays/)).toBeTruthy();
  });

  it('says so when Home Assistant has no morning brief', async () => {
    mocked.listBriefs!.mockResolvedValue({ briefs: [] });
    mocked.importBriefs!.mockResolvedValue({ added: [], kept: [] });
    render(<MorningBrief route={['brief']} go={() => undefined} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Bring in from Home Assistant' }));
    expect(await screen.findByText('No morning brief found in Home Assistant. Start one here instead.')).toBeTruthy();
  });

  it('says which person’s sensors the import picked, and asks for the rest by name', async () => {
    const leaving = brief({ sections: brief().sections.map((s) => ({ ...s, on: s.id === 'leave_by' || s.on })) });
    mocked.listBriefs!.mockResolvedValue({ briefs: [leaving] });
    mocked.searchEntities!.mockResolvedValue({
      total: 1,
      entities: [{ entity_id: 'sensor.office_tower_travel_time', domain: 'sensor', name: 'Office Tower Travel Time', unit_of_measurement: 'min', device_class: 'duration' }],
    });
    mocked.importBriefs!.mockResolvedValue({
      added: [], kept: ['alex-mornings'],
      people: [{ person: 'person.alex', set: { travel_time: 'sensor.office_tower_travel_time' }, kept: {}, found: {} }],
    });
    render(<MorningBrief route={['brief']} go={() => undefined} />);
    expect(await screen.findByText(/Pick Alex’s travel time sensor so the brief can say when to leave\./)).toBeTruthy();
    expect(screen.queryByText(/Add a travel-time sensor/)).toBeNull();
    fireEvent.click(await screen.findByRole('button', { name: 'Bring in from Home Assistant' }));
    expect(await screen.findByText('Those briefs are already here. Also picked Alex’s travel time as Home Assistant’s brief uses.')).toBeTruthy();
  });
});

describe('the editor', () => {
  it('saves only on Save and ticks Saved after a 2xx', async () => {
    mocked.listBriefs!.mockResolvedValue({ briefs: [brief()] });
    mocked.saveBrief!.mockImplementation(async (b: Brief) => ({ brief: { ...b, revision: b.revision + 1 } }));
    render(<MorningBrief route={['brief', 'alex-mornings']} go={() => undefined} />);
    const save = await screen.findByRole('button', { name: 'Save brief' });
    expect((save as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByRole('switch', { name: 'How they slept' }));
    expect(mocked.saveBrief).not.toHaveBeenCalled();
    expect((save as HTMLButtonElement).disabled).toBe(false);
    fireEvent.click(save);
    await waitFor(() => expect(mocked.saveBrief).toHaveBeenCalledTimes(1));
    const sent = mocked.saveBrief!.mock.calls[0]![0] as Brief;
    expect(sent.sections.find((s) => s.id === 'sleep')?.on).toBe(true);
    expect(sent.mode).toBe('shadow');
    expect(await screen.findByText('Saved')).toBeTruthy();
  });

  it('keeps the edit and shows the error when the save fails', async () => {
    mocked.listBriefs!.mockResolvedValue({ briefs: [brief()] });
    mocked.saveBrief!.mockRejectedValue(new Error('when: the window has to end after it starts'));
    render(<MorningBrief route={['brief', 'alex-mornings']} go={() => undefined} />);
    fireEvent.click(await screen.findByRole('switch', { name: 'How they slept' }));
    fireEvent.click(screen.getByRole('button', { name: 'Save brief' }));
    expect(await screen.findByText('when: the window has to end after it starts')).toBeTruthy();
    expect(screen.queryByText('Saved')).toBeNull();
    expect((screen.getByRole('switch', { name: 'How they slept' }) as HTMLElement).getAttribute('aria-checked')).toBe('true');
  });

  it('offers the latest version when the brief was saved elsewhere', async () => {
    const latest = brief({ name: 'Renamed elsewhere', revision: 5 });
    mocked.listBriefs!.mockResolvedValueOnce({ briefs: [brief()] }).mockResolvedValue({ briefs: [latest] });
    const stale = Object.assign(new Error('changed'), { status: 409 });
    mocked.saveBrief!.mockRejectedValue(stale);
    render(<><ConfirmHost /><MorningBrief route={['brief', 'alex-mornings']} go={() => undefined} /></>);
    fireEvent.click(await screen.findByRole('switch', { name: 'How they slept' }));
    fireEvent.click(screen.getByRole('button', { name: 'Save brief' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Load the latest' }));
    expect(await screen.findByText('Loaded the latest version.')).toBeTruthy();
    expect(screen.getByRole('heading', { name: 'Renamed elsewhere' })).toBeTruthy();
  });

  it('sends a room without a speaker to the room it speaks in', async () => {
    mocked.listRooms!.mockResolvedValueOnce({ rooms: [
      { id: 'kitchen', name: 'Kitchen', occupancy_sources: [], board_id: 'kitchen' },
      { id: 'dining', name: 'Dining room', occupancy_sources: [], board_id: null },
    ] });
    mocked.listBriefs!.mockResolvedValue({ briefs: [brief({
      where: { screens: true, screen_rooms: [], tv_minutes: null, speakers: true, speaker_rooms: ['kitchen'], default_room: 'kitchen', speak_for: {}, room_from: [{ entity: 'sensor.alex_room', unless: null }], phones: false },
    })] });
    mocked.saveBrief!.mockImplementation(async (b: Brief) => ({ brief: { ...b, revision: b.revision + 1 } }));
    render(<MorningBrief route={['brief', 'alex-mornings']} go={() => undefined} />);
    const dining = await screen.findByRole('combobox', { name: 'Dining room' });
    expect(screen.getByText(/same sensor as Home Assistant’s brief/)).toBeTruthy();
    fireEvent.change(dining, { target: { value: 'kitchen' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save brief' }));
    await waitFor(() => expect(mocked.saveBrief).toHaveBeenCalledTimes(1));
    expect((mocked.saveBrief!.mock.calls[0]![0] as Brief).where.speak_for).toEqual({ dining: 'kitchen' });
  });

  it('will not save a start with no sensor', async () => {
    mocked.listBriefs!.mockResolvedValue({ briefs: [brief()] });
    render(<MorningBrief route={['brief', 'alex-mornings']} go={() => undefined} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Add' }));
    expect((screen.getByRole('button', { name: 'Save brief' }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText('Pick a sensor or a time for each start, then save.')).toBeTruthy();
  });

  it('moves a section up', async () => {
    mocked.listBriefs!.mockResolvedValue({ briefs: [brief()] });
    render(<MorningBrief route={['brief', 'alex-mornings']} go={() => undefined} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Move Their first events up' }));
    const names = screen.getAllByRole('switch').map((el) => el.getAttribute('aria-label'));
    expect(names.indexOf('Their first events')).toBeLessThan(names.indexOf('The weather'));
  });

  it('shows the words, the shadow log and a disabled Run it now', async () => {
    mocked.listBriefs!.mockResolvedValue({ briefs: [brief()] });
    render(<MorningBrief route={['brief', 'alex-mornings']} go={() => undefined} />);
    expect(await screen.findByText('Good morning, Alex. 52° and rainy.')).toBeTruthy();
    fireEvent.click(screen.getAllByRole('button', { name: 'Full' }).at(-1)!);
    expect(screen.getByText('Good morning, Alex. 52° and rainy, high 58°.')).toBeTruthy();
    expect(screen.getByText('Right now it would not: it is after 11:00.')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Run it now' }).getAttribute('aria-disabled')).toBe('true');
    expect(screen.getByText('Matched Home Assistant on 1 of 1 morning.')).toBeTruthy();
    expect(screen.getByText('Would brief Alex in the Kitchen at 6:42.')).toBeTruthy();
    // The device frame shows the morning, for Alex.
    const frame = await screen.findByTitle('Hall screen, showing Alex’s morning brief');
    expect(frame.getAttribute('src')).toBe('/dashboards/kitchen?phase=day&morning=1&person=person.alex');
  });
});
