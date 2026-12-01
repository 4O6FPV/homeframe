/**
 * The guide's "What do you have?" (backend features/starter_set.py).
 *
 * In place of the whole Features catalog on a first run: what Home Assistant
 * already has (lights, thermostats, people…), then a short checklist of the
 * things a home may or may not have (cameras, Plex, Music Assistant, calendars,
 * photos, TVs, tablets, wall screens, recipes), with what Home Assistant shows
 * ticked already. Saving turns on the starter set that goes with the answers;
 * nothing is ever turned off, and everything else stays under Features.
 *
 * The answers also decide which connection steps the guide asks
 * (`onSaved(steps)`): nobody without Plex is asked for a Plex address.
 */

import { useEffect, useLayoutEffect, useRef, useState, type MutableRefObject } from 'react';

import { api, ApiError } from '../../api';
import type { HaveChecklist } from '../../api';
import { t } from '../../../src/core/i18n.js';
import { Button, Check, Chip, Note, Status } from '../ui/ad';

type Feedback = { tone: 'ok' | 'error' | 'busy'; message: string } | null;

/** Every item the server knows, so a checklist that failed to load still has its lines. */
export const HAVE_IDS = ['cameras', 'plex', 'music', 'calendars', 'photos', 'tvs', 'tablets', 'walls', 'recipes'];

/** `saver`: the guide's Next saves the answers through it (null when it could not). */
export type HaveSaver = MutableRefObject<(() => Promise<string[] | null>) | null>;

export function WhatYouHave({ saver, onSaved }: { saver?: HaveSaver; onSaved?: (steps: string[]) => void }) {
  const [list, setList] = useState<HaveChecklist | null>(null);
  const [chosen, setChosen] = useState<Set<string>>(new Set());
  const [status, setStatus] = useState<Feedback>(null);
  const [busy, setBusy] = useState(false);
  const [loaded, setLoaded] = useState(false);

  useEffect(() => {
    api.getHave()
      .then((body) => {
        setList(body);
        setChosen(new Set(body.items.filter((item) => item.chosen).map((item) => item.id)));
        setLoaded(true);
      })
      .catch(() => {
        setList({
          items: HAVE_IDS.map((id) => ({ id, detected: false, chosen: false, features: [], steps: [] })),
          basics: [], saved: false, steps: [],
        });
        setStatus({ tone: 'error', message: t('admin.have.error') });
      });
  }, []);

  const toggle = (id: string, on: boolean) => {
    setChosen((current) => {
      const next = new Set(current);
      if (on) next.add(id); else next.delete(id);
      return next;
    });
  };

  const save = async (): Promise<string[] | null> => {
    setBusy(true);
    setStatus({ tone: 'busy', message: t('admin.have.saving') });
    try {
      const ordered = (list?.items ?? []).map((item) => item.id).filter((id) => chosen.has(id));
      const result = await api.saveHave(ordered);
      setStatus({ tone: 'ok', message: t('admin.have.saved', { count: result.turned_on.length }) });
      onSaved?.(result.steps);
      return result.steps;
    } catch (error) {
      setStatus({ tone: 'error', message: (error as ApiError).message });
      return null;
    } finally {
      setBusy(false);
    }
  };
  const latest = useRef(save);
  latest.current = save;
  // Next saves only answers that were offered: before the list loads, or when it
  // could not be read, Next goes on and saves nothing (an empty answer would
  // stop the found things being ticked again). Registered as the list is drawn
  // (a layout effect), so a Next pressed the moment it shows saves it.
  useLayoutEffect(() => {
    if (!saver || !loaded) return undefined;
    saver.current = () => latest.current();
    return () => { saver.current = null; };
  }, [saver, loaded]);

  if (!list) return <p className="hda-dim m-0">{t('admin.have.loading')}</p>;

  return (
    <div className="grid gap-md">
      <p className="m-0">{t('admin.have.intro')}</p>
      <div className="grid gap-2xs">
        <h4 className="m-0 text-sm font-semibold">{t('admin.have.found')}</h4>
        {list.basics.length ? (
          <ul className="m-0 flex list-none flex-wrap gap-xs p-0">
            {list.basics.map((basic) => (
              <li key={basic.id}><Chip tone="ok">{t(`admin.have.basics.${basic.id}`, { count: basic.count })}</Chip></li>
            ))}
          </ul>
        ) : <p className="m-0 text-sm">{t('admin.have.found.none')}</p>}
      </div>
      <fieldset className="m-0 grid gap-xs border-0 p-0">
        <legend className="mb-2xs text-sm font-semibold">{t('admin.have.question')}</legend>
        {list.items.map((item) => (
          <div key={item.id} className="grid gap-0">
            <Check
              label={(
                <>
                  <span className="font-semibold">{t(`admin.have.${item.id}.label`)}</span>
                  {item.detected ? <> <Chip tone="ok">{t('admin.have.detected')}</Chip></> : null}
                </>
              )}
              checked={chosen.has(item.id)}
              onChange={(event) => toggle(item.id, event.target.checked)}
            />
            <span className="pl-lg text-sm text-ink-2">{t(`admin.have.${item.id}.hint`)}</span>
          </div>
        ))}
      </fieldset>
      <Note>{list.items.some((item) => item.detected) ? t('admin.have.recommended') : t('admin.have.recommended.none')}</Note>
      {saver ? null : (
        <div>
          <Button variant="primary" disabled={busy} state={busy ? 'loading' : 'idle'} onClick={() => void save()}>
            {t('admin.have.save')}
          </Button>
        </div>
      )}
      <Status status={status} />
    </div>
  );
}
