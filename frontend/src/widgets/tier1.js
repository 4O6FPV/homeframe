/**
 * Remaining Tier-1 widgets — FR-W-2.
 *
 * Toggle, Sensor, Button, Cover (drag position), Thermostat.
 * These are grouped because each is a thin arrangement over the shared tile
 * and the domain controls both this file and more-info already use.
 *
 * Media moved to `widgets/media.js` (C2-core); the forward below keeps its
 * importers working until batch 1b.
 *
 * Light and Camera live in their own modules: drag-to-dim and the WebRTC/MSE
 * transport ladder both carry enough complexity to deserve the separation.
 *
 * Each widget lives in `widgets/tier1/`, one module per card (the thermostat's
 * dial parts and mode strip in their own); this module is the set's front
 * door, so the registry, the admin and the tests keep importing from one place.
 */

import { toggleWidget } from './tier1/toggle.js';
import { sensorWidget } from './tier1/sensor.js';
import { buttonWidget } from './tier1/button.js';
import { coverWidget } from './tier1/cover.js';
import { thermostatWidget } from './tier1/thermostat.js';
import { mediaWidget } from './media.js';

// --- media, moved out ------------------------------------------------------
//
// `widgets/media.js` is the file now. These names stay exported here because
// their importers are files this lane may not touch:
//
//   mediaWidget     tier1Widgets below, registered by src/runtime/index.js:70
//                   and admin/widgets.ts:51; found by type at harness.html:29,
//                   e2e/fixtures/short-cards.mjs:30; spread into the lists at
//                   contract.test.js:42 and :210, generator.parity.test.js:46,
//                   v2fill.test.js:174
//   activePlayerOf, supportsPower, parseApps
//                   nothing after this commit; kept because a pure move may
//                   not shrink the surface it moved
//
// Batch 1a deleted `speakersIn` outright — the sheet derives its own rooms
// from `core/playing.js`'s `speakersFor` now, so nothing forwards it and
// runtime/index.js imports `tier1Widgets` alone. 1b registers `mediaWidget`
// directly and deletes `activePlayerOf`, `parseApps` and `supportsPower`
// along with the tile's own transport (D3).
export { activePlayerOf, parseApps, supportsPower } from './media.js';
export { mediaWidget };

export { buttonWidget, coverWidget, sensorWidget, thermostatWidget, toggleWidget };
export { secondaryText } from './tier1/sensor.js';
export {
  attachRingDrag,
  climateStep,
  repeatButton,
  REPEAT_DELAY_MS,
  REPEAT_INTERVAL_MS,
} from './tier1/thermostat-dial.js';
export { applyModeLabels } from './tier1/thermostat-modes.js';

// --- helpers ---------------------------------------------------------------

export const tier1Widgets = [
  toggleWidget,
  sensorWidget,
  buttonWidget,
  coverWidget,
  thermostatWidget,
  mediaWidget,
];
