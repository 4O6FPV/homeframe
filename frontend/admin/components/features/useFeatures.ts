/**
 * The feature catalog, read once and shared: the Features page, the badges on
 * other pages, Home's "Needs attention" and the nav's gates all read the same
 * answer, so they never disagree (ADMIN-UX-PLAN §9.5's "counts never
 * disagree", for features). A switch or a connection save calls
 * `refreshFeatures()` and every reader updates.
 */

import { useEffect, useState } from 'react';

import { api } from '../../api';
import type { FeatureCatalog, FeatureInfo } from '../../api/features';

let cached: FeatureCatalog | null = null;
let inflight: Promise<FeatureCatalog | null> | null = null;
const listeners = new Set<(next: FeatureCatalog | null) => void>();

export function refreshFeatures(): Promise<FeatureCatalog | null> {
  if (!inflight) {
    // Through a promise, so a missing or throwing client is a failed read, not a crash.
    inflight = Promise.resolve().then(() => api.features())
      .then((next) => { cached = next; return next; }, () => cached)
      .finally(() => { inflight = null; });
    void inflight.then((next) => listeners.forEach((listen) => listen(next)));
  }
  return inflight;
}

export function useFeatures(): FeatureCatalog | null {
  const [catalog, setCatalog] = useState<FeatureCatalog | null>(cached);
  useEffect(() => {
    listeners.add(setCatalog);
    if (!cached) void refreshFeatures();
    return () => { listeners.delete(setCatalog); };
  }, []);
  return catalog;
}

/** Whether a feature is on. Unknown (not loaded, or not in the registry) reads as on:
 *  nothing disappears while the admin is still finding out. */
export function isOn(catalog: FeatureCatalog | null, id: string): boolean {
  const feature = catalog?.features.find((entry) => entry.id === id);
  if (feature && hiddenStandalone(catalog, feature)) return false;
  return feature ? feature.enabled : true;
}

/** A house that answered "No" to "Do you use Home Assistant?" (docs/STANDALONE.md). */
export function isStandalone(catalog: FeatureCatalog | null): boolean {
  return catalog?.mode === 'standalone';
}

/** In a standalone house, a feature that needs Home Assistant is hidden, not shown broken. */
export function hiddenStandalone(catalog: FeatureCatalog | null, feature: FeatureInfo): boolean {
  return isStandalone(catalog) && feature.standalone === 'no';
}

export function featureById(catalog: FeatureCatalog | null, id: string): FeatureInfo | undefined {
  return catalog?.features.find((entry) => entry.id === id);
}

/** Test seam. */
export function _setFeatures(next: FeatureCatalog | null): void {
  cached = next;
  listeners.forEach((listen) => listen(next));
}
