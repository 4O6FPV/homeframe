/**
 * What a key or a connected assistant may do, and what assistants ask for
 * (#239; backend automation/access.py, api/assistant_access.py).
 *
 * `MayCell`: its scopes, and each scope given for a while with when it ends
 * and Take back. `AssistantRequests`: what assistants asked an adult for (more
 * access, a rule, a copy of a board), each with Approve and Turn down. An
 * assistant never approves anything itself: only these buttons, in an admin's
 * own session, do.
 */

import { useCallback, useEffect, useState } from 'react';

import {
  api, type AssistantRequest, type ContextRule, type DashboardSummary, type PanelInfo, type RoomInfo, type TemporaryScope,
} from '../../api';
import { isolate } from '../../../src/core/format.js';
import { sentence } from '../../lib/sentence';
import { t } from '../../../src/core/i18n.js';
import { StatusLine, useAction } from '../action';
import { Section } from '../Shell';
import { Button, Check, ChipAction, Chip, FieldGroup, Field, Select } from '../ui/ad';
import { actionPhrase, scopePhrase, triggerPhrase } from '../rules/phrases';
import { scopeLabel, when } from './ApiKeys';

/** How long an approval lasts, in hours; 0 is until taken back. */
const DURATIONS: number[] = [1, 4, 24, 168, 0];

function durationLabel(hours: number): string {
  if (hours === 0) return t('admin.automation.access.forGood');
  if (hours === 1) return t('admin.automation.access.anHour');
  if (hours === 24) return t('admin.automation.access.aDay');
  if (hours === 168) return t('admin.automation.access.aWeek');
  return t('admin.automation.access.hours', { count: hours });
}

/** The scopes it holds, and those it holds for a while, each with Take back. */
export function MayCell({ name, scopes, temporary, busy, onTakeBack }: {
  name: string;
  scopes: string[];
  temporary?: TemporaryScope[];
  busy: boolean;
  onTakeBack: (scope: string) => void;
}) {
  const timed = temporary ?? [];
  return (
    <div className="grid gap-2xs">
      <span>{scopes.length ? scopes.map(scopeLabel).join(', ') : t('admin.automation.nothing')}</span>
      {timed.length ? (
        <span className="flex flex-wrap gap-2xs">
          {timed.map((grant) => (
            <Chip key={grant.scope} tone="accent">
              {t('admin.automation.access.until', { scope: scopeLabel(grant.scope), when: when(grant.until) })}
              {busy ? null : (
                <ChipAction
                  label={t('admin.automation.access.takeBackNamed', { scope: scopeLabel(grant.scope), name })}
                  onClick={() => onTakeBack(grant.scope)}
                >
                  ×
                </ChipAction>
              )}
            </Chip>
          ))}
        </span>
      ) : null}
    </div>
  );
}

/** Take a scope back from a key or an assistant, at once. */
export function useTakeBack(reload: () => void) {
  const action = useAction();
  const takeBack = (id: string, name: string, scope: string) =>
    action.run(t('admin.automation.saving'), async () => {
      await api.takeBackAccess(id, scope);
      reload();
      return t('admin.automation.access.tookBack', { scope: scopeLabel(scope), name: isolate(name) });
    });
  return { ...action, takeBack };
}

function RuleLines({ request }: { request: AssistantRequest }) {
  const rule = request.rule as unknown as ContextRule | undefined;
  if (!rule) return null;
  const names = request.names ?? {};
  // The rule's phrases read names from these lists; a request carries only what it points at.
  const boards = (names.board && rule.action?.dashboard_id
    ? [{ id: rule.action.dashboard_id, name: names.board }] : []) as unknown as DashboardSummary[];
  const rooms = (names.room && rule.scope?.room_id
    ? [{ id: rule.scope.room_id, name: names.room }] : []) as unknown as RoomInfo[];
  const panels = (names.panel && rule.scope?.panel_id
    ? [{ id: rule.scope.panel_id, name: names.panel }] : []) as unknown as PanelInfo[];
  // Who must be home or away, the board presence rules' way of saying it, by the names people go by.
  const people = names.people ?? {};
  const who = (condition: { entity_id?: string | null }) => isolate(people[condition.entity_id ?? ''] ?? '');
  const conditions = (rule.conditions ?? []).filter((c) => c.type === 'entity_state' && people[c.entity_id ?? '']);
  const home = conditions.filter((c) => c.state === 'home').map(who);
  const away = conditions.filter((c) => c.state_not === 'home').map(who);
  return (
    <>
      <p className="m-0 text-sm">
        {sentence('admin.automation.requests.rule', {
          name: isolate(String(rule.name ?? '')), when: triggerPhrase(rule), action: actionPhrase(rule, boards),
          where: scopePhrase(rule, rooms, panels),
        })}
      </p>
      {home.length ? <p className="m-0 text-sm">{t('admin.automation.requests.ruleHome', { people: home.join(', ') })}</p> : null}
      {away.length ? <p className="m-0 text-sm">{t('admin.automation.requests.ruleAway', { people: away.join(', ') })}</p> : null}
    </>
  );
}

