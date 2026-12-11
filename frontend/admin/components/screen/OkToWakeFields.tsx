/**
 * The ok-to-wake clock's settings (#136), in a screen's Night and resting
 * form: for a child's room, a moon on the resting screen until the wake
 * time, then a sun. Off until turned on; the fields show only then.
 *
 * The model is `ScreenPolicy.ok_to_wake` (backend models/panel.py); the
 * stages are worked out in backend rules/okwake.py and on the screen itself.
 */

import type { OkToWake } from '../../api';
import { Check, Field, Input, FIELD_FLOW } from '../ui/ad';
import { EntityPicker } from '../EntityPicker';
import { t } from '../../../src/core/i18n.js';

export const OK_TO_WAKE_DEFAULTS: OkToWake = {
  enabled: false,
  weekday_time: '07:00',
  weekend_time: '07:30',
  start: null,
  almost_minutes: 15,
  ok_minutes: 30,
  brightness: 5,
  light: null,
  light_night: 0,
  light_almost: 10,
  light_ok: 40,
};

/** A whole number between `least` and `most`, `fallback` for anything else. */
function within(value: string, least: number, most: number, fallback: number): number {
  const number = Math.round(Number(value));
  if (value.trim() === '' || !Number.isFinite(number)) return fallback;
  return Math.min(most, Math.max(least, number));
}

/** On, with no start of its own and no night on the screen to start with. */
export function okToWakeNeedsStart(value: OkToWake, hasNight: boolean): boolean {
  return value.enabled && !value.start && !hasNight;
}

export function OkToWakeFields({
  value,
  onChange,
  hasNight,
  nightBrightness,
}: {
  value: OkToWake;
  onChange: (next: OkToWake) => void;
  /** The screen has a night window to start the night picture with. */
  hasNight: boolean;
  nightBrightness: number;
}) {
  const set = (patch: Partial<OkToWake>) => onChange({ ...value, ...patch });
  const percent = (key: 'light_night' | 'light_almost' | 'light_ok', label: string, hint?: string) => (
    <Field label={label} hint={hint}>
      <Input
        type="number"
        min={0}
        max={100}
        value={value[key]}
        onChange={(e) => set({ [key]: within(e.target.value, 0, 100, 0) })}
      />
    </Field>
  );
  return (
    <div className={FIELD_FLOW} data-testid="ok-to-wake">
      <Field label={t('admin.screen.okWake.label')} hint={t('admin.screen.okWake.hint')} as="div">
        <Check
          label={t('admin.screen.okWake.on')}
          checked={value.enabled}
          onChange={(e) => set({ enabled: e.target.checked })}
        />
      </Field>
      {value.enabled ? (
        <>
          <div className="hda-fields hda-fields--pair flex-[0_1_20rem]">
            <Field label={t('admin.screen.okWake.weekday')}>
              <Input
                type="time"
                value={value.weekday_time}
                onChange={(e) => set({ weekday_time: e.target.value || OK_TO_WAKE_DEFAULTS.weekday_time })}
              />
            </Field>
            <Field label={t('admin.screen.okWake.weekend')}>
              <Input
                type="time"
                value={value.weekend_time}
                onChange={(e) => set({ weekend_time: e.target.value || OK_TO_WAKE_DEFAULTS.weekend_time })}
              />
            </Field>
          </div>
          <Field
            label={t('admin.screen.okWake.start')}
            hint={t('admin.screen.okWake.startHint')}
            error={okToWakeNeedsStart(value, hasNight) ? t('admin.screen.okWake.startNeeded') : undefined}
          >
            <Input type="time" value={value.start ?? ''} onChange={(e) => set({ start: e.target.value || null })} />
          </Field>
          <div className="hda-fields hda-fields--pair flex-[0_1_20rem]">
            <Field label={t('admin.screen.okWake.almost')} hint={t('admin.screen.okWake.almostHint')}>
              <Input
                type="number"
                min={0}
                max={60}
                value={value.almost_minutes}
                onChange={(e) => set({ almost_minutes: within(e.target.value, 0, 60, 0) })}
              />
            </Field>
            <Field label={t('admin.screen.okWake.okMinutes')}>
              <Input
                type="number"
                min={5}
                max={240}
                value={value.ok_minutes}
                onChange={(e) => set({ ok_minutes: within(e.target.value, 5, 240, 30) })}
              />
            </Field>
          </div>
          <Field
            label={t('admin.screen.okWake.brightness')}
            hint={t('admin.screen.okWake.brightnessHint', { percent: nightBrightness })}
          >
            <Input
              type="number"
              min={1}
              max={100}
              value={value.brightness}
              onChange={(e) => set({ brightness: within(e.target.value, 1, 100, 5) })}
            />
          </Field>
          <Field label={t('admin.screen.okWake.light')} hint={t('admin.screen.okWake.lightHint')} as="div">
            <EntityPicker
              label={t('admin.screen.okWake.lightPicker')}
              domains={['light']}
              value={value.light || null}
              onChange={(id) => set({ light: id ?? null })}
            />
          </Field>
          {value.light ? (
            <div className="hda-fields hda-fields--pair flex-[0_1_30rem]">
              {percent('light_night', t('admin.screen.okWake.lightNight'), t('admin.screen.okWake.lightZero'))}
              {percent('light_almost', t('admin.screen.okWake.lightAlmost'))}
              {percent('light_ok', t('admin.screen.okWake.lightOk'))}
            </div>
          ) : null}
        </>
      ) : null}
    </div>
  );
}
