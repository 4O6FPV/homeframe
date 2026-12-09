/**
 * Settings → System → Wall screens: the Raspberry Pi and mini PC screens' software and system updates
 * (backend api/screen_updates.py, ADMIN-UX-PLAN §16.3), and the same facts on
 * one screen's Device tab.
 *
 * An update installs beside the running version on the Pi, which switches to
 * it and back again by itself if the new one does not start within three
 * minutes; the row then says what it kept. "Update all screens" updates one
 * screen first and the rest once it has kept the new version.
 *
 * A Pi set up before updates existed cannot update from here: its row asks
 * for a reinstall instead of offering a button that would do nothing.
 *
 * Finding Homeframe: adopted screens announce the server on their own network
 * (agent relay.py), for a new screen on a network the server's own
 * announcement does not reach. On by default; one switch for the house.
 *
 * Test builds: "Allow test builds" (on for an hour) puts "Send a test build"
 * on each screen's Device tab. The screen installs it the same way as an
 * update, and the next normal update puts the release back.
 */

import { useCallback, useEffect, useState } from 'react';

import { api, type OsUpdatePolicy, type ScreenSoftware as Software, type ScreenSoftwareRow } from '../api';
import { useAction } from './action';
import { HelpLink } from './help/HelpSheet';
import { Section } from './Shell';
import { Button, Field, Input, Status, StatusWord, Switch, Table } from './ui/ad';
import { confirmDialog } from './ui/confirm';
import { isolate } from '../../src/core/format.js';
import { formatLocale, t } from '../../src/core/i18n.js';

const BUSY_POLL_MS = 10_000;

export function useScreenSoftware(): [Software | null, () => void, string | null] {
  const [data, setData] = useState<Software | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => {
    api.screenSoftware()
      .then((found) => { setData(found); setError(null); })
      .catch((cause: Error) => setError(cause.message));
  }, []);
  useEffect(load, [load]);
  // While something is updating, read again until it settles.
  const moving = data?.screens.some((row) => row.state === 'updating' || row.state === 'queued') ?? false;
  useEffect(() => {
    if (!moving) return undefined;
    const timer = window.setInterval(load, BUSY_POLL_MS);
    return () => window.clearInterval(timer);
  }, [moving, load]);
  return [data, load, error];
}

/** Where a screen's software stands, in one sentence, and how it should look. */
export function softwareState(row: ScreenSoftwareRow, shipped: string | null): { tone: 'ok' | 'idle' | 'warn' | 'alert'; text: string } {
  if (!row.ota) return { tone: 'warn', text: row.message ?? 'Reinstall from the admin to turn on updates.' };
  if (row.state === 'updating' && row.channel === 'test') return { tone: 'idle', text: 'Installing a test build…' };
  if (row.state === 'updating') return { tone: 'idle', text: `Updating to ${shipped ?? 'the new version'}…` };
  if (row.state === 'queued') return { tone: 'idle', text: 'Waits for the first screen to finish' };
  if (row.state === 'failed') return { tone: 'alert', text: row.message ?? 'The update did not finish.' };
  if (isTestBuild(row.version)) return { tone: 'warn', text: 'Runs a test build. Update puts the release back.' };
  if (row.current) return { tone: 'ok', text: 'Up to date' };
  if (row.message) return { tone: 'warn', text: row.message };
  return { tone: 'warn', text: shipped ? `${shipped} is available` : 'A newer version is available' };
}

export function isTestBuild(version: string | null | undefined): boolean {
  return Boolean(version && /\+test\.\d+$/.test(version));
}

function clock(iso: string): string {
  return new Date(iso).toLocaleTimeString(formatLocale(), { hour: '2-digit', minute: '2-digit' });
}

export function canUpdate(row: ScreenSoftwareRow, shipped: string | null): boolean {
  return Boolean(shipped) && row.ota && !row.current && row.state !== 'updating' && row.state !== 'queued';
}

function osWaiting(count: number | null): string {
  if (count === null) return '–';
  if (count === 0) return 'None waiting';
  return `${count} waiting`;
}

