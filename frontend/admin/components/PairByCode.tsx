/**
 * "Enter the code on the screen" — pairing a screen by the code it shows
 * (backend api/pairing.py).
 *
 * A new screen opens `/pair` (any browser, a Pi's kiosk) or starts the
 * Homeframe tablet or TV app, and shows six letters. Typed here, the code says
 * what is waiting — a browser, the tablet app, the TV app — and where it is;
 * then it becomes a new screen in a room, or replaces an existing one, and the
 * server hands the device its key over the device's own connection. The key
 * never passes through this page.
 *
 * A room that has no board yet gets one here too, from a board template, so
 * the screen does not come up "has no board" a moment later.
 */

import { useEffect, useMemo, useState } from 'react';

import { api } from '../api';
import type { BoardTemplate, DashboardSummary, PairWaiting, PanelInfo, RoomInfo } from '../api';
import { tvHub, type TvInfo } from '../tvhub';
import { isWindowBoard } from '../lib/boards';
import { slugify } from '../lib/ids';
import { Button, Check, Field, Input, Note, Segmented, Select, Status } from './ui/ad';
import { Section } from './Shell';
import { useAction } from './action';
import { useServerOrigin } from '../lib/serverOrigin';

type Mode = 'new' | 'existing';

/** `acd3fg` → `ACD-3FG`, as the screen shows it; anything else is dropped. */
export function formatCode(typed: string): string {
  const plain = typed.toUpperCase().replace(/[^A-Z0-9]/g, '').slice(0, 6);
  return plain.length > 3 ? `${plain.slice(0, 3)}-${plain.slice(3)}` : plain;
}

/**
 * `abcdefgh` → `ABCD-EFGH`, as the screen shows its setup key; anything but
 * letters and digits is dropped, so the dash may be typed or not.
 */
export function formatSetupKey(typed: string): string {
  const plain = typed.toUpperCase().replace(/[^A-Z0-9]/g, '').slice(0, 8);
  return plain.length > 4 ? `${plain.slice(0, 4)}-${plain.slice(4)}` : plain;
}

const NO_TEMPLATE = '';

/** `Hall screen` → `hall-screen`, or `hall-screen-2` when that is taken. */
export function newId(name: string, taken: Iterable<string>, fallback: string): string {
  const used = new Set(taken);
  const base = slugify(name, fallback).replace(/_/g, '-');
  let id = base;
  for (let n = 2; used.has(id); n += 1) id = `${base}-${n}`;
  return id;
}

/** A Pi picked from "Waiting to be set up": the code is still typed from its screen. */
export interface Adopting {
  label: string;
  address: string;
}

