/**
 * The "Add a wall screen" guide, against stubbed APIs (no Pi, no SSH).
 *
 * What it pins: the card's settings are named the way Imager names them, with
 * a hostname from the room; the wait for the Pi says which of the two common
 * mistakes it is; the password is sent once, cleared, and never remembered;
 * every step after sign-in uses this server's key; the install's steps come
 * from the server's own progress and a failure offers a retry that needs
 * nothing typed; done is a check-in, a page report and a picture; and leaving
 * mid-way resumes, with "Start over" always on offer.
 */

import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { ApiError, type PanelInfo, type RoomInfo } from '../api';
import type { InstallJob, ProbeResult } from '../types';

const mocks = vi.hoisted(() => ({
  listRooms: vi.fn(),
  listDashboards: vi.fn(),
  findHost: vi.fn(),
  signIn: vi.fn(),
  forgetHostKey: vi.fn(),
  probeHost: vi.fn(),
  createPanel: vi.fn(),
  updatePanel: vi.fn(),
  installAgent: vi.fn(),
  installStatus: vi.fn(),
  listPanels: vi.fn(),
  requestScreenshot: vi.fn(),
  fetchScreenshot: vi.fn(),
}));
vi.mock('../api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../api')>();
  return { ...real, api: { ...real.api, ...mocks } };
});

import { registerCatalog } from '../../src/core/i18n.js';
import adminWords from '../../src/i18n/en/admin.json';
import { PiSetup } from './PiSetup';

registerCatalog('en', adminWords);

const ROOMS: RoomInfo[] = [
  { id: 'kitchen', name: 'Kitchen', occupancy_sources: [], board_id: 'family' },
  { id: 'hall', name: 'Front hall', occupancy_sources: [] },
];
const PROBE: ProbeResult = {
  host: '192.0.2.40', user: 'alex', model: 'Raspberry Pi 5 Model B Rev 1.0', os: 'Debian 12', arch: 'aarch64',
  memory_mb: 8064, resolution: '1920x1080', desktop_user: '', display_server: 'none', kiosk_devtools: false,
  has_agent: false, agent_version: '', can_sudo: true, touch: 'ILITEK-TP', kms: true, timezone: 'Etc/UTC',
  tier: 'high', kiosk_mode: 'own', notes: [],
};
const job = (over: Partial<InstallJob>): InstallJob => ({
  panel_id: 'kitchen-screen', host: '192.0.2.40', state: 'running', steps: [], result: null, error: null,
  code: null, elapsed_seconds: 12, stages: [], ...over,
});
const KEY = 'hda-pi-setup:new';
const resumeAt = (saved: object) => window.localStorage.setItem(KEY, JSON.stringify(saved));
const remembered = () => JSON.parse(window.localStorage.getItem(KEY) ?? '{}') as Record<string, unknown>;
const click = (name: string | RegExp) => fireEvent.click(screen.getByRole('button', { name }));
const wait = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });

beforeEach(() => {
  vi.clearAllMocks();
  window.localStorage.clear();
  mocks.listRooms.mockResolvedValue({ rooms: ROOMS });
  mocks.listDashboards.mockResolvedValue({ dashboards: [{ id: 'family', name: 'Family' }, { id: 'quiet', name: 'Quiet' }] });
  mocks.installStatus.mockRejectedValue(new ApiError('none', 404));
  mocks.probeHost.mockResolvedValue(PROBE);
});

afterEach(() => {
  vi.useRealTimers();
});

describe('before the Pi is on', () => {
  it('says what to buy, then names every Imager setting with a hostname from the room', async () => {
    render(<PiSetup />);
    expect(screen.getByRole('heading', { name: 'What you need' })).toBeTruthy();
    expect(screen.getByText(/Raspberry Pi 4 or 5/)).toBeTruthy();
    click('Next');
    expect(screen.getByRole('heading', { name: 'Prepare the card' })).toBeTruthy();
    expect(screen.getByText('Raspberry Pi OS (other) → Raspberry Pi OS Lite (64-bit)')).toBeTruthy();
    expect(screen.getByText('Enable SSH')).toBeTruthy();
    const hostname = screen.getByRole('textbox', { name: /hostname/ }) as HTMLInputElement;
    await waitFor(() => expect(hostname.value).toBe('kitchen-screen'));
    fireEvent.change(screen.getByRole('combobox', { name: /^Room/ }), { target: { value: 'hall' } });
    expect(hostname.value).toBe('front-hall-screen');
    expect(screen.getByText('front-hall-screen')).toBeTruthy();
    fireEvent.change(hostname, { target: { value: 'Not A Name' } });
    expect((screen.getByRole('button', { name: 'Next' }) as HTMLButtonElement).disabled).toBe(true);
  });
});

