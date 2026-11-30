/**
 * The "Beta" badge: a feature that is built and tested but has not yet run
 * on a real device (registry `maturity: beta`, docs/FEATURES.md "What beta
 * means"). The badge is a word, never a colour alone, and a button: pressing
 * it (or Enter/Space on it) shows the registry's plain-language note, which
 * says what is new, what to expect and how to report.
 */

import type { FeatureInfo } from '../../api/features';

type Maturing = Pick<FeatureInfo, 'id' | 'maturity' | 'maturity_note'>;

export function isBeta(feature: Maturing): boolean {
  return feature.maturity === 'beta' && Boolean(feature.maturity_note);
}

export function betaNoteId(feature: Maturing): string {
  return `feature-${feature.id}-beta`;
}

export function BetaBadge({ feature, open, onToggle }: { feature: Maturing; open: boolean; onToggle: () => void }) {
  if (!isBeta(feature)) return null;
  return (
    <button
      type="button"
      className="hda-beta"
      aria-expanded={open}
      aria-controls={betaNoteId(feature)}
      onClick={onToggle}
    >
      <span className="hda-beta__pill">Beta</span><span className="hda-sr-only"> (what this means)</span>
    </button>
  );
}

/** In the page while closed (`hidden`), so the badge's aria-controls always names it. */
export function BetaNote({ feature, open = true }: { feature: Maturing; open?: boolean }) {
  if (!isBeta(feature)) return null;
  return (
    <p className="hda-beta-note" id={betaNoteId(feature)} hidden={!open}>
      <strong>Beta.</strong> {feature.maturity_note}
    </p>
  );
}
