/**
 * Chores & rewards (backend chores/): the family's job chart, set up here and
 * ticked off on the walls and phones (house menu → Chores).
 *
 * Top to bottom: who is on the chart and their points (with kid profiles for
 * children Home Assistant does not know), the chores, the routines, the
 * rewards, and the last of the ledger — every point earned or spent, and the
 * grown-up who approved it. Each list is a table; a row's edit opens its form
 * under the table, its occasional actions sit behind More.
 */

import { goTo } from '../lib/utils';
import { useCallback, useEffect, useMemo, useState } from 'react';

import { ApiError } from '../api';
import {
  choresApi, type Chore, type ChoreKind, type ChoreSetup, type LedgerEntry, type Reward, type Routine,
} from '../api/chores';
import { ChoreForm, RewardForm, RoutineForm, scheduleWords, windowWords } from './chores/ChoreForms';
import { AddRow } from './NamedRow';
import { RowMenu } from './RowMenu';
import { Section } from './Shell';
import { Button, Chip, Empty, EmptyState, Field, Input, Status, Table } from './ui/ad';
import { confirmDialog } from './ui/confirm';
import { isolate } from '../../src/core/format.js';
import { formatLocale } from '../../src/core/i18n.js';

type Feedback = { tone: 'ok' | 'error' | 'busy'; message: string } | null;
type Editing = { kind: ChoreKind; id: string | null } | null;

const blankSchedule = { kind: 'daily' as const, days: [], date: null };
const blankWindow = { start: null, end: null };

const KIND_WORD: Record<ChoreKind, string> = { chores: 'chore', routines: 'routine', rewards: 'reward' };

/** The save call for a kind of item. Each kind's own shape is checked by its form. */
function saverFor<T>(kind: ChoreKind): (body: T) => Promise<T> {
  const savers = { chores: choresApi.saveChore, routines: choresApi.saveRoutine, rewards: choresApi.saveReward };
  return savers[kind] as unknown as (body: T) => Promise<T>;
}

function signed(points: number): string {
  return points > 0 ? `+${points}` : String(points);
}

