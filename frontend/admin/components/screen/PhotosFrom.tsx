/**
 * Whose photos a screen shows (#122, backend core/frames.py `photo_plan`).
 *
 * Left alone, a screen shows its own Frame albums, else its room's photos
 * (Setup → Rooms), else its screensaver's. Here it can be told "its own"
 * (never the room's) or "the same as" a room or another screen: one choice,
 * saved as it is made, and the other screen's or room's photos and rules are
 * followed from then on, whatever they become.
 */

import { useEffect, useState } from 'react';

import { api, type PanelInfo, type RoomInfo } from '../../api';
import { t } from '../../../src/core/i18n.js';
import { Select } from '../ui/ad';

/** What the choice says once saved. */
export function photosFromWords(value: string | null | undefined, rooms: RoomInfo[], screens: PanelInfo[]): string {
  if (!value) return t('admin.photosFrom.auto');
  if (value === 'own') return t('admin.photosFrom.own');
  const [kind, id] = value.split(':');
  const name = kind === 'room'
    ? rooms.find((room) => room.id === id)?.name
    : screens.find((screen) => screen.id === id)?.name;
  return t('admin.photosFrom.sameAs', { name: name ?? id });
}

export function PhotosFromRow({ panel, rooms, onSave }: {
  panel: PanelInfo;
  rooms: RoomInfo[];
  onSave: (patch: Partial<PanelInfo>, said: (next: PanelInfo) => string, before: Partial<PanelInfo>) => Promise<void>;
}) {
  const [screens, setScreens] = useState<PanelInfo[]>([]);
  useEffect(() => {
    void Promise.resolve(api.listPanels())
      .then(({ panels }) => setScreens((panels ?? []).filter((other) => other.id !== panel.id && other.use !== 'personal')))
      .catch(() => undefined);
  }, [panel.id]);
  const value = panel.photos_from ?? '';
  // Rooms that have photos to give; one chosen before its photos were cleared stays listed.
  const withPhotos = rooms.filter((room) => room.photos || value === `room:${room.id}`);
  const known = value === '' || value === 'own'
    || withPhotos.some((room) => value === `room:${room.id}`)
    || screens.some((screen) => value === `screen:${screen.id}`);
  return (
    <div className="hda-frow">
      <label className="hda-frow__label" htmlFor="screen-photos-from">{t('admin.photosFrom.label')}</label>
      <div className="hda-frow__control">
        <Select
          id="screen-photos-from"
          value={value}
          onChange={(event) => {
            const picked = event.target.value;
            void onSave(
              { photos_from: picked || null },
              (next) => t('admin.photosFrom.saved', { name: next.name, what: photosFromWords(next.photos_from, rooms, screens) }),
              { photos_from: panel.photos_from ?? null },
            );
          }}
        >
          <option value="">{t('admin.photosFrom.auto')}</option>
          <option value="own">{t('admin.photosFrom.own')}</option>
          {known ? null : <option value={value}>{photosFromWords(value, rooms, screens)}</option>}
          {withPhotos.length ? (
            <optgroup label={t('admin.photosFrom.rooms')}>
              {withPhotos.map((room) => (
                <option key={room.id} value={`room:${room.id}`}>{t('admin.photosFrom.sameAs', { name: room.name })}</option>
              ))}
            </optgroup>
          ) : null}
          {screens.length ? (
            <optgroup label={t('admin.photosFrom.screens')}>
              {screens.map((screen) => (
                <option key={screen.id} value={`screen:${screen.id}`}>{t('admin.photosFrom.sameAs', { name: screen.name })}</option>
              ))}
            </optgroup>
          ) : null}
        </Select>
        <p className="hda-frow__from">{t('admin.photosFrom.hint')}</p>
      </div>
    </div>
  );
}
