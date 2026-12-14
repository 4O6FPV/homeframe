/**
 * Where is everyone (backend where/): which room each person is in, why, and
 * the last day of what every source said — so "why does it think I am in the
 * bedroom" has an answer on the page rather than in a log.
 *
 * Three parts, top to bottom:
 *
 * 1. **Now**: per person the room, how sure, the reason in words, and the
 *    Home Assistant sensor it is published as.
 * 2. **Timeline**: one lane per source — the decided room, the watch's room,
 *    the phone's, faces, sleep, home/away — and every room's occupancy and
 *    the stairs, on one time axis. Hover (or tap) a stretch for its value.
 * 3. **Setup**: each person's devices (saved on the person), the house's
 *    stairs sensors and timings. A room's floor and cameras are on Rooms.
 *
 * Usable at phone width: the lanes stack their labels above the bars.
 */

import { useCallback, useEffect, useMemo, useState } from 'react';

import {
  api,
  ApiError,
  type PersonInfo,
  type PersonWhere,
  type RoomInfo,
  type WhereConfidence,
  type WhereNow,
  type WhereSettings,
  type WhereTimeline,
} from '../api';
import { EntityPicker } from './EntityPicker';
import { Section } from './Shell';
import { Button, Check, Chip, Empty, EmptyState, Field, Id, Input, Segmented, Select, Status, type ChipTone } from './ui/ad';
import { isolate } from '../../src/core/format.js';
import { formatLocale, t } from '../../src/core/i18n.js';

type Feedback = { tone: 'ok' | 'error' | 'busy'; message: string } | null;

const POLL_MS = 10_000;
const TIMELINE_POLL_MS = 30_000;
const HOURS = ['1', '6', '24'] as const;
type Hours = (typeof HOURS)[number];

const EMPTY_WHERE: PersonWhere = {
  watch: null, phone: null, presence: null, sleep: null, sleep_states: ['in_bed', 'asleep'], bedroom: null,
};

const CONFIDENCE_TONE: Record<WhereConfidence, ChipTone> = { high: 'ok', medium: 'accent', low: 'warn' };

/** A stable color per room id, readable on light and dark paper. */
export function roomColour(room: string): string {
  if (room === 'away') return 'color-mix(in srgb, var(--color-ink) 22%, transparent)';
  if (room.startsWith('?')) return 'var(--color-warn)';
  let hash = 0;
  for (const char of room) hash = (hash * 31 + char.charCodeAt(0)) >>> 0;
  return `hsl(${hash % 360} 55% 52%)`;
}

function ago(seconds: number): string {
  if (seconds < 90) return `${Math.max(0, Math.round(seconds))} s`;
  if (seconds < 5400) return `${Math.round(seconds / 60)} min`;
  return `${Math.round(seconds / 3600)} h`;
}

function clock(at: number): string {
  return new Date(at * 1000).toLocaleTimeString(formatLocale(), { hour: 'numeric', minute: '2-digit' });
}

// --- now ---------------------------------------------------------------------

function NowCard({ person, now, rooms }: { person: WhereNow['people'][number]; now: number; rooms: Map<string, string> }) {
  const name = (room: string | null) => (room ? rooms.get(room) ?? (room === 'away' ? 'Away' : room) : '—');
  /** A device's room; an area that is no room here, said as such. */
  const device = (room: string | null) => (room?.startsWith('?') ? `${room.slice(1)} (no room here)` : name(room));
  const watch = person.sources.watch;
  const phone = person.sources.phone;
  return (
    <article className="grid gap-2xs" aria-label={`Where ${isolate(person.name)} is`}>
      <div className="flex flex-wrap items-baseline gap-sm">
        <h3 className="m-0" dir="auto">{person.name}</h3>
        <strong className="text-lg" dir="auto">{person.room_name}</strong>
        <Chip tone={CONFIDENCE_TONE[person.confidence]}>{person.confidence}</Chip>
        {person.since ? <span className="hda-dim hda-small">{t('admin.where.for', { time: ago(now - person.since) })}</span> : null}
      </div>
      <p className="m-0">{person.reason}</p>
      <p className="m-0 hda-dim hda-small">
        {watch ? <>{t('admin.where.watch', { room: device(watch.room) })}{' '}</> : null}
        {phone ? <>{t('admin.where.phone', { room: device(phone.room) })}{' '}</> : null}
        {person.face ? <>{t('admin.where.face', { camera: person.face.camera, age: ago(person.face.age) })}{' '}</> : null}
        Home Assistant: <Id>{person.sensor}</Id>
      </p>
    </article>
  );
}

