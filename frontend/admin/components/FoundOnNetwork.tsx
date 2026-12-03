/**
 * "Found on your network" — the screens, TVs and displays announcing
 * themselves (backend provision/scan.py) or answering a knock on a screen's
 * ports across networks (provision/sweep.py), each with one click into the guide
 * that sets it up: a TV into Add a TV, a tablet with Wireless debugging into
 * the tablet guide, a computer named like a screen into the Pi guide, a screen
 * showing a code into "Enter the code on the screen". What this server already
 * has is marked, not offered again.
 *
 * The note above the list says which networks were looked on directly, and
 * when the server cannot hear announcements (a container on Docker's own
 * network) says so and why. The server keeps the list for a minute; "Scan
 * again" asks it to look now.
 *
 * A device that will never be a screen (a TV set's own built-in Google TV, a
 * smart display) can be hidden; the server remembers it, and "N hidden · Show"
 * lists them again, each with Unhide. One that has been set up is always shown
 * as set up, hidden or not.
 */

import { useCallback, useEffect, useState } from 'react';

import { api, ApiError } from '../api';
import type { FoundScreen, FoundScreens } from '../api';
import { Button, Chip, Empty, EmptyState, Note, Status, Table } from './ui/ad';
import { Section } from './Shell';
import { isolate } from '../../src/core/format.js';
import { t } from '../../src/core/i18n.js';

export type SetUpFlow = 'tv' | 'tablet' | 'pi' | 'code' | 'kiosk';

/** What a guide is handed from a found device: where it is. */
export interface Prefill {
  flow: SetUpFlow;
  /** "ip", or "ip:port" when Wireless debugging's port is known. */
  address: string;
  name: string;
}

const KIND_WORDS: Record<FoundScreen['kind'], string> = {
  tv: 'TV',
  tablet: 'Android device, Wireless debugging on',
  computer: 'Computer that takes SSH — a new Raspberry Pi?',
  eink: 'E-ink display (ESPHome)',
  screen: 'Homeframe screen waiting for its code',
  unknown: 'Device',
};

/** What it is, in words: a tablet that runs Kiosk Satellite says so (#84). */
function kindWords(device: FoundScreen): string {
  return device.flow === 'kiosk' ? t('admin.found.kioskSatellite.kind') : KIND_WORDS[device.kind];
}

const FOUND_BY_WORDS: Record<FoundScreen['found_by'][number], string> = {
  mdns: 'announced',
  probe: 'answered a knock',
};

/** "announced", "answered a knock", or both. */
export function foundByWords(device: FoundScreen): string {
  return (device.found_by ?? []).map((how) => FOUND_BY_WORDS[how] ?? how).join(' · ');
}

const ACTION_WORDS: Record<Exclude<SetUpFlow, 'kiosk'>, string> = {
  tv: 'Set up as a TV',
  tablet: 'Set up as a tablet',
  pi: 'Set up as a wall screen',
  code: 'Enter its code',
};

/** The address a guide should start from for this device. */
export function prefillFor(device: FoundScreen): Prefill | null {
  if (!device.flow) return null;
  const address = device.flow === 'tv' || device.flow === 'tablet' ? device.adb || device.address : device.address;
  return { flow: device.flow, address, name: device.name };
}

