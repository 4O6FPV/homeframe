/**
 * A wall screen's microphone, speaker and camera on its Device tab
 * (ScreenSound, #232): what it has and uses, the pickers, the three tests
 * with plain results, the camera's still, and the voice assistant.
 */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import type { PanelInfo } from '../../api';
import type { AvTest, AvView } from '../../api/screenAv';
import { registerCatalog } from '../../../src/core/i18n.js';
import adminWords from '../../../src/i18n/en/admin';

const mocks = vi.hoisted(() => ({
  get: vi.fn(), save: vi.fn(), startTest: vi.fn(), test: vi.fn(), setup: vi.fn(), setVoice: vi.fn(),
}));

vi.mock('../../api/screenAv', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../api/screenAv')>()),
  screenAvApi: { ...mocks, stillUrl: (id: string, testId: string) => `/api/panels/${id}/av/still?t=${testId}` },
}));

import ScreenSound, { resultLine, setupLine } from './ScreenSound';

registerCatalog('en', adminWords);

const kitchen = { id: 'kitchen', name: 'Kitchen', kind: 'agent', revision: 1 } as PanelInfo;
const MIC = { id: 'alsa_input.usb-mic', name: 'Acme Mic', bus: 'usb' as const };
const SPEAKER = { id: 'alsa_output.usb-speaker', name: 'Acme Speaker', bus: 'usb' as const };
const HDMI = { id: 'alsa_output.hdmi', name: 'Built-in HDMI', bus: 'hdmi' as const };
const CAMERA = { id: 'usb-cam', name: 'Acme Webcam', bus: 'usb' as const };

const view = (over: Partial<AvView> = {}): AvView => ({
  settings: { microphone: null, speaker: null, camera: null, speaker_volume: null, microphone_volume: null, voice_muted: false },
  devices: {
    audio: { ok: true, inputs: [MIC], outputs: [HDMI, SPEAKER] },
    cameras: [CAMERA],
    picked: { microphone: MIC.id, microphone_auto: true, speaker: SPEAKER.id, speaker_auto: true, camera: CAMERA.id, camera_auto: true },
  },
  connected: true,
  voice: { enabled: false, wake_word: 'okay_nabu', second_wake_word: 'hey_jarvis', name: null, device_name: 'homeframe-kitchen', status: null },
  test: null,
  ...over,
});

