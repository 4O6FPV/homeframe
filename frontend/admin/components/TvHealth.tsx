/**
 * How the TVs have been — the last 24 hours per TV, and the morning check-in.
 *
 * Every day at 7:45 the server looks back over the night and tells Home
 * Assistant only if something went wrong (a crash, a long time without the
 * server, a morning screen that was expected and did not show; through the day,
 * a TV still on after its morning screen, for one set to go off). This page
 * shows that report, can run it now, and has each TV's own day underneath.
 * It refreshes itself every 30 seconds.
 */

import { useCallback, useEffect, useState } from 'react';

import { ApiError } from '../api';
import { tvHub, type TvCheckin, type TvHealthInfo } from '../tvhub';
import { Button, Chip, Empty, EmptyState, Status } from './ui/ad';
import { Section } from './Shell';
import { useAction } from './action';
import { t } from '../../src/core/i18n.js';

const time = (ts: number | null | undefined) =>
  ts ? new Date(ts * 1000).toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit' }) : '—';
const when = (ts: number | null | undefined) =>
  ts ? new Date(ts * 1000).toLocaleString('en-US', { weekday: 'short', hour: 'numeric', minute: '2-digit' }) : '—';

const EVENT_LABEL: Record<string, string> = {
  connect: 'Connected to the server',
  disconnect: 'Lost the server connection',
  crash: 'Homeframe crashed (restarted itself)',
  screen_on: 'TV turned on',
  screen_off: 'TV turned off',
  morning_shown: 'Morning screen shown',
  updated: 'Updated',
  update_failed: 'Update failed',
  migrated: 'Moved to the new TV app',
  migration_rolled_back: 'Move to the new TV app failed (back on the old one)',
  migration_old_kept: 'Old TV app could not be removed',
};

/** An event's words: the restarts (#213) from the catalog, the rest as they were. */
function eventLabel(kind: string): string {
  if (kind === 'restart') return t('admin.tvHealth.event.restart');
  if (kind === 'asked_restart') return t('admin.tvHealth.event.askedRestart');
  return EVENT_LABEL[kind] ?? kind;
}

const plural = (count: number, word: string, many = `${word}s`) => `${count} ${count === 1 ? word : many}`;

function TvDay({ tv }: { tv: TvHealthInfo }) {
  const [open, setOpen] = useState(false);
  const state = tv.state ?? {};
  const fine = tv.online && !tv.crashes && !tv.long_offline.length;
  return (
    <article className="hda-surface hda-surface--tight grid content-start gap-sm" aria-label={tv.name}>
      <div className="hda-row">
        <strong dir="auto">{tv.name}</strong>
        <span className="hda-grow" />
        <Chip tone={fine ? 'ok' : 'warn'}>{!tv.online ? 'Offline' : fine ? 'Healthy' : 'Needs a look'}</Chip>
      </div>
      {/* Label column, value column. */}
      <dl className="m-0 grid grid-cols-[auto_minmax(0,1fr)] gap-x-sm gap-y-3xs text-sm [&_dd]:m-0 [&_dd]:[overflow-wrap:anywhere] [&_dt]:text-ink-2">
        <dt>Last 24 hours</dt>
        <dd>
          {plural(tv.reconnects, 'reconnect')} · {plural(tv.crashes, 'crash', 'crashes')} · {tv.offline_minutes} min without the server
        </dd>
        <dt>Home Assistant</dt>
        <dd>{state.ha_connected ? 'connected' : state.ha_connected === false ? 'disconnected (showing saved data)' : '—'}</dd>
        <dt>App</dt>
        <dd>{tv.version || '—'}{state.safe_mode ? ' · safe mode' : ''}</dd>
        {(tv.morning_shown || tv.morning_check?.expected || tv.morning_check?.off_after) && (
          <>
            <dt>Morning screen</dt>
            <dd>{tv.morning_shown ? `shown at ${time(tv.morning_shown)}` : 'not today'}</dd>
          </>
        )}
        <dt>Screen</dt>
        <dd>
          {tv.screen_on.length ? `on ${time(tv.screen_on.at(-1))}` : '—'}
          {tv.screen_off.length ? ` · off ${time(tv.screen_off.at(-1))}` : ''}
        </dd>
      </dl>
      {tv.long_offline.map((span) => (
        <p key={span.from} className="hda-small m-0 text-warn">{t('admin.tvHealth.notConnected', { from: when(span.from), to: time(span.to) })}</p>
      ))}
      <div>
        <Button size="tiny" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? t('admin.tvHealth.hideEvents') : t('admin.tvHealth.showEvents')}</Button>
      </div>
      {open && (
        <ol className="m-0 grid list-none gap-2xs p-0 text-xs [&_time]:me-1.5 [&_time]:text-ink-2 [&_time]:tabular-nums">
          {tv.last_events.slice().reverse().map((event, index) => (
            <li key={`${event.ts}-${index}`}>
              <time>{when(event.ts)}</time> {eventLabel(event.kind)}
              {event.detail && event.kind === 'crash' ? `: ${event.detail.split('\n')[0]}` : ''}
            </li>
          ))}
        </ol>
      )}
    </article>
  );
}

