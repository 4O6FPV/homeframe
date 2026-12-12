/**
 * Panels — the screens themselves, and what is running on them (FR-SEC-2, FR-P-6).
 *
 * This is the screen somebody opens when a wall is showing the wrong thing, so
 * the glass leads: each row is the panel, its verdict and the sentence under it,
 * then the rungs that verdict rests on — agent and browser as separate stamps,
 * the DevTools port, the power probe, the paint probe, the resting face — in
 * the backend's own vocabulary. The numbers line up in columns so a row of them
 * scans down; the actions sit at the right and open their forms inline under the
 * row, so the thing being edited stays in view.
 *
 * A panel token is shown exactly once: displayed with its kiosk URL at the
 * moment of creation and never again; rotating issues a new one and invalidates
 * the old; revoking leaves the panel without one until somebody rotates. The
 * screen policy editor beside each panel is the agent's contract — when the
 * glass sleeps, when it wakes, how it rests.
 */

import { useCallback, useEffect, useState } from 'react';

import { api } from '../api';
import type { PanelInfo, DashboardSummary, RoomInfo } from '../api';
import { roomLabel, tvHub, type TvInfo } from '../tvhub';
import { Button, Check, EmptyState, Field, Input, Segmented, Status, Table, RowForm, FIELD_FLOW } from './ui/ad';
import { ACTIONS, NAME_CELL, STATUS_CELL, STATUS_SENTENCE } from './screenCells';
import { Section } from './Shell';
import { EntityListPicker, EntityPicker } from './EntityPicker';
import { ScreenStatusCell } from './ScreenStatus';
import { KIND_WORDS, screenOf, useHouseStatus, useRefreshHouseStatus } from '../lib/houseStatus';
import { t } from '../../src/core/i18n.js';
import { rowHints } from '../lib/screenHealth';
import { useAction } from './action';
import { useUnsaved } from '../hooks/useUnsavedGuard';
import { ScreensaverPicker } from './Screensavers';
import { TvRow } from './Tvs';
import { TokenReveal, type Issued } from './TokenReveal';
import { isolate } from '../../src/core/format.js';
import { kioskKindLine } from '../lib/kiosk';
import { isRestTablet } from './screen/AdoptedExtras';
import { OK_TO_WAKE_DEFAULTS, OkToWakeFields, okToWakeNeedsStart } from './screen/OkToWakeFields';

// --- panels ----------------------------------------------------------------

/** What the resting screen wears. Dark by default — a resting screen is a screen at rest. */
const IDLE_APPEARANCES: { value: 'dark' | 'auto' | 'light'; label: string }[] = [
  { value: 'dark', label: 'Always dark' },
  { value: 'auto', label: 'Follow the theme' },
  { value: 'light', label: 'Always light' },
];

/** A comma-separated list of state values. */
const asList = (value: string): string[] =>
  value.split(',').map((part) => part.trim()).filter(Boolean);

/** A typed brightness as a whole percent from 1 to 100; `fallback` for an empty field. */
const percent = (typed: string, fallback: number): number =>
  Math.min(100, Math.max(1, Math.round(Number(typed) || fallback)));

const NIGHT_MODES: { value: string; label: string }[] = [
  { value: 'off', label: 'Screen off' },
  { value: 'night', label: 'Night screen' },
  { value: 'dim', label: 'Dimmed' },
  { value: 'black', label: 'Dark screen' },
];

/**
 * A field's label over a control that is not one input — a segmented group.
 *
 * `Field` wraps in a `<label>`, and a label around three buttons makes its text
 * a click on the first of them. This is the same grid and label without the
 * association; the group carries its own `aria-label`.
 */
function Labelled({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="hda-field">
      <span className="hda-field__label">{label}</span>
      {children}
    </div>
  );
}

/**
 * The screen policy, editable where the panel is (#123).
 *
 * Everything here was settable over PATCH since the model existed and
 * readable nowhere — changing a timeout meant editing a JSON record by hand.
 * The agent syncs on its heartbeat, so a change takes effect within a minute
 * with no restart; the copy says so rather than leaving the operator to
 * wonder why nothing moved for thirty seconds.
 */
