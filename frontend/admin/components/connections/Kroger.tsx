/**
 * Kroger (#136): send the shopping list to the household's own Kroger cart.
 * Off until set up: the household's own Kroger app (client ID and secret),
 * one sign-in, its store picked from Kroger's list. Then "Match the list"
 * offers Kroger's products for each item still to buy (the one chosen before
 * first), the household confirms or skips each, and "Add to cart" sends them.
 * Checking out is done in Kroger's own app.
 */

import { useEffect, useState } from 'react';

import { t } from '../../../src/core/i18n.js';
import { krogerApi, type KrogerMatch, type KrogerPick, type KrogerSettings } from '../../api/kroger';
import { withBase } from '../../lib/base';
import { StatusLine, useAction } from '../action';
import { Section } from '../Shell';
import { Button, Check, Field, Input, Segmented, Select } from '../ui/ad';
import { ActionRow, StateChip, type ConnectionState } from './shared';

/** Where Kroger should send the sign-in back: this server's callback. */
export function callbackAddress(origin = window.location.origin): string {
  return new URL(withBase('/api/kroger/callback'), origin).toString();
}

/** What goes to the cart: each item's chosen product, skipped ones left out. Pure, for the test. */
export function picksFrom(match: KrogerMatch, chosen: Record<string, string>): KrogerPick[] {
  return match.items.flatMap((row) => {
    const product = row.products.find((p) => p.upc === chosen[row.key]);
    return product ? [{ key: row.key, upc: product.upc, description: product.description, size: product.size ?? '', quantity: 1 }] : [];
  });
}

function productWords(p: { description: string; size?: string; price?: number | null }): string {
  return [p.description, p.size, p.price ? `$${p.price.toFixed(2)}` : ''].filter(Boolean).join(' · ');
}

