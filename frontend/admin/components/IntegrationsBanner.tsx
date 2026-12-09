/**
 * Home's banner when a service a screen relies on is broken (#132): Immich
 * down while the walls rest on its photos, Home Assistant gone while every
 * screen shows its rooms. Home hands it the read its own list is counted
 * from (backend api/integrations.py `broken_on_screens`), so the two agree;
 * on its own it reads once. The Integrations page has the detail and each
 * one's "Fix it".
 */

import { useEffect, useState } from 'react';

import { api } from '../api';
import type { IntegrationsView } from '../api';
import { t } from '../../src/core/i18n.js';
import { problemSentence } from '../lib/integrations';

export function IntegrationsBanner({ view: given }: { view?: IntegrationsView | null } = {}) {
  const [read, setRead] = useState<IntegrationsView | null>(null);
  const reads = given === undefined;
  useEffect(() => {
    if (!reads) return undefined;
    let live = true;
    // A failed read is no banner: Home's own rows still say what they know.
    Promise.resolve().then(() => api.integrations()).then((body) => { if (live) setRead(body); }).catch(() => undefined);
    return () => { live = false; };
  }, [reads]);
  const view = reads ? read : given;
  if (!view || view.broken_on_screens.length === 0) return null;
  const broken = view.integrations.filter((item) => view.broken_on_screens.includes(item.id));
  const [first] = broken;
  if (!first) return null;
  return (
    // Note's markup (a one-line `p`) cannot hold the link; its look can.
    <div className="hda-note hda-note--alert flex flex-col items-start gap-2" role="status">
      <p className="m-0 font-semibold">
        {broken.length === 1
          ? t('admin.integrations.banner.one', { name: first.name })
          : t('admin.integrations.banner.many', { count: broken.length, names: broken.map((item) => item.name).join(', ') })}
      </p>
      {broken.length === 1 ? <p className="m-0 text-sm">{problemSentence(first)}</p> : null}
      <a className="hda-btn hda-btn--sm hda-btn--primary" href="#/settings/services">{t('admin.integrations.banner.action')}</a>
    </div>
  );
}
