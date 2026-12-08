/**
 * The TVs' parts of the Screens section: a TV's row in the one list,
 * updating the TV app and announcing on the TVs (adding one is TvSetup). A TV's own page is
 * TvEditor; the section and its tabs are Screens.tsx.
 */

import { useCallback, useEffect, useRef, useState } from 'react';

import { ApiError, api, type RoomInfo } from '../api';
import { ago, roomLabel, tvHub, type TvInfo } from '../tvhub';
import { confirmDialog, promptDialog } from './ui/confirm';
import { Button, Chip, Empty, FileButton, Id, Input, Segmented, Select, Status } from './ui/ad';
import { ACTIONS, NAME_CELL, NUMBERS, STATUS_CELL, STATUS_SENTENCE } from './screenCells';
import { Section } from './Shell';
import { useAction } from './action';
import { TvRemote } from './TvRemote';
import type { Issued } from './TokenReveal';
import { RowMenu } from './RowMenu';
import { ScreenStatusCell } from './ScreenStatus';
import { isolate } from '../../src/core/format.js';
import { t } from '../../src/core/i18n.js';

/** One TV as a row of the Screens list: the same columns as a wall, its own actions. */
export function TvRow({ tv, rooms, roomName, columns, onChanged, onIssued }: {
  tv: TvInfo;
  rooms: RoomInfo[];
  roomName: (id: string | null | undefined) => string;
  columns: number;
  onChanged: () => void;
  onIssued: (issued: Issued) => void;
}) {
  const [remote, setRemote] = useState(false);
  const { status, run, busy } = useAction();
  const offline = !tv.connected;

  const send = (action: string, data: Record<string, unknown> = {}) =>
    run('Sending…', async () => {
      const result = await tvHub.command(tv.id, action, data);
      return result.sent?.length ? 'Sent.' : 'The TV is not connected.';
    });
  const message = async () => {
    const text = await promptDialog({
      title: `Message to show on the ${isolate(tv.name)} TV`,
      body: 'A card over whatever is on, for 15 seconds.',
      action: 'Show',
    });
    if (text) send('show_message', { title: 'Message', message: text, seconds: 15 });
  };

  return (
    <>
      <tr data-tv={tv.id}>
        <td className={NAME_CELL}>
          <a
            className="hda-table__name block text-base"
            href={`#/screens/tv/${tv.id}`}
          >
            <bdi>{tv.name}</bdi>
          </a>
          <span className="hda-table__meta">TV</span>
          <span className={NUMBERS}>
            {tv.app_version ? <>Homeframe <Id>{tv.app_version}</Id>{tv.legacy_app ? ' · moves to the new TV app at its next update' : ''}</> : (
              // Its page carries on the setup guide where it was left.
              <>Homeframe not installed yet · <a href={`#/screens/tv/${tv.id}`}>Finish setting up</a></>
            )}
          </span>
        </td>
        <td data-label="Room">
          <Select
            aria-label={`Room of ${isolate(tv.name)}`}
            value={tv.room}
            disabled={busy}
            onChange={(event) => {
              // Read now: the select is controlled, so it shows the old room again until the list reloads.
              const room = event.target.value;
              run('Moving…', async () => {
                await tvHub.updateTv(tv.id, { room });
                onChanged();
                return `${isolate(tv.name)} is in ${isolate(roomName(room))}.`;
              });
            }}
          >
            {!rooms.some((room) => room.id === tv.room) && <option value={tv.room}>{roomName(tv.room)}</option>}
            {rooms.map((room) => <option key={room.id} value={room.id}>{room.name}</option>)}
          </Select>
        </td>
        <td data-label="Status" className={STATUS_CELL}>
          <ScreenStatusCell source="tv" id={tv.id} sentenceClassName={STATUS_SENTENCE} />
        </td>
        <td data-label="Shows">{t('admin.tvs.homeScreen', { layout: tv.config.layout })}</td>
        <td>
          <div className={ACTIONS}>
            <a className="hda-btn hda-btn--sm" href={`#/screens/tv/${tv.id}`} aria-label={`Open ${isolate(tv.name)}`}>Open</a>
            {/* The remote is ADB, not the TV's socket: it needs an address, not a
                running app — which is exactly when it is most useful. */}
            <Button size="tiny" disabled={!tv.last_ip} aria-expanded={remote} onClick={() => setRemote((open) => !open)}>Remote</Button>
            <RowMenu
              name={tv.name}
              actions={[
                { label: 'Show a message', disabled: offline, onSelect: message },
                { label: 'Start the slideshow', disabled: offline, onSelect: () => send('start_screensaver') },
                { label: 'Go to the home screen', disabled: offline, onSelect: () => send('go_home') },
                {
                  label: 'New token',
                  disabled: busy,
                  onSelect: async () => {
                    if (!(await confirmDialog({
                      title: `Issue a new token for ${isolate(tv.name)}?`,
                      body: "The TV's current token stops working the moment this succeeds; install from its page to hand it the new one.",
                      action: 'Issue new token',
                    }))) return;
                    run('Issuing…', async () => {
                      const result = await tvHub.rotateTvToken(tv.id);
                      onIssued({ id: tv.id, token: result.token });
                      return `New token for ${isolate(tv.name)}. The old one no longer works.`;
                    });
                  },
                },
                {
                  label: 'Remove',
                  danger: true,
                  disabled: busy,
                  onSelect: async () => {
                    if (!(await confirmDialog({
                      title: `Remove ${isolate(tv.name)}?`,
                      body: 'Its token stops working and its settings are deleted. The TV itself is untouched; add it again to bring it back.',
                      action: 'Remove TV',
                    }))) return;
                    run('Removing…', async () => {
                      await tvHub.deleteTv(tv.id);
                      onChanged();
                      return `${isolate(tv.name)} removed.`;
                    });
                  },
                },
              ]}
            />
          </div>
          <Status status={status} />
        </td>
      </tr>
      {remote && (
        <tr className="hda-table__drawer">
          <td colSpan={columns}><TvRemote tv={tv} onClose={() => setRemote(false)} /></td>
        </tr>
      )}
    </>
  );
}