export function Kroger() {
  const [form, setForm] = useState<KrogerSettings | null>(null);
  const [secret, setSecret] = useState('');
  const [zip, setZip] = useState('');
  const [stores, setStores] = useState<{ id: string; name: string }[]>([]);
  const [pasted, setPasted] = useState('');
  const [match, setMatch] = useState<KrogerMatch | null>(null);
  const [chosen, setChosen] = useState<Record<string, string>>({});
  const { status, run, busy } = useAction();

  useEffect(() => {
    krogerApi.settings().then(setForm).catch(() => undefined);
  }, []);

  if (!form) return null;
  const set = (change: Partial<KrogerSettings>) => setForm({ ...form, ...change });
  const ready = Boolean(form.enabled && form.client_id && form.has_client_secret);
  const state: ConnectionState = form.connected ? 'connected' : ready ? 'configured' : 'unconfigured';

  const save = (change: Partial<KrogerSettings> = {}) =>
    run(t('admin.kroger.saving'), async () => {
      const { has_client_secret: _s, connected: _c, ...rest } = { ...form, ...change };
      const saved = await krogerApi.save({ ...rest, redirect_uri: rest.redirect_uri || callbackAddress(), client_secret: secret ? secret.trim() : null });
      setForm(saved);
      setSecret('');
      return t('admin.kroger.saved');
    });
  const signIn = () =>
    run(t('admin.kroger.opening'), async () => {
      const { url } = await krogerApi.signIn();
      window.open(url, '_blank', 'noopener');
      return t('admin.kroger.signInOpened');
    });
  const finish = () =>
    run(t('admin.kroger.finishing'), async () => {
      setForm(await krogerApi.finish(pasted));
      setPasted('');
      return t('admin.kroger.connected');
    });
  const signOut = () =>
    run(t('admin.kroger.saving'), async () => {
      setForm(await krogerApi.signOut());
      return t('admin.kroger.signedOut');
    });
  const findStores = () =>
    run(t('admin.kroger.finding'), async () => {
      const found = (await krogerApi.stores(zip.trim())).stores;
      setStores(found);
      return found.length ? t('admin.kroger.storesFound', { count: found.length }) : t('admin.kroger.noStores');
    });
  const pickStore = (id: string) => {
    const store = stores.find((s) => s.id === id);
    if (store) void save({ location_id: store.id, location_name: store.name });
  };
  const matchList = () =>
    run(t('admin.kroger.matching'), async () => {
      const found = await krogerApi.match();
      setMatch(found);
      setChosen(Object.fromEntries(found.items.map((row) => [row.key, row.chosen || row.products[0]?.upc || ''])));
      return found.items.length ? t('admin.kroger.matched', { count: found.items.length, list: found.name }) : t('admin.kroger.nothingLeft', { list: found.name });
    });
  const picks = match ? picksFrom(match, chosen) : [];
  const send = () =>
    run(t('admin.kroger.adding'), async () => {
      const { added } = await krogerApi.cart(picks);
      setMatch(null);
      return t('admin.kroger.added', { count: added });
    });

  return (
    <Section id="connection-kroger" title={t('admin.kroger.title')} hint={t('admin.kroger.hint')} actions={<StateChip state={state} detail={form.location_name || null} />}>
      <Check label={t('admin.kroger.on')} checked={form.enabled} onChange={(e) => set({ enabled: e.target.checked })} />
      {form.enabled ? (
        <>
          <div className="hda-fields hda-fields--pair">
            <Field label={t('admin.kroger.clientId')} hint={t('admin.kroger.clientIdHint')}>
              <Input mono value={form.client_id} autoComplete="off" onChange={(e) => set({ client_id: e.target.value.trim() })} />
            </Field>
            <Field label={t('admin.kroger.secret')} hint={form.has_client_secret ? t('admin.kroger.secretStored') : t('admin.kroger.secretHint')}>
              <Input type="password" value={secret} autoComplete="off" onChange={(e) => setSecret(e.target.value)} />
            </Field>
          </div>
          <Field label={t('admin.kroger.redirect')} hint={t('admin.kroger.redirectHint')}>
            <Input mono value={form.redirect_uri || callbackAddress()} autoComplete="off" onChange={(e) => set({ redirect_uri: e.target.value })} />
          </Field>
          <Field as="div" label={t('admin.kroger.modality')}>
            <Segmented
              label={t('admin.kroger.modality')}
              value={form.modality}
              onChange={(modality) => set({ modality })}
              options={[{ value: 'PICKUP', label: t('admin.kroger.pickup') }, { value: 'DELIVERY', label: t('admin.kroger.delivery') }]}
            />
          </Field>
          <ActionRow>
            <Button variant="primary" disabled={busy} onClick={() => save()}>{t('admin.kroger.save')}</Button>
            {ready && !form.connected ? <Button disabled={busy} onClick={signIn}>{t('admin.kroger.signIn')}</Button> : null}
            {form.connected ? <Button disabled={busy} onClick={signOut}>{t('admin.kroger.signOut')}</Button> : null}
          </ActionRow>
          {ready && !form.connected ? (
            <Field label={t('admin.kroger.paste')} hint={t('admin.kroger.pasteHint')}>
              <div className="flex flex-wrap gap-2">
                <Input mono value={pasted} autoComplete="off" onChange={(e) => setPasted(e.target.value)} />
                <Button disabled={busy || !pasted.trim()} onClick={finish}>{t('admin.kroger.finish')}</Button>
              </div>
            </Field>
          ) : null}
          {ready ? (
            <Field as="div" label={t('admin.kroger.store')} hint={form.location_name ? t('admin.kroger.storeIs', { store: form.location_name }) : t('admin.kroger.storeHint')}>
              <div className="flex flex-wrap items-end gap-2">
                <Input inputMode="numeric" maxLength={5} value={zip} aria-label={t('admin.kroger.zip')} onChange={(e) => setZip(e.target.value)} />
                <Button disabled={busy || zip.trim().length !== 5} onClick={findStores}>{t('admin.kroger.findStores')}</Button>
                {stores.length ? (
                  <Select value="" aria-label={t('admin.kroger.chooseStore')} onChange={(e) => pickStore(e.target.value)}>
                    <option value="">{t('admin.kroger.chooseStore')}</option>
                    {stores.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
                  </Select>
                ) : null}
              </div>
            </Field>
          ) : null}
          {form.connected && form.location_id ? (
            <Field as="div" label={t('admin.kroger.send')} hint={t('admin.kroger.sendHint')}>
              <ActionRow>
                <Button disabled={busy} onClick={matchList}>{t('admin.kroger.match')}</Button>
              </ActionRow>
              {match && match.items.length ? (
                <ul className="m-0 flex list-none flex-col gap-2 p-0" aria-label={t('admin.kroger.matches')}>
                  {match.items.map((row) => (
                    <li key={row.key} className="flex flex-wrap items-center gap-2">
                      <span className="min-w-[10rem] flex-1" dir="auto">{row.text}</span>
                      {row.products.length ? (
                        <Select value={chosen[row.key] ?? ''} aria-label={t('admin.kroger.productFor', { item: row.text })} onChange={(e) => setChosen({ ...chosen, [row.key]: e.target.value })}>
                          <option value="">{t('admin.kroger.skip')}</option>
                          {row.products.map((p) => <option key={p.upc} value={p.upc}>{productWords(p)}</option>)}
                        </Select>
                      ) : <span className="text-sm text-ink-2">{t('admin.kroger.notFound')}</span>}
                    </li>
                  ))}
                </ul>
              ) : null}
              {match && match.more ? <p className="m-0 text-sm text-ink-2">{t('admin.kroger.more', { count: match.more })}</p> : null}
              {match && picks.length ? (
                <ActionRow>
                  <Button variant="primary" disabled={busy} onClick={send}>{t('admin.kroger.addToCart', { count: picks.length })}</Button>
                </ActionRow>
              ) : null}
            </Field>
          ) : null}
        </>
      ) : null}
      <StatusLine status={status} />
    </Section>
  );
}