export function TvHealth() {
  const [data, setData] = useState<{ tvs: TvHealthInfo[]; checkin: TvCheckin | null } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const { status, run, busy } = useAction();

  const load = useCallback(async () => {
    try {
      setData(await tvHub.health());
      setError(null);
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : String(cause));
    }
  }, []);
  useEffect(() => {
    load();
    const timer = setInterval(load, 30_000);
    return () => clearInterval(timer);
  }, [load]);

  const checkNow = () =>
    run('Checking…', async () => {
      const report = await tvHub.runCheckin();
      await load();
      return report.problems.length ? `${plural(report.problems.length, 'problem')} found.` : 'All TVs fine.';
    });

  if (!data) return error ? <Status status={{ tone: 'error', message: error }} /> : <Empty nothingToDo>Loading…</Empty>;
  const checkin = data.checkin;
  return (
    <>
      {/* Once loaded, a failed refresh still says so: the numbers below are then old. */}
      {error ? <Status status={{ tone: 'error', message: `Could not refresh: ${error} — showing the last answer.` }} /> : null}
      <Section
        id="tv-checkin"
        title="Morning check-in"
        hint="Every day at 7:45 AM the server looks back over the night. Home Assistant only gets a notification if something went wrong."
        actions={
          <Button size="sm" onClick={checkNow} disabled={busy} state={busy ? 'loading' : 'idle'}>
            {busy ? 'Checking…' : 'Check now'}
          </Button>
        }
      >
        {!checkin ? (
          <Empty nothingToDo>No check-in yet. The first one runs tomorrow at 7:45 AM.</Empty>
        ) : checkin.problems.length === 0 ? (
          <p className="hda-row">
            <Chip tone="ok">All TVs fine overnight</Chip>
            <span className="hda-dim hda-small">({checkin.day})</span>
          </p>
        ) : (
          <ul className="m-0 grid list-none justify-items-start gap-xs p-0" aria-label="Problems">
            {checkin.problems.map((problem) => (
              <li key={problem}><Chip tone="warn">{problem}</Chip></li>
            ))}
          </ul>
        )}
        <Status status={status} />
      </Section>
      <Section id="tv-days" title="The last 24 hours">
        {data.tvs.filter((tv) => tv.version).length === 0 ? (
          <EmptyState
            title="No TV has run Homeframe yet"
            action={<a className="hda-btn hda-btn--primary" href="#/screens/add">Add a TV</a>}
          >
            A TV's last 24 hours appear here once it has run the app.
          </EmptyState>
        ) : (
          <div className="grid grid-cols-[repeat(auto-fill,minmax(min(100%,21rem),1fr))] gap-md">
            {/* A TV that has never run the app (no version) has no day to show. */}
            {data.tvs.filter((tv) => tv.version).map((tv) => <TvDay key={tv.id} tv={tv} />)}
          </div>
        )}
      </Section>
    </>
  );
}
