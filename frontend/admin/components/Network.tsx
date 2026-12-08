/**
 * Setup → Network: the settings that used to be HOMEFRAME_* (once HADASH_*) environment
 * variables (backend storage/network.py), and what a TV is told when it is set
 * up (tv/connection.py).
 *
 * The environment still gives the first value; what is saved here replaces it.
 * Home networks, embed hosts and secure cookies apply at once. The names this
 * server answers to, the proxy and how long a sign-in lasts are fixed when the
 * server starts, so the page says when a restart is still owed. The server
 * refuses a list of names that would shut out the address in use.
 */

import { useEffect, useState } from 'react';

import { api } from '../api';
import type { NetworkSettings, TvConnection } from '../api';
import { StatusLine, useAction } from './action';
import { Section } from './Shell';
import { Button, Check, Field, Input, Note } from './ui/ad';
import { t } from '../../src/core/i18n.js';

type Editable = Omit<NetworkSettings, 'needs_restart'>;

const RESTART_WORDS: Record<string, string> = {
  allowed_hosts: 'the names it answers to',
  trusted_proxy_ips: 'the proxy',
  session_max_age_seconds: 'how long a sign-in lasts',
};

export function restartNote(fields: string[]): string {
  if (!fields.length) return '';
  return `Saved. ${fields.map((f) => RESTART_WORDS[f] ?? f).join(', ')} take effect when the server restarts.`;
}

const DAY = 24 * 60 * 60;

export function NetworkAndSignIn() {
  const [values, setValues] = useState<Editable | null>(null);
  const [restart, setRestart] = useState<string[]>([]);
  const { status, run } = useAction();

  useEffect(() => {
    api.getNetwork().then(({ needs_restart, ...rest }) => {
      setValues(rest);
      setRestart(needs_restart);
    }).catch(() => undefined);
  }, []);

  if (!values) return null;
  const set = <K extends keyof Editable>(key: K, value: Editable[K]) => setValues({ ...values, [key]: value });

  const onSave = () =>
    run('Saving…', async () => {
      const saved = await api.saveNetwork(values);
      const { needs_restart, ...rest } = saved;
      setValues(rest);
      setRestart(needs_restart);
      return restartNote(needs_restart) || 'Saved. In effect now.';
    });

  return (
    <Section id="network" title="Network and sign-in" hint="Which addresses are home, which names this server answers to, and how long a sign-in lasts.">
      <div className="hda-fields">
        <Field label="Home networks" hint="Addresses here count as home: phones on them can see the guest board, and network presence rules match. For example 192.168.1.0/24.">
          <Input mono value={values.trusted_local_cidrs} autoComplete="off" onChange={(e) => set('trusted_local_cidrs', e.target.value)} />
        </Field>
        <Field label="Names this server answers to" hint="Empty accepts any. Set it once you know every name the screens use, including the one you are on now.">
          <Input mono value={values.allowed_hosts} autoComplete="off" onChange={(e) => set('allowed_hosts', e.target.value)} />
        </Field>
        <Field label="Reverse proxy address" hint="Only this address's forwarded headers are believed (for example your Nginx Proxy Manager).">
          <Input mono value={values.trusted_proxy_ips} autoComplete="off" onChange={(e) => set('trusted_proxy_ips', e.target.value)} />
        </Field>
        <Field label="Sites a board may embed" hint="Comma-separated hosts for the web page tile, for example recipes.example.com.">
          <Input mono value={values.allowed_embed_hosts} autoComplete="off" onChange={(e) => set('allowed_embed_hosts', e.target.value)} />
        </Field>
        <Field label="Networks to look for screens on" hint="Screens on a different network from this server (another VLAN or subnet): Found on your network looks there directly. Private networks, a /22 or smaller, up to four, for example 192.0.2.0/24.">
          <Input mono value={values.scan_cidrs} autoComplete="off" onChange={(e) => set('scan_cidrs', e.target.value)} />
        </Field>
        <Field label="Days a sign-in lasts">
          <Input
            type="number"
            min={1}
            max={365}
            value={Math.round(values.session_max_age_seconds / DAY)}
            onChange={(e) => set('session_max_age_seconds', Math.max(1, Number(e.target.value) || 1) * DAY)}
          />
        </Field>
        <Check
          label="Secure cookies (turn on when the admin is reached over https)"
          checked={values.cookie_secure}
          onChange={(e) => set('cookie_secure', e.target.checked)}
        />
      </div>
      {restart.length ? <Note tone="accent">{restartNote(restart)}</Note> : null}
      <div className="hda-row gap-sm pt-2xs">
        <Button variant="primary" onClick={onSave}>Save</Button>
      </div>
      <StatusLine status={status} />
    </Section>
  );
}