/**
 * Builds: upload one, then install it — now on every TV (interrupting
 * whatever is on), or on each TV the next time it is idle.
 */
export function Updates({ tvs, onChanged }: { tvs: TvInfo[]; onChanged: () => void }) {
  const { status, run, busy } = useAction();
  const [queued, setQueued] = useState<string[]>([]);

  // Bumped by every action that sets the queue: a first read still in flight
  // when "Update when idle" lands is stale, and used to wipe the fresh queue.
  const queueVersion = useRef(0);

  useEffect(() => {
    const asked = queueVersion.current;
    tvHub.idleQueue()
      .then((body) => { if (queueVersion.current === asked) setQueued(body.queued); })
      .catch(() => undefined);
  }, []);

  const versions = [...new Set(tvs.filter((tv) => tv.app_version).map((tv) => tv.app_version))];
  // The TV app's id changed once: an update moves these TVs to the new app (old one removed).
  const moving = tvs.filter((tv) => tv.legacy_app).map((tv) => tv.name);

  const updateAll = async () => {
    const set = tvs.filter((tv) => tv.app_version).map((tv) => tv.name);
    // Now means now: whatever is playing on each one stops while it installs.
    if (!(await confirmDialog({
      title: 'Update every TV now?',
      body: `${set.join(', ') || 'Every TV'} restarts the TV app now, about 30 seconds each, interrupting whatever is on. `
        + '"Update when idle" waits until nobody is watching.',
      action: 'Update now',
      tone: 'default',
    }))) return;
    void run('Updating every TV… (about 30 seconds each)', async () => {
      const result = await tvHub.deployAll();
      onChanged();
      const lines = Object.entries(result.results ?? {}).map(([room, outcome]) => `${isolate(roomLabel(room))}: ${outcome}`);
      return lines.join(' · ') || 'No TVs set up yet.';
    });
  };
  const updateIdle = () =>
    run('Queueing…', async () => {
      const result = await tvHub.deployWhenIdle();
      queueVersion.current += 1;
      setQueued(result.queued ?? []);
      return `Queued: ${(result.queued ?? []).map((room) => isolate(roomLabel(room))).join(', ') || 'nothing'}. `
        + "Each TV updates when it's off, on the screensaver or sitting on the home screen.";
    });
  const upload = (file: File | undefined) => {
    if (!file) return;
    run(`Uploading ${file.name}…`, async () => {
      const result = await tvHub.uploadApk(file);
      return `Uploaded as ${result.apk}. Install it with one of the update buttons.`;
    });
  };

  return (
    <Section
      id="tv-updates"
      title="The TV app"
      hint={`Homeframe ${versions.join(', ') || '–'} on the TVs. Installing always uses the newest uploaded build.`
        + (moving.length
          ? ` ${moving.join(', ')} ${moving.length === 1 ? 'runs' : 'run'} the TV app under its old id: updating installs the new app, `
            + 'moves its settings, home screen and permissions across, checks it connects (or goes back), then removes the old one — about 2 minutes each.'
          : '')}
      actions={
        <>
          <Button
            disabled={busy}
            title="Doesn't interrupt anyone: each TV installs the update the next time it's idle"
            onClick={updateIdle}
          >
            Update when idle
          </Button>
          <Button disabled={busy} onClick={updateAll}>Update all now</Button>
          <FileButton disabled={busy} accept=".apk,application/vnd.android.package-archive" label="APK file" onFile={upload}>
            Upload APK
          </FileButton>
        </>
      }
    >
      {queued.length > 0 && (
        <p className="hda-dim hda-small">{t('admin.tvs.waitingToUpdate', { rooms: queued.map((room) => isolate(roomLabel(room))).join(', ') })}</p>
      )}
      <Status status={status} />
    </Section>
  );
}

