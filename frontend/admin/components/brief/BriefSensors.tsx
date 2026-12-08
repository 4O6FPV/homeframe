/**
 * The morning brief's notes about each person's own sensors (backend
 * models/person.py `PersonBrief`): the drive time that says when to leave and
 * the sleep sensor that says how long they slept.
 *
 * Honest about what is there: "Add a travel-time sensor" only when Home
 * Assistant has none at all; when it has some and a person has none picked,
 * "Pick Sam's travel time sensor" with the ones found, one tap to use. A sensor
 * already picked says nothing. What the brief cannot work without is still
 * `DependencyBadge`'s, which leaves optional extras like these two out.
 */

import { useEffect, useState } from 'react';

import { api } from '../../api';
import type { ApiError, PersonInfo, PersonBrief } from '../../api';
import type { EntityInfo } from '../../types';
import { Button, Note } from '../ui/ad';
import { isolate } from '../../../src/core/format.js';
import { t } from '../../../src/core/i18n.js';

const TIME_UNITS = new Set(['min', 'h', 's', 'ms', 'd']);
const NOT_TRAVEL = /leave_by|until_leave|arrival/;
const SLEEP_STAGE = /(rem|deep|core|light|awake)_sleep|sleep_(rem|deep|core|light|stage)/;

type Kind = 'travel_time' | 'sleep_duration';
const EMPTY: PersonBrief = { travel_time: null, sleep_duration: null, everywhere: false };

function slug(entity: EntityInfo): string {
  return `${entity.entity_id.split('.')[1] ?? ''} ${entity.name.toLowerCase().replace(/\s+/g, '_')}`;
}

function timed(entity: EntityInfo): boolean {
  return entity.device_class === 'duration' || TIME_UNITS.has(entity.unit_of_measurement ?? '');
}

/** A drive time: a sensor named for travel time, in minutes when it says. */
export function isTravelSensor(entity: EntityInfo): boolean {
  const unit = entity.unit_of_measurement;
  if (entity.domain !== 'sensor' || (unit && !TIME_UNITS.has(unit))) return false;
  const text = slug(entity);
  return !NOT_TRAVEL.test(entity.entity_id) && /travel_time|commute|drive_time/.test(text);
}

/** How long somebody slept: a sleep sensor that is a length, not a stage or asleep/awake. */
export function isSleepSensor(entity: EntityInfo): boolean {
  const unit = entity.unit_of_measurement;
  if (entity.domain !== 'sensor' || (unit && !TIME_UNITS.has(unit))) return false;
  const text = slug(entity);
  return /sleep|slept/.test(text) && !SLEEP_STAGE.test(text) && (timed(entity) || /duration/.test(text));
}

function firstName(person: PersonInfo): string {
  return person.name.split(' ')[0] || person.name;
}

/** The ones that name this person first. */
function forPerson(found: EntityInfo[], person: PersonInfo): EntityInfo[] {
  const name = firstName(person).toLowerCase();
  const id = person.entity_id.split('.')[1] ?? '';
  const mine = (e: EntityInfo) => e.name.toLowerCase().includes(name) || (id !== '' && e.entity_id.includes(id));
  return [...found.filter(mine), ...found.filter((e) => !mine(e))];
}

function possessive(name: string): string {
  return /s$/i.test(name) ? `${isolate(name)}’` : `${isolate(name)}’s`;
}

const WORDS: Record<Kind, { none: string; pick: (name: string) => string; saved: (name: string, sensor: string) => string }> = {
  travel_time: {
    none: 'Add a travel-time sensor in Home Assistant (Waze or Google Maps travel time) so the brief can say when to leave.',
    pick: (name) => `Pick ${possessive(name)} travel time sensor so the brief can say when to leave.`,
    saved: (name, sensor) => `${possessive(name)} brief says when to leave, from ${sensor}.`,
  },
  sleep_duration: {
    none: 'Add a sleep sensor in Home Assistant (from a phone or watch) so the brief can say how long each person slept.',
    pick: (name) => `Pick ${possessive(name)} sleep sensor so the brief can say how long they slept.`,
    saved: (name, sensor) => `${possessive(name)} brief says how long they slept, from ${sensor}.`,
  },
};

async function find(kind: Kind): Promise<EntityInfo[]> {
  const words = kind === 'travel_time' ? ['travel_time', 'commute'] : ['sleep', 'slept'];
  const test = kind === 'travel_time' ? isTravelSensor : isSleepSensor;
  const lists = await Promise.all(words.map((q) => api.searchEntities({ q, domain: ['sensor'], limit: 50 })
    .then((r) => r.entities, () => [] as EntityInfo[])));
  const seen = new Map<string, EntityInfo>();
  for (const entity of lists.flat()) if (test(entity) && !seen.has(entity.entity_id)) seen.set(entity.entity_id, entity);
  return [...seen.values()];
}

/**
 * One note per person missing a sensor the brief would read, with the sensors
 * Home Assistant has; one note for the house when it has none.
 */
export function BriefSensorNotes({ people, wants, onPersonSaved }: {
  /** The people the brief is for. */
  people: PersonInfo[];
  wants: { travel_time: boolean; sleep_duration: boolean };
  onPersonSaved: (person: PersonInfo) => void;
}) {
  const kinds = (['travel_time', 'sleep_duration'] as const).filter((kind) => wants[kind]);
  const missing = (kind: Kind) => people.filter((p) => p.entity_id.startsWith('person.') && !(p.brief ?? EMPTY)[kind]);
  const needed = kinds.filter((kind) => missing(kind).length > 0);
  const [found, setFound] = useState<Partial<Record<Kind, EntityInfo[]>>>({});
  const [message, setMessage] = useState<{ tone: 'ok' | 'alert'; text: string } | null>(null);
  const key = needed.join(',');

  useEffect(() => {
    let live = true;
    for (const kind of key ? key.split(',') as Kind[] : []) {
      void find(kind).then((list) => { if (live) setFound((all) => ({ ...all, [kind]: list })); });
    }
    return () => { live = false; };
  }, [key]);

  async function use(person: PersonInfo, kind: Kind, sensor: EntityInfo) {
    try {
      const saved = await api.updatePerson(
        person.id, { brief: { ...(person.brief ?? EMPTY), [kind]: sensor.entity_id }, entity_id: person.entity_id }, person.revision,
      );
      onPersonSaved(saved);
      setMessage({ tone: 'ok', text: WORDS[kind].saved(firstName(person), sensor.name || sensor.entity_id) });
    } catch (error) {
      setMessage({ tone: 'alert', text: (error as ApiError).message });
    }
  }

  const notes = needed.flatMap((kind) => {
    const list = found[kind];
    if (!list) return []; // still looking: say nothing rather than something wrong
    if (list.length === 0) return [<Note key={kind}><span data-brief-sensor={kind}>{WORDS[kind].none}</span></Note>];
    return missing(kind).map((person) => (
      <Note key={`${kind}-${person.entity_id}`}>
        <span data-brief-sensor={kind}>
          {WORDS[kind].pick(firstName(person))}{' '}
          <span className="hda-brief__sensor-options">
            {forPerson(list, person).slice(0, 4).map((sensor) => (
              <Button key={sensor.entity_id} size="sm" variant="quiet" onClick={() => void use(person, kind, sensor)}>
                {t('admin.brief.useSensor', { name: sensor.name || sensor.entity_id })}
              </Button>
            ))}
          </span>
        </span>
      </Note>
    ));
  });
  if (!notes.length && !message) return null;
  return (
    <>
      {notes}
      {message ? <Note tone={message.tone}>{message.text}</Note> : null}
    </>
  );
}
