/**
 * Pictures: the house's one photo library, in albums. Every screen draws from
 * it — the walls' backgrounds and rest, the tablets' photo frame, the TVs'
 * wallpapers and screensavers — through the screensaver it uses, which picks
 * the albums (Screensavers). This is where albums are made and filled.
 *
 * Three kinds: the built-in set (read-only), albums uploaded here, and Immich
 * albums linked by id, which follow Immich — a photo added there shows up on
 * every screen without coming back here. Immich's favorites and one person's
 * photos follow Immich the same way. The server makes the HD and 4K
 * copies itself, so originals go up as they are, five to a request.
 */

import { useCallback, useEffect, useRef, useState } from 'react';

import { ApiError } from '../api';
import { tvHub, type ImmichAlbum, type ImmichPerson, type TvAlbum } from '../tvhub';
import { confirmDialog } from './ui/confirm';
import { Button, Empty, Field, Input, Select, Status } from './ui/ad';
import { Section } from './Shell';
import { useAction } from './action';
import { isolate } from '../../src/core/format.js';
import { withBase } from '../lib/base';
import { t } from '../../src/core/i18n.js';
import { LinkedAlbum } from './standalone/LinkedAlbum';

/** Thumbnails drawn per album until "Show all"; past this the grid is a scroll nobody makes. */
const SHOWN = 60;
const PER_REQUEST = 5;

const KIND: Record<TvAlbum['kind'], string> = {
  immich: 'Immich album',
  get immich_favorites() { return t('admin.pictures.kind.immichFavorites'); },
  get immich_person() { return t('admin.pictures.kind.immichPerson'); },
  bundled: 'Built in',
  upload: 'Uploaded',
  get icloud() { return t('admin.solo.photos.kind.icloud'); },
  get links() { return t('admin.solo.photos.kind.links'); },
  get nextcloud() { return t('admin.solo.photos.kind.nextcloud'); },
};

function Dropzone({ album, onDone }: { album: TvAlbum; onDone: () => void }) {
  const [over, setOver] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const { status, run, busy, setStatus } = useAction();

  const send = (files: FileList | null) => {
    const all = Array.from(files ?? []);
    const list = all.filter((file) => file.type.startsWith('image/'));
    // Said, not dropped: a video in the selection is a photo somebody expected.
    const skipped = all.filter((file) => !file.type.startsWith('image/')).map((file) => file.name);
    if (!list.length) {
      setStatus({ tone: 'error', message: `Not photos: ${skipped.join(', ')}` });
      return;
    }
    run(`Uploading ${list.length} photo${list.length > 1 ? 's' : ''}…`, async () => {
      let saved = 0;
      try {
        for (let start = 0; start < list.length; start += PER_REQUEST) {
          const result = await tvHub.uploadImages(album.id, list.slice(start, start + PER_REQUEST));
          saved += result.saved.length;
          skipped.push(...(result.skipped ?? []).map((entry) => entry.name));
        }
      } finally {
        // What did go up shows, even when a later batch failed.
        if (saved) onDone();
      }
      const done = `Uploaded ${saved === 1 ? '1 photo' : `${saved} photos`}.`;
      return skipped.length ? `${done} Skipped (not photos this server can read): ${skipped.join(', ')}` : done;
    });
  };

  return (
    <>
      <div
        className={`cursor-pointer rounded-(--radius-chip) border-2 border-dashed p-lg text-center text-sm focus-visible:[box-shadow:var(--ring-offset)] focus-visible:outline-none aria-disabled:cursor-progress ${
          over ? 'border-accent text-ink' : 'border-rule text-ink-2'}`}
        role="button"
        tabIndex={0}
        aria-label={`Add photos to ${isolate(album.name)}`}
        aria-disabled={busy || undefined}
        onDragOver={(event) => { event.preventDefault(); setOver(true); }}
        onDragLeave={() => setOver(false)}
        onDrop={(event) => {
          event.preventDefault();
          setOver(false);
          if (!busy) send(event.dataTransfer.files);
        }}
        onClick={() => !busy && input.current?.click()}
        onKeyDown={(event) => {
          if ((event.key === 'Enter' || event.key === ' ') && !busy) {
            event.preventDefault();
            input.current?.click();
          }
        }}
      >
        {busy ? status?.message : 'Drop photos here, or click to choose. Landscape photos look best; they are resized for every screen automatically.'}
        <input
          ref={input}
          type="file"
          accept="image/*"
          multiple
          hidden
          onChange={(event) => {
            send(event.target.files);
            event.target.value = '';
          }}
        />
      </div>
      {!busy && <Status status={status} />}
    </>
  );
}