export function TvLink() {
  const [current, setCurrent] = useState<TvConnection | null>(null);
  const [lanUrl, setLanUrl] = useState('');
  const [token, setToken] = useState('');
  const [bridge, setBridge] = useState('');
  const [webhook, setWebhook] = useState('');
  const { status, run } = useAction();

  useEffect(() => {
    api.getTvConnection().then((tv) => {
      setCurrent(tv);
      setLanUrl(tv.lan_url || tv.suggested_lan_url);
    }).catch(() => undefined);
  }, []);

  if (!current) return null;

  // A secret left empty keeps the stored one; "" sent on purpose removes it.
  const save = (removing: { ha_token?: ''; bridge_token?: ''; activity_webhook?: '' } = {}) =>
    run('Saving…', async () => {
      const saved = await api.saveTvConnection({
        lan_url: lanUrl,
        ha_token: token || undefined,
        bridge_token: bridge || undefined,
        activity_webhook: webhook.trim() || undefined,
        ...removing,
      });
      setCurrent(saved);
      setToken('');
      setBridge('');
      setWebhook('');
      return 'Saved. TVs set up from now on are told this address.';
    });

  return (
    <Section id="tv-link" title="TVs" hint="What a TV is told when it is set up from Screens.">
      <div className="hda-fields hda-fields--pair">
        <Field label="This server, as the TVs reach it" hint={current.lan_url ? undefined : 'Not saved yet. This is the address you opened the admin on, at the TVs’ port.'}>
          <Input mono value={lanUrl} placeholder="http://192.0.2.120:8520" autoComplete="off" onChange={(e) => setLanUrl(e.target.value)} />
        </Field>
        <Field
          label="Home Assistant token for when this server is down (optional)"
          hint={current.has_ha_token ? 'A token is stored. Type a new one to replace it.' : 'Without one, a TV waits for this server instead of reaching Home Assistant itself.'}
        >
          <Input type="password" value={token} autoComplete="off" placeholder={current.has_ha_token ? '••••••••' : ''} onChange={(e) => setToken(e.target.value)} />
        </Field>
        <Field
          label="Bridge token (optional)"
          hint={current.has_bridge_token ? 'A token is stored. Type a new one to replace it.' : 'The token Home Assistant sends with its TV commands and notes. Without one, those are refused.'}
        >
          <Input type="password" value={bridge} autoComplete="off" placeholder={current.has_bridge_token ? '••••••••' : ''} onChange={(e) => setBridge(e.target.value)} />
        </Field>
        <Field
          label="Activity webhook id (optional)"
          hint={current.has_activity_webhook ? 'One is stored. Type a new one to replace it.' : 'The Home Assistant webhook a TV tells what it is playing. Letters, digits, - and _.'}
        >
          <Input mono value={webhook} autoComplete="off" placeholder={current.has_activity_webhook ? '••••••••' : ''} onChange={(e) => setWebhook(e.target.value)} />
        </Field>
      </div>
      <p className="hda-section__hint">{t('admin.network.haAddress', { url: current.ha_url || t('admin.network.haNotConnected') })}</p>
      <div className="hda-row gap-sm pt-2xs [&>.hda-btn--danger]:ms-auto">
        <Button variant="primary" disabled={!lanUrl} onClick={() => save()}>Save</Button>
        {current.has_ha_token ? <Button variant="danger" onClick={() => save({ ha_token: '' })}>Remove token</Button> : null}
        {current.has_bridge_token ? <Button variant="danger" onClick={() => save({ bridge_token: '' })}>Remove bridge token</Button> : null}
        {current.has_activity_webhook ? <Button variant="danger" onClick={() => save({ activity_webhook: '' })}>Remove webhook</Button> : null}
      </div>
      <StatusLine status={status} />
    </Section>
  );
}
