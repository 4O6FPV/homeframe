/**
 * The TV remote, against a stubbed `fetch` rather than a stubbed client: what
 * is pinned is the request itself — the route, the JSON body the server's
 * RemoteKey model reads, and the CSRF header every mutating call carries.
 */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { TvRemote } from './TvRemote';

const fetchMock = vi.fn();

function keyCalls() {
  return fetchMock.mock.calls
    .filter(([url]) => String(url).endsWith('/api/tv-hub/tvs/office/remote/key'))
    .map(([, init]) => init as RequestInit);
}

beforeEach(() => {
  document.cookie = 'hadash_csrf=csrf-abc';
  // jsdom has no object URLs.
  URL.createObjectURL = vi.fn(() => 'blob:screen');
  URL.revokeObjectURL = vi.fn();
  fetchMock.mockImplementation(async (url: string | URL) =>
    String(url).includes('/screen')
      ? new Response(new Blob(['jpeg']), { status: 200, headers: { 'Content-Type': 'image/jpeg' } })
      : new Response(JSON.stringify({ ok: true }), { status: 200, headers: { 'Content-Type': 'application/json' } }),
  );
  vi.stubGlobal('fetch', fetchMock);
});
afterEach(() => {
  vi.unstubAllGlobals();
  fetchMock.mockReset();
});

describe('the TV remote', () => {
  it('posts a key press with the key, a short press, and the CSRF header', async () => {
    render(<TvRemote tv={{ id: 'office', name: 'Office' }} onClose={() => {}} />);
    expect(await screen.findByAltText("What's on the Office TV")).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: 'Up' }));
    await waitFor(() => expect(keyCalls()).toHaveLength(1));
    const [press] = keyCalls();
    expect(press?.method).toBe('POST');
    expect(JSON.parse(String(press?.body))).toEqual({ key: 'up', long: false });
    expect((press?.headers as Record<string, string>)['X-CSRF-Token']).toBe('csrf-abc');
  });

  it('makes a right-click a long press, and arrow keys drive the TV too', async () => {
    render(<TvRemote tv={{ id: 'office', name: 'Office' }} onClose={() => {}} />);
    fireEvent.contextMenu(screen.getByRole('button', { name: 'Home' }));
    await waitFor(() => expect(keyCalls()).toHaveLength(1));
    expect(JSON.parse(String(keyCalls()[0]?.body))).toEqual({ key: 'home', long: true });

    const remote = screen.getByRole('region', { name: 'Office remote' });
    fireEvent.keyDown(remote, { key: 'ArrowLeft' });
    await waitFor(() => expect(keyCalls()).toHaveLength(2));
    expect(JSON.parse(String(keyCalls()[1]?.body))).toEqual({ key: 'left', long: false });

    // Outside the remote the keys are the page's: a menu's arrows, a dialog's Escape.
    fireEvent.keyDown(window, { key: 'ArrowLeft' });
    fireEvent.keyDown(document.body, { key: 'Escape' });
    expect(keyCalls()).toHaveLength(2);
    // Enter on one of the remote's own buttons presses that button, not OK.
    fireEvent.keyDown(screen.getByRole('button', { name: 'Home' }), { key: 'Enter' });
    expect(keyCalls()).toHaveLength(2);

    // Typing in the text box is typing, not steering.
    fireEvent.keyDown(screen.getByRole('textbox', { name: 'Text to type on the TV' }), { key: 'ArrowLeft' });
    expect(keyCalls()).toHaveLength(2);
  });

  it('types text on the TV', async () => {
    render(<TvRemote tv={{ id: 'office', name: 'Office' }} onClose={() => {}} />);
    const box = screen.getByRole('textbox', { name: 'Text to type on the TV' });
    fireEvent.change(box, { target: { value: 'star trek' } });
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));
    await waitFor(() => {
      const call = fetchMock.mock.calls.find(([url]) => String(url).endsWith('/remote/text'));
      expect(JSON.parse(String((call?.[1] as RequestInit).body))).toEqual({ text: 'star trek' });
    });
    await waitFor(() => expect((box as HTMLInputElement).value).toBe(''));
  });

  it("says why there is no picture when the TV can't be reached", async () => {
    fetchMock.mockImplementation(async () =>
      new Response(JSON.stringify({ detail: 'adb: connection refused' }), { status: 409 }),
    );
    render(<TvRemote tv={{ id: 'office', name: 'Office' }} onClose={() => {}} />);
    expect(await screen.findByText('adb: connection refused')).toBeTruthy();
  });
});