export function ScreenPolicyEditor({
  panel,
  onClose,
  onSaved,
}: {
  panel: PanelInfo;
  onClose: () => void;
  onSaved: () => void;
}) {
  // When it rests and what it shows are its screensaver's (Screensavers); the
  // rest of the policy (night, wake) is the panel's own.
  const [screensaver, setScreensaver] = useState(panel.screensaver_id || 'default');
  const [draft, setDraft] = useState(() => ({
    idle_appearance: panel.screen?.idle_appearance ?? 'dark',
    night_start: panel.screen?.night_start ?? '',
    night_end: panel.screen?.night_end ?? '',
    night_mode: panel.screen?.night_mode ?? 'off',
    night_brightness: panel.screen?.night_brightness ?? 12,
    night_idle_seconds: panel.screen?.night_idle_seconds ?? 60,
    // Settable over PATCH since the model existed, reachable from nowhere:
    // the kitchen's presence wake was configured by editing a JSON record.
    wake_on: panel.screen?.wake_on ?? [],
    wake_on_during_night: panel.screen?.wake_on_during_night ?? false,
    stay_awake_while_present: panel.screen?.stay_awake_while_present ?? false,
    wake_for_weather: panel.screen?.wake_for_weather ?? false,
    wake_for_weather_at_night: panel.screen?.wake_for_weather_at_night ?? false,
    night_follows: panel.screen?.night_follows ?? '',
    night_states: (panel.screen?.night_states ?? ['asleep']).join(', '),
    wake_states: (panel.screen?.wake_states ?? ['awake']).join(', '),
    wake_hold_minutes: panel.screen?.wake_hold_minutes ?? 5,
    brightness_follows: panel.screen?.brightness_follows ?? '',
    brightness_min: panel.screen?.brightness_min ?? 10,
    brightness_max: panel.screen?.brightness_max ?? 100,
    // The ok-to-wake clock (#136): off until somebody turns it on.
    ok_to_wake: { ...OK_TO_WAKE_DEFAULTS, ...(panel.screen?.ok_to_wake ?? {}) },
  }));
  const { status, run } = useAction();
  const set = (patch: Partial<typeof draft>) => setDraft((d) => ({ ...d, ...patch }));
  // Changed and not saved yet: leaving asks (hooks/useUnsavedGuard.ts).
  const [initial, setInitial] = useState(draft);
  const [initialSaver, setInitialSaver] = useState(screensaver);
  useUnsaved(JSON.stringify(draft) !== JSON.stringify(initial) || screensaver !== initialSaver, `${isolate(panel.name)}'s night settings`);
  const saving = status?.tone === 'busy';

  // Both-or-neither is the model's rule: half a night window is said under
  // the field and holds the save, rather than being dropped while the
  // message says the wall was updated.
  const halfNight = Boolean(draft.night_start) !== Boolean(draft.night_end);
  const hasNight = Boolean(draft.night_start && draft.night_end);
  // The ok-to-wake clock needs a start, said under its field; the save waits.
  const clockNeedsStart = okToWakeNeedsStart(draft.ok_to_wake, hasNight);
  const save = () =>
    run('Saving…', async () => {
      const start = draft.night_start || null;
      const end = draft.night_end || null;
      await api.updatePanel(panel.id, {
        screensaver_id: screensaver,
        screen: {
          ...(panel.screen ?? {}),
          ...draft,
          night_start: start && end ? start : null,
          night_end: start && end ? end : null,
          night_follows: draft.night_follows.trim() || null,
          night_states: asList(draft.night_states),
          wake_states: asList(draft.wake_states),
          brightness_follows: draft.brightness_follows.trim() || null,
          brightness_min: Math.min(draft.brightness_min, draft.brightness_max),
          brightness_max: Math.max(draft.brightness_min, draft.brightness_max),
        } as PanelInfo['screen'],
      }, panel.revision);
      setInitial(draft);
      setInitialSaver(screensaver);
      onSaved();
      return `${isolate(panel.name)} updated. The screen picks it up within a minute, with no restart.`;
    });

  return (
    <RowForm
      title="Night and resting"
      hint="When the glass rests, what it wears while it does, and what it does at night."
      data-testid="screen-policy-editor"
    >

      <div className={FIELD_FLOW}>
        <ScreensaverPicker value={screensaver} onChange={setScreensaver} />
        {/* Dark by default and by direct instruction — a resting screen is a
            screen at rest, and a bright rectangle on a wall is not rest.
            "Follow the theme" is the artifact's per-theme behavior, kept as
            the opt-in. */}
        <Labelled label="Resting palette">
          <Segmented
            label="Resting palette"
            value={draft.idle_appearance}
            options={IDLE_APPEARANCES}
            onChange={(value) => set({ idle_appearance: value })}
          />
        </Labelled>
      </div>

      <div className={FIELD_FLOW}>
        <div className="hda-fields hda-fields--pair flex-[0_1_20rem]">
          <Field label="Night from">
            <Input type="time" value={draft.night_start} onChange={(e) => set({ night_start: e.target.value })} />
          </Field>
          <Field label="until" error={halfNight ? 'Give both times, or neither.' : undefined}>
            <Input type="time" value={draft.night_end} onChange={(e) => set({ night_end: e.target.value })} />
          </Field>
        </div>
        <Labelled label="At night">
          <Segmented
            label="At night"
            value={draft.night_mode}
            options={NIGHT_MODES}
            onChange={(value) => set({ night_mode: value })}
          />
        </Labelled>
        <Field
          label="Night follows"
          hint="Goes dark when this says the house is asleep, whatever the clock says, and wakes early when somebody gets up. Otherwise the window above decides."
          as="div"
        >
          <EntityPicker
            label="Sleep signal"
            domains={['input_select', 'sensor', 'binary_sensor', 'input_boolean']}
            value={draft.night_follows || null}
            onChange={(id) => set({ night_follows: id ?? '' })}
          />
        </Field>
        {draft.night_follows.trim() && (
          <Field label="Night states" hint="Comma-separated, e.g. asleep — or drowsy, asleep for a bedroom.">
            <Input
              type="text"
              mono
              value={draft.night_states}
              onChange={(e) => set({ night_states: e.target.value })}
            />
          </Field>
        )}
        {draft.night_follows.trim() && (
          <Field label="Up states" hint="Set after the night window opened, these mean somebody got up and end the night early. Anything else keeps the window.">
            <Input
              type="text"
              mono
              value={draft.wake_states}
              onChange={(e) => set({ wake_states: e.target.value })}
            />
          </Field>
        )}
        {draft.night_follows.trim() && (
          <Field
            label={t('admin.screen.policy.wakeHold.label')}
            hint={t('admin.screen.policy.wakeHold.hint')}
          >
            <Input
              type="number"
              min={0}
              max={120}
              value={draft.wake_hold_minutes}
              onChange={(e) => set({ wake_hold_minutes: Math.min(120, Math.max(0, Math.round(Number(e.target.value) || 0))) })}
            />
          </Field>
        )}
        {draft.night_mode === 'dim' && (
          <Field
            label="Night brightness %"
            hint={isRestTablet(panel) ? t('admin.kiosk.rest.brightness.hint') : undefined}
          >
            <Input
              type="number"
              min={1}
              max={100}
              value={draft.night_brightness}
              onChange={(e) => set({ night_brightness: Number(e.target.value) || 12 })}
            />
          </Field>
        )}
      </div>

      <div className={FIELD_FLOW}>
        <Field
          label="Wake when someone is here"
          hint="Wakes the screen when one of these sees somebody. An mmWave sensor sees someone walk in before they reach the screen."
          as="div"
        >
          <EntityListPicker
            label="Presence or motion sensors"
            domains={['binary_sensor']}
            value={draft.wake_on}
            onChange={(ids) => set({ wake_on: ids })}
          />
        </Field>
        <Field label="Presence at night" as="div">
          <Check
            label="Wakes it at night too"
            checked={draft.wake_on_during_night}
            onChange={(e) => set({ wake_on_during_night: e.target.checked })}
          />
        </Field>
        <Field
          label="While someone is there"
          as="div"
          hint="Holds the board up while any wake sensor reads on. A sensor stuck on pins the screen at full brightness."
        >
          <Check
            label="Stay awake while present"
            checked={draft.stay_awake_while_present}
            onChange={(e) => set({ stay_awake_while_present: e.target.checked })}
          />
        </Field>
        <Field
          label={t('admin.screen.policy.wakeWeather.label')}
          hint={t('admin.screen.policy.wakeWeather.hint')}
          as="div"
        >
          <Check
            label={t('admin.screen.policy.wakeWeather.on')}
            checked={draft.wake_for_weather}
            onChange={(e) => set({ wake_for_weather: e.target.checked })}
          />
          {draft.wake_for_weather ? (
            <Check
              label={t('admin.screen.policy.wakeWeather.night')}
              checked={draft.wake_for_weather_at_night}
              onChange={(e) => set({ wake_for_weather_at_night: e.target.checked })}
            />
          ) : null}
        </Field>
      </div>

      <OkToWakeFields
        value={draft.ok_to_wake}
        onChange={(next) => set({ ok_to_wake: next })}
        hasNight={hasNight}
        nightBrightness={draft.night_brightness}
      />

      {/* Only a screen an agent drives (a Pi, the tablet app) takes a level. */}
      {(panel.kind ?? 'agent') === 'agent' && (
        <div className={FIELD_FLOW}>
          <Field
            label={t('admin.screen.policy.brightnessFollows.label')}
            hint={t('admin.screen.policy.brightnessFollows.hint')}
            as="div"
          >
            <EntityPicker
              label={t('admin.screen.policy.brightnessFollows.picker')}
              domains={['sensor', 'number', 'input_number', 'light']}
              value={draft.brightness_follows || null}
              onChange={(id) => set({ brightness_follows: id ?? '' })}
            />
          </Field>
          {draft.brightness_follows.trim() && (
            <div className="hda-fields hda-fields--pair flex-[0_1_20rem]">
              <Field label={t('admin.screen.policy.brightnessFollows.min')}>
                <Input
                  type="number"
                  min={1}
                  max={100}
                  value={draft.brightness_min}
                  onChange={(e) => set({ brightness_min: percent(e.target.value, 10) })}
                />
              </Field>
              <Field label={t('admin.screen.policy.brightnessFollows.max')}>
                <Input
                  type="number"
                  min={1}
                  max={100}
                  value={draft.brightness_max}
                  onChange={(e) => set({ brightness_max: percent(e.target.value, 100) })}
                />
              </Field>
            </div>
          )}
        </div>
      )}

      <div className="hda-row">
        <Button variant="primary" state={saving ? 'loading' : 'idle'} disabled={saving || clockNeedsStart} onClick={save}>
          {saving ? 'Saving…' : 'Save'}
        </Button>
        <Button onClick={onClose}>Cancel</Button>
        <Status status={status} className="hda-grow" />
      </div>
    </RowForm>
  );
}