// --- the timeline ----------------------------------------------------------------

interface LaneProps {
  label: string;
  points: [number, string | null][];
  start: number;
  end: number;
  /** What a value is called, for the hover text. */
  name: (value: string) => string;
  colour: (value: string) => string;
  strong?: boolean;
}

export function Lane({ label, points, start, end, name, colour, strong = false }: LaneProps) {
  const span = Math.max(1, end - start);
  const stretches = points
    .map(([at, value], index) => ({ at, value, until: points[index + 1]?.[0] ?? end }))
    .filter((stretch) => stretch.value !== null && stretch.until > start);
  return (
    <div className="grid grid-cols-1 sm:grid-cols-[9rem_1fr] items-center gap-x-sm" role="group" aria-label={label}>
      <span className={`hda-small ${strong ? '' : 'hda-dim'} truncate`}>{label}</span>
      <div
        className="relative overflow-hidden"
        style={{ height: strong ? 18 : 12, borderRadius: 3, background: 'color-mix(in srgb, var(--color-ink) 6%, transparent)' }}
      >
        {stretches.map(({ at, value, until }) => {
          const left = Math.max(0, (at - start) / span) * 100;
          const width = Math.max(0.25, ((Math.min(until, end) - Math.max(at, start)) / span) * 100);
          const text = `${name(value as string)} · ${clock(Math.max(at, start))}–${clock(until)}`;
          // A time axis, drawn left to right in every language like the
          // clock under it (rtl-physical: chart axis).
          return (
            <span
              key={`${at}-${value}`}
              className="absolute top-0 bottom-0"
              title={text}
              aria-label={text}
              style={{ left: `${left}%`, width: `${width}%`, background: colour(value as string) }}
            />
          );
        })}
      </div>
    </div>
  );
}

function Timeline({ now, timeline }: { now: WhereNow; timeline: WhereTimeline }) {
  const rooms = useMemo(() => new Map(now.rooms.map((room) => [room.id, room.name])), [now.rooms]);
  const roomName = (value: string) =>
    value === 'away' ? 'Away' : value.startsWith('?') ? `${value.slice(1)} (no room here)` : rooms.get(value) ?? value;
  const onOff = (value: string) => (value === 'on' ? 'someone there' : 'no one');
  const onColour = (value: string) => (value === 'on' ? 'var(--color-accent)' : 'transparent');
  const lane = (key: string) => timeline.lanes[key] ?? [];
  const { start, end } = timeline;
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((f) => start + (end - start) * f);
  const present = new Set(now.rooms.map((room) => room.id));
  const legend = [...present].filter((id) => Object.entries(timeline.lanes).some(
    ([key, points]) => !key.startsWith('room:') && points.some(([, value]) => value === id)));
  return (
    <div className="grid gap-md">
      {now.people.map((person) => (
        <div key={person.id} className="grid gap-2xs" aria-label={`${isolate(person.name)}'s timeline`}>
          <h4 className="m-0" dir="auto">{person.name}</h4>
          <Lane label="Decided" strong points={lane(`${person.id}:room`)} start={start} end={end} name={roomName} colour={roomColour} />
          {person.sources.watch ? <Lane label="Watch" points={lane(`${person.id}:watch`)} start={start} end={end} name={roomName} colour={roomColour} /> : null}
          {person.sources.phone ? <Lane label="Phone" points={lane(`${person.id}:phone`)} start={start} end={end} name={roomName} colour={roomColour} /> : null}
          <Lane label="Face" points={lane(`${person.id}:face`)} start={start} end={end} name={roomName} colour={roomColour} />
          {person.sources.sleep ? (
            <Lane label="Sleep" points={lane(`${person.id}:sleep`)} start={start} end={end}
              name={(value) => value.replace('_', ' ')}
              colour={(value) => (['in_bed', 'asleep'].includes(value) ? 'var(--color-accent)' : 'transparent')} />
          ) : null}
          <Lane label="Home" points={lane(`${person.id}:presence`)} start={start} end={end}
            name={(value) => value} colour={(value) => (['on', 'home'].includes(value) ? 'var(--color-ok)' : 'transparent')} />
        </div>
      ))}
      <div className="grid gap-2xs" aria-label="Rooms' sensors">
        <h4 className="m-0">Rooms</h4>
        {now.rooms.filter((room) => room.occupancy.length).map((room) => (
          <Lane key={room.id} label={room.name} points={lane(`room:${room.id}`)} start={start} end={end} name={onOff} colour={onColour} />
        ))}
        {now.transition.entities.length ? (
          <Lane label="Stairs" points={lane('transition')} start={start} end={end} name={onOff} colour={onColour} />
        ) : null}
      </div>
      <div className="grid grid-cols-1 sm:grid-cols-[9rem_1fr] gap-x-sm">
        <span />
        <div className="flex justify-between hda-dim hda-small">
          {ticks.map((at) => <span key={at}>{clock(at)}</span>)}
        </div>
      </div>
      {legend.length ? (
        <div className="flex flex-wrap gap-xs" aria-label="Rooms' colors">
          {legend.map((id) => (
            <span key={id} className="hda-small inline-flex items-center gap-2xs">
              <span className="inline-block" style={{ width: 12, height: 12, borderRadius: 3, background: roomColour(id) }} />
              <bdi>{rooms.get(id)}</bdi>
            </span>
          ))}
        </div>
      ) : null}
    </div>
  );
}

