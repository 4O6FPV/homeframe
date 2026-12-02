/**
 * Rules — the reactive on/off layer, FR-R-7.
 *
 * The engine has always been able to run these (`rules/engine.py`), but nobody
 * could write one: the store shipped empty because the only authoring path was
 * a JSON file edited by hand. This screen is that path. A rule saved here
 * reloads into the running engine at once — the PUT is async on the server for
 * exactly that reason — so a reaction you just wrote works now, not next boot.
 *
 * The whole screen is bent toward one person writing "doorbell → show the
 * camera" without ever meeting the words `binary_sensor`, `popup_widget` or
 * `scope`:
 *
 * **Presets are the front door.** A row of one-click shapes covers the
 * reactions a house actually wants, each landing straight in the editor with
 * the mechanism already built and only the trigger left to point at something.
 * A blank rule is behind them, for the day none of them is the answer. One of
 * them is a rule of its own kind: "someone at a camera, shown where people
 * are" (rules/camera.py), whose editor asks a camera's questions instead of
 * an entity's.
 *
 * **The vocabulary is the house's, not Home Assistant's.** "When the doorbell
 * turns on, show a camera on every screen" — the action is a plain verb, the
 * target is "every screen" or "the room in use", and the words `entity`,
 * `directive` and `dashboard_id` stay out of sight. The editor is four groups
 * in the order a person thinks them — Trigger · Action · Scope · Schedule —
 * and the raw knobs (cooldown, hold-for, priority, quiet hours, extra gates)
 * sit in the last one, because a motion sensor that chatters and a doorbell
 * that must wake you at 3am are real needs, but they are not the first
 * question.
 *
 * **The engine line is the honest check.** It says what the engine is actually
 * watching and how often it has fired, and its latest decisions with their
 * reasons — so a rule you enabled that the engine is not loaded on, a Test
 * that reaches no panels, or a camera popup held back by a recognized face is
 * visible here rather than discovered by walking to a wall. `Test` fires a rule by hand through the
 * real gates and reports the panels it reached.
 *
 * Two stacked sections (design.md § Long Document): "Engine" as a sentence and
 * chips, "Rules" as a table whose editor opens inline beneath the row it edits.
 */

import { RESTORED_EVENT, showUndo } from './ui/UndoToast';
import { useCallback, useEffect, useState } from 'react';

import { confirmDialog } from './ui/confirm';
import { Button, Check, Chip, Empty, EmptyState, Note, Status, Table } from './ui/ad';
import { Section } from './Shell';
import {
  api,
  ApiError,
  type ContextRule,
  type DashboardSummary,
  type PanelInfo,
  type RoomInfo,
  type RuleEngineStatus,
  type RuleTestResult,
} from '../api';
import { freeId, slugify } from '../lib/ids';
import type { FrigateCamera } from '../types';
import { isWindowBoard } from '../lib/boards';
import { EngineLine } from './rules/EngineLine';
import { Editor } from './rules/Editor';
import { emptyRule, type ScreenStatus } from './rules/model';
import { PHRASE, actionPhrase, scopePhrase, triggerPhrase } from './rules/phrases';
import { presets } from './rules/presets';
import { isolate } from '../../src/core/format.js';

// --- the screen --------------------------------------------------------------

