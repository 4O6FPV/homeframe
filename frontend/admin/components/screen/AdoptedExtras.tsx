/**
 * The parts of an adopted screen's page that only some apps have (#84):
 * what the app keeps doing itself (Kiosk Satellite's voice satellite and
 * speaker), and Kiosk Satellite's remote admin, through which Homeframe sends
 * it the screen's page.
 */

import { useState } from 'react';

import { api, type PanelInfo } from '../../api';
import { KIOSK_APP_HANDLES, kioskAppName } from '../../lib/kiosk';
import { useAction } from '../action';
import { Button, Id, Input, Status } from '../ui/ad';
import { t } from '../../../src/core/i18n.js';

/**
 * What the app keeps doing itself (#84): Kiosk Satellite is the screen's voice
 * satellite and speaker in Home Assistant, so they are shown as its, by the
 * entity Home Assistant gives them when known, and Homeframe leaves them be.
 */
export function HandledByApp({ panel }: { panel: PanelInfo }) {
  const handles = panel.kiosk_app ? KIOSK_APP_HANDLES[panel.kiosk_app] ?? [] : [];
  if (!handles.length) return null;
  const app = kioskAppName(panel);
  const entity = (what: 'voice' | 'speaker') =>
    what === 'voice' ? panel.kiosk_health?.voice_entity : panel.kiosk_health?.speaker_entity;
  return (
    <dl className="hda-facts" aria-label={t('admin.kiosk.handled.label', { app })}>
      {handles.map((what) => (
        <div key={what} className="contents">
          <dt>{t(`admin.kiosk.handled.${what}`)}</dt>
          <dd>
            {t('admin.kiosk.handled.by', { app })}
            {entity(what) ? <> · <Id>{entity(what) ?? ''}</Id></> : null}
          </dd>
        </div>
      ))}
    </dl>
  );
}

/**
 * Kiosk Satellite takes the screen's page through its remote admin. Without
 * its password the page was set by hand; giving it here lets Homeframe send it.
 */
export function SatelliteRemote({ panel }: { panel: PanelInfo }) {
  const [password, setPassword] = useState('');
  const [address, setAddress] = useState('');
  const { status, run } = useAction();
  const connected = panel.kiosk_health?.sets_page === true;
  return (
    <div className="grid gap-xs">
      <p className="m-0 max-w-(--measure) text-sm text-ink-2">
        {connected ? t('admin.kiosk.satellite.remote.connected') : t('admin.kiosk.satellite.remote.missing')}
      </p>
      <div className="hda-row flex-wrap gap-sm">
        <Input
          type="password"
          value={password}
          autoComplete="off"
          aria-label={t('admin.kiosk.satellite.password.label')}
          placeholder={t('admin.kiosk.satellite.password.label')}
          onChange={(event) => setPassword(event.target.value)}
        />
        <Input
          mono
          value={address}
          autoComplete="off"
          aria-label={t('admin.kiosk.satellite.address.label')}
          placeholder={t('admin.kiosk.satellite.address.placeholder')}
          onChange={(event) => setAddress(event.target.value)}
        />
        <Button
          disabled={!password || status?.tone === 'busy'}
          onClick={() => run(t('admin.kiosk.satellite.remote.saving'), async () => {
            const result = await api.kioskRemote(panel.id, {
              password,
              ...(address.trim() ? { address: address.trim() } : {}),
            });
            setPassword('');
            return result.note;
          })}
        >
          {connected ? t('admin.kiosk.satellite.remote.again') : t('admin.kiosk.satellite.remote.save')}
        </Button>
      </div>
      <Status status={status} />
    </div>
  );
}
