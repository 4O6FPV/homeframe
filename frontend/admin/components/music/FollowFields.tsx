/**
 * "Follow me" in music mode's settings (docs/help/music-follow.md): the rooms
 * the music never follows into, the bedrooms it may enter at night, each
 * room's volume cap while followed, and the waits. The household switch is
 * the feature's own (Features → Music that follows you); these only matter
 * once it is on, and are saved with the rest of music mode's settings.
 */

import type { MusicFollowSettings } from '../../api';
import { Check, Field, FIELD_FLOW, FieldGroup, Input, Note } from '../ui/ad';
import { t } from '../../../src/core/i18n.js';

export const FOLLOW_DEFAULTS: MusicFollowSettings = {
  dwell_seconds: 10,
  flap_seconds: 30,
  overlap_seconds: 4,
  grace_seconds: 120,
  fade_seconds: 2,
  caps: {},
  default_cap: 35,
  excluded_rooms: [],
  night_start: '21:00',
  night_end: '07:00',
  night_rooms: [],
  tv_rooms: false,
};

type Errors = Record<string, string>;
type NumberKey = 'dwell_seconds' | 'flap_seconds' | 'overlap_seconds' | 'grace_seconds' | 'fade_seconds' | 'default_cap';

/** A list with `id` in it or not. */
function toggled(list: string[], id: string, on: boolean): string[] {
  const rest = list.filter((item) => item !== id);
  return on ? [...rest, id] : rest;
}

export function FollowFields({ value, rooms, errors, onChange }: {
  value: MusicFollowSettings;
  /** The music rooms, as the page lists them. */
  rooms: Array<{ id: string; name: string; normal_volume: number | null }>;
  errors: Errors;
  onChange: (next: MusicFollowSettings) => void;
}) {
  const set = (patch: Partial<MusicFollowSettings>) => onChange({ ...value, ...patch });
  const seconds = (key: NumberKey, min: number, max: number, step = 1) => (
    <Field label={t(`admin.musicFollow.${key}`)} hint={t(`admin.musicFollow.${key}.hint`)} error={errors[`follow.${key}`]}>
      <Input size="sm" type="number" min={min} max={max} step={step} value={String(value[key])}
        onChange={(event) => set({ [key]: Number(event.target.value) } as Partial<MusicFollowSettings>)} />
    </Field>
  );
  const cap = (room: { id: string; name: string; normal_volume: number | null }) => {
    const own = value.caps[room.id];
    return (
      <Input size="sm" type="number" min={0} max={100} className="w-24"
        aria-label={t('admin.musicFollow.cap.label', { room: room.name || room.id })}
        placeholder={String(room.normal_volume ?? value.default_cap)}
        value={own === undefined ? '' : String(own)}
        onChange={(event) => {
          const caps = { ...value.caps };
          if (event.target.value === '') delete caps[room.id];
          else caps[room.id] = Math.max(0, Math.min(100, Math.round(Number(event.target.value))));
          set({ caps });
        }} />
    );
  };
  return (
    <>
      <Note>{t('admin.musicFollow.intro')}</Note>
      {rooms.map((room) => {
        const name = room.name || room.id;
        const excluded = value.excluded_rooms.includes(room.id);
        return (
          <FieldGroup key={room.id} legend={name}>
            <Check label={t('admin.musicFollow.never')} checked={excluded}
              onChange={(event) => set({ excluded_rooms: toggled(value.excluded_rooms, room.id, event.target.checked) })} />
            <Check label={t('admin.musicFollow.night')} disabled={excluded}
              checked={value.night_rooms.includes(room.id)}
              onChange={(event) => set({ night_rooms: toggled(value.night_rooms, room.id, event.target.checked) })} />
            <Field as="div" label={t('admin.musicFollow.cap')} error={errors[`follow.caps.${room.id}`]}>
              {cap(room)}
            </Field>
          </FieldGroup>
        );
      })}
      <p className="hda-dim hda-small m-0">{t('admin.musicFollow.rooms.hint')}</p>
      <div className={FIELD_FLOW}>
        <Field label={t('admin.musicFollow.night_start')} hint={t('admin.musicFollow.night.hint')} error={errors['follow.night_start']}>
          <Input size="sm" type="time" value={value.night_start} onChange={(event) => set({ night_start: event.target.value || '21:00' })} />
        </Field>
        <Field label={t('admin.musicFollow.night_end')} error={errors['follow.night_end']}>
          <Input size="sm" type="time" value={value.night_end} onChange={(event) => set({ night_end: event.target.value || '07:00' })} />
        </Field>
      </div>
      <details>
        <summary>{t('admin.musicFollow.tuning')}</summary>
        <FieldGroup legend={t('admin.musicFollow.tuning')}>
          <div className={FIELD_FLOW}>
            {seconds('dwell_seconds', 0, 120)}
            {seconds('flap_seconds', 0, 600)}
            {seconds('overlap_seconds', 0, 60)}
            {seconds('grace_seconds', 5, 3600)}
            {seconds('fade_seconds', 0, 10, 0.5)}
            {seconds('default_cap', 0, 100)}
          </div>
          <Check label={t('admin.musicFollow.tv_rooms')} checked={value.tv_rooms}
            onChange={(event) => set({ tv_rooms: event.target.checked })} />
        </FieldGroup>
      </details>
    </>
  );
}
