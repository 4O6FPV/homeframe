/**
 * Music mode's settings (Rooms & people → Music; docs/MUSIC-MODE.md, "Settings").
 *
 * Everything house-specific about music mode lives here and nowhere in code:
 * which Music Assistant player is which room's, whether that room's sound is a
 * speaker that joins the group or the TV, which TV it is, how loud "normal" is.
 * The pickers offer what was discovered (`GET /api/music/mode/discovered`), and
 * what was discovered but is in no room yet is offered as a room to add.
 *
 * Four parts, top to bottom: the session that is on now (if any, with End);
 * the rooms; the leader preference; the house-wide knobs. One Save for all of
 * it, because the backend takes the settings whole (`PUT .../settings`) and
 * applies them live. A refusal (422) lands on the field it names.
 */

import { useCallback, useEffect, useMemo, useState } from 'react';

import {
  api,
  ApiError,
  type MusicAudio,
  type MusicFollowSettings,
  type MusicModeDiscovered,
  type MusicModeSettings,
  type MusicModeState,
  type MusicPlayer,
  type MusicRoomSetting,
} from '../api';
import { freeId } from '../lib/ids';
import { FollowFields } from './music/FollowFields';
import { Section } from './Shell';
import { Button, Check, Chip, Empty, EmptyState, Field, FIELD_FLOW, FieldGroup, Input, Note, Segmented, Select, Status } from './ui/ad';
import { confirmDialog } from './ui/confirm';
import { isolate } from '../../src/core/format.js';
import { t } from '../../src/core/i18n.js';

type Feedback = { tone: 'ok' | 'error' | 'busy'; message: string } | null;

const POLL_MS = 10_000;

// --- the form's shape ----------------------------------------------------------

/** A room as the form holds it: numbers as typed, the "no cap" / "keep" as their own boxes. */
export interface RoomForm {
  /** A stable React key, apart from the id (an added room's id follows its name until saved). */
  key: string;
  id: string;
  /** True for a room this page added and has not saved: its id follows its name. */
  fresh: boolean;
  name: string;
  player_id: string;
  audio: MusicAudio;
  tv: string;
  cap: boolean;
  normal_volume: string;
  keep: boolean;
  start_volume: string;
  wake_tv: boolean;
  everywhere: boolean;
}

export interface Form {
  rooms: RoomForm[];
  leader_order: string[];
  idle_minutes: string;
  tv_in_speaker_rooms: boolean;
  pushes_per_second: string;
  tv_drift_seconds: string;
  default_cap: boolean;
  default_normal_volume: string;
  /** "Follow me", as the server holds it; absent when the server sent none. */
  follow?: MusicFollowSettings;
}

let keys = 0;
const nextKey = () => `room-${(keys += 1)}`;

function roomForm(room: MusicRoomSetting, fresh = false): RoomForm {
  return {
    key: nextKey(),
    id: room.id,
    fresh,
    name: room.name,
    player_id: room.player_id,
    audio: room.audio,
    tv: room.tv ?? '',
    cap: room.normal_volume !== null,
    normal_volume: room.normal_volume === null ? '' : String(room.normal_volume),
    keep: room.start_volume === 'keep',
    start_volume: room.start_volume === 'keep' ? '' : String(room.start_volume),
    wake_tv: room.wake_tv,
    everywhere: room.everywhere,
  };
}

export function formFrom(settings: MusicModeSettings, rooms: MusicRoomSetting[]): Form {
  return {
    rooms: rooms.map((room) => roomForm(room)),
    leader_order: [...settings.leader_order],
    idle_minutes: String(settings.idle_minutes),
    tv_in_speaker_rooms: settings.tv_in_speaker_rooms,
    pushes_per_second: String(settings.pushes_per_second),
    tv_drift_seconds: String(settings.tv_drift_seconds),
    default_cap: settings.default_normal_volume !== null,
    default_normal_volume: settings.default_normal_volume === null ? '' : String(settings.default_normal_volume),
    ...(settings.follow ? { follow: { ...settings.follow, caps: { ...settings.follow.caps } } } : {}),
  };
}

