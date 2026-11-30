/** Admin API: alerts and rules. */

import { request } from './http';

export const alertsApi = {
  // --- alerts -------------------------------------------------------------
  listAlerts: () => request<{ alerts: AlertRule[] }>('GET', '/api/alerts'),
  liveAlerts: () => request<{ alerts: LiveAlert[] }>('GET', '/api/alerts/live'),
  saveAlert: (id: string, rule: Omit<AlertRule, 'id' | 'schema_version'>) =>
    request<AlertRule>('PUT', `/api/alerts/${id}`, rule),
  deleteAlert: (id: string) => request<{ deleted: string }>('DELETE', `/api/alerts/${id}`),
};

export const rulesApi = {
  // --- rules (the reactive layer, FR-R-7) ---------------------------------
  //
  // A rule saved here reloads into the running engine at once — the PUT is
  // async on the server precisely so "the reaction I just wrote" works now, not
  // after the next restart. So this client saves and then refetches, the same
  // as Alerts, and the engine-status line is the honest check that a rule the
  // author enabled is a rule the engine is actually watching.
  listRules: () => request<{ rules: ContextRule[] }>('GET', '/api/rules'),
  ruleEngineStatus: () => request<RuleEngineStatus>('GET', '/api/rules/status'),
  getRule: (id: string) => request<ContextRule>('GET', `/api/rules/${id}`),
  /** The URL id must match `rule.id`; the server refuses a mismatch with 400. */
  saveRule: (rule: ContextRule) => request<ContextRule>('PUT', `/api/rules/${rule.id}`, rule),
  deleteRule: (id: string) => request<{ ok: boolean; undo?: string | null }>('DELETE', `/api/rules/${id}`),
  /**
   * Fire a rule by hand. The trigger is bypassed but the gates are not —
   * conditions, cooldown and quiet hours still apply — so `panels_reached`
   * is the behaviour the author will actually get, including the reasons it
   * might land nowhere.
   */
  testRule: (id: string) => request<RuleTestResult>('POST', `/api/rules/${id}/test`),
  /** One rule's latest decisions, newest first — what it did, or why it held back. */
  ruleHistory: (id: string) =>
    request<{ history: RuleDecision[] }>('GET', `/api/rules/${id}/history`),
};

export type AlertSeverity = 'info' | 'warning' | 'critical';

export interface AlertRule {
  id: string;
  name: string;
  enabled: boolean;
  severity: AlertSeverity;
  /** Explicit entities, added to whatever the kind-match below finds. */
  entity_ids: string[];
  domain: string;
  device_classes: string[];
  /** Substrings of an entity id to leave out — this house's cars, mostly. */
  exclude: string[];
  states: string[];
  /** How long it must hold before it counts. Zero fires at once. */
  delay_seconds: number;
  /** `{name}` is replaced with the entity's friendly name. */
  text: string;
  /** Also raise it in Home Assistant while it is live. */
  notify?: boolean;
  /** `persistent_notification` (the tray card, dismissed when the alert clears)
   *  or `notify.<target>` (a message when it goes live; nothing to take back). */
  notify_service?: string;
}

export interface LiveAlert {
  rule_id: string;
  entity_id: string;
  text: string;
  severity: AlertSeverity;
  seconds: number;
}

// --- rules (mirror of models/rules.py ContextRule) -------------------------
//
// Hand-written against the backend model. `to_record()` serialises the trigger
// by alias, so the state fields arrive and go back as `from`/`to`, not
// `from_state`/`to_state` — the server accepts either but round-trips these.

/** `frigate`: an object Frigate is tracking — the camera rule's, with `camera` set. */
export type RuleTriggerType = 'entity_state' | 'event' | 'time' | 'presence' | 'occupancy' | 'frigate';

export type RuleActionType =
  | 'switch_dashboard'
  | 'switch_page'
  | 'popup_widget'
  | 'show_button'
  | 'toast'
  | 'wake_screen'
  | 'dismiss_overlay'
  | 'set_screensaver'
  | 'call_service'
  // House-wide (rules/outputs.py): once, for the scope's rooms, walls and TVs alike.
  | 'house_alert'
  | 'note'
  | 'morning_brief'
  // The camera rule's own, with a `frigate` trigger.
  | 'camera_alert';

