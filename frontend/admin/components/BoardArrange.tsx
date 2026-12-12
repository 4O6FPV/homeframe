/**
 * Arrange mode (#121): a board's tiles, arranged by hand.
 *
 * Which tiles a room's board has is generated (Rooms → Tiles & scenes, the
 * starter boards). How they sit is the household's: drag a tile to reorder it
 * (or press its handle and use the arrow keys, or its Move up / Move down
 * buttons), size it small, medium or large, pin it so it leads on every
 * screen, hide it, say when it shows ("Only show when…"), and show it a
 * second time (Duplicate, #149: the same camera small all day and large after
 * dark, each copy with its own size and rule). The result is the board's
 * arrangement (`dashboard.arrange`, src/core/arrange.js), a layer kept
 * beside the generated tiles, so regenerating them keeps it.
 *
 * One board, one arrangement, unless a shape is given its own (#149): "Arrange
 * for" picks all screens, phones, tablets (#240) or TVs. A shape starts from the arrangement
 * all screens have now and is its own from then on (`arrange.shapes`, drawn in
 * place of the board's on that shape); removing it puts that shape back on
 * the board's.
 *
 * Not a free-form grid, on purpose: the screens still flow the tiles to fit
 * each glass, so one board works on a phone and on a wall. Every change here
 * goes through the editor's one `commit` (undo, redo, save, publish, history),
 * and the device frame beside it shows the arrangement live at the shape
 * chosen (BoardEditor.tsx).
 */

import { useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent as ReactKeyboardEvent, type PointerEvent as ReactPointerEvent } from 'react';
import { ArrowDown, ArrowUp, Copy, Eye, EyeOff, GripVertical, Pin, PinOff, Trash2 } from 'lucide-react';

import { MAX_COPIES, SHAPES, WALL_ROW, copyKey, expandTiles, hasLayer } from '../../src/core/arrange.js';
import { isolate } from '../../src/core/format.js';
import { t } from '../../src/core/i18n.js';
import type { Arrange, ArrangeContext, ArrangeLayer, ArrangeShape, Dashboard, TileArrange, TileSize, TileWhen } from '../types';
import { EntityPicker } from './EntityPicker';
import { HelpLink } from './help/HelpSheet';
import { Button, Check, Input, Note, Segmented, Select } from './ui/ad';

type Tile = Record<string, unknown> & { kind?: string; label?: string; entity?: string; camera?: string };
/** One row: a tile, or a copy of one (`copyOf` its tile's key, `nth` which copy of it). */
type Row = { key: string; tile: Tile; own: TileArrange; copyOf: string | null; nth: number };
type Expanded = { key: string; tile: Tile; copyOf: string | null };

/** The window's generated tiles, as the board has them. */
export function windowTiles(dashboard: Dashboard): Tile[] {
  for (const page of dashboard.pages ?? []) {
    for (const widget of page.widgets ?? []) {
      if (widget.type === 'window') {
        const tiles = (widget.config as { tiles?: unknown } | undefined)?.tiles;
        const own = Array.isArray(tiles) ? (tiles.filter((x) => x && typeof x === 'object') as Tile[]) : [];
        // The board's custom tiles (#42) follow, as on the screens (src/core/custom-tiles.js).
        return [...own, ...(dashboard.custom_tiles ?? []).map((placed) => ({ kind: 'custom', custom: placed.id, label: placed.label }))];
      }
    }
  }
  return [];
}

/** Every tile in the order the screens draw them (pinned first), hidden ones in their place. */
export function arrangedRows(tiles: Tile[], arrange: ArrangeLayer | null | undefined): Row[] {
  const per = arrange?.tiles ?? {};
  const rank = new Map((arrange?.order ?? []).map((key, index) => [key, index]));
  const seen = new Map<string, number>();
  return (expandTiles(tiles, arrange) as Expanded[])
    .map(({ key, tile, copyOf }, index) => {
      if (copyOf !== null) seen.set(copyOf, (seen.get(copyOf) ?? 0) + 1);
      return { key, tile, own: per[key] ?? {}, copyOf, nth: copyOf !== null ? seen.get(copyOf)! : 0, index };
    })
    .sort((a, b) => (a.own.pinned ? 0 : 1) - (b.own.pinned ? 0 : 1)
      || (rank.get(a.key) ?? rank.size + a.index) - (rank.get(b.key) ?? rank.size + b.index))
    .map(({ key, tile, own, copyOf, nth }) => ({ key, tile, own, copyOf, nth }));
}

