/**
 * What a feature needs, said where it matters (ADMIN-UX-PLAN §16.2): one
 * component for every page.
 *
 * - `DependencyState` is the status word with its dot: Working, Set up,
 *   Found, not set up, Not working, Not found.
 * - `NeedLine` is one line of "What you need": the dependency, its state,
 *   the registry's plain sentence and its help article.
 * - `DependencyBadge feature="music_mode"` goes at the top of a feature's own
 *   settings: silent when the feature is ready, otherwise the first thing it
 *   is missing, in one sentence, with the article. Never an error, never
 *   silent about a missing need.
 */

import type { DependencyState as DepState, FeatureNeed } from '../../api/features';
import { HelpLink } from '../help/HelpSheet';
import { Note } from '../ui/ad';
import { featureById, useFeatures } from './useFeatures';
import { t } from '../../../src/core/i18n.js';

const WORDS: Record<DepState['state'], { word: string; tone: 'ok' | 'idle' | 'warn' | 'alert' }> = {
  working: { word: 'Working', tone: 'ok' },
  configured: { word: 'Set up', tone: 'ok' },
  found: { word: 'Found, not set up', tone: 'warn' },
  not_working: { word: 'Not working', tone: 'alert' },
  missing: { word: 'Not found', tone: 'idle' },
};

/** The next stage could not be told from here: say so rather than "Not found"
 * or "not set up" (an HTTPS proxy is invisible to a page opened at home). */
const UNCHECKED = { word: 'Not checked', tone: 'idle' as const };

/** Not set up, and nothing can tell whether the house has it: no "Found". */
const NOT_SET_UP = { word: 'Not set up', tone: 'idle' as const };

function wordOf(dep: Pick<DepState, 'state' | 'checked' | 'presence_known'>) {
  if (dep.state === 'found' && dep.presence_known === false) return NOT_SET_UP;
  return !dep.checked && (dep.state === 'missing' || dep.state === 'found') ? UNCHECKED : WORDS[dep.state];
}

/** A dependency's name inside a sentence ("How to set up a smart plug"). */
export function inSentence(dep: Pick<DepState, 'name' | 'name_in_sentence'>): string {
  return dep.name_in_sentence || dep.name;
}

export function stateWord(dep: Pick<DepState, 'state' | 'checked' | 'presence_known'>): string {
  return wordOf(dep).word;
}

/** `quiet`: an optional extra the house does not use is a fact, not a warning. */
export function DependencyState({ dep, quiet = false }: { dep: DepState; quiet?: boolean }) {
  const { word, tone: own } = wordOf(dep);
  const tone = quiet && own !== 'ok' ? 'idle' : own;
  return (
    <span className={`hda-depstate hda-depstate--${tone}`} title={dep.checked ? undefined : 'Homeframe cannot check this one from here.'}>
      {word}
    </span>
  );
}

export function NeedLine({ need }: { need: FeatureNeed }) {
  const dep = need.dependency;
  return (
    <li className="hda-need" data-satisfied={need.satisfied ? '' : undefined}>
      <div className="hda-need__head">
        <strong>{need.ids.length > 1 ? `${dep.name} (or another that does the same)` : dep.name}</strong>
        <DependencyState dep={dep} quiet={!need.required && !need.satisfied} />
        {!need.required ? <span className="hda-need__optional">Optional</span> : null}
      </div>
      <p className="hda-need__text">
        {need.satisfied ? (need.adds || dep.why) : (need.explanation || dep.what_it_is)}
        {dep.message && !need.satisfied ? ` ${dep.message}` : ''}
      </p>
      {need.help ? <HelpLink article={need.help}>{t('admin.features.howToSetUp', { what: inSentence(dep) })}</HelpLink> : null}
    </li>
  );
}

/** At the top of a feature's settings: what stops it, if anything. */
export function DependencyBadge({ feature }: { feature: string }) {
  const catalog = useFeatures();
  const info = featureById(catalog, feature);
  if (!info || info.state === 'ready') return null;
  // Only what it needs: an optional extra is listed on the Features page, not
  // announced at the top of the feature's settings.
  const missing = info.needs.find((need) => need.required && !need.satisfied);
  const sentence = info.problem?.message
    || missing?.explanation
    || (missing ? `${info.name} needs ${inSentence(missing.dependency)}.` : '');
  if (!sentence) return null;
  const article = info.problem?.help || missing?.help || info.help;
  return (
    <Note tone={info.state === 'problem' ? 'alert' : 'default'}>
      <span data-dependency-badge="">
        {sentence}{' '}
        {article ? <HelpLink article={article}>{missing ? `About ${missing.dependency.name}` : 'Learn more'}</HelpLink> : null}
      </span>
    </Note>
  );
}
