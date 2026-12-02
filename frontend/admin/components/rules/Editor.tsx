import { useState, type ReactNode } from 'react';

import { Button, Check, Field, FieldGroup, Id, Input, Note, Segmented, Select } from '../ui/ad';
import type { ContextRule, DashboardSummary, PanelInfo, RoomInfo, RuleAction, RuleScopeKind } from '../../api';
import type { FrigateCamera } from '../../types';
import { isWindowBoard } from '../../lib/boards';
import { EntityPicker } from '../EntityPicker';
import { CameraEditor } from './CameraEditor';
import { ConditionRows } from './ConditionRows';
import { RuleHistory } from './RuleHistory';
import {
  ACTION_CHOICES,
  FIRES,
  SCOPE_CHOICES,
  TRIGGER_CHOICES,
  actionForKind,
  cameraOf,
  emptyCameraWatch,
  isCameraRule,
  kindOf,
  withCamera,
  type ActionKind,
} from './model';

/** The chip icons a house alert can carry (the TVs' and the walls' own set). */
const ALERT_KINDS = ['info', 'camera', 'package', 'laundry', 'dogs', 'timer', 'reminder', 'alarm', 'weather'];

/** What the server accepts as a notify action: blank, or `notify.<name>`. */
const NOTIFY = /^notify\.[a-z0-9_]+$/;

// --- editor ------------------------------------------------------------------

/** A group of the editor: Trigger · Action · Scope · Schedule, each under a rule. */
function Group({ legend, hint, children }: { legend: string; hint?: string; children: ReactNode }) {
  return <FieldGroup legend={legend} hint={hint} className="border-t border-rule pt-md">{children}</FieldGroup>;
}

