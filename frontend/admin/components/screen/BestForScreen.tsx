/**
 * "Best for this screen": the photos that fit a Frame's glass best, on its
 * section of the screen's page (backend core/frames.py suggestions, #83).
 *
 * Ranked by the server: fitting first (the shape closest to the screen's,
 * after its rotation), then the sharper, then favorites, then the newest.
 * The count says how many of the photos fit at all ("312 of 1,840 photos fit
 * this screen"), so "Only photos that fit" is chosen knowing what is left.
 *
 * From the albums this screen shows, or (when the admin asks) the whole
 * Immich library, the photos it shows already left out of the strip. Each
 * one is added to an album in one tap: an Immich album (added in Immich
 * through its API, nothing else there touched) or a Homeframe upload album
 * (a copy kept here). The album is chosen once, above the strip.
 *
 * Every word is in the admin catalog under `admin.frame.best.*`.
 */

import { useCallback, useEffect, useState } from 'react';

import { api, type FitSuggestion, type FitSuggestions, type FitTarget } from '../../api';
import { withBase } from '../../lib/base';
import { isolate } from '../../../src/core/format.js';
import { t } from '../../../src/core/i18n.js';
import { useAction } from '../action';
import { Button, Check, Field, Note, Select, Status } from '../ui/ad';

/** What a photo can go in: an Immich album takes Immich photos only. */
export function targetsFor(photo: FitSuggestion, targets: FitTarget[]): FitTarget[] {
  return targets.filter((target) => target.kind === 'upload' || photo.ref.startsWith('i/'));
}

function verdict(photo: FitSuggestion): string {
  if (!photo.known) return t('admin.frame.best.unknown');
  if (!photo.fits) return t('admin.frame.best.noFit');
  return photo.paired ? t('admin.frame.best.paired') : t('admin.frame.best.fits');
}

export function BestForScreen({ panelId }: { panelId: string }) {
  const [library, setLibrary] = useState(false);
  const [found, setFound] = useState<FitSuggestions | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  const [album, setAlbum] = useState('');
  const [added, setAdded] = useState<Record<string, string>>({});
  const adding = useAction();

  const look = useCallback((whole: boolean) => {
    setFound(null);
    setFailure(null);
    api.frameSuggestions(panelId, whole ? 'library' : 'albums')
      .then((answer) => {
        setFound(answer);
        setAlbum((was) => (answer.targets.some((target) => target.id === was) ? was : answer.targets[0]?.id ?? ''));
      })
      .catch((cause: Error) => setFailure(t('admin.frame.best.failed', { error: cause.message })));
  }, [panelId]);

  useEffect(() => { look(library); }, [look, library]);

  const target = found?.targets.find((candidate) => candidate.id === album) ?? null;
  const add = (photo: FitSuggestion) => adding.run(t('admin.frame.best.adding'), async () => {
    if (!target) return '';
    const done = await api.addSuggestion(panelId, photo.ref, target.id);
    setAdded((was) => ({ ...was, [photo.ref]: target.id }));
    return t('admin.frame.best.added', { album: isolate(done.name) });
  });

  // Pixel sizes as a screen's are written: 1080 × 1920, not 1,080.
  const size = found ? { w: String(found.screen.w), h: String(found.screen.h) } : null;
  return (
    <section aria-labelledby="best-heading" className="grid gap-sm">
      <h3 className="hda-h3 m-0" id="best-heading">{t('admin.frame.best.title')}</h3>
      {found ? (
        <p className="m-0" data-testid="best-count">
          {t('admin.frame.best.count', { fitting: found.fitting, total: found.total })}
        </p>
      ) : null}
      {size ? (
        <p className="hda-dim hda-small m-0">
          {found?.screen.source === 'assumed'
            ? t('admin.frame.best.sizeAssumed', size)
            : t('admin.frame.best.sizeKnown', size)}
        </p>
      ) : null}
      <div className="hda-row hda-wrap items-end gap-sm">
        {found?.immich || library ? (
          <Check
            label={t('admin.frame.best.library')}
            checked={library}
            onChange={(event) => setLibrary(event.target.checked)}
          />
        ) : null}
        {found && found.targets.length ? (
          <Field label={t('admin.frame.best.addTo')}>
            <Select value={album} onChange={(event) => setAlbum(event.target.value)}>
              {found.targets.map((option) => (
                <option key={option.id} value={option.id}>
                  {option.kind === 'immich'
                    ? t('admin.frame.best.immichAlbum', { name: option.name })
                    : t('admin.frame.best.ownAlbum', { name: option.name })}
                </option>
              ))}
            </Select>
          </Field>
        ) : null}
      </div>
      {failure ? <Note tone="alert">{failure}</Note> : null}
      {!found && !failure ? <p className="hda-dim m-0">{t('admin.frame.best.loading')}</p> : null}
      {found && !found.photos.length ? <p className="hda-dim m-0">{t('admin.frame.best.empty')}</p> : null}
      {found && found.photos.length && !found.fitting ? <Note>{t('admin.frame.best.noneFit')}</Note> : null}
      {found && found.photos.length ? (
        <ul
          className="m-0 flex list-none gap-sm overflow-x-auto p-0 pb-xs"
          aria-label={t('admin.frame.best.title')}
          data-testid="best-strip"
        >
          {found.photos.map((photo, index) => {
            const can = target !== null && targetsFor(photo, found.targets).some((option) => option.id === target.id);
            const done = added[photo.ref] === target?.id || (photo.in_rotation && target?.shown);
            return (
              <li key={photo.ref} className="grid w-36 shrink-0 content-start gap-2xs" data-fits={photo.fits ? '1' : '0'}>
                <div className="relative h-48 overflow-hidden rounded-(--radius-chip) border border-rule bg-paper-3">
                  <img
                    className="block size-full object-contain"
                    src={withBase(photo.url)}
                    alt={t('admin.frame.best.photo', { n: index + 1, w: String(photo.w ?? '?'), h: String(photo.h ?? '?') })}
                    loading="lazy"
                  />
                </div>
                <span className="hda-small">
                  {verdict(photo)}
                  {photo.fav ? ` · ${t('admin.frame.best.favorite')}` : ''}
                </span>
                {photo.w && photo.h ? <span className="hda-dim hda-small">{`${photo.w} × ${photo.h}`}</span> : null}
                {done ? (
                  <span className="hda-dim hda-small">{t('admin.frame.best.inAlbum')}</span>
                ) : can ? (
                  <Button size="sm" disabled={adding.busy} onClick={() => add(photo)}>
                    {t('admin.frame.best.add')}
                  </Button>
                ) : null}
              </li>
            );
          })}
        </ul>
      ) : null}
      {found && !found.targets.length ? <p className="hda-dim hda-small m-0">{t('admin.frame.best.noTarget')}</p> : null}
      <Status status={adding.status} />
    </section>
  );
}
