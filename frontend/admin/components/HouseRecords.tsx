/**
 * Household → Records (#136): the house's appliances, with their model, serial
 * number, warranty and manual (a link or an uploaded PDF), for the day one
 * breaks. Adults only (backend api/house_records.py); before a warranty ends,
 * the adults' phones are told (backend house_records/remind.py).
 */

import { useEffect, useState } from 'react';

import { api } from '../api';
import type { Appliance, ApplianceFields } from '../api/houseRecords';
import { formatLocale, t } from '../../src/core/i18n.js';
import { useAction, StatusLine } from './action';
import { Section } from './Shell';
import { Button, Empty, Field, FileButton, Input, RowForm, Textarea } from './ui/ad';

interface Draft extends ApplianceFields {
  /** null: a new appliance. */
  id: string | null;
}

const BLANK: Draft = {
  id: null, name: '', brand: '', model: '', serial: '', purchased: '', warranty_ends: '',
  manual_url: '', notes: '', remind_days: 30,
};

/** "January 13, 2027" from YYYY-MM-DD, as a calendar day (no time zone shift). */
export function dayWords(iso: string): string {
  const [y, m, d] = iso.split('-').map(Number);
  return new Date(y!, m! - 1, d!).toLocaleDateString(formatLocale(), { year: 'numeric', month: 'long', day: 'numeric' });
}

/** Where a warranty stands, in words: '' without one. */
export function warrantyWords(item: Pick<Appliance, 'warranty_ends' | 'warranty_days_left'>): string {
  const left = item.warranty_days_left;
  if (!item.warranty_ends || left === null) return '';
  if (left < 0) return t('admin.records.warranty.ended', { date: dayWords(item.warranty_ends) });
  if (left <= 60) return t('admin.records.warranty.soon', { days: left });
  return t('admin.records.warranty.until', { date: dayWords(item.warranty_ends) });
}

/** "Acme DW-100 · serial SN-1" — what it is, from what was written. */
function whatItIs(item: Appliance): string {
  const made = [item.brand, item.model].filter(Boolean).join(' ');
  const serial = item.serial ? t('admin.records.serialIs', { serial: item.serial }) : '';
  return [made, serial].filter(Boolean).join(' · ');
}

/** The list is searchable once it is longer than this (#136). */
export const SEARCH_FROM = 6;

/** Whether an appliance matches what was typed: every word, anywhere in its name,
 *  brand, model, serial number or notes, ignoring case and accents. */
export function matches(item: Pick<Appliance, 'name' | 'brand' | 'model' | 'serial' | 'notes'>, query: string): boolean {
  const fold = (text: string) => text.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLocaleLowerCase();
  const words = fold(query).split(/\s+/).filter(Boolean);
  if (!words.length) return true;
  const hay = fold([item.name, item.brand, item.model, item.serial, item.notes].join(' '));
  return words.every((word) => hay.includes(word));
}

