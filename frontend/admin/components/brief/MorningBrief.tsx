/**
 * Household → Morning brief (ADMIN-UX-PLAN §16.1): a brief is a Homeframe
 * object. Who it is for, what it says, whether it speaks, when it starts and
 * where it goes, with the brief drawn in its device frame and the words it
 * would say now beside it.
 *
 * Every brief is in **shadow mode** for now: Homeframe decides and writes down
 * what it would have done, and Home Assistant keeps speaking. So "Run it now"
 * is here and disabled, saying why, and the shadow log sits under the words,
 * set beside Home Assistant's own briefs.
 *
 * The editor is an explicit form (Save), with the one unsaved-changes guard
 * and the Saved tick after a 2xx (§9.3).
 */

import { useCallback, useEffect, useMemo, useState } from 'react';
import { flushSync } from 'react-dom';
import { ArrowDown, ArrowLeft, ArrowUp, Plus, X } from 'lucide-react';

import { api } from '../../api';
import type { ApiError, Brief, BriefGuardKind, BriefPreview, BriefSectionId, BriefTrigger, BriefTriggerKind, PanelInfo, PersonInfo, RoomInfo, ShadowEntry } from '../../api';
import { useUnsavedGuard } from '../../hooks/useUnsavedGuard';
import { useHouseStatus } from '../../lib/houseStatus';
import { EntityPicker } from '../EntityPicker';
import { confirmDialog, promptDialog } from '../ui/confirm';
import { DevicePreview, type DeviceKind } from '../ui/DevicePreview';
import { DependencyBadge } from '../features/DependencyBadge';
import { BriefSensorNotes } from './BriefSensors';
import { BriefCommutes } from './BriefCommutes';
import { Advanced, Button, Check, Chip, EmptyState, Field, FieldGroup, Input, Note, SavedTick, Segmented, Select, Status, Switch, useSavedTick } from '../ui/ad';
import { isolate } from '../../../src/core/format.js';
import { formatLocale } from '../../../src/core/i18n.js';

type Feedback = { tone: 'busy' | 'ok' | 'error'; message: string } | null;

export const SECTION_LABEL: Record<BriefSectionId, string> = {
  weather: 'The weather',
  events: 'Their first events',
  leave_by: 'When to leave',
  doors: 'Doors left open',
  car: 'The car',
  bins: 'Bins day',
  reminders: 'Reminders',
  sleep: 'How they slept',
};
/** Sections Homeframe does not read yet: they stay silent. */
const NOT_YET = new Set<BriefSectionId>(['doors', 'car', 'bins']);

const TRIGGER_LABEL: Record<BriefTriggerKind, string> = {
  left_bedroom: 'Leaves the bedroom',
  off_charger: 'Watch or phone charger',
  awake: 'Sleep sensor says awake',
  first_motion: 'First motion in a room',
  time: 'At a time',
};

const GUARD_LABEL: Record<BriefGuardKind, { label: string; hint: string }> = {
  away: { label: 'They are away', hint: 'Reads their presence, or the sensor you pick.' },
  vacation: { label: 'The house is on vacation', hint: 'A switch that is on while you are away.' },
  guests: { label: 'Guests are staying', hint: 'A switch that is on while guests stay.' },
  asleep: { label: 'They are still asleep', hint: 'A sleep sensor that says asleep or in bed.' },
};

function windowLine(brief: Brief): string {
  const days = brief.when.days === 'workdays' ? 'on workdays' : 'every day';
  return `${brief.when.start}–${brief.when.end} ${days}`;
}

export function MorningBrief({ route, go }: { route: string[]; go: (path: string) => void }) {
  const id = route[0] === 'brief' ? route[1] : undefined;
  const [briefs, setBriefs] = useState<Brief[] | null>(null);
  const [people, setPeople] = useState<PersonInfo[]>([]);
  const [rooms, setRooms] = useState<RoomInfo[]>([]);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const [listed, persons, roomList] = await Promise.all([api.listBriefs(), api.listPeople(), api.listRooms()]);
      setBriefs(listed.briefs);
      setPeople(persons.people);
      setRooms(roomList.rooms);
      setError(null);
    } catch (cause) {
      setError((cause as ApiError).message);
    }
  }, []);
  useEffect(() => { void load(); }, [load]);

  const personSaved = useCallback((saved: PersonInfo) =>
    setPeople((all) => all.map((p) => (p.id === saved.id ? saved : p))), []);

  const nameOf = useCallback((entity: string) => people.find((p) => p.entity_id === entity)?.name
    ?? entity.split('.')[1]?.replace(/_/g, ' ').replace(/^\w/, (c) => c.toUpperCase()) ?? entity, [people]);

  if (error && !briefs) return <Status status={{ tone: 'error', message: `The briefs could not be read: ${error}` }} />;
  if (!briefs) return <Status status={{ tone: 'busy', message: 'Reading the briefs…' }} />;

  const open = id ? briefs.find((b) => b.id === id) : undefined;
  if (id && open) {
    return (
      <BriefEditor
        key={open.id}
        initial={open}
        people={people}
        rooms={rooms}
        nameOf={nameOf}
        onPersonSaved={personSaved}
        onBack={() => go('brief')}
        onSaved={(saved) => setBriefs((all) => (all ?? []).map((b) => (b.id === saved.id ? saved : b)))}
        onDeleted={() => { go('brief'); void load(); }}
      />
    );
  }
  return (
    <>
      {id ? <Note>That brief is not here any more. It may have been deleted.</Note> : null}
      <BriefList briefs={briefs} people={people} onPersonSaved={personSaved} nameOf={nameOf} onOpen={(briefId) => go(`brief/${briefId}`)} onChanged={load} />
    </>
  );
}