/**
 * Whose drawings an album holds (#240, backend pictures/drawings.py). With a
 * name, every screen that shows the album captions each picture with the name
 * and the month, shows it whole, and spreads them among the photos.
 */
function DrawingsBy({ album, onChange }: { album: TvAlbum; onChange: () => void }) {
  const kept = album.drawings_by ?? '';
  const [by, setBy] = useState(kept);
  const { status, run, busy } = useAction();
  const save = () =>
    run(t('admin.pictures.drawings.saving'), async () => {
      const said = await tvHub.setAlbumDrawings(album.id, by.trim());
      // The name as the server keeps it (tidied: one line, single spaces).
      setBy(said.drawings_by);
      onChange();
      return said.drawings_by
        ? t('admin.pictures.drawings.saved', { name: isolate(said.drawings_by) })
        : t('admin.pictures.drawings.cleared');
    });
  return (
    <>
      <Field label={t('admin.pictures.drawings.label')} hint={t('admin.pictures.drawings.hint')} as="div">
        <div className="hda-row hda-wrap items-center">
          <Input
            aria-label={t('admin.pictures.drawings.nameOf', { album: album.name })}
            value={by}
            maxLength={40}
            placeholder={t('admin.pictures.drawings.placeholder')}
            onChange={(event) => setBy(event.target.value)}
          />
          <Button size="sm" disabled={busy || by.trim() === kept} onClick={save}>
            {t('admin.pictures.drawings.save')}
          </Button>
        </div>
      </Field>
      <Status status={status} />
    </>
  );
}

