/**
 * The screen right now (#104): Turn on and Turn off, as Home Assistant's
 * screen switch does, and the hold a person's "on" puts on the night: "On
 * until 1:30 AM · End now". The scheduler holds an "on" during the night
 * window for an hour or until the window closes, whichever comes first
 * (backend rules/screen.py); an "off" holds until the next night boundary.
 * When its sleep signal ended a night early, it says so (#105).
 */

import { useCallback, useEffect, useState } from 'react';

import { api, type PanelInfo, type ScreenNow } from '../../api';
import { Button, Status } from '../ui/ad';
import { t } from '../../../src/core/i18n.js';
import { formatTime } from '../../../src/core/format.js';

/** The scheduler's target, in a word. */
export function screenWord(now: ScreenNow | null): string {
  if (!now || now.target === null) return t('admin.screen.now.unknown');
  if (now.target === 'awake' || now.target === 'dim') return t('admin.screen.now.on');
  if (now.target === 'off') return t('admin.screen.now.off');
  return t('admin.screen.now.resting');
}

/** "sleep state" for input_select.sleep_state: the entity as a person reads its id. */
export function entityWords(entityId: string): string {
  return (entityId.split('.')[1] ?? entityId).replace(/_/g, ' ');
}

/** "Woke at 3:00 AM: sleep state went awake" (#105), or null. */
export function nightWakeLine(now: ScreenNow | null): string | null {
  const woke = now?.night_wake;
  if (!woke) return null;
  return t('admin.screen.now.nightWake', { time: formatTime(woke.at), entity: entityWords(woke.entity), state: woke.state });
}

export function ScreenNowRow({ panel }: { panel: PanelInfo }) {
  const [now, setNow] = useState<ScreenNow | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => {
    api.screenNow(panel.id).then((next) => { setNow(next); setError(null); }).catch(() => undefined);
  }, [panel.id]);
  useEffect(() => { load(); }, [load]);

  // When the hold runs out, read the screen again: the night has it back.
  useEffect(() => {
    if (!now?.held_until) return undefined;
    const wait = Math.max(0, new Date(now.held_until).getTime() - Date.now()) + 1000;
    const timer = setTimeout(load, Math.min(wait, 2 ** 31 - 1));
    return () => clearTimeout(timer);
  }, [now?.held_until, load]);

  async function act(call: () => Promise<ScreenNow>) {
    setBusy(true);
    try {
      setNow(await call());
      setError(null);
    } catch (cause) {
      setError((cause as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="hda-frow">
      <span className="hda-frow__label">{t('admin.screen.now.label')}</span>
      <div className="hda-frow__control">
        {now?.held_until ? (
          <p className="m-0" data-screen-hold="">
            {t('admin.screen.now.heldUntil', { time: formatTime(now.held_until) })}
            {' · '}
            <Button size="tiny" variant="quiet" disabled={busy} onClick={() => void act(() => api.endScreenHold(panel.id))}>
              {t('admin.screen.now.endNow')}
            </Button>
          </p>
        ) : (
          <div className="flex flex-wrap items-center gap-sm">
            <span>{screenWord(now)}</span>
            <Button size="tiny" disabled={busy} onClick={() => void act(() => api.setScreen(panel.id, true))}>
              {t('admin.screen.now.turnOn')}
            </Button>
            <Button size="tiny" disabled={busy} onClick={() => void act(() => api.setScreen(panel.id, false))}>
              {t('admin.screen.now.turnOff')}
            </Button>
          </div>
        )}
        {nightWakeLine(now) ? <p className="m-0" data-night-wake="">{nightWakeLine(now)}</p> : null}
        <p className="hda-frow__from">{t('admin.screen.now.hint')}</p>
        {error ? <Status status={{ tone: 'error', message: error }} /> : null}
      </div>
    </div>
  );
}
