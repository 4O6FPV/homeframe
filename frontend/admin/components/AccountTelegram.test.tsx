/**
 * Account → Telegram (#136): hidden unless the house has the bot on; a code
 * with how long it still works and how to send it; a fresh one once it runs out.
 */

import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const api = vi.hoisted(() => ({ myTelegram: vi.fn(), myTelegramCode: vi.fn(), mySignal: vi.fn(), mySignalCode: vi.fn() }));
vi.mock('../api/inbox', () => ({ inboxApi: api }));

import { AccountTelegram, timeLeft } from './AccountTelegram';

const NOW = 1_780_000_000_000;

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  vi.setSystemTime(NOW);
  api.myTelegram.mockResolvedValue({ enabled: true, bot: 'house_bot', linked: false });
  api.myTelegramCode.mockResolvedValue({
    code: 'K7QF2M9X', expires: NOW / 1000 + 900, bot: 'house_bot', link: 'https://t.me/house_bot?start=K7QF2M9X',
  });
});
afterEach(() => vi.useRealTimers());

describe('linking your own Telegram', () => {
  it('counts down what is left of a code', () => {
    expect(timeLeft(NOW / 1000 + 900, NOW)).toBe('15:00');
    expect(timeLeft(NOW / 1000 + 65, NOW)).toBe('1:05');
    expect(timeLeft(NOW / 1000 - 5, NOW)).toBe('0:00');
  });

  it('is not shown while the house has no bot', async () => {
    api.myTelegram.mockResolvedValue({ enabled: false, bot: '', linked: false });
    const { container } = render(<AccountTelegram />);
    await act(async () => {});
    expect(container.textContent).toBe('');
  });

  it('shows the code, how to send it and the time left, then offers a new one', async () => {
    render(<AccountTelegram />);
    fireEvent.click(await screen.findByRole('button', { name: 'Get my link code' }));
    expect((await screen.findByTestId('telegram-code')).textContent).toBe('K7QF2M9X');
    expect(screen.getByText('In Telegram, open @house_bot and send /start K7QF2M9X. The code works once.')).toBeTruthy();
    expect(screen.getByText(/^Works for 1[45]:[0-5][0-9] more$/)).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Open Telegram with the code filled in' }).getAttribute('href'))
      .toBe('https://t.me/house_bot?start=K7QF2M9X');
    await act(async () => {}); // the countdown's effect has started
    await act(async () => { vi.advanceTimersByTime(901_000); });
    expect(screen.getByText('That code ran out. Get a new one.')).toBeTruthy();
    expect(screen.queryByTestId('telegram-code')).toBeNull();
    expect(screen.getByRole('button', { name: 'Get my link code' })).toBeTruthy();
  });
});

describe('linking your own Signal', () => {
  it('shows the code and the household number to send it to', async () => {
    api.mySignal.mockResolvedValue({ enabled: true, bot: '+15550100', linked: true });
    api.mySignalCode.mockResolvedValue({ code: 'K7QF2M9X', expires: NOW / 1000 + 900, bot: '+15550100', link: 'https://signal.me/#p/+15550100' });
    render(<AccountTelegram on="signal" />);
    expect(await screen.findByText(/^Your Signal is linked\. Anything you send to \+15550100/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Link another Signal account' }));
    expect((await screen.findByTestId('signal-code')).textContent).toBe('K7QF2M9X');
    expect(screen.getByText('In Signal, start a chat with +15550100 and send K7QF2M9X. The code works once.')).toBeTruthy();
    expect(screen.getByRole('link', { name: "Open a chat with the household's number" }).getAttribute('href'))
      .toBe('https://signal.me/#p/+15550100');
  });
});