const PRESETS = ["Dinner's ready", 'Bedtime in 10 minutes', 'Leaving in 5 minutes', 'Come say hi in the kitchen'];

/** A big card with a soft chime on every TV at once (also: script.homeframe_announce in HA, or voice). */
export function Announce({ tvs: _tvs }: { tvs: TvInfo[] }) {
  const [text, setText] = useState('');
  const [room, setRoom] = useState('all');
  const [rooms, setRooms] = useState<RoomInfo[]>([]);
  const { status, run, busy } = useAction();
  // Every screen in a room hears it, walls and TVs alike (backend tv/notes.py).
  useEffect(() => {
    api.listRooms().then(({ rooms: list }) => setRooms(list)).catch(() => undefined);
  }, []);

  const send = (words: string) =>
    run('Announcing…', async () => {
      const result = await tvHub.announce(words, [room]);
      setText('');
      const count = (result.sent?.length ?? 0) + (result.walls?.length ?? 0);
      return count ? `Shown on ${count} screen${count > 1 ? 's' : ''}` : 'No screen is connected there';
    });

  return (
    <Section
      id="tv-announce"
      title="Announce on the screens"
      hint="A card over whatever is on, on the TVs (with a soft chime) and the walls. Clears itself after a minute."
    >
      <div className="hda-chips">
        {PRESETS.map((preset) => (
          <Button key={preset} size="tiny" disabled={busy} onClick={() => send(preset)}>{preset}</Button>
        ))}
      </div>
      <form
        className="hda-row"
        onSubmit={(event) => {
          event.preventDefault();
          if (text.trim()) send(text.trim());
        }}
      >
        <Input
          className="hda-grow w-auto flex-[1_1_14rem]"
          value={text}
          placeholder="Or type a message…"
          aria-label="Announcement"
          onChange={(event) => setText(event.target.value)}
        />
        <Select className="w-auto min-w-36" aria-label="Where" value={room} onChange={(event) => setRoom(event.target.value)}>
          <option value="all">Every screen</option>
          {rooms.map((entry) => (
            <option key={entry.id} value={entry.id}>{entry.name}</option>
          ))}
        </Select>
        <Button type="submit" variant="primary" disabled={!text.trim() || busy}>Announce</Button>
      </form>
      <Status status={status} />
    </Section>
  );
}

