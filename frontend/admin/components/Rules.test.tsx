/**
 * Rules — the reactive layer's screen (FR-R-7), against a stubbed API.
 *
 * The behaviours worth pinning are the ones the screen exists to guarantee:
 * the list shows each rule's on/off state; the enable checkbox is optimistic
 * and rolls back if the save fails, so it never lies about what the engine is
 * doing; a preset is a one-click create of the *right shape*, not a blank
 * form; and Test reports the panels a rule actually reached.
 *
 * The api is partially mocked so the real `ApiError` survives — the rollback
 * path checks `error instanceof ApiError`, and a mocked class would make that
 * branch dead.
 */

import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import type { ContextRule, DashboardSummary } from '../api';

const {
  listRules,
  ruleEngineStatus,
  saveRule,
  deleteRule,
  testRule,
  ruleHistory,
  listRooms,
  listPanels,
  listCameras,
  searchEntities,
  listAreas,
  listDomains,
} = vi.hoisted(() => ({
  listRules: vi.fn(),
  ruleEngineStatus: vi.fn(),
  saveRule: vi.fn(),
  deleteRule: vi.fn(),
  testRule: vi.fn(),
  ruleHistory: vi.fn(),
  listRooms: vi.fn(),
  listPanels: vi.fn(),
  listCameras: vi.fn(),
  searchEntities: vi.fn(),
  listAreas: vi.fn(),
  listDomains: vi.fn(),
}));

vi.mock('../api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../api')>();
  return {
    ...real,
    api: {
      ...real.api,
      listRules,
      ruleEngineStatus,
      saveRule,
      deleteRule,
      testRule,
      ruleHistory,
      listRooms,
      listPanels,
      listCameras,
      searchEntities,
      listAreas,
      listDomains,
    },
  };
});

// Imported after the mock so the component and the picker see the stubbed api.
import { ApiError } from '../api';
import { _resetEntityCache } from './EntityPicker';
import { Rules } from './Rules';

const doorbell: ContextRule = {
  id: 'doorbell',
  name: 'Doorbell shows the camera',
  enabled: true,
  trigger: { type: 'entity_state', entity_id: 'binary_sensor.doorbell', to: 'on' },
  conditions: [],
  action: { type: 'popup_widget', widget: { type: 'camera', config: {} }, duration: 45, dismiss_on: 'tap' },
  scope: { kind: 'global' },
  priority: 10,
  cooldown: 15,
  quiet_hours: { start: '22:00', end: '07:00', override: true },
};

const motion: ContextRule = {
  id: 'motion',
  name: 'Motion wakes the screen',
  enabled: false,
  trigger: { type: 'entity_state', entity_id: 'binary_sensor.hall_motion', to: 'on' },
  conditions: [],
  action: { type: 'wake_screen' },
  scope: { kind: 'occupied-room' },
  priority: 0,
  cooldown: 30,
  quiet_hours: { start: '22:00', end: '07:00', override: false },
};

const boards: DashboardSummary[] = [
  { id: 'home', name: 'Home', profile_id: 'pi', type: 'standard',
    version: 3, updated_at: '', published: true, widget_count: 5 },
];

function seed(rules: ContextRule[] = [doorbell, motion]) {
  listRules.mockResolvedValue({ rules });
  ruleEngineStatus.mockResolvedValue({
    rules_loaded: rules.length,
    fired: 7,
    suppressed: 1,
    connected_panels: ['kitchen', 'desk'],
  });
}

beforeEach(() => {
  vi.clearAllMocks();
  _resetEntityCache();
  // The pickers and the targeting lists load through the same api module; give
  // them empty answers rather than letting their fetches reject noisily.
  listRooms.mockResolvedValue({ rooms: [] });
  listPanels.mockResolvedValue({ panels: [] });
  listCameras.mockResolvedValue({ configured: false, cameras: [] });
  searchEntities.mockResolvedValue({ total: 0, entities: [] });
  listAreas.mockResolvedValue({ areas: [] });
  listDomains.mockResolvedValue({ domains: [] });
  saveRule.mockResolvedValue(doorbell);
  testRule.mockResolvedValue({ ok: true, panels_reached: 0 });
  ruleHistory.mockResolvedValue({ history: [] });
});

describe('the rule list', () => {
  it('renders each rule with its on/off state and the live engine line', async () => {
    seed();
    render(<Rules dashboards={boards} />);

    expect(await screen.findByText('Doorbell shows the camera')).toBeTruthy();
    expect(screen.getByText('Motion wakes the screen')).toBeTruthy();

    const on = screen.getByLabelText('Doorbell shows the camera enabled') as HTMLInputElement;
    const off = screen.getByLabelText('Motion wakes the screen enabled') as HTMLInputElement;
    expect(on.checked).toBe(true);
    expect(off.checked).toBe(false);

    // The engine's own read-out, not a count of the list — it is the honest
    // check that an enabled rule is a rule the engine is actually loaded on.
    expect(screen.getByTestId('engine-status').textContent).toMatch(/2 rules loaded/);
  });
});