function ShadowNote() {
  return (
    <Note tone="accent">
      Shadow mode: Homeframe works out what it would do each morning and writes it down. Home Assistant keeps
      speaking the brief until the two agree for a week.
    </Note>
  );
}

/** Who a brief's sensors are for: its people, or everyone when it is for whoever is up. */
function peopleOf(entities: string[], people: PersonInfo[]): PersonInfo[] {
  return entities.length ? people.filter((p) => entities.includes(p.entity_id)) : people;
}

function says(brief: Brief, section: BriefSectionId): boolean {
  return brief.sections.some((s) => s.id === section && s.on);
}

function BriefList({ briefs, people, onPersonSaved, nameOf, onOpen, onChanged }: {
  briefs: Brief[];
  people: PersonInfo[];
  onPersonSaved: (person: PersonInfo) => void;
  nameOf: (entity: string) => string;
  onOpen: (id: string) => void;
  onChanged: () => Promise<void>;
}) {
  const [feedback, setFeedback] = useState<Feedback>(null);
  const [importing, setImporting] = useState(false);

  async function bringIn() {
    setImporting(true);
    setFeedback({ tone: 'busy', message: 'Reading Home Assistant’s automations…' });
    try {
      const { added, kept, people: sensors = [] } = await api.importBriefs();
      await onChanged();
      const took = sensors.flatMap((p) => [
        p.set.travel_time ? `${isolate(nameOf(p.person))}’s travel time` : null,
        p.set.sleep_duration ? `${isolate(nameOf(p.person))}’s sleep sensor` : null,
      ]).filter(Boolean);
      const also = took.length ? ` Also picked ${took.join(' and ')} as Home Assistant’s brief uses.` : '';
      setFeedback(added.length
        ? { tone: 'ok', message: `Brought in ${added.length === 1 ? 'one brief' : `${added.length} briefs`} from Home Assistant. Home Assistant still speaks them.${also}` }
        : kept.length
          ? { tone: 'ok', message: `Those briefs are already here.${also}` }
          : { tone: 'ok', message: 'No morning brief found in Home Assistant. Start one here instead.' });
    } catch (cause) {
      setFeedback({ tone: 'error', message: (cause as ApiError).message });
    } finally {
      setImporting(false);
    }
  }

  async function start() {
    const name = await promptDialog({ title: 'Name the brief', body: 'For example, Weekday mornings.', action: 'Start the brief', initial: 'Weekday mornings' });
    if (!name?.trim()) return;
    try {
      const { brief } = await api.createBrief({ name: name.trim(), people: [] });
      await onChanged();
      onOpen(brief.id);
    } catch (cause) {
      setFeedback({ tone: 'error', message: (cause as ApiError).message });
    }
  }

  return (
    <section className="hda-section hda-brief" aria-labelledby="brief-list-title">
      <h2 className="hda-h2" id="brief-list-title">Morning brief</h2>
      <DependencyBadge feature="morning_brief" />
      {briefs.length ? (
        <BriefSensorNotes
          people={peopleOf([...new Set(briefs.filter((b) => b.on).flatMap((b) => b.people))], people)}
          wants={{ travel_time: briefs.some((b) => b.on && says(b, 'leave_by')), sleep_duration: briefs.some((b) => b.on && says(b, 'sleep')) }}
          onPersonSaved={onPersonSaved}
        />
      ) : null}
      <ShadowNote />
      <Status status={feedback} />
      {briefs.length === 0 ? (
        <EmptyState
          title="No morning brief yet"
          action={(
            <>
              <Button variant="primary" onClick={() => void bringIn()} state={importing ? 'loading' : 'idle'}>Bring in from Home Assistant</Button>
              <Button variant="quiet" onClick={() => void start()}>Start a brief</Button>
            </>
          )}
        >
          Each person’s morning in a few lines: the weather, their first events, when to leave. Bring in the brief
          Home Assistant already gives, or start one here.
        </EmptyState>
      ) : (
        <>
          <ul className="hda-brief__list">
            {briefs.map((brief) => (
              <li key={brief.id}>
                <a
                  className="hda-brief__row"
                  href={`#/household/brief/${encodeURIComponent(brief.id)}`}
                  onClick={(event) => { if (event.metaKey || event.ctrlKey) return; event.preventDefault(); onOpen(brief.id); }}
                >
                  <span className="hda-brief__name" dir="auto">{brief.name}</span>
                  <span className="hda-brief__facts">
                    {brief.people.length ? `For ${brief.people.map(nameOf).join(' and ')}` : 'For whoever is up'}
                    {' · '}{windowLine(brief)}
                    {brief.speaks.on ? ' · Speaks' : ''}
                  </span>
                  <Chip tone={brief.on ? 'accent' : 'idle'}>{brief.on ? 'Shadow mode' : 'Off'}</Chip>
                </a>
              </li>
            ))}
          </ul>
          <div className="hda-row">
            <Button onClick={() => void start()}><Plus aria-hidden="true" />Start a brief</Button>
            <Button variant="quiet" onClick={() => void bringIn()} state={importing ? 'loading' : 'idle'}>Bring in from Home Assistant</Button>
          </div>
        </>
      )}
    </section>
  );
}