function Album({ album, onChange, onDeleted }: {
  album: TvAlbum;
  onChange: () => void;
  /** Said by the page: the album and its own status line are about to go. */
  onDeleted: (message: string) => void;
}) {
  const { status, run, busy } = useAction();
  const [showAll, setShowAll] = useState(false);
  const shown = showAll ? album.images : album.images.slice(0, SHOWN);

  const remove = async () => {
    if (!(await confirmDialog({
      title: `Delete the album “${isolate(album.name)}”${album.kind === 'upload' ? ' and its photos' : ''}?`,
      body: album.kind === 'immich' ? 'Only the link goes; the album stays in Immich.'
        : album.kind.startsWith('immich') ? t('admin.pictures.unlinkPhotos') : undefined,
      action: 'Delete album',
    }))) return;
    run('Deleting…', async () => {
      await tvHub.deleteAlbum(album.id);
      onDeleted(`Album “${isolate(album.name)}” deleted.`);
      onChange();
      return 'Deleted.';
    });
  };
  const removePhoto = async (ref: string) => {
    // The hub deleted on one tap; a mis-tap on a grid of thumbnails would just
    // lose a family photo, so it asks — the same call the panels' album makes.
    if (!(await confirmDialog({ title: 'Delete this photo?', action: 'Delete photo' }))) return;
    run('Deleting…', async () => {
      await tvHub.deleteImage(ref.slice(2));
      onChange();
      return 'Photo deleted.';
    });
  };

  return (
    <Section
      title={album.name}
      hint={[
        KIND[album.kind],
        `${album.count} photo${album.count === 1 ? '' : 's'}`,
        album.drawings_by ? t('admin.pictures.drawings.kind', { name: isolate(album.drawings_by) }) : '',
      ].filter(Boolean).join(' · ')}
      actions={album.kind !== 'bundled' ? <Button size="sm" variant="danger" disabled={busy} onClick={remove}>Delete</Button> : null}
    >
      {album.kind === 'upload' && <Dropzone album={album} onDone={onChange} />}
      {album.images.length > 0 && (
        <ul className="m-0 grid list-none grid-cols-[repeat(auto-fill,minmax(8.75rem,1fr))] gap-xs p-0">
          {shown.map((ref) => (
            <li className="relative aspect-video overflow-hidden rounded-(--radius-chip) border border-rule bg-paper-3" key={ref}>
              <img className="block size-full object-cover" src={withBase(tvHub.imageUrl(ref))} alt="" loading="lazy" />
              {ref.startsWith('u/') && (
                <button
                  type="button"
                  className="absolute top-2xs inset-e-2xs size-7 cursor-pointer rounded-full border-0 bg-[color-mix(in_srgb,var(--color-ink)_60%,transparent)] text-paper-2 focus-visible:[box-shadow:var(--ring)] focus-visible:outline-none pointer-coarse:size-10"
                  aria-label="Delete photo" onClick={() => removePhoto(ref)}>×</button>
              )}
            </li>
          ))}
        </ul>
      )}
      {album.images.length > SHOWN && (
        <Button size="sm" variant="quiet" className="justify-self-start" onClick={() => setShowAll(!showAll)}>
          {showAll ? 'Show fewer' : `Show all ${album.images.length}`}
        </Button>
      )}
      {album.kind === 'immich' && (
        <p className="hda-dim hda-small">New photos added to this album in Immich show up on the screens automatically.</p>
      )}
      {album.kind === 'immich_favorites' && (
        <p className="hda-dim hda-small">{t('admin.pictures.favorites.note')}</p>
      )}
      {album.kind === 'immich_person' && (
        <p className="hda-dim hda-small">{t('admin.pictures.person.note')}</p>
      )}
      {album.kind !== 'bundled' && <DrawingsBy album={album} onChange={onChange} />}
      <Status status={status} />
    </Section>
  );
}

