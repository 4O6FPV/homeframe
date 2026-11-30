import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it, vi } from 'vitest';

/* The sign-in page's script (backend homeframe/pages/login.js), run as the
 * page runs it, with its own `location` and `fetch` so where it sends the
 * browser after a sign-in can be read. */
const LOGIN = readFileSync(resolve(import.meta.dirname, '../../../backend/homeframe/pages/login.js'), 'utf8');

async function signInWith(next, user = { role: 'viewer' }) {
  document.body.innerHTML = `<form id="f"><input id="u" value="a"><input id="p" value="b">
    <button id="go"></button></form><p id="err" hidden></p>`;
  const location = {
    origin: 'http://house.lan',
    search: next === undefined ? '' : `?next=${encodeURIComponent(next)}`,
    assign: vi.fn(),
  };
  const fetch = vi.fn(async () => ({ ok: true, status: 200, json: async () => ({ user }) }));
  new Function('location', 'fetch', LOGIN)(location, fetch);
  document.getElementById('f').dispatchEvent(new Event('submit', { cancelable: true }));
  await vi.waitFor(() => expect(location.assign).toHaveBeenCalled());
  return location.assign.mock.calls[0][0];
}

describe('sign-in page: where it goes next', () => {
  it('follows a path on this server', async () => {
    expect(await signInWith('/admin?tab=screens#top')).toBe('http://house.lan/admin?tab=screens#top');
    expect(await signInWith('/dashboards/kitchen')).toBe('http://house.lan/dashboards/kitchen');
  });

  it.each([
    '//evil.example/x',
    '/\\evil.example/x',
    '/\t/evil.example/x',
    'https://evil.example/',
    'javascript:alert(1)',
    'admin',
  ])('never leaves this server for %j', async (next) => {
    expect(await signInWith(next)).toBe('http://house.lan/panel');
  });

  it('lands an admin on the desk when nothing was asked for', async () => {
    expect(await signInWith(undefined, { role: 'admin' })).toBe('http://house.lan/admin');
  });
});
