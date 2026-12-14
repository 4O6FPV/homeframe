/**
 * A screen's Audio page (#128): everything about what it plays and how loud,
 * in one place. The settings are the ones that lived apart on the Device
 * console and the Overview, with no new endpoint: its speaker (and ducking),
 * its volume levels, how intercom calls and message chimes behave, and a
 * summary of its quiet hours (the night window, which is edited on Overview).
 */

import { t } from '../../../src/core/i18n.js';
import type { PanelInfo } from '../../api';
import { IntercomEditor, MessageChimeEditor, SoundLevelsEditor, SpeakerEditor } from '../PanelConsole';

/** Where a screen's sounds come out, as `messages/chime.py` places them. */
export function playsOn(panel: PanelInfo): 'tablet' | 'itself' | 'room' {
  if (panel.platform === 'android') return 'tablet';
  return (panel.kind ?? 'agent') === 'agent' ? 'itself' : 'room';
}

/** Its quiet hours in a sentence: the night window, or that there is none. */
export function quietLine(panel: PanelInfo): string {
  const { night_start: start, night_end: end } = panel.screen ?? { night_start: null, night_end: null };
  return start && end ? t('admin.audio.quiet.window', { start, end }) : t('admin.audio.quiet.none');
}

export function ScreenAudio({ panel }: { panel: PanelInfo }) {
  const tablet = panel.platform === 'android';
  return (
    <>
      <h2 className="hda-sr-only">{t('admin.audio.title')}</h2>
      <section className="flex flex-col gap-xs" aria-label={t('admin.audio.playsOn')}>
        <h3 className="m-0 text-sm">{t('admin.audio.playsOn')}</h3>
        <p className="m-0 text-xs">{t(`admin.audio.playsOn.${playsOn(panel)}`)}</p>
      </section>
      {tablet && <SpeakerEditor panel={panel} />}
      {panel.platform === 'ios' && panel.use !== 'personal' && <SpeakerEditor panel={panel} ios />}
      {tablet ? <SoundLevelsEditor panel={panel} /> : (
        <section className="flex flex-col gap-xs" aria-label={t('admin.audio.levels')}>
          <h3 className="m-0 text-sm">{t('admin.audio.levels')}</h3>
          <p className="m-0 text-xs">{t('admin.audio.levels.house')}</p>
        </section>
      )}
      <section className="flex flex-col gap-xs" aria-label={t('admin.audio.quiet')}>
        <h3 className="m-0 text-sm">{t('admin.audio.quiet')}</h3>
        <p className="m-0 text-xs">{quietLine(panel)} {t('admin.audio.quiet.rule')}</p>
        <p className="m-0 text-xs">
          <a href={`#/screens/panel/${encodeURIComponent(panel.id)}`}>{t('admin.audio.quiet.change')}</a>
        </p>
      </section>
      {tablet && <IntercomEditor panel={panel} />}
      {panel.use !== 'personal' && <MessageChimeEditor panel={panel} />}
    </>
  );
}
