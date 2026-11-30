/**
 * The address a screen should open, for the words and settings the admin
 * hands to a device ("open http://…/pair", an e-ink display's server).
 *
 * Opened directly, that is this page's own origin. Opened inside Home
 * Assistant (ingress, lib/base.ts), the page's origin is Home Assistant's, which
 * a screen cannot use, so the server says its own address on the home network
 * (`GET /api/server/address`).
 */
import { useEffect, useState } from 'react';

import { request } from '../api/http';
import { basePath } from './base';

let asked: Promise<string> | null = null;

export function serverOrigin(): Promise<string> {
  if (!basePath()) return Promise.resolve(window.location.origin);
  asked ??= request<{ origin: string | null }>('GET', '/api/server/address')
    .then((answer) => answer.origin ?? window.location.origin)
    .catch(() => window.location.origin);
  return asked;
}

export function useServerOrigin(): string {
  const [origin, setOrigin] = useState(window.location.origin);
  useEffect(() => {
    let live = true;
    void serverOrigin().then((value) => {
      if (live) setOrigin(value);
    });
    return () => {
      live = false;
    };
  }, []);
  return origin;
}
