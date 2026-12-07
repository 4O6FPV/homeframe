/**
 * Task managers, two-way with Homeframe's lists (docs/help/todoist.md,
 * microsoft-to-do.md, nextcloud.md; backend standalone/tasks.py).
 *
 * A Homeframe list can also be kept in Todoist, Microsoft To Do or a CalDAV
 * task list: every change on a screen goes there first, and what changes
 * there comes here. Todoist is connected with an API token (kept encrypted on
 * the server, never shown back); Microsoft To Do uses the Microsoft sign-in
 * under Calendars, and CalDAV the account connected there.
 */

import { useEffect, useMemo, useState } from 'react';

import { api } from '../../api';
import type { RemoteTaskList, TaskSource } from '../../api/byo';
import type { LocalList, StandaloneState } from '../../api/standalone';
import { t } from '../../../src/core/i18n.js';
import { useAction, StatusLine } from '../action';
import { HelpLink } from '../help/HelpSheet';
import { Button, Field, Input, Note, Select } from '../ui/ad';

interface Service { key: string; source: TaskSource; account: string; label: string }

/** Every task manager this house can link a list to, as one choice each. */
export function taskServices(state: StandaloneState): Service[] {
  const out: Service[] = [];
  if (state.todoist) out.push({ key: 'todoist', source: 'todoist', account: '', label: t('admin.solo.tasks.todoist') });
  for (const account of state.accounts ?? []) {
    if (account.provider === 'microsoft' && account.tasks) {
      out.push({ key: `microsoft_todo:${account.id}`, source: 'microsoft_todo', account: account.id,
        label: t('admin.solo.tasks.msNamed', { account: account.label || account.id }) });
    }
  }
  for (const account of state.dav_accounts ?? []) {
    out.push({ key: `caldav:${account.id}`, source: 'caldav', account: account.id,
      label: t('admin.solo.tasks.davNamed', { account: account.label || account.id }) });
  }
  return out;
}

export function sourceName(source: LocalList['source']): string {
  return source ? t(`admin.solo.tasks.source.${source}`) : '';
}

/** A linked list's line: where it is kept, how the last sync went, and its two buttons. */
export function LinkedListActions({ list, onChange }: { list: LocalList; onChange: (next: StandaloneState) => void }) {
  const { status, run } = useAction();
  if (!list.source) return null;
  return (
    <>
      <Button size="sm" variant="quiet" onClick={() => run(t('admin.solo.tasks.syncing'), async () => {
        const next = await api.syncList(list.id);
        onChange(next);
        const now = next.lists.find((item) => item.id === list.id);
        if (now?.status?.error) throw new Error(now.status.error);
        return t('admin.solo.tasks.synced');
      })}>{t('admin.solo.tasks.syncNow')}</Button>
      <Button size="sm" variant="quiet" onClick={() => run(t('admin.solo.saving'), async () => {
        onChange(await api.unlinkList(list.id));
        return t('admin.solo.tasks.unlinked', { name: list.name });
      })}>{t('admin.solo.tasks.unlink')}</Button>
      <StatusLine status={status} />
    </>
  );
}

export function TaskManagers({ state, onChange }: { state: StandaloneState; onChange: (next: StandaloneState) => void }) {
  const [token, setToken] = useState('');
  const { status, run } = useAction();
  const services = useMemo(() => taskServices(state), [state]);
  return (
    <div className="hda-solo-add" role="group" aria-label={t('admin.solo.tasks.title')}>
      <Note>
        {t('admin.solo.tasks.intro')}{' '}
        <HelpLink article="todoist">{t('admin.solo.tasks.helpTodoist')}</HelpLink>{' · '}
        <HelpLink article="microsoft-to-do">{t('admin.solo.tasks.helpMicrosoft')}</HelpLink>{' · '}
        <HelpLink article="nextcloud">{t('admin.solo.tasks.helpNextcloud')}</HelpLink>
      </Note>
      {state.todoist ? (
        <div className="hda-actions">
          <span>{t('admin.solo.tasks.todoistOn')}{state.todoist.error ? ` · ${state.todoist.error}` : ''}</span>
          <Button size="sm" variant="danger" onClick={() => run(t('admin.solo.saving'), async () => {
            onChange(await api.disconnectTodoist());
            return t('admin.solo.tasks.todoistOff');
          })}>{t('admin.solo.tasks.disconnectTodoist')}</Button>
        </div>
      ) : (
        <>
          <div className="hda-fields hda-fields--pair">
            <Field label={t('admin.solo.tasks.token')} hint={t('admin.solo.tasks.tokenHint')}>
              <Input type="password" value={token} autoComplete="off" onChange={(event) => setToken(event.target.value)} />
            </Field>
          </div>
          <div className="hda-actions">
            <Button disabled={token.trim().length < 8} onClick={() => run(t('admin.solo.tasks.connecting'), async () => {
              const answer = await api.connectTodoist(token.trim());
              setToken('');
              onChange(answer.standalone);
              return t('admin.solo.tasks.todoistConnected', { count: answer.lists.length });
            })}>{t('admin.solo.tasks.connectTodoist')}</Button>
          </div>
        </>
      )}
      <StatusLine status={status} />
      {services.length ? <LinkAList state={state} services={services} onChange={onChange} /> : null}
    </div>
  );
}