export function Chores() {
  const [setup, setSetup] = useState<ChoreSetup | null>(null);
  const [ledger, setLedger] = useState<LedgerEntry[]>([]);
  const [status, setStatus] = useState<Feedback>(null);
  const [editing, setEditing] = useState<Editing>(null);
  const [saving, setSaving] = useState(false);
  const [kidName, setKidName] = useState('');
  const [adjusting, setAdjusting] = useState<{ person: string; points: string; note: string } | null>(null);

  const refresh = useCallback(async () => {
    try {
      const [next, recent] = await Promise.all([choresApi.choreSetup(), choresApi.ledger()]);
      setSetup(next);
      setLedger(recent.entries);
    } catch (error) {
      setSetup((current) => current ?? { chores: [], routines: [], rewards: [], people: [] });
      setStatus({ tone: 'error', message: (error as ApiError).message });
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const names = useMemo(() => new Map((setup?.people ?? []).map((p) => [p.id, p.name])), [setup]);
  const nameOf = (id: string) => names.get(id) ?? id;

  async function save<T extends { id: string; name: string }>(kind: ChoreKind, item: T, isNew: boolean) {
    setSaving(true);
    try {
      const id = isNew ? (await choresApi.newChoreId(item.name)).id : item.id;
      const put = saverFor<T>(kind);
      await put({ ...item, id });
      setEditing(null);
      setStatus({ tone: 'ok', message: `Saved ${isolate(item.name)}.` });
      await refresh();
    } catch (error) {
      setStatus({ tone: 'error', message: (error as ApiError).message });
    } finally {
      setSaving(false);
    }
  }

  async function remove(kind: ChoreKind, id: string, name: string) {
    if (!(await confirmDialog({ title: `Delete ${KIND_WORD[kind]} “${isolate(name)}”?`, body: 'Points already earned or spent stay in the ledger.', action: 'Delete' }))) return;
    try {
      await choresApi.deleteChoreItem(kind, id);
      setStatus({ tone: 'ok', message: `Deleted ${isolate(name)}.` });
      await refresh();
    } catch (error) {
      setStatus({ tone: 'error', message: (error as ApiError).message });
    }
  }

  async function pause<T extends { active: boolean; name: string }>(kind: ChoreKind, item: T) {
    const put = saverFor<T>(kind);
    try {
      await put({ ...item, active: !item.active });
      await refresh();
    } catch (error) {
      setStatus({ tone: 'error', message: (error as ApiError).message });
    }
  }

  async function addKid() {
    const name = kidName.trim();
    if (!name) return;
    try {
      await choresApi.addKidProfile(name);
      setKidName('');
      setStatus({ tone: 'ok', message: `Added ${isolate(name)}. Their photo goes on People.` });
      await refresh();
    } catch (error) {
      setStatus({ tone: 'error', message: (error as ApiError).message });
    }
  }

  async function adjust() {
    if (!adjusting) return;
    const points = Math.round(Number(adjusting.points));
    if (!points) return;
    try {
      await choresApi.adjustPoints(adjusting.person, points, adjusting.note.trim());
      setAdjusting(null);
      setStatus({ tone: 'ok', message: `${signed(points)} for ${isolate(nameOf(adjusting.person))}.` });
      await refresh();
    } catch (error) {
      setStatus({ tone: 'error', message: (error as ApiError).message });
    }
  }

  if (setup === null) return <Section id="chores" title="Chores & rewards"><p className="hda-empty" data-nothing-to-do="">Loading…</p></Section>;

  const people = setup.people;
  const open = (kind: ChoreKind, id: string | null) => setEditing({ kind, id });
  const formProps = { people, saving, onCancel: () => setEditing(null) };
  const editingChore = editing?.kind === 'chores'
    ? setup.chores.find((c) => c.id === editing.id) ?? { id: 'new', name: '', assignee: people.find((p) => p.kid)?.id ?? people[0]?.id ?? '', schedule: blankSchedule, window: blankWindow, points: 1, active: true }
    : null;
  const editingRoutine = editing?.kind === 'routines'
    ? setup.routines.find((r) => r.id === editing.id) ?? { id: 'new', name: '', person: people.find((p) => p.kid)?.id ?? people[0]?.id ?? '', steps: [], schedule: blankSchedule, window: blankWindow, points: 0, active: true }
    : null;
  const editingReward = editing?.kind === 'rewards'
    ? setup.rewards.find((r) => r.id === editing.id) ?? { id: 'new', name: '', cost: 10, people: [], active: true }
    : null;
  const paused = (active: boolean) => (active ? null : <Chip tone="idle">paused</Chip>);
  const menu = <T extends { id: string; name: string; active: boolean }>(kind: ChoreKind, item: T) => (
    <div className="hda-table__actions">
      <Button size="tiny" onClick={() => open(kind, item.id)}>Edit</Button>
      <RowMenu name={item.name} actions={[
        { label: item.active ? 'Pause' : 'Resume', onSelect: () => void pause(kind, item) },
        { label: 'Delete', danger: true, onSelect: () => void remove(kind, item.id, item.name) },
      ]} />
    </div>
  );

  return (
    <>
      <Section id="chores-people" title="Chores & rewards"
        hint="A job chart for the family: chores and routines with points, and rewards the points buy. Ticked off on any wall or phone from the house menu; spending needs a grown-up — their phone, or their PIN on a wall.">
        {people.length === 0 ? <EmptyState
            title="Nobody to give chores to yet"
            action={<Button variant="primary" onClick={() => goTo('chores-kid-name')}>Add a kid profile</Button>}
          >
            Add a kid profile below, or add people in Home Assistant.
          </EmptyState> : (
          <Table>
            <thead><tr><th scope="col">Person</th><th scope="col" className="hda-num">Points</th><th scope="col"><span className="hda-sr-only">Actions</span></th></tr></thead>
            <tbody>
              {people.map((p) => (
                <tr key={p.id}>
                  <td><span className="hda-table__name" dir="auto">{p.name}</span> {p.kid && <Chip tone="accent">kid</Chip>}</td>
                  <td className="hda-num">{p.points}</td>
                  <td><div className="hda-table__actions">
                    <Button size="tiny" onClick={() => setAdjusting({ person: p.id, points: '', note: '' })}>Adjust points</Button>
                  </div></td>
                </tr>
              ))}
            </tbody>
          </Table>
        )}
        {adjusting && (
          <div className="flex flex-wrap items-end gap-sm" role="group" aria-label={`Adjust ${isolate(nameOf(adjusting.person))}'s points`}>
            <Field label={`Points for ${nameOf(adjusting.person)}`} hint="Negative takes points away.">
              <Input type="number" inputMode="numeric" value={adjusting.points} onChange={(e) => setAdjusting({ ...adjusting, points: e.target.value })} />
            </Field>
            <Field label="Why"><Input value={adjusting.note} maxLength={80} placeholder="Birthday bonus" onChange={(e) => setAdjusting({ ...adjusting, note: e.target.value })} /></Field>
            <Button variant="primary" disabled={!Math.round(Number(adjusting.points))} onClick={() => void adjust()}>Adjust</Button>
            <Button variant="quiet" onClick={() => setAdjusting(null)}>Cancel</Button>
          </div>
        )}
        <AddRow>
          <Field label="Add a kid profile" hint="For a child with no person in Home Assistant. They are picked by their face on a wall and never sign in.">
            <Input id="chores-kid-name" value={kidName} placeholder="Robin" maxLength={64} onChange={(e) => setKidName(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') void addKid(); }} />
          </Field>
          <Button disabled={!kidName.trim()} onClick={() => void addKid()}>Add profile</Button>
        </AddRow>
      </Section>

      <Section id="chores-list" title="Chores" actions={<Button onClick={() => open('chores', null)}>Add a chore</Button>}>
        {setup.chores.length === 0 ? <EmptyState title="No chores yet" action={<Button variant="primary" onClick={() => open('chores', null)}>Add a chore</Button>}>
            A chore earns points when somebody ticks it off.
          </EmptyState> : (
          <Table>
            <thead><tr><th scope="col">Chore</th><th scope="col">For</th><th scope="col">When</th><th scope="col" className="hda-num">Points</th><th scope="col"><span className="hda-sr-only">Actions</span></th></tr></thead>
            <tbody>
              {setup.chores.map((c: Chore) => (
                <tr key={c.id}>
                  <td><span className="hda-table__name" dir="auto">{c.name}</span> {paused(c.active)}</td>
                  <td dir="auto">{nameOf(c.assignee)}</td>
                  <td>{[scheduleWords(c.schedule), windowWords(c.window)].filter(Boolean).join(', ')}</td>
                  <td className="hda-num">{c.points}</td>
                  <td>{menu('chores', c)}</td>
                </tr>
              ))}
            </tbody>
          </Table>
        )}
        {editingChore && <ChoreForm key={editing?.id ?? 'new'} initial={editingChore} isNew={!editing?.id} {...formProps} onSave={(item) => void save('chores', item, !editing?.id)} />}
      </Section>

      <Section id="chores-routines" title="Routines" actions={<Button onClick={() => open('routines', null)}>Add a routine</Button>}>
        {setup.routines.length === 0 ? <EmptyState title="No routines yet" action={<Button variant="primary" onClick={() => open('routines', null)}>Add a routine</Button>}>
            A morning or bedtime checklist is a good first one.
          </EmptyState> : (
          <Table>
            <thead><tr><th scope="col">Routine</th><th scope="col">For</th><th scope="col">Steps</th><th scope="col" className="hda-num">Points</th><th scope="col"><span className="hda-sr-only">Actions</span></th></tr></thead>
            <tbody>
              {setup.routines.map((r: Routine) => (
                <tr key={r.id}>
                  <td><span className="hda-table__name" dir="auto">{r.name}</span> {paused(r.active)}</td>
                  <td dir="auto">{nameOf(r.person)}</td>
                  <td>{r.steps.join(' → ')}</td>
                  <td className="hda-num">{r.points}</td>
                  <td>{menu('routines', r)}</td>
                </tr>
              ))}
            </tbody>
          </Table>
        )}
        {editingRoutine && <RoutineForm key={editing?.id ?? 'new'} initial={editingRoutine} isNew={!editing?.id} {...formProps} onSave={(item) => void save('routines', item, !editing?.id)} />}
      </Section>

      <Section id="chores-rewards" title="Rewards" actions={<Button onClick={() => open('rewards', null)}>Add a reward</Button>}>
        {setup.rewards.length === 0 ? <EmptyState title="No rewards yet" action={<Button variant="primary" onClick={() => open('rewards', null)}>Add a reward</Button>}>
            A reward is what points buy: screen time, a treat, a pick of the movie.
          </EmptyState> : (
          <Table>
            <thead><tr><th scope="col">Reward</th><th scope="col" className="hda-num">Costs</th><th scope="col">Who</th><th scope="col"><span className="hda-sr-only">Actions</span></th></tr></thead>
            <tbody>
              {setup.rewards.map((r: Reward) => (
                <tr key={r.id}>
                  <td><span className="hda-table__name" dir="auto">{r.name}</span> {paused(r.active)}</td>
                  <td className="hda-num">{r.cost}</td>
                  <td>{r.people.length ? r.people.map((id) => isolate(nameOf(id))).join(', ') : 'Anybody'}</td>
                  <td>{menu('rewards', r)}</td>
                </tr>
              ))}
            </tbody>
          </Table>
        )}
        {editingReward && <RewardForm key={editing?.id ?? 'new'} initial={editingReward} isNew={!editing?.id} {...formProps} onSave={(item) => void save('rewards', item, !editing?.id)} />}
      </Section>

      <Section id="chores-ledger" title="Points ledger" hint="Every point earned and spent, newest first, and who approved it.">
        {ledger.length === 0 ? <Empty nothingToDo>Nothing earned or spent yet.</Empty> : (
          <Table>
            <thead><tr><th scope="col">When</th><th scope="col">Who</th><th scope="col">What</th><th scope="col" className="hda-num">Points</th><th scope="col">Approved by</th></tr></thead>
            <tbody>
              {ledger.map((e) => (
                <tr key={e.id}>
                  <td>{new Date(e.at).toLocaleString(formatLocale(), { weekday: 'short', hour: 'numeric', minute: '2-digit' })}</td>
                  <td dir="auto">{nameOf(e.person)}</td>
                  <td dir="auto">{e.label}</td>
                  <td className="hda-num">{signed(e.points)}</td>
                  <td>{e.approved_by ?? '—'}</td>
                </tr>
              ))}
            </tbody>
          </Table>
        )}
        <Status status={status} />
      </Section>
    </>
  );
}
