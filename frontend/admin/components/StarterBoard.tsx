/**
 * A starter board, shown before it is used (backend core/starter.py).
 *
 * What a room's board would be, made from what Home Assistant has there: its
 * buttons, its scenes, what every screen carries (weather, events, who is
 * home, the doors, status only) and what this kind of room adds (timers in a
 * kitchen, the bedside clock in a bedroom, what's playing in a living room).
 * Two choices: **Use this board** and **Start blank**. A board somebody here
 * made or changed is never offered for replacing: it says so instead.
 *
 * `scope` is a room's id, or 'house' (screens in no room). With `deferred`,
 * nothing is made here: the choice goes to `onChoose` and the caller makes it
 * (Pair by code makes the board as it pairs the screen).
 */

import { useCallback, useEffect, useRef, useState } from 'react';

import { api, ApiError } from '../api';
import type { StarterChoice, StarterPreview } from '../api';
import { t } from '../../src/core/i18n.js';
import { isolate } from '../../src/core/format.js';
import { Button, Chip, Note, Segmented, Status } from './ui/ad';

type Feedback = { tone: 'ok' | 'error' | 'busy'; message: string } | null;

function HouseFacts({ house }: { house: StarterPreview['house'] }) {
  const lines = [
    house.weather ? t('admin.starter.house.weather') : null,
    house.calendars ? t('admin.starter.house.calendars', { count: house.calendars }) : null,
    house.people ? t('admin.starter.house.people', { count: house.people }) : null,
    house.doors ? t('admin.starter.house.doors', { count: house.doors }) : null,
    house.cameras ? t('admin.starter.house.cameras', { count: house.cameras }) : null,
  ].filter(Boolean) as string[];
  if (!lines.length) return null;
  return (
    <div className="grid gap-2xs">
      <h4 className="m-0 text-sm font-semibold">{t('admin.starter.everywhere')}</h4>
      <ul className="m-0 grid gap-2xs pl-lg text-sm">{lines.map((line) => <li key={line}>{line}</li>)}</ul>
    </div>
  );
}

