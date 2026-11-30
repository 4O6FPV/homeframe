import { useEffect, useState } from 'react';

import { api } from '../../api';
import type { WatchTarget } from '../../api';
import { Section } from '../Shell';
import { Chip, Empty, Id, Table } from '../ui/ad';

// --- watch targets (media center) ------------------------------------------

/**
 * Read-only, on purpose. A watch target is nine coupled fields — a Harmony
 * activity, an ADB package, a Plex media_player, library names — that only
 * mean anything against this house's real entity ids, and getting one wrong
 * powers the TV behind the Harmony's back. So they are authored through the
 * API (POST /api/media/watch/targets), and this section exists so they are
 * *discoverable* rather than invisible: it says what is configured and where
 * to change it, rather than pretending nothing is set.
 */
export function WatchTargets() {
  const [targets, setTargets] = useState<WatchTarget[] | null>(null);

  useEffect(() => {
    api
      .getWatchTargets()
      .then((body) => setTargets(body.targets))
      .catch(() => setTargets([]));
  }, []);

  return (
    <Section
      id="connection-watch"
      title="Watch targets"
      hint="The rooms the media center can start a title in — each a power → app → play chain across a Harmony hub and a Plex client. Authored through the API against this house's real entity ids; listed here so they are discoverable."
      actions={
        targets && targets.length > 0 ? (
          <Chip tone="ok">{targets.length === 1 ? '1 target' : `${targets.length} targets`}</Chip>
        ) : (
          <Chip>None configured</Chip>
        )
      }
    >
      {targets === null && <Empty nothingToDo>Loading…</Empty>}
      {targets !== null && targets.length === 0 && (
        <Empty nothingToDo>
          None configured. POST a list to <Id>/api/media/watch/targets</Id> to add one.
        </Empty>
      )}
      {targets !== null && targets.length > 0 && (
        <Table>
          <thead>
            <tr>
              <th scope="col">Room</th>
              <th scope="col">Plex player</th>
              <th scope="col">Power activity</th>
              <th scope="col">App activity</th>
            </tr>
          </thead>
          <tbody>
            {targets.map((target) => (
              <tr key={target.name}>
                <td className="hda-table__name" dir="auto">{target.name}</td>
                <td><Id>{target.plex_entity}</Id></td>
                <td>{target.power_activity ? <Id>{target.power_activity}</Id> : '—'}</td>
                <td>{target.app_activity ? <Id>{target.app_activity}</Id> : '—'}</td>
              </tr>
            ))}
          </tbody>
        </Table>
      )}
    </Section>
  );
}
