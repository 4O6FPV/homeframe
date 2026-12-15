/**
 * What #136 adds to the Chores page (Chores.tsx): the small forms that open
 * under the family's table. A goal is the reward a person is saving for; a
 * streak is their days in a row, with a parent's day off and optional bonuses;
 * away days are the days a person will be away, when their turns pass on.
 */

import { useState } from 'react';

import type { Chore, ChoreMember, Reward, SkipWhen, Streak, StreakBonus, Turn } from '../../api/chores';
import { Button, Check, Field, FIELD_FLOW, Input, RowForm, Select } from '../ui/ad';
import { isolate } from '../../../src/core/format.js';
import { formatLocale, t } from '../../../src/core/i18n.js';

/** "Pick the film · 5 of 8", "Pick the film · reached", or a dash for no goal. */
export function goalWords(reward: Reward | undefined, points: number): string {
  if (!reward) return '—';
  const name = isolate(reward.name);
  return points >= reward.cost
    ? t('admin.chores.goal.reached', { name })
    : t('admin.chores.goal.progress', { name, have: Math.max(0, points), cost: reward.cost });
}

export function GoalForm({ name, current, rewards, onSave, onCancel }: {
  name: string; current: string | null; rewards: Reward[];
  onSave: (reward: string | null) => void; onCancel: () => void;
}) {
  const [reward, setReward] = useState(current ?? '');
  return (
    <RowForm title={t('admin.chores.goal.form', { name: isolate(name) })} hint={t('admin.chores.goal.form.hint')}>
      <div className={FIELD_FLOW}>
        <Field label={t('admin.chores.goal.reward')}>
          <Select value={reward} onChange={(event) => setReward(event.target.value)}>
            <option value="">{t('admin.chores.goal.none')}</option>
            {rewards.map((r) => <option key={r.id} value={r.id}>{t('admin.chores.goal.option', { name: r.name, cost: r.cost })}</option>)}
          </Select>
        </Field>
      </div>
      <div className="flex flex-wrap gap-xs">
        <Button variant="primary" disabled={reward === (current ?? '')} onClick={() => onSave(reward || null)}>{t('admin.chores.house.action.save')}</Button>
        <Button variant="quiet" onClick={onCancel}>{t('admin.chores.house.action.cancel')}</Button>
      </div>
    </RowForm>
  );
}

/** "4 days · best 9", or a dash before the first day. */
export function streakWords(streak: Streak | undefined): string {
  if (!streak || (!streak.days && !streak.best)) return '—';
  return t('admin.chores.streak.days', { count: streak.days, best: streak.best });
}

export function StreakForm({ name, streak, onSkip, onSet, onCancel }: {
  name: string; streak: Streak;
  onSkip: (when: SkipWhen, on: boolean) => void; onSet: (days: number) => void; onCancel: () => void;
}) {
  const [days, setDays] = useState(String(streak.days));
  const count = Math.round(Number(days));
  const ok = days.trim() !== '' && count >= 0 && count <= 3650 && count !== streak.days;
  return (
    <RowForm title={t('admin.chores.streak.form', { name: isolate(name) })} hint={t('admin.chores.streak.form.hint')}>
      <Field label={t('admin.chores.streak.off.label')} as="div"
        hint={streak.restorable ? t('admin.chores.streak.off.restore', { count: streak.restorable }) : t('admin.chores.streak.off.hint')}>
        <div className="flex flex-wrap gap-xs">
          {streak.day_off
            ? <Button onClick={() => onSkip('today', false)}>{t('admin.chores.streak.off.back')}</Button>
            : <Button onClick={() => onSkip('today', true)}>{t('admin.chores.streak.off.today')}</Button>}
          <Button onClick={() => onSkip('tomorrow', true)}>{t('admin.chores.streak.off.tomorrow')}</Button>
          <Button variant={streak.restorable ? 'primary' : undefined} onClick={() => onSkip('yesterday', true)}>{t('admin.chores.streak.off.yesterday')}</Button>
        </div>
      </Field>
      <div className="flex flex-wrap items-end gap-sm">
        <Field label={t('admin.chores.streak.set.label')} hint={t('admin.chores.streak.set.hint')}>
          <Input type="number" inputMode="numeric" min={0} max={3650} value={days} onChange={(event) => setDays(event.target.value)} />
        </Field>
        <Button disabled={!ok} onClick={() => onSet(count)}>{t('admin.chores.streak.set.action')}</Button>
        <Button variant="quiet" onClick={onCancel}>{t('admin.chores.streak.close')}</Button>
      </div>
    </RowForm>
  );
}

