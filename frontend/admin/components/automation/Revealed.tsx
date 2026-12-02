/**
 * The one time a key, a webhook's address or its signing secret is shown
 * (backend api/automation_keys.py keeps only digests): each with its own Copy
 * button, and Done to put it away.
 */

import { useState } from 'react';

import { copyText } from '../../lib/utils';
import { t } from '../../../src/core/i18n.js';
import { Button, Status } from '../ui/ad';

export interface Secret {
  /** What it is, said above it: "The key", "The webhook's address". */
  label: string;
  value: string;
}

export function Revealed({ name, secrets, onDone }: { name: string; secrets: Secret[]; onDone: () => void }) {
  const [copied, setCopied] = useState<{ label: string; ok: boolean } | null>(null);
  return (
    <div className="hda-surface grid gap-sm" role="region" aria-label={t('admin.automation.revealed.region', { name })}>
      <p className="m-0 max-w-(--measure) text-sm text-ink-2">{t('admin.automation.revealed.once', { name })}</p>
      {secrets.map((secret) => (
        <div key={secret.label} className="grid gap-xs">
          <span className="text-sm font-medium text-ink">{secret.label}</span>
          <code
            className="block rounded-(--radius-chip) bg-paper-3 px-md py-sm font-mono text-sm leading-normal text-ink select-all [overflow-wrap:anywhere]"
            data-testid="automation-secret"
          >
            {secret.value}
          </code>
          <div className="hda-row">
            <Button
              size="sm"
              aria-label={t('admin.automation.revealed.copyNamed', { what: secret.label })}
              onClick={async () => setCopied({ label: secret.label, ok: await copyText(secret.value) })}
            >
              {t('admin.automation.revealed.copy')}
            </Button>
            {copied?.label === secret.label ? (
              <Status
                className="hda-grow"
                status={copied.ok
                  ? { tone: 'ok', message: t('admin.automation.revealed.copied') }
                  : { tone: 'error', message: t('admin.automation.revealed.copyFailed') }}
              />
            ) : null}
          </div>
        </div>
      ))}
      <div className="hda-row">
        <Button size="sm" variant="quiet" onClick={onDone}>{t('admin.automation.revealed.done')}</Button>
      </div>
    </div>
  );
}