describe('the enable checkbox', () => {
  it('flips optimistically and rolls back when the save fails', async () => {
    seed([doorbell]);
    saveRule.mockRejectedValueOnce(new ApiError('engine unreachable', 500));
    render(<Rules dashboards={boards} />);

    const box = (await screen.findByLabelText(
      'Doorbell shows the camera enabled',
    )) as HTMLInputElement;
    expect(box.checked).toBe(true);

    fireEvent.click(box);

    // The save was attempted with the flipped value…
    await waitFor(() => expect(saveRule).toHaveBeenCalled());
    expect((saveRule.mock.calls[0]?.[0] as ContextRule).enabled).toBe(false);

    // …and because it failed, the checkbox returns to on rather than lying.
    await waitFor(() =>
      expect(
        (screen.getByLabelText('Doorbell shows the camera enabled') as HTMLInputElement).checked,
      ).toBe(true),
    );
    expect(screen.getByText('engine unreachable')).toBeTruthy();
  });
});

describe('an empty list', () => {
  it('is an empty state whose action opens the add form', async () => {
    seed([]);
    const { container } = render(<Rules dashboards={boards} />);
    await screen.findByText('No rules yet');
    const empty = container.querySelector('[data-empty-state]') as HTMLElement;
    expect(empty).toBeTruthy();
    expect(within(empty).getByRole('button', { name: 'Add a rule' })).toBeTruthy();
  });
});

describe('the presets', () => {
  it('one-click creates the right shape for the doorbell reaction', async () => {
    seed([]);
    render(<Rules dashboards={boards} />);
    await screen.findByText(/No rules yet/);

    fireEvent.click(screen.getByRole('button', { name: /Doorbell → show the camera/i }));

    await waitFor(() => expect(saveRule).toHaveBeenCalled());
    const created = saveRule.mock.calls[0]?.[0] as ContextRule;
    // The mechanism is built; only the trigger entity is left blank to fill in.
    expect(created.trigger.to).toBe('on');
    expect(created.trigger.entity_id).toBeNull();
    expect(created.action.type).toBe('popup_widget');
    expect(created.action.widget).toBeTruthy();
    // A doorbell is the rule that *is* allowed to wake you at 3am.
    expect(created.quiet_hours?.override).toBe(true);
    expect(created.enabled).toBe(true);
    expect(created.id).toBe('doorbell_shows_the_camera');
  });

  it('creates the occupied-room wake shape from the motion preset', async () => {
    seed([]);
    render(<Rules dashboards={boards} />);
    await screen.findByText(/No rules yet/);

    fireEvent.click(screen.getByRole('button', { name: /Motion → wake the screen/i }));

    await waitFor(() => expect(saveRule).toHaveBeenCalled());
    const created = saveRule.mock.calls[0]?.[0] as ContextRule;
    expect(created.action.type).toBe('wake_screen');
    expect(created.scope.kind).toBe('occupied-room');
    // Motion, unlike the doorbell, does not override the quiet window.
    expect(created.quiet_hours?.override).toBe(false);
  });
});

describe('Test', () => {
  it('reports the panels a rule reached', async () => {
    seed([doorbell]);
    testRule.mockResolvedValue({ ok: true, panels_reached: 3 });
    render(<Rules dashboards={boards} />);
    await screen.findByText('Doorbell shows the camera');

    fireEvent.click(screen.getByRole('button', { name: 'Test' }));

    expect(await screen.findByText(/reached 3 panels/)).toBeTruthy();
    expect(testRule).toHaveBeenCalledWith('doorbell');
  });
});

// --- the camera rule and the house-wide shapes --------------------------------

const CAMERAS = [
  { name: 'gate_cam', enabled: true, streams: [], default_stream: null, substream: null,
    live_height: null, has_audio: false, label: 'Gate' },
  { name: 'path_cam', enabled: true, streams: [], default_stream: null, substream: null,
    live_height: null, has_audio: false, label: 'Front door' },
];