export function StarterBoard({ scope, deferred = false, choice: chosen, onChoose, onMade, onState }: {
  scope: string;
  /** The preview's state, for a caller that acts on it (Pair by code). */
  onState?: (state: StarterPreview['state']) => void;
  deferred?: boolean;
  /** With `deferred`: the choice the caller holds. */
  choice?: StarterChoice;
  onChoose?: (choice: StarterChoice) => void;
  onMade?: () => void;
}) {
  const [choice, setChoice] = useState<StarterChoice>(chosen ?? 'starter');
  const [preview, setPreview] = useState<StarterPreview | null>(null);
  const [failed, setFailed] = useState(false);
  const [status, setStatus] = useState<Feedback>(null);
  const [busy, setBusy] = useState(false);

  // Only the newest answer counts: a slow preview for the other choice never replaces it.
  const asked = useRef(0);
  const load = useCallback((which: StarterChoice) => {
    setFailed(false);
    const mine = ++asked.current;
    api.starterPreview(scope, which)
      .then((body) => { if (mine === asked.current) { setPreview(body); onState?.(body.state); } })
      .catch(() => { if (mine === asked.current) { setPreview(null); setFailed(true); } });
  }, [scope, onState]);
  useEffect(() => { load(choice); }, [load, choice]);
  useEffect(() => { if (chosen) setChoice(chosen); }, [chosen]);

  const roomName = preview?.room ? isolate(preview.room.name) : '';

  const pick = async (next: StarterChoice) => {
    setChoice(next);
    if (deferred) { onChoose?.(next); return; }
    setBusy(true);
    setStatus({ tone: 'busy', message: t('admin.starter.making') });
    try {
      await api.makeStarter(scope, next);
      setStatus({
        tone: 'ok',
        message: next === 'blank'
          ? t('admin.starter.made.blank', { room: roomName })
          : scope === 'house' ? t('admin.starter.made.house') : t('admin.starter.made.room', { room: roomName }),
      });
      load(next);
      onMade?.();
    } catch (error) {
      setStatus({ tone: 'error', message: (error as ApiError).message });
    } finally {
      setBusy(false);
    }
  };

  if (failed) {
    return (
      <div className="grid gap-xs" data-empty-state="">
        <Note tone="alert">{t('admin.starter.unreachable')}</Note>
        <div><Button size="sm" onClick={() => load(choice)}>{t('admin.starter.retry')}</Button></div>
      </div>
    );
  }
  if (!preview) return <p className="hda-dim m-0">{t('admin.starter.loading')}</p>;

  const title = preview.scope === 'house' ? t('admin.starter.title.house') : t('admin.starter.title.room', { room: roomName });
  const lead = preview.scope === 'house' ? t('admin.starter.lead.house') : t('admin.starter.lead.room', { room: roomName });
  const kept = !preview.can_make;
  // Already made and shared (the house board): shown, never re-chosen from here.
  const shared = deferred && preview.state === 'starter';
  const inUse = preview.state === 'starter' && preview.accepted && preview.choice === choice;

  return (
    <section className="hda-surface grid gap-sm" aria-label={title} data-starter-board={preview.scope}>
      <div className="flex flex-wrap items-center gap-xs">
        <h3 className="hda-h3 m-0">{choice === 'blank' ? t('admin.starter.blank.preview') : title}</h3>
        {inUse ? <Chip tone="ok">{t('admin.starter.in_use')}</Chip> : null}
      </div>
      {kept ? (
        <>
          <p className="m-0">{t('admin.starter.kept')}</p>
          <div><a className="hda-btn hda-btn--sm" href="#/rooms">{t('admin.starter.edit')}</a></div>
        </>
      ) : (
        <>
          <p className="m-0 text-sm text-ink-2">{choice === 'blank' ? t('admin.starter.blank.hint') : lead}</p>
          <div className="grid gap-2xs">
            <h4 className="m-0 text-sm font-semibold">{t('admin.starter.tiles')}</h4>
            {preview.tiles.length ? (
              <ul className="m-0 flex list-none flex-wrap gap-xs p-0" aria-label={t('admin.starter.tiles')}>
                {preview.tiles.map((tile, at) => <li key={`${tile.label}-${at}`}><Chip tone="plain"><bdi>{tile.label}</bdi></Chip></li>)}
              </ul>
            ) : <p className="m-0 text-sm">{t('admin.starter.tiles.none')}</p>}
            {preview.scenes.length ? (
              <p className="m-0 text-sm">{t('admin.starter.scenes', { list: preview.scenes.join(', ') })}</p>
            ) : null}
          </div>
          {preview.notes.length ? (
            <div className="grid gap-2xs">
              <h4 className="m-0 text-sm font-semibold">{t('admin.starter.for_room')}</h4>
              <ul className="m-0 grid gap-2xs pl-lg text-sm">
                {preview.notes.map((note) => <li key={note}>{t(`admin.starter.note.${note}`)}</li>)}
              </ul>
            </div>
          ) : null}
          <HouseFacts house={preview.house} />
          {shared ? <p className="m-0 text-sm">{t('admin.starter.shared')}</p> : deferred ? (
            <Segmented<StarterChoice>
              label={t('admin.starter.pair.label')}
              value={choice}
              onChange={(next) => void pick(next)}
              options={[
                { value: 'starter', label: t('admin.starter.use') },
                { value: 'blank', label: t('admin.starter.blank') },
              ]}
            />
          ) : (
            <div className="hda-row flex-wrap gap-sm">
              <Button
                variant="primary"
                disabled={busy}
                state={busy && choice === 'starter' ? 'loading' : 'idle'}
                onClick={() => void pick('starter')}
              >
                {t('admin.starter.use')}
              </Button>
              <Button
                variant="quiet"
                disabled={busy}
                state={busy && choice === 'blank' ? 'loading' : 'idle'}
                onClick={() => void pick('blank')}
              >
                {t('admin.starter.blank')}
              </Button>
            </div>
          )}
        </>
      )}
      <Status status={status} />
    </section>
  );
}