/** The tiles' keys as the board has them, each copy right after its tile: the order when none is set. */
const naturalKeys = (tiles: Tile[], copies: Record<string, string>) =>
  (expandTiles(tiles, { copies }) as Expanded[]).map((item) => item.key);

/** The layer with nothing set dropped: `null` when it says nothing at all. */
function tidy(layer: Required<ArrangeLayer>, generated: Tile[]): ArrangeLayer | null {
  const tiles: Record<string, TileArrange> = {};
  for (const [key, own] of Object.entries(layer.tiles)) {
    const kept: TileArrange = {};
    if (own.size && own.size !== 'm') kept.size = own.size;
    if (own.pinned) kept.pinned = true;
    if (own.hidden) kept.hidden = true;
    if (own.when && Object.keys(own.when).length) kept.when = own.when;
    if (Object.keys(kept).length) tiles[key] = kept;
  }
  // The order only says something when it is not the generated one.
  const order = layer.order.join('\n') === naturalKeys(generated, layer.copies).join('\n') ? [] : layer.order;
  // No copies: the arrangement is written as it was before there were any.
  const next: ArrangeLayer = Object.keys(layer.copies).length ? { order, tiles, copies: layer.copies } : { order, tiles };
  return hasLayer(next) ? next : null;
}

/** What Arrange mode is arranging: every screen, or one shape's own arrangement (#149). */
export type ArrangeScope = 'all' | ArrangeShape;
const SCOPES = ['all', ...(SHAPES as ArrangeShape[])] as ArrangeScope[];

/** The board's own layer, without its shapes. */
const baseOf = (arrange: Arrange | null | undefined): ArrangeLayer | null => {
  if (!arrange) return null;
  const { order, tiles, copies } = arrange;
  return copies && Object.keys(copies).length ? { order: order ?? [], tiles: tiles ?? {}, copies } : { order: order ?? [], tiles: tiles ?? {} };
};

/** The arrangement from its parts: `null` when the board's layer says nothing and no shape has its own. */
function joined(base: ArrangeLayer | null, shapes: Arrange['shapes']): Arrange | null {
  const own = Object.fromEntries(Object.entries(shapes ?? {}).filter(([, layer]) => layer)) as NonNullable<Arrange['shapes']>;
  if (!Object.keys(own).length) return base && hasLayer(base) ? base : null;
  return { ...(base ?? { order: [], tiles: {} }), shapes: own };
}

const KINDS = ['light', 'cover', 'media', 'climate', 'fan', 'timer', 'camera', 'scene', 'page', 'custom'];
const kindName = (kind: string | undefined) => t(`admin.arrange.kind.${KINDS.includes(kind ?? '') ? kind : 'entity'}`);

/** "18:00–23:00 · someone is home · Guests is on": what a rule says, in a line. */
/** Whether the scope has anything to put back: the board's own layer for all screens, a shape's own for that shape. */
export function scopeArranged(arrange: Arrange | null | undefined, scope: ArrangeScope): boolean {
  return hasLayer(scope === 'all' ? arrange : arrange?.shapes?.[scope]);
}

/**
 * The arrangement with one scope back to the generated order and sizes (#200):
 * the board's own layer for all screens, or one shape's own layer. The other
 * layers stay as they are; a shape keeps a layer of its own (now empty), so it
 * shows the generated tiles and not the arrangement for all screens.
 */
export function restoreScope(arrange: Arrange | null | undefined, scope: ArrangeScope): Arrange | null {
  if (!arrange) return null;
  if (scope === 'all') return joined(null, arrange.shapes);
  if (!arrange.shapes?.[scope]) return arrange;
  return joined(baseOf(arrange), { ...arrange.shapes, [scope]: { order: [], tiles: {} } });
}

export function ruleSummary(when: TileWhen | null | undefined, context: ArrangeContext | null): string {
  if (!when) return '';
  const parts: string[] = [];
  if (when.after || when.before) {
    parts.push(t('admin.arrange.rule.summary.time', { after: when.after || '00:00', before: when.before || '24:00' }));
  }
  if (when.presence === 'home') parts.push(t('admin.arrange.rule.summary.home'));
  if (when.presence === 'room') {
    const room = context?.rooms.find((r) => r.id === when.room)?.name ?? when.room ?? '';
    parts.push(t('admin.arrange.rule.summary.room', { room }));
  }
  if (when.entity) {
    parts.push(t(when.invert ? 'admin.arrange.rule.summary.entityNot' : 'admin.arrange.rule.summary.entity',
      { entity: when.entity, state: when.state || t('admin.arrange.rule.summary.anyOn') }));
  }
  return parts.join(' · ');
}