export function ScreenSoftware() {
  const [data, load, error] = useScreenSoftware();
  const { status, run, busy } = useAction();
  if (!data && !error) return null;
  const shipped = data?.shipped ?? null;
  const screens = data?.screens ?? [];
  const behind = screens.filter((row) => canUpdate(row, shipped));

  const updateAll = async () => {
    const [first, ...rest] = behind;
    if (!first) return;
    if (!(await confirmDialog({
      title: 'Update every Raspberry Pi screen?',
      body: `${isolate(first.name)} updates first.`
        + (rest.length ? ` The other ${rest.length === 1 ? 'screen follows' : `${rest.length} follow`} once it has kept the new version.` : '')
        + ' Each screen goes blank for about a minute while it restarts.',
      action: 'Update all screens',
      tone: 'default',
    }))) return;
    void run('Asking the screens…', async () => {
      const { asked, version } = await api.updateAllScreens();
      load();
      return asked.length
        ? `${screens.find((row) => row.id === asked[0])?.name ?? asked[0]} is updating to ${version}.`
          + (asked.length > 1 ? ` ${asked.length - 1} more after it.` : '')
        : 'Every screen that can update is up to date.';
    });
  };

  return (
    <Section
      id="screen-software"
      title="Wall screens"
      hint={<>
        {shipped ? `This server has version ${shipped} of the screen software. ` : ''}
        A screen installs an update beside the version it runs and goes back to that one by itself if the new one does not
        start. <HelpLink article="screen-updates">How updates work</HelpLink>
      </>}
      actions={
        <Button disabled={busy || behind.length === 0} onClick={() => void updateAll()}>Update all screens</Button>
      }
    >
      {error ? <Status status={{ tone: 'error', message: `Could not read the screens: ${error}` }} /> : null}
      {data && screens.length === 0 ? (
        <p className="hda-dim m-0">No Raspberry Pi screen has reported yet. Screens set up from Add a screen appear here.</p>
      ) : null}
      {screens.length > 0 ? (
        <Table className="hda-table">
          <thead>
            <tr>
              <th scope="col">Screen</th>
              <th scope="col">Version</th>
              <th scope="col">Now</th>
              <th scope="col">System updates</th>
              <th scope="col"><span className="hda-sr-only">Update</span></th>
            </tr>
          </thead>
          <tbody>
            {screens.map((row) => (
              <SoftwareRow key={row.id} row={row} shipped={shipped} onChanged={load} />
            ))}
          </tbody>
        </Table>
      ) : null}
      <Status status={status} />
      {data ? <OsSchedule policy={data.os} onSaved={load} /> : null}
      {data?.relay ? <Relay enabled={data.relay.enabled} onSaved={load} /> : null}
      {data ? <TestBuilds until={data.test_builds_until ?? null} onSaved={load} /> : null}
    </Section>
  );
}

function SoftwareRow({ row, shipped, onChanged }: { row: ScreenSoftwareRow; shipped: string | null; onChanged: () => void }) {
  const { status, run, busy } = useAction();
  const state = softwareState(row, shipped);
  return (
    <tr data-software={row.id}>
      <td>
        <a href={`#/screens/panel/${encodeURIComponent(row.id)}`}><b dir="auto">{row.name}</b></a>
        {row.support ? <div className="hda-dim hda-small">{row.support.sentence}</div> : null}
      </td>
      <td className="tabular-nums">{row.version ?? '–'}</td>
      <td><StatusWord tone={state.tone}>{state.text}</StatusWord><Status status={status} /></td>
      <td>{osWaiting(row.os_updates)}</td>
      <td>
        {canUpdate(row, shipped) ? (
          <Button
            size="sm"
            disabled={busy}
            onClick={() => run(`Asking ${isolate(row.name)}…`, async () => {
              const { state, version } = await api.updateScreen(row.id);
              onChanged();
              if (state === 'current') return `${isolate(row.name)} is up to date (${version}).`;
              return `${isolate(row.name)} is updating to ${version}. It goes blank for about a minute.`;
            })}
          >
            Update
          </Button>
        ) : null}
      </td>
    </tr>
  );
}

function OsSchedule({ policy, onSaved }: { policy: OsUpdatePolicy; onSaved: () => void }) {
  const [enabled, setEnabled] = useState(policy.enabled);
  const [at, setAt] = useState(policy.at);
  const { status, run } = useAction();
  useEffect(() => { setEnabled(policy.enabled); setAt(policy.at); }, [policy.enabled, policy.at]);

  const save = (next: OsUpdatePolicy) => run('Saving…', async () => {
    const saved = await api.setOsUpdates(next);
    onSaved();
    return saved.enabled
      ? `Saved. The screens install system updates at ${saved.at}.`
      : 'Saved. The screens do not install system updates.';
  });

  return (
    <div className="hda-stack" data-os-updates="">
      <h3 className="hda-h3 m-0">System updates</h3>
      <div className="hda-row flex-wrap items-end gap-sm">
        <label className="hda-row items-center gap-xs">
          <Switch
            checked={enabled}
            label="Install system updates on the screens"
            onChange={(next) => { setEnabled(next); void save({ enabled: next, at }); }}
          />
          <span>Install system updates every night</span>
        </label>
        <Field label="At" className="w-auto">
          <Input
            type="time"
            size="sm"
            value={at}
            disabled={!enabled}
            onChange={(event) => setAt(event.target.value)}
            onBlur={() => { if (at !== policy.at && /^\d{2}:\d{2}$/.test(at)) void save({ enabled, at }); }}
          />
        </Field>
      </div>
      <p className="hda-dim hda-small m-0">
        Raspberry Pi OS packages, from the time you choose. A screen restarts afterwards only when it is resting, nobody
        touched it for 10 minutes and no alarm is ringing or due; otherwise it waits.
      </p>
      <Status status={status} />
    </div>
  );
}

