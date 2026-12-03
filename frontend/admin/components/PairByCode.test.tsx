/**
 * "Enter the code on the screen": the code finds the waiting device, the
 * admin says what it becomes, and the claim is sent — never a key.
 */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
  pairLookup: vi.fn(),
  pairClaim: vi.fn(),
  listRooms: vi.fn(),
  listPanels: vi.fn(),
  listDashboards: vi.fn(),
  starterPreview: vi.fn(),
  makeStarter: vi.fn(),
  listTvs: vi.fn(),
  listUsers: vi.fn(),
}));

vi.mock('../api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../api')>();
  const { listTvs: _tvs, ...api } = mocks;
  return { ...real, api: { ...real.api, ...api } };
});
vi.mock('../tvhub', async (importOriginal) => {
  const real = await importOriginal<typeof import('../tvhub')>();
  return { ...real, tvHub: { ...real.tvHub, listTvs: mocks.listTvs } };
});

import { registerCatalog } from '../../src/core/i18n.js';
import adminWords from '../../src/i18n/en/admin.json';
import { formatCode, formatSetupKey, newId, PairByCode } from './PairByCode';

registerCatalog('en', adminWords);

const PREVIEW = {
  scope: 'room', room: { id: 'hall', name: 'Hall' }, board_id: 'hall-window', kind: 'hallway', template: 'hallway',
  tiles: [{ kind: 'light', label: 'Hall lights' }], scenes: ['Bright'], notes: ['doors_status'],
  house: { weather: true, calendars: 1, people: 2, doors: 1, cameras: 0 },
  state: 'none', current_board: null, choice: null, accepted: false, can_make: true,
};

const WAITING = { kind: 'browser', kind_label: 'A browser', label: 'Chromium on Linux', address: '192.0.2.40', expires_in: 540 };

