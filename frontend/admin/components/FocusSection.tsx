/**
 * Scrolls to (and focuses) the section a link named: Settings → Integrations'
 * "Fix it" goes to `#/settings/connection-immich`, and the Immich form is
 * brought into view. The forms load their own data, so the section may not be
 * there on the first paint: it is looked for a few times, then given up on.
 */

import { useEffect } from 'react';

import { goTo } from '../lib/utils';

const TRIES = 20;
const EVERY_MS = 150;

export function FocusSection({ id }: { id?: string }) {
  useEffect(() => {
    if (!id || !/^[a-z][a-z0-9-]*$/.test(id)) return undefined;
    let tries = 0;
    const timer = window.setInterval(() => {
      tries += 1;
      if (document.getElementById(id)) {
        goTo(id);
        window.clearInterval(timer);
      } else if (tries >= TRIES) {
        window.clearInterval(timer);
      }
    }, EVERY_MS);
    return () => window.clearInterval(timer);
  }, [id]);
  return null;
}