describe('ScreenSound', () => {
  beforeEach(() => {
    Object.values(mocks).forEach((mock) => mock.mockReset());
    mocks.get.mockResolvedValue(view());
  });

  it('lists what the screen has, says which was picked and why, and says the privacy rule', async () => {
    const { container } = render(<ScreenSound panel={kitchen} />);
    await screen.findByText('Microphone, speaker and camera');
    await waitFor(() => expect(container.querySelector('[data-sound-row="speaker"]')).not.toBeNull());
    const speaker = container.querySelector('[data-sound-row="speaker"]')!;
    expect(speaker.textContent).toContain('chosen automatically: a USB device before a built-in one, HDMI last');
    expect([...speaker.querySelectorAll('#sound-speaker option')].map((o) => o.textContent)).toEqual([
      'Automatic (Acme Speaker)', 'Built-in HDMI (HDMI)', 'Acme Speaker (USB)',
    ]);
    expect(container.textContent).toContain('sends back levels only, never the sound');
    expect(container.textContent).toContain('Every test is written to Activity');
  });

  it('saves a chosen device and a volume, and back to automatic', async () => {
    mocks.save.mockResolvedValue(view({ settings: { ...view().settings, speaker: HDMI.id } }));
    render(<ScreenSound panel={kitchen} />);
    fireEvent.change(await screen.findByLabelText('Speaker'), { target: { value: HDMI.id } });
    await waitFor(() => expect(mocks.save).toHaveBeenCalledWith('kitchen', { speaker: HDMI.id }));
    await screen.findByText('Saved. The screen uses it from now on.');
    fireEvent.change(screen.getByLabelText('Speaker volume'), { target: { value: '80' } });
    await waitFor(() => expect(mocks.save).toHaveBeenCalledWith('kitchen', { speaker_volume: 80 }));
    fireEvent.change(screen.getByLabelText('Speaker'), { target: { value: '' } });
    await waitFor(() => expect(mocks.save).toHaveBeenCalledWith('kitchen', { speaker: null }));
  });

  it('runs the microphone test and shows its result and levels', async () => {
    const running: AvTest = { id: 't1', test: 'microphone', state: 'running' };
    mocks.startTest.mockResolvedValue(running);
    mocks.test.mockResolvedValue({ test: { ...running, state: 'done', ok: true, result: 'low', device: 'Acme Mic', peak_db: -41.5, series: [5, 20, 30] } });
    const { container } = render(<ScreenSound panel={kitchen} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Test the microphone' }));
    await screen.findByText('Listening for 3 seconds. Say something near the screen…');
    await waitFor(() => expect(container.querySelector('[data-sound-result="low"]')).not.toBeNull(), { timeout: 3000 });
    expect(mocks.startTest).toHaveBeenCalledWith('kitchen', { test: 'microphone', volume: undefined });
    expect(container.querySelector('[data-sound-result="low"]')!.textContent).toContain('but it is quiet');
    expect(screen.getByRole('img', { name: 'Level over the 3 seconds; peak -41.5 dB' }).children.length).toBe(3);
  });

  it('shows the one still the camera test took', async () => {
    mocks.startTest.mockResolvedValue({ id: 't2', test: 'camera', state: 'done', ok: true, result: 'ok', device: 'Acme Webcam', still: true });
    render(<ScreenSound panel={kitchen} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Take one picture' }));
    const picture = await screen.findByAltText('The picture the camera test took');
    expect(picture.getAttribute('src')).toBe('/api/panels/kitchen/av/still?t=t2');
  });

  it('words every result the screen can send', () => {
    const said = (test: Partial<AvTest>) => resultLine({ id: 'x', test: 'microphone', state: 'done', ...test } as AvTest);
    expect(said({ result: 'no_microphone' })).toBe('No microphone found.');
    expect(said({ result: 'good', device: 'Acme Mic' })).toContain('the level is good');
    expect(said({ result: 'silent', device: 'Acme Mic' })).toContain('is silent');
    expect(said({ test: 'speaker', result: 'played', device: 'Acme Speaker' })).toContain('Played on');
    expect(said({ test: 'camera', result: 'no_answer' })).toBe('The camera did not answer.');
    expect(said({ test: 'speaker', result: 'no_answer' })).toBe('The screen did not answer in time.');
    expect(said({ result: 'no_data', device: 'Acme Mic' })).toContain('is not sending sound');
    for (const result of ['no_speaker', 'no_camera', 'busy', 'no_jpeg', 'no_tools', 'no_service', 'busy_test', 'failed', 'no_data']) {
      expect(said({ result })).not.toContain('admin.sound');
    }
  });

  it('offers to set up sound when the screen has none, naming what is plugged in', async () => {
    mocks.get.mockResolvedValue(view({
      devices: {
        audio: { ok: false, why: 'no_tools', inputs: [], outputs: [], hardware: [{ name: 'Acme Mic', bus: 'usb', capture: true }] },
        cameras: [CAMERA],
        picked: { microphone: null, microphone_auto: true, speaker: null, speaker_auto: true, camera: CAMERA.id, camera_auto: true },
      },
    }));
    mocks.setup.mockResolvedValue({ delivered: true });
    const { container } = render(<ScreenSound panel={kitchen} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Set up sound on this screen' }));
    await screen.findByText(/installing its sound software/);
    expect(container.querySelector('[data-sound-setup]')!.textContent).toContain('It has:');
    // No sound rows without a sound service; the camera still has its own.
    expect(container.querySelector('[data-sound-row="microphone"]')).toBeNull();
    expect(container.querySelector('[data-sound-row="camera"]')).not.toBeNull();
  });

  it('says so when the screen has not reported, and cannot test a screen that is away', async () => {
    mocks.get.mockResolvedValue(view({ devices: null, connected: false }));
    const { container } = render(<ScreenSound panel={kitchen} />);
    await waitFor(() => expect(container.querySelector('[data-sound-unknown]')).not.toBeNull());
    expect(container.textContent).toContain('is not connected right now');
    expect(container.querySelector('[data-sound-voice]')).toBeNull();
  });

  it('turns the voice assistant on and says how it is doing', async () => {
    mocks.setVoice.mockResolvedValue({ ...view().voice, enabled: true });
    mocks.get.mockResolvedValueOnce(view()).mockResolvedValue(view({
      voice: { ...view().voice, enabled: true, status: { service: 'running', connected: true } },
    }));
    const { container } = render(<ScreenSound panel={kitchen} />);
    fireEvent.click(await screen.findByRole('switch', { name: 'Voice assistant on this screen' }));
    await waitFor(() => expect(mocks.setVoice).toHaveBeenCalledWith('kitchen', { enabled: true }));
    await waitFor(() => expect(container.querySelector('[data-sound-voice-status="running"]')).not.toBeNull());
    expect(container.textContent).toContain('Running and connected to Home Assistant.');
  });

  it('says why a satellite is not running', async () => {
    mocks.get.mockResolvedValue(view({
      voice: { ...view().voice, enabled: true, status: { service: 'error', why: 'unsupported' } },
    }));
    render(<ScreenSound panel={kitchen} />);
    await screen.findByText(/Not running: this screen’s computer is 32-bit/);
  });
  it('says how sound setup went, and why when it failed', async () => {
    mocks.get.mockResolvedValue(view({
      setup: { state: 'failed', reason: 'no_bundle', voice: false, at: '2026-12-09T05:00:02+00:00' },
    }));
    const { container } = render(<ScreenSound panel={kitchen} />);
    await waitFor(() => expect(container.querySelector('[data-sound-setup-state="failed"]')).not.toBeNull());
    const line = container.querySelector('[data-sound-setup-state="failed"]')!.textContent ?? '';
    expect(line).toContain('Sound setup did not finish');
    expect(line).toContain('missing its sound files. Update the screen’s software, then try again.');
  });

  it('words every state and reason of a sound setup', () => {
    const at = '2026-12-09T05:00:02+00:00';
    expect(setupLine({ state: 'asked', at })).toContain('was asked to set up sound');
    expect(setupLine({ state: 'running', at })).toContain('is setting up sound');
    expect(setupLine({ state: 'done', at })).toContain('Sound was set up on this screen');
    for (const reason of ['no_bundle', 'no_agent_user', 'not_64_bit', 'download_failed', 'wrong_download',
      'packages_failed', 'install_failed', 'no_helper']) {
      expect(setupLine({ state: 'failed', reason, at })).not.toContain('admin.sound');
    }
    // A reason this page does not know is quoted, never dropped.
    expect(setupLine({ state: 'failed', reason: 'disk_full', at })).toContain('the screen says “disk_full”');
  });

  it('says the screen is restarting a microphone that sends nothing, then the result', async () => {
    const running: AvTest = { id: 't3', test: 'microphone', state: 'running' };
    mocks.startTest.mockResolvedValue(running);
    mocks.test
      .mockResolvedValueOnce({ test: { ...running, stage: 'fixing', device: 'Acme Mic' } })
      .mockResolvedValue({ test: { ...running, state: 'done', ok: false, result: 'no_data', device: 'Acme Mic' } });
    const { container } = render(<ScreenSound panel={kitchen} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Test the microphone' }));
    await waitFor(() => expect(container.querySelector('[data-sound-running="fixing"]')).not.toBeNull(), { timeout: 3000 });
    expect(container.querySelector('[data-sound-running="fixing"]')!.textContent)
      .toContain('The screen is restarting it and will test again');
    await waitFor(() => expect(container.querySelector('[data-sound-result="no_data"]')).not.toBeNull(), { timeout: 3000 });
    expect(container.querySelector('[data-sound-result="no_data"]')!.textContent).toContain('is not sending sound');
  });

  it('plays the test sound at the standard volume while none is chosen', async () => {
    mocks.startTest.mockResolvedValue({ id: 't4', test: 'speaker', state: 'done', ok: true, result: 'played', device: 'Acme Speaker', volume: 80 });
    render(<ScreenSound panel={kitchen} />);
    const volume = await screen.findByLabelText('Speaker volume');
    expect(volume.querySelector('option')!.textContent).toBe('Standard (80%)');
    // The microphone's own level is left as the device has it.
    expect(screen.getByLabelText('Microphone level').querySelector('option')!.textContent).toBe('As it is');
    fireEvent.click(screen.getByRole('button', { name: 'Play a test sound' }));
    await waitFor(() => expect(mocks.startTest).toHaveBeenCalledWith('kitchen', { test: 'speaker', volume: undefined }));
  });

  it('says the voice assistant\'s own volume where it makes replies quieter, and that the test played at it', async () => {
    mocks.get.mockResolvedValue(view({
      voice: { ...view().voice, enabled: true, status: { service: 'running', connected: true, volume: 60 } },
    }));
    mocks.startTest.mockResolvedValue({
      id: 't5', test: 'speaker', state: 'done', ok: true, result: 'played', device: 'Acme Speaker', volume: 80, voice_volume: 60,
    });
    const { container } = render(<ScreenSound panel={kitchen} />);
    await waitFor(() => expect(container.querySelector('[data-sound-voice-level="60"]')).not.toBeNull());
    expect(container.querySelector('[data-sound-row="speaker"]')!.textContent).toContain('own volume is 60%');
    fireEvent.click(screen.getByRole('button', { name: 'Play a test sound' }));
    await screen.findByText(/as loud as a voice reply: the voice assistant’s own volume is 60%/);
    // At full level there is nothing to say; at none the test is silent too, and says so.
    const said = (level: number) => resultLine({
      id: 'x', test: 'speaker', state: 'done', result: 'played', device: 'Acme Speaker', voice_volume: level,
    } as AvTest);
    expect(said(100)).toContain('Played on');
    expect(said(100)).not.toContain('voice');
    expect(said(0)).toContain('Nothing could be heard');
  });

  it('has intercom calls and the camera in them as two switches, both off as they come', async () => {
    mocks.save.mockResolvedValueOnce(view({ settings: { ...view().settings, intercom: true } }))
      .mockResolvedValueOnce(view({ settings: { ...view().settings, intercom: true, intercom_camera: true } }));
    const { container } = render(<ScreenSound panel={kitchen} />);
    const calls = await screen.findByRole('switch', { name: 'Intercom calls on this screen' });
    const camera = screen.getByRole('switch', { name: 'Show this screen’s camera in calls' }) as HTMLButtonElement;
    expect(calls.getAttribute('aria-checked')).toBe('false');
    // The camera means nothing without calls.
    expect(camera.disabled).toBe(true);
    expect(container.querySelector('[data-sound-intercom]')!.textContent).toContain('Nothing is recorded.');
    fireEvent.click(calls);
    await waitFor(() => expect(mocks.save).toHaveBeenCalledWith('kitchen', { intercom: true }));
    await waitFor(() => expect(camera.disabled).toBe(false));
    expect(container.textContent).toContain('never while it rings');
    fireEvent.click(camera);
    await waitFor(() => expect(mocks.save).toHaveBeenCalledWith('kitchen', { intercom_camera: true }));
  });

  it('says what a screen with no microphone or camera is missing for calls', async () => {
    mocks.get.mockResolvedValue(view({
      devices: { ...view().devices!, audio: { ok: true, inputs: [], outputs: [SPEAKER] }, cameras: [] },
    }));
    const { container } = render(<ScreenSound panel={kitchen} />);
    const calls = await screen.findByRole('switch', { name: 'Intercom calls on this screen' }) as HTMLButtonElement;
    expect(calls.disabled).toBe(true);
    const section = container.querySelector('[data-sound-intercom]')!;
    expect(section.textContent).toContain('This screen needs a microphone for calls.');
    expect(section.textContent).toContain('This screen has no camera.');
  });

  it('sets how readily the wake word wakes the screen, only while the voice assistant is on', async () => {
    render(<ScreenSound panel={kitchen} />);
    await screen.findByLabelText('Microphone level');
    expect(screen.queryByLabelText('Wake word sensitivity')).toBeNull();
    mocks.get.mockResolvedValue(view({ voice: { ...view().voice, enabled: true } }));
    mocks.save.mockResolvedValue(view({
      settings: { ...view().settings, wake_sensitivity: 'more' }, voice: { ...view().voice, enabled: true },
    }));
    const { container } = render(<ScreenSound panel={kitchen} />);
    await waitFor(() => expect(container.querySelector('[aria-label="Wake word sensitivity"]')).not.toBeNull());
    const select = container.querySelector('[aria-label="Wake word sensitivity"]') as HTMLSelectElement;
    expect([...select.querySelectorAll('option')].map((o) => o.textContent)).toEqual([
      'Less sensitive', 'Standard', 'More sensitive', 'Most sensitive',
    ]);
    expect(select.value).toBe('');
    fireEvent.change(select, { target: { value: 'more' } });
    await waitFor(() => expect(mocks.save).toHaveBeenCalledWith('kitchen', { wake_sensitivity: 'more' }));
    await waitFor(() => expect(select.value).toBe('more'));
    await waitFor(() => expect(select.disabled).toBe(false));
    fireEvent.change(select, { target: { value: '' } });
    await waitFor(() => expect(mocks.save).toHaveBeenCalledWith('kitchen', { wake_sensitivity: null }));
  });
});
