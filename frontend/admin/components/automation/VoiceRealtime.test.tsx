/**
 * Settings → API and assistants → Voice assistant (#241): the table says how
 * each AI talks, picking a provider shows its mode, a key is never sent back
 * empty (an empty field keeps it), and the locks box is off until ticked.
 */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../../api/voiceRealtime', () => ({
  voiceRealtimeApi: { get: vi.fn(), save: vi.fn(), test: vi.fn() },
}));

import { voiceRealtimeApi } from '../../api/voiceRealtime';
import { VoiceRealtime } from './VoiceRealtime';

const mocked = voiceRealtimeApi as unknown as Record<'get' | 'save' | 'test', ReturnType<typeof vi.fn>>;
/** What the nth save sent. */
const sent = (n: number) => (mocked.save.mock.calls[n] ?? [])[0] as { keys: unknown; allow_sensitive: boolean; enabled: boolean; screens: string[] };

const PROVIDERS = [
  { id: 'openai', name: 'OpenAI Realtime', mode: 'realtime', via: 'homeframe', models: ['gpt-realtime-2.1-mini', 'gpt-realtime-2.1'], voices: ['marin', 'cedar'], free_tier: false },
  { id: 'gemini', name: 'Gemini Live', mode: 'realtime', via: 'homeframe', models: ['gemini-live-1'], voices: ['Puck'], free_tier: true },
  { id: 'claude', name: 'Claude', mode: 'fast', via: 'home_assistant', models: [], voices: [], free_tier: false },
];
const SETTINGS = {
  enabled: false, provider: 'openai', model: '', voice: '', screens: [], sensitive: null,
  has_key: { openai: false, gemini: false }, providers: PROVIDERS, screen_choices: [], fallback: null,
};
const WALLS = [
  { id: 'p-1', name: 'Kitchen', kind: 'pi', voice_on: true, hands_over: true },
  { id: 'p-2', name: 'Hall', kind: 'pc', voice_on: false, hands_over: null },
];

describe('VoiceRealtime', () => {
  beforeEach(() => {
    mocked.get.mockReset().mockResolvedValue(SETTINGS);
    mocked.save.mockReset().mockImplementation(async (body) => ({ ...SETTINGS, ...body, has_key: { openai: true, gemini: false } }));
    mocked.test.mockReset().mockResolvedValue({ ok: true, message: 'It started talking after 0.6 s' });
  });

  it('says which AI is realtime and which is fast conversation', async () => {
    render(<VoiceRealtime />);
    const claude = await screen.findByRole('cell', { name: 'Claude' });
    expect(claude.parentElement?.textContent).toMatch(/Fast conversation/);
    const openai = screen.getByRole('cell', { name: 'OpenAI Realtime' });
    expect(openai.parentElement?.textContent).toMatch(/Realtime: hears you/);
  });

  it('keeps a stored key when the field is empty, and sends a new one', async () => {
    render(<VoiceRealtime />);
    fireEvent.click(await screen.findByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocked.save).toHaveBeenCalled());
    expect(sent(0).keys).toEqual({ openai: null });
    expect(sent(0).allow_sensitive).toBe(false);
    fireEvent.change(screen.getByLabelText(/^Key/), { target: { value: ' sk-made-up ' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocked.save).toHaveBeenCalledTimes(2));
    expect(sent(1).keys).toEqual({ openai: 'sk-made-up' });
    // With a key stored, Test is offered.
    fireEvent.click(await screen.findByRole('button', { name: 'Test' }));
    expect(await screen.findByText(/0.6 s/)).toBeTruthy();
  });

  it('has one follow-up setting, asked back by default', async () => {
    render(<VoiceRealtime />);
    const always = await screen.findByRole('button', { name: 'After every answer' });
    expect(screen.getByRole('button', { name: 'When the answer asks something back' }).getAttribute('aria-pressed')).toBe('true');
    fireEvent.click(always);
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocked.save).toHaveBeenCalled());
    expect((sent(0) as unknown as { follow_up: string }).follow_up).toBe('always');
  });

  it('allows locks only when the box is ticked', async () => {
    render(<VoiceRealtime />);
    const box = await screen.findByRole('checkbox', { name: /work the locks/ });
    expect((box as HTMLInputElement).checked).toBe(false);
    fireEvent.click(box);
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocked.save).toHaveBeenCalled());
    expect(sent(0).allow_sensitive).toBe(true);
  });

  it('turns realtime on for the screens picked, and says which cannot yet', async () => {
    mocked.get.mockResolvedValue({ ...SETTINGS, has_key: { openai: true, gemini: false }, screen_choices: WALLS });
    render(<VoiceRealtime />);
    const kitchen = await screen.findByRole('checkbox', { name: 'Kitchen' });
    expect((kitchen as HTMLInputElement).disabled).toBe(true);
    fireEvent.click(screen.getByRole('checkbox', { name: /Use realtime voice/ }));
    fireEvent.click(kitchen);
    expect(screen.getByText(/Its voice assistant is off/)).toBeTruthy();
    expect(screen.getByText(/Tablets and phones keep using/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocked.save).toHaveBeenCalled());
    expect(sent(0).enabled).toBe(true);
    expect(sent(0).screens).toEqual(['p-1']);
  });

  it('says when the screens fall back to Home Assistant, and why', async () => {
    mocked.get.mockResolvedValue({
      ...SETTINGS, enabled: true, screens: ['p-1'], screen_choices: [{ ...WALLS[0], hands_over: false }],
      fallback: { why: 'failing', at: '2026-12-21T18:05:00+00:00', detail: 'The provider refused: quota.' },
    });
    render(<VoiceRealtime />);
    expect(await screen.findByText(/because the provider failed: The provider refused: quota\./)).toBeTruthy();
    expect(screen.getByText(/Switches over at this screen's next software update/)).toBeTruthy();
  });

  it('says a missing key sends the screens to Home Assistant', async () => {
    mocked.get.mockResolvedValue({ ...SETTINGS, enabled: true, screens: ['p-1'], screen_choices: WALLS, fallback: { why: 'no_key' } });
    render(<VoiceRealtime />);
    expect(await screen.findByText(/no key is stored for this provider/)).toBeTruthy();
  });
});
