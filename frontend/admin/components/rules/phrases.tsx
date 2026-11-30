import type { ReactNode } from 'react';

import { Id } from '../ui/ad';
import type { ContextRule, DashboardSummary, PanelInfo, RoomInfo } from '../../api';
import { FIRES, cameraOf, isCameraRule, kindOf } from './model';
import { isolate } from '../../../src/core/format.js';

// --- plain-language read-out -------------------------------------------------

export function actionPhrase(rule: ContextRule, boards: DashboardSummary[]): string {
  const action = rule.action;
  if (isCameraRule(rule)) return 'show the camera where people are';
  switch (kindOf(action)) {
    case 'popup_camera': {
      const camera = cameraOf(action);
      return camera ? `show the ${camera} camera` : 'show a camera';
    }
    case 'wake':
      return 'wake the screen';
    case 'switch_board': {
      const name = boards.find((b) => b.id === action.dashboard_id)?.name ?? action.dashboard_id;
      return name ? `switch to ${isolate(name)}` : 'switch the board';
    }
    case 'night_screen':
      return 'show the night screen';
    case 'go_dark':
      return 'go dark';
    case 'message':
      return action.message ? `say “${action.message}”` : 'show a message';
    case 'alert':
      return action.title || action.message ? `alert “${action.title || action.message}”` : 'raise an alert';
    case 'note':
      return action.message ? `note “${action.message}”` : 'leave a note';
    case 'morning':
      return 'show the morning brief';
    default:
      return action.type;
  }
}

export function scopePhrase(rule: ContextRule, rooms: RoomInfo[], panels: PanelInfo[]): string {
  const scope = rule.scope;
  if (isCameraRule(rule)) return 'rooms in use, screen on';
  if (scope.kind === 'global') return 'every screen';
  if (scope.kind === 'occupied-room') return 'the room in use';
  if (scope.kind === 'room') {
    return `the ${isolate(rooms.find((r) => r.id === scope.room_id)?.name ?? scope.room_id ?? 'room')}`;
  }
  return isolate(panels.find((p) => p.id === scope.panel_id)?.name ?? scope.panel_id ?? 'one screen');
}

/** The trigger as the row reads it — the entity as an identifier, the value in ink. */
export function triggerPhrase(rule: ContextRule): ReactNode {
  const trigger = rule.trigger;
  if (isCameraRule(rule)) {
    const cameras = rule.camera?.cameras ?? [];
    const what = (rule.camera?.labels ?? []).join(' or ') || 'something';
    return cameras.length ? (
      <>a {what} at <Id>{cameras.map(isolate).join(', ')}</Id></>
    ) : (
      <span className="hda-dim">No camera picked yet</span>
    );
  }
  if (!FIRES.has(trigger.type)) {
    return <span className="hda-dim">{trigger.type} — not run by the engine yet</span>;
  }
  if (!trigger.entity_id) {
    return <span className="hda-dim">Nothing picked yet</span>;
  }
  const verb = trigger.type === 'entity_state' ? 'becomes' : 'is';
  const below = trigger.below !== undefined && trigger.below !== null;
  return (
    <>
      <Id>{trigger.entity_id}</Id>
      {below ? (
        <> drops below <b>{trigger.below}</b></>
      ) : trigger.to ? (
        <> {verb} <b>{trigger.to}</b></>
      ) : (
        <span className="hda-dim"> changes</span>
      )}
      {trigger.for_seconds ? <span className="hda-dim"> for {trigger.for_seconds}s</span> : null}
    </>
  );
}

/** A summary column: one line while the table has room, wrapping when narrow. */
export const PHRASE = 'min-[1101px]:whitespace-nowrap';