function BriefEditor({ initial, people, rooms, nameOf, onPersonSaved, onBack, onSaved, onDeleted }: {
  initial: Brief;
  people: PersonInfo[];
  rooms: RoomInfo[];
  nameOf: (entity: string) => string;
  onPersonSaved: (person: PersonInfo) => void;
  onBack: () => void;
  onSaved: (brief: Brief) => void;
  onDeleted: () => void;
}) {
  const [saved, setSaved] = useState(initial);
  const [draft, setDraft] = useState(initial);
  const [feedback, setFeedback] = useState<Feedback>(null);
  const [saving, setSaving] = useState(false);
  const [tick, showTick] = useSavedTick();
  const [deleting, setDeleting] = useState(false);
  const dirty = useMemo(() => !deleting && JSON.stringify(draft) !== JSON.stringify(saved), [draft, saved, deleting]);
  const missing = draft.when.triggers.some((t) => (t.kind === 'time' ? !t.at : !t.entity))
    || !draft.when.start || !draft.when.end;
  const leave = useUnsavedGuard(dirty, `the brief “${isolate(saved.name)}”`);
  const [version, setVersion] = useState(0);

  const edit = (patch: (brief: Brief) => Brief) => setDraft((current) => patch(structuredClone(current)));

  async function save() {
    setSaving(true);
    setFeedback(null);
    try {
      const { brief } = await api.saveBrief(draft);
      setSaved(brief);
      setDraft(brief);
      onSaved(brief);
      showTick();
      setVersion((v) => v + 1);
    } catch (cause) {
      const failure = cause as ApiError;
      if (failure.status === 409) {
        // Saved elsewhere since this was opened (another tab, another person).
        const reload = await confirmDialog({
          title: 'This brief was changed somewhere else',
          body: 'Load the latest version? Your changes here are dropped.',
          action: 'Load the latest',
          tone: 'default',
        });
        if (reload) {
          const latest = (await api.listBriefs()).briefs.find((b) => b.id === saved.id);
          if (latest) { setSaved(latest); setDraft(latest); onSaved(latest); setVersion((v) => v + 1); }
          setFeedback({ tone: 'ok', message: 'Loaded the latest version.' });
        } else {
          setFeedback({ tone: 'error', message: 'Not saved: this brief was changed somewhere else.' });
        }
      } else {
        setFeedback({ tone: 'error', message: failure.message });
      }
    } finally {
      setSaving(false);
    }
  }

  async function remove() {
    const ok = await confirmDialog({
      title: `Delete the brief “${isolate(saved.name)}”?`,
      body: 'Its shadow log goes with it. Home Assistant’s own brief is not touched.',
      action: 'Delete brief',
    });
    if (!ok) return;
    try {
      await api.deleteBrief(saved.id);
      flushSync(() => setDeleting(true));
      onDeleted();
    } catch (cause) {
      setFeedback({ tone: 'error', message: (cause as ApiError).message });
    }
  }

  return (
    <div className="hda-object hda-brief">
      <a className="hda-back" href="#/household/brief" onClick={(event) => { if (event.metaKey || event.ctrlKey) return; event.preventDefault(); void leave(onBack); }}>
        <ArrowLeft className="hda-flip-rtl" aria-hidden="true" />Morning brief
      </a>
      <header className="hda-objhead">
        <h2 className="hda-h1 hda-objhead__name" dir="auto">{saved.name}</h2>
        <span className="hda-objhead__status"><Chip tone={saved.on ? 'accent' : 'idle'}>{saved.on ? 'Shadow mode' : 'Off'}</Chip></span>
      </header>
      <DependencyBadge feature="morning_brief" />
      <BriefSensorNotes
        people={peopleOf(draft.people, people)}
        wants={{ travel_time: says(draft, 'leave_by'), sleep_duration: says(draft, 'sleep') }}
        onPersonSaved={onPersonSaved}
      />
      <ShadowNote />

      <div className="hda-split">
        <form className="hda-split__main" onSubmit={(event) => { event.preventDefault(); void save(); }}>
          <FieldGroup legend="The brief">
            <Field label="Name">
              <Input value={draft.name} maxLength={64} onChange={(event) => { const name = event.target.value; edit((b) => ({ ...b, name })); }} />
            </Field>
            <Field label="Brief is on" inline as="div">
              <Switch checked={draft.on} label="Brief is on" onChange={(on) => edit((b) => ({ ...b, on }))} />
            </Field>
            <Field label="Who it’s for" as="div" hint="Nobody ticked: whoever is up.">
              <div className="flex flex-wrap gap-sm">
                {people.map((person) => (
                  <Check
                    key={person.entity_id}
                    label={person.name}
                    checked={draft.people.includes(person.entity_id)}
                    onChange={(event) => {
                      const on = event.target.checked;
                      edit((b) => ({ ...b, people: on ? [...b.people, person.entity_id] : b.people.filter((p) => p !== person.entity_id) }));
                    }}
                  />
                ))}
              </div>
            </Field>
          </FieldGroup>

          <Says draft={draft} edit={edit} />
          <BriefCommutes people={peopleOf(draft.people, people)} onPersonSaved={onPersonSaved} />
          <Speaks draft={draft} edit={edit} />
          <When draft={draft} edit={edit} nameOf={nameOf} />
          <Where draft={draft} edit={edit} rooms={rooms} />

          <Advanced summary="More">
            {draft.when.follow_entity !== null || draft.source ? (
              <EntityPicker
                label="Also follows this switch in Home Assistant"
                value={draft.when.follow_entity}
                domains={['input_boolean', 'switch']}
                onChange={(entity) => edit((b) => ({ ...b, when: { ...b.when, follow_entity: entity } }))}
              />
            ) : null}
            {saved.source ? (
              <p className="hda-dim hda-small">
                Brought in from Home Assistant’s automation “<bdi>{saved.source.name ?? 'Morning brief'}</bdi>”. Home Assistant
                still runs it; nothing there was changed.
              </p>
            ) : null}
            <Button variant="danger" onClick={() => void remove()}>Delete brief</Button>
          </Advanced>

          <div className="hda-row items-center gap-sm">
            <Button type="submit" variant="primary" disabled={!dirty || missing} state={saving ? 'loading' : 'idle'}>{saving ? 'Saving…' : 'Save brief'}</Button>
            <SavedTick show={tick && !dirty} />
            {dirty && missing ? <span className="hda-dim hda-small">Pick a sensor or a time for each start, then save.</span> : null}
            <Status status={feedback} />
          </div>
        </form>

        <aside className="hda-split__aside" aria-label="Preview">
          <BriefPreviewPane brief={saved} version={version} nameOf={nameOf} />
        </aside>
      </div>
    </div>
  );
}

