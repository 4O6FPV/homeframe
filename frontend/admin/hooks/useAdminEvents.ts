/**
 * The admin's one event stream (backend api/admin_events.py, ADMIN-UX-PLAN
 * §9.5): the house's status whenever it changes, and a nudge when Activity
 * has something new. It replaces the 30 s polls. While the stream is down
 * the caller polls instead, so a proxy that will not carry a socket still
 * gets counts, only slower.
 */

import { useEffect, useRef, useState } from 'react';

import type { HouseStatus } from '../api';
import { wsUrl } from '../lib/base';

/** Fired on the window when Activity has something new. */
export const ACTIVITY_EVENT = 'hda-activity';
const RETRY_MS = [1_000, 3_000, 10_000, 30_000];
const PING_MS = 25_000;

export function useAdminEvents(enabled: boolean, onStatus: (status: HouseStatus) => void): boolean {
  const [live, setLive] = useState(false);
  const handler = useRef(onStatus);
  handler.current = onStatus;

  useEffect(() => {
    if (!enabled || typeof WebSocket === 'undefined') return undefined;
    let socket: WebSocket | null = null;
    let stopped = false;
    let attempt = 0;
    let retry: number | null = null;
    let ping: number | null = null;

    const open = () => {
      socket = new WebSocket(wsUrl('/ws/admin'));
      socket.onopen = () => {
        setLive(true);
        ping = window.setInterval(() => socket?.readyState === WebSocket.OPEN && socket.send('ping'), PING_MS);
      };
      socket.onmessage = (event) => {
        try {
          // Only a stream that answers counts as up: one that opens and dies
          // keeps backing off instead of reconnecting every second.
          attempt = 0;
          const message = JSON.parse(String(event.data)) as { type: string; status?: HouseStatus };
          if (message.type === 'status' && message.status) handler.current(message.status);
          else if (message.type === 'activity') window.dispatchEvent(new Event(ACTIVITY_EVENT));
        } catch {
          /* a frame that is not ours is ignored */
        }
      };
      socket.onclose = (event) => {
        setLive(false);
        if (ping !== null) window.clearInterval(ping);
        // 1008: not (or no longer) an admin. Asking again will not change that.
        if (stopped || event.code === 1008) return;
        retry = window.setTimeout(open, RETRY_MS[Math.min(attempt, RETRY_MS.length - 1)]);
        attempt += 1;
      };
    };
    open();
    return () => {
      stopped = true;
      if (retry !== null) window.clearTimeout(retry);
      if (ping !== null) window.clearInterval(ping);
      socket?.close();
      setLive(false);
    };
  }, [enabled]);

  return live;
}