describe('finding and signing in', () => {
  it('says when the Pi is there but SSH was left off, and goes on once it takes sign-ins', async () => {
    vi.useFakeTimers();
    resumeAt({ step: 'power', hostname: 'kitchen-screen', room: 'kitchen' });
    mocks.findHost.mockResolvedValueOnce({ name: 'kitchen-screen.local', found: false, address: '', ssh: false, banner: '' })
      .mockResolvedValueOnce({ name: 'kitchen-screen.local', found: true, address: '192.0.2.40', ssh: false, banner: '' })
      .mockResolvedValue({ name: 'kitchen-screen.local', found: true, address: '192.0.2.40', ssh: true, banner: 'SSH-2.0' });
    render(<PiSetup />);
    await wait(0);
    expect(mocks.findHost).toHaveBeenCalledWith('kitchen-screen');
    expect(screen.getByText(/still looking/)).toBeTruthy();
    await wait(5000);
    expect(screen.getByText(/not taking sign-ins/)).toBeTruthy();
    await wait(5000);
    expect(screen.getByText(/Found it/)).toBeTruthy();
    click('Next');
    expect(screen.getByRole('heading', { name: 'Sign in to the Pi' })).toBeTruthy();
    expect(remembered().host).toBe('192.0.2.40');
  });

  it('sends the password once, clears it, and never remembers it', async () => {
    resumeAt({ step: 'signin', host: '192.0.2.40' });
    mocks.signIn.mockResolvedValue({ host: '192.0.2.40', user: 'alex', key_installed: true, can_sudo: true, sudo_granted: false, first_contact: true });
    render(<PiSetup />);
    expect(screen.getByText(/used once and not kept/)).toBeTruthy();
    fireEvent.change(screen.getByRole('textbox', { name: 'Username' }), { target: { value: 'alex' } });
    const password = screen.getByLabelText('Password') as HTMLInputElement;
    fireEvent.change(password, { target: { value: 'hunter2-secret' } });
    click('Sign in');
    await waitFor(() => expect(mocks.signIn).toHaveBeenCalledWith({ host: '192.0.2.40', user: 'alex', password: 'hunter2-secret' }));
    expect(await screen.findByText(/this server's key is on the Pi/)).toBeTruthy();
    expect(password.value).toBe('');
    expect(window.localStorage.getItem(KEY)).not.toContain('hunter2');
    // Saved by an effect after the paint that showed the text: under a loaded
    // suite the read above can land between the two (flaked 2026-10-31).
    await waitFor(() => expect(remembered().signedIn).toBe(true));
    click('Next');
    expect(screen.getByRole('heading', { name: 'Check the Pi' })).toBeTruthy();
  });

  it('offers to trust a re-flashed Pi rather than saying "error"', async () => {
    resumeAt({ step: 'signin', host: '192.0.2.40', user: 'alex' });
    mocks.signIn.mockRejectedValue(new ApiError('x', 409, { detail: { error: 'changed', code: 'host_key_changed' } }));
    render(<PiSetup />);
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'pw' } });
    click('Sign in');
    expect(await screen.findByText(/If you flashed its card again/)).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Trust the new key' })).toBeTruthy();
  });
});