/** The parent's milestones: bonus points at a length of streak. None by default. */
export function StreakBonuses({ initial, onSave }: { initial: StreakBonus[]; onSave: (bonuses: StreakBonus[]) => void }) {
  const [rows, setRows] = useState(initial.map((b) => ({ days: String(b.days), points: String(b.points) })));
  const parsed = rows.map((row) => ({ days: Math.round(Number(row.days)), points: Math.round(Number(row.points)) }));
  const valid = parsed.every((b) => b.days >= 2 && b.days <= 365 && b.points >= 1 && b.points <= 1000);
  const twice = new Set(parsed.map((b) => b.days)).size !== parsed.length;
  const same = JSON.stringify(parsed) === JSON.stringify(initial);
  const change = (index: number, patch: Partial<{ days: string; points: string }>) =>
    setRows(rows.map((row, i) => (i === index ? { ...row, ...patch } : row)));
  return (
    <Field label={t('admin.chores.streak.bonus.title')} as="div" hint={t('admin.chores.streak.bonus.hint')}
      error={twice ? t('admin.chores.streak.bonus.twice') : undefined}>
      {rows.map((row, index) => (
        <div key={index} className="flex flex-wrap items-end gap-sm" role="group" aria-label={t('admin.chores.streak.bonus.row', { n: index + 1 })}>
          <Field label={t('admin.chores.streak.bonus.days')}>
            <Input type="number" inputMode="numeric" min={2} max={365} value={row.days} onChange={(event) => change(index, { days: event.target.value })} />
          </Field>
          <Field label={t('admin.chores.streak.bonus.points')}>
            <Input type="number" inputMode="numeric" min={1} max={1000} value={row.points} onChange={(event) => change(index, { points: event.target.value })} />
          </Field>
          <Button variant="quiet" onClick={() => setRows(rows.filter((_, i) => i !== index))}>{t('admin.chores.streak.bonus.remove')}</Button>
        </div>
      ))}
      <div className="flex flex-wrap gap-xs">
        <Button disabled={rows.length >= 6} onClick={() => setRows([...rows, { days: '7', points: '5' }])}>{t('admin.chores.streak.bonus.add')}</Button>
        <Button variant="primary" disabled={!valid || twice || same} onClick={() => onSave(parsed)}>{t('admin.chores.streak.bonus.save')}</Button>
      </div>
    </Field>
  );
}

/** One turn of a chore that goes round, given to somebody else in the rotation. */
export function TurnForm({ chore, turn, people, onSave, onCancel }: {
  chore: Chore; turn: Turn | undefined; people: ChoreMember[];
  onSave: (person: string | null, trade: boolean) => void; onCancel: () => void;
}) {
  const [person, setPerson] = useState(turn?.person ?? chore.rotation?.[0] ?? '');
  const [trade, setTrade] = useState(true);
  const nameOf = (id: string) => people.find((p) => p.id === id)?.name ?? id;
  return (
    <RowForm title={t('admin.chores.turn.form', { name: isolate(chore.name) })} hint={t('admin.chores.turn.form.hint')}>
      <div className={FIELD_FLOW}>
        <Field label={t('admin.chores.turn.person')}>
          <Select value={person} onChange={(event) => setPerson(event.target.value)}>
            {(chore.rotation ?? []).map((id) => <option key={id} value={id}>{nameOf(id)}</option>)}
          </Select>
        </Field>
        <Field label={t('admin.chores.turn.trade.title')} as="div" hint={t('admin.chores.turn.trade.hint')}>
          <Check label={t('admin.chores.turn.trade.label')} checked={trade} onChange={(event) => setTrade(event.target.checked)} />
        </Field>
      </div>
      <div className="flex flex-wrap gap-xs">
        <Button variant="primary" disabled={!person || person === turn?.person} onClick={() => onSave(person, trade)}>{t('admin.chores.turn.save')}</Button>
        {turn?.swapped && <Button onClick={() => onSave(null, trade)}>{t('admin.chores.turn.usual')}</Button>}
        <Button variant="quiet" onClick={onCancel}>{t('admin.chores.house.action.cancel')}</Button>
      </div>
    </RowForm>
  );
}