export function PairByCode({ focus = false, onPaired, adopting }: {
  focus?: boolean;
  onPaired?: () => void;
  adopting?: Adopting;
}) {
  const origin = useServerOrigin();
  useEffect(() => {
    if (focus) document.getElementById('code-add')?.scrollIntoView?.({ block: 'start' });
  }, [focus]);
  const [addressOk, setAddressOk] = useState(false);
  const [code, setCode] = useState('');
  const [setupKey, setSetupKey] = useState('');
  const [waiting, setWaiting] = useState<PairWaiting | null>(null);
  const [mode, setMode] = useState<Mode>('new');
  const [name, setName] = useState('');
  const [room, setRoom] = useState('');
  const [board, setBoard] = useState('');
  const [template, setTemplate] = useState(NO_TEMPLATE);
  const [existing, setExisting] = useState('');
  const [paired, setPaired] = useState<string | null>(null);

  const [rooms, setRooms] = useState<RoomInfo[]>([]);
  const [panels, setPanels] = useState<PanelInfo[]>([]);
  const [tvs, setTvs] = useState<TvInfo[]>([]);
  const [boards, setBoards] = useState<DashboardSummary[]>([]);
  const [templates, setTemplates] = useState<BoardTemplate[]>([]);
  const [suggested, setSuggested] = useState<string | null>(null);

  const find = useAction();
  const claim = useAction();

  useEffect(() => {
    api.listRooms().then(({ rooms: list }) => setRooms(list)).catch(() => undefined);
    api.listPanels().then(({ panels: list }) => setPanels(list)).catch(() => undefined);
    api.listDashboards().then(({ dashboards }) => setBoards(dashboards.filter(isWindowBoard))).catch(() => undefined);
    api.windowTemplates().then(({ templates: list }) => setTemplates(list)).catch(() => undefined);
    tvHub.listTvs().then(setTvs).catch(() => undefined);
  }, []);

  const tv = waiting?.kind === 'tv';
  const chosenRoom = rooms.find((entry) => entry.id === room);
  // A room with no board: offer to make one from a template, the room's
  // name's suggestion first.
  const needsBoard = !tv && mode === 'new' && Boolean(room) && !board && !chosenRoom?.board_id;
  useEffect(() => {
    if (!needsBoard) { setSuggested(null); return undefined; }
    let live = true;
    api.roomWindow(room).then((plan) => {
      if (!live) return;
      setSuggested(plan.suggested_template ?? null);
      setTemplate(plan.suggested_template ?? templates[0]?.id ?? NO_TEMPLATE);
    }).catch(() => live && setSuggested(null));
    return () => { live = false; };
  }, [needsBoard, room, templates]);

  const taken = useMemo(() => (tv ? tvs.map((entry) => entry.id) : panels.map((entry) => entry.id)), [tv, tvs, panels]);
  const id = newId(name, taken, tv ? 'tv' : 'screen');
  const replaceable = tv
    ? tvs.map((entry) => ({ id: entry.id, name: entry.name }))
    : panels.filter((panel) => panel.kind !== 'fully').map((panel) => ({ id: panel.id, name: panel.name }));

  const reset = () => {
    setWaiting(null);
    setCode('');
    setSetupKey('');
    setAddressOk(false);
    setName('');
    setRoom('');
    setBoard('');
    setExisting('');
    setMode('new');
  };

  const lookup = () =>
    find.run('Looking for the screen…', async () => {
      setPaired(null);
      setAddressOk(false);
      const found = await api.pairLookup(code);
      setWaiting(found);
      return `Found ${found.kind_label.toLowerCase()} at ${found.address}.`;
    });

  const setupPlain = setupKey.replace(/-/g, '');
  const needsSetupKey = Boolean(waiting?.setup_key);
  const elsewhere = Boolean(waiting?.relayed);
  const ready = waiting !== null && (!needsSetupKey || setupPlain.length === 8)
    && (!elsewhere || addressOk) && (mode === 'existing'
    ? Boolean(existing)
    : Boolean(name.trim()) && (!tv || Boolean(room)));

  const pair = () =>
    claim.run('Pairing…', async () => {
      if (needsBoard && template) {
        // The room's board first, so the screen has something to show the
        // moment it is paired.
        await api.publishRoomWindow(room, { tiles: [], scenes: [], assign: true, template });
      }
      const key = { ...(needsSetupKey ? { setup_key: setupPlain } : {}), ...(elsewhere ? { confirm_address: true } : {}) };
      const result = await api.pairClaim(mode === 'existing'
        ? { code, existing, ...key }
        : {
          code,
          id,
          name: name.trim(),
          ...(room ? { room_id: room } : {}),
          ...(board && !tv ? { dashboard_id: board } : {}),
          ...key,
        });
      setPaired(result.name);
      reset();
      onPaired?.();
      return result.kind === 'tv'
        ? `${result.name} is paired. The TV app picks up its settings now.`
        : `${result.name} is paired. The screen is opening its board now.`;
    });

  return (
    <Section
      id="code-add"
      title={adopting ? `Adopt ${adopting.label || 'the Raspberry Pi'}` : 'Enter the code on the screen'}
      hint={adopting
        ? 'The code proves you can see the screen, so nobody can adopt a Pi they cannot see.'
        : 'The quickest way for any screen with a browser: no addresses, nothing typed on the screen.'}
    >
      <div className="hda-stack min-w-0 max-w-(--measure)">
        {adopting ? (
          <p className="m-0">
            The Pi at {adopting.address} shows a code like <strong>ACD-3FG</strong> on its screen. Type it here.
          </p>
        ) : (
          <p className="m-0">
            On the new screen, open <code className="hda-id">{origin}/pair</code> in
            its browser (or start the Homeframe tablet or TV app). It shows a code like <strong>ACD-3FG</strong>.
          </p>
        )}
        <div className="hda-row">
          <Field label="Code">
            <Input
              mono
              value={code}
              placeholder="ACD-3FG"
              autoComplete="off"
              spellCheck={false}
              aria-label="Code on the screen"
              onChange={(event) => { setCode(formatCode(event.target.value)); setWaiting(null); }}
              onKeyDown={(event) => { if (event.key === 'Enter' && code.length === 7) void lookup(); }}
            />
          </Field>
          <Button findable disabled={code.length !== 7 || find.busy} state={find.busy ? 'loading' : 'idle'} onClick={() => void lookup()}>
            Find the screen
          </Button>
        </div>
        <Status status={waiting ? null : find.status} />
        {paired && !waiting && <Note tone="ok">{paired} is paired.</Note>}

        {waiting && (
          <>
            <Note tone="accent">
              <strong>{waiting.kind_label}</strong>
              {waiting.label ? <> — “<bdi>{waiting.label}</bdi>”</> : null} at {waiting.address}.
              {' '}The code works for {Math.max(1, Math.round(waiting.expires_in / 60))} more minutes.
            </Note>
            {waiting.screen_url ? (
              elsewhere ? (
                <>
                  <Note tone="alert">
                    This screen reached Homeframe at <strong>{hostOf(waiting.screen_url)}</strong>, but its request
                    came to this Homeframe from <strong>{waiting.address}</strong>, another computer. Something on
                    your network may be passing the screen on. Only go on if {hostOf(waiting.screen_url)} is this
                    Homeframe.
                  </Note>
                  <Check
                    label="That address is my Homeframe"
                    checked={addressOk}
                    onChange={(event) => setAddressOk(event.target.checked)}
                  />
                </>
              ) : (
                <Note>This screen reached Homeframe at <strong>{hostOf(waiting.screen_url)}</strong>.</Note>
              )
            ) : null}
            {waiting.kind === 'agent' && !needsSetupKey ? (
              <Note>
                If this screen shows a <strong>setup key</strong> under its code, stop: Homeframe should be asking
                for it here. Something on your network may be between the screen and Homeframe.
              </Note>
            ) : null}
            {needsSetupKey ? (
              <Field
                label="Setup key"
                hint="The screen shows it under the code, like ABCD-EFGH. The setup key proves this screen is talking to your Homeframe, not another one on the network."
              >
                <Input
                  mono
                  value={setupKey}
                  placeholder="ABCD-EFGH"
                  autoComplete="off"
                  spellCheck={false}
                  aria-label="Setup key on the screen"
                  required
                  onChange={(event) => setSetupKey(formatSetupKey(event.target.value))}
                />
              </Field>
            ) : null}
            <Segmented<Mode>
              label="New or existing"
              value={mode}
              onChange={setMode}
              options={[
                { value: 'new', label: tv ? 'A new TV' : 'A new screen' },
                { value: 'existing', label: tv ? 'Replace a TV' : 'Replace a screen', disabled: replaceable.length === 0 },
              ]}
            />
            {mode === 'new' ? (
              <div className="hda-fields hda-fields--pair">
                <Field label="Name" hint={name.trim() ? `Its id will be ${id}.` : undefined}>
                  <Input value={name} placeholder={tv ? 'Den TV' : 'Hall screen'} onChange={(event) => setName(event.target.value)} />
                </Field>
                <Field label="Room">
                  <Select value={room} onChange={(event) => setRoom(event.target.value)}>
                    <option value="">{tv ? 'Choose a room' : '—'}</option>
                    {rooms.map((entry) => <option key={entry.id} value={entry.id}>{entry.name}</option>)}
                  </Select>
                </Field>
                {!tv && (
                  <Field label="Board" hint="Empty: the room's board.">
                    <Select value={board} onChange={(event) => setBoard(event.target.value)}>
                      <option value="">The room’s board</option>
                      {boards.map((entry) => <option key={entry.id} value={entry.id}>{entry.name}</option>)}
                    </Select>
                  </Field>
                )}
                {needsBoard && (
                  <Field label="Start the room's board from" hint="A starting point; change it any time on the room's Window page.">
                    <Select aria-label="Board template" value={template} onChange={(event) => setTemplate(event.target.value)}>
                      {templates.map((entry) => (
                        <option key={entry.id} value={entry.id}>
                          {entry.name}{entry.id === suggested ? ' (suggested)' : ''}
                        </option>
                      ))}
                      <option value={NO_TEMPLATE}>Nothing — I will make it later</option>
                    </Select>
                  </Field>
                )}
              </div>
            ) : (
              <Field label={tv ? 'TV' : 'Screen'} hint="It gets a new key; whatever showed it before stops.">
                <Select value={existing} onChange={(event) => setExisting(event.target.value)}>
                  <option value="">Choose…</option>
                  {replaceable.map((entry) => <option key={entry.id} value={entry.id}>{entry.name}</option>)}
                </Select>
              </Field>
            )}
            <div className="hda-row">
              <Button variant="primary" disabled={!ready || claim.busy} state={claim.busy ? 'loading' : 'idle'} onClick={() => void pair()}>
                Pair
              </Button>
              <Button variant="quiet" onClick={reset}>Cancel</Button>
            </div>
          </>
        )}
        <Status status={claim.status} />
      </div>
    </Section>
  );
}

function hostOf(url: string): string {
  try {
    return new URL(url).host;
  } catch {
    return url;
  }
}
