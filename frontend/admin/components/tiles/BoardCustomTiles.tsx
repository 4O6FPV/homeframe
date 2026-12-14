/**
 * A board's custom tiles (#42, docs/CUSTOM-TILES.md), in Arrange mode: put an
 * installed tile on the board, choose the thing for each entity it asks for,
 * and tick what it may do. Nothing is given by default: a tile only reads
 * what is chosen here, and every action starts unticked.
 *
 * The placement pins the tile's fingerprint (its content hash): the board
 * runs exactly the code that was reviewed, and a newer version of the tile is
 * offered here, never taken by itself. Once placed, the tile is a row in the
 * list above like any other: order, size, pin, hide and "only show when".
 */

import { useEffect, useMemo, useState } from 'react';

import { api, type CustomTilesListing, type TileVersion } from '../../api';
import type { CustomTilePlacement, Dashboard } from '../../types';
import { EntityPicker } from '../EntityPicker';
import { isOn, useFeatures } from '../features/useFeatures';
import { Button, Check, Field, Input, Note, Select } from '../ui/ad';
import { isolate } from '../../../src/core/format.js';
import { formatList, t } from '../../../src/core/i18n.js';
import { actionName, actionsOf, revokeReason } from './words';

type Draft = { tile: TileVersion; label: string; entities: Record<string, string>; actions: Record<string, string[]>; replaces?: string };

const newId = (taken: string[]) => {
  for (let n = 1; ; n += 1) if (!taken.includes(`tile${n}`)) return `tile${n}`;
};

