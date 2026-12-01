/**
 * "Unlock more with Home Assistant": in a house without Home Assistant, the
 * one place that lists what it would add (the features hidden elsewhere), with
 * the way to connect it. Shown on Home and Features; nothing anywhere else
 * shows the hidden features broken (docs/STANDALONE.md).
 */

import { t } from '../../../src/core/i18n.js';
import { HelpLink } from '../help/HelpSheet';
import { isStandalone, useFeatures } from '../features/useFeatures';
import { Section } from '../Shell';

/** At most this many names in the list; the rest are "and N more". */
const SHOWN = 8;
const TIER_ORDER = ['core', 'recommended', 'optional'];

export function UnlockCard() {
  const catalog = useFeatures();
  if (!catalog || !isStandalone(catalog)) return null;
  // The everyday ones first: alerts and rules before the optional extras.
  const locked = catalog.features.filter((feature) => feature.standalone === 'no')
    .sort((a, b) => TIER_ORDER.indexOf(a.tier) - TIER_ORDER.indexOf(b.tier));
  const limited = catalog.features.filter((feature) => feature.standalone === 'limited');
  if (!locked.length) return null;
  const names = locked.slice(0, SHOWN).map((feature) => feature.name);
  return (
    <Section
      id="unlock-home-assistant"
      className="hda-unlock"
      title={t('admin.solo.unlock.title')}
      hint={t('admin.solo.unlock.hint')}
    >
      <ul className="hda-unlock__list">
        {names.map((name) => <li key={name}>{name}</li>)}
        {locked.length > SHOWN ? <li>{t('admin.solo.unlock.more', { count: locked.length - SHOWN })}</li> : null}
      </ul>
      {limited.length ? (
        <p className="hda-hint m-0">{t('admin.solo.unlock.limited', { list: limited.map((feature) => feature.name).join(', ') })}</p>
      ) : null}
      <div className="hda-actions">
        <a className="hda-btn hda-btn--primary" href="#/settings">{t('admin.solo.unlock.connect')}</a>
        <HelpLink article="without-home-assistant">{t('admin.solo.unlock.help')}</HelpLink>
      </div>
      <p className="hda-hint m-0">{t('admin.solo.unlock.keeps')}</p>
    </Section>
  );
}
