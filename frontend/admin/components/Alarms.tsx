/**
 * Alarms (backend alarms/): the house's alarm clocks, set here or on a
 * bedside screen. Under Rooms & people beside Chores: an alarm is somebody's
 * (it is skipped when they are away) and it rings in a room's screens.
 *
 * One table: when, which days, who for, where it rings, the next ring (the
 * server's `upcoming`, after skip rules) and its state — off, skipping the
 * next, ringing or snoozed, with Snooze and Dismiss right on a ringing row.
 * The form opens under the table; the occasional actions sit behind More.
 * The state is fetched again every few seconds, so a ring shows up here.
 *
 * Below the table, what bedside screens set alarms from (Defaults) and the
 * sound library they ring with (Sounds): the settings a bedside's own sheet
 * used to carry, kept here so the screen only asks for the time.
 */

import { useCallback, useEffect, useMemo, useState } from 'react';

import { api, ApiError } from '../api';
import { alarmsApi, type Alarm, type AlarmDefaults as Defaults, type AlarmFields, type AlarmsState, type SoundInfo } from '../api/alarms';
import { AlarmDefaults } from './alarms/AlarmDefaults';
import { AlarmForm, type Choice, daysWords, fieldsOf, newAlarm, timeWords } from './alarms/AlarmForm';
import { AlarmSounds } from './alarms/AlarmSounds';
import { soundName } from './alarms/fields';
import { RowMenu } from './RowMenu';
import { Section } from './Shell';
import { Button, Chip, Empty, EmptyState, Status, Table } from './ui/ad';
import { confirmDialog } from './ui/confirm';
import { isolate } from '../../src/core/format.js';
import { formatLocale, t } from '../../src/core/i18n.js';

type Feedback = { tone: 'ok' | 'error' | 'busy'; message: string } | null;

/** How often the page asks again: often enough that a ring is seen, rarely enough to be free. */
export const POLL_MS = 15_000;

/** "Tue 6:30 AM" for an epoch-ms instant. */
export function whenWords(at: number): string {
  const date = new Date(at);
  return `${date.toLocaleDateString(formatLocale(), { weekday: 'short' })} ${date.toLocaleTimeString(formatLocale(), { hour: 'numeric', minute: '2-digit' })}`;
}

/** "Birdsong", or "Birdsong, Piano in turn" for sounds taken in turn. */
function soundsWords(library: SoundInfo[], alarm: Alarm): string {
  const turns = alarm.sounds ?? [];
  if (turns.length > 1) return `${turns.map((id) => soundName(library, id)).join(', ')} in turn`;
  return soundName(library, turns[0] ?? alarm.sound);
}

function alarmName(alarm: Alarm): string {
  return [timeWords(alarm.time), alarm.label].filter(Boolean).join(' · ');
}