export function BoardArrange({ dashboard, context, onChange, scope: scopeProp, onScope }: {
  dashboard: Dashboard;
  /** What a rule can name (`GET /api/dashboards/{id}/arrange`); null while it loads. */
  context: ArrangeContext | null;
  /** The new arrangement, through the editor's commit: one undo step each. */
  onChange: (arrange: Arrange | null) => void;
  /** Which screens are being arranged (#149), when the editor holds it (its preview follows); else kept here. */
  scope?: ArrangeScope;
  onScope?: (scope: ArrangeScope) => void;
}) {
  const [ownScope, setOwnScope] = useState('all' as ArrangeScope);
  const tiles = useMemo(() => windowTiles(dashboard), [dashboard]);
  const scope = scopeProp ?? ownScope;
  const whole = dashboard.arrange ?? null;
  /** The shape's own arrangement, when it has one. */
  const override = scope === 'all' ? undefined : whole?.shapes?.[scope];
  /** A shape without its own arrangement shows the board's, and is not arranged here until it has one. */
  const follows = scope !== 'all' && !override;
  const source: ArrangeLayer | null | undefined = scope === 'all' || follows ? whole : override;
  const layer: Required<ArrangeLayer> = useMemo(() => ({
    order: source?.order ?? [], tiles: source?.tiles ?? {}, copies: source?.copies ?? {},
  }), [source]);
  /** The scope's layer written back into the board's arrangement; the other layers stay as they are. */
  const put = useCallback((next: ArrangeLayer | null) => {
    if (scope === 'all') onChange(joined(next, whole?.shapes));
    else onChange(joined(baseOf(whole), { ...(whole?.shapes ?? {}), [scope]: next ?? { order: [], tiles: {} } }));
  }, [scope, whole, onChange]);
  const rows = useMemo(() => arrangedRows(tiles, layer), [tiles, layer]);
  /** Every key the board has now: its tiles and their copies. */
  const keys = useMemo(() => rows.map((row) => row.key), [rows]);
  /** Settings and copies kept for tiles the board does not have now (they apply again if the tile comes back). */
  const dormant = [...new Set([...Object.keys(layer.tiles), ...Object.keys(layer.copies)])].filter((key) => !keys.includes(key));
  const copiesLeft = MAX_COPIES - Object.keys(layer.copies).length;
  /** The tiles a wall's row has no room for: it holds six, the shown tiles past the sixth are not drawn. */
  const offTheRow = useMemo(
    () => (scope === 'phone' ? [] : rows.filter((row) => !row.own.hidden).slice(WALL_ROW)),
    [rows, scope],
  );
  const [said, setSaid] = useState('');
  const [opened, setOpened] = useState<string | null>(null);
  /** A pointer drag under way: which tile, from where, to where, and how far it is pulled. */
  const [drag, setDrag] = useState<{ key: string; from: number; to: number; dy: number; step: number; min: number; max: number } | null>(null);

  const write = useCallback((order: string[], per: Record<string, TileArrange>, copies: Record<string, string> = layer.copies) => {
    put(tidy({ order, tiles: per, copies }, tiles));
  }, [layer.copies, tiles, put]);

  const pickScope = (next: ArrangeScope) => {
    setOwnScope(next);
    onScope?.(next);
    setOpened(null);
  };
  /** Give the shape its own arrangement, starting from the one all screens have now. */
  const startOwn = () => {
    if (scope === 'all') return;
    const start = JSON.parse(JSON.stringify(baseOf(whole) ?? { order: [], tiles: {} })) as ArrangeLayer;
    onChange(joined(baseOf(whole), { ...(whole?.shapes ?? {}), [scope]: start }));
    setSaid(t(`admin.arrange.scope.startedSaid.${scope}`));
  };
  /** Take the shape's own arrangement away: it shows the board's again. */
  const removeOwn = () => {
    if (scope === 'all') return;
    const shapes = { ...(whole?.shapes ?? {}) };
    delete shapes[scope];
    onChange(joined(baseOf(whole), shapes));
    setOpened(null);
    setSaid(t(`admin.arrange.scope.removedSaid.${scope}`));
  };

  const setOwn = (key: string, patch: Partial<TileArrange>) => {
    const own = { ...(layer.tiles[key] ?? {}), ...patch };
    const per = { ...layer.tiles, [key]: own };
    // Pinned tiles lead: the order is written as the screens will draw it.
    const order = arrangedRows(tiles, { order: rows.map((r) => r.key), tiles: per, copies: layer.copies }).map((r) => r.key);
    write(order, per);
  };

  /** The tile again, right after this one, with this one's size, pin and rule to start from (#149). */
  const duplicate = (row: Row) => {
    if (copiesLeft <= 0) return;
    const source = row.copyOf ?? row.key;
    // Never a key that leftover settings still name: a new copy starts from this row, not from them.
    const key = copyKey(source, [...keys, ...Object.keys(layer.copies), ...Object.keys(layer.tiles), ...layer.order]) as string;
    const copies = { ...layer.copies, [key]: source };
    // Shown, whatever this row is: a copy nobody can see is not what was asked for.
    const own = { ...row.own };
    delete own.hidden;
    const per = Object.keys(own).length ? { ...layer.tiles, [key]: own } : layer.tiles;
    const order = rows.map((r) => r.key);
    order.splice(order.indexOf(row.key) + 1, 0, key);
    write(order, per, copies);
    setOpened(null);
    const made = arrangedRows(tiles, { order, tiles: per, copies });
    const at = made.findIndex((r) => r.key === key);
    setSaid(t('admin.arrange.duplicatedSaid', { label: rowLabel(made[at]!), position: at + 1, count: made.length }));
  };

  /** Take a copy away: its tile, and the tile's other copies, stay as they are. */
  const removeCopy = (row: Row) => {
    if (row.copyOf === null) return;
    const copies = { ...layer.copies };
    delete copies[row.key];
    const per = { ...layer.tiles };
    delete per[row.key];
    write(rows.map((r) => r.key).filter((key) => key !== row.key), per, copies);
    if (opened === row.key) setOpened(null);
    setSaid(t('admin.arrange.copyRemovedSaid', { label: rowLabel(row) }));
  };

  /** Move a tile among the others of its group (pinned or not): `to` is its new place in the list. */
  const moveTo = (key: string, to: number) => {
    const from = rows.findIndex((r) => r.key === key);
    if (from < 0 || to === from) return;
    const pinned = Boolean(rows[from]!.own.pinned);
    const group = rows.filter((r) => Boolean(r.own.pinned) === pinned);
    const first = rows.indexOf(group[0]!);
    const clamped = Math.max(first, Math.min(first + group.length - 1, to));
    if (clamped === from) return;
    const order = rows.map((r) => r.key);
    order.splice(from, 1);
    order.splice(clamped, 0, key);
    write(order, layer.tiles);
    const label = rowLabel(rows[from]!);
    setSaid(t('admin.arrange.moved', { label, position: clamped + 1, count: rows.length }));
  };

  const groupBounds = (row: Row) => {
    const group = rows.filter((r) => Boolean(r.own.pinned) === Boolean(row.own.pinned));
    return [rows.indexOf(group[0]!), rows.indexOf(group[group.length - 1]!)] as const;
  };

  /* The rows a drag passes make room for it; nothing reorders until it is put
   * down (one move, one undo step), so the handle keeps its pointer throughout. */
  const shiftOf = (index: number) => {
    if (!drag || index === drag.from) return 0;
    if (drag.from < drag.to && index > drag.from && index <= drag.to) return -drag.step;
    if (drag.to < drag.from && index >= drag.to && index < drag.from) return drag.step;
    return 0;
  };

  if (!tiles.length) {
    return <Note>{t('admin.arrange.empty')}</Note>;
  }

  return (
    <section className="grid gap-sm" aria-labelledby="arrange-title">
      <div className="grid gap-2xs">
        <h3 id="arrange-title" className="m-0 text-md font-semibold">{t('admin.arrange.title')}</h3>
        <p className="m-0 text-sm text-ink-2">
          {t('admin.arrange.hint')} <HelpLink article="arranging-boards">{t('admin.arrange.help')}</HelpLink>
        </p>
      </div>
      {/* What a move did, for a screen reader (a drag says nothing by itself). */}
      <p className="sr-only" role="status" aria-live="polite">{said}</p>
      <p className="sr-only" id="arrange-handle-hint">{t('admin.arrange.handleHint')}</p>
      <Segmented<ArrangeScope>
        label={t('admin.arrange.scope')}
        value={scope}
        options={SCOPES.map((value) => ({ value, label: t(`admin.arrange.scope.${value}`) }))}
        onChange={pickScope}
      />
      {scope !== 'all' && (
        <Note>
          <span className="flex flex-wrap items-center gap-xs">
            {t(follows ? `admin.arrange.scope.follows.${scope}` : `admin.arrange.scope.own.${scope}`)}
            <Button size="tiny" variant={follows ? 'default' : 'quiet'} onClick={follows ? startOwn : removeOwn}>
              {t(follows ? `admin.arrange.scope.start.${scope}` : `admin.arrange.scope.remove.${scope}`)}
            </Button>
          </span>
        </Note>
      )}
      {!follows && offTheRow.length > 0 && (
        <Note tone="alert">
          {t(scope === 'tv' || scope === 'tablet' ? `admin.arrange.offTheRow.${scope}` : 'admin.arrange.offTheRow', {
            count: offTheRow.length,
            labels: offTheRow.map((row) => isolate(rowLabel(row))).join(', '),
          })}
        </Note>
      )}
      {!follows && (
      <ol className="m-0 grid list-none gap-2xs p-0" aria-label={t('admin.arrange.list')}>
        {rows.map((row, index) => {
          const [top, bottom] = groupBounds(row);
          return (
            <TileRow
              key={row.key}
              row={row}
              index={index}
              count={rows.length}
              canUp={index > top}
              canDown={index < bottom}
              context={context}
              ruleOpen={opened === row.key}
              onRuleOpen={(open) => setOpened(open ? row.key : null)}
              onMove={(to) => moveTo(row.key, to)}
              dragged={drag?.key === row.key ? drag.dy : null}
              shift={shiftOf(index)}
              onDrag={(phase, dy = 0, step = 0) => {
                if (phase === 'start') {
                  const [min, max] = groupBounds(row);
                  setDrag({ key: row.key, from: index, to: index, dy: 0, step: step || 1, min, max });
                } else if (phase === 'move') {
                  setDrag((d) => {
                    if (!d) return d;
                    const pulled = Math.max((d.min - d.from) * d.step - 8, Math.min((d.max - d.from) * d.step + 8, dy));
                    return { ...d, dy: pulled, to: Math.max(d.min, Math.min(d.max, d.from + Math.round(pulled / d.step))) };
                  });
                } else {
                  if (phase === 'drop' && drag && drag.key === row.key && drag.to !== drag.from) moveTo(row.key, drag.to);
                  setDrag(null);
                }
              }}
              onOwn={(patch) => {
                setOwn(row.key, patch);
                if (patch.pinned !== undefined) setSaid(t(patch.pinned ? 'admin.arrange.pinnedSaid' : 'admin.arrange.unpinnedSaid', { label: rowLabel(row) }));
                if (patch.hidden !== undefined) setSaid(t(patch.hidden ? 'admin.arrange.hiddenSaid' : 'admin.arrange.shownSaid', { label: rowLabel(row) }));
              }}
              canDuplicate={copiesLeft > 0}
              onDuplicate={() => duplicate(row)}
              onRemoveCopy={() => removeCopy(row)}
              onAnnounce={setSaid}
            />
          );
        })}
      </ol>
      )}
      {!follows && dormant.length > 0 && (
        <Note>
          <span className="flex flex-wrap items-center gap-xs">
            {t('admin.arrange.dormant', { count: dormant.length })}
            <Button size="tiny" variant="quiet" onClick={() => {
              const per = Object.fromEntries(Object.entries(layer.tiles).filter(([key]) => keys.includes(key)));
              const copies = Object.fromEntries(Object.entries(layer.copies).filter(([key]) => keys.includes(key)));
              write(layer.order.filter((key) => keys.includes(key)), per, copies);
            }}>
              {t('admin.arrange.dormantForget')}
            </Button>
          </span>
        </Note>
      )}
    </section>
  );
}

