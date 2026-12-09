/**
 * Look inside a screen on its Device tab (ScreenSupport, #235): the device
 * report under plain headings with Copy and Download, and remote access
 * (SSH): off by default, a key or a one-time password shown once, the
 * command to use, the time left and Turn off.
 */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import type { PanelInfo } from '../../api';
import type { DeviceReport, RemoteAccess, SupportView } from '../../api/screenSupport';
import { registerCatalog } from '../../../src/core/i18n.js';
import adminWords from '../../../src/i18n/en/admin';

const mocks = vi.hoisted(() => ({
  get: vi.fn(), startReport: vi.fn(), report: vi.fn(), sshOn: vi.fn(), sshOff: vi.fn(),
}));

vi.mock('../../api/screenSupport', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../api/screenSupport')>()),
  screenSupportApi: mocks,
}));

import ScreenSupport, { reportText, whyWords } from './ScreenSupport';

registerCatalog('en', adminWords);

const kitchen = { id: 'kitchen', name: 'Kitchen', kind: 'agent', revision: 1 } as PanelInfo;
const OFF: RemoteAccess = { state: 'off', until: null, user: 'homeframe-support' };
const view = (over: Partial<SupportView> = {}): SupportView => ({
  connected: true, supported: true, report: null, ssh: OFF, max_hours: 24, ...over,
});
const DONE: DeviceReport = {
  id: 'r1', state: 'done', ok: true, agent_version: '0.7.1', at: '2026-12-08T10:00:00+00:00',
  sections: [
    { id: 'device', text: 'Model: Acme Mini 5' },
    { id: 'usb', text: 'Bus 001 Device 003: ID 046d:0825 Acme Webcam\n    video: uvcvideo; audio: no driver loaded' },
    { id: 'messages', text: 'Kernel messages (last 200):\nusb 1-2: new device' },
  ],
};

