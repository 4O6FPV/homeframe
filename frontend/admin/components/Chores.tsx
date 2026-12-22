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
  choresApi, type Chore, type ChoreKind, type ChoreOptions, type ChoreSetup, type SkipWhen, type ChoreSuggestions, type LedgerEntry, type Pet,
  type Reward, type Routine, type Unlock,
} from '../api/chores';
import { ANYONE, ChoreForm, RewardForm, RoutineForm, scheduleWords, windowWords } from './chores/ChoreForms';
import { PetForm, triggerWords, UnlockForm } from './chores/HouseForms';
import { ChoreHistory } from './chores/History';
import { Wallets } from './chores/Wallets';
import { AwayForm, GoalForm, goalWords, StreakBonuses, StreakForm, streakWords, TurnForm } from './chores/RewardsExtras';
import { AddRow } from './NamedRow';
import { RowMenu } from './RowMenu';
import { Section } from './Shell';
import { Button, Check, Chip, Empty, EmptyState, Field, Input, Status, Table } from './ui/ad';
import { confirmDialog } from './ui/confirm';
import { isolate } from '../../src/core/format.js';
import { formatLocale, t } from '../../src/core/i18n.js';

type Feedback = { tone: 'ok' | 'error' | 'busy'; message: string } | null;
type Editing = { kind: ChoreKind; id: string | null; homework?: boolean } | null;
type MenuAction = { label: string; onSelect: () => void };

const blankSchedule = { kind: 'daily' as const, days: [], date: null };
const blankWindow = { start: null, end: null };
/** New homework (#136): school days, after school into the evening, checked by a grown-up. */
const homeworkStart = () => ({ name: t('admin.chores.homework.defaultName'), kind: 'homework' as const, check: true, schedule: { kind: 'weekdays' as const, days: [], date: null }, window: { start: '15:00', end: '19:00' } });

const KIND_WORD: Record<ChoreKind, string> = { chores: 'chore', routines: 'routine', rewards: 'reward', unlocks: 'reward switch', pets: 'pet' };

