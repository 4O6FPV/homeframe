/**
 * The shared request path for the admin API client.
 *
 * Every mutating call carries the CSRF header (FR-SEC-1's double-submit), read
 * from the deliberately-readable cookie. Centralizing it here means an endpoint
 * cannot be added later that quietly forgets it — which is exactly the bug that
 * silently 403'd every WebRTC negotiation in M2.
 */

import { withBase } from '../lib/base';

export function csrfToken(): string {
  const match = document.cookie.match(/(?:^|;\s*)hadash_csrf=([^;]+)/);
  return match?.[1] ? decodeURIComponent(match[1]) : '';
}

/**
 * A session that ends while the admin is open (it expired, or a password
 * change elsewhere revoked it) fails every read with a 401. Rather than each
 * screen showing that as empty, the app hears it once and shows the sign-in.
 * The boot check (`/api/auth/me`) answers that question itself.
 */
export const SIGNED_OUT_EVENT = 'hadash:signed-out';

function signedOutIf(status: number, path: string): void {
  if (status === 401 && !path.startsWith('/api/auth/')) window.dispatchEvent(new Event(SIGNED_OUT_EVENT));
}

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly detail?: unknown,
  ) {
    super(message);
  }
}

/**
 * A save refused because the record changed since this page loaded it — in
 * another tab, or by someone else (backend api/revision.py). Every record the
 * admin edits carries a `revision`; sending it back with `ifRevision` turns a
 * silent overwrite of the other save into this error, said the same way on
 * every page because it is made here, not per screen.
 */
export const STALE_MESSAGE = 'Changed elsewhere — reload to see the latest.';

export class StaleError extends ApiError {
  constructor(
    /** The revision the server holds now. */
    readonly currentRevision: number,
    detail?: unknown,
  ) {
    super(STALE_MESSAGE, 409, detail);
  }
}

export function isStale(error: unknown): error is StaleError {
  return error instanceof StaleError;
}

/** The query that makes a save an edit from `revision`; none, unchecked. */
export function ifRevision(revision: number | undefined): { if_revision?: number } {
  return revision === undefined ? {} : { if_revision: revision };
}

/** The error a failed response becomes — one shape for both request kinds. */
async function failure(response: Response, path: string): Promise<ApiError> {
  signedOutIf(response.status, path);
  let detail: unknown;
  try {
    detail = await response.json();
  } catch {
    detail = await response.text();
  }
  const current = response.headers.get('X-Current-Revision');
  if (response.status === 409 && current !== null) return new StaleError(Number(current), detail);
  const message =
    typeof detail === 'object' && detail !== null && 'detail' in detail
      ? String((detail as { detail: unknown }).detail)
      : `${response.status} ${response.statusText}`;
  return new ApiError(message, response.status, detail);
}

/** The JSON request every endpoint goes through. Exported for the modules
 *  that keep their own endpoint table beside this one (`tvhub.ts`). */
export async function request<T>(
  method: string,
  path: string,
  body?: unknown,
  params?: Record<string, string | number | boolean | string[] | undefined>,
): Promise<T> {
  const url = new URL(withBase(path), window.location.origin);
  for (const [key, value] of Object.entries(params ?? {})) {
    if (value === undefined) continue;
    if (Array.isArray(value)) for (const item of value) url.searchParams.append(key, item);
    else url.searchParams.set(key, String(value));
  }

  const response = await fetch(url, {
    method,
    credentials: 'same-origin',
    headers: {
      Accept: 'application/json',
      ...(body === undefined ? {} : { 'Content-Type': 'application/json' }),
      ...(method === 'GET' ? {} : { 'X-CSRF-Token': csrfToken() }),
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });

  if (!response.ok) throw await failure(response, path);

  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

/**
 * A multipart request. It cannot go through `request` — that helper sets a
 * JSON content type, and letting the browser set its own boundary is the
 * whole point of a multipart body. Same CSRF header, same error shape.
 */
export async function requestForm<T>(method: string, path: string, form: FormData): Promise<T> {
  const response = await fetch(withBase(path), {
    method,
    credentials: 'same-origin',
    headers: { 'X-CSRF-Token': csrfToken() },
    body: form,
  });
  if (!response.ok) throw await failure(response, path);
  return (await response.json()) as T;
}

/**
 * A file sent as it is (`application/octet-stream`): the server reads the
 * bytes itself and caps them as they arrive, with nothing spooled to disk on
 * the way (a `.homeframe` file, backend api/packages.py). Same CSRF header,
 * same error shape.
 */
export async function requestBytes<T>(
  path: string,
  body: Blob,
  params?: Record<string, string>,
): Promise<T> {
  const url = new URL(withBase(path), window.location.origin);
  for (const [key, value] of Object.entries(params ?? {})) url.searchParams.set(key, value);
  const response = await fetch(url, {
    method: 'POST',
    credentials: 'same-origin',
    headers: {
      Accept: 'application/json',
      'Content-Type': 'application/octet-stream',
      'X-CSRF-Token': csrfToken(),
    },
    body,
  });
  if (!response.ok) throw await failure(response, path);
  return (await response.json()) as T;
}

/**
 * A multipart upload that says how far it has got: `fetch` cannot report how
 * much of a request body has gone, so this one is an XMLHttpRequest. Same CSRF
 * header, and a refusal is read by the same `failure` as every other call.
 * `onProgress` hears 0..1 while the body goes up.
 */
export function requestUpload<T>(
  method: string,
  path: string,
  form: FormData,
  onProgress?: (fraction: number) => void,
): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open(method, withBase(path));
    xhr.withCredentials = true;
    xhr.setRequestHeader('Accept', 'application/json');
    xhr.setRequestHeader('X-CSRF-Token', csrfToken());
    if (onProgress) {
      xhr.upload.onprogress = (event) => {
        if (event.lengthComputable && event.total > 0) onProgress(event.loaded / event.total);
      };
    }
    xhr.onerror = () => reject(new ApiError('The upload did not reach the server.', 0));
    xhr.onabort = () => reject(new ApiError('The upload was stopped.', 0));
    xhr.onload = () => {
      const response = new Response(xhr.status === 204 ? null : xhr.responseText, {
        status: xhr.status,
        statusText: xhr.statusText,
        headers: { 'Content-Type': xhr.getResponseHeader('Content-Type') ?? 'text/plain' },
      });
      if (!response.ok) {
        void failure(response, path).then(reject);
        return;
      }
      response.json().then((body: unknown) => resolve(body as T), () => resolve(undefined as T));
    };
    xhr.send(form);
  });
}
