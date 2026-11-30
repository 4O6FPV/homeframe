/**
 * A page that belongs to a feature: shown while the feature is on; while it
 * is off, one sentence that says so and the switch to turn it on, never a
 * page of dead controls (ADMIN-UX-PLAN §16.2). The nav has already dropped
 * the tab; this is for somebody arriving by an old link or a bookmark.
 */

import { useState } from 'react';

import { api, ApiError } from '../../api';
import { Button, EmptyState, Status } from '../ui/ad';
import { isBeta } from './BetaBadge';
import { featureById, isOn, refreshFeatures, useFeatures } from './useFeatures';

export function FeatureGate({ feature, children }: { feature: string; children: React.ReactNode }) {
  const catalog = useFeatures();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (isOn(catalog, feature)) return <>{children}</>;
  const info = featureById(catalog, feature)!;
  return (
    <EmptyState
      title={`${info.name} is off`}
      action={(
        <Button
          variant="primary"
          state={busy ? 'loading' : 'idle'}
          onClick={async () => {
            setBusy(true);
            try {
              await api.switchFeature(feature, true);
              await refreshFeatures();
            } catch (cause) {
              setError((cause as ApiError).message);
            } finally {
              setBusy(false);
            }
          }}
        >
          {busy ? 'Turning on…' : `Turn on ${info.name}`}
        </Button>
      )}
    >
      {info.summary} <a href={`#/features/${info.id}`}>What it needs</a>
      {/* Inside the empty state's one line (a <p>), so a span, not the row's note. */}
      {isBeta(info) ? <span> <strong>Beta.</strong> {info.maturity_note}</span> : null}
      {error ? <Status status={{ tone: 'error', message: error }} /> : null}
    </EmptyState>
  );
}
