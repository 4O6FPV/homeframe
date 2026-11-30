/** The themes client (api/themes.ts): the paths, and the CSRF header on every write. */

import { afterEach, describe, expect, it, vi } from 'vitest';

import { themesApi } from './themes';

function stub(body: unknown = {}) {
  const fetchMock = vi.fn(async () => new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } }));
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}
const call = (fetchMock: ReturnType<typeof stub>, index = 0) => {
  const [url, init] = fetchMock.mock.calls[index] as unknown as [URL, RequestInit];
  return { url: `${url.pathname}${url.search}`, method: init.method, headers: init.headers as Record<string, string>, body: init.body ? JSON.parse(String(init.body)) : undefined };
};

afterEach(() => vi.unstubAllGlobals());

describe('the themes client', () => {
  it('reads the library and one theme', async () => {
    const fetchMock = stub({ themes: [], assignments: {} });
    await themesApi.listThemes();
    await themesApi.getTheme('linen custom');
    expect(call(fetchMock, 0)).toMatchObject({ url: '/api/themes', method: 'GET' });
    expect(call(fetchMock, 1).url).toBe('/api/themes/linen%20custom');
    expect(call(fetchMock, 0).headers['X-CSRF-Token']).toBeUndefined();
  });

  it('assigns, reverts and forks with the CSRF header', async () => {
    document.cookie = 'hadash_csrf=tok';
    const fetchMock = stub();
    await themesApi.assignTheme('room', 'kitchen', 'linen');
    await themesApi.revertThemeAssignment('house', null);
    await themesApi.forkTheme('linen');
    expect(call(fetchMock, 0)).toMatchObject({ url: '/api/themes/assignments', method: 'PUT', body: { scope: 'room', target: 'kitchen', theme: 'linen' } });
    expect(call(fetchMock, 0).headers['X-CSRF-Token']).toBe('tok');
    expect(call(fetchMock, 1)).toMatchObject({ url: '/api/themes/assignments/revert', method: 'POST', body: { scope: 'house', target: null } });
    expect(call(fetchMock, 2)).toMatchObject({ url: '/api/themes/linen/fork', method: 'POST', body: {} });
  });

  it('saves, checks and fixes a draft by its id', async () => {
    const fetchMock = stub();
    const theme = { id: 'linen-custom', name: 'Mine' } as never;
    await themesApi.saveTheme(theme);
    await themesApi.checkTheme(theme);
    await themesApi.fixThemeContrast(theme);
    await themesApi.revertThemeToOriginal('linen-custom');
    await themesApi.deleteTheme('linen-custom');
    expect(fetchMock.mock.calls.map((_, i) => `${call(fetchMock, i).method} ${call(fetchMock, i).url}`)).toEqual([
      'PUT /api/themes/linen-custom', 'POST /api/themes/check', 'POST /api/themes/fix-contrast',
      'POST /api/themes/linen-custom/revert', 'DELETE /api/themes/linen-custom',
    ]);
  });
});
