/**
 * A room's photos (#122, backend pictures/rules.py `RoomPhotos`): the albums
 * and photo rules every screen in the room shows unless the screen has its
 * own (a Frame with its own albums, or a screen told otherwise on its page).
 * So the kitchen can show the family, the bedroom the two of you, and the
 * living room the trips, without setting each screen.
 *
 * Three choices: nothing of its own (each screen shows its own, as before),
 * the same as another room, or its own albums and rules. Saved as a whole.
 */

import { useEffect, useState } from 'react';

import { api, type RoomInfo, type RoomPhotos } from '../api';
// Straight from its module: a test that stands in for `../api` whole still has the defaults.
import { NO_RULES } from '../api/frames';
import { tvHub, type TvAlbum } from '../tvhub';
import { isolate } from '../../src/core/format.js';
import { t } from '../../src/core/i18n.js';
import { useAction } from './action';
import { LeaveOutPeople } from './screen/LeaveOutPeople';
import { PhotoRulesFields } from './screen/PhotoRulesFields';
import { Button, Check, Field, FieldGroup, Select, Status } from './ui/ad';

const BLANK: RoomPhotos = { same_as: null, albums: [], order: 'shuffle', videos: false, leave_out: [], rules: NO_RULES };

type Mode = 'none' | 'same' | 'own';

function modeOf(photos: RoomPhotos | null | undefined): Mode {
  if (!photos) return 'none';
  return photos.same_as ? 'same' : 'own';
}

/** One line for the room's row: what its screens show. */
export function roomPhotosWords(room: RoomInfo, rooms: RoomInfo[]): string {
  const photos = room.photos;
  if (!photos) return t('admin.roomPhotos.summary.none');
  if (photos.same_as) {
    const other = rooms.find((candidate) => candidate.id === photos.same_as)?.name ?? photos.same_as;
    return t('admin.roomPhotos.summary.same', { name: other });
  }
  return t('admin.roomPhotos.summary.own', { count: photos.albums.length });
}

export function RoomPhotosEditor({ room, onSaved }: {
  room: RoomInfo;
  onSaved: (next: RoomInfo) => void;
}) {
  const [open, setOpen] = useState(false);
  const [rooms, setRooms] = useState<RoomInfo[]>([]);
  const [albums, setAlbums] = useState<TvAlbum[] | null>(null);
  const [mode, setMode] = useState<Mode>(modeOf(room.photos));
  const [draft, setDraft] = useState<RoomPhotos>({ ...BLANK, ...(room.photos ?? {}) });
  const [failure, setFailure] = useState<string | null>(null);
  const save = useAction();
  const name = isolate(room.name);
  const set = (patch: Partial<RoomPhotos>) => setDraft((was) => ({ ...was, ...patch }));

  useEffect(() => {
    if (!open) return;
    api.listRooms().then(({ rooms: list }) => setRooms(list)).catch(() => undefined);
    tvHub.listAlbums()
      .then((list) => setAlbums(Array.isArray(list) ? list : []))
      .catch((cause: Error) => { setAlbums([]); setFailure(t('admin.frame.albums.failed', { error: cause.message })); });
  }, [open]);

  const others = rooms.filter((other) => other.id !== room.id);
  const sent: RoomPhotos | null = mode === 'none' ? null
    : mode === 'same' ? { ...BLANK, same_as: draft.same_as }
      : { ...draft, same_as: null };
  const ready = mode === 'none' || (mode === 'same' ? Boolean(draft.same_as) : draft.albums.length > 0);
  const changed = JSON.stringify(sent) !== JSON.stringify(room.photos ?? null);
  const toggleAlbum = (id: string) =>
    set({ albums: draft.albums.includes(id) ? draft.albums.filter((album) => album !== id) : [...draft.albums, id] });

  if (!open) {
    return (
      <div className="hda-row hda-wrap items-center gap-sm">
        <span>{t('admin.roomPhotos.title')}: <span className="hda-dim">{roomPhotosWords(room, rooms.length ? rooms : [room])}</span></span>
        <Button size="sm" onClick={() => setOpen(true)}>{t('admin.roomPhotos.open')}</Button>
      </div>
    );
  }
  return (
    <FieldGroup legend={t('admin.roomPhotos.legend', { name })} hint={t('admin.roomPhotos.hint')}>
      <Field label={t('admin.roomPhotos.mode.label')}>
        <Select value={mode} onChange={(event) => setMode(event.target.value as Mode)}>
          <option value="none">{t('admin.roomPhotos.mode.none')}</option>
          <option value="own">{t('admin.roomPhotos.mode.own')}</option>
          {others.length || mode === 'same' ? <option value="same">{t('admin.roomPhotos.mode.same')}</option> : null}
        </Select>
      </Field>
      {mode === 'same' ? (
        <Field label={t('admin.roomPhotos.same.label')} hint={t('admin.roomPhotos.same.hint')}>
          <Select value={draft.same_as ?? ''} onChange={(event) => set({ same_as: event.target.value || null })}>
            <option value="">{t('admin.roomPhotos.same.choose')}</option>
            {others.map((other) => <option key={other.id} value={other.id}>{other.name}</option>)}
          </Select>
        </Field>
      ) : null}
      {mode === 'own' ? (
        <>
          <Field label={t('admin.frame.albums.label')} hint={t('admin.roomPhotos.albums.hint')} error={failure ?? undefined} as="div">
            <div className="hda-row hda-wrap">
              {albums === null ? <span className="hda-dim">{t('admin.frame.albums.loading')}</span> : albums.map((album) => (
                <Check
                  key={album.id}
                  label={`${album.name} (${album.count})`}
                  checked={draft.albums.includes(album.id)}
                  onChange={() => toggleAlbum(album.id)}
                />
              ))}
            </div>
          </Field>
          <Field label={t('admin.screensaver.order.label')}>
            <Select value={draft.order} onChange={(event) => set({ order: event.target.value as RoomPhotos['order'] })}>
              <option value="shuffle">{t('admin.screensaver.order.shuffle')}</option>
              <option value="newest">{t('admin.screensaver.order.newest')}</option>
              <option value="oldest">{t('admin.screensaver.order.oldest')}</option>
            </Select>
          </Field>
          <Check label={t('admin.screensaver.videos.include')} checked={draft.videos} onChange={(event) => set({ videos: event.target.checked })} />
          <PhotoRulesFields value={draft.rules} onChange={(rules) => set({ rules })} tvs />
          <LeaveOutPeople
            label={t('admin.frame.leaveOut.label')}
            hint={t('admin.roomPhotos.leaveOut.hint')}
            value={draft.leave_out}
            onChange={(ids) => set({ leave_out: ids })}
          />
        </>
      ) : null}
      <div className="hda-row">
        <Button
          variant="primary"
          disabled={!changed || !ready || save.busy}
          state={save.busy ? 'loading' : 'idle'}
          onClick={() => save.run(t('admin.roomPhotos.save.busy'), async () => {
            onSaved(await api.saveRoom(room.id, { name: room.name, occupancy_sources: room.occupancy_sources, photos: sent }, room.revision));
            return sent ? t('admin.roomPhotos.save.done', { name }) : t('admin.roomPhotos.save.cleared', { name });
          })}
        >
          {t('admin.roomPhotos.save.button')}
        </Button>
        <Button variant="quiet" disabled={save.busy} onClick={() => setOpen(false)}>{t('admin.roomPhotos.close')}</Button>
        <Status status={save.status} className="hda-grow" />
      </div>
    </FieldGroup>
  );
}
