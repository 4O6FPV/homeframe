/**
 * One TV's editor: how its home screen looks, what is on it, what its buttons
 * do, its photos and which screensaver it uses — and installing and managing Homeframe on it.
 *
 * Edits are a draft until Save. Save sends only the top-level keys that
 * changed (the server merges shallowly, so a nested object goes whole), and
 * the server pushes the result straight to the TV if it is connected — the
 * line beside the button says which happened. A save with nothing changed
 * still pushes, which is the hub's way of nudging a TV that missed one.
 *
 * The pickers are fed from Home Assistant's live state list (one fetch, then
 * filtered by domain here), not from Homeframe's entity registry, because the TV
 * reads HA directly and only cares about what HA has right now.
 *
 * "Install and manage" is ADB against the TV itself. Discovery is read-only
 * and backs the TV's own settings up first; rollback restores exactly that
 * backup; the two steps that change what the TV boots into ask first.
 */

import { useEffect, useId, useMemo, useState } from 'react';

import { api, ApiError } from '../api';
import { useUnsavedGuard } from '../hooks/useUnsavedGuard';
import { tvHub, type AdbAction, type HaEntityLite, type TvAlbum, type TvConfig, type TvEntities, type TvInfo, type TvLeaveBy, type TvVehicle } from '../tvhub';
import { confirmDialog } from './ui/confirm';
import { EntityPicker } from './EntityPicker';
import { Button, Check, Chip, ChipAction, Empty, Field, Input, Note, Select, Status, Textarea } from './ui/ad';
import { Section } from './Shell';
import { useAction } from './action';
import { ScreensaverPicker } from './Screensavers';
import { THEMES, TvPreview } from './TvPreview';
import { TvSetup } from './TvSetup';
import { isolate } from '../../src/core/format.js';
import { t } from '../../src/core/i18n.js';
import { TvTheme } from './themes/TvTheme';
import { ScreenLanguage, useHouseLanguage } from './ScreenLanguage';

// --- the vocabulary ------------------------------------------------------------

const LAYOUTS: [string, string, string][] = [
  ['frame', 'Frame', 'Clock top-left, weather top-right, events on the left, apps along the bottom.'],
  ['panel', 'Panel', 'A live info and controls column on the left, apps along the bottom.'],
  ['minimal', 'Minimal', 'Big clock and weather only; apps slide up when you press a button.'],
];
/** A choice card (a layout, a theme): the chosen one ringed in the accent. */
const OPTION = 'flex cursor-pointer rounded-(--radius-chip) border border-rule bg-paper-2 px-sm py-xs text-start text-ink [font:inherit] focus-visible:[box-shadow:var(--ring-offset)] focus-visible:outline-none aria-pressed:border-accent aria-pressed:shadow-[inset_0_0_0_1px_var(--color-accent)]';

const INFO: [string, string][] = [
  ['people', "Who's home and where"], ['doors', 'Doors, gates, garage, locks'], ['dogs', 'Pets fed (and their meals due)'],
  ['packages', 'Packages at the door'], ['laundry', 'Laundry done'], ['timers', 'Running timers'],
  ['now_playing', 'Playing elsewhere in the house'], ['alerts', 'Weather and house alerts'],
  ['leave_by', 'Leave-by times (workday mornings)'], ['sun', 'Next sunrise / sunset'],
  ['alarms', 'Alarms in the next 24 h'], ['tomorrow', "Tomorrow's weather"],
];
/** Info card lines whose label is in the catalog (said when drawn, in the admin's language). */
const INFO_SAID = ['trash'];
/**
 * One-press buttons the server runs from this TV's own entities (backend tv/actions.py): id,
 * label, default icon. "Your script's action" passes any name to the house's own one-press
 * script (Setup → Connections → Your own Home Assistant scripts), which then runs every button.
 */
const QUICK_ACTIONS: [string, string, string][] = [
  ['scene', 'Turn on a scene…', 'bulb'], ['script', 'Run a script…', 'bulb'],
  ['lights_toggle', 'Room lights on/off', 'bulb'], ['timer_10', '10-minute timer', 'timer'],
  ['dogs_fed', 'Pets fed', 'paw'], ['music_resume', 'Resume music here', 'music'],
  ['music_pause_all', 'Pause music everywhere', 'music'], ['bedtime', 'Goodnight', 'moon'],
  ['bedroom_lights_off_30', 'Lights off countdown', 'timer'], ['lock_up', 'Lock the front door', 'lock'],
  ['garage_close', 'Close the garage', 'garage'], ['laundry_ack', 'Laundry seen', 'bulb'],
  ['tv_off', 'Turn this TV off', 'moon'], ['custom', "Your script's action…", 'bulb'],
];
const PICKED = new Set(['scene', 'script']);
/** What the editor's select shows for a stored action. */
function quickKind(action: string): string {
  if (action.startsWith('scene:')) return 'scene';
  if (action.startsWith('script:')) return 'script';
  return QUICK_ACTIONS.some(([value]) => value === action && value !== 'custom' && !PICKED.has(value)) ? action : 'custom';
}
const QUICK_ICONS = ['bulb', 'timer', 'paw', 'music', 'moon', 'lock', 'garage', 'film', 'game'];
const ICON_STYLES: [string, string][] = [['glyph', 'Themed'], ['banner', 'App banner'], ['custom', 'Custom icon']];
const KEY_ACTIONS: [string, string][] = [
  ['', 'Nothing'], ['show_cameras', 'Cameras'], ['next_wallpaper', 'Next background'],
  ['start_screensaver', 'Slideshow'], ['go_home', 'Home'],
];
const COLOR_KEYS = ['red', 'green', 'yellow', 'blue'];
const EXTRAS: [string, string][] = [
  ['new_in_plex', 'Plex row: New, Continue, This week, Watchlist, Leaving soon (opens straight into Plex)'],
  ['coming_soon', 'Coming soon in the Plex row: what was requested in Overseerr and is on its way'],
  ['resume', 'Offer "Continue …?" when the TV is turned on (something stopped in the last 4 hours)'],
  ['bedtime', 'Bedtime wind-down (dims the home screen in the evening)'],
  ['guest', 'Hide calendars and personal info in guest mode'],
  ['notes', 'Show family notes'],
  ['sounds', 'Quiet click sounds when moving around the home screen'],
];

const domainOf = (entityId: string) => entityId.split('.')[0] ?? '';
/** A comma-separated field, forgiving about spaces. */
// A note per line; blank lines are kept while typing (the server drops them on save).
const asLines = (value: string) => (value === '' ? [] : value.split('\n'));
const asList = (value: string) => value.split(',').map((part) => part.trim()).filter(Boolean);
/** Swap two places in a list, for the ↑/↓ buttons. */
function swap<T>(list: T[], a: number, b: number): T[] {
  const next = [...list];
  const first = next[a];
  const second = next[b];
  if (first === undefined || second === undefined) return list;
  next[a] = second;
  next[b] = first;
  return next;
}

