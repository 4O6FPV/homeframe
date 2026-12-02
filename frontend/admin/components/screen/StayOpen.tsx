/**
 * What stays open through a screen's quiet spell (runtime/home-return.js,
 * backend models/stay_open.py): a short list of what a screen opens as a page
 * or sheet, ticked to keep it open while it is in front. A screen follows the
 * house's choice until it picks its own; the house's choice can be set from
 * here too. Calls, camera popups, timers, alarms, the keyboard and a playing
 * video hold the screen off whatever is ticked.
 */

import { useEffect, useState } from 'react';

import { api, type PanelInfo, type StayOpen } from '../../api';
import { Button, Check } from '../ui/ad';
import { t } from '../../../src/core/i18n.js';

/** In the order the house menu lists them (pages/window-menu.js). */
export const STAY_OPEN: StayOpen[] = ['kitchen', 'music-mode', 'music', 'cameras', 'calendar', 'lists', 'timers'];
/** Each feature's name in the admin's catalog. */
const FEATURE_WORDS: Record<StayOpen, string> = {
  kitchen: 'admin.screen.stayOpen.feature.kitchen',
  'music-mode': 'admin.screen.stayOpen.feature.music-mode',
  music: 'admin.screen.stayOpen.feature.music',
  cameras: 'admin.screen.stayOpen.feature.cameras',
  calendar: 'admin.screen.stayOpen.feature.calendar',
  lists: 'admin.screen.stayOpen.feature.lists',
  timers: 'admin.screen.stayOpen.feature.timers',
};

/** The server's default (models/stay_open.py STAY_OPEN_DEFAULT). */
export const STAY_OPEN_DEFAULT: StayOpen[] = ['kitchen', 'music-mode'];

export function StayOpenRow({ panel, onSave, onHouseSaved }: {
  panel: PanelInfo;
  onSave: (patch: Partial<PanelInfo>, said: (next: PanelInfo) => string, before: Partial<PanelInfo>) => Promise<void>;
  /** Told what the house's choice became, in words. */
  onHouseSaved?: (said: string) => void;
}) {
  const [house, setHouse] = useState<StayOpen[] | null>(null);
  useEffect(() => {
    let live = true;
    api.getAppearance()
      .then((body) => { if (live) setHouse(body.home_stay_open ?? STAY_OPEN_DEFAULT); })
      .catch(() => { if (live) setHouse(STAY_OPEN_DEFAULT); });
    return () => { live = false; };
  }, []);

  const own = panel.home_stay_open ?? null;
  const shown = own ?? house ?? STAY_OPEN_DEFAULT;

  const toggle = (feature: StayOpen, on: boolean) => {
    const next = STAY_OPEN.filter((f) => (f === feature ? on : shown.includes(f)));
    void onSave(
      { home_stay_open: next },
      (saved) => t('admin.screen.stayOpen.saved', { name: saved.name }),
      { home_stay_open: own },
    );
  };

  async function makeHouse() {
    const body = await api.getAppearance();
    await api.saveAppearance({ ...body, home_stay_open: shown });
    setHouse(shown);
    onHouseSaved?.(t('admin.screen.stayOpen.houseSaved'));
  }

  return (
    <div className="hda-frow">
      <span className="hda-frow__label">{t('admin.screen.stayOpen.label')}</span>
      <div className="hda-frow__control">
        <div role="group" aria-label={t('admin.screen.stayOpen.label')}>
          {STAY_OPEN.map((feature) => (
            <Check
              key={feature}
              label={t(FEATURE_WORDS[feature])}
              checked={shown.includes(feature)}
              onChange={(event) => toggle(feature, event.target.checked)}
            />
          ))}
        </div>
        <p className="hda-frow__from">
          {own === null ? t('admin.screen.stayOpen.fromHouse') : t('admin.screen.stayOpen.own')}{' '}
          {t('admin.screen.stayOpen.hint')}
        </p>
        <div>
          {own !== null ? (
            <Button
              variant="quiet"
              size="sm"
              onClick={() => void onSave(
                { home_stay_open: null },
                (saved) => t('admin.screen.stayOpen.followsHouse', { name: saved.name }),
                { home_stay_open: own },
              )}
            >
              {t('admin.screen.stayOpen.useHouse')}
            </Button>
          ) : null}
          <Button variant="quiet" size="sm" onClick={() => void makeHouse()}>
            {t('admin.screen.stayOpen.makeHouse')}
          </Button>
        </div>
      </div>
    </div>
  );
}
