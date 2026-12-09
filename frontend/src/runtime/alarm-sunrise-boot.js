/**
 * The start-up side of the screen's own sunrise before an alarm (#85): the
 * few lines the boot carries. The glow itself (runtime/alarm-sunrise.js) and
 * its styles are fetched on demand, the first time this screen has an alarm
 * that asks for it (core/lazy.js), so a screen with no such alarm never draws
 * it and no screen pays for it at start (NFR-2).
 *
 * Nothing here can reach the ring (runtime/alarm-ring.js): it listens for
 * itself, and a sunrise that fails to load or to build is logged and tried
 * again on the next alarms body. It is a light; the alarm rings without it.
 */

import { getAlarms, onAlarms, ringsOn } from '../core/alarms.js';
import { lazyPart } from '../core/lazy.js';

const sunrisePart = lazyPart('alarm sunrise', () => import('./alarm-sunrise.js'));

/** Whether an alarm that rings on this panel asks for the screen's sunrise. */
export function wantsSunrise(panelId, alarms = getAlarms()) {
  if (!panelId) return false;
  return (alarms?.alarms ?? []).some((alarm) => alarm?.enabled !== false && alarm?.wake?.screen
    && Number(alarm.wake.lead_minutes) > 0 && ringsOn(alarm, panelId));
}

/**
 * Make the sunrise once this panel has an alarm that asks for it.
 *
 * @param {object} options
 * @param {string} options.panelId
 * @param {() => void} [options.wake] brings the glass up, as the ring's does
 * @param {() => boolean} [options.busy] somebody is mid-task: the glow waits
 * @param {{ load: () => Promise<object> }} [options.part] (tests)
 * @returns {() => void} stop asking, and take the glow down
 */
export function wireAlarmSunrise({ panelId, wake, busy, part = sunrisePart }) {
  let pending = false;
  let sunrise = null;
  let stopped = false;
  const ask = (state) => {
    try {
      if (stopped || pending || sunrise || !wantsSunrise(panelId, state)) return;
      pending = true;
      part.load()
        .then((loaded) => {
          if (stopped) return;
          sunrise = loaded.createAlarmSunrise({ panelId, wake, busy });
        })
        .catch((error) => {
          console.warn('homeframe: alarm sunrise unavailable', error);
        })
        .finally(() => {
          pending = false;
        });
    } catch (error) {
      console.warn('homeframe: alarm sunrise unavailable', error);
    }
  };
  const stop = onAlarms(ask);
  // The body a page before this one kept (alarm-ring.js) is already in.
  ask(getAlarms());
  return () => {
    stopped = true;
    stop();
    sunrise?.destroy();
    sunrise = null;
  };
}
