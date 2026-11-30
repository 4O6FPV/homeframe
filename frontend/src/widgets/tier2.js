/**
 * Parity widgets — FR-W-8, FR-W-9, FR-W-10, FR-W-12, FR-W-13.
 *
 * The set needed for genuine Lovelace parity. Grouped
 * because each is a modest arrangement over the shared tile; the two that carry
 * real complexity (calendar, camera) live in their own modules.
 *
 * A recurring theme: several of these render data that is *not* in entity
 * state — to-do items, forecasts, filtered entity sets — so they fetch, and
 * therefore have to handle loading, failure, and teardown rather than just
 * reading `ctx.state`.
 *
 * Each widget lives in `widgets/tier2/`, one module per card (or per family of
 * cards that share their scaffolding); this module is the set's front door, so
 * the registry, the admin and the tests keep importing one name from one place.
 */

import { todoWidget } from './tier2/todo.js';
import { weatherWidget } from './tier2/weather.js';
import { trafficWidget } from './tier2/traffic.js';
import { autoListWidget } from './tier2/auto-list.js';
import { gaugeWidget } from './tier2/gauge.js';
import { lockWidget, vacuumWidget } from './tier2/domain.js';
import { fanWidget } from './tier2/fan.js';
import { datetimeWidget, numberWidget, selectWidget, textWidget } from './tier2/inputs.js';
import { binaryChipWidget } from './tier2/binary-chip.js';
import { timerWidget } from './tier2/timer.js';
import { mapWidget } from './tier2/map.js';
import { logbookWidget } from './tier2/logbook.js';

export { openTodoSheet, todoCountText, todoListFace } from './tier2/todo.js';
export { insideReadingValue } from './tier2/weather-values.js';
export { filterEntities } from './tier2/auto-list.js';
export { _arcPath } from './tier2/gauge.js';
export { fanFaceValue, fanSpeedModel, fanStepCall } from './tier2/fan.js';
export { openFanSheet } from './tier2/domain.js';
export { openNumberSheet } from './tier2/inputs.js';
export { openTimerSheet, timerValueText } from './tier2/timer-sheet.js';
export {
  autoListWidget,
  binaryChipWidget,
  datetimeWidget,
  fanWidget,
  gaugeWidget,
  lockWidget,
  logbookWidget,
  mapWidget,
  numberWidget,
  selectWidget,
  textWidget,
  timerWidget,
  todoWidget,
  trafficWidget,
  vacuumWidget,
  weatherWidget,
};

export const tier2Widgets = [
  todoWidget,
  weatherWidget,
  trafficWidget,
  autoListWidget,
  gaugeWidget,
  lockWidget,
  fanWidget,
  vacuumWidget,
  selectWidget,
  numberWidget,
  binaryChipWidget,
  timerWidget,
  mapWidget,
  logbookWidget,
  textWidget,
  datetimeWidget,
];