export function Pictures() {
  const [albums, setAlbums] = useState<TvAlbum[] | null>(null);
  const [immich, setImmich] = useState<{ configured: boolean }>({ configured: false });
  const [immichAlbums, setImmichAlbums] = useState<ImmichAlbum[]>([]);
  const [people, setPeople] = useState<ImmichPerson[]>([]);
  /** Why Immich could not be read: said, not shown as "not connected". */
  const [immichError, setImmichError] = useState<string | null>(null);
  const [name, setName] = useState('');
  const { status, run, setStatus, busy } = useAction();

  const load = useCallback(() => {
    tvHub.listAlbums()
      .then(setAlbums)
      .catch((cause) => {
        setAlbums([]);
        setStatus({ tone: 'error', message: cause instanceof ApiError ? cause.message : String(cause) });
      });
  }, [setStatus]);

  useEffect(() => {
    load();
    const said = (cause: unknown) => (cause instanceof ApiError ? cause.message : String(cause));
    tvHub.immichStatus()
      .then((state) => {
        setImmich(state);
        if (!state.configured) return;
        tvHub.immichAlbums()
          .then((list) => setImmichAlbums(Array.isArray(list) ? list : []))
          .catch((cause) => setImmichError(`Could not list the Immich albums: ${said(cause)}`));
        // No people is not an error: Immich may not have named anybody yet.
        tvHub.immichPeople()
          .then((list) => setPeople(Array.isArray(list) ? list : []))
          .catch(() => setPeople([]));
      })
      .catch((cause) => setImmichError(`Could not check Immich: ${said(cause)}`));
  }, [load]);

  const linked = new Set((albums ?? []).filter((album) => album.kind === 'immich').map((album) => album.immich_album_id));
  const followed = new Set((albums ?? []).filter((album) => album.kind === 'immich_person').map((album) => album.immich_album_id));
  const favorites = (albums ?? []).some((album) => album.kind === 'immich_favorites');

  const create = () =>
    run('Creating…', async () => {
      await tvHub.createAlbum({ name: name.trim() });
      setName('');
      load();
      return `Album “${isolate(name.trim())}” created.`;
    });
  const link = (id: string) => {
    const album = immichAlbums.find((entry) => entry.id === id);
    if (!album) return;
    run('Linking…', async () => {
      await tvHub.createAlbum({ name: album.name, kind: 'immich', immich_album_id: album.id });
      load();
      return `Linked “${isolate(album.name)}”.`;
    });
  };

  const followFavorites = () =>
    run(t('admin.pictures.follow.busy'), async () => {
      const name = t('admin.pictures.follow.favorites.name');
      await tvHub.createAlbum({ name, kind: 'immich_favorites' });
      load();
      return t('admin.pictures.follow.favorites.done', { name });
    });
  const followPerson = (id: string) => {
    const person = people.find((entry) => entry.id === id);
    if (!person) return;
    run(t('admin.pictures.follow.busy'), async () => {
      await tvHub.createAlbum({ name: person.name, kind: 'immich_person', immich_album_id: person.id });
      load();
      return t('admin.pictures.follow.person.done', { name: isolate(person.name) });
    });
  };

  return (
    <>
      <Section
        id="picture-albums-new"
        title="New album"
        hint="Then choose which albums a screensaver shows, in Screensavers."
      >
        <div className="hda-row">
          <Input
            className="hda-grow w-auto flex-[1_1_14rem]"
            aria-label="Album name"
            placeholder="Album name, such as Trips, Seasons or Office art"
            value={name}
            onChange={(event) => setName(event.target.value)}
          />
          <Button variant="primary" findable disabled={!name.trim() || busy} onClick={create}>Create</Button>
        </div>
        {immichError ? (
          <p className="hda-small m-0 text-alert" role="alert">{immichError}</p>
        ) : immich.configured ? (
          <>
            <Field label="Or link an Immich album">
              <Select aria-label="Link an Immich album" value="" onChange={(event) => link(event.target.value)}>
                <option value="">Link an Immich album…</option>
                {immichAlbums.filter((album) => !linked.has(album.id)).map((album) => (
                  <option key={album.id} value={album.id}>{album.name} ({album.count})</option>
                ))}
              </Select>
            </Field>
            <div className="hda-row flex-wrap items-end gap-sm">
              <Field label={t('admin.pictures.follow.favorites.label')} as="div">
                <Button disabled={favorites || busy} onClick={followFavorites}>
                  {favorites ? t('admin.pictures.follow.favorites.followed') : t('admin.pictures.follow.favorites.button')}
                </Button>
              </Field>
              {people.length > 0 ? (
                <Field label={t('admin.pictures.follow.person.label')}>
                  <Select aria-label={t('admin.pictures.follow.person.choose')} value="" disabled={busy} onChange={(event) => followPerson(event.target.value)}>
                    <option value="">{t('admin.pictures.follow.person.placeholder')}</option>
                    {people.filter((person) => !followed.has(person.id)).map((person) => (
                      <option key={person.id} value={person.id}>{person.name}</option>
                    ))}
                  </Select>
                </Field>
              ) : null}
            </div>
          </>
        ) : (
          <p className="hda-dim hda-small">Immich isn't connected yet.</p>
        )}
        <Status status={status} />
      </Section>
      <LinkedAlbum onDone={load} />
      {albums === null ? (
        <Empty>Loading albums…</Empty>
      ) : (
        albums.map((album) => (
          <Album key={album.id} album={album} onChange={load} onDeleted={(message) => setStatus({ tone: 'ok', message })} />
        ))
      )}
    </>
  );
}
