/**
 * Looking at the Pi before anything is written, then deciding what it is for.
 *
 * The check is the server's probe (it changes nothing), signed in with this
 * server's own key, said in plain words: which Pi, whether a screen and a
 * touchscreen were found, which way it will run. Then the two questions only
 * a person can answer — which way up the screen hangs, and whether the Pi's
 * clock should follow this browser's — and the room and board it shows. A Pi
 * that already runs a desktop is asked one more: run beside that desktop, or
 * be a Homeframe screen only.
 */

import { useCallback, useEffect, useState } from 'react';

import { api, ApiError, type DashboardSummary } from '../../api';
import { browserTimezone, describeProbe, failure, plainError, suggestHostname, type Rotation } from '../../lib/piSetup';
import type { ProbeResult } from '../../types';
import { t } from '../../../src/core/i18n.js';
import { Button, Check, Field, FieldGroup, Input, Note, Segmented, Select, Status } from '../ui/ad';
import { useAction } from '../action';
import { Step, type StepProps, useRooms } from './common';

type Turn = 'keep' | '0' | '90' | '180' | '270';

export function CheckStep({ number, saved, update, go }: StepProps) {
  const [probe, setProbe] = useState<ProbeResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [checking, setChecking] = useState(true);
  const [round, setRound] = useState(0);
  const here = browserTimezone();

  useEffect(() => {
    let live = true;
    setChecking(true);
    setError(null);
    api.probeHost({ host: saved.host ?? '', user: saved.user ?? '', use_server_key: true })
      .then((found) => {
        if (!live) return;
        setProbe(found);
        // A new Pi is restarted once at the end; one already on a wall never is.
        update({
          newPi: !found.has_agent,
          reboot: found.has_agent ? (saved.reboot ?? false) : true,
          ...(saved.rotate === undefined && !found.has_agent ? { rotate: 0 } : {}),
          ...(saved.timezone === undefined && found.timezone && here && found.timezone !== here ? { timezone: here } : {}),
          // Only a Pi with a desktop is asked; a choice left from another Pi is not carried.
          ...(found.kiosk_mode !== 'desktop' ? { replaceDesktop: false } : {}),
        });
      })
      .catch((cause) => {
        if (!live) return;
        const { code, message } = failure(cause);
        setError(plainError(code, message));
      })
      .finally(() => { if (live) setChecking(false); });
    return () => { live = false; };
    // The probe is asked again on "Check again", not on every saved change.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [round]);

  const said = probe ? describeProbe(probe) : null;
  const blocked = !probe || !probe.can_sudo || probe.kms === false;
  const turn: Turn = saved.rotate === undefined ? 'keep' : (String(saved.rotate) as Turn);
  const turns: { value: Turn; label: string }[] = [
    ...(probe?.has_agent ? [{ value: 'keep' as Turn, label: 'As it is' }] : []),
    { value: '0', label: 'Normal' },
    { value: '90', label: 'A quarter turn' },
    { value: '180', label: 'Upside down' },
    { value: '270', label: 'Three quarters' },
  ];

  return (
    <Step
      number={number}
      title="Check the Pi"
      lines={['This looks at the Pi without changing anything.']}
      back={() => go('signin')}
      next={blocked ? undefined : () => go('room')}
    >
      {checking && <Note>Looking at the Pi…</Note>}
      {error && (
        <>
          <Note tone="alert">{error}</Note>
          <div className="hda-row">
            <Button onClick={() => setRound((value) => value + 1)}>Check again</Button>
            <Button variant="quiet" onClick={() => { update({ signedIn: false }); go('signin'); }}>Sign in again</Button>
          </div>
        </>
      )}
      {probe && said && (
        <>
          <ul className="m-0 grid gap-2xs ps-[1.2em] text-sm text-ink" aria-label="What was found">
            {said.ok.map((line) => <li key={line}>{line}</li>)}
          </ul>
          {said.problems.map((line) => <Note key={line} tone="alert">{line}</Note>)}
          {said.problems.length > 0 && <div><Button onClick={() => setRound((value) => value + 1)}>Check again</Button></div>}

          {probe.kiosk_mode === 'desktop' && (
            <FieldGroup legend={t('admin.pi.desktop.legend')}>
              <label className="hda-check">
                <input
                  type="radio"
                  name="pi-desktop"
                  checked={!saved.replaceDesktop}
                  onChange={() => update({ replaceDesktop: false })}
                />
                <span>{t('admin.pi.desktop.beside')}</span>
              </label>
              <label className="hda-check">
                <input
                  type="radio"
                  name="pi-desktop"
                  aria-describedby="pi-desktop-only-hint"
                  checked={Boolean(saved.replaceDesktop)}
                  onChange={() => update({ replaceDesktop: true })}
                />
                <span>{t('admin.pi.desktop.only')}</span>
              </label>
              <p className="hda-field__hint m-0" id="pi-desktop-only-hint">{t('admin.pi.desktop.hint')}</p>
            </FieldGroup>
          )}
          {probe.kiosk_mode !== 'desktop' && (
            // A fieldset, not a Field: a <label> around buttons names every one of them.
            <FieldGroup legend="Which way up is the screen?" hint="For a screen hung on its side, try a quarter turn. If the picture comes up the wrong way, change it afterward on the screen's page (Rotation): no reinstall needed.">
              <Segmented<Turn>
                label="Screen rotation"
                value={turn}
                options={turns}
                onChange={(value) => update({ rotate: value === 'keep' ? undefined : (Number(value) as Rotation) })}
              />
              {turn !== 'keep' && (
                <Check
                  label="Flip (mirror left to right)"
                  checked={Boolean(saved.flip)}
                  onChange={(event) => update({ flip: event.target.checked })}
                />
              )}
            </FieldGroup>
          )}
          {probe.timezone && here && probe.timezone !== here && (
            <Check
              label={`Set the Pi's clock to ${here} (it is set to ${probe.timezone})`}
              checked={saved.timezone === here}
              onChange={(event) => update({ timezone: event.target.checked ? here : '' })}
            />
          )}
          {probe.notes.length > 0 && (
            <details className="text-sm text-ink-2">
              <summary>Details for a helper</summary>
              <ul className="m-0 ps-[1.2em]">{probe.notes.map((note) => <li key={note}>{note}</li>)}</ul>
            </details>
          )}
        </>
      )}
    </Step>
  );
}

/** A panel id from the Pi's name: what the logs and the installer call it. */
const panelIdFor = (hostname: string | undefined, roomName: string) =>
  (hostname || suggestHostname(roomName)).replace(/[^a-zA-Z0-9_-]/g, '-').slice(0, 64);

export function RoomStep({ number, saved, update, go, existing }: StepProps & { existing?: { id: string; name: string } }) {
  const { rooms, error } = useRooms();
  const [boards, setBoards] = useState<DashboardSummary[]>([]);
  const [name, setName] = useState(existing?.name ?? '');
  const { status, run, busy } = useAction();
  useEffect(() => {
    api.listDashboards().then(({ dashboards }) => setBoards(dashboards)).catch(() => undefined);
  }, []);
  const room = rooms?.find((entry) => entry.id === saved.room) ?? null;
  const roomName = room?.name ?? '';
  const roomBoard = boards.find((board) => board.id === room?.board_id)?.name;

  // The room's name for the screen until one is typed.
  const shownName = name || (roomName ? `${roomName} screen` : '');
  const pickRoom = useCallback((id: string) => update({ room: id || undefined }), [update]);
  // A new screen starts in the first room; a registered one keeps what it has,
  // "no room" included, rather than being moved by opening its guide.
  useEffect(() => {
    if (rooms?.length && !saved.room && !existing) pickRoom(rooms[0]!.id);
  }, [rooms, saved.room, pickRoom, existing]);

  const save = () =>
    run('Saving…', async () => {
      const id = saved.panelId ?? existing?.id ?? panelIdFor(saved.hostname, roomName);
      const body = { name: shownName.trim(), room_id: saved.room || null, dashboard_id: saved.board || null };
      try {
        if (saved.panelId || existing) await api.updatePanel(id, body);
        else await api.createPanel({ id, ...body, room_id: body.room_id ?? undefined, dashboard_id: body.dashboard_id ?? undefined });
      } catch (cause) {
        // Already registered (this Pi was set up before, or the guide was left
        // here last time): it is the same screen, so it is updated instead.
        if (!(cause instanceof ApiError && cause.status === 409)) throw cause;
        await api.updatePanel(id, body);
      }
      update({ panelId: id });
      go('install');
      return 'Saved.';
    });

  return (
    <Step
      number={number}
      title="Which room, and what it shows"
      lines={['The screen shows its room\'s board unless you pick another. You can change both later under Screens.']}
      back={() => go('check')}
    >
      <div className="hda-fields hda-fields--three">
        <Field label="Room" hint={error ? `Could not read the rooms: ${error}` : undefined}>
          <Select value={saved.room ?? ''} disabled={!rooms?.length} onChange={(event) => pickRoom(event.target.value)}>
            {existing && <option value="">No room</option>}
            {(rooms ?? []).map((entry) => <option key={entry.id} value={entry.id}>{entry.name}</option>)}
          </Select>
        </Field>
        <Field label="Board">
          <Select value={saved.board ?? ''} onChange={(event) => update({ board: event.target.value || undefined })}>
            <option value="">{roomBoard ? `The room's board (${roomBoard})` : "The room's board"}</option>
            {boards.map((board) => <option key={board.id} value={board.id}>{board.name}</option>)}
          </Select>
        </Field>
        <Field label="Name">
          <Input value={shownName} onChange={(event) => setName(event.target.value)} />
        </Field>
      </div>
      <div className="hda-row">
        <Button variant="primary" disabled={busy || !shownName.trim()} state={busy ? 'loading' : 'idle'} onClick={() => void save()}>
          {busy ? 'Saving…' : 'Next'}
        </Button>
        <Status status={status} className="hda-grow" />
      </div>
    </Step>
  );
}
