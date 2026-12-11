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
 *
 * And what the Pi did about it by itself (#189): before the kiosk starts, a
 * touchscreen sending touches nobody made is kept from it (they stopped the
 * screen from starting at all), and so is all touch after three stops in a
 * row. Said here with what brings touch back. "Ignore touch" reaches the same
 * place: said once it has, and until then that it will at the next start.
 *
 * And a backlight that did not answer (#189): on some displays a write to the
 * backlight times out and upsets the touchscreen until the power is cut. The
 * agent leaves such a backlight alone; said here, with the one thing to do.
 *
 * And who decides about the backlight (#189), for a screen with the Pi's
 * agent: automatic, "leave it alone" (Homeframe never switches or dims it and
 * the screen rests on a black page) or "control it" (whatever happened
 * before). The agent hears it within a report and says which setting it works
 * from; until the two agree, the row says the screen has not confirmed.
 *
 * And Monitor standby (#246), for a screen whose monitor answers over its
 * cable: off by default, the agent also asks the monitor itself to sleep and
 * to wake (DDC/CI power mode) when the screen switches off and on. With more
 * than one monitor, or with standby on, each monitor is listed with what the
 * agent says of it, so the one that stopped answering has a name.
 */

import { api, type BacklightControl, type PanelInfo } from '../../api';
import { isolate } from '../../../src/core/format.js';
import { t } from '../../../src/core/i18n.js';
import { Segmented, Status, StatusWord, Switch } from '../ui/ad';
import { useAction } from '../action';

export function IgnoreTouch({ panel, onChanged }: { panel: PanelInfo; onChanged: () => void }) {
  const { status, run, busy } = useAction();
  const backlight: BacklightControl = panel.backlight_control ?? 'auto';
  // A Pi or a mini PC with Homeframe's agent: a tablet's backlight is its own.
  const hasBacklightRow = panel.kind === 'agent' && panel.platform !== 'android' && panel.platform !== 'ios';
  const confirmed = panel.health?.backlight_mode;
  // An HDMI or DisplayPort monitor: whether its brightness goes over the cable (#59).
  const ddc = panel.health?.ddc;
  const monitors = backlight === 'leave' ? [] : panel.health?.ddc_monitors ?? [];
  const listMonitors = monitors.length > 1 || monitors.some((one) => one.power);
  const standby = Boolean(panel.ddc_power);
  // Offered where a monitor answers over its cable, and always where it is
  // on, so it can be turned off.
  const hasStandbyRow = hasBacklightRow && backlight !== 'leave'
    && (standby || ddc === 'ok' || ddc === 'unanswered');
  const faults = panel.health?.touch_faults ?? [];
  const stream = faults.includes('stream');
  const off = faults.includes('off_screen');
  const rate = panel.health?.touch_downs_per_s;
  const ignored = Boolean(panel.ignore_touch);
  const pc = panel.platform === 'pc' ? '.pc' : '';
  // `null`: no guard on this screen (an older agent, a Pi on its own desktop).
  const blocked = panel.health?.touch_blocked;
  const taken = (blocked ?? []).filter((why) => why !== 'asked');
  const below = Array.isArray(blocked) && ignored
    ? t(blocked.includes('asked') ? 'admin.touch.blocked.asked' : 'admin.touch.blocked.pending')
    : null;

  const flip = (next: boolean) => {
    void run(t('admin.touch.saving'), async () => {
      const saved = await api.updatePanel(panel.id, { ignore_touch: next }, panel.revision);
      onChanged();
      return t(saved.ignore_touch ? 'admin.touch.saved.on' : 'admin.touch.saved.off', { name: isolate(saved.name) });
    });
  };

  const choose = (next: BacklightControl) => {
    if (next === backlight || busy) return;
    void run(t('admin.touch.saving'), async () => {
      const saved = await api.updatePanel(panel.id, { backlight_control: next }, panel.revision);
      onChanged();
      return t('admin.touch.backlight.saved', { name: isolate(saved.name) });
    });
  };

  const flipStandby = (next: boolean) => {
    void run(t('admin.touch.saving'), async () => {
      const saved = await api.updatePanel(panel.id, { ddc_power: next }, panel.revision);
      onChanged();
      return t(saved.ddc_power ? 'admin.touch.standby.saved.on' : 'admin.touch.standby.saved.off', { name: isolate(saved.name) });
    });
  };

  const screens = panel.platform === 'android' || panel.platform === 'ios' ? null : panel.health?.touchscreens;

  return (
    <div className="hda-stack" data-touch="">
      {Array.isArray(screens) ? (
        <div className="grid gap-2xs" data-touchscreens={screens.length}>
          <p className="m-0"><strong>{t('admin.touch.list.title')}</strong></p>
          {screens.length === 0 ? (
            <p className="hda-dim m-0 max-w-(--measure)">{t('admin.touch.list.none')}</p>
          ) : (
            <ul className="m-0 grid gap-2xs pl-0 list-none">
              {screens.map((one) => (
                <li key={one.name} className="hda-dim max-w-(--measure)" data-touchscreen={one.link}
                  data-blocked={one.blocked ?? undefined}>
                  <span dir="auto">{isolate(one.name)}</span>
                  {'. '}{t(`admin.touch.list.link.${one.link}`)}{'. '}
                  {t(one.watched ? 'admin.touch.list.watched' : 'admin.touch.list.unwatched')}{' '}
                  {one.blocked ? t(`admin.touch.list.blocked.${one.blocked}`) : t('admin.touch.list.ok')}
                </li>
              ))}
            </ul>
          )}
        </div>
      ) : null}
      {panel.health?.backlight_unanswered ? (
        <div className="grid gap-2xs" data-backlight-unanswered="">
          <p className="m-0">
            <StatusWord tone="warn">{t('admin.touch.backlight.title')}</StatusWord>
          </p>
          <p className="hda-dim m-0 max-w-(--measure)">{t('admin.touch.backlight.why')}</p>
          <p className="hda-dim m-0 max-w-(--measure)">{t('admin.touch.backlight.unplug')}</p>
          {hasBacklightRow ? (
            <p className="hda-dim m-0 max-w-(--measure)">{t('admin.touch.backlight.override')}</p>
          ) : null}
        </div>
      ) : null}
      {taken.length > 0 ? (
        <div className="grid gap-2xs" data-touch-blocked={taken.join(' ')}>
          <p className="m-0">
            <StatusWord tone="warn">{t('admin.touch.blocked.title')}</StatusWord>
          </p>
          <p className="hda-dim m-0 max-w-(--measure)">
            {taken.includes('stream') ? `${t('admin.touch.blocked.stream')} ` : ''}
            {!taken.includes('stream') && taken.includes('off_screen') ? `${t('admin.touch.blocked.offScreen')} ` : ''}
            {taken.includes('crash_loop') ? `${t('admin.touch.blocked.crashLoop')} ` : ''}
            {t('admin.touch.blocked.now')}
          </p>
          <p className="hda-dim m-0 max-w-(--measure)">{t(`admin.touch.blocked.check${pc}`)}</p>
          {panel.health?.touch_blocked_device ? (
            <p className="hda-dim m-0" dir="auto">
              {t('admin.touch.fault.device', { device: isolate(panel.health.touch_blocked_device) })}
            </p>
          ) : null}
        </div>
      ) : null}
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
          {below ? <p className="hda-frow__from" data-touch-below="">{below}</p> : null}
          <Status status={status} />
        </div>
      </div>
      {hasBacklightRow ? (
        <div className="hda-frow" data-backlight-control={backlight}>
          <span className="hda-frow__label">{t('admin.touch.backlight.label')}</span>
          <div className="hda-frow__control">
            <Segmented<BacklightControl>
              value={backlight}
              label={t('admin.touch.backlight.choice')}
              onChange={choose}
              options={[
                { value: 'auto', label: t('admin.touch.backlight.auto') },
                { value: 'leave', label: t('admin.touch.backlight.leave') },
                { value: 'control', label: t('admin.touch.backlight.control') },
              ]}
            />
            <p className="hda-frow__from">{t(`admin.touch.backlight.hint.${backlight}`)}</p>
            <p className="hda-frow__from">{t('admin.touch.backlight.after')}</p>
            {ddc && backlight !== 'leave' ? (
              <p className="hda-frow__from" data-monitor-ddc={ddc}>
                {ddc === 'unanswered' ? (
                  <>
                    <StatusWord tone="warn">{t('admin.touch.backlight.ddc.unansweredTitle')}</StatusWord>{' '}
                  </>
                ) : null}
                {t(`admin.touch.backlight.ddc.${ddc}`)}
              </p>
            ) : null}
            {listMonitors ? (
              <ul className="m-0 grid gap-2xs pl-0 list-none" data-ddc-monitors={monitors.length}>
                {monitors.map((one) => (
                  <li key={one.bus} className="hda-frow__from" data-ddc-monitor={one.status}
                    data-ddc-power={one.power ?? undefined}>
                    <span dir="auto">
                      {isolate([one.connector, one.name].filter(Boolean).join(' ')
                        || t('admin.touch.monitors.unnamed', { bus: one.bus }))}
                    </span>
                    {'. '}
                    {one.status === 'unanswered' ? (
                      <StatusWord tone="warn">{t('admin.touch.monitors.status.unanswered')}</StatusWord>
                    ) : t('admin.touch.monitors.status.ok')}
                    {one.power ? ` ${t(`admin.touch.standby.power.${one.power}`)}` : ''}
                  </li>
                ))}
              </ul>
            ) : null}
            {backlight !== (confirmed ?? 'auto') ? (
              <p className="hda-frow__from" data-backlight-pending="">{t('admin.touch.backlight.pending')}</p>
            ) : null}
          </div>
        </div>
      ) : null}
      {hasStandbyRow ? (
        <div className="hda-frow" data-ddc-standby={standby ? 'on' : 'off'}>
          <span className="hda-frow__label">{t('admin.touch.standby.label')}</span>
          <div className="hda-frow__control">
            <Switch checked={standby} disabled={busy} label={t('admin.touch.standby.switch')} onChange={flipStandby} />
            <p className="hda-frow__from">{t('admin.touch.standby.hint')}</p>
            <p className="hda-frow__from">{t('admin.touch.standby.try')}</p>
          </div>
        </div>
      ) : null}
    </div>
  );
}
