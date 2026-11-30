/**
 * Alerts — what the panels are allowed to worry about, against a stubbed API.
 *
 * The behaviours worth pinning are the ones the screen exists to guarantee:
 * the live list says what a wall is showing right now, with how long; the
 * rules table shows each rule's on/off state; the enable checkbox is
 * optimistic and rolls back if the save fails, so it never lies about what the
 * panels are doing; a preset is a one-click create of the *right shape*; the
 * editor refuses the one thing the server refuses (no states); and delete
 * asks first.
 *
 * The api is partially mocked so the real `ApiError` survives — the rollback
 * path checks `error instanceof ApiError`, and a mocked class would make that
 * branch dead.
 */

import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { AlertRule, LiveAlert } from '../api';

const { listAlerts, liveAlerts, saveAlert, deleteAlert, searchEntities, listAreas, listDomains } =
  vi.hoisted(() => ({
    listAlerts: vi.fn(),
    liveAlerts: vi.fn(),
    saveAlert: vi.fn(),
    deleteAlert: vi.fn(),
    searchEntities: vi.fn(),
    listAreas: vi.fn(),
    listDomains: vi.fn(),
  }));

vi.mock('../api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../api')>();
  return {
    ...real,
    api: { ...real.api, listAlerts, liveAlerts, saveAlert, deleteAlert, searchEntities, listAreas, listDomains },
  };
});

// Imported after the mock so the component and the picker see the stubbed api.
import { ApiError } from '../api';
import { _resetEntityCache } from './EntityPicker';
import { Alerts } from './Alerts';

const doorUnlocked: AlertRule = {
  id: 'doors_unlocked',
  name: 'Door unlocked',
  enabled: true,
  severity: 'warning',
  entity_ids: [],
  domain: 'lock',
  device_classes: [],
  exclude: ['car'],
  states: ['unlocked'],
  delay_seconds: 300,
  text: '{name} is unlocked',
};

const smoke: AlertRule = {
  id: 'safety',
  name: 'Smoke, gas or water',
  enabled: false,
  severity: 'critical',
  entity_ids: ['binary_sensor.freezer_door'],
  domain: 'binary_sensor',
  device_classes: ['smoke', 'gas', 'moisture'],
  exclude: [],
  states: ['on'],
  delay_seconds: 0,
  text: '{name}',
};

const frontDoor: LiveAlert = {
  rule_id: 'doors_unlocked',
  entity_id: 'lock.front_door',
  text: 'Front door is unlocked',
  severity: 'warning',
  seconds: 720,
};

function seed(rules: AlertRule[] = [doorUnlocked, smoke], live: LiveAlert[] = []) {
  listAlerts.mockResolvedValue({ alerts: rules });
  liveAlerts.mockResolvedValue({ alerts: live });
}

