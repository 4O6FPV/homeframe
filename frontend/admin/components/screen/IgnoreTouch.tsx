/**
 * A screen's touch, on its Device tab (#222): what its touch panel is doing
 * wrong when the Pi's agent says so (touches nobody made, positions off the
 * screen), in plain words with what to check, and the switch that makes the
 * screen ignore touch so a broken panel can still be a display.
 *
 * The switch is there for every screen that shows Homeframe's page; the
 * explanation only once the agent has found a fault. The agent judges touch
 * on every Linux screen it runs on: a mini PC (`platform` "pc") gets its own
 * cause and what-to-check, since ribbon cables and config.txt are a Pi's.
 */

import { api, type PanelInfo } from '../../api';
import { isolate } from '../../../src/core/format.js';
import { t } from '../../../src/core/i18n.js';
import { Status, StatusWord, Switch } from '../ui/ad';
import { useAction } from '../action';

export function IgnoreTouch({ panel, onChanged }: { panel: PanelInfo; onChanged: () => void }) {
  const { status, run, busy } = useAction();
  const faults = panel.health?.touch_faults ?? [];
  const stream = faults.includes('stream');
  const off = faults.includes('off_screen');
  const rate = panel.health?.touch_downs_per_s;
  const ignored = Boolean(panel.ignore_touch);
  const pc = panel.platform === 'pc' ? '.pc' : '';

  const flip = (next: boolean) => {
    void run(t('admin.touch.saving'), async () => {
      const saved = await api.updatePanel(panel.id, { ignore_touch: next }, panel.revision);
      onChanged();
      return t(saved.ignore_touch ? 'admin.touch.saved.on' : 'admin.touch.saved.off', { name: isolate(saved.name) });
    });
  };

  return (
    <div className="hda-stack" data-touch="">
      {stream || off ? (
        <div className="grid gap-2xs" data-touch-fault={faults.join(' ')}>
          <p className="m-0">
            <StatusWord tone="warn">
              {t(stream ? 'admin.touch.fault.title' : 'admin.touch.fault.title.offScreen')}
            </StatusWord>
          </p>
          <p className="hda-dim m-0 max-w-(--measure)">
            {stream
              ? `${typeof rate === 'number' && rate >= 1
                ? t('admin.touch.fault.stream.rate', { rate: Math.round(rate) })
                : t('admin.touch.fault.stream')} `
              : ''}
            {off ? `${t('admin.touch.fault.offScreen')} ` : ''}
            {t(`admin.touch.fault.cause${pc}`)}
          </p>
          <p className="hda-dim m-0 max-w-(--measure)">
            {t(`admin.touch.fault.check${pc}`)}{' '}
            {t(ignored ? 'admin.touch.fault.ignored' : 'admin.touch.fault.offer')}
          </p>
          {panel.health?.touch_device ? (
            <p className="hda-dim m-0" dir="auto">
              {t('admin.touch.fault.device', { device: isolate(panel.health.touch_device) })}
            </p>
          ) : null}
        </div>
      ) : null}
      <div className="hda-frow">
        <span className="hda-frow__label">{t('admin.touch.label')}</span>
        <div className="hda-frow__control">
          <Switch checked={ignored} disabled={busy} label={t('admin.touch.switch')} onChange={flip} />
          <p className="hda-frow__from">{t('admin.touch.hint')}</p>
          <Status status={status} />
        </div>
      </div>
    </div>
  );
}