export function Editor({
  rule,
  boards,
  rooms,
  panels,
  cameras,
  onSave,
  onCancel,
  onDelete,
}: {
  rule: ContextRule;
  boards: DashboardSummary[];
  rooms: RoomInfo[];
  panels: PanelInfo[];
  cameras: FrigateCamera[];
  /** Resolves when the save has settled, either way; the editor stays open on failure. */
  onSave: (rule: ContextRule) => Promise<boolean>;
  onCancel: () => void;
  onDelete?: () => void;
}) {
  const [draft, setDraft] = useState<ContextRule>(rule);
  const [saving, setSaving] = useState(false);

  const patch = (fields: Partial<ContextRule>) =>
    setDraft((current) => ({ ...current, ...fields }));
  const patchTrigger = (fields: Partial<ContextRule['trigger']>) =>
    setDraft((current) => ({ ...current, trigger: { ...current.trigger, ...fields } }));
  const patchAction = (next: RuleAction) => setDraft((current) => ({ ...current, action: next }));
  const patchScope = (fields: Partial<ContextRule['scope']>) =>
    setDraft((current) => ({ ...current, scope: { ...current.scope, ...fields } }));

  const kind = kindOf(draft.action);
  const camera = isCameraRule(draft);
  const watch = draft.camera ?? emptyCameraWatch();
  // The shapes the server refuses: switching to a board with no board named,
  // an alert or a note with nothing to say, a notify action that is not one.
  const needsBoard = kind === 'switch_board' && !draft.action.dashboard_id;
  const needsWords =
    (kind === 'alert' && !(draft.action.title || draft.action.message)) ||
    (kind === 'note' && !draft.action.message);
  const badNotify = camera && Boolean(watch.notify_service) && !NOTIFY.test(watch.notify_service ?? '');
  const canSave = Boolean(draft.name.trim()) && !needsBoard && !needsWords && !badNotify && !saving;
  const triggerFires = FIRES.has(draft.trigger.type);
  const dropsBelow = draft.trigger.below !== undefined && draft.trigger.below !== null;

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
      <Field label="Name" hint="What this reaction is called.">
        <Input
          type="text"
          value={draft.name}
          maxLength={120}
          placeholder="Doorbell shows the camera"
          onChange={(event) => patch({ name: event.target.value })}
        />
      </Field>

      {camera ? (
        // The camera rule asks its own questions, in its own order.
        <CameraEditor
          watch={watch}
          cameras={cameras}
          onChange={(next) => patch({ camera: next })}
        />
      ) : (
      <>
      {/* TRIGGER — the entity and the value it lands on, plus the extra gates. */}
      <Group legend="Trigger" hint="What the house does that sets this off.">
        {triggerFires ? (
          <Segmented
            label="Trigger kind"
            value={draft.trigger.type}
            options={TRIGGER_CHOICES}
            onChange={(type) => patchTrigger({ type })}
          />
        ) : (
          <Note tone="alert">
            This rule’s trigger kind (<Id>{draft.trigger.type}</Id>) is not run by the engine yet, so
            it never fires on its own. Test still works.
          </Note>
        )}
        <EntityPicker
          label="Watch"
          value={draft.trigger.entity_id ?? null}
          onChange={(entityId) => patchTrigger({ entity_id: entityId })}
        />
        {!draft.trigger.entity_id ? (
          <p className="hda-field__hint">
            Pick something to watch, or this reaction never fires on its own.
          </p>
        ) : null}
        {draft.trigger.type === 'entity_state' ? (
          <Field label="Fires when it">
            <Select
              value={dropsBelow ? 'below' : 'becomes'}
              onChange={(event) =>
                patchTrigger(
                  event.target.value === 'below'
                    ? { below: 5, to: null }
                    : { below: null },
                )
              }
            >
              <option value="becomes">becomes a value</option>
              <option value="below">drops below a number</option>
            </Select>
          </Field>
        ) : null}
        {dropsBelow ? (
          <Field label="Drops below" hint="A power sensor going idle, say: watts.">
            <Input
              type="number"
              value={draft.trigger.below ?? ''}
              onChange={(event) =>
                patchTrigger({ below: event.target.value === '' ? 0 : Number(event.target.value) })
              }
            />
          </Field>
        ) : (
          <Field
            label={draft.trigger.type === 'entity_state' ? 'Becomes' : 'Is'}
            hint="The value that sets it off, like “on” or “home”. Blank fires on any change."
          >
            <Input
              type="text"
              mono
              value={draft.trigger.to ?? ''}
              placeholder="on"
              onChange={(event) => patchTrigger({ to: event.target.value || null })}
            />
          </Field>
        )}
        <ConditionRows
          conditions={draft.conditions}
          onChange={(conditions) => patch({ conditions })}
        />
      </Group>

      {/* ACTION — a plain verb with only the field it needs. */}
      <Group legend="Action" hint="What a screen does about it.">
        <Field label="Do this">
          <Select
            value={kind}
            onChange={(event) =>
              patchAction(actionForKind(event.target.value as ActionKind, draft.action))
            }
          >
            {ACTION_CHOICES.map((choice) => (
              <option key={choice.value} value={choice.value}>{choice.label}</option>
            ))}
          </Select>
        </Field>

        {kind === 'popup_camera' ? (
          cameras.length ? (
            <Field label="Which camera">
              <Select
                value={cameraOf(draft.action)}
                onChange={(event) => patchAction(withCamera(draft.action, event.target.value))}
              >
                <option value="">— pick a camera —</option>
                {cameras.map((camera) => (
                  <option key={camera.name} value={camera.name}>{camera.name}</option>
                ))}
              </Select>
            </Field>
          ) : (
            <Note>
              No cameras yet — connect Frigate under Connections and the camera list
              appears here.
            </Note>
          )
        ) : null}

        {kind === 'switch_board' ? (
          <Field
            label="Which board"
            error={needsBoard ? 'Pick a board to switch to first' : undefined}
          >
            <Select
              value={draft.action.dashboard_id ?? ''}
              aria-invalid={needsBoard ? true : undefined}
              onChange={(event) =>
                patchAction({ ...draft.action, dashboard_id: event.target.value || null })
              }
            >
              <option value="">— pick a board —</option>
              {/* Window boards only: a retired grid board is one no screen can show. */}
              {boards.filter(isWindowBoard).map((board) => (
                <option key={board.id} value={board.id} disabled={!board.published}>
                  {board.name}
                  {board.published ? '' : ' — not published yet'}
                </option>
              ))}
            </Select>
          </Field>
        ) : null}

        {kind === 'message' ? (
          <Field label="Message">
            <Input
              type="text"
              value={draft.action.message ?? ''}
              maxLength={200}
              placeholder="Someone is at the door"
              onChange={(event) => patchAction({ ...draft.action, message: event.target.value })}
            />
          </Field>
        ) : null}

        {kind === 'alert' ? (
          <>
            <Field
              label="Headline"
              error={needsWords ? 'Say what the alert is' : undefined}
            >
              <Input
                type="text"
                value={draft.action.title ?? ''}
                maxLength={120}
                placeholder="Left open after dark"
                onChange={(event) => patchAction({ ...draft.action, title: event.target.value })}
              />
            </Field>
            <div className="hda-fields hda-fields--three">
              <Field label="Line under it">
                <Input
                  type="text"
                  value={draft.action.message ?? ''}
                  maxLength={200}
                  onChange={(event) => patchAction({ ...draft.action, message: event.target.value })}
                />
              </Field>
              <Field label="Icon">
                <Select
                  value={draft.action.kind ?? 'info'}
                  onChange={(event) => patchAction({ ...draft.action, kind: event.target.value })}
                >
                  {ALERT_KINDS.map((icon) => <option key={icon} value={icon}>{icon}</option>)}
                </Select>
              </Field>
              <Field label="On screen for" hint="Seconds; 0 until dismissed.">
                <Input
                  type="number"
                  min={0}
                  max={86400}
                  value={draft.action.seconds ?? 0}
                  onChange={(event) =>
                    patchAction({ ...draft.action, seconds: Math.max(0, Number(event.target.value) || 0) })
                  }
                />
              </Field>
            </div>
          </>
        ) : null}

        {kind === 'note' ? (
          <div className="hda-fields hda-fields--pair">
            <Field label="Note" error={needsWords ? 'Write the note' : undefined}>
              <Input
                type="text"
                value={draft.action.message ?? ''}
                maxLength={200}
                placeholder="The washer is done"
                onChange={(event) => patchAction({ ...draft.action, message: event.target.value })}
              />
            </Field>
            <Field label="Stays for" hint="Hours.">
              <Input
                type="number"
                min={0}
                max={168}
                value={draft.action.hours ?? 4}
                onChange={(event) =>
                  patchAction({ ...draft.action, hours: Math.min(168, Math.max(0, Number(event.target.value) || 0)) })
                }
              />
            </Field>
          </div>
        ) : null}

        {kind === 'morning' ? (
          <p className="hda-field__hint">
            The TVs open their morning screen; the walls wake, and in their morning hours their
            face is the brief.
          </p>
        ) : null}
      </Group>

      {/* SCOPE — in rooms and screens rather than in scope kinds. */}
      <Group legend="Scope" hint="Which screens react.">
        <Field label="Screens">
          <Select
            value={draft.scope.kind}
            onChange={(event) =>
              patchScope({ kind: event.target.value as RuleScopeKind, room_id: null, panel_id: null })
            }
          >
            {SCOPE_CHOICES.map((choice) => (
              <option key={choice.value} value={choice.value}>{choice.label}</option>
            ))}
          </Select>
        </Field>

        {draft.scope.kind === 'room' ? (
          rooms.length ? (
            <Field label="Which room">
              <Select
                value={draft.scope.room_id ?? ''}
                onChange={(event) => patchScope({ room_id: event.target.value || null })}
              >
                <option value="">— pick a room —</option>
                {rooms.map((room) => (
                  <option key={room.id} value={room.id}>{room.name}</option>
                ))}
              </Select>
            </Field>
          ) : (
            <Note>No rooms yet — add one under People &amp; rooms to target it.</Note>
          )
        ) : null}

        {draft.scope.kind === 'occupied-room' && rooms.length === 0 ? (
          <Note>
            “The room in use” needs rooms with an occupancy sensor — add them under
            People &amp; rooms, or this reaches nothing.
          </Note>
        ) : null}

        {draft.scope.kind === 'panel' ? (
          <Field label="Which screen">
            <Select
              value={draft.scope.panel_id ?? ''}
              onChange={(event) => patchScope({ panel_id: event.target.value || null })}
            >
              <option value="">— pick a screen —</option>
              {panels.map((panel) => (
                <option key={panel.id} value={panel.id}>{panel.name}</option>
              ))}
            </Select>
          </Field>
        ) : null}
      </Group>
      </>
      )}

      {/* SCHEDULE — when it may fire, how often, and who wins. */}
      <Group legend="Schedule" hint="When it is allowed to fire, and how often.">
        <div className="hda-fields hda-fields--three">
          <Field label="Wait before repeating" hint="Seconds; stops a strobe.">
            <Input
              type="number"
              min={0}
              max={86400}
              value={draft.cooldown}
              onChange={(event) => patch({ cooldown: Math.max(0, Number(event.target.value) || 0) })}
            />
          </Field>
          {camera ? null : (
            <Field label="Only after it holds" hint="Seconds; blank for at once.">
              <Input
                type="number"
                min={0}
                max={86400}
                value={draft.trigger.for_seconds ?? ''}
                onChange={(event) =>
                  patchTrigger({
                    for_seconds: event.target.value ? Math.max(0, Number(event.target.value)) : null,
                  })
                }
              />
            </Field>
          )}
          <Field label="If two want a screen" hint="Higher wins.">
            <Input
              type="number"
              min={-100}
              max={100}
              value={draft.priority}
              onChange={(event) => patch({ priority: Number(event.target.value) || 0 })}
            />
          </Field>
        </div>

        <Check
          checked={draft.quiet_hours !== null}
          label="Stay quiet overnight — don’t interrupt inside a window"
          onChange={(event) =>
            patch({
              quiet_hours: event.target.checked
                ? { start: '22:00', end: '07:00', override: false }
                : null,
            })
          }
        />

        {draft.quiet_hours ? (
          /* Two times, then the override on its own line under them. */
          <div className="hda-fields hda-fields--pair items-end">
            <Field label="Quiet from">
              <Input
                type="time"
                value={draft.quiet_hours.start}
                onChange={(event) =>
                  patch({ quiet_hours: { ...draft.quiet_hours!, start: event.target.value } })
                }
              />
            </Field>
            <Field label="Until">
              <Input
                type="time"
                value={draft.quiet_hours.end}
                onChange={(event) =>
                  patch({ quiet_hours: { ...draft.quiet_hours!, end: event.target.value } })
                }
              />
            </Field>
            <Check
              className="col-span-full"
              checked={draft.quiet_hours.override}
              label="Let this one through anyway — like a doorbell"
              onChange={(event) =>
                patch({ quiet_hours: { ...draft.quiet_hours!, override: event.target.checked } })
              }
            />
          </div>
        ) : null}
      </Group>

      {badNotify ? (
        <Note tone="alert">“Push to a phone” takes a notify action, like notify.family_phones.</Note>
      ) : null}

      {/* What it did lately, for a rule that exists: the reasons, not a log. */}
      {rule.id ? <RuleHistory ruleId={rule.id} /> : null}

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
          <Button variant="danger" onClick={onDelete} disabled={saving} className="ms-auto">
            Delete
          </Button>
        ) : null}
      </div>
    </div>
  );
}