/** fps and memory: an em dash rather than a zero for a value that has not arrived. */
/** Cells top-aligned (the status cell is tall); names a size up; pickers a usable width — full width in a card. */
const SCREENS_TABLE = '[&_td]:align-top [&_td]:pt-sm [&[data-cards]_td]:pt-0 [&_.hda-select]:min-w-[9.5rem] [&[data-cards]_.hda-select]:w-full [&[data-cards]_.hda-select]:min-w-0';

/** Screen, room, status, shows, screensaver, actions — a drawer under a row spans them all. */
const COLUMNS = 5;

function number(value: number | null | undefined, unit = ''): string {
  return typeof value === 'number' ? `${Math.round(value)}${unit}` : '—';
}

/**
 * Every screen in the house in one list: walls and tablets (panels) and TVs,
 * with the same columns — room, what it is doing, what it shows, its
 * screensaver — and each kind's own actions on its row.
 */
export function ScreenList({ dashboards }: { dashboards: DashboardSummary[] }) {
  const [panels, setPanels] = useState<PanelInfo[] | null>(null);
  const [tvs, setTvs] = useState<TvInfo[]>([]);
  const [rooms, setRooms] = useState<RoomInfo[]>([]);
  const [issued, setIssued] = useState<Issued | null>(null);
  const { status, run } = useAction();

  /** Why the list could not be read, said above it rather than as "Loading…" forever. */
  const [loadError, setLoadError] = useState<string | null>(null);
  const refreshHouse = useRefreshHouseStatus();
  const house = useHouseStatus();
  const refresh = useCallback(async () => {
    refreshHouse();
    const [walls, screens] = await Promise.allSettled([api.listPanels(), tvHub.listTvs()]);
    if (walls.status === 'fulfilled') setPanels(walls.value.panels);
    else setPanels((current) => current ?? []);
    if (screens.status === 'fulfilled') setTvs(screens.value);
    const failed = [walls, screens].find((result) => result.status === 'rejected');
    setLoadError(failed ? `Could not read the screens: ${(failed.reason as Error).message}` : null);
  }, [refreshHouse]);
  useEffect(() => {
    void refresh();
    api.listRooms().then(({ rooms: list }) => setRooms(list)).catch(() => undefined);
    // Walls and TVs both: a wall's "last seen" is measured against now, so a
    // list read once would turn every healthy wall silent within two minutes.
    // Ten seconds is the TVs' own cadence.
    const timer = setInterval(() => void refresh(), 10_000);
    return () => clearInterval(timer);
  }, [refresh]);
  // Small ESP32 touchscreens (#58) keep their own records; the house status has
  // each one's name, room and health, and their page has the rest.
  const touchscreens = (house?.screens ?? []).filter((screen) => screen.source === 'esp');
  const roomName = (id: string | null | undefined) => rooms.find((room) => room.id === id)?.name ?? (id ? roomLabel(id) : '—');
  /** The name of the board this room's screens show, if the room has one. */
  const roomBoardName = (id: string | null | undefined) => {
    const boardId = rooms.find((room) => room.id === id)?.board_id;
    return boardId ? (dashboards.find((board) => board.id === boardId)?.name ?? boardId) : null;
  };

  return (
    <>
      <Section
        id="screens"
        title="All screens"
      >
        {loadError ? <Status status={{ tone: 'error', message: loadError }} /> : null}
        {panels === null ? (
          <p className="hda-empty">Loading screens…</p>
        ) : panels.length === 0 && tvs.length === 0 && touchscreens.length === 0 ? (
          <EmptyState
            title="No screens yet"
            action={<a className="hda-btn hda-btn--primary" href="#/screens/add">Add a screen</a>}
          >
            Any tablet, TV, phone or spare monitor can be one.
          </EmptyState>
        ) : (
          <Table className={SCREENS_TABLE}>
            <thead>
              <tr>
                <th scope="col">Screen</th>
                <th scope="col">Room</th>
                <th scope="col">Status</th>
                <th scope="col">Shows</th>
                <th scope="col"><span className="hda-sr-only">Actions</span></th>
              </tr>
            </thead>
            <tbody>
              {panels.map((panel) => {
                const fully = (panel.kind ?? 'agent') === 'fully';
                // The Homeframe tablet app: an agent, but no Pi to SSH into.
                const tablet = panel.platform === 'android' || panel.platform === 'ios';
                const href = `#/screens/panel/${encodeURIComponent(panel.id)}`;
                // A Frame shows its photos, whatever board it once had.
                const shows = panel.frame ? 'Frame' : panel.dashboard_id
                  ? (dashboards.find((board) => board.id === panel.dashboard_id)?.name ?? 'A retired board')
                  : roomBoardName(panel.room_id) ? `${isolate(roomBoardName(panel.room_id))} (the room's)` : 'Nothing yet';
                return (
                  <tr key={panel.id} data-panel={panel.id}>
                    <td className={NAME_CELL}>
                      {/* The name is the way in: every screen has its page (ScreenPage). */}
                      <a className="hda-table__name block text-base" href={href} dir="auto">{panel.name}</a>
                      <span className="hda-table__meta">{fully ? 'Tablet (Fully Kiosk)' : panel.kind === 'kiosk' ? kioskKindLine(panel) : KIND_WORDS[screenOf(house, 'panel', panel.id)?.kind ?? (tablet ? (panel.form === 'phone' ? 'phone' : 'tablet') : 'wall')]}</span>
                      {rowHints(panel).map((hint) => (
                        <span key={hint.text} data-health-hint={hint.tone} className={`hda-table__meta${hint.tone === 'warn' ? ' text-warn' : ''}`}>{hint.text}</span>
                      ))}
                    </td>
                    <td data-label="Room">{panel.room_id ? roomName(panel.room_id) : 'No room'}</td>
                    <td data-label="Status" className={STATUS_CELL}>
                      <ScreenStatusCell source="panel" id={panel.id} sentenceClassName={STATUS_SENTENCE} />
                    </td>
                    <td data-label="Shows">{shows}</td>
                    <td>
                      <div className={ACTIONS}>
                        <a className="hda-btn hda-btn--sm" href={href} aria-label={`Open ${isolate(panel.name)}`}>Open</a>
                      </div>
                    </td>
                  </tr>
                );
              })}
              {touchscreens.map((screen) => (
                <tr key={`esp-${screen.id}`} data-esp={screen.id}>
                  <td className={NAME_CELL}>
                    <a className="hda-table__name block text-base" href={screen.href} dir="auto">{screen.name}</a>
                    <span className="hda-table__meta">{KIND_WORDS[screen.kind]}</span>
                  </td>
                  <td data-label="Room">{screen.room_id ? roomName(screen.room_id) : t('admin.esp.row.noRoom')}</td>
                  <td data-label="Status" className={STATUS_CELL}>
                    <ScreenStatusCell source="esp" id={screen.id} sentenceClassName={STATUS_SENTENCE} />
                  </td>
                  <td data-label="Shows">{t('admin.esp.shows')}</td>
                  <td>
                    <div className={ACTIONS}>
                      <a className="hda-btn hda-btn--sm" href={screen.href} aria-label={t('admin.esp.openNamed', { name: screen.name })}>{t('admin.esp.open')}</a>
                    </div>
                  </td>
                </tr>
              ))}
              {tvs.map((tv) => (
                <TvRow
                  key={`tv-${tv.id}`}
                  tv={tv}
                  rooms={rooms}
                  roomName={roomName}
                  columns={COLUMNS}
                  onChanged={refresh}
                  onIssued={setIssued}
                />
              ))}
            </tbody>
          </Table>
        )}

        {issued && <TokenReveal issued={issued} onDone={() => setIssued(null)} />}
        <Status status={status} />
      </Section>

    </>
  );
}
