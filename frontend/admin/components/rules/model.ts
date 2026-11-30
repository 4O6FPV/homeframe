/** The rule editor's vocabulary: the plain choices it offers and the helpers that map them to the wire model. */

import type { CameraWatch, ContextRule, RuleAction, RuleScopeKind, RuleTriggerType } from '../../api';

export type ScreenStatus = { tone: 'ok' | 'error' | 'busy'; message: string } | null;

/**
 * The trigger kinds the engine actually fires on (`rules/engine.py`,
 * `_trigger_matches`): all three are an entity landing on a value. `time` and
 * `event` exist in the model but no code path fires them yet, so offering them
 * here would be a rule that never runs — a rule loaded with one is shown as
 * such rather than silently edited into something else.
 */
export const TRIGGER_CHOICES: { value: RuleTriggerType; label: string }[] = [
  { value: 'entity_state', label: 'Something changes' },
  { value: 'presence', label: 'Someone comes or goes' },
  { value: 'occupancy', label: 'A room is used' },
];
export const FIRES: ReadonlySet<RuleTriggerType> = new Set(TRIGGER_CHOICES.map((c) => c.value));

/**
 * The action, said as a plain verb rather than as its wire type. Two of these
 * map to the same `set_screensaver` action differing only by mode, which is why
 * the editor keys off this synthetic kind and not off `action.type` directly.
 */
export type ActionKind =
  | 'popup_camera'
  | 'wake'
  | 'switch_board'
  | 'night_screen'
  | 'go_dark'
  | 'message'
  | 'alert'
  | 'note'
  | 'morning';

export const ACTION_CHOICES: { value: ActionKind; label: string }[] = [
  { value: 'popup_camera', label: 'Show a camera' },
  { value: 'wake', label: 'Wake the screen' },
  { value: 'switch_board', label: 'Switch to a board' },
  { value: 'night_screen', label: 'Show the night screen' },
  { value: 'go_dark', label: 'Go dark' },
  { value: 'message', label: 'Show a message' },
  // Once for the rooms in scope, on the walls and the TVs alike (rules/outputs.py).
  { value: 'alert', label: 'Raise an alert' },
  { value: 'note', label: 'Leave a note' },
  { value: 'morning', label: 'Show the morning brief' },
];

export const SCOPE_CHOICES: { value: RuleScopeKind; label: string }[] = [
  { value: 'global', label: 'Every screen' },
  { value: 'occupied-room', label: 'Whichever room is in use' },
  { value: 'room', label: 'One room' },
  { value: 'panel', label: 'One screen' },
];

/** What the plain action select currently reads as, derived from the action. */
export function kindOf(action: RuleAction): ActionKind {
  switch (action.type) {
    case 'popup_widget':
    case 'show_button':
      return 'popup_camera';
    case 'switch_dashboard':
    case 'switch_page':
      return 'switch_board';
    case 'set_screensaver':
      return action.label === 'night' ? 'night_screen' : 'go_dark';
    case 'toast':
      return 'message';
    case 'house_alert':
      return 'alert';
    case 'note':
      return 'note';
    case 'morning_brief':
      return 'morning';
    default:
      return 'wake';
  }
}

/** Rebuild the action for a chosen kind, keeping the sub-fields that carry over. */
export function actionForKind(kind: ActionKind, previous: RuleAction): RuleAction {
  switch (kind) {
    case 'popup_camera':
      return {
        type: 'popup_widget',
        // A whole widget instance, which the panel renders as the popup. The
        // camera key is empty until picked; the shell is enough for the model,
        // which only refuses an empty widget.
        widget: previous.widget ?? { type: 'camera', config: {} },
        duration: previous.duration ?? 45,
        dismiss_on: previous.dismiss_on ?? 'tap',
      };
    case 'wake':
      return { type: 'wake_screen' };
    case 'switch_board':
      return { type: 'switch_dashboard', dashboard_id: previous.dashboard_id ?? null };
    case 'night_screen':
      return { type: 'set_screensaver', label: 'night' };
    case 'go_dark':
      return { type: 'set_screensaver', label: 'black' };
    case 'message':
      return { type: 'toast', message: previous.message ?? '' };
    case 'alert':
      return {
        type: 'house_alert',
        title: previous.title ?? '',
        message: previous.message ?? '',
        kind: previous.kind ?? 'info',
        seconds: previous.seconds ?? 0,
      };
    case 'note':
      return { type: 'note', message: previous.message ?? '', hours: previous.hours ?? 4 };
    case 'morning':
      return { type: 'morning_brief' };
    default:
      return { type: 'wake_screen' };
  }
}

/** The camera name a popup widget points at, wherever it is stored. */
export function cameraOf(action: RuleAction): string {
  const config = (action.widget?.config ?? {}) as Record<string, unknown>;
  return typeof config.camera === 'string' ? config.camera : '';
}

export function withCamera(action: RuleAction, camera: string): RuleAction {
  const widget = (action.widget ?? { type: 'camera', config: {} }) as Record<string, unknown>;
  const config = { ...((widget.config as Record<string, unknown>) ?? {}), camera };
  return { ...action, widget: { ...widget, type: 'camera', config } };
}

/** A blank rule: reacts to nothing until a trigger is pointed at something. */
export function emptyRule(): ContextRule {
  return {
    id: '',
    name: '',
    enabled: true,
    trigger: { type: 'entity_state', entity_id: null, to: null },
    conditions: [],
    action: { type: 'wake_screen' },
    scope: { kind: 'global' },
    priority: 0,
    cooldown: 5,
    quiet_hours: null,
  };
}

/** The camera rule: a Frigate trigger, its own action, and its settings. */
export function isCameraRule(rule: ContextRule): boolean {
  return rule.trigger.type === 'frigate';
}

/** The camera rule's settings as a new one starts: every extra off. */
export function emptyCameraWatch(): CameraWatch {
  return {
    cameras: [],
    labels: ['person', 'package'],
    min_score: 0.8,
    require_zone: true,
    verify: 'frigate',
    ai_provider: null,
    strict_score: 0.85,
    pause_while: null,
    pause_state: 'on',
    show_instead: {},
    skip_known_faces: true,
    face_window_seconds: 90,
    seconds: 120,
    announce_script: null,
    announce_message: "Someone's at the {place}.",
    notify_service: null,
    popup_on_walls: false,
  };
}

/** The labels the camera rule offers; Frigate has more, these are the door's. */
export const CAMERA_LABELS: { value: string; label: string }[] = [
  { value: 'person', label: 'A person' },
  { value: 'package', label: 'A package' },
  { value: 'car', label: 'A car' },
  { value: 'dog', label: 'A dog' },
  { value: 'cat', label: 'A cat' },
];

export const VERIFY_CHOICES: { value: CameraWatch['verify']; label: string }[] = [
  { value: 'off', label: 'Off' },
  { value: 'frigate', label: 'Frigate score only' },
  { value: 'ai', label: 'AI check' },
];