type Edit = (patch: (brief: Brief) => Brief) => void;

function Says({ draft, edit }: { draft: Brief; edit: Edit }) {
  const move = (index: number, by: number) => edit((b) => {
    const sections = [...b.sections];
    const [item] = sections.splice(index, 1);
    sections.splice(index + by, 0, item!);
    return { ...b, sections };
  });
  return (
    <FieldGroup legend="What it says" hint="In this order. A line is left out when there is nothing to say: rain only from a 40% chance.">
      <ol className="hda-brief__sections">
        {draft.sections.map((section, index) => (
          <li key={section.id} className="hda-brief__section">
            <Switch
              checked={section.on}
              label={SECTION_LABEL[section.id]}
              onChange={(on) => edit((b) => ({ ...b, sections: b.sections.map((s) => (s.id === section.id ? { ...s, on } : s)) }))}
            />
            <span className="hda-brief__section-name">
              {SECTION_LABEL[section.id]}
              {NOT_YET.has(section.id) ? <span className="hda-dim hda-small"> Not read yet: says nothing for now.</span> : null}
            </span>
            <Button size="sm" variant="quiet" icon disabled={index === 0} aria-label={`Move ${SECTION_LABEL[section.id]} up`} onClick={() => move(index, -1)}><ArrowUp aria-hidden="true" /></Button>
            <Button size="sm" variant="quiet" icon disabled={index === draft.sections.length - 1} aria-label={`Move ${SECTION_LABEL[section.id]} down`} onClick={() => move(index, 1)}><ArrowDown aria-hidden="true" /></Button>
          </li>
        ))}
      </ol>
    </FieldGroup>
  );
}