// --- setup -------------------------------------------------------------------------

/** An entity picker (itself a field, with its own label) and a hint under it. */
function Picked({ label, hint, value, domains, onChange }: {
  label: string;
  hint: string;
  value: string | null;
  domains: string[];
  onChange: (entityId: string | null) => void;
}) {
  return (
    <div className="grid gap-2xs">
      <EntityPicker label={label} value={value} domains={domains} allowClear onChange={onChange} />
      <span className="hda-field__hint">{hint}</span>
    </div>
  );
}

function PersonSetup({ person, rooms, onSaved }: {
  person: PersonInfo;
  rooms: RoomInfo[];
  onSaved: (next: PersonInfo) => void;
}) {
  const [where, setWhere] = useState<PersonWhere>({ ...EMPTY_WHERE, ...(person.where ?? {}) });
  const [states, setStates] = useState(where.sleep_states.join(', '));
  const [status, setStatus] = useState<Feedback>(null);
  const set = (patch: Partial<PersonWhere>) => setWhere((current) => ({ ...current, ...patch }));

  async function save() {
    setStatus({ tone: 'busy', message: 'Saving…' });
    try {
      const body = { ...where, sleep_states: states.split(/[,\s]+/).filter(Boolean) };
      onSaved(await api.updatePerson(person.id, { entity_id: person.entity_id, where: body }, person.revision));
      setStatus({ tone: 'ok', message: body.watch || body.phone || body.sleep
        ? `${person.name} is placed from these now.` : `${person.name} is not placed now.` });
    } catch (error) {
      setStatus({ tone: 'error', message: (error as ApiError).message });
    }
  }

  return (
    <details className="grid gap-xs" aria-label={`${isolate(person.name)}'s devices`}>
      <summary>
        <strong dir="auto">{person.name}</strong>{' '}
        <span className="hda-dim hda-small">
          {person.where?.watch || person.where?.phone || person.where?.sleep ? 'set up' : 'not set up'}
        </span>
      </summary>
      <div className="hda-fields hda-fields--pair">
        <Picked label="Watch's Bluetooth area" hint="Bermuda's area sensor: its state is a room."
          value={where.watch} domains={['sensor']} onChange={(watch) => set({ watch })} />
        <Picked label="Phone's Bluetooth area" hint="Used while the watch has nothing to say."
          value={where.phone} domains={['sensor']} onChange={(phone) => set({ phone })} />
        <Picked label="Home or away" hint={`Leave empty to use ${isolate(person.name)}'s own home or away from Home Assistant.`}
          value={where.presence} domains={['binary_sensor', 'person', 'device_tracker', 'input_boolean']}
          onChange={(presence) => set({ presence })} />
        <Picked label="Sleep" hint="While it reads a sleep state, they are in their bedroom."
          value={where.sleep} domains={['sensor', 'binary_sensor', 'input_select']}
          onChange={(sleep) => set({ sleep })} />
        <Field label="Sleep states" hint="Comma separated.">
          <Input size="sm" value={states} onChange={(event) => setStates(event.target.value)} />
        </Field>
        <Field label="Bedroom">
          <Select value={where.bedroom ?? ''} onChange={(event) => set({ bedroom: event.target.value || null })}>
            <option value="">No bedroom</option>
            {rooms.map((room) => <option key={room.id} value={room.id}>{room.name}</option>)}
          </Select>
        </Field>
      </div>
      <div className="flex items-center gap-sm">
        <Button size="tiny" variant="primary" onClick={() => void save()}>{t('admin.where.save', { name: person.name })}</Button>
        <Status status={status} />
      </div>
    </details>
  );
}

