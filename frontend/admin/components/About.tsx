/**
 * Which Homeframe this is: the server's version and the admin bundle's build.
 * It used to sit in every page's footer, where nobody needed it (P0-6). The
 * fact is for whoever is chasing a stale screen, so it lives here, marked as
 * diagnostics, until Settings → System → About exists (phase E).
 */

import { useEffect, useState } from 'react';

import { api } from '../api';
import { Id } from './ui/ad';
import { Section } from './Shell';

export function About() {
  const [info, setInfo] = useState<{ version?: string | null; build?: string | null } | null>(null);
  useEffect(() => {
    api.health().then(setInfo).catch(() => setInfo({}));
  }, []);
  return (
    <Section id="about" title="About this Homeframe" hint="Which version the server runs. Useful when a screen seems to show an old version.">
      <p className="m-0" data-diagnostics="">
        {info === null ? 'Reading…' : (
          <>Server <Id>{info.version ?? 'unknown'}</Id> · admin build <Id>{info.build ?? 'unknown'}</Id></>
        )}
      </p>
    </Section>
  );
}