/** A field's errors, by path: `rooms.0.normal_volume`, `idle_minutes`, `general`. */
export type Errors = Record<string, string>;

function number(text: string): number {
  return text.trim() === '' ? Number.NaN : Number(text);
}

function within(errors: Errors, path: string, text: string, low: number, high: number, integer: boolean) {
  const value = number(text);
  if (Number.isNaN(value) || value < low || value > high || (integer && !Number.isInteger(value))) {
    errors[path] = `${integer ? 'A whole number' : 'A number'} from ${low} to ${high}`;
  }
}

/** What the page can tell before the server does: blanks and out-of-range numbers. */
export function check(form: Form): Errors {
  const errors: Errors = {};
  const players = new Map<string, number>();
  for (const room of form.rooms) players.set(room.player_id, (players.get(room.player_id) ?? 0) + 1);
  form.rooms.forEach((room, index) => {
    const at = `rooms.${index}`;
    if (!room.name.trim()) errors[`${at}.name`] = 'Give the room a name';
    if (!room.player_id) errors[`${at}.player_id`] = 'Pick the player that makes its sound';
    else if ((players.get(room.player_id) ?? 0) > 1) errors[`${at}.player_id`] = 'A player can be one room’s only';
    if (room.cap) within(errors, `${at}.normal_volume`, room.normal_volume, 0, 100, true);
    if (!room.keep) within(errors, `${at}.start_volume`, room.start_volume, 0, 100, true);
  });
  within(errors, 'idle_minutes', form.idle_minutes, 0, 1440, true);
  within(errors, 'pushes_per_second', form.pushes_per_second, 0.5, 10, false);
  within(errors, 'tv_drift_seconds', form.tv_drift_seconds, 0.5, 30, false);
  if (form.default_cap) within(errors, 'default_normal_volume', form.default_normal_volume, 0, 100, true);
  return errors;
}

/** The PUT body. `rooms: null` hands the rooms back to discovery. */
export function settingsFrom(form: Form, rooms: 'mine' | 'discovered' = 'mine'): MusicModeSettings {
  const mine: MusicRoomSetting[] = form.rooms.map((room) => ({
    id: room.id,
    name: room.name.trim(),
    player_id: room.player_id,
    audio: room.audio,
    tv: room.tv || null,
    normal_volume: room.cap ? Number(room.normal_volume) : null,
    start_volume: room.keep ? 'keep' : Number(room.start_volume),
    wake_tv: room.wake_tv,
    everywhere: room.everywhere,
  }));
  const ids = new Set(mine.map((room) => room.id));
  return {
    rooms: rooms === 'discovered' ? null : mine,
    // A room taken out of the list leaves the order too.
    leader_order: rooms === 'discovered' ? form.leader_order : form.leader_order.filter((id) => ids.has(id)),
    idle_minutes: Number(form.idle_minutes),
    tv_in_speaker_rooms: form.tv_in_speaker_rooms,
    pushes_per_second: Number(form.pushes_per_second),
    tv_drift_seconds: Number(form.tv_drift_seconds),
    default_normal_volume: form.default_cap ? Number(form.default_normal_volume) : null,
    ...(form.follow ? { follow: form.follow } : {}),
  };
}

/**
 * A 422 as per-field messages. FastAPI says `{detail: [{loc: ['body', 'rooms',
 * 0, 'normal_volume'], msg}]}`; a rule across rooms (unique ids, one room per
 * player) has `loc: ['body']` and lands in `general`, as does a plain string.
 */