export function BoardCustomTiles({ dashboard, onChange }: {
  dashboard: Dashboard;
  onChange: (placements: CustomTilePlacement[]) => void;
}) {
  const catalog = useFeatures();
  const on = isOn(catalog, 'custom_tiles');
  const [listing, setListing] = useState<CustomTilesListing | null>(null);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [missing, setMissing] = useState<string | null>(null);
  const placed = dashboard.custom_tiles ?? [];

  useEffect(() => {
    if (!on) return;
    let live = true;
    api.customTiles().then((out) => { if (live) setListing(out); }).catch(() => { if (live) setListing(null); });
    return () => { live = false; };
  }, [on]);

  const versions = useMemo(() => (listing?.tiles ?? []).flatMap((tile) => tile.versions), [listing]);
  const versionOf = (placement: CustomTilePlacement) => versions.find((v) => v.id === placement.tile && v.hash === placement.hash);
  // A version the community gallery withdrew is never offered: not to add, not as an update.
  const usable = useMemo(() => versions.filter((v) => !v.revoked), [versions]);
  const newest = (id: string) => listing?.tiles.find((tile) => tile.id === id)?.versions.find((v) => !v.revoked);

  // Off, with nothing on the board: nothing to say. Placed tiles stay listed so they can be taken off.
  if (!on && placed.length === 0) return null;

  const start = (tile: TileVersion, from?: CustomTilePlacement) => {
    setMissing(null);
    setDraft({
      tile,
      label: from?.label ?? tile.name,
      // An update keeps the things already chosen where the new version still asks for them;
      // what it may do is ticked again by hand, against what the new version asks for.
      entities: Object.fromEntries(tile.entities.flatMap((slot) => {
        const kept = from?.entities[slot.slot];
        return kept ? [[slot.slot, kept] as const] : [];
      })),
      actions: {},
      replaces: from?.id,
    });
  };

  const place = () => {
    if (!draft) return;
    const need = draft.tile.entities.find((slot) => !slot.optional && !draft.entities[slot.slot]);
    if (need) {
      setMissing(t('admin.customTiles.board.needEntity', { label: isolate(need.label) }));
      return;
    }
    const actions = Object.fromEntries(Object.entries(draft.actions).filter(([slot, list]) => list.length && draft.entities[slot]));
    const placement: CustomTilePlacement = {
      id: draft.replaces ?? newId(placed.map((p) => p.id)),
      tile: draft.tile.id,
      hash: draft.tile.hash,
      label: draft.label.trim() || draft.tile.name,
      entities: draft.entities,
      actions,
    };
    onChange(draft.replaces ? placed.map((p) => (p.id === draft.replaces ? placement : p)) : [...placed, placement]);
    setDraft(null);
  };

  const limit = listing?.limits.per_board ?? 3;

  return (
    <section className="grid min-w-0 gap-sm" aria-labelledby="board-custom-tiles">
      <h3 id="board-custom-tiles" className="m-0 text-md font-[650]">{t('admin.customTiles.board.title')}</h3>
      <p className="m-0 max-w-[65ch] text-sm text-ink-2">{t('admin.customTiles.board.hint')}</p>

      {placed.length === 0 && !draft ? <p className="m-0 text-sm text-ink-2">{t('admin.customTiles.board.none')}</p> : null}
      {placed.length > 0 && (
        <ul className="m-0 grid list-none gap-sm p-0">
          {placed.map((placement) => {
            const version = versionOf(placement);
            const update = newest(placement.tile);
            const may = Object.values(placement.actions).flat();
            return (
              <li key={placement.id} className="grid gap-xs" data-custom-placement={placement.id}>
                <div className="flex flex-wrap items-center justify-between gap-sm">
                  <span className="min-w-0 font-[650] [overflow-wrap:anywhere]" dir="auto">{placement.label || version?.name || placement.tile}</span>
                  <Button size="sm" variant="quiet" onClick={() => onChange(placed.filter((p) => p.id !== placement.id))}>
                    {t('admin.customTiles.board.remove')}
                  </Button>
                </div>
                <span className="text-sm text-ink-2">
                  {t('admin.customTiles.board.reads', { list: formatList(Object.values(placement.entities).map((id) => isolate(id))) || '—' })}
                  {' · '}
                  {may.length ? t('admin.customTiles.board.may', { list: actionsOf(may) }) : t('admin.customTiles.board.readOnly')}
                </span>
                {listing && !version ? <Note tone="alert">{t('admin.customTiles.board.missing')}</Note> : null}
                {version?.revoked ? <Note tone="alert">{t('admin.customTiles.board.revoked', { reason: revokeReason(version.revoked) })}</Note> : null}
                {version && update && update.hash !== version.hash && !draft ? (
                  <div className="flex flex-wrap items-center gap-sm text-sm">
                    <span>{t('admin.customTiles.board.newer', { version: update.version })}</span>
                    <Button size="sm" onClick={() => start(update, placement)}>
                      {t('admin.customTiles.board.useNewer', { version: update.version })}
                    </Button>
                  </div>
                ) : null}
              </li>
            );
          })}
        </ul>
      )}

      {on && !draft && (
        placed.length >= limit ? <p className="m-0 text-sm text-ink-2">{t('admin.customTiles.board.full', { count: limit })}</p>
          : usable.length === 0 ? <p className="m-0 text-sm text-ink-2">{t('admin.customTiles.board.noneInstalled')}</p>
            : (
              <Field label={t('admin.customTiles.board.add')}>
                <Select
                  value=""
                  onChange={(event) => {
                    const [id, hash] = event.target.value.split('/');
                    const tile = usable.find((v) => v.id === id && v.hash === hash);
                    if (tile) start(tile);
                  }}
                >
                  <option value="">{t('admin.customTiles.board.pickOne')}</option>
                  {usable.map((v) => (
                    <option key={`${v.id}/${v.hash}`} value={`${v.id}/${v.hash}`}>{`${v.name} ${v.version}`}</option>
                  ))}
                </Select>
              </Field>
            )
      )}

      {draft && (
        <div className="grid gap-sm" data-custom-draft="">
          <Field label={t('admin.customTiles.board.label')}>
            <Input value={draft.label} maxLength={40} onChange={(event) => setDraft({ ...draft, label: event.target.value })} />
          </Field>
          {draft.tile.entities.map((slot) => (
            <div key={slot.slot} className="grid gap-xs">
              <EntityPicker
                label={t('admin.customTiles.board.entity', { label: slot.label })}
                domains={slot.domains}
                value={draft.entities[slot.slot] ?? null}
                allowClear={slot.optional}
                onChange={(entityId) => {
                  const entities = { ...draft.entities };
                  if (entityId) entities[slot.slot] = entityId;
                  else delete entities[slot.slot];
                  // Another thing is another decision: what it may do is ticked again.
                  setDraft({ ...draft, entities, actions: { ...draft.actions, [slot.slot]: [] } });
                }}
              />
              {slot.actions.length === 0 ? (
                <span className="text-sm text-ink-2">{t('admin.customTiles.board.allowNone')}</span>
              ) : !draft.entities[slot.slot] ? (
                // Which boxes there are depends on the kind of thing chosen.
                <span className="text-sm text-ink-2">{t('admin.customTiles.board.chooseFirst', { list: actionsOf(slot.actions) })}</span>
              ) : (
                <div className="flex flex-wrap items-center gap-x-md gap-y-xs text-sm">
                  <span className="text-ink-2">{t('admin.customTiles.board.allow')}</span>
                  {slot.actions
                    // Only the actions of the chosen thing's own kind can ever apply to it.
                    .filter((action) => action.split('.')[0] === draft.entities[slot.slot]?.split('.')[0])
                    .map((action) => (
                      <Check
                        key={action}
                        label={actionName(action)}
                        checked={(draft.actions[slot.slot] ?? []).includes(action)}
                        onChange={(event) => {
                          const had = draft.actions[slot.slot] ?? [];
                          const next = event.target.checked ? [...had, action] : had.filter((a) => a !== action);
                          setDraft({ ...draft, actions: { ...draft.actions, [slot.slot]: next } });
                        }}
                      />
                    ))}
                </div>
              )}
            </div>
          ))}
          {missing ? <Note tone="alert">{missing}</Note> : null}
          <div className="flex flex-wrap gap-sm">
            <Button variant="primary" onClick={place}>{t('admin.customTiles.board.place')}</Button>
            <Button variant="quiet" onClick={() => setDraft(null)}>{t('admin.customTiles.board.cancel')}</Button>
          </div>
        </div>
      )}
    </section>
  );
}
