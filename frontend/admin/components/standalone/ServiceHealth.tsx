/**
 * Every connected service and how it is doing, in one list (backend
 * standalone/health.py): iCloud, Nextcloud and CalDAV accounts, Todoist,
 * Microsoft To Do and Paperless-ngx. Shown only when something is connected.
 */

import { useEffect, useState } from 'react';

import { api } from '../../api';
import type { ServiceConnection } from '../../api/byo';
import type { StandaloneState } from '../../api/standalone';
import { t } from '../../../src/core/i18n.js';
import { HelpLink } from '../help/HelpSheet';
import { Section } from '../Shell';
import { Chip, type ChipTone } from '../ui/ad';

const TONE: Record<ServiceConnection['state'], ChipTone> = { ok: 'ok', degraded: 'alert', needs: 'warn' };

export function ServiceHealth({ state }: { state: StandaloneState }) {
  const [items, setItems] = useState<ServiceConnection[]>([]);
  // Asked again whenever what is connected (or a sync's result) changes.
  useEffect(() => {
    let stopped = false;
    // Inside the promise: a caller that cannot ask (an older server) shows no section.
    Promise.resolve()
      .then(() => api.serviceHealth())
      .then((answer) => { if (!stopped) setItems(answer.connections); })
      .catch(() => { if (!stopped) setItems([]); });
    return () => { stopped = true; };
  }, [state]);
  if (!items.length) return null;
  return (
    <Section id="standalone-connections" title={t('admin.solo.health.title')} hint={t('admin.solo.health.hint')}>
      <ul className="hda-list" aria-label={t('admin.solo.health.title')}>
        {items.map((item) => (
          <li key={item.id} className="hda-list__row hda-solo-cal">
            <span className="hda-solo-cal__lead">
              <strong>{item.name}{item.label ? ` · ${item.label}` : ''}</strong>
              <span className="hda-hint">{[item.message, item.fix].filter(Boolean).join(' ')}</span>
            </span>
            <Chip tone={TONE[item.state]}>{t(`admin.solo.health.${item.state}`)}</Chip>
            <HelpLink article={item.help}>{t('admin.solo.health.help')}</HelpLink>
          </li>
        ))}
      </ul>
    </Section>
  );
}
