/**
 * Camera widget — FR-W-2 (camera), NFR-3.
 *
 * A tile is one of three things at any moment, decided by the StreamManager
 * rather than by itself:
 *
 *   live      → decoding the **substream** (NFR-3: substreams for tiled views)
 *   snapshot  → visible but over the concurrent cap; polls a still, ~free
 *   idle      → off-screen or panel asleep; nothing running at all
 *
 * Tapping expands to full-res, which is the "negotiate full-res only when a
 * camera is tapped/expanded" half of NFR-3.
 *
 * Frigate events are shown as a strip beneath the image, which is the "event
 * timeline from Frigate — richer than stock camera cards" flourish in §11½.
 * The strip on the tile is optional (`show_events`); the expanded view always
 * carries the timeline — "on the cameras tab with all the cameras, we dont
 * need to show speech etc. only show that on the LARGE camera view of a
 * single camera".
 */

import { updateTile } from './base.js';
import { applyActivity, cameraLabel } from './camera/activity.js';
import { renderCamera } from './camera/tile.js';

export {
  CAMERA_RETRY_MS,
  NO_PICTURE_FAILURES,
  NO_PICTURE_MS,
  STREAM_HEAL_MS,
} from './camera/timing.js';
export {
  CONTAIN_ABOVE_ASPECT,
  CONTAIN_BELOW_ASPECT,
  COVER_ABOVE_ASPECT,
  COVER_BELOW_ASPECT,
  frameFit,
} from './camera/fit.js';
export { streamFor, whenFirstFrame } from './camera/video.js';
export { activityEscalated, cameraLabel } from './camera/activity.js';
export {
  collapseEvents,
  compareEvents,
  eventRank,
  stripChips,
  wantsEventThumbnails,
} from './camera/events.js';

export default {
  type: 'camera',
  displayName: 'Camera',
  category: 'entity',
  defaultSize: { w: 8, h: 6 },
  minSize: { w: 3, h: 2 },
  supportedDomains: ['camera', 'image'],

  configSchema: [
    { key: 'camera', type: 'select', label: 'Frigate camera', required: true,
      optionsSource: 'frigate.cameras' },
    { key: 'entity_id', type: 'entity', label: 'HA camera entity (optional)',
      domains: ['camera', 'image'] },
    { key: 'name', type: 'text', label: 'Name override' },
    // The tile's strip only. "on the cameras tab with all the cameras, we dont
    // need to show speech etc. only show that on the LARGE camera view of a
    // single camera" — so this switch governs the glance surface and nothing
    // else; the expanded view always shows events, whatever it says.
    { key: 'show_events', type: 'boolean', label: 'Event strip on the tile', default: true },
    // "maybe we dont need to load the person speech things since the screen is
    // small so they take up a ton of room... but maybe just as chips like
    // 'speech' or 'person' no image and then you can click it to see that
    // event, take some load off?" — so the tile's strip can drop its pictures
    // and become text chips. Deliberately no `default`: unset means the panel
    // decides by its own tier (see wantsEventThumbnails), and either explicit
    // answer overrides that. The expanded view always keeps the pictures.
    { key: 'event_thumbnails', type: 'boolean',
      label: 'Event thumbnails on the tile (off = compact text chips)' },
    { key: 'live', type: 'boolean', label: 'Live video (off = snapshots only)',
      default: true },
    // Below this width a tile shows stills and only goes live when expanded.
    //
    // Measured on the panel: three live H.264 streams take the whole dashboard
    // from 60fps to 9. The Pi 5 has no hardware H.264 decoder — it kept HEVC
    // and dropped H.264 — so every frame is decoded in software, and one
    // stream costs as much as three because the page cannot composite faster
    // than the decode. The same three tiles showing stills run at 55fps.
    //
    // A postage-stamp tile does not need 30fps of a driveway. Tap it and it
    // goes live at full quality, which is when motion actually matters.
    { key: 'live_min_width', type: 'number', label: 'Go live above this width (px)',
      default: 640, min: 0, max: 4096 },
    { key: 'expand_on_tap', type: 'boolean', label: 'Tap to expand full quality',
      default: true },
    // Off by default: measured on the kitchen wall, an expanded 3840x2160
    // stream managed 82 frames in 45 seconds — about 1.8fps — because the Pi 5
    // has no H.264 decoder. Only turn this on for a board that genuinely does.
    { key: 'full_stream_on_expand', type: 'boolean',
      label: 'Expanded uses the full-resolution stream (needs hardware decode)',
      default: false },
    // Activity companions (#112): Frigate's HA integration exposes per-camera
    // binary sensors, and a wall of cameras should say which one is worth
    // looking at without being watched.
    { key: 'motion_entity', type: 'entity', label: 'Motion sensor',
      domains: ['binary_sensor'] },
    { key: 'person_entity', type: 'entity', label: 'Person sensor',
      domains: ['binary_sensor'] },
    { key: 'sound_entities', type: 'entity-list', label: 'Sound sensors',
      domains: ['binary_sensor'] },
  ],

  render(ctx) {
    const root = renderCamera(ctx);
    this.update(root, ctx);
    return root;
  },

  update(root, ctx) {
    const refs = root._refs;
    if (!refs) return;
    updateTile(root, refs, ctx);

    // A Frigate camera is not an HA entity, so the shared tile's availability
    // treatment does not apply: with no `entity_id` it would render every
    // camera as unavailable and unlabelled. The camera's own name is the
    // label, and Frigate reachability is reported by the badge instead.
    if (!ctx.config?.entity_id) {
      const label = ctx.config?.name || cameraLabel(ctx.config?.camera) || 'Camera';
      refs.nameNode.textContent = label;
      refs.valueNode.textContent = '';
      root.classList.remove('is-unavailable', 'is-missing');
      root.setAttribute('aria-disabled', 'false');
      root.setAttribute('aria-label', label);
    }

    applyActivity(root, refs.activity, ctx);
  },
};