/** New screens on another network find Homeframe through the ones already set up. */
function Relay({ enabled, onSaved }: { enabled: boolean; onSaved: () => void }) {
  const { status, run } = useAction();
  const save = (next: boolean) => run(t('admin.updates.relay.saving'), async () => {
    const saved = await api.setScreenRelay(next);
    onSaved();
    return t(saved.enabled ? 'admin.updates.relay.savedOn' : 'admin.updates.relay.savedOff');
  });
  return (
    <div className="hda-stack" data-screen-relay="">
      <h3 className="hda-h3 m-0">{t('admin.updates.relay.title')}</h3>
      <label className="hda-row items-center gap-xs">
        <Switch checked={enabled} label={t('admin.updates.relay.switch')} onChange={(next) => void save(next)} />
        <span>{t('admin.updates.relay.switch')}</span>
      </label>
      <p className="hda-dim hda-small m-0">
        {t('admin.updates.relay.hint')}{' '}
        <HelpLink article="network-discovery">{t('admin.updates.relay.help')}</HelpLink>
      </p>
      <Status status={status} />
    </div>
  );
}

/** For whoever works on Homeframe itself: try the update path on one screen. */
function TestBuilds({ until, onSaved }: { until: string | null; onSaved: () => void }) {
  const { status, run } = useAction();
  const save = (enabled: boolean) => run('Saving…', async () => {
    const saved = await api.setTestBuilds(enabled);
    onSaved();
    return saved.test_builds_until
      ? `Test builds are allowed until ${clock(saved.test_builds_until)}. Send one from a screen's Device tab.`
      : 'Test builds are off.';
  });
  return (
    <div className="hda-stack" data-test-builds="">
      <h3 className="hda-h3 m-0">Test builds</h3>
      <label className="hda-row items-center gap-xs">
        <Switch checked={Boolean(until)} label="Allow test builds" onChange={(next) => void save(next)} />
        <span>{until ? `Allowed until ${clock(until)}` : 'Allow test builds for an hour'}</span>
      </label>
      <p className="hda-dim hda-small m-0">
        For trying a screen software update on one screen before the rest. A screen&apos;s Device tab then offers Send a
        test build; the next normal update puts the release back. This turns itself off after an hour.
      </p>
      <Status status={status} />
    </div>
  );
}

/** One screen's Device tab: its version, what its Pi can do, and Update. */
export function ScreenSoftwareLine({ panelId }: { panelId: string }) {
  const [data, load] = useScreenSoftware();
  const { status, run, busy } = useAction();
  const row = data?.screens.find((entry) => entry.id === panelId);
  if (!data || !row) return null;
  const state = softwareState(row, data.shipped);
  return (
    <div className="hda-stack" data-software-line="">
      <dl className="hda-facts">
        <dt>Screen software</dt>
        <dd><span className="tabular-nums">{row.version ?? '–'}</span> <StatusWord tone={state.tone}>{state.text}</StatusWord></dd>
        {row.support ? <><dt>This device</dt><dd>{row.support.sentence}</dd></> : null}
        <dt>System updates</dt><dd>{osWaiting(row.os_updates)}</dd>
      </dl>
      {canUpdate(row, data.shipped) ? (
        <div className="hda-row">
          <Button
            disabled={busy}
            onClick={() => run('Asking it to update…', async () => {
              const { state, version } = await api.updateScreen(row.id);
              load();
              if (state === 'current') return `Up to date (${version}).`;
              return `Updating to ${version}. The screen goes blank for about a minute.`;
            })}
          >
            {t('admin.updates.updateTo', { version: data.shipped })}
          </Button>
        </div>
      ) : null}
      {data.test_builds_until && row.ota && row.state !== 'updating' && row.state !== 'queued' ? (
        <div className="hda-row" data-send-test-build="">
          <Button
            disabled={busy}
            onClick={async () => {
              if (!(await confirmDialog({
                title: `Send a test build to ${row.name}?`,
                body: 'It installs beside the version it runs and goes back to that one by itself if the test build '
                  + 'does not start. The screen goes blank for about a minute. The next normal update puts the release back.',
                action: 'Send a test build',
                tone: 'default',
              }))) return;
              void run('Sending the test build…', async () => {
                const sent = await api.sendTestBuild(row.id);
                load();
                const kind = sent.kind === 'broken' ? ' (made not to start)' : sent.kind === 'tampered' ? ' (with a signature that does not match)' : '';
                return `Sent test build ${sent.version}${kind}. Activity says how it went.`;
              });
            }}
          >
            Send a test build
          </Button>
        </div>
      ) : null}
      <Status status={status} />
    </div>
  );
}
