/**
 * The parts of an adopted screen's page that only some apps have (#84):
 * what the app keeps doing itself (Kiosk Satellite's voice satellite and
 * speaker), Kiosk Satellite's remote admin, through which Homeframe sends
 * it the screen's page, and the address and API key of a FreeKiosk reached
 * through its REST API (#263).
 */

import { useState } from 'react';

import { api, type PanelInfo } from '../../api';
import { KIOSK_APP_HANDLES, kioskAppName } from '../../lib/kiosk';
import { useAction } from '../action';
import { Button, Check, Id, Input, Status } from '../ui/ad';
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

/** Whether this screen is a FreeKiosk reached through its REST API (#72). */
export function isRestTablet(panel: PanelInfo): boolean {
  return panel.kind === 'kiosk' && panel.kiosk_app === 'freekiosk' && (panel.kiosk_ref ?? '').startsWith('rest:');
}

/**
 * FreeKiosk ignores brightness commands while its own "App Brightness
 * Control" setting is off, and its REST status does not say whether it is
 * (FreeKiosk docs/rest-api.md), so a REST tablet's page says so, standing.
 */
export function RestBrightnessNote({ panel }: { panel: PanelInfo }) {
  if (!isRestTablet(panel)) return null;
  return <p className="m-0 max-w-(--measure) text-sm text-ink-2">{t('admin.kiosk.rest.brightness.hint')}</p>;
}

/**
 * A FreeKiosk reached through its REST API (#263): a new address, a new API
 * key, or both, without removing the screen. The server asks the tablet with
 * the new pair first and saves nothing unless it answers. The key is write
 * only: it is never sent back, so the field always starts empty.
 */
export function RestTablet({ panel, onChanged }: { panel: PanelInfo; onChanged?: () => void }) {
  const [address, setAddress] = useState('');
  const [apiKey, setApiKey] = useState('');
  const [noKey, setNoKey] = useState(false);
  const { status, run } = useAction();
  const current = (panel.kiosk_ref ?? '').replace(/^rest:/, '');
  const changed = Boolean(address.trim() || apiKey || noKey);
  return (
    <div className="grid gap-xs">
      <p className="m-0 max-w-(--measure) text-sm text-ink-2">{t('admin.kiosk.rest.change.body')}</p>
      <div className="hda-row flex-wrap gap-sm">
        <Input
          mono
          value={address}
          autoComplete="off"
          aria-label={t('admin.kiosk.rest.change.address')}
          placeholder={current || t('admin.kiosk.rest.change.address')}
          onChange={(event) => setAddress(event.target.value)}
        />
        <Input
          type="password"
          value={apiKey}
          disabled={noKey}
          autoComplete="off"
          aria-label={t('admin.kiosk.rest.change.key')}
          placeholder={t('admin.kiosk.rest.change.key')}
          onChange={(event) => setApiKey(event.target.value)}
        />
        <Button
          disabled={!changed || status?.tone === 'busy'}
          onClick={() => run(t('admin.kiosk.rest.change.saving'), async () => {
            const result = await api.kioskRest(panel.id, {
              ...(address.trim() ? { address: address.trim() } : {}),
              ...(noKey ? { api_key: '' } : apiKey ? { api_key: apiKey } : {}),
            });
            setAddress('');
            setApiKey('');
            setNoKey(false);
            onChanged?.();
            return result.note;
          })}
        >
          {t('admin.kiosk.rest.change.save')}
        </Button>
      </div>
      <Check
        label={t('admin.kiosk.rest.change.noKey')}
        checked={noKey}
        onChange={(event) => { setNoKey(event.target.checked); if (event.target.checked) setApiKey(''); }}
      />
      <Status status={status} />
    </div>
  );
}
