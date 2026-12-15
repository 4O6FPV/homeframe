/**
 * Settings → Network & sign-in → Sign in with your own provider (backend
 * auth/oidc.py, #140).
 *
 * A house that already runs an OpenID Connect provider (Authentik, Authelia,
 * Keycloak) lets its people sign in there. Their groups at the provider give
 * them a role here, read again at every sign-in. Homeframe's own accounts
 * always keep working; nothing on this page can turn the password form off.
 *
 * The client secret is write-only: the server says whether one is stored and
 * never sends it back, so the field is empty unless a new one is being typed.
 */

import { useEffect, useState } from 'react';

import { t } from '../../src/core/i18n.js';
import { api } from '../api';
import type { OidcEmailLink, OidcSettings, OidcSignIn, OidcTest } from '../api';
import { StatusLine, useAction } from './action';
import { Section } from './Shell';
import { Advanced, Button, Check, Field, Input, Note, Select } from './ui/ad';

function editable({
  has_client_secret: _h, redirect_uris: _r, post_logout_uris: _p, backchannel_uris: _c, frontchannel_uris: _f,
  accounts: _a, boards: _b, ...rest
}: OidcSignIn): OidcSettings {
  return rest;
}

/** "admins, parents" to ["admins", "parents"]: names keep their inner spaces. */
export function groupList(text: string): string[] {
  return text.split(',').map((name) => name.trim()).filter(Boolean);
}

/** One sentence per thing the test found, in the order the server checked. */
export function testLines(result: OidcTest): { ok: boolean; text: string }[] {
  const lines = result.checks.map((check) => {
    switch (check.id) {
      case 'discovery':
        return {
          ok: check.ok,
          text: check.ok
            ? t('admin.oidc.test.discovery.ok', { issuer: check.issuer ?? '' })
            : t('admin.oidc.test.discovery.bad', { reason: check.reason ?? '' }),
        };
      case 'keys':
        return {
          ok: check.ok,
          text: check.ok ? t('admin.oidc.test.keys.ok', { count: check.count ?? 0 }) : t('admin.oidc.test.keys.bad'),
        };
      case 'pkce':
        return { ok: check.ok, text: check.ok ? t('admin.oidc.test.pkce.ok') : t('admin.oidc.test.pkce.bad') };
      default:
        return {
          ok: check.ok,
          text: check.ok
            ? t('admin.oidc.test.scopes.ok')
            : t('admin.oidc.test.scopes.bad', { missing: (check.missing ?? []).join(', ') }),
        };
    }
  });
  if (result.warnings?.includes('http')) lines.push({ ok: false, text: t('admin.oidc.test.http') });
  // What the provider can do about signing out: told, never a failure.
  if (result.logout) {
    lines.push({ ok: true, text: t(result.logout.end_session ? 'admin.oidc.test.endSession.yes' : 'admin.oidc.test.endSession.no') });
    lines.push({ ok: true, text: t(result.logout.backchannel ? 'admin.oidc.test.backchannel.yes' : 'admin.oidc.test.backchannel.no') });
    lines.push({ ok: true, text: t(result.logout.frontchannel ? 'admin.oidc.test.frontchannel.yes' : 'admin.oidc.test.frontchannel.no') });
  }
  return lines;
}