/** The save call for a kind of item. Each kind's own shape is checked by its form. */
function saverFor<T>(kind: ChoreKind): (body: T) => Promise<T> {
  const savers = {
    chores: choresApi.saveChore, routines: choresApi.saveRoutine, rewards: choresApi.saveReward,
    unlocks: choresApi.saveUnlock, pets: choresApi.savePet,
  };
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
  // #145: the likely appliances and what may be switched, for the forms. The page works without them.
  const [suggestions, setSuggestions] = useState<ChoreSuggestions | null>(null);
  // #136: whose goal is being picked.
  const [goalFor, setGoalFor] = useState(null as string | null);
  const [streakFor, setStreakFor] = useState(null as string | null);
  // Whose history is open (#136): a chore's or a person's, one at a time.
  const [historyOf, setHistoryOf] = useState(null as { chore?: string; person?: string } | null);
  const [turnFor, setTurnFor] = useState(null as string | null);
  // Whose away days are open (#136).
  const [awayFor, setAwayFor] = useState(null as string | null);
  // Moved on by each reload of the setup, so the wallets read their ledger again with it.
  const [version, setVersion] = useState(0);

  const refresh = useCallback(async () => {
    try {
      const [next, recent] = await Promise.all([choresApi.choreSetup(), choresApi.ledger()]);
      setSetup(next);
      setLedger(recent.entries);
      setVersion((n) => n + 1);
    } catch (error) {
      setSetup((current) => current ?? { chores: [], routines: [], rewards: [], people: [] });
      setStatus({ tone: 'error', message: (error as ApiError).message });
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  useEffect(() => {
    choresApi.choreSuggestions().then(setSuggestions, () => setSuggestions(null));
  }, []);

  const names = useMemo(() => new Map((setup?.people ?? []).map((p) => [p.id, p.name])), [setup]);
  const nameOf = (id: string) => names.get(id) ?? id;
  const entityName = (entityId: string) => suggestions?.unlockable.find((u) => u.entity_id === entityId)?.name ?? entityId;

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

  /** An unlock has no name of its own: its id comes from who and what. */
  async function saveUnlock(item: Unlock, isNew: boolean) {
    setSaving(true);
    try {
      const id = isNew ? (await choresApi.newChoreId(`${nameOf(item.person)} ${entityName(item.entity_id)}`)).id : item.id;
      await choresApi.saveUnlock({ ...item, id });
      setEditing(null);
      setStatus({ tone: 'ok', message: t('admin.chores.house.unlocks.saved', { person: nameOf(item.person), entity: entityName(item.entity_id) }) });
      await refresh();
    } catch (error) {
      setStatus({ tone: 'error', message: (error as ApiError).message });
    } finally {
      setSaving(false);
    }
  }

  async function toggleUnlock(item: Unlock) {
    try {
      await choresApi.saveUnlock({ ...item, active: !item.active });
      await refresh();
    } catch (error) {
      setStatus({ tone: 'error', message: (error as ApiError).message });
    }
  }

  /** Whether it saved. */
  async function setOption(options: ChoreOptions): Promise<boolean> {
    try {
      await choresApi.saveChoreOptions(options);
      await refresh();
      return true;
    } catch (error) {
      setStatus({ tone: 'error', message: (error as ApiError).message });
      return false;
    }
  }

  async function saveGoal(person: string, reward: string | null) {
    try {
      await choresApi.setGoal(person, reward);
      setGoalFor(null);
      setStatus({ tone: 'ok', message: t('admin.chores.goal.saved', { person: isolate(nameOf(person)), set: reward ? 'yes' : 'no' }) });
      await refresh();
    } catch (error) {
      setStatus({ tone: 'error', message: (error as ApiError).message });
    }
  }

  async function saveTurn(chore: Chore, person: string | null, trade: boolean) {
    try {
      const turn = await choresApi.setTurn(chore.id, person, trade);
      setTurnFor(null);
      setStatus({ tone: 'ok', message: t('admin.chores.turn.saved', { chore: isolate(chore.name), person: isolate(nameOf(turn.person)) }) });
      await refresh();
    } catch (error) {
      setStatus({ tone: 'error', message: (error as ApiError).message });
    }
  }

  async function saveAway(person: string, days: string[]) {
    try {
      const saved = await choresApi.setAway(person, days);
      setStatus({ tone: 'ok', message: t('admin.chores.away.saved', { count: saved.days.length, person: isolate(nameOf(person)) }) });
      await refresh();
    } catch (error) {
      setStatus({ tone: 'error', message: (error as ApiError).message });
    }
  }

  async function skipDay(person: string, when: SkipWhen, on: boolean) {
    try {
      await choresApi.streakSkip(person, when, on);
      setStatus({ tone: 'ok', message: t(on ? 'admin.chores.streak.saved.off' : 'admin.chores.streak.saved.back', { when, person: isolate(nameOf(person)) }) });
      await refresh();
    } catch (error) {
      setStatus({ tone: 'error', message: (error as ApiError).message });
    }
  }

  async function setStreak(person: string, days: number) {
    try {
      await choresApi.setStreak(person, days);
      setStreakFor(null);
      setStatus({ tone: 'ok', message: t('admin.chores.streak.saved.set', { count: days, person: isolate(nameOf(person)) }) });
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
  const unlocks = setup.unlocks ?? [];
  const pets = setup.pets ?? [];
  const goals = setup.goals ?? {};
  // A goal is a reward: with none there is nothing to save for, and no column.
  const hasRewards = setup.rewards.some((r) => r.active);
  const showStreaks = setup.streaks ?? false;
  const streakPerson = people.find((p) => p.id === streakFor);
  const awayPerson = people.find((p) => p.id === awayFor);
  const open = (kind: ChoreKind, id: string | null) => setEditing({ kind, id });
  const formProps = { people, saving, onCancel: () => setEditing(null) };
  const editingChore = editing?.kind === 'chores'
    ? setup.chores.find((c) => c.id === editing.id) ?? { id: 'new', name: '', assignee: people.find((p) => p.kid)?.id ?? people[0]?.id ?? '', schedule: blankSchedule, window: blankWindow, points: 1, active: true }
    : null;
  const editingRoutine = editing?.kind === 'routines'
    ? setup.routines.find((r) => r.id === editing.id) ?? { id: 'new', name: '', person: people.find((p) => p.kid)?.id ?? people[0]?.id ?? '', steps: [], schedule: blankSchedule, window: blankWindow, points: 0, active: true, ...(editing.homework ? homeworkStart() : {}) }
    : null;
  const editingReward = editing?.kind === 'rewards'
    ? setup.rewards.find((r) => r.id === editing.id) ?? { id: 'new', name: '', cost: 10, people: [], active: true }
    : null;
  const editingUnlock: Unlock | null = editing?.kind === 'unlocks'
    ? unlocks.find((u) => u.id === editing.id) ?? { id: 'new', person: people.find((p) => p.kid)?.id ?? people[0]?.id ?? '', entity_id: '', off_at: null, active: true }
    : null;
  const editingPet: Pet | null = editing?.kind === 'pets'
    ? pets.find((p) => p.id === editing.id) ?? { id: 'new', name: '', species: 'dog' }
    : null;
  const turns = setup.turns ?? {};
  const goesRound = (c: Chore) => (c.rotation?.length ?? 0) > 1;
  const historyChore = setup.chores.find((c) => c.id === historyOf?.chore);
  const turnChore = setup.chores.find((c) => c.id === turnFor && goesRound(c));
  /** Who a chore is for: its person, or the people it goes round and whose turn it is now. */
  const whose = (c: Chore) => {
    if (c.assignee === ANYONE) return t('admin.chores.anyone.cell');
    if (!goesRound(c)) return nameOf(c.rotation?.[0] ?? c.assignee);
    const names = t('admin.chores.house.rotation.words', { names: c.rotation!.map((id) => isolate(nameOf(id))).join(', ') });
    const turn = turns[c.id];
    return turn ? t('admin.chores.turn.now', { names, name: isolate(nameOf(turn.person)), swapped: turn.swapped ? 'yes' : 'no' }) : names;
  };
  const when = (c: Chore) => (c.trigger
    ? triggerWords(c.trigger, suggestions)
    : [scheduleWords(c.schedule), windowWords(c.window)].filter(Boolean).join(', '));
  const paused = (active: boolean) => (active ? null : <Chip tone="idle">paused</Chip>);
  const menu = <T extends { id: string; name: string; active: boolean }>(kind: ChoreKind, item: T, more: MenuAction[] = []) => (
    <div className="hda-table__actions">
      <Button size="tiny" onClick={() => open(kind, item.id)}>Edit</Button>
      <RowMenu name={item.name} actions={[
        ...more,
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
            <thead><tr><th scope="col">Person</th><th scope="col" className="hda-num">Points</th>{hasRewards && <th scope="col">{t('admin.chores.goal.col')}</th>}{showStreaks && <th scope="col">{t('admin.chores.streak.col')}</th>}<th scope="col"><span className="hda-sr-only">Actions</span></th></tr></thead>
            <tbody>
              {people.map((p) => (
                <tr key={p.id}>
                  <td><span className="hda-table__name" dir="auto">{p.name}</span> {p.kid && <Chip tone="accent">kid</Chip>} {p.away?.length ? <Chip tone="idle">{t('admin.chores.away.chip', { count: p.away.length })}</Chip> : null}</td>
                  <td className="hda-num">{p.points}</td>
                  {hasRewards && <td dir="auto">{goalWords(setup.rewards.find((r) => r.id === goals[p.id] && r.active), p.points)}</td>}
                  {showStreaks && <td>{streakWords(p.streak)} {p.streak?.day_off && <Chip tone="idle">{t('admin.chores.streak.dayOff')}</Chip>}</td>}
                  <td><div className="hda-table__actions">
                    <Button size="tiny" onClick={() => setAdjusting({ person: p.id, points: '', note: '' })}>Adjust points</Button>
                    {showStreaks && <Button size="tiny" onClick={() => setStreakFor(p.id)}>{t('admin.chores.streak.manage')}</Button>}
                    <Button size="tiny" aria-expanded={awayFor === p.id} onClick={() => setAwayFor(awayFor === p.id ? null : p.id)}>{t('admin.chores.away.manage')}</Button>
                    {hasRewards && <Button size="tiny" onClick={() => setGoalFor(p.id)}>{t('admin.chores.goal.set')}</Button>}
                    <Button size="tiny" aria-expanded={historyOf?.person === p.id} onClick={() => setHistoryOf(historyOf?.person === p.id ? null : { person: p.id })}>{t('admin.chores.history.action')}</Button>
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
        {historyOf?.person && (
          <ChoreHistory key={`person:${historyOf.person}`} person={historyOf.person}
            title={t('admin.chores.history.person', { name: isolate(nameOf(historyOf.person)) })} onClose={() => setHistoryOf(null)} />
        )}
        {goalFor && (
          <GoalForm key={goalFor} name={nameOf(goalFor)} current={goals[goalFor] ?? null}
            rewards={setup.rewards.filter((r) => r.active && (!r.people.length || r.people.includes(goalFor)))}
            onSave={(reward) => void saveGoal(goalFor, reward)} onCancel={() => setGoalFor(null)} />
        )}
        {streakPerson && (
          <StreakForm key={`${streakPerson.id}:${streakPerson.streak?.days ?? 0}:${streakPerson.streak?.day_off ?? false}`} name={streakPerson.name}
            streak={streakPerson.streak ?? { days: 0, best: 0 }}
            onSkip={(when, on) => void skipDay(streakPerson.id, when, on)} onSet={(days) => void setStreak(streakPerson.id, days)}
            onCancel={() => setStreakFor(null)} />
        )}
        {awayPerson && (
          <AwayForm key={`${awayPerson.id}:${(awayPerson.away ?? []).join(',')}`} name={awayPerson.name} days={awayPerson.away ?? []}
            onSave={(days) => void saveAway(awayPerson.id, days)} onCancel={() => setAwayFor(null)} />
        )}
        <AddRow>
          <Field label="Add a kid profile" hint="For a child with no person in Home Assistant. They are picked by their face on a wall and never sign in.">
            <Input id="chores-kid-name" value={kidName} placeholder="Robin" maxLength={64} onChange={(e) => setKidName(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') void addKid(); }} />
          </Field>
          <Button disabled={!kidName.trim()} onClick={() => void addKid()}>Add profile</Button>
        </AddRow>
      </Section>

      <Section id="chores-streaks" title={t('admin.chores.streak.title')} hint={t('admin.chores.streak.hint')}>
        <Field label={t('admin.chores.streak.show.title')} as="div">
          <Check label={t('admin.chores.streak.show.label')} checked={showStreaks} onChange={(event) => void setOption({ streaks: event.target.checked })} />
        </Field>
        <StreakBonuses key={JSON.stringify(setup.streak_bonuses ?? [])} initial={setup.streak_bonuses ?? []}
          onSave={(bonuses) => void setOption({ streak_bonuses: bonuses }).then((ok) => { if (ok) setStatus({ tone: 'ok', message: t('admin.chores.streak.bonus.saved') }); })} />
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
                  <td dir="auto">{whose(c)}</td>
                  <td>{when(c)}</td>
                  <td className="hda-num">{c.points}</td>
                  <td>{menu('chores', c, [
                    ...(goesRound(c) ? [{ label: t('admin.chores.turn.swap'), onSelect: () => setTurnFor(c.id) }] : []),
                    { label: t('admin.chores.history.action'), onSelect: () => setHistoryOf({ chore: c.id }) },
                  ])}</td>
                </tr>
              ))}
            </tbody>
          </Table>
        )}
        {historyChore && (
          <ChoreHistory key={`chore:${historyChore.id}`} chore={historyChore.id}
            title={t('admin.chores.history.chore', { name: isolate(historyChore.name) })} onClose={() => setHistoryOf(null)} />
        )}
        {turnChore && (
          <TurnForm key={`${turnChore.id}:${turns[turnChore.id]?.person ?? ''}`} chore={turnChore} turn={turns[turnChore.id]} people={people}
            onSave={(person, trade) => void saveTurn(turnChore, person, trade)} onCancel={() => setTurnFor(null)} />
        )}
        {editingChore && <ChoreForm key={editing?.id ?? 'new'} initial={editingChore} isNew={!editing?.id} {...formProps} pets={pets} suggestions={suggestions} onSave={(item) => void save('chores', item, !editing?.id)} />}
        <Field label={t('admin.chores.house.away.title')} as="div" hint={t('admin.chores.house.away.hint')}>
          <Check label={t('admin.chores.house.away.label')} checked={setup.offer_away ?? true} onChange={(event) => void setOption({ offer_away: event.target.checked })} />
        </Field>
      </Section>

      <Section id="chores-routines" title="Routines" actions={<>
        <Button onClick={() => open('routines', null)}>Add a routine</Button>
        <Button onClick={() => setEditing({ kind: 'routines', id: null, homework: true })}>{t('admin.chores.homework.add')}</Button>
      </>}>
        {setup.routines.length === 0 ? <EmptyState title="No routines yet" action={<Button variant="primary" onClick={() => open('routines', null)}>Add a routine</Button>}>
            A morning or bedtime checklist is a good first one.
          </EmptyState> : (
          <Table>
            <thead><tr><th scope="col">Routine</th><th scope="col">For</th><th scope="col">Steps</th><th scope="col" className="hda-num">Points</th><th scope="col"><span className="hda-sr-only">Actions</span></th></tr></thead>
            <tbody>
              {setup.routines.map((r: Routine) => (
                <tr key={r.id}>
                  <td><span className="hda-table__name" dir="auto">{r.name}</span> {r.kind === 'homework' ? <Chip tone="idle">{t('admin.chores.homework.tag')}</Chip> : null} {paused(r.active)}</td>
                  <td dir="auto">{nameOf(r.person)}</td>
                  <td>{r.steps.join(' → ')}</td>
                  <td className="hda-num">{r.points}</td>
                  <td>{menu('routines', r)}</td>
                </tr>
              ))}
            </tbody>
          </Table>
        )}
        {editingRoutine && <RoutineForm key={editing?.id ?? (editing?.homework ? 'new-homework' : 'new')} initial={editingRoutine} isNew={!editing?.id} {...formProps} onSave={(item) => void save('routines', item, !editing?.id)} />}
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
        {hasRewards && (
          <Field label={t('admin.chores.goal.pick.title')} as="div" hint={t('admin.chores.goal.pick.hint')}>
            <Check label={t('admin.chores.goal.pick.label')} checked={setup.pick_goals ?? false} onChange={(event) => void setOption({ pick_goals: event.target.checked })} />
          </Field>
        )}
      </Section>

      <Section id="chores-unlocks" title={t('admin.chores.house.unlocks.title')} hint={t('admin.chores.house.unlocks.hint')}
        actions={<Button onClick={() => open('unlocks', null)}>{t('admin.chores.house.unlocks.add')}</Button>}>
        {unlocks.length === 0 ? <EmptyState title={t('admin.chores.house.unlocks.empty.title')} action={<Button variant="primary" onClick={() => open('unlocks', null)}>{t('admin.chores.house.unlocks.add')}</Button>}>
            {t('admin.chores.house.unlocks.empty')}
          </EmptyState> : (
          <Table>
            <thead><tr><th scope="col">{t('admin.chores.house.unlocks.col.who')}</th><th scope="col">{t('admin.chores.house.unlocks.col.what')}</th><th scope="col">{t('admin.chores.house.unlocks.col.until')}</th><th scope="col"><span className="hda-sr-only">{t('admin.chores.house.col.actions')}</span></th></tr></thead>
            <tbody>
              {unlocks.map((u) => (
                <tr key={u.id}>
                  <td><span className="hda-table__name" dir="auto">{nameOf(u.person)}</span> {paused(u.active)}</td>
                  <td dir="auto" title={u.entity_id}>{entityName(u.entity_id)}</td>
                  <td>{u.off_at ?? t('admin.chores.house.unlocks.until.none')}</td>
                  <td><div className="hda-table__actions">
                    <Button size="tiny" onClick={() => open('unlocks', u.id)}>{t('admin.chores.house.action.edit')}</Button>
                    <RowMenu name={entityName(u.entity_id)} actions={[
                      { label: u.active ? t('admin.chores.house.action.pause') : t('admin.chores.house.action.resume'), onSelect: () => void toggleUnlock(u) },
                      { label: t('admin.chores.house.action.delete'), danger: true, onSelect: () => void remove('unlocks', u.id, entityName(u.entity_id)) },
                    ]} />
                  </div></td>
                </tr>
              ))}
            </tbody>
          </Table>
        )}
        {editingUnlock && <UnlockForm key={editing?.id ?? 'new'} initial={editingUnlock} people={people} suggestions={suggestions} saving={saving} onCancel={() => setEditing(null)} onSave={(item) => void saveUnlock(item, !editing?.id)} />}
      </Section>

      <Section id="chores-pets" title={t('admin.chores.house.pets.title')} hint={t('admin.chores.house.pets.hint')}
        actions={<Button onClick={() => open('pets', null)}>{t('admin.chores.house.pets.add')}</Button>}>
        {pets.length === 0 ? <EmptyState title={t('admin.chores.house.pets.empty.title')} action={<Button variant="primary" onClick={() => open('pets', null)}>{t('admin.chores.house.pets.add')}</Button>}>
            {t('admin.chores.house.pets.empty')}
          </EmptyState> : (
          <Table>
            <thead><tr><th scope="col">{t('admin.chores.house.pets.name')}</th><th scope="col">{t('admin.chores.house.pets.species')}</th><th scope="col">{t('admin.chores.house.pets.col.chores')}</th><th scope="col"><span className="hda-sr-only">{t('admin.chores.house.col.actions')}</span></th></tr></thead>
            <tbody>
              {pets.map((pet) => (
                <tr key={pet.id}>
                  <td><span className="hda-table__name" dir="auto">{pet.name}</span></td>
                  <td>{t('admin.chores.house.species', { species: pet.species })}</td>
                  <td dir="auto">{setup.chores.filter((c) => c.pet === pet.id).map((c) => isolate(c.name)).join(', ') || '—'}</td>
                  <td><div className="hda-table__actions">
                    <Button size="tiny" onClick={() => open('pets', pet.id)}>{t('admin.chores.house.action.edit')}</Button>
                    <RowMenu name={pet.name} actions={[
                      { label: t('admin.chores.house.action.delete'), danger: true, onSelect: () => void remove('pets', pet.id, pet.name) },
                    ]} />
                  </div></td>
                </tr>
              ))}
            </tbody>
          </Table>
        )}
        {editingPet && <PetForm key={editing?.id ?? 'new'} initial={editingPet} saving={saving} onCancel={() => setEditing(null)} onSave={(item) => void save('pets', item, !editing?.id)} />}
      </Section>

      <Wallets people={people} wallets={setup.wallets ?? []} currencyChoice={setup.currency ?? null} onWalls={setup.wallets_on_walls ?? false}
        version={version} onChanged={refresh} setOption={setOption} />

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