function cameraRule(): ContextRule {
  return {
    id: 'visitors',
    name: 'Someone at a camera shows it where people are',
    enabled: true,
    trigger: { type: 'frigate', entity_id: null, to: null },
    conditions: [],
    action: { type: 'camera_alert' },
    scope: { kind: 'occupied-room' },
    priority: 10,
    cooldown: 60,
    quiet_hours: null,
    camera: {
      cameras: ['gate_cam', 'path_cam'], labels: ['person', 'package'], min_score: 0.8,
      require_zone: true, verify: 'frigate', ai_provider: null, strict_score: 0.85,
      pause_while: null, pause_state: 'on', show_instead: {}, skip_known_faces: true,
      face_window_seconds: 90, seconds: 120, announce_script: null,
      announce_message: "Someone's at the {place}.", notify_service: null, popup_on_walls: false,
    },
  };
}

async function presetSaves(name: RegExp): Promise<ContextRule> {
  seed([]);
  render(<Rules dashboards={boards} />);
  await screen.findByText(/No rules yet/);
  fireEvent.click(screen.getByRole('button', { name }));
  await waitFor(() => expect(saveRule).toHaveBeenCalled());
  return saveRule.mock.calls[0]?.[0] as ContextRule;
}

describe('the camera preset', () => {
  it('creates a camera rule with every extra off and nothing of a house filled in', async () => {
    const created = await presetSaves(/Person at a camera → show it where people are/);
    expect(created.trigger.type).toBe('frigate');
    expect(created.action.type).toBe('camera_alert');
    expect(created.camera?.cameras).toEqual([]);
    expect(created.camera?.labels).toEqual(['person', 'package']);
    expect(created.camera?.min_score).toBe(0.8);
    expect(created.camera?.verify).toBe('frigate');
    expect(created.camera?.ai_provider).toBeNull();
    expect(created.camera?.pause_while).toBeNull();
    expect(created.camera?.announce_script).toBeNull();
    expect(created.camera?.notify_service).toBeNull();
    expect(created.camera?.show_instead).toEqual({});
    expect(created.cooldown).toBe(60);
  });
});

