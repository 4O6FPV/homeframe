/**
 * A picture for each step of a routine (#136, backend chores/model.py
 * `Routine.pictures`): one of the built-in drawings (src/core/routine-icons.js)
 * or a photo already in the house's picture library, picked from its albums
 * (the same list "Show a photo now" uses; nothing is uploaded or copied here).
 * A child who cannot read yet follows the picture on the chart.
 *
 * The photos are asked for only when someone chooses "A photo from your
 * library": a routine's form does not load anybody's pictures by itself.
 */

import { useCallback, useEffect, useState } from 'react';

import { api, type PickAlbum, type PickPage } from '../../api';
import { withBase } from '../../lib/base';
import { t } from '../../../src/core/i18n.js';
import { ROUTINE_ICON_NAMES, routineIcon } from '../../../src/core/routine-icons.js';
import { Button, Field, FieldGroup, Note, Select } from '../ui/ad';

const PAGE = 24;
const PHOTO = 'photo';

/** Where the admin shows a library photo's small picture (pictures/library.py `picture_url`). */
export const photoUrl = (ref: string) => `/api/wallpapers/img/${ref}?size=sd`;

/** What the select stands at for a stored picture: '', an icon's name, or 'photo'. */
export function choiceOf(picture: string): string {
  if (picture.startsWith('icon:')) return picture.slice(5);
  return picture.startsWith('photo:') ? PHOTO : '';
}

function Preview({ picture }: { picture: string }) {
  const glyph = picture.startsWith('icon:') ? (routineIcon(picture.slice(5)) as { d: string } | null) : null;
  return (
    <span className="grid size-11 flex-none place-items-center overflow-hidden rounded-(--radius-chip) border border-rule bg-paper-3" aria-hidden="true">
      {glyph ? (
        <svg viewBox="0 0 24 24" width="30" height="30" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round">
          <path d={glyph.d} />
        </svg>
      ) : null}
      {picture.startsWith('photo:') ? <img className="block size-full object-cover" src={withBase(photoUrl(picture.slice(6)))} alt="" loading="lazy" /> : null}
    </span>
  );
}

/** The library's albums and one album's photos, to choose one from. */
function PhotoPicker({ step, onPick, onCancel }: { step: string; onPick: (ref: string) => void; onCancel: () => void }) {
  const [albums, setAlbums] = useState<PickAlbum[] | null>(null);
  const [album, setAlbum] = useState('');
  const [page, setPage] = useState<PickPage | null>(null);
  const [failure, setFailure] = useState<string | null>(null);

  useEffect(() => {
    api.pickAlbums()
      // The house's own albums only: all of Immich is not the picture library.
      .then(({ albums: all }) => {
        const list = all.filter((option) => option.kind !== 'immich_all');
        setAlbums(list);
        setAlbum(list[0]?.id ?? '');
      })
      .catch((cause: Error) => { setAlbums([]); setFailure(t('admin.showNow.failed', { error: cause.message })); });
  }, []);

  const load = useCallback((id: string, offset: number) => {
    setFailure(null);
    api.pickPhotos(id, offset, PAGE)
      .then((next) => setPage((was) => (offset && was && was.album === id
        ? { ...next, offset: 0, photos: [...was.photos, ...next.photos] } : next)))
      .catch((cause: Error) => setFailure(t('admin.showNow.failed', { error: cause.message })));
  }, []);

  useEffect(() => {
    if (!album) return;
    setPage(null);
    load(album, 0);
  }, [album, load]);

  return (
    <div className="grid gap-sm rounded-(--radius-chip) border border-rule p-sm" role="group" aria-label={t('admin.chores.routine.photoFor', { step })}>
      {albums !== null && !albums.length && !failure ? <p className="hda-dim m-0">{t('admin.showNow.noAlbums')}</p> : null}
      {albums?.length ? (
        <Field label={t('admin.showNow.album')}>
          <Select value={album} onChange={(event) => setAlbum(event.target.value)}>
            {albums.map((option) => <option key={option.id} value={option.id}>{option.name}</option>)}
          </Select>
        </Field>
      ) : null}
      {failure ? <Note tone="alert">{failure}</Note> : null}
      {album && !page && !failure ? <p className="hda-dim m-0">{t('admin.showNow.loading')}</p> : null}
      {page && !page.photos.length ? <p className="hda-dim m-0">{t('admin.showNow.empty')}</p> : null}
      {page?.photos.length ? (
        <ul className="m-0 flex list-none flex-wrap gap-sm p-0" aria-label={t('admin.showNow.photos')}>
          {page.photos.map((photo, index) => (
            <li key={photo.ref}>
              <button
                type="button"
                className="block size-24 cursor-pointer overflow-hidden rounded-(--radius-chip) border border-rule bg-paper-3 p-0"
                aria-label={t('admin.chores.routine.usePhoto', { n: index + 1, step })}
                onClick={() => onPick(photo.ref)}
              >
                <img className="block size-full object-cover" src={withBase(photo.url)} alt="" loading="lazy" />
              </button>
            </li>
          ))}
        </ul>
      ) : null}
      <div className="flex flex-wrap gap-2">
        {page && page.photos.length < page.total ? (
          <Button size="sm" variant="quiet" onClick={() => load(album, page.photos.length)}>
            {t('admin.showNow.more', { left: page.total - page.photos.length })}
          </Button>
        ) : null}
        <Button size="sm" variant="quiet" onClick={onCancel}>{t('admin.chores.routine.photoCancel')}</Button>
      </div>
    </div>
  );
}

/**
 * One row per step: what it shows now, and the choice. `pictures` is by the
 * step's words, so a step moved up or down the list keeps its picture.
 */
export function StepPictures({ steps, pictures, onChange }: {
  steps: string[];
  pictures: Record<string, string>;
  onChange: (next: Record<string, string>) => void;
}) {
  const [pickingFor, setPickingFor] = useState<string | null>(null);
  const set = (step: string, picture: string) => onChange({ ...pictures, [step]: picture });
  const unique = [...new Set(steps)];

  return (
    <FieldGroup legend={t('admin.chores.routine.pictures')} hint={t('admin.chores.routine.picturesHint')}>
      <ul className="m-0 grid list-none gap-sm p-0">
        {unique.map((step) => {
          const picture = pictures[step] ?? '';
          return (
            <li key={step} className="grid gap-sm">
              <div className="flex flex-wrap items-center gap-sm">
                <Preview picture={picture} />
                <span className="min-w-24 flex-1 [overflow-wrap:anywhere]" dir="auto">{step}</span>
                <Select
                  aria-label={t('admin.chores.routine.pictureFor', { step })}
                  value={choiceOf(picture)}
                  onChange={(event) => {
                    const value = event.target.value;
                    if (value === PHOTO) return setPickingFor(step);
                    setPickingFor(null);
                    set(step, value ? `icon:${value}` : '');
                  }}
                >
                  <option value="">{t('admin.chores.routine.noPicture')}</option>
                  {ROUTINE_ICON_NAMES.map((name) => (
                    <option key={name} value={name}>{t(`admin.chores.routine.icon.${name}`)}</option>
                  ))}
                  <option value={PHOTO}>{t('admin.chores.routine.photo')}</option>
                </Select>
              </div>
              {pickingFor === step ? (
                <PhotoPicker
                  step={step}
                  onPick={(ref) => { set(step, `photo:${ref}`); setPickingFor(null); }}
                  onCancel={() => setPickingFor(null)}
                />
              ) : null}
            </li>
          );
        })}
      </ul>
    </FieldGroup>
  );
}