export function errorsFrom(error: unknown): Errors {
  const detail = error instanceof ApiError ? error.detail : undefined;
  const body = typeof detail === 'object' && detail !== null && 'detail' in detail
    ? (detail as { detail: unknown }).detail
    : undefined;
  if (!Array.isArray(body)) {
    const text = typeof body === 'string' ? body
      : typeof body === 'object' && body !== null && 'error' in body ? String((body as { error: unknown }).error)
      : error instanceof Error ? error.message : String(error);
    return { general: text };
  }
  const errors: Errors = {};
  const general: string[] = [];
  for (const entry of body) {
    if (typeof entry !== 'object' || entry === null) continue;
    const { loc, msg } = entry as { loc?: unknown; msg?: unknown };
    const message = (typeof msg === 'string' ? msg : 'Not a valid value').replace(/^Value error, /, '');
    const parts = Array.isArray(loc) ? loc.filter((part) => part !== 'body') : [];
    // `start_volume` is int | "keep": its errors come once per branch of the union.
    const path = (parts[0] === 'rooms' && parts.length >= 3 ? parts.slice(0, 3) : parts.slice(0, 1)).join('.');
    if (!path) general.push(message);
    else if (!errors[path]) errors[path] = message;
  }
  if (general.length) errors.general = general.join('; ');
  return errors;
}

/** The audio a player implies: one that cannot join a group plays through the TV. */
export function inferredAudio(player: MusicPlayer | undefined): MusicAudio {
  return player && player.can_group_with.length === 0 ? 'tv' : 'speaker';
}

function playerLabel(player: MusicPlayer): string {
  const facts = [
    player.provider || player.type,
    player.can_group_with.length ? 'can join a speaker group' : 'cannot join a group',
    player.available ? '' : 'unavailable',
  ].filter(Boolean);
  return `${player.name || player.id} (${facts.join(', ')})`;
}

// --- the session now ---------------------------------------------------------------

function SessionCard({ state, onEnded }: { state: MusicModeState; onEnded: (next: MusicModeState) => void }) {
  const [status, setStatus] = useState<Feedback>(null);
  const [ending, setEnding] = useState(false);
  const inSession = state.rooms.filter((room) => room.in);
  const playing = state.now_playing;

  async function end() {
    const ok = await confirmDialog({
      title: 'End music mode?',
      body: 'The music stops everywhere, the speakers go back to their own volumes and groups, and the TVs go back to what they were doing (off, if music mode turned them on).',
      action: 'End music mode',
    });
    if (!ok) return;
    setEnding(true);
    setStatus({ tone: 'busy', message: 'Ending…' });
    try {
      onEnded(await api.endMusicMode());
      setStatus({ tone: 'ok', message: 'Music mode ended. Everything is back as it was.' });
    } catch (error) {
      setStatus({ tone: 'error', message: (error as ApiError).message });
    } finally {
      setEnding(false);
    }
  }

  return (
    <Section
      id="music-now"
      title="On now"
      hint="Music mode is playing. Ending it here is the same as End on any screen."
      actions={(
        <Button variant="danger" onClick={() => void end()} disabled={ending} state={ending ? 'loading' : 'idle'}>
          {ending ? 'Ending…' : 'End music mode'}
        </Button>
      )}
    >
      {playing?.title ? (
        <p className="m-0">
          <strong dir="auto">{playing.title}</strong>
          {playing.artist ? <span className="hda-dim"> — <bdi>{playing.artist}</bdi></span> : null}
          {playing.state !== 'playing' ? <span className="hda-dim hda-small"> ({playing.state})</span> : null}
        </p>
      ) : null}
      <div className="flex flex-wrap gap-xs" aria-label="Rooms in music mode">
        {inSession.length === 0 ? <Empty nothingToDo>No rooms are in it.</Empty> : null}
        {inSession.map((room) => (
          <Chip key={room.id} tone={!room.available ? 'warn' : room.playing ? 'live' : 'idle'}>
            <bdi>{room.name}</bdi>
            {room.volume !== null ? ` · ${room.volume}` : ''}
            {!room.available ? ' · unavailable' : ''}
          </Chip>
        ))}
      </div>
      <Status status={status} />
    </Section>
  );
}