function Speaks({ draft, edit }: { draft: Brief; edit: Edit }) {
  return (
    <FieldGroup legend="Speaks" hint="Live, Homeframe speaks it. In shadow mode it only writes down where it would.">
      <Field label="Speak it" inline as="div">
        <Switch checked={draft.speaks.on} label="Speak it" onChange={(on) => edit((b) => ({ ...b, speaks: { ...b.speaks, on } }))} />
      </Field>
      <Field
        label="Voice"
        as="div"
        hint={draft.speaks.voice === 'short' ? 'Two or three sentences, written by your assistant from the same facts.' : 'Every line, read as written.'}
      >
        <Segmented
          label="Voice"
          value={draft.speaks.voice}
          options={[{ value: 'short', label: 'Short' }, { value: 'full', label: 'Full' }]}
          onChange={(voice) => edit((b) => ({ ...b, speaks: { ...b.speaks, voice } }))}
        />
      </Field>
    </FieldGroup>
  );
}

function triggerLine(trigger: BriefTrigger): string {
  const parts: string[] = [];
  if (trigger.hold_s) parts.push(`after ${Math.round(trigger.hold_s / 60) || 1} min`);
  if (trigger.on_days === 'workdays') parts.push('on workdays');
  if (trigger.on_days === 'days_off') parts.push('on days off');
  return parts.join(', ');
}

function When({ draft, edit, nameOf }: { draft: Brief; edit: Edit; nameOf: (entity: string) => string }) {
  const [adding, setAdding] = useState<BriefTriggerKind>('left_bedroom');
  const setWhen = (patch: Partial<Brief['when']>) => edit((b) => ({ ...b, when: { ...b.when, ...patch } }));
  const setTrigger = (index: number, patch: Partial<BriefTrigger>) =>
    edit((b) => ({ ...b, when: { ...b.when, triggers: b.when.triggers.map((t, i) => (i === index ? { ...t, ...patch } : t)) } }));
  const guard = (kind: BriefGuardKind) => draft.when.never_when.find((g) => g.kind === kind);
  return (
    <FieldGroup legend="When" hint="It starts on the first of these each morning, inside the window.">
      <div className="hda-brief__window">
        <Field label="From">
          <Input type="time" value={draft.when.start} onChange={(event) => { const start = event.target.value; setWhen({ start }); }} />
        </Field>
        <Field label="Until">
          <Input type="time" value={draft.when.end} onChange={(event) => { const end = event.target.value; setWhen({ end }); }} />
        </Field>
      </div>
      <Field label="Days" as="div">
        <Segmented
          label="Days"
          value={draft.when.days}
          options={[{ value: 'workdays', label: 'Workdays' }, { value: 'every_day', label: 'Every day' }]}
          onChange={(days) => setWhen({ days })}
        />
      </Field>
      <EntityPicker
        label="Works today (none: Monday to Friday)"
        value={draft.when.workday_entity}
        domains={['binary_sensor', 'sensor', 'input_boolean', 'calendar']}
        onChange={(workday_entity) => setWhen({ workday_entity })}
      />
      <Check label="Once a day" checked={draft.when.once_a_day} onChange={(event) => setWhen({ once_a_day: event.target.checked })} />

      <h3 className="hda-h3">Starts when</h3>
      <ul className="hda-brief__triggers">
        {draft.when.triggers.map((trigger, index) => (
          <li key={`${index}-${trigger.kind}-${trigger.entity ?? trigger.at ?? ''}`} className="hda-brief__trigger">
            <span className="hda-brief__trigger-kind">
              {TRIGGER_LABEL[trigger.kind]}
              {trigger.person && draft.people.length > 1 ? ` (${nameOf(trigger.person)})` : ''}
              {triggerLine(trigger) ? <span className="hda-dim hda-small"> {triggerLine(trigger)}</span> : null}
            </span>
            {trigger.kind === 'time' ? (
              <Field label="At">
                <Input type="time" value={trigger.at ?? ''} onChange={(event) => { const at = event.target.value; setTrigger(index, { at }); }} />
              </Field>
            ) : (
              <EntityPicker label="Sensor" allowClear={false} value={trigger.entity} onChange={(entity) => setTrigger(index, { entity })} />
            )}
            <Button
              size="sm"
              variant="quiet"
              icon
              aria-label={`Remove “${TRIGGER_LABEL[trigger.kind]}”`}
              onClick={() => edit((b) => ({ ...b, when: { ...b.when, triggers: b.when.triggers.filter((_, i) => i !== index) } }))}
            >
              <X aria-hidden="true" />
            </Button>
          </li>
        ))}
      </ul>
      <div className="hda-brief__add">
        <Field label="Add a start">
          <Select value={adding} onChange={(event) => setAdding(event.target.value as BriefTriggerKind)}>
            {(Object.keys(TRIGGER_LABEL) as BriefTriggerKind[]).map((kind) => <option key={kind} value={kind}>{TRIGGER_LABEL[kind]}</option>)}
          </Select>
        </Field>
        <Button
          onClick={() => edit((b) => ({
            ...b,
            when: {
              ...b.when,
              triggers: [...b.when.triggers, {
                kind: adding, entity: null, from_states: adding === 'left_bedroom' ? ['Bedroom'] : [],
                to_states: adding === 'awake' ? ['awake'] : adding === 'first_motion' || adding === 'off_charger' ? ['on'] : [],
                hold_s: 0, at: adding === 'time' ? b.when.start : null, person: null, on_days: 'any',
              }],
            },
          }))}
        >
          <Plus aria-hidden="true" />Add
        </Button>
      </div>

      <h3 className="hda-h3">Never when</h3>
      {(Object.keys(GUARD_LABEL) as BriefGuardKind[]).map((kind) => {
        const current = guard(kind);
        return (
          <div key={kind} className="hda-brief__guard">
            <Check
              label={GUARD_LABEL[kind].label}
              checked={!!current}
              onChange={(event) => {
                const on = event.target.checked;
                setWhen({ never_when: on ? [...draft.when.never_when, { kind, entity: null }] : draft.when.never_when.filter((g) => g.kind !== kind) });
              }}
            />
            {current ? (
              <EntityPicker
                label={GUARD_LABEL[kind].hint}
                value={current.entity}
                onChange={(entity) => setWhen({ never_when: draft.when.never_when.map((g) => (g.kind === kind ? { ...g, entity } : g)) })}
              />
            ) : null}
          </div>
        );
      })}
    </FieldGroup>
  );
}