beforeEach(() => {
  vi.clearAllMocks();
  _resetEntityCache();
  searchEntities.mockResolvedValue({ total: 0, entities: [] });
  listAreas.mockResolvedValue({ areas: [] });
  listDomains.mockResolvedValue({ domains: [] });
  saveAlert.mockResolvedValue(doorUnlocked);
  deleteAlert.mockResolvedValue({ deleted: 'doors_unlocked' });
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe('live now', () => {
  it('says nothing is wrong when nothing is', async () => {
    seed([doorUnlocked], []);
    render(<Alerts />);
    expect(await screen.findByText('Nothing is wrong.')).toBeTruthy();
  });

  it('lists what a wall is showing, with its severity, entity and how long', async () => {
    seed([doorUnlocked], [frontDoor]);
    render(<Alerts />);
    const list = await screen.findByTestId('live-alerts');
    expect(within(list).getByText('Front door is unlocked')).toBeTruthy();
    expect(within(list).getByText('Front door')).toBeTruthy();
    expect(within(list).getByText('warning')).toBeTruthy();
    // Minutes, because nobody thinks about a door in seconds.
    expect(within(list).getByText('for 12 min')).toBeTruthy();
  });
});

describe('the rule table', () => {
  it('renders each rule with its on/off state, what it watches and its delay', async () => {
    seed();
    render(<Alerts />);

    expect(await screen.findByText('Door unlocked')).toBeTruthy();
    // By role, not text: the preset row offers the same name as a button.
    expect(screen.getByRole('cell', { name: 'Smoke, gas or water' })).toBeTruthy();

    const on = screen.getByLabelText('Door unlocked enabled') as HTMLInputElement;
    const off = screen.getByLabelText('Smoke, gas or water enabled') as HTMLInputElement;
    expect(on.checked).toBe(true);
    expect(off.checked).toBe(false);

    // The delay is read back in minutes; zero is said as "at once", because
    // right for a smoke alarm and wrong for a door is invisible otherwise.
    expect(screen.getByText('after 5 min')).toBeTruthy();
    expect(screen.getByText('at once')).toBeTruthy();
    // The explicit list is a count beside the kind, not an id dump.
    expect(screen.getByText('1 entity')).toBeTruthy();
  });
});

describe('the enable checkbox', () => {
  it('flips optimistically and rolls back when the save fails', async () => {
    seed([doorUnlocked]);
    saveAlert.mockRejectedValueOnce(new ApiError('store unwritable', 500));
    render(<Alerts />);

    const box = (await screen.findByLabelText('Door unlocked enabled')) as HTMLInputElement;
    expect(box.checked).toBe(true);

    fireEvent.click(box);

    // The save was attempted with the flipped value, against the rule's id…
    await waitFor(() => expect(saveAlert).toHaveBeenCalled());
    expect(saveAlert.mock.calls[0]?.[0]).toBe('doors_unlocked');
    expect((saveAlert.mock.calls[0]?.[1] as AlertRule).enabled).toBe(false);

    // …and because it failed, the checkbox returns to on rather than lying.
    await waitFor(() =>
      expect((screen.getByLabelText('Door unlocked enabled') as HTMLInputElement).checked).toBe(true),
    );
    expect(screen.getByRole('alert').textContent).toBe('store unwritable');
  });
});

describe('the editor', () => {
  it('opens under the row with the delay in minutes, and refuses a rule with no states', async () => {
    seed([doorUnlocked]);
    render(<Alerts />);
    await screen.findByText('Door unlocked');

    fireEvent.click(screen.getByRole('button', { name: 'Edit' }));

    // Minutes, because nobody thinks about a door in seconds.
    const delay = screen.getByLabelText(/Only after/) as HTMLInputElement;
    expect(delay.value).toBe('5');
    expect(screen.getByText('minutes')).toBeTruthy();

    const states = screen.getByLabelText(/Alert when the state is/) as HTMLInputElement;
    expect(states.value).toBe('unlocked');
    fireEvent.change(states, { target: { value: '' } });

    // The one rule the server refuses. Saying so here beats a 422.
    expect(screen.getByText('Needs at least one state to watch for')).toBeTruthy();
    expect((screen.getByRole('button', { name: 'Save' }) as HTMLButtonElement).disabled).toBe(true);

    fireEvent.change(states, { target: { value: 'unlocked, jammed' } });
    expect((screen.getByRole('button', { name: 'Save' }) as HTMLButtonElement).disabled).toBe(false);
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));

    await waitFor(() => expect(saveAlert).toHaveBeenCalled());
    expect((saveAlert.mock.calls[0]?.[1] as AlertRule).states).toEqual(['unlocked', 'jammed']);
    expect(await screen.findByText('Saved')).toBeTruthy();
  });

  it('round-trips notify and where it goes', async () => {
    // Two panels sat dark for a week with the chip on every wall; the same
    // rule can now reach a phone, and the box that says so must save.
    seed([doorUnlocked]);
    render(<Alerts />);
    await screen.findByText('Door unlocked');
    fireEvent.click(screen.getByRole('button', { name: 'Edit' }));

    expect(screen.queryByLabelText(/Notify through/)).toBeNull();
    fireEvent.click(screen.getByLabelText('Also notify in Home Assistant'));
    const through = screen.getByLabelText(/Notify through/) as HTMLInputElement;
    expect(through.value).toBe('persistent_notification');
    fireEvent.change(through, { target: { value: 'notify.mobile_app_phone' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));

    await waitFor(() => expect(saveAlert).toHaveBeenCalled());
    const saved = saveAlert.mock.calls[0]?.[1] as AlertRule;
    expect(saved.notify).toBe(true);
    expect(saved.notify_service).toBe('notify.mobile_app_phone');
  });

  it('deletes only after the confirm', async () => {
    seed([doorUnlocked]);
    const confirm = vi.spyOn(window, 'confirm');
    render(<Alerts />);
    await screen.findByText('Door unlocked');

    confirm.mockReturnValueOnce(false);
    fireEvent.click(screen.getByRole('button', { name: 'Delete' }));
    await waitFor(() => expect(confirm).toHaveBeenCalled());
    expect(deleteAlert).not.toHaveBeenCalled();

    confirm.mockReturnValueOnce(true);
    fireEvent.click(screen.getByRole('button', { name: 'Delete' }));
    await waitFor(() => expect(deleteAlert).toHaveBeenCalledWith('doors_unlocked'));
  });
});

describe('the presets', () => {
  it('one-click creates the right shape for a lock left unlocked', async () => {
    seed([]);
    render(<Alerts />);
    await screen.findByText(/No alert rules yet/);

    fireEvent.click(screen.getByRole('button', { name: 'A lock left unlocked' }));

    await waitFor(() => expect(saveAlert).toHaveBeenCalled());
    const [id, created] = saveAlert.mock.calls[0] as [string, AlertRule];
    expect(id).toBe('a_lock_left_unlocked');
    expect(created.domain).toBe('lock');
    expect(created.states).toEqual(['unlocked']);
    // The delay is the feature: a lock that is unlocked is somebody coming in.
    expect(created.delay_seconds).toBe(300);
    expect(created.severity).toBe('warning');
    expect(created.enabled).toBe(true);
  });
});