function RequestCard({ request, busy, onApprove, onDeny }: {
  request: AssistantRequest;
  busy: boolean;
  onApprove: (request: AssistantRequest, body: { scopes?: string[]; hours?: number | null }) => void;
  onDeny: (request: AssistantRequest) => void;
}) {
  const asked = request.scopes ?? [];
  const [ticked, setTicked] = useState<string[]>(asked);
  const [hours, setHours] = useState<number>(request.hours ?? 1);
  // The hours it asked for are offered as they are, beside the usual ones.
  const durations = [...new Set([...(request.hours ? [request.hours] : []), ...DURATIONS])]
    .sort((a, b) => (a || Infinity) - (b || Infinity));
  const idPrefix = `assistant-request-${request.id}`;
  return (
    <li className="grid gap-sm border-b border-rule py-sm last:border-b-0">
      <p className="m-0">
        <strong dir="auto">{request.name}</strong>{' '}
        <span className="text-sm text-ink-2">
          {request.owner_kind === 'key' ? t('admin.automation.requests.byKey') : t('admin.automation.requests.byAssistant')}
          {' · '}{when(request.created_at)}
        </span>
      </p>
      {request.kind === 'access' ? (
        <>
          <p className="m-0 text-sm">
            {request.hours
              ? t('admin.automation.requests.accessFor', { scopes: asked.map(scopeLabel).join(', '), hours: request.hours })
              : t('admin.automation.requests.access', { scopes: asked.map(scopeLabel).join(', ') })}
          </p>
          <FieldGroup legend={t('admin.automation.requests.give')}>
            {asked.map((scope) => (
              <div key={scope} className="grid gap-xs">
                <Check
                  id={`${idPrefix}-${scope}`}
                  label={scopeLabel(scope)}
                  checked={ticked.includes(scope)}
                  aria-describedby={`${idPrefix}-${scope}-hint`}
                  onChange={(event) => setTicked(event.target.checked ? [...ticked, scope] : ticked.filter((s) => s !== scope))}
                />
                <span id={`${idPrefix}-${scope}-hint`} className="text-sm text-ink-2">{t(`admin.automation.scope.${scope}.hint`)}</span>
              </div>
            ))}
          </FieldGroup>
          <Field label={t('admin.automation.requests.howLong')} htmlFor={`${idPrefix}-hours`}>
            <Select id={`${idPrefix}-hours`} value={String(hours)} onChange={(event) => setHours(Number(event.target.value))}>
              {durations.map((value) => <option key={value} value={value}>{durationLabel(value)}</option>)}
            </Select>
          </Field>
        </>
      ) : request.kind === 'rule' ? (
        <RuleLines request={request} />
      ) : (
        <p className="m-0 text-sm">
          {t('admin.automation.requests.copy', {
            board: isolate(request.board_name ?? ''),
            name: isolate(request.copy_name || t('admin.automation.requests.copyDefault', { board: request.board_name ?? '' })),
          })}
        </p>
      )}
      {request.reason ? <p className="m-0 text-sm">{t('admin.automation.requests.why', { reason: isolate(request.reason) })}</p> : null}
      <div className="hda-row">
        <Button
          size="sm" variant="primary" disabled={busy || (request.kind === 'access' && !ticked.length)}
          aria-label={t('admin.automation.requests.approveNamed', { name: request.name })}
          onClick={() => onApprove(request, request.kind === 'access' ? { scopes: ticked, hours: hours || null } : {})}
        >
          {t('admin.automation.requests.approve')}
        </Button>
        <Button size="sm" variant="quiet" disabled={busy}
          aria-label={t('admin.automation.requests.denyNamed', { name: request.name })}
          onClick={() => onDeny(request)}>
          {t('admin.automation.requests.deny')}
        </Button>
      </div>
    </li>
  );
}

/**
 * What assistants asked for, waiting. Shown only while something waits (and
 * not at all on a server that does not know requests), on Settings → API and
 * assistants and in the household inbox.
 */
export function AssistantRequests({ onDecided }: { onDecided?: () => void }) {
  const [requests, setRequests] = useState<AssistantRequest[] | null>(null);
  const { status, run, busy } = useAction();
  const load = useCallback(() => {
    Promise.resolve()
      .then(() => api.listAssistantRequests())
      .then((said) => setRequests(said?.requests ?? null))
      .catch(() => setRequests(null));
  }, []);
  useEffect(() => {
    load();
    const timer = window.setInterval(load, 60_000);
    return () => window.clearInterval(timer);
  }, [load]);

  const approve = (request: AssistantRequest, body: { scopes?: string[]; hours?: number | null }) =>
    run(t('admin.automation.saving'), async () => {
      await api.approveAssistantRequest(request.id, body);
      load();
      onDecided?.();
      return t('admin.automation.requests.approved', { name: isolate(request.name) });
    });
  const deny = (request: AssistantRequest) =>
    run(t('admin.automation.saving'), async () => {
      await api.denyAssistantRequest(request.id);
      load();
      return t('admin.automation.requests.denied', { name: isolate(request.name) });
    });

  if (!requests?.length && !status) return null;
  return (
    <Section id="assistant-requests" title={t('admin.automation.requests.title')} hint={t('admin.automation.requests.hint')}>
      {requests?.length ? (
        <ul className="m-0 list-none p-0" aria-label={t('admin.automation.requests.title')}>
          {requests.map((request) => (
            <RequestCard key={request.id} request={request} busy={busy} onApprove={approve} onDeny={deny} />
          ))}
        </ul>
      ) : null}
      <StatusLine status={status} />
    </Section>
  );
}
