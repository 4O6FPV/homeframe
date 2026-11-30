/**
 * Live HA state for the builder preview — FR-B-3, FR-B-4.
 *
 * "Preview mode streams live HA data so it's byte-for-byte what publishes."
 *
 * Uses the admin-only preview WebSocket, which is the same subscription and
 * fan-out machinery panels use — so preview does not merely *look* like the
 * panel, it is fed by the same path (FR-HA-6 still applies: only the draft's
 * entities are subscribed).
 */

import { useEffect, useRef, useState } from 'react';
import { wsUrl } from '../lib/base';

export function usePreviewStates(entityIds: string[], enabled: boolean) {
  const [states, setStates] = useState<Record<string, unknown>>({});
  const [connected, setConnected] = useState(false);
  const socketRef = useRef<WebSocket | null>(null);

  // Sorted + joined so a re-render with the same entities does not reconnect.
  const key = [...entityIds].sort().join(',');

  useEffect(() => {
    if (!enabled || !key) {
      socketRef.current?.close();
      socketRef.current = null;
      setConnected(false);
      return undefined;
    }

    const url = wsUrl(`/ws/preview?entity_ids=${encodeURIComponent(key)}`);

    let closed = false;
    let socket: WebSocket;
    try {
      socket = new WebSocket(url);
    } catch {
      return undefined;
    }
    socketRef.current = socket;

    socket.onopen = () => !closed && setConnected(true);
    socket.onclose = () => !closed && setConnected(false);
    socket.onmessage = (event) => {
      let message: { type?: string; states?: Record<string, unknown> };
      try {
        message = JSON.parse(event.data);
      } catch {
        return;
      }
      if (message.type === 'states') {
        setStates(message.states ?? {});
      } else if (message.type === 'state_changed') {
        setStates((current) => {
          const next = { ...current };
          for (const [entityId, state] of Object.entries(message.states ?? {})) {
            if (state === null) delete next[entityId];
            else next[entityId] = state;
          }
          return next;
        });
      }
    };

    return () => {
      closed = true;
      socket.close();
      socketRef.current = null;
      setConnected(false);
    };
  }, [key, enabled]);

  return { states, connected };
}