function RoomChecks({ rooms, value, onChange, label }: { rooms: RoomInfo[]; value: string[]; onChange: (next: string[]) => void; label: string }) {
  return (
    <div className="flex flex-wrap gap-sm" role="group" aria-label={label}>
      {rooms.map((room) => (
        <Check
          key={room.id}
          label={room.name}
          checked={value.includes(room.id)}
          onChange={(event) => onChange(event.target.checked ? [...value, room.id] : value.filter((r) => r !== room.id))}
        />
      ))}
    </div>
  );
}

/** A room that now has a speaker speaks in its own; a room no longer a speaker room is no target. */
function keepSpeakFor(speakFor: Record<string, string>, speakers: string[]): Record<string, string> {
  if (!speakers.length) return {};
  return Object.fromEntries(Object.entries(speakFor).filter(([room, target]) => !speakers.includes(room) && speakers.includes(target)));
}

/** Rooms without a speaker of their own, each speaking in one that has one
 * (Home Assistant's "living room speaks in the kitchen"). Only when the brief
 * names its speaker rooms: with none named, every room is a speaker room. */
function SpeaksFor({ draft, rooms, onChange }: { draft: Brief; rooms: RoomInfo[]; onChange: (next: Record<string, string>) => void }) {
  const speakers = draft.where.speaker_rooms;
  if (!speakers.length) return null;
  const nameOf = (id: string) => rooms.find((room) => room.id === id)?.name ?? id.replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase());
  const without = [
    ...rooms.map((room) => room.id).filter((id) => !speakers.includes(id)),
    ...Object.keys(draft.where.speak_for).filter((id) => !rooms.some((room) => room.id === id) && !speakers.includes(id)),
  ];
  if (!without.length) return null;
  const set = (room: string, target: string) => {
    const next = { ...draft.where.speak_for };
    if (target) next[room] = target;
    else delete next[room];
    onChange(next);
  };
  return (
    <Field label="Rooms without a speaker" as="div" hint="Someone in one of these rooms hears it in the room you pick. No room picked: the next place they might be, then the “Otherwise in” room.">
      <div className="grid gap-sm sm:grid-cols-2">
        {without.map((room) => (
          <Field key={room} label={nameOf(room)}>
            <Select value={draft.where.speak_for[room] ?? ''} onChange={(event) => set(room, event.target.value)}>
              <option value="">No room picked</option>
              {speakers.map((id) => <option key={id} value={id}>{nameOf(id)}</option>)}
            </Select>
          </Field>
        ))}
      </div>
    </Field>
  );
}

