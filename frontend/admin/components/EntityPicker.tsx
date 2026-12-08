/**
 * Entity picker — FR-B-4.
 *
 * "an entity picker with search + filter by domain/area/device across 2,199
 *  entities… search returns correct matches < 300ms"
 *
 * The live instance actually holds 2,816, and the backend's registry search
 * answers in ~0.35 ms — so the 300 ms budget is entirely a UI problem, not a
 * data problem. Two things protect it:
 *
 *   1. **The full list is fetched once and filtered locally.** A round trip per
 *      keystroke would put network latency inside the budget for no benefit at
 *      this scale.
 *   2. **Results are windowed.** Filtering 2,816 objects is sub-millisecond;
 *      rendering 2,816 DOM rows is not. Only the first slice is rendered, which
 *      is also all a human can look at.
 *
 * Shape: a field whose control is the current choice (its name; the id in the tooltip); open,
 * it becomes a popover — a search input, an area filter, and rows of entity
 * name · id · domain chip. Shared by a dozen screens, so its props are its
 * contract and stay put.
 *
 * A Home Assistant group (a `group.*`, or a light/switch/cover group helper)
 * opens to show its members, and a member that is itself a group opens in
 * turn — "Upstairs" is three room groups, and which lamps a pick will switch
 * should not be a trip to Home Assistant to find out. A member is choosable
 * where the picker's domains allow it, and shown either way.
 */

import { X } from 'lucide-react';
import { useEffect, useId, useMemo, useRef, useState } from 'react';
import { api } from '../api';
import type { AreaInfo, EntityInfo } from '../types';
import { Chip, Input, Select } from './ui/ad';
import { isolate } from '../../src/core/format.js';
import { t } from '../../src/core/i18n.js';

/** Rendering more than this is wasted work — nobody scans a thousand rows. */
const MAX_RENDERED = 100;

interface EntityPickerProps {
  value: string | null;
  onChange: (entityId: string | null) => void;
  /** Restrict to these domains — comes from the widget's supportedDomains. */
  domains?: string[];
  label?: string;
  allowClear?: boolean;
}

let entityCache: EntityInfo[] | null = null;
let areaCache: AreaInfo[] | null = null;
/** Group id → its direct members (backend api/ha.py `group_members`). */
let groupCache: Record<string, string[]> = {};
let inflight: Promise<void> | null = null;
let loadedAt = 0;
/** Shared by every picker on the page, but not for the whole session: an
 *  entity added in Home Assistant (or HA connected in Setup) shows up within
 *  this long rather than at the next reload. An empty answer is not kept. */
const FRESH_MS = 5 * 60_000;

async function ensureLoaded(): Promise<void> {
  if (entityCache?.length && areaCache && Date.now() - loadedAt < FRESH_MS) return;
  if (!inflight) {
    inflight = (async () => {
      const [entities, areas, groups] = await Promise.all([
        // The backend caps `limit` at 500 per request, so the picker asks for
        // the maximum and pages until the list is complete.
        loadAllEntities(),
        api.listAreas(),
        loadGroups(),
      ]);
      entityCache = entities;
      areaCache = areas.areas;
      groupCache = groups;
      loadedAt = Date.now();
    })().finally(() => {
      inflight = null;
    });
  }
  await inflight;
}

/** Members are a nicety: without them a group is still a row to pick. */
async function loadGroups(): Promise<Record<string, string[]>> {
  try {
    return (await api.listHaGroups()).groups ?? {};
  } catch {
    return {};
  }
}

async function loadAllEntities(): Promise<EntityInfo[]> {
  const first = await api.searchEntities({ limit: 500 });
  const all = [...first.entities];
  // `total` is the unlimited match count, so we know how many pages remain.
  // The API has no offset, so widen by domain when the instance is large.
  if (first.total > all.length) {
    const { domains } = await api.listDomains();
    const perDomain = await Promise.all(
      domains.map((domain) => api.searchEntities({ domain: [domain], limit: 500 })),
    );
    const seen = new Set(all.map((entity) => entity.entity_id));
    for (const page of perDomain) {
      for (const entity of page.entities) {
        if (!seen.has(entity.entity_id)) {
          seen.add(entity.entity_id);
          all.push(entity);
        }
      }
    }
  }
  return all;
}

