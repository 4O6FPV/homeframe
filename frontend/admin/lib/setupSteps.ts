/**
 * The guided setup's steps, as data — shared by the guide itself
 * (components/SetupGuide.tsx) and Home, which mentions the ones left undone.
 *
 * The order is the server's (`STEP_IDS` in storage/setup_progress.py). The six
 * connections are steps of their own so each can be skipped on its own, and
 * share one entry in the step list ("Connections").
 */

import type { SetupProgress, SetupStepId } from '../api';

export interface SetupStep {
  id: SetupStepId;
  label: string;
  /** The entry in the step list this step sits under. */
  group: SetupGroupId;
  /** Skip is offered. Home Assistant is the one step that is not optional. */
  optional: boolean;
  /** What it adds, in one line — the connections' reason to bother. */
  adds?: string;
  /** Where it is set up outside the guide, for "set up later". */
  later: string;
}

export type SetupGroupId = 'welcome' | 'ha' | 'rooms' | 'people' | 'connections' | 'pictures' | 'screen' | 'done';

export const SETUP_GROUPS: { id: SetupGroupId; label: string }[] = [
  { id: 'welcome', label: 'Welcome' },
  { id: 'ha', label: 'Home Assistant' },
  { id: 'rooms', label: 'Rooms' },
  { id: 'people', label: 'People' },
  { id: 'connections', label: 'Connections' },
  { id: 'pictures', label: 'Pictures' },
  { id: 'screen', label: 'First screen' },
  { id: 'done', label: 'Done' },
];

export const SETUP_STEPS: SetupStep[] = [
  { id: 'welcome', label: 'Welcome', group: 'welcome', optional: false, later: '#/settings/guide' },
  { id: 'ha', label: 'Home Assistant', group: 'ha', optional: false, later: '#/settings' },
  { id: 'rooms', label: 'Rooms', group: 'rooms', optional: true, later: '#/rooms' },
  { id: 'people', label: 'People and accounts', group: 'people', optional: true, later: '#/people/accounts' },
  { id: 'frigate', label: 'Frigate', group: 'connections', optional: true, later: '#/settings',
    adds: 'Cameras: live camera views on the screens.' },
  { id: 'immich', label: 'Immich', group: 'connections', optional: true, later: '#/settings',
    adds: 'Photos: your Immich albums on every screen.' },
  { id: 'media', label: 'Plex and Overseerr', group: 'connections', optional: true, later: '#/settings',
    adds: 'What to watch: recently added, search and requests.' },
  { id: 'music', label: 'Music Assistant', group: 'connections', optional: true, later: '#/settings',
    adds: 'Music: what is playing, and the controls for it.' },
  { id: 'mqtt', label: 'MQTT', group: 'connections', optional: true, later: '#/settings',
    adds: 'Each screen shows up in Home Assistant as a device you can automate.' },
  { id: 'mealie', label: 'Mealie', group: 'connections', optional: true, later: '#/settings',
    adds: 'Recipes: search the library and read a recipe on a wall.' },
  { id: 'pictures', label: 'Pictures', group: 'pictures', optional: true, later: '#/design/pictures' },
  { id: 'screen', label: 'First screen', group: 'screen', optional: true, later: '#/screens/add' },
  { id: 'done', label: 'Done', group: 'done', optional: false, later: '#/settings/guide' },
];

export function setupStep(id: SetupStepId): SetupStep {
  return SETUP_STEPS.find((step) => step.id === id) ?? SETUP_STEPS[0]!;
}

/** The optional steps somebody chose to skip, in the guide's order. */
export function skippedSteps(progress: SetupProgress): SetupStep[] {
  return SETUP_STEPS.filter((step) => step.optional && progress.steps[step.id]?.state === 'skipped');
}
