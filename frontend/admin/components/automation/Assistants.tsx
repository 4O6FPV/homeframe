/**
 * Settings → API and assistants: AI assistants (the MCP server, backend
 * api/mcp.py). Whether the feature is on, the address an assistant is given,
 * and how to connect one. Switching it on is Features' business, so it is
 * switched in one place; this says where.
 */

import { useState } from 'react';

import type { AutomationKeys } from '../../api';
import { copyText } from '../../lib/utils';
import { useServerOrigin } from '../../lib/serverOrigin';
import { t } from '../../../src/core/i18n.js';
import { Section } from '../Shell';
import { Button, Chip, Note, Status } from '../ui/ad';

export function Assistants({ state }: { state: AutomationKeys | null }) {
  const origin = useServerOrigin();
  const [copied, setCopied] = useState<boolean | null>(null);
  if (state === null) return null;
  const on = state.mcp.enabled;
  const address = origin + state.mcp.path;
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
            <li>{t('admin.automation.assistants.step.key')}</li>
            <li>{t('admin.automation.assistants.step.server')}</li>
            <li>{t('admin.automation.assistants.step.header')}</li>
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
    </Section>
  );
}