describe('pairing a screen by its code', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mocks.listRooms.mockResolvedValue({ rooms: [
      { id: 'hall', name: 'Hall', occupancy_sources: [], board_id: null },
      { id: 'kitchen', name: 'Kitchen', occupancy_sources: [], board_id: 'kitchen-window' },
    ] });
    mocks.listPanels.mockResolvedValue({ panels: [
      { id: 'wall', name: 'Wall', kind: 'agent' },
      { id: 'tab', name: 'Fully tab', kind: 'fully' },
    ] });
    mocks.listDashboards.mockResolvedValue({ dashboards: [{ id: 'kitchen-window', name: 'Kitchen (window)', kind: 'window' }] });
    mocks.starterPreview.mockImplementation((scope: string) => Promise.resolve(
      scope === 'house' ? { ...PREVIEW, scope: 'house', room: null, board_id: 'house-window' } : PREVIEW,
    ));
    mocks.makeStarter.mockImplementation((scope: string) => Promise.resolve({ ...PREVIEW, ok: true, board_id: scope === 'house' ? 'house-window' : 'hall-window' }));
    mocks.listTvs.mockResolvedValue([{ id: 'den', name: 'Den TV' }]);
    mocks.listUsers.mockResolvedValue({ users: [{ id: 'sam', name: 'Sam', role: 'viewer', must_change_password: false }] });
    mocks.pairLookup.mockResolvedValue(WAITING);
    mocks.pairClaim.mockResolvedValue({ ok: true, kind: 'browser', id: 'hall-screen', name: 'Hall screen', new: true });
  });

  it('formats what is typed the way the screen shows it', () => {
    expect(formatCode('acd3fg')).toBe('ACD-3FG');
    expect(formatCode('ac d-3f g9')).toBe('ACD-3FG');
    expect(formatCode('ac')).toBe('AC');
    expect(newId('Hall screen', ['hall-screen'], 'screen')).toBe('hall-screen-2');
  });

  it('finds the screen, shows the room its starter board, makes it and pairs', async () => {
    render(<PairByCode />);
    fireEvent.change(screen.getByLabelText('Code on the screen'), { target: { value: 'acd3fg' } });
    fireEvent.click(screen.getByRole('button', { name: 'Find the screen' }));
    await waitFor(() => expect(mocks.pairLookup).toHaveBeenCalledWith('ACD-3FG'));
    expect(await screen.findByText(/Chromium on Linux/)).toBeTruthy();

    fireEvent.change(screen.getByPlaceholderText('Hall screen'), { target: { value: 'Hall screen' } });
    fireEvent.change(screen.getByRole('combobox', { name: /Room/ }), { target: { value: 'hall' } });
    expect(await screen.findByText('Hall lights')).toBeTruthy();
    expect(mocks.starterPreview).toHaveBeenCalledWith('hall', 'starter');
    fireEvent.click(screen.getByRole('button', { name: 'Start blank' }));
    fireEvent.click(screen.getByRole('button', { name: 'Use this board' }));

    fireEvent.click(screen.getByRole('button', { name: 'Pair' }));
    await waitFor(() => expect(mocks.makeStarter).toHaveBeenCalledWith('hall', 'starter'));
    expect(mocks.pairClaim.mock.invocationCallOrder[0]).toBeLessThan(mocks.makeStarter.mock.invocationCallOrder[0]!);
    expect(mocks.pairClaim).toHaveBeenCalledWith({ code: 'ACD-3FG', id: 'hall-screen', name: 'Hall screen', room_id: 'hall' });
    expect(await screen.findByText(/Hall screen is paired\. The screen is opening its board now\./)).toBeTruthy();
  });

  it('a room that has a board needs no starter; a Fully tablet cannot be replaced', async () => {
    render(<PairByCode />);
    fireEvent.change(screen.getByLabelText('Code on the screen'), { target: { value: 'ACD-3FG' } });
    fireEvent.click(screen.getByRole('button', { name: 'Find the screen' }));
    await screen.findByText(/Chromium on Linux/);
    fireEvent.change(screen.getByRole('combobox', { name: /Room/ }), { target: { value: 'kitchen' } });
    expect(screen.queryByRole('button', { name: 'Use this board' })).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: 'Replace a screen' }));
    const options = screen.getAllByRole('option').map((option) => option.textContent);
    expect(options).toContain('Wall');
    expect(options).not.toContain('Fully tab');
    fireEvent.change(screen.getByRole('combobox', { name: /Screen/ }), { target: { value: 'wall' } });
    fireEvent.click(screen.getByRole('button', { name: 'Pair' }));
    await waitFor(() => expect(mocks.pairClaim).toHaveBeenCalledWith({ code: 'ACD-3FG', existing: 'wall' }));
  });

  it('the Homeframe app as someone’s own: whose, no room, no board, no starter (#90)', async () => {
    mocks.pairLookup.mockResolvedValue({ ...WAITING, kind: 'tablet', kind_label: 'The Homeframe app (Android phone or tablet)', label: 'Pixel 8', use: 'personal' });
    mocks.pairClaim.mockResolvedValue({ ok: true, kind: 'tablet', id: 'sam-s-phone', name: 'Sam’s phone', new: true });
    render(<PairByCode />);
    fireEvent.change(screen.getByLabelText('Code on the screen'), { target: { value: 'ACD-3FG' } });
    fireEvent.click(screen.getByRole('button', { name: 'Find the screen' }));
    await screen.findByText(/Pixel 8/);
    expect(screen.queryByRole('combobox', { name: /Room/ })).toBeNull();
    expect((screen.getByRole('button', { name: 'Pair' }) as HTMLButtonElement).disabled).toBe(true);
    await waitFor(() => expect(screen.getAllByRole('option').map((o) => o.textContent)).toContain('Sam'));
    fireEvent.change(screen.getByRole('combobox', { name: /Whose app/ }), { target: { value: 'sam' } });
    fireEvent.click(screen.getByRole('button', { name: 'Pair' }));
    await waitFor(() => expect(mocks.pairClaim).toHaveBeenCalledWith({
      code: 'ACD-3FG', id: newId('Sam’s phone', ['wall', 'tab'], 'screen'), name: 'Sam’s phone', use: 'personal', user_id: 'sam',
    }));
    expect(mocks.makeStarter).not.toHaveBeenCalled();
  });

  it('names someone’s own app after its person, and follows a change of person (#108)', async () => {
    mocks.listUsers.mockResolvedValue({ users: [
      { id: 'sam', name: 'Sam', role: 'viewer', must_change_password: false },
      { id: 'kai', name: 'Kai', role: 'viewer', must_change_password: false },
    ] });
    mocks.pairLookup.mockResolvedValue({ ...WAITING, kind: 'tablet', kind_label: 'The Homeframe app', label: 'moto g play - 2024', use: 'personal', form: 'phone' });
    render(<PairByCode />);
    fireEvent.change(screen.getByLabelText('Code on the screen'), { target: { value: 'XKN-KF6' } });
    fireEvent.click(screen.getByRole('button', { name: 'Find the screen' }));
    await screen.findByText(/moto g play/);
    const nameField = screen.getByRole('textbox', { name: /^Name/ }) as HTMLInputElement;
    expect(nameField.placeholder).toBe('Their phone');
    await waitFor(() => expect(screen.getAllByRole('option').map((o) => o.textContent)).toContain('Kai'));
    const whose = screen.getByRole('combobox', { name: /Whose app/ });
    fireEvent.change(whose, { target: { value: 'sam' } });
    expect(nameField.value).toBe('Sam’s phone');
    fireEvent.change(whose, { target: { value: 'kai' } });
    expect(nameField.value).toBe('Kai’s phone');
    // Typed by the admin: kept.
    fireEvent.change(nameField, { target: { value: 'Kitchen phone' } });
    fireEvent.change(whose, { target: { value: 'sam' } });
    expect(nameField.value).toBe('Kitchen phone');
  });

  it('calls a tablet a tablet', async () => {
    mocks.pairLookup.mockResolvedValue({ ...WAITING, kind: 'tablet', kind_label: 'The Homeframe app', label: 'SM-X200', use: 'personal', form: 'tablet' });
    render(<PairByCode />);
    fireEvent.change(screen.getByLabelText('Code on the screen'), { target: { value: 'ACD-3FG' } });
    fireEvent.click(screen.getByRole('button', { name: 'Find the screen' }));
    await screen.findByText(/SM-X200/);
    await waitFor(() => expect(screen.getAllByRole('option').map((o) => o.textContent)).toContain('Sam'));
    fireEvent.change(screen.getByRole('combobox', { name: /Whose app/ }), { target: { value: 'sam' } });
    expect((screen.getByRole('textbox', { name: /^Name/ }) as HTMLInputElement).value).toBe('Sam’s tablet');
  });

  it('a device picked from the list arrives with its code, looked up at once (#108)', async () => {
    mocks.pairLookup.mockResolvedValue({ ...WAITING, kind: 'tablet', kind_label: 'The Homeframe app', label: 'moto g play - 2024' });
    render(<PairByCode handed={{ code: 'XKN-KF6', label: 'moto g play - 2024' }} />);
    await waitFor(() => expect(mocks.pairLookup).toHaveBeenCalledWith('XKN-KF6'));
    expect((screen.getByLabelText('Code on the screen') as HTMLInputElement).value).toBe('XKN-KF6');
    expect(await screen.findByText(/Check that it shows/)).toBeTruthy();
    expect(mocks.pairLookup).toHaveBeenCalledTimes(1);
  });

  it('a TV needs a room, and is never given a board', async () => {
    mocks.pairLookup.mockResolvedValue({ ...WAITING, kind: 'tv', kind_label: 'The Homeframe TV app', label: 'Google TV' });
    render(<PairByCode />);
    fireEvent.change(screen.getByLabelText('Code on the screen'), { target: { value: 'ACD-3FG' } });
    fireEvent.click(screen.getByRole('button', { name: 'Find the screen' }));
    await screen.findByText(/Google TV/);
    fireEvent.change(screen.getByPlaceholderText('Den TV'), { target: { value: 'Den TV' } });
    expect((screen.getByRole('button', { name: 'Pair' }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.queryByRole('combobox', { name: /Board/ })).toBeNull();
    fireEvent.change(screen.getByRole('combobox', { name: /Room/ }), { target: { value: 'hall' } });
    fireEvent.click(screen.getByRole('button', { name: 'Pair' }));
    await waitFor(() => expect(mocks.pairClaim).toHaveBeenCalledWith({ code: 'ACD-3FG', id: 'den-tv', name: 'Den TV', room_id: 'hall' }));
    expect(mocks.makeStarter).not.toHaveBeenCalled();
  });

  it('pairs a new screen as a Frame: no board, no starter, and the claim says frame', async () => {
    mocks.pairClaim.mockResolvedValue({ ok: true, kind: 'browser', id: 'hall-frame', name: 'Hall frame', new: true, frame: true });
    render(<PairByCode />);
    fireEvent.change(screen.getByLabelText('Code on the screen'), { target: { value: 'ACD-3FG' } });
    fireEvent.click(screen.getByRole('button', { name: 'Find the screen' }));
    await screen.findByText(/Chromium on Linux/);
    fireEvent.change(screen.getByPlaceholderText('Hall screen'), { target: { value: 'Hall frame' } });
    fireEvent.change(screen.getByRole('combobox', { name: /Room/ }), { target: { value: 'hall' } });
    expect(screen.getAllByRole('combobox', { name: /Board/ }).length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole('button', { name: 'A Frame (photos, nothing to touch)' }));
    expect(screen.queryAllByRole('combobox', { name: /Board/ })).toHaveLength(0);
    expect(screen.queryByRole('button', { name: 'Use this board' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Pair' }));
    await waitFor(() => expect(mocks.pairClaim).toHaveBeenCalledWith({
      code: 'ACD-3FG', id: 'hall-frame', name: 'Hall frame', room_id: 'hall', frame: true,
    }));
    expect(mocks.makeStarter).not.toHaveBeenCalled();
    expect(await screen.findByText(/Hall frame is paired as a Frame\./)).toBeTruthy();
  });

  it('a TV is never offered a Frame', async () => {
    mocks.pairLookup.mockResolvedValue({ ...WAITING, kind: 'tv', kind_label: 'The Homeframe TV app', label: 'Google TV' });
    render(<PairByCode />);
    fireEvent.change(screen.getByLabelText('Code on the screen'), { target: { value: 'ACD-3FG' } });
    fireEvent.click(screen.getByRole('button', { name: 'Find the screen' }));
    await screen.findByText(/Google TV/);
    expect(screen.queryByRole('button', { name: 'A Frame (photos, nothing to touch)' })).toBeNull();
  });

  it('a screen in no room gets the house board, blank if chosen, after it pairs', async () => {
    render(<PairByCode />);
    fireEvent.change(screen.getByLabelText('Code on the screen'), { target: { value: 'ACD-3FG' } });
    fireEvent.click(screen.getByRole('button', { name: 'Find the screen' }));
    await screen.findByText(/Chromium on Linux/);
    fireEvent.change(screen.getByPlaceholderText('Hall screen'), { target: { value: 'Spare' } });
    expect(await screen.findByText('The house board')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Start blank' }));
    fireEvent.click(screen.getByRole('button', { name: 'Pair' }));
    await waitFor(() => expect(mocks.pairClaim).toHaveBeenCalledWith({ code: 'ACD-3FG', id: 'spare', name: 'Spare' }));
    await waitFor(() => expect(mocks.makeStarter).toHaveBeenCalledWith('house', 'blank'));
  });

  it('says what the server said when the code is wrong', async () => {
    const { ApiError } = await import('../api');
    mocks.pairLookup.mockRejectedValue(new ApiError('No screen is showing that code.', 404));
    render(<PairByCode />);
    fireEvent.change(screen.getByLabelText('Code on the screen'), { target: { value: 'AAA-AAA' } });
    fireEvent.click(screen.getByRole('button', { name: 'Find the screen' }));
    expect(await screen.findByText('No screen is showing that code.')).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Pair' })).toBeNull();
  });

  it('formats the setup key the way the screen shows it, with or without the dash', () => {
    expect(formatSetupKey('abcdefgh')).toBe('ABCD-EFGH');
    expect(formatSetupKey('abcd-efgh')).toBe('ABCD-EFGH');
    expect(formatSetupKey('ab cd ef gh 12')).toBe('ABCD-EFGH');
    expect(formatSetupKey('abc')).toBe('ABC');
  });

  it('asks for the setup key the screen shows, and sends it with the claim', async () => {
    mocks.pairLookup.mockResolvedValue({ ...WAITING, kind: 'agent', kind_label: 'A wall screen', label: 'hall-pi', setup_key: true });
    render(<PairByCode adopting={{ label: 'hall-pi', address: '192.0.2.40' }} />);
    fireEvent.change(screen.getByLabelText('Code on the screen'), { target: { value: 'ACD-3FG' } });
    fireEvent.click(screen.getByRole('button', { name: 'Find the screen' }));
    const key = await screen.findByLabelText('Setup key on the screen');
    expect(screen.getByText(/proves this screen is talking to your Homeframe, not another one on the network/)).toBeTruthy();
    expect(screen.queryByText(/should also show the check/)).toBeNull();

    fireEvent.change(screen.getByPlaceholderText('Hall screen'), { target: { value: 'Hall screen' } });
    fireEvent.change(screen.getByRole('combobox', { name: /Room/ }), { target: { value: 'kitchen' } });
    const pair = screen.getByRole('button', { name: 'Pair' }) as HTMLButtonElement;
    expect(pair.disabled).toBe(true);
    fireEvent.change(key, { target: { value: 'k7pq4x' } });
    expect((key as HTMLInputElement).value).toBe('K7PQ-4X');
    expect(pair.disabled).toBe(true);
    fireEvent.change(key, { target: { value: 'k7pq4xm2' } });
    expect((key as HTMLInputElement).value).toBe('K7PQ-4XM2');
    expect(pair.disabled).toBe(false);
    fireEvent.click(pair);
    await waitFor(() => expect(mocks.pairClaim).toHaveBeenCalledWith({
      code: 'ACD-3FG', id: 'hall-screen', name: 'Hall screen', room_id: 'kitchen', setup_key: 'K7PQ4XM2',
    }));
  });

  it('shows the server\'s words when the setup key does not match, and keeps the form', async () => {
    const { ApiError } = await import('../api');
    const words = 'That setup key does not match the screen. Check it on the screen and type it again.';
    mocks.pairLookup.mockResolvedValue({ ...WAITING, kind: 'agent', kind_label: 'A wall screen', label: 'hall-pi', setup_key: true });
    mocks.pairClaim.mockRejectedValue(new ApiError(words, 400));
    render(<PairByCode />);
    fireEvent.change(screen.getByLabelText('Code on the screen'), { target: { value: 'ACD-3FG' } });
    fireEvent.click(screen.getByRole('button', { name: 'Find the screen' }));
    fireEvent.change(await screen.findByLabelText('Setup key on the screen'), { target: { value: 'AAAA-AAAA' } });
    fireEvent.change(screen.getByPlaceholderText('Hall screen'), { target: { value: 'Hall screen' } });
    fireEvent.click(screen.getByRole('button', { name: 'Pair' }));
    expect(await screen.findByText(words)).toBeTruthy();
    expect(screen.getByLabelText('Setup key on the screen')).toBeTruthy();
  });

  it('asks for no setup key when the server needs none', async () => {
    mocks.pairLookup.mockResolvedValue(WAITING);
    render(<PairByCode />);
    fireEvent.change(screen.getByLabelText('Code on the screen'), { target: { value: 'ACD-3FG' } });
    fireEvent.click(screen.getByRole('button', { name: 'Find the screen' }));
    await screen.findByText(/Chromium on Linux/);
    expect(screen.queryByLabelText('Setup key on the screen')).toBeNull();
  });

  it('says where the screen reached Homeframe, and asks to confirm when it came through another computer', async () => {
    mocks.pairLookup.mockResolvedValue({
      ...WAITING, kind: 'agent', kind_label: 'A wall screen', label: 'hall-pi', setup_key: true,
      screen_url: 'http://192.0.2.66:8080', relayed: true,
    });
    render(<PairByCode />);
    fireEvent.change(screen.getByLabelText('Code on the screen'), { target: { value: 'ACD-3FG' } });
    fireEvent.click(screen.getByRole('button', { name: 'Find the screen' }));
    const confirm = await screen.findByLabelText('That address is my Homeframe');
    fireEvent.change(screen.getByLabelText('Setup key on the screen'), { target: { value: 'K7PQ4XM2' } });
    fireEvent.change(screen.getByPlaceholderText('Hall screen'), { target: { value: 'Hall screen' } });
    const pair = screen.getByRole('button', { name: 'Pair' }) as HTMLButtonElement;
    expect(pair.disabled).toBe(true);
    fireEvent.click(confirm);
    expect(pair.disabled).toBe(false);
    fireEvent.click(pair);
    await waitFor(() => expect(mocks.pairClaim).toHaveBeenCalledWith(
      expect.objectContaining({ setup_key: 'K7PQ4XM2', confirm_address: true }),
    ));
  });

  it('tells the admin to stop if a screen shows a setup key that is not asked for', async () => {
    mocks.pairLookup.mockResolvedValue({ ...WAITING, kind: 'agent', kind_label: 'A wall screen', label: 'hall-pi' });
    render(<PairByCode />);
    fireEvent.change(screen.getByLabelText('Code on the screen'), { target: { value: 'ACD-3FG' } });
    fireEvent.click(screen.getByRole('button', { name: 'Find the screen' }));
    expect(await screen.findByText(/Homeframe should be asking/)).toBeTruthy();
  });
});