describe('the camera rule form', () => {
  async function openEditor(rule: ContextRule = cameraRule()) {
    seed([rule]);
    listCameras.mockResolvedValue({ configured: true, cameras: CAMERAS });
    render(<Rules dashboards={boards} />);
    await screen.findByText(rule.name);
    fireEvent.click(screen.getByRole('button', { name: 'Edit' }));
    await screen.findByRole('group', { name: 'Camera list' });
  }

  it('reads as a camera rule in the list', async () => {
    seed([cameraRule()]);
    render(<Rules dashboards={boards} />);
    await screen.findByText(cameraRule().name);
    expect(screen.getByText('gate_cam, path_cam')).toBeTruthy();
    expect(screen.getByText('show the camera where people are')).toBeTruthy();
    expect(screen.getByText('rooms in use, screen on')).toBeTruthy();
  });

  it('picks cameras from Frigate’s list by the household’s names', async () => {
    await openEditor({ ...cameraRule(), camera: { ...cameraRule().camera!, cameras: [] } });
    const gate = screen.getByLabelText('Gate') as HTMLInputElement;
    expect(gate.checked).toBe(false);
    expect(screen.getByText(/Pick a camera/)).toBeTruthy();
    fireEvent.click(gate);
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(saveRule).toHaveBeenCalled());
    expect((saveRule.mock.calls[0]?.[0] as ContextRule).camera?.cameras).toEqual(['gate_cam']);
  });

  it('pairs two cameras so one shows for both', async () => {
    await openEditor();
    fireEvent.change(screen.getByLabelText('Gate shows'), { target: { value: 'path_cam' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(saveRule).toHaveBeenCalled());
    expect((saveRule.mock.calls[0]?.[0] as ContextRule).camera?.show_instead).toEqual({
      gate_cam: 'path_cam',
    });
  });

  it('asks for the AI provider only when the AI check is chosen', async () => {
    await openEditor();
    expect(screen.queryByLabelText(/^AI provider/)).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'AI check' }));
    fireEvent.change(screen.getByLabelText(/^AI provider/), { target: { value: 'vision-provider' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(saveRule).toHaveBeenCalled());
    const saved = (saveRule.mock.calls[0]?.[0] as ContextRule).camera!;
    expect(saved.verify).toBe('ai');
    expect(saved.ai_provider).toBe('vision-provider');
  });

  it('holds Save until a phone push names a notify action', async () => {
    await openEditor();
    fireEvent.change(screen.getByLabelText(/^Push to a phone/), { target: { value: 'notify.' } });
    expect((screen.getByRole('button', { name: 'Save' }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(screen.getByLabelText(/^Push to a phone/), { target: { value: 'notify.family_phones' } });
    expect((screen.getByRole('button', { name: 'Save' }) as HTMLButtonElement).disabled).toBe(false);
  });

  it('shows what the rule decided lately, with the reasons', async () => {
    ruleHistory.mockResolvedValue({
      history: [{ at: 1_800_000_000, rule_id: 'visitors', outcome: 'skipped',
                  reason: 'Alex lives here (face recognised)' }],
    });
    await openEditor();
    expect(await screen.findByText('Alex lives here (face recognised)')).toBeTruthy();
    expect(ruleHistory).toHaveBeenCalledWith('visitors');
  });
});

describe('the engine box', () => {
  it('lists the latest decisions under the rule they belong to', async () => {
    seed([cameraRule()]);
    ruleEngineStatus.mockResolvedValue({
      rules_loaded: 1, fired: 1, suppressed: 0, connected_panels: [],
      recent: [{ at: 1_800_000_000, rule_id: 'visitors', outcome: 'fired',
                 reason: 'shown in Lounge, confirmed by the AI check' }],
    });
    render(<Rules dashboards={boards} />);
    const recent = await screen.findByTestId('engine-recent');
    expect(recent.textContent).toContain('shown in Lounge, confirmed by the AI check');
    expect(recent.textContent).toContain('did it');
  });
});

describe('the house-wide shapes', () => {
  it('a delivered package leaves a note on every screen', async () => {
    const created = await presetSaves(/Package delivered → note on screens/);
    expect(created.action).toMatchObject({ type: 'note', message: 'A package was delivered' });
    expect(created.scope.kind).toBe('global');
    expect(created.trigger.to).toBe('on');
  });

  it('a door open after dark raises an alert, only once it is dark', async () => {
    const created = await presetSaves(/Door or garage open after dark → alert/);
    expect(created.action).toMatchObject({ type: 'house_alert', title: 'Left open after dark' });
    expect(created.conditions).toEqual([
      { type: 'entity_state', entity_id: 'sun.sun', state: 'below_horizon' },
    ]);
    expect(created.trigger).toMatchObject({ to: 'open', for_seconds: 120 });
  });

  it('a finished appliance is a power sensor dropping below a line, then a note', async () => {
    const created = await presetSaves(/Appliance finished → note on every screen/);
    expect(created.trigger).toMatchObject({ below: 5, to: null, for_seconds: 120 });
    expect(created.action.type).toBe('note');
  });

  it('a pet outside too long is an alert after it has held', async () => {
    const created = await presetSaves(/Pet outside too long → alert/);
    expect(created.trigger).toMatchObject({ to: 'on', for_seconds: 1200 });
    expect(created.action).toMatchObject({ type: 'house_alert', kind: 'dogs' });
  });

  it('the first one up brings the morning brief, in the morning, once', async () => {
    const created = await presetSaves(/First person up → morning brief/);
    expect(created.action.type).toBe('morning_brief');
    expect(created.conditions).toEqual([{ type: 'time_window', after: '05:00', before: '10:00' }]);
    expect(created.cooldown).toBe(43200);
  });

  it('the editor reads a numeric trigger as “drops below”', async () => {
    const appliance: ContextRule = {
      ...motion,
      id: 'washer',
      name: 'Washer leaves a note',
      enabled: true,
      trigger: { type: 'entity_state', entity_id: 'sensor.washer_power', to: null, below: 5 },
      action: { type: 'note', message: 'The washer is done', hours: 4 },
    };
    seed([appliance]);
    render(<Rules dashboards={boards} />);
    expect(await screen.findByText('drops below')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Edit' }));
    const below = (await screen.findByLabelText(/^Drops below/)) as HTMLInputElement;
    expect(below.value).toBe('5');
    fireEvent.change(screen.getByLabelText('Note'), { target: { value: '' } });
    expect((screen.getByRole('button', { name: 'Save' }) as HTMLButtonElement).disabled).toBe(true);
  });

  it('keeps a time window as its own row, untouched by an entity condition', async () => {
    const morning: ContextRule = {
      ...motion,
      id: 'morning',
      name: 'Morning brief',
      enabled: true,
      conditions: [{ type: 'time_window', after: '05:00', before: '10:00' }],
      action: { type: 'morning_brief' },
    };
    seed([morning]);
    render(<Rules dashboards={boards} />);
    await screen.findByText('Morning brief');
    fireEvent.click(screen.getByRole('button', { name: 'Edit' }));
    expect(((await screen.findByLabelText('Condition 1 from')) as HTMLInputElement).value).toBe('05:00');
    fireEvent.click(screen.getByRole('button', { name: 'Add a condition' }));
    fireEvent.change(screen.getByLabelText('Condition 2 value'), { target: { value: 'home' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(saveRule).toHaveBeenCalled());
    expect((saveRule.mock.calls[0]?.[0] as ContextRule).conditions).toEqual([
      { type: 'time_window', after: '05:00', before: '10:00' },
      { type: 'entity_state', entity_id: null, state: 'home', state_not: null },
    ]);
  });
});