const TIMINGS: { key: keyof WhereSettings; label: string; hint: string }[] = [
  { key: 'dwell_seconds', label: 'Dwell (s)', hint: 'How long the watch must hold a room whose sensors see someone.' },
  { key: 'dwell_unsensed_seconds', label: 'Dwell, room without sensors (s)', hint: '' },
  { key: 'floor_dwell_seconds', label: 'Another floor, no evidence (s)', hint: 'Without stairs, an arrival or an emptied room.' },
  { key: 'transition_seconds', label: 'Stairs count for (s)', hint: 'Around when the watch moved.' },
  { key: 'face_seconds', label: 'A face counts for (s)', hint: '' },
  { key: 'arrival_seconds', label: 'Arrival window (s)', hint: '' },
  { key: 'quiet_seconds', label: 'Quiet before an arrival (s)', hint: '' },
  { key: 'empty_seconds', label: 'Room left empty (s)', hint: '' },
  { key: 'override_seconds', label: 'Watch wins anyway after (s)', hint: 'When the room they were in is empty.' },
];

function HouseSetup({ settings, onSaved }: { settings: WhereSettings; onSaved: () => void }) {
  const [draft, setDraft] = useState<WhereSettings>(settings);
  const [status, setStatus] = useState<Feedback>(null);
  // The page polls: only a *different* saved value replaces what is being typed.
  const saved = JSON.stringify(settings);
  useEffect(() => setDraft(JSON.parse(saved) as WhereSettings), [saved]);

  async function save(next: WhereSettings, message: string) {
    setStatus({ tone: 'busy', message: 'Saving…' });
    try {
      setDraft(await api.saveWhereSettings(next));
      setStatus({ tone: 'ok', message });
      onSaved();
    } catch (error) {
      setStatus({ tone: 'error', message: (error as ApiError).message });
    }
  }

  return (
    <div className="grid gap-sm" aria-label="The house's settings">
      <Check
        label="Tell Home Assistant which room each person is in"
        checked={draft.publish}
        onChange={(event) => void save({ ...draft, publish: event.target.checked },
          event.target.checked ? 'Publishing to Home Assistant.' : 'Not publishing to Home Assistant.')}
      />
      <div className="grid gap-xs" aria-label="Stairs sensors">
        <div className="flex flex-wrap gap-xs">
          {draft.transition_sources.map((entityId) => (
            <Chip key={entityId} mono tone="plain">
              {entityId}{' '}
              <button type="button" aria-label={`Remove ${entityId}`}
                onClick={() => void save({ ...draft, transition_sources: draft.transition_sources.filter((e) => e !== entityId) },
                  `${entityId} is no longer a stairs sensor.`)}>×</button>
            </Chip>
          ))}
        </div>
        <Picked label="Add a stairs (transition) sensor"
          hint="Its “on” means somebody is between floors: a stairs camera's person occupancy, a stairs motion sensor."
          value={null} domains={['binary_sensor']}
          onChange={(entityId) => {
            if (entityId && !draft.transition_sources.includes(entityId)) {
              void save({ ...draft, transition_sources: [...draft.transition_sources, entityId] },
                `${entityId} is a stairs sensor.`);
            }
          }} />
      </div>
      <details>
        <summary>Timings</summary>
        <div className="hda-fields hda-fields--pair">
          <Field label="Face score at least" hint="Frigate's running score on a face update.">
            <Input size="sm" type="number" min={0.5} max={1} step={0.01} value={draft.face_min_score}
              onChange={(event) => setDraft({ ...draft, face_min_score: Number(event.target.value) })} />
          </Field>
          {TIMINGS.map(({ key, label, hint }) => (
            <Field key={key} label={label} hint={hint || undefined}>
              <Input size="sm" type="number" min={0} value={Number(draft[key])}
                onChange={(event) => setDraft({ ...draft, [key]: Number(event.target.value) })} />
            </Field>
          ))}
          <Field label={t('admin.where.presenceDwell')} hint={t('admin.where.presenceDwell.hint')}>
            <Input size="sm" type="number" min={0} value={Number(draft.presence_dwell_seconds)}
              onChange={(event) => setDraft({ ...draft, presence_dwell_seconds: Number(event.target.value) })} />
          </Field>
        </div>
        <Button size="tiny" variant="primary" onClick={() => void save(draft, 'Timings saved.')}>Save timings</Button>
      </details>
      <Status status={status} />
    </div>
  );
}