const labelOf = (tile: Tile) => isolate(String(tile.label || tile.entity || tile.camera || tile.kind || ''));
/** A row's name where it must tell a copy from its tile (a control's label, what a move says): "Front door (copy)". */
const rowLabel = (row: Row) => {
  const label = labelOf(row.tile);
  if (row.copyOf === null) return label;
  return row.nth > 1 ? t('admin.arrange.copyLabelN', { label, n: row.nth }) : t('admin.arrange.copyLabel', { label });
};

function TileRow({ row, index, count, canUp, canDown, context, ruleOpen, onRuleOpen, onMove, onOwn, onAnnounce, dragged, shift, onDrag, canDuplicate, onDuplicate, onRemoveCopy }: {
  row: Row;
  index: number;
  count: number;
  canUp: boolean;
  canDown: boolean;
  context: ArrangeContext | null;
  ruleOpen: boolean;
  onRuleOpen: (open: boolean) => void;
  onMove: (to: number) => void;
  onOwn: (patch: Partial<TileArrange>) => void;
  onAnnounce: (words: string) => void;
  /** This row's pull while it is dragged, else null. */
  dragged: number | null;
  /** How far this row steps aside for a drag passing it. */
  shift: number;
  onDrag: (phase: 'start' | 'move' | 'drop' | 'cancel', dy?: number, step?: number) => void;
  /** Whether the board may show one more tile twice (MAX_COPIES). */
  canDuplicate: boolean;
  onDuplicate: () => void;
  /** Only a copy can be removed: a board's own tiles come from its room. */
  onRemoveCopy: () => void;
}) {
  const { tile, own } = row;
  const isCopy = row.copyOf !== null;
  /** The controls' name for this row: a copy says it is one. */
  const label = rowLabel(row);
  const size: TileSize = own.size ?? 'm';
  const summary = ruleSummary(own.when, context);
  const node = useRef<HTMLLIElement | null>(null);
  const handle = useRef<HTMLButtonElement | null>(null);
  /** Keyboard drag: the handle picked up, moved with the arrows, put down with Space. */
  const [grabbed, setGrabbed] = useState(false);
  const drag = useRef<{ y: number; pointer: number } | null>(null);

  // The handle keeps the focus as the row moves (React keeps the node; the list reorders round it).
  useEffect(() => { if (grabbed) handle.current?.focus(); });

  const onHandleKey = (event: ReactKeyboardEvent<HTMLButtonElement>) => {
    if (event.key === ' ' || event.key === 'Enter') {
      event.preventDefault();
      const next = !grabbed;
      setGrabbed(next);
      onAnnounce(t(next ? 'admin.arrange.grabbed' : 'admin.arrange.dropped', { label, position: index + 1, count }));
    } else if (grabbed && (event.key === 'ArrowUp' || event.key === 'ArrowDown')) {
      event.preventDefault();
      if (event.key === 'ArrowUp' ? canUp : canDown) onMove(index + (event.key === 'ArrowUp' ? -1 : 1));
    } else if (grabbed && (event.key === 'Escape' || event.key === 'Tab')) {
      setGrabbed(false);
      onAnnounce(t('admin.arrange.dropped', { label, position: index + 1, count }));
    }
  };

  /* A drag by the handle: the row follows the finger, the rows it passes step
   * aside, and letting go puts it there (BoardArrange's `drag`). */
  const onPointerDown = (event: ReactPointerEvent<HTMLButtonElement>) => {
    if (event.button !== 0 || !node.current) return;
    event.currentTarget.setPointerCapture?.(event.pointerId);
    drag.current = { y: event.clientY, pointer: event.pointerId };
    // One step is this row and the gap after it: the distance to the next row's top.
    const here = node.current.getBoundingClientRect();
    const next = (node.current.nextElementSibling ?? node.current.previousElementSibling)?.getBoundingClientRect();
    onDrag('start', 0, next ? Math.abs(next.top - here.top) : here.height);
  };
  const onPointerMove = (event: ReactPointerEvent<HTMLButtonElement>) => {
    const d = drag.current;
    if (!d || d.pointer !== event.pointerId) return;
    onDrag('move', event.clientY - d.y);
  };
  const endDrag = (event: ReactPointerEvent<HTMLButtonElement>, phase: 'drop' | 'cancel') => {
    if (drag.current?.pointer !== event.pointerId) return;
    drag.current = null;
    onDrag(phase);
  };

  const dragging = dragged !== null;
  const offset = dragging ? dragged : shift;
  return (
    <li
      ref={node}
      className={[
        'grid gap-xs rounded-md border border-rule bg-paper-2 px-sm py-xs',
        own.hidden ? 'opacity-60' : '',
        grabbed || dragging ? 'relative z-10 shadow-lg ring-2 ring-accent' : 'transition-transform duration-150 motion-reduce:transition-none',
      ].join(' ')}
      style={offset ? { transform: `translateY(${offset}px)` } : undefined}
      data-key={row.key}
    >
      <div className="flex flex-wrap items-center gap-xs">
        <button
          ref={handle}
          type="button"
          className="hda-btn hda-btn--quiet hda-btn--tiny hda-btn--icon cursor-grab touch-none active:cursor-grabbing"
          aria-label={t('admin.arrange.handle', { label })}
          aria-pressed={grabbed}
          aria-describedby="arrange-handle-hint"
          onKeyDown={onHandleKey}
          onBlur={() => grabbed && setGrabbed(false)}
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={(event) => endDrag(event, 'drop')}
          onPointerCancel={(event) => endDrag(event, 'cancel')}
        >
          <GripVertical aria-hidden="true" size={16} />
        </button>
        <span className="tabular-nums text-sm text-ink-2" aria-hidden="true">{index + 1}</span>
        <div className="grid min-w-0 flex-[1_1_10rem]">
          <bdi className="truncate font-semibold">{labelOf(tile)}</bdi>
          <span className="truncate text-sm text-ink-2">
            {kindName(tile.kind)}
            {isCopy ? ` · ${row.nth > 1 ? t('admin.arrange.copyN', { n: row.nth }) : t('admin.arrange.copy')}` : ''}
            {own.pinned ? ` · ${t('admin.arrange.pinned')}` : ''}
            {own.hidden ? ` · ${t('admin.arrange.hidden')}` : ''}
            {summary ? ` · ${t('admin.arrange.onlyWhenShort')} ${summary}` : ''}
          </span>
        </div>
        <Segmented<TileSize>
          label={t('admin.arrange.size', { label })}
          value={size}
          options={[
            { value: 's', label: <span title={t('admin.arrange.sizeS')}>{t('admin.arrange.sizeS.short')}</span> },
            { value: 'm', label: <span title={t('admin.arrange.sizeM')}>{t('admin.arrange.sizeM.short')}</span> },
            { value: 'l', label: <span title={t('admin.arrange.sizeL')}>{t('admin.arrange.sizeL.short')}</span> },
          ]}
          onChange={(next) => onOwn({ size: next })}
        />
        <Button
          size="tiny"
          variant="quiet"
          icon
          aria-pressed={Boolean(own.pinned)}
          aria-label={t('admin.arrange.pin', { label })}
          title={t(own.pinned ? 'admin.arrange.unpinTitle' : 'admin.arrange.pinTitle')}
          onClick={() => onOwn({ pinned: !own.pinned })}
        >
          {own.pinned ? <Pin aria-hidden="true" size={16} /> : <PinOff aria-hidden="true" size={16} />}
        </Button>
        <Button
          size="tiny"
          variant="quiet"
          icon
          aria-pressed={Boolean(own.hidden)}
          aria-label={t('admin.arrange.hide', { label })}
          title={t(own.hidden ? 'admin.arrange.showTitle' : 'admin.arrange.hideTitle')}
          onClick={() => onOwn({ hidden: !own.hidden })}
        >
          {own.hidden ? <EyeOff aria-hidden="true" size={16} /> : <Eye aria-hidden="true" size={16} />}
        </Button>
        <Button
          size="tiny"
          variant={own.when ? 'default' : 'quiet'}
          aria-expanded={ruleOpen}
          aria-controls={ruleOpen ? `arrange-rule-${row.key.replace(/[^A-Za-z0-9_-]+/g, '-')}` : undefined}
          onClick={() => onRuleOpen(!ruleOpen)}
        >
          {t('admin.arrange.onlyWhen')}
        </Button>
        <Button
          size="tiny"
          variant="quiet"
          icon
          disabled={!canDuplicate}
          aria-label={t('admin.arrange.duplicateTile', { label })}
          title={canDuplicate ? t('admin.arrange.duplicateTileTitle') : t('admin.arrange.duplicateTileFull', { count: MAX_COPIES })}
          onClick={onDuplicate}
        >
          <Copy aria-hidden="true" size={16} />
        </Button>
        {isCopy && (
          <Button size="tiny" variant="quiet" icon aria-label={t('admin.arrange.removeCopy', { label })} title={t('admin.arrange.removeCopyTitle')} onClick={onRemoveCopy}>
            <Trash2 aria-hidden="true" size={16} />
          </Button>
        )}
        <Button size="tiny" variant="quiet" icon disabled={!canUp} aria-label={t('admin.arrange.up', { label })} title={t('admin.arrange.upTitle')} onClick={() => onMove(index - 1)}>
          <ArrowUp aria-hidden="true" size={16} />
        </Button>
        <Button size="tiny" variant="quiet" icon disabled={!canDown} aria-label={t('admin.arrange.down', { label })} title={t('admin.arrange.downTitle')} onClick={() => onMove(index + 1)}>
          <ArrowDown aria-hidden="true" size={16} />
        </Button>
      </div>
      {ruleOpen && (
        <div id={`arrange-rule-${row.key.replace(/[^A-Za-z0-9_-]+/g, '-')}`}>
          <RuleEditor when={own.when ?? null} context={context} label={label} idBase={row.key} onChange={(when) => onOwn({ when })} />
        </div>
      )}
    </li>
  );
}