/** A local date as YYYY-MM-DD (not UTC's: an evening in the Americas is already tomorrow there). */
function isoDay(day: Date): string {
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${day.getFullYear()}-${pad(day.getMonth() + 1)}-${pad(day.getDate())}`;
}

function parseDay(stamp: string): Date {
  const [y = 0, m = 1, d = 1] = stamp.split('-').map(Number);
  return new Date(y, m - 1, d);
}

/** Every day from `from` to `to`, both included (at most a year); [] when they are the wrong way round. */
export function daysBetween(from: string, to: string): string[] {
  const out: string[] = [];
  const end = parseDay(to || from);
  for (const day = parseDay(from); day <= end && out.length < 366; day.setDate(day.getDate() + 1)) out.push(isoDay(day));
  return out;
}

/** Days in a row folded together: [["2026-12-20", "2026-12-24"], ["2027-01-02", "2027-01-02"]]. */
export function awayRanges(days: string[]): Array<[string, string]> {
  const out: Array<[string, string]> = [];
  for (const day of [...new Set(days)].sort()) {
    const last = out[out.length - 1];
    if (last) {
      const next = parseDay(last[1]);
      next.setDate(next.getDate() + 1);
      if (isoDay(next) === day) {
        last[1] = day;
        continue;
      }
    }
    out.push([day, day]);
  }
  return out;
}

/** "Dec 20" or "Dec 20 – Dec 24", in the admin's own language. */
export function rangeWords([from, to]: [string, string]): string {
  const say = (stamp: string) => parseDay(stamp).toLocaleDateString(formatLocale(), { weekday: 'short', month: 'short', day: 'numeric' });
  return from === to ? say(from) : t('admin.chores.away.range', { from: say(from), to: say(to) });
}

/** The days a person will be away (#136): their turns pass to the next person
 *  on those days, and their streak neither breaks nor grows. */
export function AwayForm({ name, days, onSave, onCancel }: {
  name: string; days: string[];
  onSave: (days: string[]) => void; onCancel: () => void;
}) {
  const today = isoDay(new Date());
  const [from, setFrom] = useState(today);
  const [to, setTo] = useState('');
  const adding = from >= today ? daysBetween(from, to) : [];
  const ranges = awayRanges(days);
  return (
    <RowForm title={t('admin.chores.away.form', { name: isolate(name) })} hint={t('admin.chores.away.form.hint')}>
      {ranges.length > 0 ? (
        <ul className="m-0 grid list-none gap-2xs p-0 text-sm">
          {ranges.map((range) => (
            <li key={range[0]} className="flex flex-wrap items-center gap-sm">
              <span>{rangeWords(range)}</span>
              <Button size="tiny" variant="quiet" aria-label={t('admin.chores.away.remove.label', { days: rangeWords(range) })}
                onClick={() => onSave(days.filter((day) => day < range[0] || day > range[1]))}>{t('admin.chores.away.remove')}</Button>
            </li>
          ))}
        </ul>
      ) : <p className="hda-field__hint">{t('admin.chores.away.none')}</p>}
      <div className="flex flex-wrap items-end gap-sm">
        <Field label={t('admin.chores.away.from')}>
          <Input type="date" value={from} min={today} onChange={(event) => setFrom(event.target.value)} />
        </Field>
        <Field label={t('admin.chores.away.to')}>
          <Input type="date" value={to} min={from || today} onChange={(event) => setTo(event.target.value)} />
        </Field>
        <Button variant="primary" disabled={!adding.length} onClick={() => onSave([...new Set([...days, ...adding])].sort())}>{t('admin.chores.away.add')}</Button>
        <Button variant="quiet" onClick={onCancel}>{t('admin.chores.house.action.cancel')}</Button>
      </div>
    </RowForm>
  );
}