/** The top-level keys whose values differ — the shallow patch the server merges. */
export function configPatch(before: TvConfig, after: TvConfig): Partial<TvConfig> {
  const patch: Partial<TvConfig> = {};
  for (const key of new Set([...Object.keys(before), ...Object.keys(after)])) {
    if (JSON.stringify(before[key]) !== JSON.stringify(after[key])) patch[key] = after[key];
  }
  return patch;
}

// --- small controls --------------------------------------------------------------

/** A set of ticks over a list of ids. */
function Checks({ options, value, onChange }: { options: [string, string][]; value: string[]; onChange: (next: string[]) => void }) {
  return (
    <div className="flex flex-wrap gap-x-md gap-y-2xs">
      {options.map(([id, label]) => (
        <Check
          key={id}
          label={label}
          checked={value.includes(id)}
          onChange={(event) => onChange(event.target.checked ? [...value, id] : value.filter((entry) => entry !== id))}
        />
      ))}
    </div>
  );
}

/**
 * Which cameras the TV shows: all of Frigate's, so one added to Frigate appears by
 * itself, or only the ones ticked. Its favorites (long-press a tile on the TV) lead its
 * grid, in the order they were favourited; here they can be reordered or cleared.
 */
export function CameraChoice({
  cameras,
  mode,
  chosen,
  favorites,
  onChange,
}: {
  /** Frigate's cameras, in its order, by the household's names. */
  cameras: [string, string][];
  mode: 'all' | 'chosen';
  chosen: string[];
  favorites: string[];
  onChange: (patch: Partial<Pick<TvConfig, 'cameras_mode' | 'cameras' | 'camera_favorites'>>) => void;
}) {
  const name = useId();
  const labels = new Map(cameras);
  const label = (camera: string) => labels.get(camera) ?? `${camera} (not in Frigate)`;
  // A camera Frigate no longer has stays listed while it is ticked, so it can be unticked.
  const options: [string, string][] = [
    ...cameras,
    ...chosen.filter((camera) => !labels.has(camera)).map((camera): [string, string] => [camera, label(camera)]),
  ];
  const choices: ['all' | 'chosen', string, string][] = [
    ['all', 'All cameras', 'new ones appear automatically'],
    ['chosen', 'Only these', 'pick below'],
  ];
  return (
    <>
      <Field as="div" label="Cameras">
        <ul className={CAMERA_CHOICES} role="radiogroup" aria-label="Cameras">
          {choices.map(([value, title, hint]) => (
            <li key={value}>
              <label className={CAMERA_CHOICE}>
                <input
                  type="radio"
                  name={name}
                  checked={mode === value}
                  onChange={() => onChange(
                    // "Only these" starts from every camera ticked, to untick the unwanted.
                    value === 'chosen' && chosen.length === 0
                      ? { cameras_mode: value, cameras: cameras.map(([id]) => id) }
                      : { cameras_mode: value },
                  )}
                />
                <span><b>{title}</b><span className="font-normal text-ink-2"> — {hint}</span></span>
              </label>
            </li>
          ))}
        </ul>
        {mode === 'chosen' && (
          <Checks options={options} value={chosen} onChange={(next) => onChange({ cameras: next })} />
        )}
      </Field>
      <Field as="div" label="Favorite cameras" hint="Set on the TV: hold OK on a camera. Favorites come first, in this order.">
        {favorites.length === 0 ? (
          <span className="text-xs text-ink-2">None yet.</span>
        ) : (
          <div className="hda-stack hda-stack--tight">
            <div className="hda-chips">
              {favorites.map((camera, index) => (
                <Chip tone="plain" className="gap-1 pe-1" key={camera}>
                  <bdi>{label(camera)}</bdi>
                  {index > 0 && (
                    <ChipAction label={`Move ${label(camera)} earlier`} onClick={() => onChange({ camera_favorites: swap(favorites, index - 1, index) })}>‹</ChipAction>
                  )}
                  <ChipAction label={`Remove ${label(camera)} from favorites`} onClick={() => onChange({ camera_favorites: favorites.filter((entry) => entry !== camera) })}>×</ChipAction>
                </Chip>
              ))}
            </div>
            <div><Button size="sm" variant="quiet" onClick={() => onChange({ camera_favorites: [] })}>Clear favorites</Button></div>
          </div>
        )}
      </Field>
    </>
  );
}

const CAMERA_CHOICES = 'm-0 grid list-none gap-xs p-0 [&_b]:font-semibold';
const CAMERA_CHOICE = 'hda-check [&_input]:mt-0.5 [&_input]:mb-0 [&_input]:size-4 [&_input]:flex-none [&_input]:cursor-pointer [&_input]:accent-accent [&_input:focus-visible]:rounded-full [&_input:focus-visible]:[box-shadow:var(--ring-offset)] [&_input:focus-visible]:outline-none';

/**
 * An ordered list of entities: chips you can reorder and remove, and a search
 * under them. The order is the order on the TV.
 */
