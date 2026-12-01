/**
 * The guided setup's steps, as data — shared by the guide itself
 * (components/SetupGuide.tsx) and Home, which mentions the ones left undone.
 *
 * The order is the server's (`STEP_IDS` in storage/setup_progress.py). The six
 * connections are steps of their own so each can be skipped on its own, and
 * share one entry in the step list ("Connections").
 */

import type { SetupProgress, SetupStepId } from '../api';
import { t } from '../../src/core/i18n.js';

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
  /** A connection step asked only when this "What do you have?" answer is ticked. */
  needs?: string;
  /** Asked only in this mode: `standalone` (no Home Assistant) or `full` (docs/STANDALONE.md). */
  mode?: 'standalone' | 'full';
}

export type SetupGroupId = 'welcome' | 'ha' | 'rooms' | 'people' | 'have' | 'sources' | 'connections' | 'pictures' | 'screen' | 'done';

export const SETUP_GROUPS: { id: SetupGroupId; label: string }[] = [
  { id: 'welcome', label: 'Welcome' },
  { id: 'ha', label: 'Home Assistant' },
  { id: 'rooms', label: 'Rooms' },
  { id: 'people', label: 'People' },
  { id: 'have', get label() { return t('admin.guide.step.have'); } },
  { id: 'sources', get label() { return t('admin.guide.step.sources'); } },
  { id: 'connections', label: 'Connections' },
  { id: 'pictures', label: 'Pictures' },
  { id: 'screen', label: 'First screen' },
  { id: 'done', label: 'Done' },
];

export const SETUP_STEPS: SetupStep[] = [
  { id: 'welcome', label: 'Welcome', group: 'welcome', optional: false, later: '#/settings/guide' },
  { id: 'ha', label: 'Home Assistant', group: 'ha', optional: false, later: '#/settings' },
  // Rooms come from Home Assistant's areas, people from its persons: not asked without it.
  { id: 'rooms', label: 'Rooms', group: 'rooms', optional: true, later: '#/rooms', mode: 'full' },
  { id: 'people', label: 'People and accounts', group: 'people', optional: true, later: '#/people/accounts', mode: 'full' },
  { id: 'have', get label() { return t('admin.guide.step.have'); }, group: 'have', optional: true, later: '#/features' },
  { id: 'sources', get label() { return t('admin.guide.step.sources'); }, group: 'sources', optional: true, later: '#/settings/sources', mode: 'standalone' },
  { id: 'frigate', label: 'Frigate', group: 'connections', optional: true, later: '#/settings', needs: 'cameras',
    adds: 'Cameras: live camera views on the screens.' },
  { id: 'immich', label: 'Immich', group: 'connections', optional: true, later: '#/settings', needs: 'photos',
    adds: 'Photos: your Immich albums on every screen.' },
  { id: 'media', label: 'Plex and Overseerr', group: 'connections', optional: true, later: '#/settings', needs: 'plex',
    adds: 'What to watch: recently added, search and requests.' },
  { id: 'music', label: 'Music Assistant', group: 'connections', optional: true, later: '#/settings', needs: 'music',
    adds: 'Music: what is playing, and the controls for it.' },
  { id: 'mqtt', label: 'MQTT', group: 'connections', optional: true, later: '#/settings', needs: 'mqtt',
    adds: 'Each screen shows up in Home Assistant as a device you can automate.' },
  { id: 'mealie', label: 'Mealie', group: 'connections', optional: true, later: '#/settings', needs: 'recipes',
    adds: 'Recipes: search the library and read a recipe on a wall.' },
  { id: 'pictures', label: 'Pictures', group: 'pictures', optional: true, later: '#/design/pictures' },
  { id: 'screen', label: 'First screen', group: 'screen', optional: true, later: '#/screens/add' },
  { id: 'done', label: 'Done', group: 'done', optional: false, later: '#/settings/guide' },
];

export function setupStep(id: SetupStepId): SetupStep {
  return SETUP_STEPS.find((step) => step.id === id) ?? SETUP_STEPS[0]!;
}

/**
 * Whether the guide asks this step, given the steps the "What do you have?"
 * answers ask for (the server's `steps`; null before they were given, when
 * every step is asked).
 */
export function asked(step: SetupStep, steps: Set<string> | null, standalone = false): boolean {
  if (step.mode && step.mode !== (standalone ? 'standalone' : 'full')) return false;
  return !step.needs || steps === null || steps.has(step.id);
}

/** The optional steps somebody chose to skip, in the guide's order. */
export function skippedSteps(progress: SetupProgress): SetupStep[] {
  return SETUP_STEPS.filter((step) => step.optional && progress.steps[step.id]?.state === 'skipped');
}