describe('ScreenSupport', () => {
  beforeEach(() => {
    Object.values(mocks).forEach((mock) => mock.mockReset());
    mocks.get.mockResolvedValue(view());
  });

  it('gets the report and shows it under plain headings, with Copy and Download', async () => {
    mocks.startReport.mockResolvedValue({ id: 'r1', state: 'running' });
    mocks.report.mockResolvedValue({ report: DONE });
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
    const { container } = render(<ScreenSupport panel={kitchen} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Get the device report' }));
    expect(await screen.findByText(/putting the report together/)).toBeTruthy();
    const box = await screen.findByRole('region', { name: 'Device report' }, { timeout: 4000 });
    expect(box.getAttribute('tabindex')).toBe('0');
    expect([...box.querySelectorAll('h4')].map((h) => h.textContent)).toEqual(
      ['This device', 'USB devices', 'Recent system messages']);
    expect(container.querySelector('[data-support-section="usb"] pre')?.textContent).toContain('audio: no driver loaded');
    fireEvent.click(screen.getByRole('button', { name: 'Copy' }));
    await waitFor(() => expect(writeText).toHaveBeenCalled());
    expect(writeText.mock.calls[0]![0]).toContain('== USB devices ==\nBus 001 Device 003');
    expect(await screen.findByText('Copied.')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Download' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Get it again' })).toBeTruthy();
  });

  it('shows a report the server still has, and says when the screen did not answer', async () => {
    mocks.get.mockResolvedValue(view({ report: DONE }));
    const { unmount } = render(<ScreenSupport panel={kitchen} />);
    expect(await screen.findByRole('region', { name: 'Device report' })).toBeTruthy();
    unmount();
    mocks.get.mockResolvedValue(view({ report: { id: 'r2', state: 'done', ok: false, result: 'no_answer' } }));
    const { container } = render(<ScreenSupport panel={kitchen} />);
    await waitFor(() => expect(container.querySelector('[data-support-report-failed="no_answer"]')).toBeTruthy());
    expect(screen.getByText(/did not answer/)).toBeTruthy();
  });

  it('is off by default and cannot be asked while the screen is away or too old', async () => {
    mocks.get.mockResolvedValue(view({ connected: false }));
    const { container, unmount } = render(<ScreenSupport panel={kitchen} />);
    await waitFor(() => expect(container.querySelector('[data-support-ssh="off"]')).toBeTruthy());
    expect(container.querySelector('[data-support-indicator]')).toBeNull();
    expect((screen.getByRole('button', { name: 'Get the device report' }) as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByRole('button', { name: 'Turn on remote access' }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText(/not connected right now/)).toBeTruthy();
    unmount();
    mocks.get.mockResolvedValue(view({ supported: false }));
    render(<ScreenSupport panel={kitchen} />);
    expect(await screen.findByText(/needs screen software 0.7.1/)).toBeTruthy();
  });

  it('turns on with a public key, for the time chosen', async () => {
    mocks.sshOn.mockResolvedValue({ delivered: true, ssh: { ...OFF, state: 'installing' } });
    render(<ScreenSupport panel={kitchen} />);
    const turnOn = await screen.findByRole('button', { name: 'Turn on remote access' }) as HTMLButtonElement;
    // No key yet: nothing to send.
    expect(turnOn.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText('Your public key'), { target: { value: ' ssh-ed25519 AAAAkey me@laptop ' } });
    fireEvent.change(screen.getByLabelText('Stays on for'), { target: { value: '4' } });
    fireEvent.click(turnOn);
    await waitFor(() => expect(mocks.sshOn).toHaveBeenCalledWith('kitchen', { public_key: 'ssh-ed25519 AAAAkey me@laptop', hours: 4 }));
    await screen.findByText('The screen is turning remote access on.');
    fireEvent.change(screen.getByLabelText('Your public key'), { target: { value: 'ssh-ed25519 AAAAkey' } });
    fireEvent.change(screen.getByLabelText('Stays on for'), { target: { value: 'off' } });
    fireEvent.click(screen.getByRole('button', { name: 'Turn on remote access' }));
    await waitFor(() => expect(mocks.sshOn).toHaveBeenLastCalledWith('kitchen', { public_key: 'ssh-ed25519 AAAAkey', until_off: true }));
  });

  it('shows a one-time password once, and never offers it without a time limit', async () => {
    mocks.sshOn.mockResolvedValue({ delivered: true, ssh: OFF, password: 'one-time-word-shown-once' });
    const { container } = render(<ScreenSupport panel={kitchen} />);
    fireEvent.click(await screen.findByRole('button', { name: 'With a one-time password' }));
    expect(screen.queryByLabelText('Your public key')).toBeNull();
    const length = screen.getByLabelText('Stays on for') as HTMLSelectElement;
    expect([...length.options].map((option) => option.value)).toEqual(['1', '4', '12', '24']);
    fireEvent.click(screen.getByRole('button', { name: 'Turn on remote access' }));
    await waitFor(() => expect(mocks.sshOn).toHaveBeenCalledWith('kitchen', { hours: 1 }));
    await waitFor(() => expect(container.querySelector('[data-support-password] code')?.textContent).toBe('one-time-word-shown-once'));
    expect(screen.getByText(/shown only this once/)).toBeTruthy();
  });

  it('says how to connect and how long is left while it is on, and turns off', async () => {
    const until = new Date(Date.now() + 90 * 60 * 1000).toISOString();
    const on: RemoteAccess = { ...OFF, state: 'on', method: 'key', until, address: '192.0.2.10', host: 'homeframe-1a2b' };
    mocks.get.mockResolvedValue(view({ ssh: on }));
    mocks.sshOff.mockResolvedValue({ delivered: true, ssh: OFF });
    const { container } = render(<ScreenSupport panel={kitchen} />);
    await waitFor(() => expect(container.querySelector('[data-support-ssh="on"]')).toBeTruthy());
    expect(container.querySelector('[data-support-indicator]')?.textContent).toBe('Remote access is on');
    expect(container.querySelector('[data-support-command]')?.textContent).toBe('ssh homeframe-support@192.0.2.10');
    expect(container.textContent).toContain('ssh homeframe-support@homeframe-1a2b.local');
    expect(container.textContent).toMatch(/Turns itself off at .+ \(.+ left\)\./);
    expect(screen.queryByRole('button', { name: 'Turn on remote access' })).toBeNull();
    mocks.get.mockResolvedValue(view());
    fireEvent.click(screen.getByRole('button', { name: 'Turn off' }));
    await waitFor(() => expect(mocks.sshOff).toHaveBeenCalledWith('kitchen'));
    await waitFor(() => expect(container.querySelector('[data-support-ssh="off"]')).toBeTruthy());
  });

  it('says why it was not turned on, in words', async () => {
    mocks.get.mockResolvedValue(view({ ssh: { ...OFF, state: 'failed', reason: 'offline' } }));
    const { container } = render(<ScreenSupport panel={kitchen} />);
    await waitFor(() => expect(container.querySelector('[data-support-ssh-why="offline"]')).toBeTruthy());
    expect(container.textContent).toContain('no internet connection to download the SSH server');
    // It can be asked again from there.
    expect(screen.getByRole('button', { name: 'Turn on remote access' })).toBeTruthy();
  });

  it('follows the screen while it is turning on', async () => {
    const until = new Date(Date.now() + 3600 * 1000).toISOString();
    mocks.get
      .mockResolvedValueOnce(view({ ssh: { ...OFF, state: 'installing' } }))
      .mockResolvedValue(view({ ssh: { ...OFF, state: 'on', method: 'password', until, address: '192.0.2.10' } }));
    const { container } = render(<ScreenSupport panel={kitchen} />);
    expect(await screen.findByText(/install the SSH server first/)).toBeTruthy();
    await waitFor(() => expect(container.querySelector('[data-support-ssh="on"]')).toBeTruthy(), { timeout: 4000 });
  });
});

describe('the words', () => {
  it('has a heading for every part the screen sends and a sentence for every reason', () => {
    for (const id of ['device', 'usb', 'sound', 'cameras', 'input', 'displays', 'network', 'messages']) {
      expect(adminWords[`admin.support.section.${id}`], id).toBeTruthy();
    }
    // The root helper's and the agent's reasons (agent/systemd/hadash-helper `ssh`, support.py).
    for (const reason of ['offline', 'install_failed', 'not_signed', 'no_key', 'clock', 'replayed', 'invalid',
      'user_exists', 'user_failed', 'sshd_config', 'sshd_start', 'interrupted', 'needs_restart', 'no_answer', 'no_helper']) {
      expect(adminWords[`admin.support.ssh.why.${reason}`], reason).toBeTruthy();
    }
    expect(whyWords('something_new')).toBe('the screen said “something_new”.');
    expect(reportText(DONE)).toBe(
      'Homeframe device report\n\n== This device ==\nModel: Acme Mini 5\n\n== USB devices ==\n'
      + 'Bus 001 Device 003: ID 046d:0825 Acme Webcam\n    video: uvcvideo; audio: no driver loaded\n\n'
      + '== Recent system messages ==\nKernel messages (last 200):\nusb 1-2: new device\n');
  });
});
