/**
 * What the panels are allowed to worry about.
 *
 * The seeded set is right for this house *today*. It will be wrong the moment
 * somebody adds a sensor, which is the whole reason this screen exists — the
 * alternative is a list in the source that only I can change.
 *
 * Three things this screen tries to make obvious, because each is a way to end
 * up with an alert area nobody reads:
 *
 * **The delay is the feature.** "The garage is open" is not news. The field is
 * offered in minutes rather than seconds and sits directly beside the states,
 * because the pair is the rule — a state without a duration is a doorbell.
 *
 * **Matching a kind beats naming entities.** A rule that lists six doors goes
 * stale the day a seventh is installed, silently, because nothing appears on
 * screen to be missing. So the domain and device-class fields come first and
 * the explicit list is the escape hatch underneath.
 *
 * **What it excludes matters as much as what it matches.** This house's door
 * and window sensors are mostly a car. The exclusion field is not an advanced
 * option hidden behind a toggle; it is why the defaults are usable at all.
 *
 * The live section at the top is the honest check on all of it: it is exactly
 * what a wall is showing right now, so a rule that is too noisy is visible
 * here before anybody has to walk past a screen to find out.
 *
 * Two stacked sections (design.md § Long Document): "Live now" as rows, then
 * "Rules" as a table with the editor opening inline beneath the row it edits.
 * The table is the list — no card per rule, no card around the list.
 */

import { useCallback, useEffect, useState, type ReactNode } from 'react';

import { confirmDialog } from './ui/confirm';
import { Button, Check, Chip, Empty, EmptyState, Field, Input, Segmented, Status, Table, type ChipTone } from './ui/ad';
import { Section } from './Shell';
import { EntityName, EntityPicker } from './EntityPicker';
import {
  api,
  ApiError,
  type AlertRule,
  type AlertSeverity,
  type LiveAlert,
} from '../api';
import { freeId, slugify } from '../lib/ids';
import { isolate } from '../../src/core/format.js';

type ScreenStatus = { tone: 'ok' | 'error' | 'busy'; message: string } | null;

const SEVERITIES: { value: AlertSeverity; label: string }[] = [
  { value: 'info', label: 'Info' },
  { value: 'warning', label: 'Warning' },
  { value: 'critical', label: 'Critical' },
];

/** Severity as the wall's chip grammar: a square red dot for the bad state,
 *  warn for what needs somebody soon, dim for what is only worth knowing. */
const SEVERITY_TONE: Record<AlertSeverity, ChipTone> = {
  critical: 'alert',
  warning: 'warn',
  info: 'idle',
};

/** Common shapes, so the usual rule is three taps rather than six fields. */
const PRESETS: { label: string; rule: Partial<AlertRule> }[] = [
  {
    label: 'A lock left unlocked',
    rule: { domain: 'lock', states: ['unlocked'], delay_seconds: 300,
      severity: 'warning', text: '{name} is unlocked' },
  },
  {
    label: 'A door or window left open',
    rule: { domain: 'binary_sensor', device_classes: ['door', 'window'], states: ['on'],
      delay_seconds: 600, severity: 'warning', text: '{name} is open' },
  },
  {
    label: 'A garage left open',
    rule: { domain: 'cover', device_classes: ['garage'], states: ['open', 'opening'],
      delay_seconds: 600, severity: 'warning', text: '{name} has been open a while' },
  },
  {
    label: 'Smoke, gas or water',
    rule: { domain: 'binary_sensor', device_classes: ['smoke', 'gas', 'moisture'],
      states: ['on'], delay_seconds: 0, severity: 'critical', text: '{name}' },
  },
  {
    label: 'A battery running out',
    rule: { domain: 'binary_sensor', device_classes: ['battery'], states: ['on'],
      delay_seconds: 3600, severity: 'info', text: '{name} battery is low' },
  },
];