function Where({ draft, edit, rooms }: { draft: Brief; edit: Edit; rooms: RoomInfo[] }) {
  const setWhere = (patch: Partial<Brief['where']>) => edit((b) => ({ ...b, where: { ...b.where, ...patch } }));
  return (
    <FieldGroup legend="Where">
      <Check label="On the screens in their room" checked={draft.where.screens} onChange={(event) => setWhere({ screens: event.target.checked })} />
      {draft.where.screens ? (
        <Field label="Only in these rooms" as="div" hint="Nothing ticked: the room they are in.">
          <RoomChecks rooms={rooms} label="Only in these rooms" value={draft.where.screen_rooms} onChange={(screen_rooms) => setWhere({ screen_rooms })} />
        </Field>
      ) : null}
      <Check
        label="Turn the TV on there"
        checked={draft.where.tv_minutes !== null}
        onChange={(event) => setWhere({ tv_minutes: event.target.checked ? 120 : null })}
      />
      {draft.where.tv_minutes !== null ? (
        <Field label="Keep it on for (minutes)" className="max-w-48">
          <Input type="number" min={5} max={480} value={draft.where.tv_minutes} onChange={(event) => setWhere({ tv_minutes: Number(event.target.value) || 5 })} />
        </Field>
      ) : null}
      <Check label="Say it on a speaker" checked={draft.where.speakers} onChange={(event) => setWhere({ speakers: event.target.checked })} />
      {draft.where.speakers ? (
        <>
          <Field label="Rooms with a speaker" as="div" hint="Their room when it is one of these. Nothing ticked: any room.">
            <RoomChecks rooms={rooms} label="Rooms with a speaker" value={draft.where.speaker_rooms} onChange={(speaker_rooms) => setWhere({ speaker_rooms, speak_for: keepSpeakFor(draft.where.speak_for, speaker_rooms) })} />
          </Field>
          <SpeaksFor draft={draft} rooms={rooms} onChange={(speak_for) => setWhere({ speak_for })} />
          <Field label="Otherwise in">
            <Select value={draft.where.default_room ?? ''} onChange={(event) => setWhere({ default_room: event.target.value || null })}>
              <option value="">Nowhere</option>
              {rooms.map((room) => <option key={room.id} value={room.id}>{room.name}</option>)}
            </Select>
          </Field>
          {draft.where.room_from.length ? (
            <p className="hda-fieldset__hint" title={draft.where.room_from.map((s) => s.entity).join(', ')}>
              Where they are comes from the same {draft.where.room_from.length === 1 ? 'sensor' : `${draft.where.room_from.length} sensors`} as Home Assistant’s brief, in the same order.
            </p>
          ) : null}
        </>
      ) : null}
      <Check label="Send it to their phone" checked={draft.where.phones} onChange={(event) => setWhere({ phones: event.target.checked })} />
    </FieldGroup>
  );
}

const DEVICE_OF: Record<string, DeviceKind> = { wall: 'wall', tablet: 'tablet', browser: 'browser', phone: 'phone' };

function when(at: string): string {
  const date = new Date(at);
  if (Number.isNaN(date.getTime())) return '';
  return date.toLocaleString(formatLocale(), { weekday: 'short', hour: 'numeric', minute: '2-digit' });
}