export function Rules({ dashboards }: { dashboards: DashboardSummary[] }) {
  const [rules, setRules] = useState<ContextRule[]>([]);
  const [engine, setEngine] = useState<RuleEngineStatus | null>(null);
  const [rooms, setRooms] = useState<RoomInfo[]>([]);
  const [panels, setPanels] = useState<PanelInfo[]>([]);
  const [cameras, setCameras] = useState<FrigateCamera[]>([]);
  const [editing, setEditing] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [status, setStatus] = useState<ScreenStatus>(null);
  /** rule id → the last Test's result, so the row can say where it landed. */
  const [tested, setTested] = useState<Record<string, RuleTestResult>>({});
  /** The rule whose Test is running, and the one whose result is the note. */
  const [testing, setTesting] = useState<string | null>(null);
  const [lastTested, setLastTested] = useState<string | null>(null);

  const load = useCallback(async () => {
    // Fetched independently, like Alerts: the rules list is editable even when
    // the engine status (which needs the panels bus) or the camera list (which
    // needs Frigate) cannot be read.
    try {
      setRules((await api.listRules()).rules);
    } catch (error) {
      setStatus({ tone: 'error', message: error instanceof ApiError ? error.message : 'Failed' });
    }
    try {
      setEngine(await api.ruleEngineStatus());
    } catch {
      setEngine(null);
    }
  }, []);

  useEffect(() => {
    load();
    // The targets a rule can name, loaded once and quietly: a failure leaves the
    // editor with fewer options, never with an error over a working list.
    api.listRooms().then((body) => setRooms(body.rooms)).catch(() => {});
    api.listPanels().then((body) => setPanels(body.panels)).catch(() => {});
    api.listCameras().then((body) => setCameras(body.cameras)).catch(() => {});
    // The engine line is the honest check on the rules, so it keeps up with the
    // house rather than with the page load.
    const timer = setInterval(() => {
      api.ruleEngineStatus().then(setEngine).catch(() => setEngine(null));
    }, 15_000);
    // A rule put back from Activity or the undo toast.
    const again = () => load();
    window.addEventListener(RESTORED_EVENT, again);
    return () => { clearInterval(timer); window.removeEventListener(RESTORED_EVENT, again); };
  }, [load]);

  // Silent success: "Saved" settles and clears; an error stays until the next
  // attempt, because it is the one thing the author has to act on.
  useEffect(() => {
    if (status?.tone !== 'ok') return undefined;
    const timer = setTimeout(() => setStatus(null), 4000);
    return () => clearTimeout(timer);
  }, [status]);

  const windowBoards = dashboards.filter(isWindowBoard);
  const firstBoard = windowBoards.find((board) => board.published)?.id ?? windowBoards[0]?.id ?? null;

  const save = useCallback(
    async (rule: ContextRule): Promise<boolean> => {
      const before = rules;
      // Applied first, then persisted — the enable checkbox is the control used
      // most, and one that only moves once the server answers feels broken on
      // any latency.
      setRules((current) =>
        current.some((existing) => existing.id === rule.id)
          ? current.map((existing) => (existing.id === rule.id ? rule : existing))
          : [...current, rule].sort((a, b) => a.name.localeCompare(b.name)),
      );
      try {
        await api.saveRule(rule);
        setEditing(null);
        setAdding(false);
        setStatus({ tone: 'ok', message: 'Saved' });
        load();
        return true;
      } catch (error) {
        // Put it back. A toggle that stayed flipped after a failed save is a lie
        // about what the engine is doing.
        setRules(before);
        setStatus({ tone: 'error', message: error instanceof ApiError ? error.message : 'Failed' });
        return false;
      }
    },
    [rules, load],
  );

  const applyPreset = useCallback(
    async (rule: ContextRule) => {
      // A shape already in the list opens that rule; saving it again would
      // reset whatever was changed in it since.
      const id = slugify(rule.name, 'rule');
      if (rules.some((existing) => existing.id === id)) {
        setEditing(id);
        return;
      }
      const withId = { ...rule, id };
      await save(withId);
      // Straight into the editor: a preset is a head start, and the one thing it
      // cannot know is which doorbell or which camera.
      setEditing(withId.id);
    },
    [save, rules],
  );

  const remove = async (rule: ContextRule) => {
    if (!(await confirmDialog({
      title: `Delete “${rule.name}”?`,
      body: 'Whatever it switches stops switching. It is kept for 7 days under Settings → Activity, so you can put it back.',
    }))) return;
    try {
      const { undo } = await api.deleteRule(rule.id);
      setEditing(null);
      load();
      showUndo(`Deleted the rule “${rule.name}”.`, undo);
    } catch (error) {
      setStatus({ tone: 'error', message: error instanceof ApiError ? error.message : 'Failed' });
    }
  };

  const test = async (id: string) => {
    setTesting(id);
    try {
      const result = await api.testRule(id);
      setTested((current) => ({ ...current, [id]: result }));
      setLastTested(id);
    } catch (error) {
      setStatus({ tone: 'error', message: error instanceof ApiError ? error.message : 'Failed' });
    } finally {
      setTesting(null);
    }
  };

  const lastResult = lastTested ? tested[lastTested] : undefined;
  const lastRule = lastTested ? rules.find((rule) => rule.id === lastTested) : undefined;

  return (
    <>
      <Section
        id="rules-engine"
        title="Engine"
        hint="What the engine is actually watching and how often it has fired — the honest check on the list below."
      >
        <EngineLine status={engine} names={Object.fromEntries(rules.map((rule) => [rule.id, rule.name]))} />
      </Section>

      <Section
        id="rules-list"
        title="Rules"
        hint="The doorbell shows a camera, motion wakes a screen, bedtime turns the house to its night face."
        actions={
          adding ? null : (
            <Button variant="primary" onClick={() => { setEditing(null); setAdding(true); }}>
              Add a rule
            </Button>
          )
        }
      >
        {rules.length === 0 && !adding ? (
          <EmptyState
            title="No rules yet"
            action={<Button variant="primary" onClick={() => { setEditing(null); setAdding(true); }}>Add a rule</Button>}
          >
            A rule makes a screen act on its own: show the doorbell camera, wake on motion, change at bedtime.
          </EmptyState>
        ) : (
          <Table>
            <thead>
              <tr>
                <th scope="col"><span className="hda-sr-only">On</span></th>
                <th scope="col">Name</th>
                <th scope="col">When</th>
                <th scope="col">Do</th>
                <th scope="col">On</th>
                <th scope="col">Last test</th>
                <th scope="col"><span className="hda-sr-only">Actions</span></th>
              </tr>
            </thead>
            <tbody>
              {rules.map((rule) => {
                const open = editing === rule.id;
                const result = tested[rule.id];
                return [
                  <tr
                    key={rule.id}
                    className={[rule.enabled ? '' : 'is-off', open ? 'is-open' : ''].filter(Boolean).join(' ') || undefined}
                    data-rule-id={rule.id}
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
                        and the action buttons stop lining up. */}
                    <td className={`${PHRASE} [&_.hda-id]:text-ink [&_b]:font-semibold`}>{triggerPhrase(rule)}</td>
                    <td className={PHRASE}>{actionPhrase(rule, dashboards)}</td>
                    <td className={PHRASE}>{scopePhrase(rule, rooms, panels)}</td>
                    <td className="[&_.hda-chip]:tabular-nums">
                      {result ? (
                        <Chip tone={result.ok && result.panels_reached > 0 ? 'ok' : 'warn'}>
                          {result.panels_reached} {result.panels_reached === 1 ? 'panel' : 'panels'}
                        </Chip>
                      ) : (
                        <span className="hda-dim">—</span>
                      )}
                    </td>
                    <td>
                      <div className="hda-table__actions">
                        <Button
                          size="tiny"
                          variant="quiet"
                          state={testing === rule.id ? 'loading' : 'idle'}
                          disabled={testing !== null && testing !== rule.id}
                          onClick={() => test(rule.id)}
                        >
                          {testing === rule.id ? 'Testing…' : 'Test'}
                        </Button>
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
                          boards={dashboards}
                          rooms={rooms}
                          panels={panels}
                          cameras={cameras}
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

        {lastResult && lastRule ? (
          // The Test's reach, as a note: it went through the real gates, so
          // "reached nobody" is the behavior the author will get, and the
          // reasons are the ones listed.
          <Note tone={lastResult.ok && lastResult.panels_reached > 0 ? 'ok' : 'alert'} className="hda-rules-testnote">
            {!lastResult.ok
              ? `“${lastRule.name}” did not run.`
              : lastResult.panels_reached === 0
                ? `“${lastRule.name}” reached no panels — check its conditions, cooldown and quiet hours, and that a screen is connected.`
                : `“${lastRule.name}” reached ${lastResult.panels_reached} ${lastResult.panels_reached === 1 ? 'panel' : 'panels'}.`}
          </Note>
        ) : null}

        {adding ? (
          <Editor
            rule={emptyRule()}
            boards={dashboards}
            rooms={rooms}
            panels={panels}
            cameras={cameras}
            onSave={(rule) => save({ ...rule, id: rule.id || freeId(rule.name, rules.map((r) => r.id), 'rule') })}
            onCancel={() => setAdding(false)}
          />
        ) : (
          <div className="grid gap-xs">
            <span className="hda-field__label">Start from a shape</span>
            {/* Presets rather than a blank form: the usual reaction is one of these
                shapes, and starting from one turns a page of fields into a name. */}
            <div className="hda-row">
              {presets(firstBoard).map((preset) => (
                <Button key={preset.label} size="sm" className="hda-btn--wrap" onClick={() => applyPreset(preset.build())}>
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