export function Alarms() {
  const [state, setState] = useState<AlarmsState | null>(null);
  const [panels, setPanels] = useState<Choice[]>([]);
  const [people, setPeople] = useState<Choice[]>([]);
  const [status, setStatus] = useState<Feedback>(null);
  /** The alarm being edited: its id, 'new', or none. */
  const [editing, setEditing] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [sounds, setSounds] = useState<SoundInfo[]>([]);
  const [soundsLoaded, setSoundsLoaded] = useState(false);
  const [defaults, setDefaults] = useState<Defaults | null>(null);

  const fail = (error: unknown) => setStatus({ tone: 'error', message: (error as ApiError).message });

  const refresh = useCallback(async () => {
    try {
      setState(await alarmsApi.alarms());
    } catch (error) {
      setState((current) => current ?? { now: Date.now(), revision: 0, alarms: [], upcoming: [], ringing: [] });
      fail(error);
    }
  }, []);

  const loadSounds = useCallback(async () => {
    try {
      setSounds((await alarmsApi.alarmSounds()).sounds);
    } catch (error) {
      fail(error);
    } finally {
      setSoundsLoaded(true);
    }
  }, []);

  useEffect(() => {
    void refresh();
    void loadSounds();
    alarmsApi.alarmDefaults().then(setDefaults).catch(fail);
    api.listPanels().then((r) => setPanels(r.panels.map((p) => ({ id: p.id, name: p.name || p.id })))).catch(() => {});
    api.listPeople().then((r) => setPeople(r.people.map((p) => ({ id: p.id, name: p.name || p.id })))).catch(() => {});
    const timer = setInterval(() => void refresh(), POLL_MS);
    return () => clearInterval(timer);
  }, [refresh, loadSounds]);

  const panelNames = useMemo(() => new Map(panels.map((p) => [p.id, p.name])), [panels]);
  const personNames = useMemo(() => new Map(people.map((p) => [p.id, p.name])), [people]);

  /** Run a call whose answer is the whole state, and paint from it. */
  async function act(call: () => Promise<AlarmsState>, done?: string): Promise<boolean> {
    try {
      setState(await call());
      if (done) setStatus({ tone: 'ok', message: done });
      return true;
    } catch (error) {
      fail(error);
      return false;
    }
  }

  async function save(fields: AlarmFields) {
    setSaving(true);
    const id = editing;
    const ok = await act(
      () => (id && id !== 'new' ? alarmsApi.updateAlarm(id, fields) : alarmsApi.createAlarm(fields)),
      `Saved the ${timeWords(fields.time)} alarm.`,
    );
    setSaving(false);
    if (ok) setEditing(null);
  }

  async function remove(alarm: Alarm) {
    if (!(await confirmDialog({ title: `Delete the ${alarmName(alarm)} alarm?`, body: 'It stops ringing on every screen.', action: 'Delete' }))) return;
    if (await act(() => alarmsApi.deleteAlarm(alarm.id), `Deleted the ${alarmName(alarm)} alarm.`) && editing === alarm.id) setEditing(null);
  }

  if (state === null) return <Section id="alarms" title="Alarms"><p className="hda-empty" data-nothing-to-do="">Loading…</p></Section>;

  const ringOf = (id: string) => state.ringing.find((r) => r.alarm_id === id);
  const nextOf = (id: string) => state.upcoming.find((u) => u.alarm_id === id);
  const editingAlarm = editing && editing !== 'new' ? state.alarms.find((a) => a.id === editing) : undefined;
  const initial = editingAlarm ? fieldsOf(editingAlarm) : newAlarm(defaults, panels);

  async function saveDefaults(next: Defaults): Promise<Defaults> {
    const saved = await alarmsApi.saveAlarmDefaults(next);
    setDefaults(saved);
    return saved;
  }

  return (
    <>
      <Section id="alarms" title="Alarms"
        hint="Alarm clocks for the bedside screens: set here or on the screen itself, silenced from either. An alarm for somebody is skipped while they are away."
        actions={<Button onClick={() => setEditing('new')}>Add an alarm</Button>}>
        {state.alarms.length === 0 ? <EmptyState
            title="No alarms yet"
            action={<Button variant="primary" onClick={() => setEditing('new')}>Add an alarm</Button>}
          >
            An alarm rings on the bedside screens you pick, and is skipped while its person is away.
          </EmptyState> : (
          <Table>
            <thead><tr>
              <th scope="col">Alarm</th><th scope="col">Repeats</th><th scope="col">For</th><th scope="col">Rings on</th>
              <th scope="col">Sound</th><th scope="col">Next</th><th scope="col"><span className="hda-sr-only">Actions</span></th>
            </tr></thead>
            <tbody>
              {state.alarms.map((alarm) => {
                const ring = ringOf(alarm.id);
                // Snoozed while it has a time to ring again; the server clears it when it does.
                const snoozedUntil = ring?.snoozed_until ?? null;
                const snoozed = snoozedUntil !== null;
                const next = nextOf(alarm.id);
                const name = alarmName(alarm);
                return (
                  <tr key={alarm.id}>
                    <td>
                      <span className="hda-table__name">{timeWords(alarm.time)}</span>
                      {alarm.label ? <> <bdi>{alarm.label}</bdi></> : null}
                      {' '}
                      {ring && !snoozed ? <Chip tone="alert">ringing</Chip> : null}
                      {snoozedUntil !== null ? <Chip tone="warn">{t('admin.alarms.snoozedUntil', { time: new Date(snoozedUntil).toLocaleTimeString(formatLocale(), { hour: 'numeric', minute: '2-digit' }) })}</Chip> : null}
                      {!alarm.enabled ? <Chip tone="idle">off</Chip> : null}
                      {alarm.enabled && alarm.skip_next ? <Chip tone="accent">skipping next</Chip> : null}
                    </td>
                    <td>{daysWords(alarm.days)}</td>
                    <td dir="auto">{alarm.person ? personNames.get(alarm.person) ?? alarm.person : 'Anybody'}</td>
                    <td>{alarm.panels.map((id) => isolate(panelNames.get(id) ?? id)).join(', ')}</td>
                    <td>{soundsWords(sounds, alarm)}</td>
                    <td>{next ? whenWords(next.at) : '—'}</td>
                    <td><div className="hda-table__actions">
                      {ring && !snoozed ? (
                        <Button size="tiny" variant="primary" onClick={() => void act(() => alarmsApi.snoozeAlarm(alarm.id), `Snoozed ${name}.`)}>Snooze</Button>
                      ) : null}
                      {ring ? (
                        <Button size="tiny" onClick={() => void act(() => alarmsApi.dismissAlarm(alarm.id), `Dismissed ${name}.`)}>Dismiss</Button>
                      ) : null}
                      <Button size="tiny" onClick={() => setEditing(alarm.id)}>Edit</Button>
                      <RowMenu name={name} actions={[
                        { label: alarm.enabled ? 'Turn off' : 'Turn on', onSelect: () => void act(() => alarmsApi.updateAlarm(alarm.id, { enabled: !alarm.enabled })) },
                        { label: alarm.skip_next ? 'Don’t skip the next one' : 'Skip the next one', disabled: !alarm.enabled, onSelect: () => void act(() => alarmsApi.toggleSkipNext(alarm.id)) },
                        { label: 'Delete', danger: true, onSelect: () => void remove(alarm) },
                      ]} />
                    </div></td>
                  </tr>
                );
              })}
            </tbody>
          </Table>
        )}
        {editing ? (
          <AlarmForm key={editing} initial={initial} isNew={editing === 'new'} panels={panels} people={people} sounds={sounds} saving={saving}
            onSave={(fields) => void save(fields)} onCancel={() => setEditing(null)} />
        ) : null}
        <Status status={status} />
      </Section>
      <AlarmDefaults defaults={defaults} sounds={sounds} panels={panels} people={people} onSave={saveDefaults} />
      <AlarmSounds sounds={sounds} loaded={soundsLoaded} onChanged={loadSounds} />
    </>
  );
}