export function EntityPicker({
  value,
  onChange,
  domains,
  label = 'Entity',
  allowClear = true,
}: EntityPickerProps) {
  const [entities, setEntities] = useState<EntityInfo[]>(entityCache ?? []);
  const [areas, setAreas] = useState<AreaInfo[]>(areaCache ?? []);
  const [groups, setGroups] = useState<Record<string, string[]>>(groupCache);
  /** The groups opened to show their members, by path, so the same group opened in two places is two rows. */
  const [opened, setOpened] = useState<Set<string>>(() => new Set());
  const [query, setQuery] = useState('');
  const [areaFilter, setAreaFilter] = useState('');
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(!entityCache);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [lastSearchMs, setLastSearchMs] = useState<number | null>(null);
  const rootRef = useRef<HTMLDivElement | null>(null);
  const labelId = useId();
  const triggerId = useId();

  useEffect(() => {
    let cancelled = false;
    ensureLoaded()
      .then(() => {
        if (cancelled) return;
        setEntities(entityCache ?? []);
        setAreas(areaCache ?? []);
        setGroups(groupCache);
        setLoading(false);
      })
      .catch((cause: Error) => {
        if (cancelled) return;
        setLoadError(cause.message);
        setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  // Close on outside click — a picker that traps focus is its own bug.
  useEffect(() => {
    if (!open) return undefined;
    const onPointerDown = (event: PointerEvent) => {
      if (rootRef.current && !rootRef.current.contains(event.target as Node)) setOpen(false);
    };
    // And on Escape, which is what a popover owes a keyboard.
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setOpen(false);
    };
    document.addEventListener('pointerdown', onPointerDown);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('pointerdown', onPointerDown);
      document.removeEventListener('keydown', onKey);
    };
  }, [open]);

  const domainSet = useMemo(
    () => (domains && domains.length ? new Set(domains) : null),
    [domains],
  );

  const matches = useMemo(() => {
    const started = performance.now();
    const needle = query.trim().toLowerCase();

    const results: EntityInfo[] = [];
    for (const entity of entities) {
      if (domainSet && !domainSet.has(entity.domain)) continue;
      if (areaFilter && entity.area_id !== areaFilter) continue;
      if (needle) {
        const haystack = `${entity.entity_id} ${entity.name} ${entity.area_name ?? ''}`;
        if (!haystack.toLowerCase().includes(needle)) continue;
      }
      results.push(entity);
    }
    results.sort((a, b) => a.name.localeCompare(b.name));
    // Measured and surfaced so the FR-B-4 budget is observable rather than
    // assumed — the e2e test reads this attribute.
    setLastSearchMsSafely(setLastSearchMs, performance.now() - started);
    return results;
  }, [entities, domainSet, areaFilter, query]);

  const byId = useMemo(() => new Map(entities.map((entity) => [entity.entity_id, entity])), [entities]);
  const selected = value ? byId.get(value) : undefined;

  const choose = (entityId: string) => {
    onChange(entityId);
    setOpen(false);
  };
  const toggle = (path: string) =>
    setOpened((current) => {
      const next = new Set(current);
      if (next.has(path)) next.delete(path);
      else next.add(path);
      return next;
    });

  /** One row: the choice itself, and for a group the switch that opens it. */
  const row = (entityId: string, path: string, ancestors: readonly string[]) => {
    const entity = byId.get(entityId);
    const name = entity?.name ?? entityId;
    const domain = entity?.domain ?? entityId.split('.')[0] ?? '';
    const choosable = !domainSet || domainSet.has(domain);
    // A group that contains one of its own ancestors would open forever.
    const members = (groups[entityId] ?? []).filter((member) => !ancestors.includes(member));
    const isOpen = opened.has(path);
    return (
      <li key={path}>
        <div className="hda-picker__row">
          <button
            type="button"
            aria-pressed={entityId === value}
            disabled={!choosable}
            title={choosable ? undefined : `A ${domain} cannot be picked here`}
            className={`hda-picker__option${entityId === value ? ' is-selected' : ''}`}
            onClick={() => choose(entityId)}
          >
            <span className="hda-picker__who">
              <span className="hda-picker__name" dir="auto">{name}</span>
              <span className="hda-picker__id">{entityId}</span>
            </span>
            <Chip tone="plain" className="hda-picker__domain">{domain}</Chip>
            {entity?.area_name && <span className="hda-picker__where" dir="auto">{entity.area_name}</span>}
          </button>
          {members.length > 0 && (
            <button
              type="button"
              className="hda-picker__expand"
              aria-expanded={isOpen}
              aria-label={`${isOpen ? 'Hide' : 'Show'} the ${members.length} in ${isolate(name)}`}
              onClick={() => toggle(path)}
            >
              {members.length}
              <svg viewBox="0 0 16 16" aria-hidden="true" focusable="false"><path d="M6 4l4 4-4 4" /></svg>
            </button>
          )}
        </div>
        {isOpen && members.length > 0 && (
          <ul className="hda-picker__members" aria-label={`In ${isolate(name)}`}>
            {members.map((member) => row(member, `${path}/${member}`, [...ancestors, entityId]))}
          </ul>
        )}
      </li>
    );
  };

  return (
    <div className="hda-picker hda-field" ref={rootRef} data-search-ms={lastSearchMs ?? ''}>
      {label ? (
        <span className="hda-field__label" id={labelId}>
          {label}
        </span>
      ) : null}

      <button
        type="button"
        id={triggerId}
        className={`hda-picker__trigger${open ? ' is-open' : ''}${!selected && value ? ' is-missing' : ''}`}
        aria-haspopup="dialog"
        aria-expanded={open}
        // Named by its label *and* its own text, so "Add an occupancy sensor
        // Select an entity…" answers both the screen's name for the field and
        // what the button says — which is how the screens' tests find it.
        aria-labelledby={label ? `${labelId} ${triggerId}` : undefined}
        onClick={() => setOpen((current) => !current)}
      >
        {selected ? (
          // The household's name for it; the id only in the tooltip (§9.1).
          <span className="hda-picker__selected" title={selected.entity_id}>
            <span className="hda-picker__name" dir="auto">{selected.name}</span>
          </span>
        ) : value ? (
          // A dashboard can reference an entity that no longer exists (FR-HA-9);
          // show the id rather than pretending nothing is set.
          <span className="hda-picker__selected hda-picker__selected--missing">
            <span className="hda-picker__name">Unknown entity</span>
            <span className="hda-picker__id">{value}</span>
          </span>
        ) : (
          <span className="hda-picker__placeholder">Select an entity…</span>
        )}
        <svg className="hda-picker__caret" viewBox="0 0 16 16" aria-hidden="true" focusable="false">
          <path d="M4 6l4 4 4-4" />
        </svg>
      </button>

      {open && (
        <div className="hda-picker__panel" role="dialog" aria-label={`Choose ${label || 'an entity'}`}>
          <div className="hda-picker__filters">
            <Input
              autoFocus
              size="sm"
              type="search"
              aria-label="Search entities"
              placeholder={loading ? 'Loading entities…' : `Search ${entities.length} entities…`}
              value={query}
              onChange={(event) => setQuery(event.target.value)}
            />
            <Select
              className="hda-picker__area"
              aria-label="Area"
              value={areaFilter}
              onChange={(event) => setAreaFilter(event.target.value)}
            >
              <option value="">All areas</option>
              {areas.map((area) => (
                <option key={area.area_id} value={area.area_id}>
                  {area.name}
                </option>
              ))}
            </Select>
          </div>

          <p className="hda-picker__meta" role="status">
            {t('admin.picker.matches', { count: matches.length })}
            {lastSearchMs !== null && ` · ${lastSearchMs.toFixed(1)} ms`}
            {matches.length > MAX_RENDERED && ` · showing first ${MAX_RENDERED}`}
          </p>

          <ul className="hda-picker__list">
            {allowClear && value && (
              <li>
                <button
                  type="button"
                  className="hda-picker__option hda-picker__option--clear"
                  onClick={() => {
                    onChange(null);
                    setOpen(false);
                  }}
                >
                  Clear selection
                </button>
              </li>
            )}
            {matches.slice(0, MAX_RENDERED).map((entity) => row(entity.entity_id, entity.entity_id, []))}
            {!loading && matches.length === 0 && (
              <li className="hda-picker__empty">
                {loadError ? `Could not load the entities: ${loadError}` : entities.length === 0 ? 'No entities yet — is Home Assistant connected?' : 'No entities match'}
              </li>
            )}
          </ul>
        </div>
      )}
    </div>
  );
}

/**
 * Setting state during render is illegal in React; defer to a microtask.
 * The value is diagnostic only, so a frame of lag is irrelevant.
 */
function setLastSearchMsSafely(setter: (value: number) => void, value: number): void {
  queueMicrotask(() => setter(value));
}

/** "binary_sensor.kitchen_motion" → "Kitchen motion": what to say before Home
 *  Assistant's own name is known, or for an entity it no longer has. */
export function nameFromId(entityId: string): string {
  const object = entityId.slice(entityId.indexOf('.') + 1).replace(/_/g, ' ').trim();
  return object ? object[0]!.toUpperCase() + object.slice(1) : entityId;
}

/**
 * An entity by the name Home Assistant gives it, never its id (ADMIN-UX-PLAN
 * §9.1: ids only in a tooltip). Shares the picker's cache, so a page of chips
 * costs one load.
 */
export function EntityName({ id }: { id: string }) {
  const [name, setName] = useState(() => entityCache?.find((entity) => entity.entity_id === id)?.name);
  useEffect(() => {
    if (name) return undefined;
    let live = true;
    ensureLoaded()
      .then(() => { if (live) setName(entityCache?.find((entity) => entity.entity_id === id)?.name); })
      .catch(() => undefined);
    return () => { live = false; };
  }, [id, name]);
  return <span title={id}>{name || nameFromId(id)}</span>;
}

/** Test seam: the module-level cache would otherwise leak between tests. */
export function _resetEntityCache(): void {
  entityCache = null;
  areaCache = null;
  groupCache = {};
  inflight = null;
}

/**
 * Several entities: the chosen ones as removable chips, and the one picker to
 * add another. The only way to choose entities for a list (ADMIN-UX-PLAN
 * P0-6): no typed ids, no comma-separated fields.
 */
export function EntityListPicker({
  value,
  onChange,
  domains,
  label,
}: {
  value: string[];
  onChange: (entityIds: string[]) => void;
  domains?: string[];
  label: string;
}) {
  const names = useEntityNames();
  return (
    <div className="grid gap-xs">
      {value.length > 0 && (
        <ul className="m-0 flex list-none flex-wrap gap-xs p-0" aria-label={label}>
          {value.map((id) => (
            <li key={id} className="hda-chip" title={id}>
              <bdi>{names[id] ?? id}</bdi>
              <button
                type="button"
                className="hda-chip__remove"
                aria-label={`Remove ${isolate(names[id] ?? id)}`}
                onClick={() => onChange(value.filter((other) => other !== id))}
              >
                <X size={14} aria-hidden="true" />
              </button>
            </li>
          ))}
        </ul>
      )}
      <EntityPicker
        value={null}
        label={value.length ? `Add another to ${label.toLowerCase()}` : label}
        domains={domains}
        allowClear={false}
        onChange={(id) => { if (id && !value.includes(id)) onChange([...value, id]); }}
      />
    </div>
  );
}

/** Friendly names for entity ids, from the picker's shared cache. */
function useEntityNames(): Record<string, string> {
  const [names, setNames] = useState<Record<string, string>>(() => namesOf(entityCache));
  useEffect(() => {
    let live = true;
    ensureLoaded().then(() => { if (live) setNames(namesOf(entityCache)); }).catch(() => undefined);
    return () => { live = false; };
  }, []);
  return names;
}

function namesOf(list: EntityInfo[] | null): Record<string, string> {
  const out: Record<string, string> = {};
  for (const entity of list ?? []) out[entity.entity_id] = entity.name || entity.entity_id;
  return out;
}
