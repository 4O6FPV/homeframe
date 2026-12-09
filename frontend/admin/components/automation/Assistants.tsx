/**
 * Settings → API and assistants: AI assistants (the MCP server, backend
 * api/mcp.py). Whether the feature is on, the address an assistant is given,
 * how to connect one, and the ones that signed in by themselves (OAuth,
 * backend api/oauth.py), each with Disconnect. Switching the feature on is
 * Features' business, so it is switched in one place; this says where.
 */

import { useState } from 'react';

import { api, type AutomationKeys, type ConnectedAssistant } from '../../api';
import { copyText } from '../../lib/utils';
import { useServerOrigin } from '../../lib/serverOrigin';
import { isolate } from '../../../src/core/format.js';
import { t } from '../../../src/core/i18n.js';
import { StatusLine, useAction } from '../action';
import { Section } from '../Shell';
import { Button, Chip, Note, Status, Table } from '../ui/ad';
import { confirmDialog } from '../ui/confirm';
import { scopeLabel, when } from './ApiKeys';

export function Assistants({ state, reload }: { state: AutomationKeys | null; reload: () => void }) {
  const origin = useServerOrigin();
  const [copied, setCopied] = useState<boolean | null>(null);
  const { status, run, busy } = useAction();
  if (state === null) return null;
  const on = state.mcp.enabled;
  const address = origin + state.mcp.path;
  const connected = state.assistants ?? [];

  const disconnect = (assistant: ConnectedAssistant) =>
    run(t('admin.automation.connected.disconnecting'), async () => {
      const agreed = await confirmDialog({
        title: t('admin.automation.connected.confirmTitle', { name: isolate(assistant.name) }),
        body: t('admin.automation.connected.confirmBody'),
        action: t('admin.automation.connected.disconnect'),
      });
      if (!agreed) return t('admin.automation.nothingChanged');
      await api.disconnectAssistant(assistant.id);
      reload();
      return t('admin.automation.connected.disconnected', { name: isolate(assistant.name) });
    });

  return (
    <Section
      id="automation-assistants"
      title={t('admin.automation.assistants.title')}
      hint={t('admin.automation.assistants.hint')}
      actions={<Chip tone={on ? 'live' : 'idle'}>{on ? t('admin.automation.assistants.on') : t('admin.automation.assistants.off')}</Chip>}
    >
      {on ? (
        <>
          <ol className="m-0 grid max-w-(--measure) gap-xs ps-lg text-sm text-ink-2">
            <li>{t('admin.automation.assistants.step.server')}</li>
            <li>{t('admin.automation.assistants.step.signIn')}</li>
            <li>{t('admin.automation.assistants.step.keyInstead')}</li>
          </ol>
          <div className="grid gap-xs">
            <span className="text-sm font-medium text-ink">{t('admin.automation.assistants.address')}</span>
            <code className="block rounded-(--radius-chip) bg-paper-3 px-md py-sm font-mono text-sm text-ink select-all [overflow-wrap:anywhere]">
              {address}
            </code>
            <div className="hda-row">
              <Button size="sm" onClick={async () => setCopied(await copyText(address))}>
                {t('admin.automation.assistants.copy')}
              </Button>
              <Status
                className="hda-grow"
                status={copied === null ? null : copied
                  ? { tone: 'ok', message: t('admin.automation.revealed.copied') }
                  : { tone: 'error', message: t('admin.automation.revealed.copyFailed') }}
              />
            </div>
          </div>
          <Note>{t('admin.automation.assistants.safety')}</Note>
        </>
      ) : (
        <Note>
          {t('admin.automation.assistants.offNote')}{' '}
          <a href={`#/features/${state.mcp.feature}`}>{t('admin.automation.assistants.turnOn')}</a>
        </Note>
      )}
      {connected.length ? (
        <>
          <h3 className="m-0 text-sm font-medium text-ink">{t('admin.automation.connected.title')}</h3>
          <Table>
            <thead>
              <tr>
                <th scope="col">{t('admin.automation.col.name')}</th>
                <th scope="col">{t('admin.automation.col.may')}</th>
                <th scope="col" className="hda-table__hug">{t('admin.automation.col.lastUsed')}</th>
                <th scope="col" className="hda-table__hug">
                  <span className="sr-only">{t('admin.automation.connected.disconnect')}</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {connected.map((assistant) => (
                <tr key={assistant.id}>
                  <td dir="auto">
                    {assistant.name}
                    {assistant.approved_by ? (
                      <span className="block text-sm text-ink-2">
                        {t('admin.automation.connected.approvedBy', { name: isolate(assistant.approved_by) })}
                      </span>
                    ) : null}
                  </td>
                  <td className="text-ink-2">
                    {assistant.scopes.length ? assistant.scopes.map(scopeLabel).join(', ') : t('admin.automation.nothing')}
                  </td>
                  <td className="hda-table__hug text-ink-2">{when(assistant.last_used_at)}</td>
                  <td className="hda-table__hug">
                    <Button size="sm" variant="danger" disabled={busy}
                      aria-label={t('admin.automation.connected.disconnectNamed', { name: assistant.name })}
                      onClick={() => disconnect(assistant)}>
                      {t('admin.automation.connected.disconnect')}
                    </Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </Table>
        </>
      ) : null}
      <StatusLine status={status} />
    </Section>
  );
}