function EntityList({
  entities,
  value,
  onChange,
  placeholder,
  label,
}: {
  entities: HaEntityLite[];
  value: string[];
  onChange: (next: string[]) => void;
  placeholder?: string;
  label: string;
}) {
  const [query, setQuery] = useState('');
  const needle = query.toLowerCase();
  const matches = query.length < 2 ? [] : entities
    .filter((entity) => !value.includes(entity.entity_id) && `${entity.entity_id} ${entity.name}`.toLowerCase().includes(needle))
    .slice(0, 8);
  const names = useMemo(() => new Map(entities.map((entity) => [entity.entity_id, entity.name])), [entities]);
  return (
    <div className="hda-stack hda-stack--tight">
      {value.length > 0 && (
        <div className="hda-chips">
          {value.map((id, index) => (
            <Chip tone="plain" className="gap-1 pe-1" key={id}>
              <bdi>{names.get(id) ?? id}</bdi>
              {index > 0 && (
                <ChipAction label={`Move ${names.get(id) ?? id} earlier`} onClick={() => onChange(swap(value, index - 1, index))}>‹</ChipAction>
              )}
              <ChipAction label={`Remove ${names.get(id) ?? id}`} onClick={() => onChange(value.filter((entry) => entry !== id))}>×</ChipAction>
            </Chip>
          ))}
        </div>
      )}
      <Input
        value={query}
        placeholder={placeholder ?? 'Search Home Assistant…'}
        aria-label={label}
        onChange={(event) => setQuery(event.target.value)}
      />
      {matches.length > 0 && (
        <div className="grid overflow-hidden rounded-(--radius-chip) border border-rule bg-paper-2 [&>button]:flex [&>button]:cursor-pointer [&>button]:flex-wrap [&>button]:items-baseline [&>button]:gap-xs [&>button]:border-0 [&>button]:bg-transparent [&>button]:px-sm [&>button]:py-xs [&>button]:text-start [&>button]:text-ink [&>button]:[font:inherit] [&>button:focus-visible]:bg-paper-3 [&>button:focus-visible]:outline-none [&>button:hover]:bg-paper-3" role="listbox" aria-label={`${label} matches`}>
          {matches.map((entity) => (
            <button
              type="button"
              role="option"
              aria-selected={false}
              key={entity.entity_id}
              onClick={() => {
                onChange([...value, entity.entity_id]);
                setQuery('');
              }}
            >
              <bdi>{entity.name}</bdi> <code className="hda-id">{entity.entity_id}</code>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

/**
 * Which of the house's entities the info lines, the morning and night screens and
 * the one-press buttons read. A role left empty hides its line or button on the TV.
 */
function HouseEntities({
  entities,
  value,
  onChange,
  vehicles = [],
}: {
  entities: HaEntityLite[];
  value: TvEntities;
  onChange: (next: TvEntities) => void;
  /** The cars Home Assistant has; with more than one, a picker fills the car's fields. */
  vehicles?: TvVehicle[];
}) {
  const ofDomain = (...domains: string[]) => entities.filter((entity) => domains.includes(domainOf(entity.entity_id)));
  const nameOf = (id: string) => entities.find((entity) => entity.entity_id === id)?.name ?? id;
  const set = <K extends keyof TvEntities>(key: K, next: TvEntities[K]) => onChange({ ...value, [key]: next });
  /** One entity for a role: the shared picker, cleared to "". */
  const pick = (key: keyof TvEntities, label: string, domains: string[]) => (
    <EntityPicker label={label} domains={domains} value={(value[key] as string | undefined) || null} onChange={(id) => set(key, id ?? '')} />
  );
  const people = value.people ?? [];
  const leaveBy = value.leave_by ?? [];
  const car = value.car ?? {};
  const bedtime = value.bedtime ?? {};
  const setLeave = (index: number, patch: Partial<TvLeaveBy>) =>
    set('leave_by', leaveBy.map((entry, at) => (at === index ? { ...entry, ...patch } : entry)));
  return (
    <>
      <Field as="div" label="People" hint="Who's home, and the names in the morning and night greetings.">
        <EntityList label="Add a person" entities={ofDomain('person')} value={people} onChange={(next) => set('people', next)} placeholder="Add a person…" />
      </Field>
      {people.length > 0 && (
        <div className="hda-fields hda-fields--pair">
          {people.map((person) => (
            <EntityPicker
              key={person}
              label={`Which room ${nameOf(person)} is in`}
              domains={['sensor']}
              value={value.person_rooms?.[person] || null}
              onChange={(id) => set('person_rooms', { ...(value.person_rooms ?? {}), [person]: id ?? '' })}
            />
          ))}
        </div>
      )}
      <Field as="div" label="Alarms">
        <EntityList label="Add an alarm" entities={ofDomain('input_datetime')} value={value.alarms ?? []} onChange={(next) => set('alarms', next)} placeholder="Add an alarm time…" />
      </Field>
      <Field as="div" label="Leave-by times" hint="Shown on workday mornings until the person leaves.">
        <div className="hda-stack hda-stack--tight">
          {leaveBy.map((entry, index) => (
            <div key={index} className="hda-fields hda-fields--pair">
              <EntityPicker label="Leave by" domains={['sensor', 'input_datetime']} value={entry.sensor || null} onChange={(id) => setLeave(index, { sensor: id ?? '' })} />
              <EntityPicker label="Works today" domains={['binary_sensor', 'sensor', 'input_boolean']} value={entry.works_today || null} onChange={(id) => setLeave(index, { works_today: id ?? '' })} />
              <Field label="Whose">
                <Select value={entry.person ?? ''} onChange={(event) => setLeave(index, { person: event.target.value })}>
                  <option value="">—</option>
                  {people.map((person) => <option key={person} value={person}>{nameOf(person)}</option>)}
                </Select>
              </Field>
              <div className="hda-row items-end">
                <Field label="Shown as" className="hda-grow">
                  <Input value={entry.name ?? ''} placeholder="their name" onChange={(event) => setLeave(index, { name: event.target.value })} />
                </Field>
                <Button size="sm" onClick={() => set('leave_by', leaveBy.filter((_, at) => at !== index))}>Remove</Button>
              </div>
            </div>
          ))}
          <div><Button size="sm" onClick={() => set('leave_by', [...leaveBy, { sensor: '' }])}>Add a leave-by time</Button></div>
        </div>
      </Field>
      <Field as="div" label="Drive times" hint="The slowest is shown under a leave-by time.">
        <EntityList label="Add a drive time" entities={ofDomain('sensor')} value={value.travel ?? []} onChange={(next) => set('travel', next)} placeholder="Add a travel-time sensor…" />
      </Field>
      {vehicles.length > 1 && (
        <Field label="Which car" hint="Fills in the car's name, battery, range and cable from Home Assistant. You can change any of them after.">
          <Select
            value={vehicles.find((found) => (found.tv_role.level || found.tv_role.range) && found.tv_role.level === car.level && found.tv_role.range === car.range)?.id ?? ''}
            onChange={(event) => {
              const found = vehicles.find((vehicle) => vehicle.id === event.target.value);
              if (found) set('car', { ...found.tv_role });
            }}
          >
            <option value="">Choose a car…</option>
            {vehicles.map((vehicle) => <option key={vehicle.id} value={vehicle.id}>{vehicle.name}</option>)}
          </Select>
        </Field>
      )}
      <div className="hda-fields hda-fields--pair">
        <Field label="Car">
          <Input value={car.name ?? ''} placeholder="Car" onChange={(event) => set('car', { ...car, name: event.target.value })} />
        </Field>
        <EntityPicker label="Car range" domains={['sensor']} value={car.range || null} onChange={(id) => set('car', { ...car, range: id ?? '' })} />
        <EntityPicker label="Car battery" domains={['sensor']} value={car.level || null} onChange={(id) => set('car', { ...car, level: id ?? '' })} />
        <EntityPicker label="Car plugged in" domains={['binary_sensor', 'sensor']} value={car.cable || null} onChange={(id) => set('car', { ...car, cable: id ?? '' })} />
        {pick('front_lock', 'Front door lock', ['lock'])}
        {pick('garage_door', 'Garage door', ['cover'])}
      </div>
      <Field as="div" label="Doors and gates">
        <EntityList label="Add a door or gate" entities={ofDomain('binary_sensor')} value={value.door_sensors ?? []} onChange={(next) => set('door_sensors', next)} placeholder="Add a door sensor…" />
      </Field>
      <div className="hda-fields hda-fields--pair">
        {pick('packages', 'Packages at the door', ['input_number', 'sensor', 'counter'])}
        {pick('pets_fed', 'Pets last fed', ['input_datetime'])}
        {pick('pets_fed_by', 'Fed by', ['input_text'])}
        <Field label="Pets' names" hint={'In the morning and night notes, e.g. "Rex and Bella".'}>
          <Input value={value.pet_names ?? ''} onChange={(event) => set('pet_names', event.target.value)} />
        </Field>
        {pick('severe_weather', 'Severe weather warned', ['input_datetime'])}
        {pick('guest_mode', 'Guest mode', ['input_boolean'])}
        {pick('plex_new', 'New in Plex', ['sensor'])}
        {pick('plex_watchlist', 'Plex watchlist', ['sensor'])}
        {pick('room_lights_map', 'Lights by room', ['sensor'])}
        <EntityPicker label="Goodnight countdown" domains={['timer']} value={bedtime.timer || null} onChange={(id) => set('bedtime', { ...bedtime, timer: id ?? '' })} />
        <EntityPicker label="Lights-off countdown" domains={['timer']} value={bedtime.lights_off_timer || null} onChange={(id) => set('bedtime', { ...bedtime, lights_off_timer: id ?? '' })} />
      </div>
      <Field as="div" label="Timers">
        <EntityList label="Add a timer" entities={ofDomain('timer')} value={value.timers ?? []} onChange={(next) => set('timers', next)} placeholder="Add a timer…" />
      </Field>
      <Field as="div" label="Laundry done" hint="Washer and dryer flags; an id with “dryer” in it is the dryer.">
        <EntityList label="Add a laundry flag" entities={ofDomain('input_boolean', 'binary_sensor')} value={value.laundry ?? []} onChange={(next) => set('laundry', next)} placeholder="Add a washer or dryer…" />
      </Field>
    </>
  );
}

// --- the editor --------------------------------------------------------------------

export function TvEditor({ id, onBack }: { id: string; onBack: () => void }) {
  const [tv, setTv] = useState<TvInfo | null>(null);
  /** What the server has: the baseline the draft is diffed against. */
  const [saved, setSaved] = useState<TvConfig | null>(null);
  const [cfg, setCfg] = useState<TvConfig | null>(null);
  const [entities, setEntities] = useState<HaEntityLite[]>([]);
  const [entitiesError, setEntitiesError] = useState<string | null>(null);
  const [albums, setAlbums] = useState<TvAlbum[]>([]);
  // Frigate's cameras by the household's names (Connections → Camera names).
  const [cameras, setCameras] = useState<[string, string][]>([]);
  const [vehicles, setVehicles] = useState<TvVehicle[]>([]);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [ip, setIp] = useState('');
  const [adbOut, setAdbOut] = useState<string | null>(null);
  const save = useAction();
  /** An ADB step is running: one at a time, so a double click cannot start two installs. */
  const [adbBusy, setAdbBusy] = useState(false);
  /** The setup guide, open on this page: how a TV added but never installed is finished. */
  const [guide, setGuide] = useState(false);
  /** The house's language, named by "Use the house’s". */
  const house = useHouseLanguage();

  useEffect(() => {
    let live = true;
    tvHub.getTv(id)
      .then((loaded) => {
        if (!live) return;
        setTv(loaded);
        setSaved(loaded.config);
        setCfg(loaded.config);
        setIp(loaded.last_ip || '');
      })
      .catch((cause) => live && setLoadError(cause instanceof ApiError ? cause.message : String(cause)));
    tvHub.listAlbums().then((list) => live && setAlbums(list)).catch(() => undefined);
    tvHub.vehicles().then(({ vehicles: list }) => live && setVehicles(list)).catch(() => undefined);
    api.listCameras()
      .then(({ cameras: list }) => live && setCameras(list.map((camera) => [camera.name, camera.label ?? camera.name])))
      .catch(() => undefined);
    // HA being down is not a reason to refuse to edit; the pickers just say so.
    tvHub.haEntities()
      .then((list) => live && Array.isArray(list) && setEntities(list))
      .catch((cause) => live && setEntitiesError(cause instanceof ApiError ? cause.message : String(cause)));
    return () => { live = false; };
  }, [id]);

  const apps = useMemo(() => {
    const reported = new Map((tv?.apps ?? []).map((app) => [app.package, app.label] as [string, string]));
    // A favorite the TV has not reported (yet) still needs a row and a name.
    for (const favorite of cfg?.favorites ?? []) {
      if (!reported.has(favorite.package)) reported.set(favorite.package, favorite.package);
    }
    return reported;
  }, [tv, cfg]);

  const dirty = Boolean(saved && cfg && Object.keys(configPatch(saved, cfg)).length > 0);
  const leave = useUnsavedGuard(dirty, `${tv ? isolate(tv.name) : 'this TV'}'s settings`);
  const back = () => void leave(onBack);

  if (loadError) {
    return (
      <div className="hda-stack">
        <div><Button size="sm" variant="quiet" onClick={onBack}><span className="hda-flip-rtl" aria-hidden="true">←</span> Screens</Button></div>
        <Status status={{ tone: 'error', message: loadError }} />
      </div>
    );
  }
  if (!tv || !cfg || !saved) return <Empty>Loading…</Empty>;

  const set = <K extends keyof TvConfig>(key: K, value: TvConfig[K]) => setCfg((current) => (current ? { ...current, [key]: value } : current));
  const setIn = <K extends 'wallpaper' | 'bedtime'>(key: K, sub: string, value: unknown) =>
    setCfg((current) => (current ? { ...current, [key]: { ...(current[key] ?? {}), [sub]: value } } : current));

  const onSave = () =>
    save.run('Saving…', async () => {
      const result = await tvHub.saveConfig(id, configPatch(saved, cfg));
      setSaved(result.config);
      setCfg(result.config);
      return result.pushed ? 'Saved and sent to the TV.' : 'Saved. The TV picks it up when it reconnects.';
    });

  const adb = async (what: AdbAction, label: string) => {
    setAdbBusy(true);
    setAdbOut(`Working: ${label}…`);
    try {
      const result = await tvHub.adb(id, what, { ip: ip || null });
      setAdbOut(JSON.stringify(result, null, 2));
    } catch (cause) {
      setAdbOut(`✕ ${cause instanceof ApiError ? cause.message : String(cause)}`);
    } finally {
      setAdbBusy(false);
    }
  };

  /** The TV's keyboard is the phone bridge: put Gboard (or Leanback) back, only when asked. */
  const restoreOnScreenKeyboard = async () => {
    setAdbBusy(true);
    setAdbOut(t('admin.tv.keyboard.working'));
    try {
      const result = await tvHub.adbKeyboard(id, { ip: ip || null });
      setTv((current) => (current ? { ...current, keyboard: { default: result.keyboard, on_screen: true } } : current));
      setAdbOut(t('admin.tv.keyboard.done'));
    } catch (cause) {
      setAdbOut(`✕ ${cause instanceof ApiError ? cause.message : String(cause)}`);
    } finally {
      setAdbBusy(false);
    }
  };

  /** After a factory reset: install, then make it the home screen, in one go. */
  const restore = async () => {
    if (!(await confirmDialog({
      title: `Reinstall Homeframe on the ${isolate(tv.name)} TV and make it the home screen again?`,
      action: 'Set it up again',
      tone: 'default',
    }))) return;
    const steps: [AdbAction, string][] = [['deploy', 'Installing'], ['make-default', 'Making it the home screen']];
    setAdbBusy(true);
    try {
      for (const [what, label] of steps) {
        setAdbOut(`${label}…`);
        try {
          await tvHub.adb(id, what, { ip: ip || null });
        } catch (cause) {
          setAdbOut(`✕ ${label} failed: ${cause instanceof ApiError ? cause.message : String(cause)}`);
          return;
        }
      }
      setAdbOut('✓ Done: Homeframe is installed, set up and the home screen again.');
    } finally {
      setAdbBusy(false);
    }
  };

  const ofDomain = (...domains: string[]) => entities.filter((entity) => domains.includes(domainOf(entity.entity_id)));
  const favorites = cfg.favorites ?? [];
  const albumOptions: [string, string][] = albums.map((album) => [album.id, `${album.name} (${album.count})`]);
  const wallpaperPreview = albums.find((album) => (cfg.wallpaper?.albums ?? []).includes(album.id))?.images?.[0];
  const installed = new Set((tv.apps ?? []).map((app) => app.package));
  const quickActions = cfg.quick_actions ?? [];
  const extras = [
    cfg.new_in_plex && 'new_in_plex',
    cfg.coming_soon && 'coming_soon',
    cfg.resume_prompt !== false && 'resume',
    cfg.bedtime?.enabled && 'bedtime',
    cfg.guest_hide_personal && 'guest',
    cfg.notes && 'notes',
    cfg.sounds && 'sounds',
  ].filter((entry): entry is string => Boolean(entry));

  return (
    <div className="hda-stack hda-stack--loose">
      {/* The name and Save stay in view while the long page scrolls. */}
      <div className="hda-row sticky top-0 z-2 bg-paper py-xs [&_.hda-h2]:m-0">
        <Button size="sm" variant="quiet" onClick={back}><span className="hda-flip-rtl" aria-hidden="true">←</span> Screens</Button>
        <h2 className="hda-h2" dir="auto">{tv.name}</h2>
        <span className="hda-grow" />
        <Status status={save.status} />
        <Button variant="primary" onClick={onSave} disabled={save.busy} state={save.busy ? 'loading' : 'idle'}>
          {save.busy ? 'Saving…' : dirty ? 'Save' : 'Save and resend'}
        </Button>
      </div>

      {entitiesError && (
        <Note tone="alert">{t('admin.tv.entitiesFailed', { error: entitiesError })}</Note>
      )}

      {guide ? (
        <Section id="tv-setup" title="Set up this TV">
          <TvSetup tv={tv} onClose={() => setGuide(false)} />
        </Section>
      ) : !tv.app_version && (
        <div className="hda-row">
          <Note tone="accent" className="hda-grow">Homeframe is not on this TV yet.</Note>
          <Button variant="primary" onClick={() => setGuide(true)}>Continue setting up</Button>
        </div>
      )}

      {tv.keyboard && !tv.keyboard.on_screen && (
        <div className="hda-row" data-testid="tv-keyboard">
          <Note tone="accent" className="hda-grow">{t('admin.tv.keyboard.note')}</Note>
          <Button disabled={adbBusy} onClick={() => void restoreOnScreenKeyboard()}>{t('admin.tv.keyboard.use')}</Button>
        </div>
      )}

      <div className="grid grid-cols-2 items-start gap-xl max-[1000px]:grid-cols-1">
        <div className="hda-stack hda-stack--loose min-w-0">
          <Section title="Look">
            <TvPreview cfg={cfg} wallpaper={wallpaperPreview} labels={apps} />
            {/* A card per choice, the chosen one ringed. */}
            <div className="flex flex-wrap gap-xs" role="group" aria-label="Layout">
              {LAYOUTS.map(([layout, label, hint]) => (
                <button
                  type="button"
                  key={layout}
                  className={`${OPTION} flex-[1_1_9rem] flex-col gap-3xs`}
                  aria-pressed={cfg.layout === layout}
                  onClick={() => set('layout', layout)}
                >
                  <b>{label}</b><span className="text-xs text-ink-2">{hint}</span>
                </button>
              ))}
            </div>
            <div className="flex flex-wrap gap-xs" role="group" aria-label="Theme">
              {THEMES.map(([theme, label, swatch]) => (
                <button
                  type="button"
                  key={theme}
                  className={`${OPTION} flex-[0_1_auto] items-center gap-xs`}
                  aria-pressed={cfg.theme === theme}
                  onClick={() => set('theme', theme)}
                >
                  <span className="size-4.5 rounded-[4px] border border-rule" style={{ background: swatch }} />{label}
                </button>
              ))}
            </div>
            <TvTheme
              tv={tv}
              accent={cfg.accent}
              layout={cfg.layout}
              onAccent={(accent) => set('accent', accent)}
            />
            <div className="hda-fields hda-fields--pair">
              <Field label="Text size">
                <Select value={String(cfg.text_scale ?? 1)} onChange={(event) => set('text_scale', Number(event.target.value))}>
                  <option value="1">Normal</option>
                  <option value="1.12">Large</option>
                  <option value="1.24">Larger</option>
                </Select>
              </Field>
            </div>
            <div className="hda-field">
              <label className="hda-field__label" htmlFor="tv-language">{t('admin.screen.language.label')}</label>
              <ScreenLanguage
                id="tv-language"
                value={cfg.locale}
                house={house}
                onChange={(locale) => set('locale', locale)}
              />
              <span className="hda-field__hint" id="tv-language-hint">{t('admin.screen.language.hint')}</span>
            </div>
          </Section>

          <Section
            title="Apps"
            hint="Favorites appear in order on the home screen; every other app is in All apps. The list fills in once Homeframe runs on this TV."
          >
            {favorites.length > 0 && (
              <div className="hda-rows">
                {favorites.map((favorite, index) => (
                  <div className="hda-rowitem" key={favorite.package}>
                    <span className="hda-rowitem__lead">
                      <span>
                        {apps.get(favorite.package) ?? favorite.package}
                        {installed.size > 0 && !installed.has(favorite.package) && (
                          <span className="hda-dim hda-small"> · not installed on this TV</span>
                        )}
                      </span>
                    </span>
                    <span className="hda-rowitem__actions">
                      <Select
                        className="w-auto min-w-36"
                        aria-label={`Icon for ${apps.get(favorite.package) ?? favorite.package}`}
                        value={favorite.icon}
                        onChange={(event) => set('favorites', favorites.map((entry) => (entry.package === favorite.package ? { ...entry, icon: event.target.value } : entry)))}
                      >
                        {ICON_STYLES.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                      </Select>
                      <Button size="tiny" icon aria-label="Move up" disabled={index === 0} onClick={() => set('favorites', swap(favorites, index - 1, index))}>↑</Button>
                      <Button size="tiny" icon aria-label="Move down" disabled={index === favorites.length - 1} onClick={() => set('favorites', swap(favorites, index, index + 1))}>↓</Button>
                      <Button size="tiny" onClick={() => set('favorites', favorites.filter((entry) => entry.package !== favorite.package))}>Remove</Button>
                    </span>
                  </div>
                ))}
              </div>
            )}
            <Select
              aria-label="Add a favorite"
              value=""
              onChange={(event) => event.target.value && set('favorites', [...favorites, { package: event.target.value, icon: 'glyph' }])}
            >
              <option value="">Add a favorite…</option>
              {[...apps].filter(([pkg]) => !favorites.some((favorite) => favorite.package === pkg)).map(([pkg, label]) => (
                <option key={pkg} value={pkg}>{label}</option>
              ))}
            </Select>
            <p className="hda-dim hda-small">Custom icons are uploaded once on the App icons page and used wherever you pick "Custom icon".</p>
          </Section>

          <Section title="Home screen information">
            <Field label="Weather">
              <Select value={cfg.weather_entity ?? ''} onChange={(event) => set('weather_entity', event.target.value)}>
                {!ofDomain('weather').some((entity) => entity.entity_id === cfg.weather_entity) && (
                  <option value={cfg.weather_entity ?? ''}>{cfg.weather_entity || '—'}</option>
                )}
                {ofDomain('weather').map((entity) => <option key={entity.entity_id} value={entity.entity_id}>{entity.name}</option>)}
              </Select>
            </Field>
            <Field as="div" label="Calendars">
              <EntityList label="Add a calendar" entities={ofDomain('calendar')} value={cfg.calendars ?? []} onChange={(next) => set('calendars', next)} placeholder="Add a calendar…" />
            </Field>
            {(cfg.calendars ?? []).length > 0 && (
              <Field as="div" label="Each calendar's color, icon, and whose it is" hint={'Shown after its events, e.g. "· Alex"; blank = shared.'}>
                <div className="hda-rows">
                  {(cfg.calendars ?? []).map((calendar) => {
                    const style = cfg.calendar_styles?.[calendar] ?? {};
                    const name = entities.find((entity) => entity.entity_id === calendar)?.name ?? calendar;
                    const setStyle = (patch: { color?: string; icon?: string }) =>
                      set('calendar_styles', { ...(cfg.calendar_styles ?? {}), [calendar]: { ...style, ...patch } });
                    return (
                      <div key={calendar} className="hda-row py-2xs">
                        <span className="hda-grow" dir="auto">{name}</span>
                        <Input type="color" className="hda-input--color" aria-label={`Color for ${isolate(name)}`} value={style.color || '#ffffff'} onChange={(event) => setStyle({ color: event.target.value })} />
                        <Input size="sm" className="w-18" aria-label={`Icon for ${isolate(name)}`} value={style.icon ?? ''} maxLength={2} placeholder="icon" onChange={(event) => setStyle({ icon: event.target.value })} />
                        <Input
                          size="sm"
                          className="w-32"
                          aria-label={`Whose is ${isolate(name)}`}
                          value={cfg.calendar_names?.[calendar] ?? ''}
                          placeholder="shared"
                          onChange={(event) => set('calendar_names', { ...(cfg.calendar_names ?? {}), [calendar]: event.target.value })}
                        />
                      </div>
                    );
                  })}
                </div>
              </Field>
            )}
            <Field label="Don't show events containing" hint="Comma-separated, for this TV only, on top of the house's list (Design → Look). They stay in the calendar.">
              <Input value={(cfg.calendar_hide ?? []).join(', ')} onChange={(event) => set('calendar_hide', asList(event.target.value))} />
            </Field>
            <Field as="div" label="Info panel" hint="The Panel layout, and the Frame layout's side.">
              <Checks options={[...INFO, ...INFO_SAID.map((id): [string, string] => [id, t(`admin.tv.info.${id}`)])]} value={cfg.info_panel ?? []} onChange={(next) => set('info_panel', next)} />
            </Field>
            <Field as="div" label="Status chips">
              <EntityList label="Add a status chip" entities={entities} value={cfg.sensor_chips ?? []} onChange={(next) => set('sensor_chips', next)} placeholder="Add a lock, door, sensor…" />
            </Field>
          </Section>

          <Section
            title="What the info lines read"
            hint="The house's own entities for the info panel, the morning and night screens and the one-press buttons. Anything left empty is simply not shown."
          >
            <HouseEntities entities={entities} vehicles={vehicles} value={cfg.entities ?? {}} onChange={(next) => set('entities', next)} />
          </Section>
        </div>

        <div className="hda-stack hda-stack--loose min-w-0">
          <Section title="Room controls and cameras" hint="Controls are tiles you can press with the remote. Cameras open from the Cameras tile or the red button.">
            <Field as="div" label="Quick controls">
              <EntityList
                label="Add a quick control"
                entities={ofDomain('light', 'switch', 'cover', 'scene', 'script', 'fan', 'media_player', 'climate')}
                value={cfg.quick_controls ?? []}
                onChange={(next) => set('quick_controls', next)}
                placeholder="Add a light, scene, blind…"
              />
            </Field>
            <CameraChoice
              cameras={cameras}
              mode={cfg.cameras_mode ?? 'all'}
              chosen={cfg.cameras ?? []}
              favorites={cfg.camera_favorites ?? []}
              onChange={(patch) => setCfg((current) => (current ? { ...current, ...patch } : current))}
            />
            <Field as="div" label="Remote color buttons">
              <div className="hda-fields hda-fields--pair">
                {COLOR_KEYS.map((key) => (
                  <Field key={key} label={key[0]!.toUpperCase() + key.slice(1)}>
                    <Select value={cfg.color_keys?.[key] ?? ''} onChange={(event) => set('color_keys', { ...(cfg.color_keys ?? {}), [key]: event.target.value })}>
                      {KEY_ACTIONS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                    </Select>
                  </Field>
                ))}
              </div>
            </Field>
          </Section>

          <Section
            title="One-press buttons and pop-ups"
            hint="Buttons under the cards on the home screen, run by Homeframe with this TV's room and entities (below). Pop-ups (laundry, timers, reminders, people at the door…) come from Home Assistant."
          >
            {quickActions.length > 0 && (
              <div className="hda-rows">
                {quickActions.map((action, index, all) => {
                  const kind = quickKind(action.action);
                  const isScene = kind === 'scene';
                  const isScript = kind === 'script';
                  const isCustom = kind === 'custom';
                  const update = (patch: Partial<typeof action>) =>
                    set('quick_actions', all.map((entry, at) => (at === index ? { ...entry, ...patch } : entry)));
                  return (
                    // Label, action, icon, buttons; the scene picker under them. On a phone:
                    // two columns, the scene picker before the buttons.
                    <div key={index} className="grid grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)_minmax(0,.8fr)_auto] items-center gap-xs border-b border-rule py-xs last:border-b-0 max-[560px]:grid-cols-2">
                      <Input size="sm" aria-label="Button label" value={action.label} onChange={(event) => update({ label: event.target.value })} />
                      <Select
                        aria-label="What it does"
                        value={kind}
                        onChange={(event) => {
                          const picked = event.target.value;
                          const known = QUICK_ACTIONS.find(([value]) => value === picked);
                          const next = PICKED.has(picked) ? `${picked}:` : picked === 'custom' ? '' : picked;
                          update({ action: next, icon: known?.[2] ?? action.icon });
                        }}
                      >
                        {QUICK_ACTIONS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                      </Select>
                      <Select aria-label="Icon" value={action.icon} onChange={(event) => update({ icon: event.target.value })}>
                        {QUICK_ICONS.map((icon) => <option key={icon} value={icon}>{icon}</option>)}
                      </Select>
                      <span className="flex gap-2xs max-[560px]:order-2 max-[560px]:col-span-full max-[560px]:justify-end">
                        <Button size="tiny" icon aria-label="Move up" disabled={index === 0} onClick={() => set('quick_actions', swap(all, index - 1, index))}>↑</Button>
                        <Button size="tiny" icon aria-label="Move down" disabled={index === all.length - 1} onClick={() => set('quick_actions', swap(all, index, index + 1))}>↓</Button>
                        <Button size="tiny" onClick={() => set('quick_actions', all.filter((_, at) => at !== index))}>Remove</Button>
                      </span>
                      {isScene && (
                        <Select className="col-span-full max-[560px]:order-1" aria-label="Scene" value={action.action.slice(6)} onChange={(event) => update({ action: `scene:${event.target.value}` })}>
                          <option value="">Pick a scene…</option>
                          {ofDomain('scene').map((entity) => <option key={entity.entity_id} value={entity.entity_id.slice(6)}>{entity.name}</option>)}
                        </Select>
                      )}
                      {isScript && (
                        <Select className="col-span-full max-[560px]:order-1" aria-label="Script" value={action.action.slice(7)} onChange={(event) => update({ action: `script:${event.target.value}` })}>
                          <option value="">Pick a script…</option>
                          {ofDomain('script').map((entity) => <option key={entity.entity_id} value={entity.entity_id.slice(7)}>{entity.name}</option>)}
                        </Select>
                      )}
                      {isCustom && (
                        <Input
                          size="sm"
                          mono
                          className="col-span-full max-[560px]:order-1"
                          aria-label="Your script's action"
                          placeholder="the action name your one-press script knows"
                          value={action.action}
                          onChange={(event) => update({ action: event.target.value.trim() })}
                        />
                      )}
                    </div>
                  );
                })}
              </div>
            )}
            <div>
              <Button size="sm" onClick={() => set('quick_actions', [...quickActions, { label: 'Lights', action: 'lights_toggle', icon: 'bulb' }])}>
                Add a button
              </Button>
            </div>
            <Check
              label="Goodnight here happens at once, so ask first (elsewhere it counts down)"
              checked={cfg.goodnight_now === true}
              onChange={(event) => set('goodnight_now', event.target.checked)}
            />
            <Check label="Show pop-up alerts on this TV" checked={cfg.alerts !== false} onChange={(event) => set('alerts', event.target.checked)} />
            {/* Official weather alerts (#240): each choice off until it is turned on. */}
            <Field as="div" label={t('admin.tv.weather.label')} hint={t('admin.tv.weather.hint')}>
              <Check
                label={t('admin.tv.weather.line')}
                checked={cfg.weather_alerts === true}
                onChange={(event) => set('weather_alerts', event.target.checked)}
              />
              <Check
                label={t('admin.tv.weather.wake')}
                checked={cfg.wake_for_weather === true}
                onChange={(event) => set('wake_for_weather', event.target.checked)}
              />
              {cfg.wake_for_weather === true ? (
                <Check
                  label={t('admin.tv.weather.night')}
                  checked={cfg.wake_for_weather_at_night === true}
                  onChange={(event) => set('wake_for_weather_at_night', event.target.checked)}
                />
              ) : null}
            </Field>
            <Field label="Opening a camera pop-up while something plays">
              <Select value={cfg.camera_alert_mode ?? 'pip'} onChange={(event) => set('camera_alert_mode', event.target.value)}>
                <option value="pip">Camera big, keep watching</option>
                <option value="pause">Pause the show, camera full screen</option>
              </Select>
            </Field>
            <Field as="div" label="Lights button" hint="Short press: all on/off; hold: each light. Empty = Home Assistant's room map.">
              <EntityList label="Add a light" entities={ofDomain('light')} value={cfg.room_lights ?? []} onChange={(next) => set('room_lights', next)} placeholder="Add a light…" />
            </Field>
            <Field label="Sleep-timer button" hint="The remote key that opens the sleep menu over any app, e.g. KEYCODE_F1; empty = none.">
              <Input mono value={(cfg.sleep_keys ?? []).join(', ')} onChange={(event) => set('sleep_keys', asList(event.target.value))} />
            </Field>
            <Field label="This room's speaker" hint={'The music card\'s "Play here", and Resume music.'}>
              <Select value={cfg.music_player ?? ''} onChange={(event) => set('music_player', event.target.value)}>
                <option value="">None</option>
                {ofDomain('media_player').map((entity) => <option key={entity.entity_id} value={entity.entity_id}>{entity.name}</option>)}
              </Select>
            </Field>
            <Field as="div" label="Speakers on the music card" hint="What is playing around the house, and where music can move to. Until you choose, every Music Assistant player.">
              <EntityList label="Add a speaker" entities={ofDomain('media_player')} value={cfg.music_players ?? []} onChange={(next) => set('music_players', next)} placeholder="Add a speaker…" />
            </Field>
            <Check
              label={'"Ask the speaker" on the search screen (the room has a voice assistant)'}
              checked={cfg.voice_search === true}
              onChange={(event) => set('voice_search', event.target.checked)}
            />
            <Field label="Home Assistant connection" hint="Through this server: the TV needs no Home Assistant token, and it falls back to its own if the server is gone for a minute. A Kid, Guest or Simple TV always goes through this server and gets no token.">
              <Select value={cfg.ha_transport ?? 'direct'} onChange={(event) => set('ha_transport', event.target.value as 'direct' | 'proxy')}>
                <option value="direct">Direct, with the TV's own token</option>
                <option value="proxy">Through this server</option>
              </Select>
            </Field>
            <Field label="TV set's address (LG webOS)" hint="Asked every 10 s whether the set is on, for binary_sensor.<room>_tv_screen in Home Assistant. Empty: read from HDMI-CEC through the box. Give the set a fixed address in the router.">
              <Input mono value={cfg.tv_set?.host ?? ''} placeholder="e.g. 192.0.2.143" onChange={(event) => set('tv_set', event.target.value.trim() ? { kind: 'webos', host: event.target.value.trim() } : null)} />
            </Field>
            <Field label="Thermostat chip">
              <Select value={cfg.climate_entity ?? ''} onChange={(event) => set('climate_entity', event.target.value)}>
                <option value="">None</option>
                {ofDomain('climate').map((entity) => <option key={entity.entity_id} value={entity.entity_id}>{entity.name}</option>)}
              </Select>
            </Field>
          </Section>

          <Section title="Background" hint="The background photo comes from every album you tick, a new one at the pace below. Add photos and Immich albums in Pictures.">
            <Checks options={albumOptions} value={cfg.wallpaper?.albums ?? []} onChange={(next) => setIn('wallpaper', 'albums', next)} />
            <Field label="Change the background every … minutes" hint="0 = keep one photo. Up to 1440 (once a day).">
              <Input type="number" min={0} max={1440} className="max-w-32" value={cfg.wallpaper?.rotate_minutes ?? 30} onChange={(event) => setIn('wallpaper', 'rotate_minutes', Math.min(1440, Math.max(0, Math.round(Number(event.target.value) || 0))))} />
            </Field>
            <Field as="div" label="After sunset, use these instead" hint="None ticked = the same photos.">
              <Checks options={albumOptions} value={cfg.wallpaper?.evening_albums ?? []} onChange={(next) => setIn('wallpaper', 'evening_albums', next)} />
            </Field>
            <Check label="Darken the photo a little after sunset" checked={cfg.wallpaper?.evening_dim !== false} onChange={(event) => setIn('wallpaper', 'evening_dim', event.target.checked)} />
          </Section>

          <Section title="Screensaver" hint="Its photos and timings are shared with the other screens that use it.">
            <ScreensaverPicker
              value={cfg.screensaver_id}
              onChange={(id) => setCfg((current) => (current ? { ...current, screensaver_id: id } : current))}
            />
          </Section>

          <Section title="Morning screen" hint="Brought up by a rule or by Home Assistant (show_morning). The check-in at 7:45 says when it was expected and did not show; a TV that should go off after it is checked once its time is up.">
            <Field as="div" label="Expected on mornings when this is on" hint="A workday sensor, say. None: the check-in never misses it.">
              <EntityPicker
                label="Expected when"
                domains={['binary_sensor', 'input_boolean', 'schedule', 'switch']}
                value={cfg.morning_check?.expected || null}
                onChange={(entityId) => set('morning_check', { ...cfg.morning_check, expected: entityId ?? '' })}
              />
            </Field>
            <Check
              label="This TV should be off once the morning screen's time is up (Home Assistant turns it off)"
              checked={cfg.morning_check?.off_after === true}
              onChange={(event) => set('morning_check', { ...cfg.morning_check, off_after: event.target.checked })}
            />
            <Field label="Morning notes (one per line; leave empty for the built-in ones)" hint={'One shows at a time, taking turns. "{pets}" becomes the pets\' names.'}>
              <Textarea rows={4} value={(cfg.morning_notes ?? []).join('\n')} onChange={(event) => set('morning_notes', asLines(event.target.value))} />
            </Field>
          </Section>

          <Section title="Night screen">
            <Field label="Night notes (one per line; leave empty for the built-in ones)" hint={'One shows at a time, taking turns. "{pets}" becomes the pets\' names.'}>
              <Textarea rows={4} value={(cfg.night_notes ?? []).join('\n')} onChange={(event) => set('night_notes', asLines(event.target.value))} />
            </Field>
          </Section>

          <Section title="Extras">
            <Checks
              options={EXTRAS}
              value={extras}
              onChange={(next) => setCfg((current) => (current ? {
                ...current,
                new_in_plex: next.includes('new_in_plex'),
                coming_soon: next.includes('coming_soon'),
                resume_prompt: next.includes('resume'),
                bedtime: { ...current.bedtime, enabled: next.includes('bedtime') },
                guest_hide_personal: next.includes('guest'),
                notes: next.includes('notes'),
                sounds: next.includes('sounds'),
              } : current))}
            />
            {cfg.bedtime?.enabled && (
              <>
                <div className="hda-fields hda-fields--pair">
                  <Field label="Wind down from">
                    <Input type="time" value={cfg.bedtime.after ?? ''} onChange={(event) => setIn('bedtime', 'after', event.target.value)} />
                  </Field>
                  <Field label="until">
                    <Input type="time" value={cfg.bedtime.until || '06:00'} onChange={(event) => setIn('bedtime', 'until', event.target.value)} />
                  </Field>
                </div>
                <Check label="Warmer color too, like a lamp" checked={cfg.bedtime.warm !== false} onChange={(event) => setIn('bedtime', 'warm', event.target.checked)} />
              </>
            )}
          </Section>

          <Section title="Install and manage" hint="Discovery is read-only and saves a backup of the TV's current settings first; rollback restores exactly that backup.">
            <Field label="TV address" hint="Only needed before the TV's first check-in; empty uses the last one it reported.">
              <Input mono value={ip} placeholder="from the TV's last check-in" onChange={(event) => setIp(event.target.value)} />
            </Field>
            <div className="hda-row">
              <Button size="sm" disabled={adbBusy} onClick={() => adb('discover', 'discover')}>1. Discover + back up</Button>
              <Button size="sm" disabled={adbBusy} onClick={() => adb('deploy', 'deploy')}>2. Install / update</Button>
              <Button size="sm" disabled={adbBusy} onClick={() => adb('open', 'open')}>Open Homeframe</Button>
              <Button
                size="sm"
                disabled={adbBusy}
                onClick={async () => {
                  if (await confirmDialog({
                    title: "Make Homeframe this TV's home screen?",
                    body: 'Method A; the Google home stays installed.',
                    action: 'Make default',
                    tone: 'default',
                  })) adb('make-default', 'make-default');
                }}
              >
                3. Make default
              </Button>
              <Button
                size="sm"
                variant="danger"
                disabled={adbBusy}
                onClick={async () => {
                  if (await confirmDialog({
                    title: 'Restore the Google home screen and screensaver on this TV?',
                    action: 'Restore Google home',
                  })) adb('rollback', 'rollback');
                }}
              >
                Restore Google home
              </Button>
            </div>
            <p className="hda-dim hda-small">
              After a factory reset: turn on network debugging on the TV, then one click puts Homeframe back exactly as it
              was (its settings live here on the server).
            </p>
            <div><Button size="sm" disabled={adbBusy} onClick={restore}>Set this TV up again</Button></div>
            {adbOut && <pre className="m-0 max-h-65 overflow-auto rounded-(--radius-chip) border border-rule bg-paper-3 p-xs font-mono text-xs/[1.45] break-words whitespace-pre-wrap" data-testid="adb-output">{adbOut}</pre>}
          </Section>
        </div>
      </div>
    </div>
  );
}