// --- the page ----------------------------------------------------------------------

export function Where() {
  const [now, setNow] = useState<WhereNow | null>(null);
  const [timeline, setTimeline] = useState<WhereTimeline | null>(null);
  const [hours, setHours] = useState<Hours>('6');
  const [people, setPeople] = useState<PersonInfo[]>([]);
  const [rooms, setRooms] = useState<RoomInfo[]>([]);
  const [error, setError] = useState<Feedback>(null);

  const refresh = useCallback(async () => {
    try {
      setNow(await api.where());
      setError(null);
    } catch (failure) {
      setError({ tone: 'error', message: (failure as ApiError).message });
    }
  }, []);
  const refreshTimeline = useCallback(async () => {
    try {
      setTimeline(await api.whereTimeline(Number(hours)));
    } catch {
      // The page still says where everyone is; the lanes come back on the next poll.
    }
  }, [hours]);

  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => void refresh(), POLL_MS);
    return () => window.clearInterval(timer);
  }, [refresh]);
  useEffect(() => {
    void refreshTimeline();
    const timer = window.setInterval(() => void refreshTimeline(), TIMELINE_POLL_MS);
    return () => window.clearInterval(timer);
  }, [refreshTimeline]);
  useEffect(() => {
    api.listPeople().then(({ people: found }) => setPeople(found.filter((p) => p.in_ha))).catch(() => undefined);
    api.listRooms().then(({ rooms: found }) => setRooms(found)).catch(() => undefined);
  }, []);

  const roomNames = useMemo(() => new Map((now?.rooms ?? []).map((room) => [room.id, room.name])), [now]);

  return (
    <>
      <Section
        id="where"
        title="Where is everyone"
        hint="Which room each person is in: their watch (or phone) proposes a room, the room's own sensors confirm someone is there, a recognized face or bedtime settles it outright, and a move to another floor wants somebody on the stairs."
      >
        {now === null && !error ? <p className="hda-empty" data-nothing-to-do="">Loading…</p> : null}
        {now !== null && now.people.length === 0 ? (
          people.length > 0 ? (
            <EmptyState
              title="Nobody is placed yet"
              action={<Button variant="primary" onClick={() => document.getElementById('where-setup')?.scrollIntoView?.({ block: 'start' })}>Set up a person's devices</Button>}
            >
              Give a person their watch's or phone's Bluetooth area sensor below and they are placed.
            </EmptyState>
          ) : (
            <Empty nothingToDo>Nobody is placed yet. People come from Home Assistant, and none are set up there.</Empty>
          )
        ) : null}
        {now?.people.map((person) => (
          <NowCard key={person.id} person={person} now={now.now} rooms={roomNames} />
        ))}
        {now && !now.publishing && now.people.length ? (
          <p className="hda-dim hda-small m-0">Not published to Home Assistant: MQTT is not connected, or publishing is off below.</p>
        ) : null}
        <Status status={error} />
      </Section>

      {now && now.people.length ? (
        <Section
          id="where-timeline"
          title="Why"
          hint="The decided room against every source it was decided from. Hover or tap a stretch for what it said and when."
          actions={<Segmented label="How far back" value={hours} onChange={setHours}
            options={HOURS.map((value) => ({ value, label: `${value} h` }))} />}
        >
          {timeline ? <Timeline now={now} timeline={timeline} /> : <p className="hda-empty" data-nothing-to-do="">Loading…</p>}
        </Section>
      ) : null}

      <Section
        id="where-setup"
        title="Set up"
        hint="Each person's devices, and the house's stairs and timings. A room's floor and the cameras that see into it are set on Rooms."
      >
        {people.length === 0 ? <Empty nothingToDo>No people from Home Assistant yet.</Empty> : null}
        {people.map((person) => (
          <PersonSetup key={person.id} person={person} rooms={rooms}
            onSaved={(next) => {
              setPeople((current) => current.map((p) => (p.id === next.id ? { ...next, in_ha: p.in_ha } : p)));
              window.setTimeout(() => void refresh(), 500);
            }} />
        ))}
        {now ? <HouseSetup settings={now.settings} onSaved={() => void refresh()} /> : null}
      </Section>
    </>
  );
}