export function HouseRecords() {
  const [items, setItems] = useState<Appliance[] | null>(null);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [query, setQuery] = useState('');
  const { status, run, busy } = useAction();

  useEffect(() => {
    api.houseRecords().then((body) => setItems(body.appliances)).catch(() => setItems([]));
  }, []);
  if (items === null) return null;

  const open = (next: Draft | null) => {
    setDraft(next);
    setFile(null);
  };
  const fields = (from: Draft): ApplianceFields => ({
    name: from.name.trim(), brand: from.brand, model: from.model, serial: from.serial,
    purchased: from.purchased, warranty_ends: from.warranty_ends, manual_url: from.manual_url.trim(),
    notes: from.notes, remind_days: from.remind_days,
  });
  const save = () => {
    if (!draft) return;
    const body = fields(draft);
    void run(t('admin.records.saving'), async () => {
      let state = draft.id === null ? await api.addAppliance(body) : await api.changeAppliance(draft.id, body);
      const id = draft.id ?? state.id;
      if (file && id) state = await api.uploadManual(id, file);
      setItems(state.appliances);
      open(null);
      return t('admin.records.saved', { name: body.name });
    });
  };
  const remove = (item: Appliance) => run(t('admin.records.saving'), async () => {
    setItems((await api.removeAppliance(item.id)).appliances);
    if (draft?.id === item.id) open(null);
    return t('admin.records.removed', { name: item.name });
  });
  const dropManual = (item: Appliance) => run(t('admin.records.saving'), async () => {
    setItems((await api.removeManual(item.id)).appliances);
    return t('admin.records.manual.removed', { name: item.name });
  });
  const editing = draft?.id ? items.find((item) => item.id === draft.id) : undefined;
  const link = draft?.manual_url.trim() ?? '';
  const ok = Boolean(draft?.name.trim()) && (!link || /^https?:\/\/\S+$/i.test(link));
  const searchable = items.length >= SEARCH_FROM;
  const shown = searchable ? items.filter((item) => matches(item, query)) : items;

  return (
    <Section id="house-records" title={t('admin.records.title')} hint={t('admin.records.hint')}>
      {searchable ? (
        <Field label={t('admin.records.search')}>
          <Input type="search" value={query} maxLength={80} autoComplete="off" onChange={(event) => setQuery(event.target.value)} />
        </Field>
      ) : null}
      {searchable && query.trim() && !shown.length ? (
        <p className="hda-hint" role="status">{t('admin.records.search.none')}</p>
      ) : null}
      {shown.length ? (
        <ul className="hda-list" aria-label={t('admin.records.title')}>
          {shown.map((item) => {
            const warranty = warrantyWords(item);
            const soon = item.warranty_days_left !== null && item.warranty_days_left >= 0 && item.warranty_days_left <= 60;
            return (
              <li key={item.id} className="hda-list__row">
                <span>
                  <strong dir="auto">{item.name}</strong>{' '}
                  <span className="hda-hint" dir="auto">{whatItIs(item)}</span>
                  {warranty ? <span className={soon ? 'hda-records__soon' : 'hda-hint'}> · {warranty}</span> : null}
                  {item.manual_url || item.manual_file ? (
                    <span className="hda-records__manuals">
                      {item.manual_url ? (
                        <a href={item.manual_url} target="_blank" rel="noopener noreferrer">{t('admin.records.manual.link')}</a>
                      ) : null}
                      {item.manual_file ? (
                        <a href={api.manualUrl(item.id)} target="_blank" rel="noopener">{t('admin.records.manual.pdf')}</a>
                      ) : null}
                    </span>
                  ) : null}
                </span>
                <span className="flex flex-wrap gap-xs">
                  <Button variant="quiet" aria-label={t('admin.records.edit.name', { name: item.name })}
                    onClick={() => open({ ...item, id: item.id })}>
                    {t('admin.records.edit')}
                  </Button>
                  <Button variant="quiet" aria-label={t('admin.records.remove.name', { name: item.name })} onClick={() => remove(item)}>
                    {t('admin.records.remove')}
                  </Button>
                </span>
              </li>
            );
          })}
        </ul>
      ) : items.length ? null : <Empty nothingToDo>{t('admin.records.empty')}</Empty>}
      {draft ? (
        <RowForm title={draft.id === null ? t('admin.records.form.new') : t('admin.records.form.change', { name: draft.name })}>
          <div className="hda-fields hda-fields--pair">
            <Field label={t('admin.records.name')}>
              <Input value={draft.name} maxLength={80} onChange={(event) => setDraft({ ...draft, name: event.target.value })} />
            </Field>
            <Field label={t('admin.records.brand')}>
              <Input value={draft.brand} maxLength={60} onChange={(event) => setDraft({ ...draft, brand: event.target.value })} />
            </Field>
            <Field label={t('admin.records.model')}>
              <Input value={draft.model} maxLength={80} autoComplete="off" onChange={(event) => setDraft({ ...draft, model: event.target.value })} />
            </Field>
            <Field label={t('admin.records.serial')}>
              <Input value={draft.serial} maxLength={80} autoComplete="off" onChange={(event) => setDraft({ ...draft, serial: event.target.value })} />
            </Field>
            <Field label={t('admin.records.purchased')}>
              <Input type="date" value={draft.purchased} onChange={(event) => setDraft({ ...draft, purchased: event.target.value })} />
            </Field>
            <Field label={t('admin.records.warrantyEnds')}>
              <Input type="date" value={draft.warranty_ends} onChange={(event) => setDraft({ ...draft, warranty_ends: event.target.value })} />
            </Field>
            <Field label={t('admin.records.remind')} hint={t('admin.records.remind.hint')}>
              <Input type="number" min={0} max={365} value={draft.remind_days}
                onChange={(event) => setDraft({ ...draft, remind_days: Math.max(0, Math.min(365, Math.round(Number(event.target.value) || 0))) })} />
            </Field>
            <Field label={t('admin.records.manualUrl')} error={ok || !link ? undefined : t('admin.records.manualUrl.error')}>
              <Input type="url" value={draft.manual_url} maxLength={500} autoComplete="off"
                onChange={(event) => setDraft({ ...draft, manual_url: event.target.value })} />
            </Field>
          </div>
          <Field label={t('admin.records.notes')}>
            <Textarea value={draft.notes} maxLength={500} rows={2} onChange={(event) => setDraft({ ...draft, notes: event.target.value })} />
          </Field>
          <Field as="div" label={t('admin.records.manual')} hint={t('admin.records.manual.hint')}>
            <div className="flex flex-wrap items-center gap-xs">
              <FileButton accept="application/pdf,.pdf" label={t('admin.records.manual.choose')} onFile={setFile}>
                {t('admin.records.manual.choose')}
              </FileButton>
              <span className="hda-hint" dir="auto">
                {file ? file.name : editing?.manual_file ? editing.manual_file.name : t('admin.records.manual.none')}
              </span>
              {!file && editing?.manual_file ? (
                <Button variant="quiet" onClick={() => dropManual(editing)}>{t('admin.records.manual.remove')}</Button>
              ) : null}
            </div>
          </Field>
          <div className="hda-actions">
            <Button variant="primary" disabled={!ok || busy} onClick={save}>{t('admin.records.save')}</Button>
            <Button variant="quiet" onClick={() => open(null)}>{t('admin.records.cancel')}</Button>
          </div>
        </RowForm>
      ) : (
        <div className="hda-actions">
          <Button variant="primary" onClick={() => open(BLANK)}>{t('admin.records.add')}</Button>
        </div>
      )}
      <StatusLine status={status} />
    </Section>
  );
}
