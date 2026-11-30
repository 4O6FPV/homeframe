/**
 * Camera — the activity chip and the tile's label: what the camera is seeing
 * and hearing (#112), and a Frigate slug turned into a place name.
 */

import { el, icon as iconEl } from '../../core/dom.js';
import { ICONS } from '../../core/icons.js';

/**
 * Announce what the camera is seeing and hearing — FR-W-2's "at a glance"
 * half (#112). Person outranks motion (motion fires on headlights and trees;
 * a person on the porch is the event worth a room's attention), and either
 * can carry a sound alongside. The tile's glow follows `data-activity`, so
 * the treatment stays in the stylesheet.
 */
/** How much a kind of activity outranks the others — person over everything. */
const ACTIVITY_RANK = { sound: 1, motion: 2, person: 3 };

/**
 * Whether a change of activity is an *escalation* — the event the one-shot
 * ring exists for. Motion becoming a person is a new arrival ("headlights
 * aren't people"); a person fading back to motion is the same event winding
 * down and must not re-announce.
 */
export function activityEscalated(previous, next) {
  if (!previous || !next || previous === next) return false;
  return (ACTIVITY_RANK[next] ?? 0) > (ACTIVITY_RANK[previous] ?? 0);
}

export function applyActivity(root, chip, ctx) {
  if (!chip) return;
  const config = ctx.config ?? {};
  const isOn = (id) => Boolean(id && ctx.states?.[id]?.state === 'on');

  const person = isOn(config.person_entity);
  const motion = isOn(config.motion_entity);
  const soundIds = Array.isArray(config.sound_entities) ? config.sound_entities : [];
  const sound = soundIds.find(isOn) ?? null;

  const kind = person ? 'person' : motion ? 'motion' : sound ? 'sound' : null;
  if (!kind) {
    delete root.dataset.activity;
    chip.hidden = true;
    chip.replaceChildren();
    return;
  }

  const soundText = sound ? soundLabel(sound, config.camera) : '';
  const label =
    kind === 'sound' ? soundText : (person ? 'Person' : 'Motion') + (sound ? ` · ${soundText}` : '');
  const glyph =
    kind === 'person' ? ICONS.person : kind === 'motion' ? ICONS.motion : ICONS.volumeHigh;

  // The ring's entrance is keyed to `[data-activity]` *existing*, which is
  // what makes it one-shot for free — and also what made an escalation
  // silent: motion -> person kept the attribute, so the ring recoloured
  // without arriving. The exact event the ranking prioritises — a person
  // turning up during ambient motion — got no announcement. Dropping the
  // attribute and forcing one reflow restarts the arrival; a de-escalation
  // (person fading back to motion) still recolours quietly.
  if (activityEscalated(root.dataset.activity, kind)) {
    delete root.dataset.activity;
    void root.offsetWidth;
  }

  root.dataset.activity = kind;
  chip.hidden = false;
  chip.replaceChildren(
    iconEl(glyph, { size: 16 }),
    el('span', { class: 'hd-camera__activity-label', text: label }),
  );
}

/**
 * "front_porch" → "Front Porch" — FR-HA-5's friendly-name treatment for a
 * label that is not an HA entity. A Frigate camera name is a config slug, and
 * with no name override the tile printed it raw ("dogs_kennel") on the wall.
 * Title Case rather than sentence case: this is a proper name for a place,
 * not a sentence about it.
 */
export function cameraLabel(slug) {
  const words = String(slug ?? '').replaceAll('_', ' ').trim();
  if (!words) return '';
  return words
    .split(/\s+/)
    .map((word) => word[0].toUpperCase() + word.slice(1))
    .join(' ');
}

/**
 * "binary_sensor.driveway_bark_sound" → "Bark". The class name lives between
 * the camera's own name and Frigate's `_sound` suffix; anything left keeps its
 * own words ("crying_sobbing" → "Crying sobbing").
 */
function soundLabel(entityId, cameraName) {
  let slug = String(entityId).split('.').pop() ?? '';
  slug = slug.replace(/_sound$/, '');
  if (cameraName && slug.startsWith(`${cameraName}_`)) {
    slug = slug.slice(cameraName.length + 1);
  }
  const words = slug.replaceAll('_', ' ').trim();
  return words ? words[0].toUpperCase() + words.slice(1) : 'Sound';
}