/** "Only show when…": a time window, someone home or in the room, an entity's state. Every part set must hold. */
export function RuleEditor({ when, context, label, idBase, onChange }: {
  when: TileWhen | null;
  context: ArrangeContext | null;
  label: string;
  /** Unique per tile, for the fields' ids. */
  idBase: string;
  onChange: (when: TileWhen | null) => void;
}) {
  const rule = when ?? {};
  const set = (patch: Partial<TileWhen>) => {
    const next: TileWhen = { ...rule, ...patch };
    for (const [key, value] of Object.entries(next)) {
      if (value === null || value === undefined || value === '' || (Array.isArray(value) && !value.length) || value === false) {
        delete (next as Record<string, unknown>)[key];
      }
    }
    onChange(Object.keys(next).length ? next : null);
  };
  const timed = Boolean(rule.after || rule.before);
  const rooms = context?.rooms ?? [];
  const people = context?.people ?? [];
  const presence = rule.presence ?? '';
  const id = (part: string) => `arrange-${part}-${idBase.replace(/[^A-Za-z0-9_-]+/g, '-')}`;
  return (
    <fieldset className="m-0 grid gap-xs rounded-md border border-rule p-sm">
      <legend className="px-2xs text-sm font-semibold">{t('admin.arrange.rule.legend', { label })}</legend>
      <p className="m-0 text-sm text-ink-2">{t('admin.arrange.rule.hint')}</p>

      <div className="flex flex-wrap items-center gap-xs">
        <Check
          label={t('admin.arrange.rule.between')}
          checked={timed}
          onChange={(event) => set(event.target.checked ? { after: '18:00', before: '23:00' } : { after: null, before: null })}
        />
        {timed && (
          <>
            <Input type="time" size="sm" className="w-32" aria-label={t('admin.arrange.rule.from')} value={rule.after ?? ''} onChange={(event) => set({ after: event.target.value || null })} />
            <span aria-hidden="true">–</span>
            <Input type="time" size="sm" className="w-32" aria-label={t('admin.arrange.rule.to')} value={rule.before ?? ''} onChange={(event) => set({ before: event.target.value || null })} />
          </>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-xs">
        <label className="text-sm" htmlFor={id('who')}>{t('admin.arrange.rule.who')}</label>
        <Select
          id={id('who')}
          value={presence}
          onChange={(event) => {
            const value = event.target.value as '' | 'home' | 'room';
            if (value === 'home') set({ presence: 'home', people: people.map((p) => p.entity_id), sensors: [], room: null });
            else if (value === 'room') {
              const room = rooms[0];
              set({ presence: 'room', room: room?.id ?? null, sensors: room?.sensors ?? [], people: [] });
            } else set({ presence: null, people: [], sensors: [], room: null });
          }}
        >
          <option value="">{t('admin.arrange.rule.whoAny')}</option>
          <option value="home" disabled={!people.length}>{t('admin.arrange.rule.whoHome')}</option>
          <option value="room" disabled={!rooms.some((r) => r.sensors.length)}>{t('admin.arrange.rule.whoRoom')}</option>
        </Select>
        {presence === 'room' && rooms.length > 1 && (
          <Select
            aria-label={t('admin.arrange.rule.room')}
            value={rule.room ?? ''}
            onChange={(event) => {
              const room = rooms.find((r) => r.id === event.target.value);
              set({ room: room?.id ?? null, sensors: room?.sensors ?? [] });
            }}
          >
            {rooms.map((room) => <option key={room.id} value={room.id}>{room.name}</option>)}
          </Select>
        )}
        {presence === 'room' && !rooms.some((r) => r.sensors.length) && (
          <span className="text-sm text-warn">{t('admin.arrange.rule.noSensors')}</span>
        )}
      </div>

      <div className="grid gap-2xs">
        <EntityPicker label={t('admin.arrange.rule.entity')} value={rule.entity ?? null} onChange={(entity) => set({ entity, ...(entity ? {} : { state: null, invert: false }) })} />
        {rule.entity && (
          <div className="flex flex-wrap items-center gap-xs">
            <Select aria-label={t('admin.arrange.rule.compare')} value={rule.invert ? 'not' : 'is'} onChange={(event) => set({ invert: event.target.value === 'not' })}>
              <option value="is">{t('admin.arrange.rule.is')}</option>
              <option value="not">{t('admin.arrange.rule.isNot')}</option>
            </Select>
            <Input size="sm" className="w-40" aria-label={t('admin.arrange.rule.state')} placeholder={t('admin.arrange.rule.statePlaceholder')} value={rule.state ?? ''} onChange={(event) => set({ state: event.target.value || null })} />
          </div>
        )}
      </div>

      {when && (
        <div>
          <Button size="tiny" variant="quiet" onClick={() => onChange(null)}>{t('admin.arrange.rule.clear')}</Button>
        </div>
      )}
    </fieldset>
  );
}
