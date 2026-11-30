/**
 * A save from an older copy (another tab saved since) comes back as 409 with
 * the server's revision in `X-Current-Revision` (backend api/revision.py).
 * The request layer turns that into one error with one sentence, so every page
 * that shows a failed save's message says the same thing.
 */

import { afterEach, describe, expect, it, vi } from 'vitest';

import { ApiError, STALE_MESSAGE, StaleError, ifRevision, isStale, request, requestUpload } from './http';

function reply(status: number, body: unknown, headers: Record<string, string> = {}) {
  return vi.fn(async () =>
    new Response(JSON.stringify(body), {
      status,
      headers: { 'Content-Type': 'application/json', ...headers },
    }),
  );
}

afterEach(() => vi.unstubAllGlobals());

describe('stale saves', () => {
  it('sends the loaded revision and turns the refusal into the shared message', async () => {
    const fetch = reply(409, { detail: 'whatever the server said' }, { 'X-Current-Revision': '4' });
    vi.stubGlobal('fetch', fetch);

    const saving = request('PUT', '/api/rooms/kitchen', { name: 'Galley' }, ifRevision(3));
    const error = await saving.catch((cause: unknown) => cause);

    const url = (fetch.mock.calls[0] as unknown as [URL])[0];
    expect(url.searchParams.get('if_revision')).toBe('3');
    expect(isStale(error)).toBe(true);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as StaleError).message).toBe(STALE_MESSAGE);
    expect((error as StaleError).status).toBe(409);
    expect((error as StaleError).currentRevision).toBe(4);
  });

  it('leaves any other 409 as the server worded it', async () => {
    vi.stubGlobal('fetch', reply(409, { detail: 'Kitchen panel is in this room. Move it first.' }));
    const error = await request('DELETE', '/api/rooms/kitchen').catch((cause: unknown) => cause);
    expect(isStale(error)).toBe(false);
    expect((error as ApiError).message).toBe('Kitchen panel is in this room. Move it first.');
  });

  it('sends no revision when the page has none', async () => {
    const fetch = reply(200, { ok: true });
    vi.stubGlobal('fetch', fetch);
    await request('PUT', '/api/rooms/kitchen', {}, ifRevision(undefined));
    const url = (fetch.mock.calls[0] as unknown as [URL])[0];
    expect(url.searchParams.has('if_revision')).toBe(false);
  });
});

/** An XMLHttpRequest that answers when the test says, and reports progress on cue. */
class FakeXhr {
  static last: FakeXhr | null = null;
  method = '';
  path = '';
  headers: Record<string, string> = {};
  body: unknown = null;
  status = 0;
  statusText = '';
  responseText = '';
  withCredentials = false;
  upload: { onprogress: ((event: { lengthComputable: boolean; loaded: number; total: number }) => void) | null } = { onprogress: null };
  onload: (() => void) | null = null;
  onerror: (() => void) | null = null;
  onabort: (() => void) | null = null;
  constructor() {
    FakeXhr.last = this;
  }
  open(method: string, path: string) {
    this.method = method;
    this.path = path;
  }
  setRequestHeader(name: string, value: string) {
    this.headers[name] = value;
  }
  getResponseHeader(name: string) {
    return name.toLowerCase() === 'content-type' ? 'application/json' : null;
  }
  send(body: unknown) {
    this.body = body;
  }
  answer(status: number, body: unknown) {
    this.status = status;
    this.responseText = JSON.stringify(body);
    this.onload?.();
  }
}

describe('uploads', () => {
  it('sends the form with the CSRF header, reports progress and answers with the body', async () => {
    vi.stubGlobal('XMLHttpRequest', FakeXhr);
    document.cookie = 'hadash_csrf=tok123';
    const heard: number[] = [];
    const form = new FormData();
    const sending = requestUpload<{ id: string }>('POST', '/api/alarms/sounds', form, (f) => heard.push(f));
    const xhr = FakeXhr.last!;
    expect(xhr.method).toBe('POST');
    expect(xhr.path).toBe('/api/alarms/sounds');
    expect(xhr.headers['X-CSRF-Token']).toBe('tok123');
    expect(xhr.body).toBe(form);
    xhr.upload.onprogress?.({ lengthComputable: true, loaded: 25, total: 100 });
    xhr.upload.onprogress?.({ lengthComputable: true, loaded: 100, total: 100 });
    xhr.answer(200, { id: 'u-1' });
    expect(await sending).toEqual({ id: 'u-1' });
    expect(heard).toEqual([0.25, 1]);
  });

  it('turns a refusal into the same error as every other call', async () => {
    vi.stubGlobal('XMLHttpRequest', FakeXhr);
    const sending = requestUpload('POST', '/api/alarms/sounds', new FormData());
    FakeXhr.last!.answer(422, { detail: 'An MP3, OGG, M4A, AAC, WAV or FLAC file' });
    const error = await sending.catch((cause: unknown) => cause);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).status).toBe(422);
    expect((error as ApiError).message).toBe('An MP3, OGG, M4A, AAC, WAV or FLAC file');
  });

  it('says so when the upload never reached the server', async () => {
    vi.stubGlobal('XMLHttpRequest', FakeXhr);
    const sending = requestUpload('POST', '/api/alarms/sounds', new FormData());
    FakeXhr.last!.onerror?.();
    expect(((await sending.catch((cause: unknown) => cause)) as ApiError).message).toBe('The upload did not reach the server.');
  });
});
