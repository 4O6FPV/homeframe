/**
 * Settings → API and assistants: the keys scripts, webhooks and AI assistants
 * sign in with (backend api/automation_keys.py; docs/AUTOMATION-API.md).
 *
 * A key holds scopes, ticked here; Delete and TVs are never ticked for a new
 * key. A key, its webhook's address and its signing secret are shown once, when
 * they are made. Revoking stops a key at once. The rows say when each key was
 * last used, so an unused one is easy to find and revoke.
 */

import { useCallback, useEffect, useState } from 'react';

import { api, ApiError, type AutomationKey, type AutomationKeyMade, type AutomationKeys } from '../../api';
import { goTo } from '../../lib/utils';
import { useServerOrigin } from '../../lib/serverOrigin';
import { isolate } from '../../../src/core/format.js';
import { formatLocale, t } from '../../../src/core/i18n.js';
import { StatusLine, useAction } from '../action';
import { Section } from '../Shell';
import { Button, Check, EmptyState, Field, FieldGroup, Input, Note, Status, Table } from '../ui/ad';
import { confirmDialog } from '../ui/confirm';
import { MayCell, useTakeBack } from './Access';
import { Revealed, type Secret } from './Revealed';

/** "2026-08-19T14:02:11+00:00" → "Aug 19, 2:02 PM" in the viewer's own clock. */
export function when(iso: string | null): string {
  if (!iso) return t('admin.automation.never');
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString(formatLocale(), { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' });
}

export function scopeLabel(id: string): string {
  return t(`admin.automation.scope.${id}.label`);
}

/** The scope checkboxes: a fieldset, each scope with what it allows. */
export function ScopePicker({ scopes, chosen, onChange, idPrefix }: {
  scopes: AutomationKeys['scopes'];
  chosen: string[];
  onChange: (next: string[]) => void;
  idPrefix: string;
}) {
  return (
    <FieldGroup legend={t('admin.automation.scopes.legend')} hint={t('admin.automation.scopes.hint')}>
      {scopes.map((scope) => (
        <div key={scope.id} className="grid gap-xs">
          <Check
            id={`${idPrefix}-${scope.id}`}
            label={scopeLabel(scope.id)}
            checked={chosen.includes(scope.id)}
            aria-describedby={`${idPrefix}-${scope.id}-hint`}
            onChange={(event) => onChange(event.target.checked
              ? [...chosen, scope.id]
              : chosen.filter((id) => id !== scope.id))}
          />
          <span id={`${idPrefix}-${scope.id}-hint`} className="text-sm text-ink-2">
            {t(`admin.automation.scope.${scope.id}.hint`)}
          </span>
        </div>
      ))}
    </FieldGroup>
  );
}

function revealedOf(made: AutomationKeyMade, origin: string): Secret[] {
  const out: Secret[] = [];
  if (made.token) out.push({ label: t('admin.automation.revealed.key'), value: made.token });
  if (made.webhook_path) out.push({ label: t('admin.automation.revealed.webhook'), value: origin + made.webhook_path });
  if (made.webhook_secret) out.push({ label: t('admin.automation.revealed.secret'), value: made.webhook_secret });
  return out;
}

export function ApiKeys({ state, reload }: { state: AutomationKeys | null; reload: () => void }) {
  const origin = useServerOrigin();
  const [name, setName] = useState('');
  const [chosen, setChosen] = useState<string[] | null>(null);
  const [webhook, setWebhook] = useState(false);
  const [signed, setSigned] = useState(false);
  const [made, setMade] = useState<{ name: string; secrets: Secret[] } | null>(null);
  const [editing, setEditing] = useState<{ id: string; scopes: string[] } | null>(null);
  const { status, run, busy } = useAction();
  const access = useTakeBack(reload);

  const defaults = state ? state.scopes.filter((s) => s.default).map((s) => s.id) : [];
  const picked = chosen ?? defaults;

  const create = () =>
    run(t('admin.automation.making'), async () => {
      const body = await api.createAutomationKey({ name: name.trim(), scopes: picked, webhook, signed: webhook && signed });
      setMade({ name: body.name, secrets: revealedOf(body, origin) });
      setName('');
      setChosen(null);
      setWebhook(false);
      setSigned(false);
      reload();
      return t('admin.automation.made', { name: isolate(body.name) });
    });

  const saveScopes = (key: AutomationKey, scopes: string[]) =>
    run(t('admin.automation.saving'), async () => {
      await api.changeAutomationKey(key.id, { scopes });
      setEditing(null);
      reload();
      return t('admin.automation.saved', { name: isolate(key.name) });
    });

  const newWebhook = (key: AutomationKey, sign: boolean) =>
    run(t('admin.automation.saving'), async () => {
      if (key.webhook) {
        const agreed = await confirmDialog({
          title: t('admin.automation.webhook.replaceTitle', { name: isolate(key.name) }),
          body: t('admin.automation.webhook.replaceBody'),
          action: t('admin.automation.webhook.replace'),
        });
        if (!agreed) return t('admin.automation.nothingChanged');
      }
      const body = await api.newAutomationWebhook(key.id, sign);
      setMade({ name: key.name, secrets: revealedOf(body, origin) });
      reload();
      return t('admin.automation.webhook.made', { name: isolate(key.name) });
    });

  const removeWebhook = (key: AutomationKey) =>
    run(t('admin.automation.saving'), async () => {
      await api.removeAutomationWebhook(key.id);
      reload();
      return t('admin.automation.webhook.removed', { name: isolate(key.name) });
    });

  const revoke = (key: AutomationKey) =>
    run(t('admin.automation.revoking'), async () => {
      const agreed = await confirmDialog({
        title: t('admin.automation.revoke.title', { name: isolate(key.name) }),
        body: t('admin.automation.revoke.body'),
        action: t('admin.automation.revoke.action'),
      });
      if (!agreed) return t('admin.automation.nothingChanged');
      await api.revokeAutomationKey(key.id);
      reload();
      return t('admin.automation.revoked', { name: isolate(key.name) });
    });

  return (
    <Section id="automation-keys" title={t('admin.automation.keys.title')} hint={t('admin.automation.keys.hint')}>
      {state === null ? null : state.keys.length === 0 ? (
        <EmptyState
          title={t('admin.automation.keys.emptyTitle')}
          action={<Button variant="primary" onClick={() => goTo('automation-key-name')}>{t('admin.automation.keys.make')}</Button>}
        >
          {t('admin.automation.keys.empty')}
        </EmptyState>
      ) : (
        <Table>
          <thead>
            <tr>
              <th scope="col">{t('admin.automation.col.name')}</th>
              <th scope="col">{t('admin.automation.col.may')}</th>
              <th scope="col" className="hda-table__hug">{t('admin.automation.col.lastUsed')}</th>
              <th scope="col" className="hda-table__hug"><span className="sr-only">{t('admin.automation.col.actions')}</span></th>
            </tr>
          </thead>
          <tbody>
            {state.keys.map((key) => (
              <tr key={key.id}>
                <td dir="auto">
                  {key.name}
                  {key.webhook ? (
                    <span className="block text-sm text-ink-2">
                      {key.webhook_signed ? t('admin.automation.webhook.signed') : t('admin.automation.webhook.plain')}
                    </span>
                  ) : null}
                </td>
                <td className="text-ink-2">
                  {editing?.id === key.id ? (
                    <div className="grid gap-sm">
                      <ScopePicker
                        scopes={state.scopes}
                        chosen={editing.scopes}
                        idPrefix={`automation-edit-${key.id}`}
                        onChange={(scopes) => setEditing({ id: key.id, scopes })}
                      />
                      <div className="hda-row">
                        <Button size="sm" variant="primary" disabled={busy} onClick={() => saveScopes(key, editing.scopes)}>
                          {t('admin.automation.save')}
                        </Button>
                        <Button size="sm" variant="quiet" onClick={() => setEditing(null)}>{t('admin.automation.cancel')}</Button>
                      </div>
                    </div>
                  ) : (
                    <MayCell name={key.name} scopes={key.scopes} temporary={key.temporary} busy={busy || access.busy}
                      onTakeBack={(scope) => access.takeBack(key.id, key.name, scope)} />
                  )}
                </td>
                <td className="hda-table__hug text-ink-2">{when(key.last_used_at)}</td>
                <td className="hda-table__hug">
                  <div className="hda-row">
                    <Button size="sm" disabled={busy} aria-label={t('admin.automation.editNamed', { name: key.name })}
                      onClick={() => setEditing({ id: key.id, scopes: key.scopes })}>
                      {t('admin.automation.edit')}
                    </Button>
                    <Button size="sm" disabled={busy} aria-label={t('admin.automation.webhook.newNamed', { name: key.name })}
                      onClick={() => newWebhook(key, key.webhook ? key.webhook_signed : false)}>
                      {key.webhook ? t('admin.automation.webhook.renew') : t('admin.automation.webhook.add')}
                    </Button>
                    {key.webhook ? (
                      <Button size="sm" variant="quiet" disabled={busy}
                        aria-label={t('admin.automation.webhook.removeNamed', { name: key.name })}
                        onClick={() => removeWebhook(key)}>
                        {t('admin.automation.webhook.remove')}
                      </Button>
                    ) : null}
                    <Button size="sm" variant="danger" disabled={busy}
                      aria-label={t('admin.automation.revoke.named', { name: key.name })}
                      onClick={() => revoke(key)}>
                      {t('admin.automation.revoke.action')}
                    </Button>
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </Table>
      )}

      {made ? <Revealed name={made.name} secrets={made.secrets} onDone={() => setMade(null)} /> : null}

      {state ? (
        <>
          <div className="hda-fields">
            <Field label={t('admin.automation.new.name')} hint={t('admin.automation.new.nameHint')}>
              <Input id="automation-key-name" value={name} maxLength={64} autoComplete="off"
                placeholder={t('admin.automation.new.placeholder')}
                onChange={(event) => setName(event.target.value)} />
            </Field>
          </div>
          <ScopePicker scopes={state.scopes} chosen={picked} onChange={setChosen} idPrefix="automation-new" />
          <FieldGroup legend={t('admin.automation.webhook.legend')} hint={t('admin.automation.webhook.hint')}>
            <Check label={t('admin.automation.webhook.want')} checked={webhook}
              onChange={(event) => setWebhook(event.target.checked)} />
            <Check label={t('admin.automation.webhook.sign')} checked={webhook && signed} disabled={!webhook}
              onChange={(event) => setSigned(event.target.checked)} />
          </FieldGroup>
          {picked.includes('delete') ? <Note tone="alert">{t('admin.automation.deleteWarning')}</Note> : null}
          <div className="hda-row">
            <Button variant="primary" disabled={!name.trim() || busy} onClick={create} state={busy ? 'loading' : 'idle'}>
              {t('admin.automation.keys.new')}
            </Button>
          </div>
        </>
      ) : null}
      <StatusLine status={status} />
      <StatusLine status={access.status} />
    </Section>
  );
}

/** The section's data: the keys, the scopes and whether assistants are on. */
export function useAutomationKeys(): [AutomationKeys | null, string | null, () => void] {
  const [state, setState] = useState<AutomationKeys | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => {
    setError(null);
    api.listAutomationKeys()
      .then(setState)
      .catch((problem) => setError((problem as ApiError).message));
  }, []);
  useEffect(load, [load]);
  return [state, error, load];
}

export function LoadError({ error, retry }: { error: string; retry: () => void }) {
  return (
    <div className="hda-row">
      <Status status={{ tone: 'error', message: t('admin.automation.loadFailed', { error }) }} className="hda-grow" />
      <Button onClick={retry}>{t('admin.automation.tryAgain')}</Button>
    </div>
  );
}