const EMPTY: Omit<AlertRule, 'id'> = {
  name: '',
  enabled: true,
  severity: 'warning',
  entity_ids: [],
  domain: '',
  device_classes: [],
  exclude: [],
  states: [],
  delay_seconds: 0,
  text: '{name}',
  notify: false,
  notify_service: 'persistent_notification',
};

/** A comma-separated field, forgiving about spaces. */
const asList = (value: string): string[] =>
  value.split(',').map((part) => part.trim()).filter(Boolean);

/** "for 12 min" — how long a live alert has been true, in the units a person
 *  would use. Under a minute is said as such rather than as a count of seconds. */
function forHowLong(seconds: number): string {
  if (seconds < 60) return 'for under a minute';
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `for ${minutes} min`;
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  return rest ? `for ${hours} h ${rest} min` : `for ${hours} h`;
}

/** The delay as the row reads it: "after 5 min" or "at once". */
function afterHowLong(seconds: number): string {
  if (!seconds) return 'at once';
  const minutes = Math.round(seconds / 60);
  return minutes < 60 ? `after ${minutes} min` : `after ${Math.round(minutes / 60)} h`;
}

/**
 * A field whose control is a group of buttons (the severity segments, the
 * entity chips). `Field` wraps its children in a `<label>`, and a label's click
 * lands on its first labelable descendant — which for a button group is the
 * first button, so clicking "Severity" would pick Info. A div, then, with the
 * same classes, and the group labelled through `aria-label` on itself.
 */
