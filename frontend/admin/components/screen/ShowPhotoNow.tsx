/**
 * "Show a photo now" on a screen's page (#122, backend api/photos.py
 * `/api/photos/show`): pick a photo from the house's albums (or, for an
 * admin, all of Immich) and it is on this screen in a moment, on the same
 * card a photo sent from a phone gets. Nothing is copied or changed, and the
 * screen goes back to what it was showing when the time is up.
 *
 * Closed until asked for: a page of somebody's photos is not something a
 * screen's settings should load on every visit.
 */

import { useCallback, useEffect, useState } from 'react';

import { api, type PanelInfo, type PickAlbum, type PickPage } from '../../api';
import { withBase } from '../../lib/base';
import { isolate } from '../../../src/core/format.js';
import { t } from '../../../src/core/i18n.js';
import { useAction } from '../action';
import { Button, Field, Input, Note, Select, Status } from '../ui/ad';

const SECONDS = [60, 300, 600];
const PAGE = 36;

export function ShowPhotoNow({ panel }: { panel: PanelInfo }) {
  const [open, setOpen] = useState(false);
  const [albums, setAlbums] = useState<PickAlbum[] | null>(null);
  const [album, setAlbum] = useState('');
  const [page, setPage] = useState<PickPage | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  const [caption, setCaption] = useState('');
  const [seconds, setSeconds] = useState(SECONDS[0]);
  const showing = useAction();
  const name = isolate(panel.name);

  useEffect(() => {
    if (!open || albums !== null) return;
    api.pickAlbums()
      .then(({ albums: list }) => { setAlbums(list); setAlbum((was) => was || list[0]?.id || ''); })
      .catch((cause: Error) => { setAlbums([]); setFailure(t('admin.showNow.failed', { error: cause.message })); });
  }, [open, albums]);

  const load = useCallback((id: string, offset: number) => {
    setFailure(null);
    api.pickPhotos(id, offset, PAGE)
      .then((next) => setPage((was) => (offset && was && was.album === id
        ? { ...next, offset: 0, photos: [...was.photos, ...next.photos] } : next)))
      .catch((cause: Error) => setFailure(t('admin.showNow.failed', { error: cause.message })));
  }, []);

  useEffect(() => {
    if (!open || !album) return;
    setPage(null);
    load(album, 0);
  }, [open, album, load]);

  const show = (ref: string) => showing.run(t('admin.showNow.busy'), async () => {
    const done = await api.showPhotoNow({ ref, album, target: `screen:${panel.id}`, caption: caption.trim(), seconds });
    if (done.held.length) return t('admin.showNow.held', { name });
    return done.shown ? t('admin.showNow.done', { name }) : t('admin.showNow.notConnected', { name });
  });

  return (
    <section aria-labelledby="show-now-heading" className="grid gap-sm">
      <h2 className="hda-h2" id="show-now-heading">{t('admin.showNow.title')}</h2>
      <p className="m-0 max-w-(--measure)">{t('admin.showNow.what')}</p>
      {open ? null : (
        <div className="hda-row">
          <Button onClick={() => setOpen(true)}>{t('admin.showNow.open')}</Button>
        </div>
      )}
      {open && albums !== null && !albums.length && !failure ? <p className="hda-dim m-0">{t('admin.showNow.noAlbums')}</p> : null}
      {open && albums?.length ? (
        <div className="hda-row hda-wrap items-end gap-sm">
          <Field label={t('admin.showNow.album')}>
            <Select value={album} onChange={(event) => setAlbum(event.target.value)}>
              {albums.map((option) => (
                <option key={option.id} value={option.id}>
                  {option.kind === 'immich_all' ? t('admin.showNow.allOfImmich') : option.name}
                </option>
              ))}
            </Select>
          </Field>
          <Field label={t('admin.showNow.for')}>
            <Select value={String(seconds)} onChange={(event) => setSeconds(Number(event.target.value))}>
              {SECONDS.map((value) => <option key={value} value={value}>{t('admin.showNow.minutes', { count: value / 60 })}</option>)}
            </Select>
          </Field>
          <Field label={t('admin.showNow.caption')}>
            <Input value={caption} maxLength={140} onChange={(event) => setCaption(event.target.value)} />
          </Field>
        </div>
      ) : null}
      {failure ? <Note tone="alert">{failure}</Note> : null}
      {open && album && !page && !failure ? <p className="hda-dim m-0">{t('admin.showNow.loading')}</p> : null}
      {page && !page.photos.length ? <p className="hda-dim m-0">{t('admin.showNow.empty')}</p> : null}
      {page?.photos.length ? (
        <ul className="m-0 flex list-none flex-wrap gap-sm p-0" aria-label={t('admin.showNow.photos')} data-testid="show-now-photos">
          {page.photos.map((photo, index) => (
            <li key={photo.ref} className="grid w-36 content-start gap-2xs">
              <div className="relative h-28 overflow-hidden rounded-(--radius-chip) border border-rule bg-paper-3">
                <img
                  className="block size-full object-cover"
                  src={withBase(photo.url)}
                  alt={photo.taken
                    ? t('admin.showNow.photoTaken', { n: index + 1, date: photo.taken })
                    : t('admin.showNow.photo', { n: index + 1 })}
                  loading="lazy"
                />
              </div>
              <Button size="sm" disabled={showing.busy} onClick={() => show(photo.ref)}>
                {t('admin.showNow.show')}
              </Button>
            </li>
          ))}
        </ul>
      ) : null}
      {page && page.photos.length < page.total ? (
        <div className="hda-row">
          <Button size="sm" variant="quiet" onClick={() => load(album, page.photos.length)}>
            {t('admin.showNow.more', { left: page.total - page.photos.length })}
          </Button>
        </div>
      ) : null}
      <Status status={showing.status} />
    </section>
  );
}