export function OidcSignInSection() {
  const [loaded, setLoaded] = useState<OidcSignIn | null>(null);
  const [values, setValues] = useState<OidcSettings | null>(null);
  const [groups, setGroups] = useState({ admin: '', adult: '', kid: '' });
  const [secret, setSecret] = useState('');
  const [clearSecret, setClearSecret] = useState(false);
  const [tested, setTested] = useState<OidcTest | null>(null);
  const { status, setStatus, run } = useAction();

  const show = (body: OidcSignIn) => {
    setLoaded(body);
    setValues(editable(body));
    setGroups({
      admin: body.admin_groups.join(', '),
      adult: body.adult_groups.join(', '),
      kid: body.kid_groups.join(', '),
    });
    setSecret('');
    setClearSecret(false);
  };

  useEffect(() => {
    api.getOidc().then(show).catch(() => undefined);
  }, []);

  if (!loaded || !values) return null;
  const set = <K extends keyof OidcSettings>(key: K, value: OidcSettings[K]) =>
    setValues({ ...values, [key]: value });
  const setLink = (index: number, patch: Partial<OidcEmailLink>) =>
    set('email_links', values.email_links.map((link, i) => (i === index ? { ...link, ...patch } : link)));
  // An admin account is never linked by email: its owner links their own.
  const linkable = loaded.accounts.filter((account) => account.role !== 'admin');

  const onSave = () =>
    run(t('admin.oidc.saving'), async () => {
      const saved = await api.saveOidc({
        ...values,
        admin_groups: groupList(groups.admin),
        adult_groups: groupList(groups.adult),
        kid_groups: groupList(groups.kid),
        ...(secret ? { client_secret: secret } : {}),
        ...(clearSecret ? { clear_client_secret: true } : {}),
      });
      show(saved);
      return t('admin.oidc.saved');
    });

  const onTest = () =>
    run(t('admin.oidc.testing'), async () => {
      setTested(null);
      const result = await api.testOidc(values.issuer);
      setTested(result);
      if (!result.ok) throw new Error(t('admin.oidc.testFailed'));
      return t('admin.oidc.testDone');
    });

  const onLink = () =>
    run(t('admin.oidc.linking'), async () => {
      const { url } = await api.linkOidc(`${window.location.pathname}${window.location.hash}`);
      window.location.assign(url);
      return t('admin.oidc.linking');
    });

  const onCopy = async (url: string) => {
    try {
      await navigator.clipboard.writeText(url);
      setStatus({ tone: 'ok', message: t('admin.oidc.copied') });
    } catch {
      setStatus({ tone: 'error', message: t('admin.oidc.copyFailed') });
    }
  };

  return (
    <Section id="oidc-sign-in" title={t('admin.oidc.title')} hint={t('admin.oidc.hint')}>
      <Note>{t('admin.oidc.localStays')}</Note>
      <div className="hda-fields">
        <Check
          label={t('admin.oidc.enabled')}
          checked={values.enabled}
          onChange={(e) => set('enabled', e.target.checked)}
        />
        <Field label={t('admin.oidc.issuer')} hint={t('admin.oidc.issuerHint')}>
          <Input mono value={values.issuer} autoComplete="off" onChange={(e) => set('issuer', e.target.value)} />
        </Field>
        <Field label={t('admin.oidc.clientId')}>
          <Input mono value={values.client_id} autoComplete="off" onChange={(e) => set('client_id', e.target.value)} />
        </Field>
        <Field label={t('admin.oidc.clientSecret')} hint={t('admin.oidc.clientSecretHint')}>
          <Input
            mono
            type="password"
            value={secret}
            placeholder={loaded.has_client_secret ? t('admin.oidc.clientSecretSaved') : ''}
            autoComplete="new-password"
            onChange={(e) => setSecret(e.target.value)}
          />
        </Field>
        {loaded.has_client_secret ? (
          <Check
            label={t('admin.oidc.clearSecret')}
            checked={clearSecret}
            onChange={(e) => setClearSecret(e.target.checked)}
          />
        ) : null}
        <Field label={t('admin.oidc.label')} hint={t('admin.oidc.labelHint')}>
          <Input value={values.label} maxLength={40} autoComplete="off" onChange={(e) => set('label', e.target.value)} />
        </Field>
      </div>

      <h3 className="hda-h3 m-0">{t('admin.oidc.redirectTitle')}</h3>
      <p className="hda-section__hint">{t('admin.oidc.redirectHint')}</p>
      {loaded.redirect_uris.map((uri) => (
        <div key={uri.url} className="hda-row gap-sm">
          <Field label={uri.where === 'public' ? t('admin.oidc.redirectPublic') : t('admin.oidc.redirectHere')}>
            <Input mono readOnly value={uri.url} onFocus={(e) => e.target.select()} />
          </Field>
          <Button size="sm" onClick={() => onCopy(uri.url)}>{t('admin.oidc.copy')}</Button>
        </div>
      ))}
      <div className="hda-row gap-sm pt-2xs">
        <Button onClick={onTest} disabled={!values.issuer.trim()} findable>{t('admin.oidc.test')}</Button>
      </div>
      {tested ? (
        <ul className="m-0 grid list-none gap-2xs p-0" data-testid="oidc-test">
          {testLines(tested).map((line) => (
            <li key={line.text} className={line.ok ? undefined : 'text-alert'}>{line.text}</li>
          ))}
        </ul>
      ) : null}

      <h3 className="hda-h3 m-0">{t('admin.oidc.signOutTitle')}</h3>
      <p className="hda-section__hint">{t('admin.oidc.signOutHint')}</p>
      <div className="hda-fields">
        <Check
          label={t('admin.oidc.rpLogout')}
          checked={values.rp_logout ?? false}
          onChange={(e) => set('rp_logout', e.target.checked)}
        />
        <p className="hda-section__hint">{t('admin.oidc.rpLogoutHint')}</p>
      </div>
      {(loaded.post_logout_uris ?? []).map((uri) => (
        <div key={uri.url} className="hda-row gap-sm">
          <Field label={uri.where === 'public' ? t('admin.oidc.postLogoutPublic') : t('admin.oidc.postLogoutHere')}>
            <Input mono readOnly value={uri.url} onFocus={(e) => e.target.select()} />
          </Field>
          <Button size="sm" onClick={() => onCopy(uri.url)}>{t('admin.oidc.copy')}</Button>
        </div>
      ))}
      <div className="hda-fields">
        <Check
          label={t('admin.oidc.backchannel')}
          checked={values.backchannel_logout ?? true}
          onChange={(e) => set('backchannel_logout', e.target.checked)}
        />
        <p className="hda-section__hint">{t('admin.oidc.backchannelHint')}</p>
      </div>
      {(loaded.backchannel_uris ?? []).map((uri) => (
        <div key={uri.url} className="hda-row gap-sm">
          <Field label={uri.where === 'public' ? t('admin.oidc.backchannelPublic') : t('admin.oidc.backchannelHere')}>
            <Input mono readOnly value={uri.url} onFocus={(e) => e.target.select()} />
          </Field>
          <Button size="sm" onClick={() => onCopy(uri.url)}>{t('admin.oidc.copy')}</Button>
        </div>
      ))}
      <div className="hda-fields">
        <Check
          label={t('admin.oidc.frontchannel')}
          checked={values.frontchannel_logout ?? true}
          onChange={(e) => set('frontchannel_logout', e.target.checked)}
        />
        <p className="hda-section__hint">{t('admin.oidc.frontchannelHint')}</p>
      </div>
      {(loaded.frontchannel_uris ?? []).map((uri) => (
        <div key={uri.url} className="hda-row gap-sm">
          <Field label={uri.where === 'public' ? t('admin.oidc.frontchannelPublic') : t('admin.oidc.frontchannelHere')}>
            <Input mono readOnly value={uri.url} onFocus={(e) => e.target.select()} />
          </Field>
          <Button size="sm" onClick={() => onCopy(uri.url)}>{t('admin.oidc.copy')}</Button>
        </div>
      ))}

      <h3 className="hda-h3 m-0">{t('admin.oidc.groupsTitle')}</h3>
      <p className="hda-section__hint">{t('admin.oidc.groupsHint')}</p>
      <div className="hda-fields">
        <Field label={t('admin.oidc.groupsClaim')}>
          <Input mono value={values.groups_claim} autoComplete="off" onChange={(e) => set('groups_claim', e.target.value)} />
        </Field>
        <Field label={t('admin.oidc.adminGroups')}>
          <Input mono value={groups.admin} placeholder={t('admin.oidc.groupsPlaceholder')} autoComplete="off" onChange={(e) => setGroups({ ...groups, admin: e.target.value })} />
        </Field>
        <Field label={t('admin.oidc.adultGroups')}>
          <Input mono value={groups.adult} placeholder={t('admin.oidc.groupsPlaceholder')} autoComplete="off" onChange={(e) => setGroups({ ...groups, adult: e.target.value })} />
        </Field>
        <Field label={t('admin.oidc.kidGroups')}>
          <Input mono value={groups.kid} placeholder={t('admin.oidc.groupsPlaceholder')} autoComplete="off" onChange={(e) => setGroups({ ...groups, kid: e.target.value })} />
        </Field>
        <Check
          label={t('admin.oidc.createAccounts')}
          checked={values.create_accounts}
          onChange={(e) => set('create_accounts', e.target.checked)}
        />
        <p className="hda-section__hint">{t('admin.oidc.createAccountsHint')}</p>
        <Field label={t('admin.oidc.defaultBoard')}>
          <Select value={values.default_dashboard_id ?? ''} onChange={(e) => set('default_dashboard_id', e.target.value || null)}>
            <option value="">{t('admin.oidc.defaultBoardNone')}</option>
            {loaded.boards.map((board) => (
              <option key={board.id} value={board.id}>{board.name}</option>
            ))}
          </Select>
        </Field>
      </div>

      <h3 className="hda-h3 m-0">{t('admin.oidc.existingTitle')}</h3>
      <p className="hda-section__hint">{t('admin.oidc.existingHint')}</p>
      <div className="hda-row gap-sm">
        <Button onClick={onLink} disabled={!loaded.enabled} findable>{t('admin.oidc.linkMine')}</Button>
      </div>
      <p className="hda-section__hint">{t('admin.oidc.linkMineHint')}</p>

      <h3 className="hda-h3 m-0">{t('admin.oidc.emailTitle')}</h3>
      <p className="hda-section__hint">{t('admin.oidc.emailHint')}</p>
      {values.email_links.length ? null : <p className="hda-section__hint">{t('admin.oidc.emailNone')}</p>}
      {values.email_links.map((link, index) => (
        <div key={index} className="hda-fields hda-fields--pair">
          <Field label={t('admin.oidc.email')}>
            <Input mono type="email" value={link.email} autoComplete="off" onChange={(e) => setLink(index, { email: e.target.value })} />
          </Field>
          <Field label={t('admin.oidc.account')}>
            <Select value={link.user_id} onChange={(e) => setLink(index, { user_id: e.target.value })}>
              <option value="">{t('admin.oidc.chooseAccount')}</option>
              {linkable.map((account) => (
                <option key={account.id} value={account.id}>
                  {t('admin.oidc.accountOption', { name: account.name, id: account.id })}
                </option>
              ))}
            </Select>
          </Field>
          <div className="hda-row">
            <Button variant="danger" onClick={() => set('email_links', values.email_links.filter((_, i) => i !== index))}>
              {t('admin.oidc.remove')}
            </Button>
          </div>
        </div>
      ))}
      <div className="hda-row gap-sm pt-2xs">
        <Button onClick={() => set('email_links', [...values.email_links, { email: '', user_id: '' }])}>
          {t('admin.oidc.addEmail')}
        </Button>
      </div>

      <Advanced summary={t('admin.oidc.advanced')}>
        <Field label={t('admin.oidc.scopes')} hint={t('admin.oidc.scopesHint')}>
          <Input mono value={values.scopes} autoComplete="off" onChange={(e) => set('scopes', e.target.value)} />
        </Field>
      </Advanced>

      <div className="hda-row gap-sm pt-2xs">
        <Button variant="primary" onClick={onSave}>{t('admin.oidc.save')}</Button>
      </div>
      <StatusLine status={status} />
    </Section>
  );
}