function BriefPreviewPane({ brief, version, nameOf }: { brief: Brief; version: number; nameOf: (entity: string) => string }) {
  const house = useHouseStatus();
  const [panels, setPanels] = useState<PanelInfo[]>([]);
  const [roomBoards, setRoomBoards] = useState<Record<string, string | null>>({});
  const [screenId, setScreenId] = useState<string>('');
  const [person, setPerson] = useState<string | null>(brief.people[0] ?? null);
  const [voice, setVoice] = useState<'short' | 'full'>(brief.speaks.voice);
  const [preview, setPreview] = useState<BriefPreview | null>(null);
  const [shadow, setShadow] = useState<{ entries: ShadowEntry[]; summary: { mornings: number; matched: number } } | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  // A save can change who it is for and its voice: follow it.
  useEffect(() => {
    setPerson((current) => (current && brief.people.includes(current) ? current : brief.people[0] ?? null));
  }, [brief.people]);
  useEffect(() => { setVoice(brief.speaks.voice); }, [brief.speaks.voice]);

  useEffect(() => {
    void Promise.all([api.listPanels(), api.listRooms()]).then(([listed, roomList]) => {
      setPanels(listed.panels);
      setRoomBoards(Object.fromEntries(roomList.rooms.map((room) => [room.id, room.board_id ?? null])));
    }).catch(() => undefined);
  }, []);

  useEffect(() => {
    let cancelled = false;
    Promise.all([api.briefPreview(brief.id, person), api.briefShadow(brief.id)])
      .then(([words, log]) => { if (!cancelled) { setPreview(words); setShadow(log); setProblem(null); } })
      .catch((cause) => { if (!cancelled) setProblem((cause as ApiError).message); });
    return () => { cancelled = true; };
  }, [brief.id, person, version]);

  const kinds = Object.fromEntries((house?.screens ?? []).map((s) => [s.id, s.kind]));
  const choices = panels.filter((panel) => (panel.dashboard_id ?? roomBoards[panel.room_id ?? '']) && DEVICE_OF[kinds[panel.id] ?? 'wall']);
  const inRoom = choices.find((panel) => brief.where.screen_rooms.includes(panel.room_id ?? ''));
  const shown = choices.find((panel) => panel.id === screenId) ?? inRoom ?? choices[0];
  const board = shown ? (shown.dashboard_id ?? roomBoards[shown.room_id ?? ''] ?? null) : null;

  return (
    <div className="hda-brief__preview">
      {choices.length ? (
        <>
          <Field label="Show it on">
            <Select value={shown?.id ?? ''} onChange={(event) => setScreenId(event.target.value)}>
              {choices.map((panel) => <option key={panel.id} value={panel.id}>{panel.name}</option>)}
            </Select>
          </Field>
          <DevicePreview
            key={version}
            boardId={board}
            kind={DEVICE_OF[kinds[shown?.id ?? ''] ?? 'wall'] ?? 'wall'}
            title={`${shown ? isolate(shown.name) : 'A screen'}, showing ${person ? `${isolate(nameOf(person))}’s` : 'the house’s'} morning brief`}
            query={{ morning: '1', ...(person ? { person } : {}) }}
          />
          <p className="hda-dim hda-small">The morning as this screen shows it today. What it says and in what order apply to the spoken words below.</p>
        </>
      ) : (
        <p className="hda-dim hda-small">Add a screen with a board to see the brief on it here.</p>
      )}
      {brief.people.length > 1 ? (
        <Field label="Whose" as="div">
          <Segmented label="Whose" value={person ?? ''} options={brief.people.map((p) => ({ value: p, label: nameOf(p) }))} onChange={(p) => setPerson(p)} />
        </Field>
      ) : null}

      <h3 className="hda-h3">What it would say now</h3>
      <Segmented label="Voice" value={voice} options={[{ value: 'short', label: 'Short' }, { value: 'full', label: 'Full' }]} onChange={setVoice} />
      {problem ? <Status status={{ tone: 'error', message: problem }} /> : null}
      {preview ? (
        <>
          <blockquote className="hda-brief__words">{preview.words[voice]}</blockquote>
          {voice === 'short' ? <p className="hda-dim hda-small">Live, your assistant writes these facts as two or three sentences.</p> : null}
          <p className="hda-brief__now">{preview.now.sentence}</p>
        </>
      ) : !problem ? <Status status={{ tone: 'busy', message: 'Reading the house…' }} /> : null}
      <div className="hda-row">
        <Button aria-disabled="true" aria-describedby="brief-run-why" onClick={() => undefined}>Run it now</Button>
      </div>
      <p className="hda-dim hda-small" id="brief-run-why">Run it now comes when Homeframe takes over speaking. For now Home Assistant speaks the brief.</p>

      <h3 className="hda-h3">Shadow log</h3>
      {shadow ? (
        shadow.entries.length ? (
          <>
            <p className="hda-brief__summary">
              {shadow.summary.mornings
                ? `Matched Home Assistant on ${shadow.summary.matched} of ${shadow.summary.mornings} ${shadow.summary.mornings === 1 ? 'morning' : 'mornings'}.`
                : 'No briefs yet from either side.'}
            </p>
            <ol className="hda-brief__log">
              {shadow.entries.slice(0, 12).map((entry, index) => (
                <li key={`${entry.at}-${index}`} data-kind={entry.kind}>
                  <time dateTime={entry.at}>{when(entry.at)}</time>
                  <span>{entry.sentence}</span>
                </li>
              ))}
            </ol>
          </>
        ) : (
          <p className="hda-empty" data-nothing-to-do="">Nothing yet. A line appears the next time one of its mornings starts.</p>
        )
      ) : null}
    </div>
  );
}