export function FoundOnNetwork({ onSetUp }: { onSetUp: (prefill: Prefill) => void }) {
  const [found, setFound] = useState<FoundScreens | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [looking, setLooking] = useState(false);
  const [showHidden, setShowHidden] = useState(false);

  const look = useCallback((fresh = false) => {
    setLooking(true);
    setError(null);
    api.foundScreens(fresh)
      .then(setFound)
      .catch((caught) => setError(caught instanceof ApiError ? caught.message : 'Could not ask the server.'))
      .finally(() => setLooking(false));
  }, []);
  useEffect(() => look(), [look]);

  /** Move the row now and tell the server; put it back if the server says no. */
  const setHidden = (device: FoundScreen, hide: boolean) => {
    const move = (into: boolean) => setFound((had) => had && {
      ...had,
      devices: into ? had.devices.filter((d) => d.key !== device.key) : [...had.devices, device],
      hidden: into ? [...(had.hidden ?? []), device] : (had.hidden ?? []).filter((d) => d.key !== device.key),
    });
    move(hide);
    setError(null);
    (hide ? api.hideFound(device.key) : api.unhideFound(device.key)).catch((caught) => {
      move(!hide);
      setError(caught instanceof ApiError ? caught.message : 'Could not ask the server.');
    });
  };

  const devices = found?.devices ?? [];
  const hidden = found?.hidden ?? [];
  return (
    <Section
      id="found"
      title="Found on your network"
      hint="TVs, tablets and screens that announce themselves or answer on a screen's ports. Each opens the guide that sets it up."
      // With nothing found, the empty state carries Scan again; one button, one place.
      actions={found && devices.length === 0 && hidden.length === 0 && !looking ? undefined
        : <Button size="sm" variant="quiet" disabled={looking} state={looking ? 'loading' : 'idle'} onClick={() => look(true)}>Scan again</Button>}
    >
      <div className="hda-stack min-w-0">
        {found?.note && <Note tone={found.network_mode === 'bridge' ? 'alert' : 'default'}>{found.note}</Note>}
        {error && <Status status={{ tone: 'error', message: error }} />}
        {looking && !found && <Status status={{ tone: 'busy', message: 'Looking… (up to half a minute)' }} />}
        {found && devices.length === 0 && hidden.length === 0 && !looking && (
          <EmptyState
            title="Nothing found right now"
            action={<Button variant="primary" onClick={() => look(true)}>Scan again</Button>}
          >
            A TV shows up once it is on; a tablet once Wireless debugging is on;
            a new Pi once it has booted. Screens on another network: add it under Settings → Network & sign-in.
          </EmptyState>
        )}
        {devices.length > 0 && (
          <Table>
            <thead>
              <tr><th>Name</th><th>What</th><th>Address</th><th>Found by</th><th aria-label="Actions" /></tr>
            </thead>
            <tbody>
              {devices.map((device) => {
                const prefill = prefillFor(device);
                return (
                  <tr key={device.address}>
                    <td>
                      <strong dir="auto">{device.name}</strong>
                      {device.model ? <span className="hda-dim hda-small"> · {device.model}</span> : null}
                    </td>
                    <td className="hda-small">{kindWords(device)}</td>
                    <td className="hda-small"><code className="hda-id">{device.address}</code></td>
                    <td className="hda-small hda-dim">{foundByWords(device)}</td>
                    <td>
                      <div className="hda-table__actions">
                        {device.known ? (
                          <Chip tone="ok">Set up: <bdi>{device.known.name}</bdi></Chip>
                        ) : prefill ? (
                          <Button size="sm" onClick={() => onSetUp(prefill)}>{prefill.flow === 'kiosk' ? t('admin.found.kioskSatellite.action') : ACTION_WORDS[prefill.flow]}</Button>
                        ) : (
                          <span className="hda-dim hda-small">No guide for this yet</span>
                        )}
                        {!device.known && (
                          <Button size="tiny" variant="quiet" aria-label={`Hide ${isolate(device.name)}`} onClick={() => setHidden(device, true)}>
                            Hide
                          </Button>
                        )}
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </Table>
        )}
        {hidden.length > 0 && (
          <p className="hda-small hda-dim">
            {hidden.length} hidden ·{' '}
            <Button size="tiny" variant="quiet" aria-expanded={showHidden} onClick={() => setShowHidden(!showHidden)}>
              {showHidden ? 'Hide them' : 'Show'}
            </Button>
          </p>
        )}
        {showHidden && hidden.length > 0 && (
          <Table>
            <tbody>
              {hidden.map((device) => (
                <tr key={device.key}>
                  <td className="hda-dim" dir="auto">{device.name}</td>
                  <td className="hda-small hda-dim">{kindWords(device)}</td>
                  <td className="hda-small"><code className="hda-id">{device.address}</code></td>
                  <td>
                    <div className="hda-table__actions">
                      <Button size="tiny" aria-label={`Unhide ${isolate(device.name)}`} onClick={() => setHidden(device, false)}>Unhide</Button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </Table>
        )}
      </div>
    </Section>
  );
}
