/**
 * A child's ok-to-wake clock (#136, backend models/person.py `PersonWake`):
 * the clock lives on the child, and every screen in the room they sleep in
 * shows it while it rests, as do the e-ink displays and the basic view there.
 * A screen with a clock of its own keeps its own (Screens → the screen →
 * Night and resting). The room is picked from the house's rooms.
 */

import { useEffect, useState } from 'react';

import { api } from '../api';
import type { ApiError, PersonInfo, PersonWake as Wake, RoomInfo } from '../api';
import { Button, Field, Input, Select } from './ui/ad';
import { formatTime, isolate } from '../../src/core/format.js';
import { t } from '../../src/core/i18n.js';

type Status = { tone: 'ok' | 'error'; message: string };

const BLANK: Omit<Wake, 'room_id'> = {
  weekday_time: '07:00', weekend_time: '07:30', start: '19:00', almost_minutes: 15, ok_minutes: 30,
};

/** "7:00 AM" from "07:00", in the admin's own way of telling the time. */
function timeWords(hhmm: string): string {
  const [h, m] = hhmm.split(':').map(Number);
  return formatTime(new Date(2000, 0, 1, h ?? 0, m ?? 0));
}

export function PersonWake({ person, onSaved, onStatus }: {
  person: PersonInfo;
  onSaved: (person: PersonInfo) => void;
  onStatus: (status: Status) => void;
}) {
  const kept = person.wake ?? null;
  const [open, setOpen] = useState(false);
  const [rooms, setRooms] = useState<RoomInfo[] | null>(null);
  const [draft, setDraft] = useState<Wake>(kept ?? { room_id: '', ...BLANK });
  useEffect(() => {
    if (!open || rooms !== null) return;
    api.listRooms().then((body) => setRooms(body.rooms)).catch(() => setRooms([]));
  }, [open, rooms]);

  const roomName = (id: string) => rooms?.find((room) => room.id === id)?.name ?? '';
  const minutes = (value: string, low: number, high: number) => {
    const n = Math.round(Number(value));
    return Number.isFinite(n) ? Math.min(high, Math.max(low, n)) : low;
  };
  const valid = Boolean(draft.room_id) && [draft.weekday_time, draft.weekend_time, draft.start].every((v) => /^\d\d:\d\d$/.test(v));

  async function save(clear = false) {
    try {
      const after = await api.updatePerson(
        person.id,
        { ...(clear ? { clear_wake: true } : { wake: draft }), entity_id: person.entity_id || undefined },
        person.revision,
      );
      onSaved(after);
      if (clear) setDraft({ room_id: '', ...BLANK });
      onStatus({ tone: 'ok', message: t(clear ? 'admin.people.wake.cleared' : 'admin.people.wake.saved', { name: isolate(person.name) }) });
    } catch (error) {
      onStatus({ tone: 'error', message: (error as ApiError).message });
    }
  }

  const summary = kept
    ? t('admin.people.wake.summary', { weekday: timeWords(kept.weekday_time), weekend: timeWords(kept.weekend_time) })
    : t('admin.people.wake.none');
  return (
    <div className="flex flex-col gap-sm">
      <div className="flex flex-wrap items-center gap-sm text-xs">
        <span>{t('admin.people.wake.title', { summary })}</span>
        <Button size="tiny" aria-expanded={open} onClick={() => setOpen((now) => !now)}>
          {kept ? t('admin.people.wake.change') : t('admin.people.wake.setUp')}
        </Button>
      </div>
      {open && (
        <div className="flex flex-col gap-sm" role="group" aria-label={t('admin.people.wake.for', { name: isolate(person.name) })}>
          <p className="hda-field__hint">{t('admin.people.wake.hint')}</p>
          {rooms !== null && rooms.length === 0 && <p className="hda-field__hint">{t('admin.people.wake.noRooms')}</p>}
          <div className="flex flex-wrap items-end gap-sm">
            <Field label={t('admin.people.wake.room')} className="max-w-64">
              <Select className="hda-input--sm" value={draft.room_id} onChange={(event) => setDraft({ ...draft, room_id: event.target.value })}>
                <option value="">{t('admin.people.wake.pickRoom')}</option>
                {(rooms ?? []).map((room) => <option key={room.id} value={room.id}>{room.name}</option>)}
                {draft.room_id && rooms !== null && !roomName(draft.room_id) && (
                  <option value={draft.room_id}>{t('admin.people.wake.roomGone')}</option>
                )}
              </Select>
            </Field>
            <Field label={t('admin.screen.okWake.weekday')} className="max-w-40">
              <Input size="sm" type="time" value={draft.weekday_time} onChange={(event) => setDraft({ ...draft, weekday_time: event.target.value })} />
            </Field>
            <Field label={t('admin.screen.okWake.weekend')} className="max-w-40">
              <Input size="sm" type="time" value={draft.weekend_time} onChange={(event) => setDraft({ ...draft, weekend_time: event.target.value })} />
            </Field>
            <Field label={t('admin.screen.okWake.start')} className="max-w-40">
              <Input size="sm" type="time" value={draft.start} onChange={(event) => setDraft({ ...draft, start: event.target.value })} />
            </Field>
            <Field label={t('admin.screen.okWake.almost')} hint={t('admin.screen.okWake.almostHint')} className="max-w-48">
              <Input size="sm" type="number" min={0} max={60} value={String(draft.almost_minutes)}
                onChange={(event) => setDraft({ ...draft, almost_minutes: minutes(event.target.value, 0, 60) })} />
            </Field>
            <Field label={t('admin.screen.okWake.okMinutes')} className="max-w-40">
              <Input size="sm" type="number" min={5} max={240} value={String(draft.ok_minutes)}
                onChange={(event) => setDraft({ ...draft, ok_minutes: minutes(event.target.value, 5, 240) })} />
            </Field>
          </div>
          <div className="flex flex-wrap gap-2xs">
            <Button size="tiny" variant="primary" disabled={!valid} onClick={() => void save()}>{t('admin.people.wake.save')}</Button>
            {kept && <Button size="tiny" onClick={() => void save(true)}>{t('admin.people.wake.clear')}</Button>}
          </div>
        </div>
      )}
    </div>
  );
}
