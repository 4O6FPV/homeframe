/**
 * Setup → Network → Sign-in through your proxy (backend auth/proxy_signin.py).
 *
 * A phone that already signed in at a forward-auth proxy (Authelia and the
 * like, in front of Nginx Proxy Manager) is let in as the account its proxy
 * username is mapped to, instead of signing in a second time here. The header
 * is believed only from the proxy's own address, and a session made this way
 * ends when the proxy stops vouching for it. An admin account is only reached
 * this way when its mapping says so.
 *
 * The page also says what the server sees on this request — the address it
 * came from, whether that is a trusted proxy, and the name the proxy sent —
 * because that is the question every forward-auth setup gets stuck on.
 */

import { useEffect, useState } from 'react';

import { api } from '../api';
import type { ProxyMapping, ProxySignIn, ProxySignInSettings } from '../api';
import { StatusLine, useAction } from './action';
import { Section } from './Shell';
import { Button, Check, Field, Input, Note, Select } from './ui/ad';

function editable({ accounts: _a, seen: _s, ...rest }: ProxySignIn): ProxySignInSettings {
  return rest;
}

export function seenLine(seen: ProxySignIn['seen']): string {
  const from = seen.peer ?? 'an unknown address';
  if (!seen.trusted) return `This page reached the server from ${from}, which is not a trusted proxy.`;
  return seen.proxy_user
    ? `This page came through the trusted proxy at ${from}, signed in there as ${seen.proxy_user}.`
    : `This page came through the trusted proxy at ${from}, with no proxy sign-in.`;
}

export function ProxySignInSection() {
  const [loaded, setLoaded] = useState<ProxySignIn | null>(null);
  const [values, setValues] = useState<ProxySignInSettings | null>(null);
  const { status, run } = useAction();

  useEffect(() => {
    api.getProxySignIn().then((body) => {
      setLoaded(body);
      setValues(editable(body));
    }).catch(() => undefined);
  }, []);

  if (!loaded || !values) return null;
  const set = <K extends keyof ProxySignInSettings>(key: K, value: ProxySignInSettings[K]) =>
    setValues({ ...values, [key]: value });
  const setMapping = (index: number, patch: Partial<ProxyMapping>) =>
    set('mappings', values.mappings.map((m, i) => (i === index ? { ...m, ...patch } : m)));
  const roleOf = (id: string) => loaded.accounts.find((a) => a.id === id)?.role;

  const onSave = () =>
    run('Saving…', async () => {
      const saved = await api.saveProxySignIn(values);
      setLoaded(saved);
      setValues(editable(saved));
      return 'Saved. In effect now.';
    });

  return (
    <Section
      id="proxy-sign-in"
      title="Sign-in through your proxy"
      hint="Phones that already signed in at your reverse proxy (for example Authelia behind Nginx Proxy Manager) skip this server's own sign-in."
    >
      <Note>{seenLine(loaded.seen)}</Note>
      <div className="hda-fields">
        <Check
          label="Let the proxy sign phones in"
          checked={values.enabled}
          onChange={(e) => set('enabled', e.target.checked)}
        />
        <Field
          label="Proxy addresses"
          hint="Only requests from these addresses may say who someone is: the proxy itself, a network of /24 or narrower, or its container name. Everything else's sign-in header is thrown away."
        >
          <Input mono value={values.trusted_proxies} autoComplete="off" onChange={(e) => set('trusted_proxies', e.target.value)} />
        </Field>
        <Field label="Header with the username" hint="The proxy must set this itself, replacing anything the browser sent.">
          <Input mono value={values.user_header} autoComplete="off" onChange={(e) => set('user_header', e.target.value)} />
        </Field>
        <Field label="Minutes a proxy sign-in lasts" hint="Renewed while the proxy keeps vouching. Match your proxy's own session.">
          <Input
            type="number"
            min={5}
            max={1440}
            value={values.session_minutes}
            onChange={(e) => set('session_minutes', Math.min(1440, Math.max(5, Number(e.target.value) || 5)))}
          />
        </Field>
        <Field label="Proxy sign-out address" hint="Sign out sends a proxy-signed-in phone here, so the proxy signs out too. Without it, the proxy signs the phone straight back in.">
          <Input mono value={values.logout_url} placeholder="https://auth.example.com/logout" autoComplete="off" onChange={(e) => set('logout_url', e.target.value)} />
        </Field>
      </div>

      <h3 className="hda-h3 m-0">Who is who</h3>
      {values.mappings.length ? null : <p className="hda-section__hint">Nobody is mapped yet, so nobody is signed in this way.</p>}
      {values.mappings.map((mapping, index) => (
        <div key={index} className="hda-fields hda-fields--pair">
          <Field label="Proxy username">
            <Input mono value={mapping.remote_user} autoComplete="off" onChange={(e) => setMapping(index, { remote_user: e.target.value })} />
          </Field>
          <Field label="Signs in as">
            <Select value={mapping.user_id} onChange={(e) => setMapping(index, { user_id: e.target.value })}>
              <option value="">Choose an account</option>
              {loaded.accounts.map((account) => (
                <option key={account.id} value={account.id}>
                  {account.name} ({account.id}, {account.role})
                </option>
              ))}
            </Select>
          </Field>
          {roleOf(mapping.user_id) === 'admin' ? (
            <Check
              label="Allow the admin this way (otherwise this account still signs in with its password)"
              checked={mapping.allow_admin}
              onChange={(e) => setMapping(index, { allow_admin: e.target.checked })}
            />
          ) : null}
          <div className="hda-row">
            <Button variant="danger" onClick={() => set('mappings', values.mappings.filter((_, i) => i !== index))}>
              Remove
            </Button>
          </div>
        </div>
      ))}
      <div className="hda-row gap-sm pt-2xs">
        <Button onClick={() => set('mappings', [...values.mappings, { remote_user: '', user_id: '', allow_admin: false }])}>
          Add a person
        </Button>
        <Button variant="primary" onClick={onSave}>Save</Button>
      </div>
      <StatusLine status={status} />
    </Section>
  );
}
