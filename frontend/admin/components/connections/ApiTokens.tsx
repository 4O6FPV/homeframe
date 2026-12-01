import { useCallback, useEffect, useState } from 'react';

import { api, ApiError, type ApiToken } from '../../api';
import { copyText, goTo } from '../../lib/utils';
import { StatusLine, useAction } from '../action';
import { Section } from '../Shell';
import { Button, Empty, EmptyState, Field, Input, Note, Status, Table } from '../ui/ad';
import { confirmDialog } from '../ui/confirm';
import { ActionRow, StateChip } from './shared';
import { isolate } from '../../../src/core/format.js';
import { formatLocale } from '../../../src/core/i18n.js';

// --- Home Assistant integration (API tokens) ----------------------------------

/** "2026-08-19T14:02:11+00:00" → "19 Aug, 14:02" in the viewer's own clock. */
function when(iso: string | null): string {
  if (!iso) return 'Never';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString(formatLocale(), { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
}

/**
 * The tokens Home Assistant's Homeframe integration signs in with. Made here,
 * shown once, revoked here; each is good for the integration's API only (its
 * services and its list of screens), never the admin.
 */
export function ApiTokens() {
  const [tokens, setTokens] = useState<ApiToken[] | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [name, setName] = useState('Home Assistant');
  const [made, setMade] = useState<{ name: string; token: string } | null>(null);
  const [copied, setCopied] = useState<boolean | null>(null);
  const { status, run, busy } = useAction();

  const load = useCallback(() => {
    setLoadError(null);
    api
      .listApiTokens()
      .then((body) => setTokens(body.tokens))
      .catch((problem) => setLoadError((problem as ApiError).message));
  }, []);
  useEffect(load, [load]);

  const create = () =>
    run('Making a token…', async () => {
      const body = await api.createApiToken(name.trim());
      setMade({ name: body.name, token: body.token });
      setCopied(null);
      load();
      return `Made "${isolate(body.name)}". Copy it now: it is not shown again.`;
    });

  const revoke = (token: ApiToken) =>
    run('Revoking…', async () => {
      const agreed = await confirmDialog({
        title: `Revoke "${isolate(token.name)}"?`,
        body: 'Home Assistant stops reaching the screens with it at once, and asks for a new token.',
        action: 'Revoke',
      });
      if (!agreed) return 'Nothing changed.';
      await api.revokeApiToken(token.id);
      load();
      return `Revoked "${isolate(token.name)}".`;
    });

  const state = tokens && tokens.length > 0 ? (tokens.some((t) => t.last_used_at) ? 'connected' : 'configured') : 'unconfigured';

  return (
    <Section
      id="connection-api-tokens"
      title="Home Assistant integration"
      hint="Connects Home Assistant to Homeframe for automations: alerts, cameras, messages and announcements on the screens. Install the Homeframe integration in Home Assistant (Settings → Marketplace, or HACS on older versions), make a token here and paste it there. A token opens the integration's services and nothing else."
      actions={<StateChip state={state} detail={null} />}
    >
      {loadError ? (
        <div className="hda-row">
          <Status status={{ tone: 'error', message: `Could not read the tokens: ${loadError}` }} className="hda-grow" />
          <Button onClick={load}>Try again</Button>
        </div>
      ) : tokens === null ? null : tokens.length === 0 ? (
        <EmptyState
          title="No tokens yet"
          action={<Button variant="primary" onClick={() => goTo('api-token-name')}>Make a token</Button>}
        >
          A token lets Home Assistant's Homeframe integration reach the screens.
        </EmptyState>
      ) : (
        <Table>
          <thead>
            <tr>
              <th scope="col">Name</th>
              <th scope="col" className="hda-table__hug">Made</th>
              <th scope="col" className="hda-table__hug">Last used</th>
              <th scope="col" className="hda-table__hug"><span className="sr-only">Revoke</span></th>
            </tr>
          </thead>
          <tbody>
            {tokens.map((token) => (
              <tr key={token.id}>
                <td dir="auto">{token.name}</td>
                <td className="hda-table__hug text-ink-2"><time dateTime={token.created_at}>{when(token.created_at)}</time></td>
                <td className="hda-table__hug text-ink-2">{when(token.last_used_at)}</td>
                <td className="hda-table__hug">
                  <Button size="sm" variant="danger" disabled={busy} onClick={() => revoke(token)}>Revoke</Button>
                </td>
              </tr>
            ))}
          </tbody>
        </Table>
      )}

      {made ? (
        <div className="hda-surface grid gap-sm" role="region" aria-label={`API token ${isolate(made.name)}`}>
          <p className="m-0 max-w-(--measure) text-sm text-ink-2">
            The token for <bdi>{made.name}</bdi>. It cannot be shown again: paste it into Home Assistant's Homeframe setup now, or
            revoke it and make another.
          </p>
          <code
            className="block rounded-(--radius-chip) bg-paper-3 px-md py-sm font-mono text-sm leading-normal text-ink select-all [overflow-wrap:anywhere]"
            data-testid="api-token"
          >
            {made.token}
          </code>
          <div className="hda-row">
            <Button size="sm" onClick={async () => setCopied(await copyText(made.token))}>Copy token</Button>
            <Button size="sm" variant="quiet" onClick={() => setMade(null)}>Done</Button>
            <Status
              className="hda-grow"
              status={
                copied === null ? null
                  : copied ? { tone: 'ok', message: 'Token copied.' }
                    : { tone: 'error', message: 'This browser would not copy it — select the text above and copy it by hand.' }
              }
            />
          </div>
        </div>
      ) : null}

      <div className="hda-fields">
        <Field label="New token's name" hint="Says where it is used, so it can be revoked on its own later.">
          <Input id="api-token-name" value={name} maxLength={64} autoComplete="off" onChange={(event) => setName(event.target.value)} />
        </Field>
      </div>
      <ActionRow>
        <Button variant="primary" disabled={!name.trim() || busy} onClick={create} state={busy ? 'loading' : 'idle'}>
          New token
        </Button>
      </ActionRow>
      {tokens && tokens.length > 0 && !tokens.some((t) => t.last_used_at) ? (
        <Note>No token has been used yet. In Home Assistant: Settings → Devices &amp; services → Add integration → Homeframe.</Note>
      ) : null}
      <StatusLine status={status} />
    </Section>
  );
}