export type RuleScopeKind = 'panel' | 'room' | 'occupied-room' | 'global';

export interface RuleTrigger {
  type: RuleTriggerType;
  entity_id?: string | null;
  /** Alias of `from_state`: the previous value the change must come from. */
  from?: string | null;
  /** Alias of `to_state`: the value the entity must land on to fire. */
  to?: string | null;
  attribute?: string | null;
  /** Seconds the value must hold before firing — HA's `for:`. */
  for_seconds?: number | null;
  /** Numeric: fires when the value drops below this, instead of landing on `to`. */
  below?: number | null;
  event_type?: string | null;
  event_data?: Record<string, unknown>;
  at?: string | null;
}

export interface RuleCondition {
  type: 'entity_state' | 'panel_awake' | 'room_occupied' | 'person_in_room' | 'time_window';
  entity_id?: string | null;
  state?: string | null;
  state_not?: string | null;
  room_id?: string | null;
  after?: string | null;
  before?: string | null;
}

export interface RuleAction {
  type: RuleActionType;
  dashboard_id?: string | null;
  page_id?: string | null;
  /** A whole widget instance for popup/button actions. */
  widget?: Record<string, unknown> | null;
  label?: string | null;
  message?: string | null;
  duration?: number | null;
  dismiss_on?: 'tap' | 'timeout' | 'state';
  service?: string | null;
  service_data?: Record<string, unknown>;
  /** house_alert: the headline, and the chip's icon (camera, laundry, dogs, info…). */
  title?: string | null;
  kind?: string | null;
  /** house_alert: how long the screens hold it; 0 until dismissed. */
  seconds?: number | null;
  /** note: how long it stays on the screens. */
  hours?: number | null;
}

export type VerifyMode = 'off' | 'frigate' | 'ai';

/** The camera rule's settings (models/rules.py CameraWatch). */
export interface CameraWatch {
  cameras: string[];
  labels: string[];
  min_score: number;
  require_zone: boolean;
  verify: VerifyMode;
  /** LLM Vision's provider id — the household's choice, never a default. */
  ai_provider?: string | null;
  strict_score: number;
  pause_while?: string | null;
  pause_state: string;
  /** Camera → the camera shown instead; cameras showing the same one act as one. */
  show_instead: Record<string, string>;
  skip_known_faces: boolean;
  face_window_seconds: number;
  seconds: number;
  announce_script?: string | null;
  announce_message: string;
  notify_service?: string | null;
  popup_on_walls: boolean;
}

export interface RuleScope {
  kind: RuleScopeKind;
  panel_id?: string | null;
  room_id?: string | null;
}

export interface RuleQuietHours {
  /** HH:MM. A window that wraps midnight (22:00→07:00) is the normal case. */
  start: string;
  end: string;
  /** A doorbell may override quiet hours; motion may not. */
  override: boolean;
}

export interface ContextRule {
  id: string;
  name: string;
  enabled: boolean;
  trigger: RuleTrigger;
  conditions: RuleCondition[];
  action: RuleAction;
  scope: RuleScope;
  /** Higher wins when two rules want the same panel at the same moment. */
  priority: number;
  /** Seconds before the same rule may fire again — anti-flap. */
  cooldown: number;
  quiet_hours: RuleQuietHours | null;
  /** The camera rule's settings; only with a `frigate` trigger. */
  camera?: CameraWatch | null;
  schema_version?: number;
}

/** One decision a rule made, with its reason (rules/history.py). */
export interface RuleDecision {
  /** Unix seconds. */
  at: number;
  rule_id: string;
  outcome: 'fired' | 'skipped';
  reason: string;
  camera?: string;
  label?: string;
  score?: number;
}

/** What the engine is actually doing — GET /api/rules/status. */
export interface RuleEngineStatus {
  rules_loaded: number;
  fired: number;
  suppressed: number;
  connected_panels: string[];
  /** The latest decisions, every rule's, newest first. */
  recent?: RuleDecision[];
}

export interface RuleTestResult {
  ok: boolean;
  /** How many panels the test directive actually reached. */
  panels_reached: number;
}
