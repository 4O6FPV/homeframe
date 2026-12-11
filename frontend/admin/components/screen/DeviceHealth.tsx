/**
 * A screen's disk and clock on its Device tab: room left on its disk, and how
 * far its clock is from the server's, each with what to do once it is off.
 * The thresholds are lib/screenHealth.ts's, so this and the Screens list's
 * row say the same thing.
 *
 * Nothing is shown for a fact the screen has not reported (an older agent, a
 * page that has not measured its clock yet).
 */

import type { PanelInfo } from '../../api';
import { capitalise } from '../../lib/utils';
import { clockSkew, clockTone, clockWords, diskFree, diskLow, freeSpaceWords } from '../../lib/screenHealth';
import { StatusWord } from '../ui/ad';
import { t } from '../../../src/core/i18n.js';

/** A Raspberry Pi with the Homeframe agent, as against a tablet or a plain browser. */
function isPi(panel: PanelInfo): boolean {
  return (panel.kind ?? 'agent') === 'agent' && panel.platform !== 'android' && panel.platform !== 'ios';
}

export function DeviceHealth({ panel }: { panel: PanelInfo }) {
  const free = diskFree(panel);
  const skew = clockSkew(panel);
  if (free === null && skew === null) return null;
  const low = diskLow(free);
  const clock = clockTone(skew);
  const pi = isPi(panel);
  return (
    <div className="hda-stack" data-device-health="">
      <dl className="hda-facts">
        {free !== null ? (
          <>
            <dt>Storage</dt>
            <dd data-health="disk">
              {low ? <StatusWord tone="warn">{t('admin.deviceHealth.almostFull', { free: freeSpaceWords(free) })}</StatusWord> : capitalise(freeSpaceWords(free))}
            </dd>
          </>
        ) : null}
        {skew !== null ? (
          <>
            <dt>Clock</dt>
            <dd data-health="clock">
              {clock === 'warn' ? <StatusWord tone="warn">{capitalise(clockWords(skew))}</StatusWord> : capitalise(clockWords(skew))}
            </dd>
          </>
        ) : null}
      </dl>
      {low ? (
        <p className="hda-dim m-0" data-health-tip="disk">
          {pi
            ? 'The screen’s storage is almost full, so it may stop saving its settings or showing the board. '
              + 'Homeframe already keeps its own logs to a fixed size, so the card may be too small or worn out: '
              + 're-flash it with the Homeframe image, or use a larger card.'
            : 'The device’s storage is almost full, so it may stop saving its settings or showing the board. '
              + 'Free up some space on it.'}
        </p>
      ) : null}
      {clock ? (
        <p className="hda-dim m-0" data-health-tip="clock">
          {pi
            ? 'The screen’s clock is off, so times and schedules on it may look wrong. '
              + 'It sets its time from the internet: check that it can reach the internet, '
              + 'then unplug it and plug it back in.'
            : 'The device’s clock is off, so times and schedules on it may look wrong. '
              + 'Check that its date and time are set automatically in its settings.'}
        </p>
      ) : null}
    </div>
  );
}