function GroupField({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return (
    <div className="hda-field">
      <span className="hda-field__label">{label}</span>
      {children}
      {hint ? <span className="hda-field__hint">{hint}</span> : null}
    </div>
  );
}

/** Minutes, because nobody thinks about a door in seconds. */
function DelayField({
  seconds,
  onChange,
}: {
  seconds: number;
  onChange: (seconds: number) => void;
}) {
  return (
    <Field
      label="Only after"
      hint={
        seconds === 0
          // Right for a smoke alarm and wrong for a door, and the difference is
          // invisible unless it is said.
          ? 'Fires immediately — right for smoke, wrong for a door.'
          : 'How long it has to hold before it is worth saying.'
      }
    >
      {/* Minutes, a number beside its unit; the input four digits wide. */}
      <span className="flex items-center gap-xs">
        <Input
          className="w-26 tabular-nums"
          type="number"
          min={0}
          max={1440}
          value={Math.round(seconds / 60)}
          onChange={(event) => onChange(Math.max(0, Number(event.target.value) || 0) * 60)}
        />
        <span className="text-sm text-ink-2">minutes</span>
      </span>
    </Field>
  );
}

/**
 * The explicit list, as chips with a picker to add to them. The picker is
 * single-valued, so it is used as an "add" control: it never shows a selection,
 * and each pick lands in the list beside it.
 */
function EntityList({
  ids,
  onChange,
}: {
  ids: string[];
  onChange: (ids: string[]) => void;
}) {
  return (
    <div className="grid gap-xs">
      {ids.length ? (
        <div className="hda-chips">
          {ids.map((id) => (
            <button
              key={id}
              type="button"
              className="hda-chip hda-chip--plain hda-chip--mono group"
              aria-label={`Stop watching ${id}`}
              title="Stop watching"
              onClick={() => onChange(ids.filter((other) => other !== id))}
            >
              {id}
              <span aria-hidden="true" className="ml-0.5 text-ink-2 group-hover:text-alert">×</span>
            </button>
          ))}
        </div>
      ) : null}
      <EntityPicker
        label="Add an entity"
        value={null}
        allowClear={false}
        onChange={(id) => {
          if (id && !ids.includes(id)) onChange([...ids, id]);
        }}
      />
    </div>
  );
}

function Editor({
  rule,
  onSave,
  onCancel,
  onDelete,
}: {
  rule: AlertRule;
  /** Resolves when the save has settled, either way; the editor stays open on failure. */
  onSave: (rule: AlertRule) => Promise<boolean>;
  onCancel: () => void;
  onDelete?: () => void;
}) {
  const [draft, setDraft] = useState<AlertRule>(rule);
  const [saving, setSaving] = useState(false);
  // Error text is for a field somebody has emptied, not for a blank form they
  // have not reached yet — so "no states" is a hint until the field is touched.
  const [statesTouched, setStatesTouched] = useState(rule.states.length > 0);
  const patch = (fields: Partial<AlertRule>) => setDraft((current) => ({ ...current, ...fields }));

  const noStates = draft.states.length === 0;
  const canSave = Boolean(draft.name.trim()) && !noStates && !saving;

  const save = async () => {
    setSaving(true);
    try {
      await onSave(draft);
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="hda-surface hda-surface--inset grid gap-lg">
      <div className="hda-fields">
        <div className="hda-fields hda-fields--pair">
          <Field label="Name">
            <Input
              type="text"
              value={draft.name}
              maxLength={64}
              placeholder="Garage left open"
              onChange={(event) => patch({ name: event.target.value })}
            />
          </Field>
          <GroupField label="Severity" hint="Worst first on the wall — critical outranks warning outranks info.">
            <Segmented
              label="Severity"
              value={draft.severity}
              options={SEVERITIES}
              onChange={(severity) => patch({ severity })}
            />
          </GroupField>
        </div>

        <div className="hda-fields hda-fields--pair">
          <Field label="Watch this kind" hint="A domain — lock, cover, binary_sensor.">
            <Input
              type="text"
              mono
              value={draft.domain}
              placeholder="lock"
              onChange={(event) => patch({ domain: event.target.value.trim() })}
            />
          </Field>
          <Field label="Of these classes" hint="Blank for all of that kind.">
            <Input
              type="text"
              mono
              value={draft.device_classes.join(', ')}
              placeholder="garage, door, window"
              onChange={(event) => patch({ device_classes: asList(event.target.value) })}
            />
          </Field>
        </div>

        <div className="hda-fields hda-fields--pair">
          <Field
            label="Alert when the state is"
            hint={noStates && !statesTouched ? 'At least one state, comma-separated.' : undefined}
            // The one rule the server refuses. Saying so here beats a 422.
            error={noStates && statesTouched ? 'Needs at least one state to watch for' : undefined}
          >
            <Input
              type="text"
              mono
              value={draft.states.join(', ')}
              placeholder="unlocked, open"
              aria-invalid={noStates && statesTouched ? true : undefined}
              onChange={(event) => {
                setStatesTouched(true);
                patch({ states: asList(event.target.value) });
              }}
            />
          </Field>
          <DelayField seconds={draft.delay_seconds} onChange={(s) => patch({ delay_seconds: s })} />
        </div>

        {/* Two panels sat dark for a week with the chip on every wall and
            nobody acting on it. The same rule — same delay, same enable —
            can also reach a phone. */}
        <div className="hda-fields hda-fields--pair">
          <Field label="Beyond the wall" as="div">
            <Check
              label="Also notify in Home Assistant"
              checked={draft.notify ?? false}
              onChange={(event) => patch({ notify: event.target.checked })}
            />
          </Field>
          {draft.notify && (
            <Field
              label="Notify through"
              hint="persistent_notification is the tray card, raised while the alert is live and dismissed when it clears. A notify.<target> service gets one message when it goes live."
            >
              <Input
                type="text"
                mono
                value={draft.notify_service ?? 'persistent_notification'}
                placeholder="persistent_notification"
                onChange={(event) => patch({ notify_service: event.target.value.trim() })}
              />
            </Field>
          )}
        </div>

        <Field
          label="Ignore anything matching"
          hint="Parts of an entity id to leave out — this house’s door sensors are mostly the car."
        >
          <Input
            type="text"
            mono
            value={draft.exclude.join(', ')}
            placeholder="car"
            onChange={(event) => patch({ exclude: asList(event.target.value) })}
          />
        </Field>

        <GroupField label="Also watch these exactly" hint="Optional — added to whatever the kind-match finds.">
          <EntityList ids={draft.entity_ids} onChange={(entity_ids) => patch({ entity_ids })} />
        </GroupField>

        <Field label="What the screen says" hint="{name} becomes the name of what changed.">
          <Input
            type="text"
            value={draft.text}
            maxLength={120}
            onChange={(event) => patch({ text: event.target.value })}
          />
        </Field>
      </div>

      <div className="hda-row gap-xs">
        <Button
          variant="primary"
          disabled={!canSave}
          state={saving ? 'loading' : 'idle'}
          onClick={save}
        >
          {saving ? 'Saving…' : 'Save'}
        </Button>
        <Button onClick={onCancel} disabled={saving}>Cancel</Button>
        {onDelete ? (
          <Button variant="danger" onClick={onDelete} disabled={saving} className="ml-auto">
            Delete
          </Button>
        ) : null}
      </div>
    </div>
  );
}

/** The kind-match and the explicit list, as one short phrase for the row. */
/** What a rule watches, in the household's words: the domain is the code's. */
const DOMAIN_WORDS: Record<string, string> = {
  binary_sensor: 'Sensors', sensor: 'Sensors', cover: 'Doors and blinds', lock: 'Locks', light: 'Lights',
  switch: 'Switches', climate: 'Heating', alarm_control_panel: 'Alarm', media_player: 'Speakers and TVs',
  camera: 'Cameras', person: 'People', vacuum: 'Vacuum', water_heater: 'Water heater',
  panel: 'Screens', panel_battery: 'Tablet batteries',
};
export function domainWords(domain: string): string {
  return DOMAIN_WORDS[domain] ?? domain.charAt(0).toUpperCase() + domain.slice(1).replace(/_/g, ' ');
}

function watches(rule: AlertRule) {
  const parts: ReactNode[] = [];
  if (rule.domain) parts.push(<span key="domain">{domainWords(rule.domain)}</span>);
  if (rule.device_classes.length) {
    parts.push(<span key="classes" className="hda-dim">{rule.device_classes.join(', ')}</span>);
  }
  if (rule.entity_ids.length) {
    parts.push(
      <span key="ids" className="hda-dim">
        {rule.entity_ids.length === 1 ? '1 entity' : `${rule.entity_ids.length} entities`}
      </span>,
    );
  }
  if (!parts.length) return <span className="hda-dim">—</span>;
  return parts.flatMap((part, index) => (index ? [<span key={`sep${index}`} className="hda-dim"> · </span>, part] : [part]));
}

export function Alerts() {
  const [rules, setRules] = useState<AlertRule[]>([]);
  const [live, setLive] = useState<LiveAlert[]>([]);
  const [liveError, setLiveError] = useState<string | null>(null);
  const [editing, setEditing] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [status, setStatus] = useState<ScreenStatus>(null);

  const load = useCallback(async () => {
    // Fetched independently on purpose. `Promise.all` would take the rules
    // list down whenever the live list failed — and the live list is the one
    // that depends on Home Assistant being reachable. Losing the ability to
    // *edit* alerts because the house is briefly unreachable is exactly
    // backwards.
    try {
      setRules((await api.listAlerts()).alerts);
    } catch (error) {
      setStatus({ tone: 'error', message: error instanceof ApiError ? error.message : 'Failed' });
    }
    try {
      setLive((await api.liveAlerts()).alerts);
      setLiveError(null);
    } catch (error) {
      // Not "nothing is wrong": that is a claim, and it could not be checked.
      setLiveError(error instanceof ApiError ? error.message : 'No answer');
    }
  }, []);

  useEffect(() => {
    load();
    // The live list is the honest check on the rules, so it has to keep up
    // with the house rather than with the page load.
    const timer = setInterval(load, 15_000);
    return () => clearInterval(timer);
  }, [load]);

  // Silent success: "Saved" settles and clears; an error stays until the next
  // attempt, because it is the one thing the author has to act on.
  useEffect(() => {
    if (status?.tone !== 'ok') return undefined;
    const timer = setTimeout(() => setStatus(null), 4000);
    return () => clearTimeout(timer);
  }, [status]);

  const save = async (rule: AlertRule): Promise<boolean> => {
    const { id, ...body } = rule;
    const before = rules;
    // Applied first, then persisted. A checkbox that only moves once the
    // server has answered is a checkbox that feels broken on any latency —
    // and the toggle here is the control people will use most.
    setRules((current) =>
      current.some((existing) => existing.id === id)
        ? current.map((existing) => (existing.id === id ? rule : existing))
        : [...current, rule].sort((a, b) => a.name.localeCompare(b.name)),
    );
    try {
      await api.saveAlert(id, body);
      setEditing(null);
      setAdding(false);
      setStatus({ tone: 'ok', message: 'Saved' });
      load();
      return true;
    } catch (error) {
      // Put it back. A toggle that stayed flipped after a failed save is a
      // lie about what the panels are doing.
      setRules(before);
      setStatus({ tone: 'error', message: error instanceof ApiError ? error.message : 'Failed' });
      return false;
    }
  };

  const remove = async (rule: AlertRule) => {
    if (!(await confirmDialog({
      title: `Delete “${isolate(rule.name)}”?`,
      body: 'Screens stop showing it at once.',
    }))) return;
    try {
      await api.deleteAlert(rule.id);
      setEditing(null);
      setStatus({ tone: 'ok', message: 'Deleted' });
      load();
    } catch (error) {
      setStatus({ tone: 'error', message: error instanceof ApiError ? error.message : 'Failed' });
    }
  };

  return (
    <>
      <Section
        id="alerts-live"
        title="Live now"
        hint="Exactly what the walls are showing at this moment — the honest check on the rules below."
      >
        {liveError ? (
          <Status status={{ tone: 'error', message: `Could not read what the walls show right now: ${liveError}` }} />
        ) : live.length === 0 ? (
          <Empty nothingToDo>Nothing is wrong.</Empty>
        ) : (
          <div className="hda-rows" data-testid="live-alerts">
            {live.map((alert) => (
              <div key={`${alert.rule_id}:${alert.entity_id}`} className="hda-rowitem">
                <div className="hda-rowitem__lead">
                  <Chip tone={SEVERITY_TONE[alert.severity]}>{alert.severity}</Chip>
                  <div className="hda-grow">
                    <div className="hda-rowitem__title">{alert.text}</div>
                    <div className="hda-rowitem__meta"><EntityName id={alert.entity_id} /></div>
                  </div>
                </div>
                {/* How long it has held — a number that lines up down the column. */}
                <span className="text-sm whitespace-nowrap text-ink-2 tabular-nums">{forHowLong(alert.seconds)}</span>
              </div>
            ))}
          </div>
        )}
      </Section>

      <Section
        id="alerts-rules"
        title="Rules"
        hint="Every one is a state and a duration — “unlocked” is somebody coming in, “unlocked for ten minutes” is a door that was left."
        actions={
          adding ? null : (
            <Button variant="primary" onClick={() => { setEditing(null); setAdding(true); }}>
              Add an alert
            </Button>
          )
        }
      >
        {rules.length === 0 && !adding ? (
          <EmptyState
            title="No alert rules yet"
            action={<Button variant="primary" onClick={() => { setEditing(null); setAdding(true); }}>Add an alert</Button>}
          >
            An alert interrupts the screens when a door is left unlocked or something stays in a state too long.
          </EmptyState>
        ) : (
          <Table>
            <thead>
              <tr>
                <th scope="col"><span className="hda-sr-only">On</span></th>
                <th scope="col">Name</th>
                <th scope="col">Watches</th>
                <th scope="col">Severity</th>
                <th scope="col" className="min-[641px]:max-[1100px]:hidden">Says</th>
                <th scope="col" className="hda-num">After</th>
                <th scope="col"><span className="hda-sr-only">Actions</span></th>
              </tr>
            </thead>
            <tbody>
              {rules.map((rule) => {
                const open = editing === rule.id;
                return [
                  <tr
                    key={rule.id}
                    className={[rule.enabled ? '' : 'is-off', open ? 'is-open' : ''].filter(Boolean).join(' ') || undefined}
                    data-alert-id={rule.id}
                  >
                    <td className="hda-table__toggle">
                      <Check
                        checked={rule.enabled}
                        aria-label={`${isolate(rule.name)} enabled`}
                        label={<span className="hda-sr-only">On</span>}
                        onChange={(event) => save({ ...rule, enabled: event.target.checked })}
                      />
                    </td>
                    <td><span className="hda-table__name" dir="auto">{rule.name}</span></td>
                    {/* One line each while there is room: wrapped, a list of rules turns ragged
                        and the action buttons stop lining up. The message goes first when narrow. */}
                    <td className="min-[1101px]:whitespace-nowrap [&_.hda-id]:text-ink">{watches(rule)}</td>
                    <td><Chip tone={SEVERITY_TONE[rule.severity]} className="capitalize">{rule.severity}</Chip></td>
                    <td className="hda-dim min-[641px]:max-w-72 min-[641px]:truncate min-[641px]:max-[1100px]:hidden">{rule.text}</td>
                    <td className="hda-num">{afterHowLong(rule.delay_seconds)}</td>
                    <td>
                      <div className="hda-table__actions">
                        <Button
                          size="tiny"
                          variant={open ? 'default' : 'quiet'}
                          aria-expanded={open}
                          onClick={() => { setAdding(false); setEditing(open ? null : rule.id); }}
                        >
                          {open ? 'Close' : 'Edit'}
                        </Button>
                        <Button size="tiny" variant="quiet" onClick={() => remove(rule)}>Delete</Button>
                      </div>
                    </td>
                  </tr>,
                  open ? (
                    <tr key={`${rule.id}-editor`} className="hda-table__drawer">
                      <td colSpan={7}>
                        <Editor
                          rule={rule}
                          onSave={save}
                          onCancel={() => setEditing(null)}
                          onDelete={() => remove(rule)}
                        />
                      </td>
                    </tr>
                  ) : null,
                ];
              })}
            </tbody>
          </Table>
        )}

        {adding ? (
          <Editor
            rule={{ id: '', ...EMPTY }}
            onSave={(rule) => save({ ...rule, id: rule.id || freeId(rule.name, rules.map((r) => r.id), 'alert') })}
            onCancel={() => setAdding(false)}
          />
        ) : (
          <div className="grid gap-xs">
            <span className="hda-field__label">Start from a shape</span>
            {/* Presets rather than a blank form: the usual rule is one of five
                shapes, and starting from one turns six fields into a name. */}
            <div className="hda-row">
              {PRESETS.map((preset) => (
                <Button
                  key={preset.label}
                  size="sm"
                  onClick={() => {
                    // A shape already in the list opens that rule; saving it
                    // again would reset whatever was changed in it since.
                    const id = slugify(preset.label, 'alert');
                    if (rules.some((rule) => rule.id === id)) {
                      setEditing(id);
                      return;
                    }
                    void save({ ...EMPTY, ...preset.rule, name: preset.label, id } as AlertRule);
                  }}
                >
                  {preset.label}
                </Button>
              ))}
            </div>
          </div>
        )}

        <Status status={status} />
      </Section>
    </>
  );
}
