/**
 * Changes reaching devices, visibly (ADMIN-UX-PLAN §9.5): under every save
 * that affects a screen, the line that says whether it took it.
 *
 * `useApply(panelId)` returns the line and a `sent(board?)` to call after a
 * 2xx. It then asks the screen what it reports (GET /api/panels/{id}/live)
 * once a second for up to 20 seconds: "Applied on Hall screen ✓" when its
 * page says it shows the expected board (or, for a setting with no board, as
 * soon as it is connected to receive it); "Hall screen is not connected: it
 * gets this when it is back" when it is not. Never "Applied" before the
 * screen has said so.
 */

import { Check } from 'lucide-react';
import { useCallback, useEffect, useRef, useState } from 'react';

import { api } from '../../api';
import { isolate } from '../../../src/core/format.js';
import { formatLocale } from '../../../src/core/i18n.js';

type Line = { tone: 'busy' | 'ok' | 'idle'; text: string } | null;

export function useApply(panelId: string, name: string) {
  const [line, setLine] = useState<Line>(null);
  const timer = useRef<number | null>(null);
  // Each `sent()` is one round of asking; a newer one (or leaving the page)
  // ends the older, including an answer still on its way.
  const round = useRef(0);
  const stop = () => {
    round.current += 1;
    if (timer.current !== null) window.clearTimeout(timer.current);
    timer.current = null;
  };
  useEffect(() => stop, []);

  const sent = useCallback((board?: string | null) => {
    stop();
    const mine = round.current;
    const started = Date.now();
    // A screen reloading onto a new board is briefly not connected: only a run
    // of answers says it is really away.
    let away = 0;
    setLine({ tone: 'busy', text: `Sending to ${isolate(name)}…` });
    const ask = async () => {
      try {
        const live = await api.panelLive(panelId);
        if (round.current !== mine) return;
        if (!live.connected) {
          away += 1;
          if (away >= 3) {
            setLine({ tone: 'idle', text: `${isolate(name)} is not connected. It gets this when it is back.` });
            return;
          }
        } else {
          away = 0;
          if (!board || live.showing.includes(board)) {
            const at = new Date().toLocaleTimeString(formatLocale(), { hour: '2-digit', minute: '2-digit' });
            setLine({ tone: 'ok', text: `Applied on ${isolate(name)}, ${at}` });
            return;
          }
        }
      } catch {
        if (round.current !== mine) return;
      }
      if (Date.now() - started > 20_000) {
        setLine({ tone: 'idle', text: `Sent to ${isolate(name)}. It has not said it switched yet.` });
        return;
      }
      timer.current = window.setTimeout(() => void ask(), 1000);
    };
    void ask();
  }, [panelId, name]);

  return { line, sent };
}

export function ApplyStatus({ line }: { line: Line }) {
  return (
    <p className={`hda-apply${line ? ` hda-apply--${line.tone}` : ''}`} role="status" aria-live="polite">
      {line?.tone === 'ok' ? <Check aria-hidden="true" /> : null}
      {line?.text ?? ''}
    </p>
  );
}
