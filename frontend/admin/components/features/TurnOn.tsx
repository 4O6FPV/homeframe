/**
 * Turning a feature on walks through only what it still needs (ADMIN-UX-PLAN
 * §16.2), with the same connection forms as Settings → Connections embedded
 * (connectionFor.tsx), or the help article where the thing is set up in Home
 * Assistant. It finishes on the feature working and where to try it.
 */

import { useState } from 'react';

import type { FeatureInfo } from '../../api/features';
import { HelpLink } from '../help/HelpSheet';
import { Button } from '../ui/ad';
import { CONNECTION_FOR } from './connectionFor';
import { DependencyState, inSentence } from './DependencyBadge';
import { featureById, refreshFeatures, useFeatures } from './useFeatures';
import { t } from '../../../src/core/i18n.js';

export function TurnOn({ feature, onClose }: { feature: FeatureInfo; onClose: () => void }) {
  const catalog = useFeatures();
  // The catalog as it is now: a save below re-reads it, and the steps follow.
  const now = featureById(catalog, feature.id) ?? feature;
  const [checking, setChecking] = useState(false);
  const steps = now.needs.filter((need) => need.required && !need.satisfied);
  const ready = steps.length === 0;

  return (
    <section className="hda-walk" aria-labelledby={`walk-${feature.id}`}>
      <h3 id={`walk-${feature.id}`}>{ready ? `${now.name} is ready` : `Set up what ${now.name} needs`}</h3>
      {ready ? (
        <p className="hda-walk__done">
          {now.name} is on and has what it needs.{now.where ? ` Try it: ${now.where}.` : ''}
        </p>
      ) : (
        <ol className="hda-walk__steps">
          {steps.map((need) => {
            const dep = need.dependency;
            const form = CONNECTION_FOR[dep.id];
            return (
              <li key={need.ids.join('|')} className="hda-walk__step">
                <header>
                  <span>{dep.name}</span>
                  <DependencyState dep={dep} />
                </header>
                <p className="m-0 text-sm text-ink-2">{need.explanation || dep.what_it_is}</p>
                {form ? <form.Form /> : (
                  <p className="m-0 text-sm">
                    This is set up in Home Assistant, not here.{' '}
                    {need.help ? <HelpLink article={need.help}>{t('admin.features.howToSetUp', { what: inSentence(dep) })}</HelpLink> : null}
                  </p>
                )}
              </li>
            );
          })}
        </ol>
      )}
      <div className="hda-row flex-wrap gap-sm">
        {!ready ? (
          <Button
            state={checking ? 'loading' : 'idle'}
            onClick={async () => {
              setChecking(true);
              await refreshFeatures();
              setChecking(false);
            }}
          >
            {checking ? 'Checking…' : 'Check again'}
          </Button>
        ) : null}
        <Button variant={ready ? 'primary' : 'quiet'} onClick={onClose}>{ready ? 'Done' : 'Finish later'}</Button>
      </div>
    </section>
  );
}