// --- one room ----------------------------------------------------------------------

function RoomCard({ room, index, count, players, tvs, errors, onChange, onMove, onRemove }: {
  room: RoomForm;
  index: number;
  count: number;
  players: MusicPlayer[];
  tvs: MusicModeDiscovered['tvs'];
  errors: Errors;
  onChange: (patch: Partial<RoomForm>) => void;
  onMove: (to: number) => void;
  onRemove: () => void;
}) {
  const at = `rooms.${index}`;
  const error = (field: string) => errors[`${at}.${field}`];
  const player = players.find((p) => p.id === room.player_id);
  const label = room.name.trim() || 'New room';
  return (
    <li className="hda-surface hda-surface--tight grid gap-md" aria-label={`Music room ${isolate(label)}`}>
      <div className="flex flex-wrap items-center justify-between gap-sm">
        <h3 className="hda-h3 m-0">{label}</h3>
        <div className="flex items-center gap-2xs">
          <Button size="tiny" icon aria-label={`Move ${isolate(label)} up`} disabled={index === 0} onClick={() => onMove(index - 1)}>↑</Button>
          <Button size="tiny" icon aria-label={`Move ${isolate(label)} down`} disabled={index === count - 1} onClick={() => onMove(index + 1)}>↓</Button>
          <Button size="tiny" variant="quiet" onClick={onRemove}>{t('admin.music.remove', { name: label })}</Button>
        </div>
      </div>
      <div className={FIELD_FLOW}>
        <Field label="Name" error={error('name') ?? error('id')}>
          <Input size="sm" value={room.name} onChange={(event) => onChange({ name: event.target.value })} />
        </Field>
        <Field
          label="Music Assistant player"
          error={error('player_id')}
          hint={player && !player.available ? 'Music Assistant says it is unavailable right now.' : undefined}
        >
          <Select
            value={room.player_id}
            onChange={(event) => {
              const next = players.find((p) => p.id === event.target.value);
              onChange({ player_id: event.target.value, audio: inferredAudio(next) });
            }}
          >
            <option value="">Pick a player</option>
            {room.player_id && !player ? <option value={room.player_id}>{t('admin.music.playerMissing', { id: room.player_id })}</option> : null}
            {players.map((p) => <option key={p.id} value={p.id}>{playerLabel(p)}</option>)}
          </Select>
        </Field>
        <Field
          as="div"
          label="Sound"
          error={error('audio')}
          hint={room.audio === 'speaker' && player && player.can_group_with.length === 0
            ? 'This player cannot join a speaker group: it would play on its own, out of step.'
            : room.audio === 'tv' ? 'Plays through the TV, a second or two out of step with the speakers.' : 'Joins the speakers’ group, in step.'}
        >
          <Segmented<MusicAudio>
            label={`${label}'s sound`}
            value={room.audio}
            onChange={(audio) => onChange({ audio })}
            options={[{ value: 'speaker', label: 'Speaker' }, { value: 'tv', label: 'TV' }]}
          />
        </Field>
        <Field label="TV" error={error('tv')}>
          <Select value={room.tv} onChange={(event) => onChange({ tv: event.target.value })}>
            <option value="">No TV</option>
            {room.tv && !tvs.some((tv) => tv.id === room.tv) ? <option value={room.tv}>{t('admin.music.tvMissing', { id: room.tv })}</option> : null}
            {tvs.map((tv) => (
              <option key={tv.id} value={tv.id}>{tv.name}{tv.online ? '' : ' (offline)'}</option>
            ))}
          </Select>
        </Field>
        <Field as="div" label="Normal volume" error={error('normal_volume')}
          hint="The loudest ending music mode may leave it.">
          <div className="flex items-center gap-sm">
            <Input size="sm" type="number" min={0} max={100} className="w-24" aria-label={`${isolate(label)}'s normal volume`}
              disabled={!room.cap} value={room.normal_volume}
              onChange={(event) => onChange({ normal_volume: event.target.value })} />
            <Check label="No cap" checked={!room.cap}
              onChange={(event) => onChange({ cap: !event.target.checked, normal_volume: room.normal_volume || '40' })} />
          </div>
        </Field>
        <Field as="div" label="Start volume" error={error('start_volume')} hint="Set when the room joins.">
          <div className="flex items-center gap-sm">
            <Input size="sm" type="number" min={0} max={100} className="w-24" aria-label={`${isolate(label)}'s start volume`}
              disabled={room.keep} value={room.start_volume}
              onChange={(event) => onChange({ start_volume: event.target.value })} />
            <Check label="Keep its volume" checked={room.keep}
              onChange={(event) => onChange({ keep: event.target.checked, start_volume: room.start_volume || '30' })} />
          </div>
        </Field>
      </div>
      <div className="flex flex-wrap gap-x-lg gap-y-xs">
        <Check label="Turn the TV on when this room is added" checked={room.wake_tv} disabled={!room.tv}
          onChange={(event) => onChange({ wake_tv: event.target.checked })} />
        <Check label="Part of Everywhere" checked={room.everywhere}
          onChange={(event) => onChange({ everywhere: event.target.checked })} />
      </div>
    </li>
  );
}