describe('checking and choosing', () => {
  it("checks with this server's key and says what it found in plain words", async () => {
    resumeAt({ step: 'check', host: '192.0.2.40', user: 'alex', signedIn: true, room: 'kitchen', hostname: 'kitchen-screen' });
    mocks.probeHost.mockResolvedValue(PROBE);
    render(<PiSetup />);
    await waitFor(() => expect(mocks.probeHost).toHaveBeenCalledWith({ host: '192.0.2.40', user: 'alex', use_server_key: true }));
    expect(await screen.findByText('Raspberry Pi 5 Model B Rev 1.0, with 8 GB of memory.')).toBeTruthy();
    expect(screen.getByText('Touch works: ILITEK-TP.')).toBeTruthy();
    // A new Pi: upright unless told otherwise, and restarted once at the end.
    expect(screen.getByRole('button', { name: 'Normal' }).getAttribute('aria-pressed')).toBe('true');
    fireEvent.click(screen.getByRole('button', { name: 'A quarter turn' }));
    expect(remembered()).toMatchObject({ rotate: 90, reboot: true, newPi: true });
    // Mirrored as well, for a screen seen in a mirror or from behind glass.
    fireEvent.click(screen.getByLabelText('Flip (mirror left to right)'));
    expect(remembered()).toMatchObject({ rotate: 90, flip: true });
    click('Next');
    // The room's board is the default; the panel is created in that room.
    mocks.createPanel.mockResolvedValue({});
    expect(await screen.findByRole('option', { name: "The room's board (Family)" })).toBeTruthy();
    click('Next');
    await waitFor(() => expect(mocks.createPanel).toHaveBeenCalledWith({
      id: 'kitchen-screen', name: 'Kitchen screen', room_id: 'kitchen', dashboard_id: undefined,
    }));
    expect(await screen.findByRole('heading', { name: 'Install' })).toBeTruthy();
  });

  it('asks a Pi that runs a desktop whether to run beside it or be a screen only', async () => {
    resumeAt({ step: 'check', host: '192.0.2.40', user: 'alex', signedIn: true, room: 'kitchen', hostname: 'kitchen-screen' });
    mocks.probeHost.mockResolvedValue({ ...PROBE, kiosk_mode: 'desktop', desktop_user: 'alex' });
    render(<PiSetup />);
    const beside = await screen.findByRole('radio', { name: 'Run beside its desktop' }) as HTMLInputElement;
    const only = screen.getByRole('radio', { name: /^Make it a Homeframe screen only/ }) as HTMLInputElement;
    expect(beside.checked).toBe(true);
    expect(screen.getByText(/sudo hadash-restore-desktop/)).toBeTruthy();
    fireEvent.click(only);
    expect(only.checked).toBe(true);
    expect(remembered()).toMatchObject({ replaceDesktop: true });
  });

  it('asks a Pi without a desktop nothing about one', async () => {
    resumeAt({ step: 'check', host: '192.0.2.40', user: 'alex', signedIn: true });
    render(<PiSetup />);
    await screen.findByText('Raspberry Pi 5 Model B Rev 1.0, with 8 GB of memory.');
    expect(screen.queryByRole('radio', { name: 'Run beside its desktop' })).toBeNull();
  });

  it('refuses to go on when the Pi cannot be installed onto, and says why', async () => {
    resumeAt({ step: 'check', host: '192.0.2.40', user: 'alex', signedIn: true });
    mocks.probeHost.mockResolvedValue({ ...PROBE, can_sudo: false });
    render(<PiSetup />);
    expect(await screen.findByText(/cannot install software without a password/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Next' })).toBeNull();
  });

  it('updates a screen that is already registered instead of adding it twice', async () => {
    resumeAt({ step: 'room', room: 'kitchen', hostname: 'kitchen-screen' });
    mocks.createPanel.mockRejectedValue(new ApiError('exists', 409));
    mocks.updatePanel.mockResolvedValue({});
    render(<PiSetup />);
    await screen.findByRole('option', { name: 'Kitchen' });
    click('Next');
    await waitFor(() => expect(mocks.updatePanel).toHaveBeenCalledWith('kitchen-screen', {
      name: 'Kitchen screen', room_id: 'kitchen', dashboard_id: null,
    }));
  });
});

describe('installing and seeing it work', () => {
  const STAGES = [
    { id: 'prepare', label: 'Copying the screen software to the Pi', state: 'done' as const },
    { id: 'packages', label: 'Installing what it needs', state: 'running' as const },
    { id: 'cursor', label: 'Hiding the mouse pointer', state: 'waiting' as const },
  ];

  it("installs with this server's key and ticks the server's own steps", async () => {
    vi.useFakeTimers();
    resumeAt({ step: 'install', host: '192.0.2.40', user: 'alex', panelId: 'kitchen-screen', rotate: 90, reboot: true, newPi: true, timezone: '' });
    mocks.installAgent.mockResolvedValue(job({ stages: STAGES }));
    mocks.installStatus.mockRejectedValueOnce(new ApiError('none', 404))
      .mockResolvedValue(job({ state: 'done', stages: STAGES.map((s) => ({ ...s, state: 'done' as const })) }));
    render(<PiSetup />);
    await wait(0);
    expect(screen.getByText(/restarts once/)).toBeTruthy();
    click('Install');
    await wait(0);
    expect(mocks.installAgent).toHaveBeenCalledWith({
      host: '192.0.2.40', user: 'alex', use_server_key: true, panel_id: 'kitchen-screen', rotate: 90, reboot: true,
    });
    expect(screen.getByText('Installing what it needs…')).toBeTruthy();
    await wait(2000);
    expect(screen.getByText('Hiding the mouse pointer ✓')).toBeTruthy();
    click('Next');
    expect(screen.getByRole('heading', { name: 'Check the screen' })).toBeTruthy();
  });

  it('carries a mirrored turn to the install', async () => {
    resumeAt({ step: 'install', host: '192.0.2.40', user: 'alex', panelId: 'kitchen-screen', rotate: 180, flip: true });
    mocks.installAgent.mockResolvedValue(job({}));
    render(<PiSetup />);
    fireEvent.click(await screen.findByRole('button', { name: 'Install' }));
    await waitFor(() => expect(mocks.installAgent).toHaveBeenCalledWith({
      host: '192.0.2.40', user: 'alex', use_server_key: true, panel_id: 'kitchen-screen', rotate: 180, flip: true, reboot: false,
    }));
  });

  it('carries "a Homeframe screen only" to the install', async () => {
    resumeAt({ step: 'install', host: '192.0.2.40', user: 'alex', panelId: 'kitchen-screen', reboot: true, newPi: true, replaceDesktop: true });
    mocks.installAgent.mockResolvedValue(job({}));
    render(<PiSetup />);
    fireEvent.click(await screen.findByRole('button', { name: 'Install' }));
    await waitFor(() => expect(mocks.installAgent).toHaveBeenCalledWith({
      host: '192.0.2.40', user: 'alex', use_server_key: true, panel_id: 'kitchen-screen', reboot: true, replace_desktop: true,
    }));
  });

  it('says a failure plainly and retries without asking for anything', async () => {
    resumeAt({ step: 'install', host: '192.0.2.40', user: 'alex', panelId: 'kitchen-screen' });
    mocks.installStatus.mockReset().mockResolvedValue(job({
      state: 'failed', code: 'install_failed', error: 'E: Unable to locate package chromium',
      stages: [{ id: 'packages', label: 'Installing what it needs', state: 'failed' }],
    }));
    render(<PiSetup />);
    expect(await screen.findByText('Installing what it needs ✕')).toBeTruthy();
    expect(screen.getByText(/carries on safely/)).toBeTruthy();
    mocks.installAgent.mockResolvedValue(job({}));
    click('Try again');
    await waitFor(() => expect(mocks.installAgent).toHaveBeenCalledWith(expect.objectContaining({ use_server_key: true })));
  });

  it('is done when the Pi checks in, the page reports, and the picture is agreed', async () => {
    vi.useFakeTimers();
    resumeAt({ step: 'verify', panelId: 'kitchen-screen' });
    const before = { id: 'kitchen-screen', name: 'Kitchen screen', online: false, agent_last_seen: null, browser_report: null } as unknown as PanelInfo;
    const after = { ...before, online: true, agent_last_seen: '2026-10-30T10:00:00Z', browser_report: { reported_at: '2026-10-30T10:00:01Z' } } as unknown as PanelInfo;
    mocks.listPanels.mockResolvedValueOnce({ panels: [before] }).mockResolvedValue({ panels: [after] });
    mocks.requestScreenshot.mockResolvedValue({ ready: false });
    mocks.fetchScreenshot.mockResolvedValueOnce(null).mockResolvedValue({ url: 'blob:shot', takenAt: 'now' });
    URL.revokeObjectURL = vi.fn();
    const onInstalled = vi.fn();
    render(<PiSetup onInstalled={onInstalled} />);
    await wait(0);
    expect(screen.getByText(/checked in with this server…/)).toBeTruthy();
    await wait(3000);
    expect(screen.getByText(/checked in with this server ✓/)).toBeTruthy();
    await wait(2000);
    expect(screen.getByRole('img', { name: 'What the screen is showing' })).toBeTruthy();
    expect(screen.getByText('Is this what is on the screen?')).toBeTruthy();
    click('Yes, it is working');
    expect(screen.getByText(/The screen is set up/)).toBeTruthy();
    expect(onInstalled).toHaveBeenCalled();
    expect(window.localStorage.getItem(KEY)).toBeNull();
  });
});

describe('leaving and coming back', () => {
  it('resumes where it was left, and can start over', () => {
    resumeAt({ step: 'signin', host: '192.0.2.40', user: 'alex' });
    render(<PiSetup />);
    expect(screen.getByRole('heading', { name: 'Sign in to the Pi' })).toBeTruthy();
    expect(screen.getByText('Step 4 of 8')).toBeTruthy();
    click('Start over');
    expect(screen.getByRole('heading', { name: 'What you need' })).toBeTruthy();
    expect(remembered()).toEqual({});
  });

  it('reinstalls a registered screen from finding its Pi on', () => {
    render(<PiSetup panel={{ id: 'desk', name: 'Desk', room_id: 'office', dashboard_id: null }} onClose={vi.fn()} />);
    expect(screen.getByRole('heading', { name: 'Plug it in and switch it on' })).toBeTruthy();
    expect(JSON.parse(window.localStorage.getItem('hda-pi-setup:desk') ?? '{}')).toMatchObject({ panelId: 'desk', room: 'office' });
  });
});
