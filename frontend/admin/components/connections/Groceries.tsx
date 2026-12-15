import { useEffect, useState } from 'react';

import { api } from '../../api';
import type { GroceryShare, GrocerySettings, GroupingMode } from '../../api/connections';
import { t } from '../../../src/core/i18n.js';
import { handOn, shareText } from '../../../src/pages/groceries-share.js';
import { StatusLine, useAction } from '../action';
import { Button, Field, Input, Select } from '../ui/ad';
import { ActionRow } from './shared';

// --- Meals to groceries: staples, aisle order, aisle headings per list -------

const MODES: GroupingMode[] = ['auto', 'on', 'off'];
const LIST = /^todo\.[a-z0-9_]+$/;

/**
 * The house's choices for "Add ingredients to the list" (the review sheet on
 * a recipe and on the meal plan) and for lists shown by aisle: what the house
 * always has, the order its store keeps its aisles in, and whether a list
 * shows aisle headings on Homeframe's screens. The list itself stays a plain
 * list for every other app.
 */
export function Groceries() {
  const [settings, setSettings] = useState<GrocerySettings | null>(null);
  const [staples, setStaples] = useState('');
  const [other, setOther] = useState('');
  const { status, run, busy } = useAction();

  useEffect(() => {
    api
      .getGroceries()
      .then((body) => {
        setSettings(body);
        setStaples(body.staples.join(', '));
      })
      .catch(() => undefined);
  }, []);

  if (!settings) return null;

  const move = (index: number, by: number) => {
    const order = [...settings.aisle_order];
    const [aisle] = order.splice(index, 1);
    if (aisle === undefined) return;
    order.splice(index + by, 0, aisle);
    setSettings({ ...settings, aisle_order: order });
  };
  const setMode = (list: string, grouping: GroupingMode) =>
    setSettings({ ...settings, lists: { ...settings.lists, [list]: { fed: settings.lists[list]?.fed ?? false, grouping } } });
  const lists = Object.entries(settings.lists);

  const save = () =>
    run(t('admin.groceries.saving'), async () => {
      const grouping = Object.fromEntries(lists.map(([list, entry]) => [list, entry.grouping]));
      const named = other.trim().toLowerCase();
      if (LIST.test(named) && !(named in grouping)) grouping[named] = 'on';
      const saved = await api.saveGroceries({
        staples: staples.split(',').map((word) => word.trim()).filter(Boolean),
        aisle_order: settings.aisle_order,
        grouping,
      });
      setSettings(saved);
      setStaples(saved.staples.join(', '));
      setOther('');
      return t('admin.groceries.saved');
    });

  return (
    <div className="hda-fields" aria-label={t('admin.groceries.title')}>
      <p className="hda-dim hda-small m-0">{t('admin.groceries.intro')}</p>
      <ShareList />
      <Field label={t('admin.groceries.staples')} hint={t('admin.groceries.staples.hint')}>
        <Input value={staples} autoComplete="off" onChange={(event) => setStaples(event.target.value)} />
      </Field>
      <Field as="div" label={t('admin.groceries.order')} hint={t('admin.groceries.order.hint')}>
        <ol className="hda-groc-order">
          {settings.aisle_order.map((aisle, index) => {
            const name = t(`aisle.${aisle}`);
            return (
              <li key={aisle}>
                <span>{name}</span>
                <Button size="sm" disabled={index === 0} aria-label={t('admin.groceries.up', { aisle: name })} onClick={() => move(index, -1)}>↑</Button>
                <Button size="sm" disabled={index === settings.aisle_order.length - 1} aria-label={t('admin.groceries.down', { aisle: name })} onClick={() => move(index, 1)}>↓</Button>
              </li>
            );
          })}
        </ol>
      </Field>
      <Field as="div" label={t('admin.groceries.lists')} hint={t('admin.groceries.lists.hint')}>
        {lists.length ? (
          lists.map(([list, entry]) => (
            <div key={list} className="hda-groc-list">
              <code>{list}</code>
              <Select
                value={entry.grouping}
                aria-label={t('admin.groceries.mode.label', { list })}
                onChange={(event) => setMode(list, event.target.value as GroupingMode)}
              >
                {MODES.map((mode) => (
                  <option key={mode} value={mode}>{t(`admin.groceries.mode.${mode}`)}</option>
                ))}
              </Select>
            </div>
          ))
        ) : (
          <p className="hda-dim hda-small m-0">{t('admin.groceries.lists.none')}</p>
        )}
      </Field>
      <Field label={t('admin.groceries.other')} hint={t('admin.groceries.other.hint')}>
        <Input mono value={other} placeholder="todo.shopping_list" autoComplete="off" onChange={(event) => setOther(event.target.value)} />
      </Field>
      <ActionRow>
        <Button disabled={busy} onClick={save}>{t('admin.groceries.save')}</Button>
      </ActionRow>
      <StatusLine status={status} />
    </div>
  );
}

/**
 * Share the shopping list (#136): what is left to buy, as text under its
 * aisles, for a delivery app or whoever is at the store. A phone's share
 * sheet, else the clipboard (src/pages/groceries-share.js).
 */
export function ShareList() {
  const [found, setFound] = useState<GroceryShare | null>(null);
  const [list, setList] = useState('');
  const { status, run, busy } = useAction();

  useEffect(() => {
    api
      .shareGroceries()
      .then((body) => {
        setFound(body);
        setList(body.list);
      })
      .catch(() => undefined);
  }, []);

  if (!found || !found.lists.length) return null;

  const share = () =>
    run(t('admin.groceries.share.reading'), async () => {
      const body = await api.shareGroceries(list);
      const text = shareText(body);
      if (!text) return t('admin.groceries.share.empty', { list: body.name });
      const result = await handOn(text, body.name);
      if (result === 'failed') throw new Error(t('admin.groceries.share.failed'));
      return result === 'copied'
        ? t('admin.groceries.share.copied', { count: body.count, list: body.name })
        : result === 'shared'
          ? t('admin.groceries.share.shared', { list: body.name })
          : '';
    });

  const sort = () =>
    run(t('admin.groceries.sort.sorting'), async () => {
      const body = await api.sortGroceries(list);
      if (!body.count) return t('admin.groceries.share.empty', { list: body.name });
      return body.moved
        ? t('admin.groceries.sort.done', { count: body.count, list: body.name })
        : t('admin.groceries.sort.already', { list: body.name });
    });

  return (
    <Field as="div" label={t('admin.groceries.share')} hint={t('admin.groceries.share.hint')}>
      <div className="hda-groc-list">
        {found.lists.length > 1 ? (
          <Select value={list} aria-label={t('admin.groceries.share.which')} onChange={(event) => setList(event.target.value)}>
            {found.lists.map((item) => (
              <option key={item.id} value={item.id}>{item.name}</option>
            ))}
          </Select>
        ) : (
          <span>{found.name}</span>
        )}
        <div className="flex flex-wrap gap-2">
          <Button disabled={busy || !list} onClick={share}>{t('admin.groceries.share.button')}</Button>
          <Button disabled={busy || !list} onClick={sort}>{t('admin.groceries.sort.button')}</Button>
        </div>
      </div>
      <StatusLine status={status} />
    </Field>
  );
}