function LinkAList({ state, services, onChange }: {
  state: StandaloneState; services: Service[]; onChange: (next: StandaloneState) => void;
}) {
  const [chosen, setChosen] = useState('');
  const service = services.find((item) => item.key === chosen) ?? services[0];
  if (!service) return null;
  return (
    <>
      <div className="hda-fields hda-fields--pair">
        <Field label={t('admin.solo.tasks.from')}>
          <Select value={service.key} onChange={(event) => setChosen(event.target.value)}>
            {services.map((item) => <option key={item.key} value={item.key}>{item.label}</option>)}
          </Select>
        </Field>
      </div>
      <ListsOf key={service.key} state={state} service={service} onChange={onChange} />
    </>
  );
}

function ListsOf({ state, service, onChange }: {
  state: StandaloneState; service: Service; onChange: (next: StandaloneState) => void;
}) {
  const [lists, setLists] = useState<RemoteTaskList[] | null>(null);
  /** Which Homeframe list each of the service's lists would be kept with ('' = a new one). */
  const [into, setInto] = useState<Record<string, string>>({});
  const { status, run } = useAction();
  const free = state.lists.filter((list) => !list.source);

  useEffect(() => {
    void run(t('admin.solo.tasks.loading'), async () => {
      setLists((await api.taskLists(service.source, service.account)).lists);
      return '';
    });
  }, [service.source, service.account, run]);

  const link = (remote: RemoteTaskList, anyway = false) => run(t('admin.solo.tasks.linking'), async () => {
    const next = await api.linkList({
      source: service.source, account: service.account, remote_id: remote.remote_id,
      ...(into[remote.remote_id] ? { list_id: into[remote.remote_id] } : {}), anyway,
    });
    onChange(next);
    setLists((await api.taskLists(service.source, service.account)).lists);
    return t('admin.solo.tasks.linked', { name: remote.name });
  });

  return (
    <>
      {lists?.length === 0 ? <Note>{t('admin.solo.tasks.none')}</Note> : null}
      {lists?.length ? (
        <ul className="hda-list" aria-label={t('admin.solo.tasks.listsOf', { service: service.label })}>
          {lists.map((remote) => {
            const linked = state.lists.find((list) => list.id === remote.linked);
            return (
              <li key={remote.remote_id} className="hda-list__row">
                <span>
                  <strong>{remote.name}</strong>
                  {remote.in_home_assistant && !linked ? (
                    <span className="hda-hint"> {t('admin.solo.tasks.inHa', { entity: remote.in_home_assistant })}</span>
                  ) : null}
                </span>
                {linked ? <span className="hda-hint">{t('admin.solo.tasks.keptWith', { name: linked.name })}</span> : (
                  <>
                    <Select
                      aria-label={t('admin.solo.tasks.intoNamed', { name: remote.name })}
                      value={into[remote.remote_id] ?? ''}
                      onChange={(event) => setInto((now) => ({ ...now, [remote.remote_id]: event.target.value }))}
                    >
                      <option value="">{t('admin.solo.tasks.newList')}</option>
                      {free.map((list) => <option key={list.id} value={list.id}>{list.name}</option>)}
                    </Select>
                    <Button size="sm" aria-label={t('admin.solo.tasks.linkNamed', { name: remote.name })}
                      onClick={() => link(remote, Boolean(remote.in_home_assistant))}>
                      {remote.in_home_assistant ? t('admin.solo.tasks.linkAnyway') : t('admin.solo.tasks.link')}
                    </Button>
                  </>
                )}
              </li>
            );
          })}
        </ul>
      ) : null}
      <StatusLine status={status} />
    </>
  );
}