// --- the page ----------------------------------------------------------------------

function move<T>(list: T[], from: number, to: number): T[] {
  const next = [...list];
  const [item] = next.splice(from, 1);
  next.splice(to, 0, item as T);
  return next;
}

export function MusicMode() {
  const [form, setForm] = useState<Form | null>(null);
  const [saved, setSaved] = useState('');
  const [discoveredRooms, setDiscoveredRooms] = useState(false);
  const [found, setFound] = useState<MusicModeDiscovered | null>(null);
  const [session, setSession] = useState<MusicModeState | null>(null);
  const [errors, setErrors] = useState<Errors>({});
  const [status, setStatus] = useState<Feedback>(null);
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    try {
      const body = await api.musicModeSettings();
      const next = formFrom(body.settings, body.rooms);
      setForm(next);
      setSaved(JSON.stringify(settingsFrom(next)));
      setDiscoveredRooms(body.discovered);
    } catch (error) {
      setStatus({ tone: 'error', message: (error as ApiError).message });
    }
  }, []);

  useEffect(() => {
    void load();
    api.musicModeDiscovered().then(setFound).catch(() => setFound({ players: [], tvs: [], house_rooms: [], rooms: [] }));
  }, [load]);

  useEffect(() => {
    const poll = () => api.musicModeState().then(setSession).catch(() => setSession(null));
    void poll();
    const timer = window.setInterval(() => void poll(), POLL_MS);
    return () => window.clearInterval(timer);
  }, []);

  const players = found?.players ?? [];
  const tvs = found?.tvs ?? [];
  const dirty = form !== null && JSON.stringify(settingsFrom(form)) !== saved;

  const suggestions = useMemo(() => {
    if (!form || !found) return [];
    const usedPlayers = new Set(form.rooms.map((room) => room.player_id));
    const usedTvs = new Set(form.rooms.map((room) => room.tv).filter(Boolean));
    const out: { key: string; label: string; room: MusicRoomSetting }[] = [];
    const defaultCap = form.default_cap ? Number(form.default_normal_volume) : null;
    for (const tv of found.tvs) {
      if (usedTvs.has(tv.id)) continue;
      const known = found.rooms.find((room) => room.tv === tv.id);
      if (known && usedPlayers.has(known.player_id)) continue;
      out.push({
        key: `tv:${tv.id}`, label: tv.name,
        room: known ?? { id: '', name: tv.name, player_id: '', audio: 'tv', tv: tv.id,
          normal_volume: defaultCap, start_volume: 'keep', wake_tv: true, everywhere: true },
      });
      if (known) usedPlayers.add(known.player_id);
    }
    for (const player of found.players) {
      if (usedPlayers.has(player.id)) continue;
      const known = found.rooms.find((room) => room.player_id === player.id);
      out.push({
        key: `player:${player.id}`, label: known?.name ?? (player.name || player.id),
        room: known ?? { id: '', name: player.name || player.id, player_id: player.id, audio: inferredAudio(player),
          tv: null, normal_volume: defaultCap, start_volume: 'keep', wake_tv: true, everywhere: true },
      });
    }
    return out;
  }, [form, found]);

  if (!form) {
    return (
      <Section id="music" title="Music mode">
        {status ? <Status status={status} /> : <p className="hda-empty" data-nothing-to-do="">Loading…</p>}
      </Section>
    );
  }

  const update = (patch: Partial<Form>) => setForm((current) => (current ? { ...current, ...patch } : current));
  const updateRoom = (index: number, patch: Partial<RoomForm>) =>
    setForm((current) => {
      if (!current) return current;
      const rooms = current.rooms.map((room, at) => {
        if (at !== index) return room;
        const next = { ...room, ...patch };
        // A room this page added takes its id from its name until it is saved.
        if (next.fresh && patch.name !== undefined) {
          next.id = freeId(next.name || 'room', current.rooms.filter((_, other) => other !== index).map((r) => r.id), 'room');
        }
        return next;
      });
      return { ...current, rooms };
    });
  const addRoom = (room: MusicRoomSetting) =>
    setForm((current) => {
      if (!current) return current;
      const id = room.id && !current.rooms.some((r) => r.id === room.id)
        ? room.id : freeId(room.name || 'room', current.rooms.map((r) => r.id), 'room');
      return { ...current, rooms: [...current.rooms, roomForm({ ...room, id }, !room.id)] };
    });

  async function put(body: MusicModeSettings, message: string) {
    setSaving(true);
    setStatus({ tone: 'busy', message: 'Saving…' });
    try {
      const answer = await api.saveMusicModeSettings(body);
      const next = formFrom(answer.settings, answer.rooms);
      setForm(next);
      setSaved(JSON.stringify(settingsFrom(next)));
      setDiscoveredRooms(answer.discovered);
      setErrors({});
      setStatus({ tone: 'ok', message });
    } catch (error) {
      const refused = errorsFrom(error);
      setErrors(refused);
      setStatus({ tone: 'error', message: refused.general ?? 'Not saved: fix what is marked.' });
    } finally {
      setSaving(false);
    }
  }

  async function save() {
    if (!form) return;
    const problems = check(form);
    setErrors(problems);
    if (Object.keys(problems).length) {
      setStatus({ tone: 'error', message: 'Not saved: fix what is marked.' });
      return;
    }
    await put(settingsFrom(form), 'Saved. Music mode uses these now.');
  }

  async function reset() {
    if (!form) return;
    const ok = await confirmDialog({
      title: 'Go back to the discovered rooms?',
      body: 'Your rooms list is forgotten and music mode uses what it finds: one room per house room with a Music Assistant speaker or a TV. The other settings stay.',
      action: 'Reset rooms',
    });
    if (!ok) return;
    const knobs = check({ ...form, rooms: [] });
    setErrors(knobs);
    if (Object.keys(knobs).length) {
      setStatus({ tone: 'error', message: 'Not saved: fix what is marked.' });
      return;
    }
    await put(settingsFrom(form, 'discovered'), 'Reset. Music mode uses the discovered rooms.');
  }

  const names = new Map(form.rooms.map((room) => [room.id, room.name || room.id]));
  const order = form.leader_order.filter((id) => names.has(id));
  const addBlankRoom = () => addRoom({
    id: '', name: '', player_id: '', audio: 'speaker', tv: null,
    normal_volume: form.default_cap ? Number(form.default_normal_volume) : null,
    start_volume: 'keep', wake_tv: true, everywhere: true,
  });
  const notInOrder = form.rooms.filter((room) => room.audio === 'speaker' && !order.includes(room.id));

  return (
    <>
      {session?.active ? <SessionCard state={session} onEnded={setSession} /> : null}

      <Section
        id="music"
        title="Music mode"
        hint="One session of music for the house, started from any screen or by voice, that rooms join and leave."
        actions={discoveredRooms ? <Chip tone="accent">Discovered rooms</Chip> : null}
      >
        <div className="grid gap-xs max-w-(--measure)">
          <p className="m-0">
            Rooms with a speaker (a Sonos-class player in Music Assistant) play together on the speaker,
            in step; a TV in one of those rooms only shows music mode — what is playing and the controls.
            A room with only a TV plays through the TV, slightly out of step with the speakers.
          </p>
          <p className="m-0">
            End music mode puts everything back: the music stops, each speaker gets its own volume
            back (never louder than its normal volume), and each TV goes back to what it was doing.
          </p>
        </div>
        {discoveredRooms ? (
          <Note>These are the rooms music mode found on its own. Saving makes them yours to edit; until then they follow what is discovered.</Note>
        ) : null}
      </Section>

      <Section
        id="music-rooms"
        title="Rooms"
        hint="Each room is one Music Assistant player and, if it has one, its TV. The order here is the order rooms are listed on the screens."
      >
        {form.rooms.length === 0 ? <EmptyState title="No rooms yet" action={<Button variant="primary" onClick={addBlankRoom}>Add a room</Button>}>
            Each room is one Music Assistant player and, if it has one, its TV. Anything found below can be added as a room too.
          </EmptyState> : (
          <ol className="m-0 grid list-none gap-sm p-0">
            {form.rooms.map((room, index) => (
              <RoomCard
                key={room.key}
                room={room}
                index={index}
                count={form.rooms.length}
                players={players}
                tvs={tvs}
                errors={errors}
                onChange={(patch) => updateRoom(index, patch)}
                onMove={(to) => update({ rooms: move(form.rooms, index, to) })}
                onRemove={() => update({ rooms: form.rooms.filter((_, at) => at !== index) })}
              />
            ))}
          </ol>
        )}
        {suggestions.length ? (
          <div className="grid gap-xs" aria-label="Found, not in a room">
            <span className="hda-field__label">Found, not in a room yet</span>
            <div className="flex flex-wrap gap-xs">
              {suggestions.map((suggestion) => (
                <Button key={suggestion.key} size="sm" onClick={() => addRoom(suggestion.room)}>
                  {t('admin.music.addRoom', { name: suggestion.label })}
                </Button>
              ))}
            </div>
          </div>
        ) : null}
        <div>
          <Button size="sm" variant="quiet" onClick={addBlankRoom}>Add a room</Button>
        </div>
      </Section>

      <Section
        id="music-leader"
        title="Which speaker leads"
        hint="The speakers play as one group under a leader; the queue is the leader's. The first of these in the session leads. Rooms not named follow in the rooms' order."
      >
        {order.length === 0 ? <Empty nothingToDo>No preference: the first speaker room in the list leads.</Empty> : (
          <ol className="m-0 grid list-none gap-2xs p-0" aria-label="Leader preference">
            {order.map((id, index) => (
              <li key={id} className="flex items-center gap-sm">
                <span className="hda-dim hda-small w-6">{index + 1}.</span>
                <span className="min-w-0 flex-1" dir="auto">{names.get(id)}</span>
                <Button size="tiny" icon aria-label={`Prefer ${isolate(names.get(id))} sooner`} disabled={index === 0}
                  onClick={() => update({ leader_order: move(order, index, index - 1) })}>↑</Button>
                <Button size="tiny" icon aria-label={`Prefer ${isolate(names.get(id))} later`} disabled={index === order.length - 1}
                  onClick={() => update({ leader_order: move(order, index, index + 1) })}>↓</Button>
                <Button size="tiny" variant="quiet" aria-label={`Take ${isolate(names.get(id))} out of the order`}
                  onClick={() => update({ leader_order: order.filter((other) => other !== id) })}>×</Button>
              </li>
            ))}
          </ol>
        )}
        {notInOrder.length ? (
          <Field label="Add to the order">
            <Select value="" onChange={(event) => {
              if (event.target.value) update({ leader_order: [...order, event.target.value] });
            }}>
              <option value="">Pick a speaker room</option>
              {notInOrder.map((room) => <option key={room.key} value={room.id}>{room.name || room.id}</option>)}
            </Select>
          </Field>
        ) : null}
      </Section>

      {form.follow ? (
        <Section id="music-follow" title={t('admin.musicFollow.title')}>
          <FollowFields
            value={form.follow}
            rooms={form.rooms.map((room) => ({ id: room.id, name: room.name, normal_volume: room.cap ? Number(room.normal_volume) : null }))}
            errors={errors}
            onChange={(follow) => update({ follow })}
          />
        </Section>
      ) : null}

      <Section id="music-house" title="For the whole house">
        <div className={FIELD_FLOW}>
          <Field label="End by itself after (minutes)" error={errors.idle_minutes}
            hint="Paused or stopped this long with nobody touching it, it ends with the full reset. 0 is never.">
            <Input size="sm" type="number" min={0} max={1440} value={form.idle_minutes}
              onChange={(event) => update({ idle_minutes: event.target.value })} />
          </Field>
        </div>
        <Check label="TVs in speaker rooms show music mode" checked={form.tv_in_speaker_rooms}
          onChange={(event) => update({ tv_in_speaker_rooms: event.target.checked })} />
        <details>
          <summary>Fine tuning</summary>
          <FieldGroup legend="Fine tuning">
            <div className={FIELD_FLOW}>
              <Field label="TV back in step past (seconds)" error={errors.tv_drift_seconds}
                hint="A room playing through its TV further than this from the leader is moved back in step (at most every 15 s).">
                <Input size="sm" type="number" min={0.5} max={30} step={0.5} value={form.tv_drift_seconds}
                  onChange={(event) => update({ tv_drift_seconds: event.target.value })} />
              </Field>
              <Field label="Updates to screens a second, at most" error={errors.pushes_per_second}>
                <Input size="sm" type="number" min={0.5} max={10} step={0.5} value={form.pushes_per_second}
                  onChange={(event) => update({ pushes_per_second: event.target.value })} />
              </Field>
              <Field as="div" label="Normal volume for discovered rooms" error={errors.default_normal_volume}>
                <div className="flex items-center gap-sm">
                  <Input size="sm" type="number" min={0} max={100} className="w-24" aria-label="Discovered rooms' normal volume"
                    disabled={!form.default_cap} value={form.default_normal_volume}
                    onChange={(event) => update({ default_normal_volume: event.target.value })} />
                  <Check label="No cap" checked={!form.default_cap}
                    onChange={(event) => update({ default_cap: !event.target.checked, default_normal_volume: form.default_normal_volume || '40' })} />
                </div>
              </Field>
            </div>
          </FieldGroup>
        </details>
        <div className="flex flex-wrap items-center gap-sm">
          <Button variant="primary" onClick={() => void save()} disabled={!dirty || saving} state={saving ? 'loading' : 'idle'}>
            {saving ? 'Saving…' : 'Save music mode'}
          </Button>
          <Button variant="quiet" onClick={() => void reset()} disabled={saving}>Reset to discovered rooms</Button>
          {dirty ? <span className="hda-dim hda-small">Unsaved changes</span> : null}
        </div>
        <Status status={status} />
      </Section>
    </>
  );
}
