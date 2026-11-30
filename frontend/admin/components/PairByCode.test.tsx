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
  windowTemplates: vi.fn(),
  roomWindow: vi.fn(),
  publishRoomWindow: vi.fn(),
  listTvs: vi.fn(),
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

import { formatCode, formatSetupKey, newId, PairByCode } from './PairByCode';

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
    mocks.windowTemplates.mockResolvedValue({ templates: [
      { id: 'kitchen', name: 'Kitchen', description: '' },
      { id: 'hallway', name: 'Hallway', description: '' },
    ] });
    mocks.roomWindow.mockResolvedValue({ suggested_template: 'hallway' });
    mocks.publishRoomWindow.mockResolvedValue({ ok: true });
    mocks.listTvs.mockResolvedValue([{ id: 'den', name: 'Den TV' }]);
    mocks.pairLookup.mockResolvedValue(WAITING);
    mocks.pairClaim.mockResolvedValue({ ok: true, kind: 'browser', id: 'hall-screen', name: 'Hall screen', new: true });
  });

  it('formats what is typed the way the screen shows it', () => {
    expect(formatCode('acd3fg')).toBe('ACD-3FG');
    expect(formatCode('ac d-3f g9')).toBe('ACD-3FG');
    expect(formatCode('ac')).toBe('AC');
    expect(newId('Hall screen', ['hall-screen'], 'screen')).toBe('hall-screen-2');
  });

  it('finds the screen, makes the room a board from the suggested template, and pairs it', async () => {
    render(<PairByCode />);
    fireEvent.change(screen.getByLabelText('Code on the screen'), { target: { value: 'acd3fg' } });
    fireEvent.click(screen.getByRole('button', { name: 'Find the screen' }));
    await waitFor(() => expect(mocks.pairLookup).toHaveBeenCalledWith('ACD-3FG'));
    expect(await screen.findByText(/Chromium on Linux/)).toBeTruthy();

    fireEvent.change(screen.getByPlaceholderText('Hall screen'), { target: { value: 'Hall screen' } });
    fireEvent.change(screen.getByRole('combobox', { name: /Room/ }), { target: { value: 'hall' } });
    const template = await screen.findByLabelText('Board template') as HTMLSelectElement;
    await waitFor(() => expect(template.value).toBe('hallway'));
    expect(screen.getByRole('option', { name: 'Hallway (suggested)' })).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: 'Pair' }));
    await waitFor(() => expect(mocks.pairClaim).toHaveBeenCalled());
    expect(mocks.publishRoomWindow).toHaveBeenCalledWith('hall', { tiles: [], scenes: [], assign: true, template: 'hallway' });
    expect(mocks.pairClaim).toHaveBeenCalledWith({ code: 'ACD-3FG', id: 'hall-screen', name: 'Hall screen', room_id: 'hall' });
    expect(await screen.findByText(/Hall screen is paired\. The screen is opening its board now\./)).toBeTruthy();
  });

  it('a room that has a board needs no template; a Fully tablet cannot be replaced', async () => {
    render(<PairByCode />);
    fireEvent.change(screen.getByLabelText('Code on the screen'), { target: { value: 'ACD-3FG' } });
    fireEvent.click(screen.getByRole('button', { name: 'Find the screen' }));
    await screen.findByText(/Chromium on Linux/);
    fireEvent.change(screen.getByRole('combobox', { name: /Room/ }), { target: { value: 'kitchen' } });
    expect(screen.queryByLabelText('Board template')).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: 'Replace a screen' }));
    const options = screen.getAllByRole('option').map((option) => option.textContent);
    expect(options).toContain('Wall');
    expect(options).not.toContain('Fully tab');
    fireEvent.change(screen.getByRole('combobox', { name: /Screen/ }), { target: { value: 'wall' } });
    fireEvent.click(screen.getByRole('button', { name: 'Pair' }));
    await waitFor(() => expect(mocks.pairClaim).toHaveBeenCalledWith({ code: 'ACD-3FG', existing: 'wall' }));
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
    expect(mocks.publishRoomWindow).not.toHaveBeenCalled();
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
