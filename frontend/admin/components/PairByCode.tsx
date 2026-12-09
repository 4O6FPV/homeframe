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
 * A new screen can be a Frame instead of a board (core/frames.py): photos
 * full screen and nothing to touch, so it needs no board and no starter.
 *
 * A device picked from "Found on your network" (#108) arrives with its code
 * (`handed`): it is looked up at once, and the page asks to check the code
 * against the device in hand, which takes the place of typing it.
 *
 * Someone's own app (#90) is named after its person as soon as they are
 * chosen: "Sam's phone", or "Sam's tablet" when the app says it runs on one.
 *
 * A room that has no board yet gets its starter board here too
 * (components/StarterBoard.tsx: shown first, "Use this board" or "Start
 * blank"), and a screen in no room the house board, so the screen does not
 * come up "has no board" a moment later.
 */

import { useEffect, useMemo, useState } from 'react';

import { api } from '../api';
import type { AccountInfo, DashboardSummary, PairWaiting, PanelInfo, RoomInfo, StarterChoice } from '../api';
import { tvHub, type TvInfo } from '../tvhub';
import { isWindowBoard } from '../lib/boards';
import { slugify } from '../lib/ids';
import { Button, Check, Field, Input, Note, Segmented, Select, Status } from './ui/ad';
import { Section } from './Shell';
import { useAction } from './action';
import { useServerOrigin } from '../lib/serverOrigin';
import { StarterBoard } from './StarterBoard';
import { t } from '../../src/core/i18n.js';

type Mode = 'new' | 'existing';
/** What a new screen shows: a board somebody touches, or a Frame's photos. */
type Shows = 'board' | 'frame';
/** What the Homeframe app is for (#90): a room's screen, or someone's own app. */
type Use = 'room' | 'personal';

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

/** A device picked from "Found on your network": its code, and what it calls itself. */
export interface Handed {
  code: string;
  label: string;
}

/** The name Someone's own app gets once its person is chosen. */
export function personalName(person: string, form?: PairWaiting['form']): string {
  return t(form === 'tablet' ? 'admin.personal.tabletName' : 'admin.personal.phoneName', { name: person });
}

export function PairByCode({ focus = false, onPaired, adopting, handed }: {
  focus?: boolean;
  onPaired?: () => void;
  adopting?: Adopting;
  handed?: Handed;
}) {
  const origin = useServerOrigin();
  useEffect(() => {
    if (focus) document.getElementById('code-add')?.scrollIntoView?.({ block: 'start' });
  }, [focus]);
  const [addressOk, setAddressOk] = useState(false);
  const [code, setCode] = useState(handed ? formatCode(handed.code) : '');
  /** The name last filled in from the person chosen: replaced when another is chosen, unless edited. */
  const [autoName, setAutoName] = useState('');
  const [setupKey, setSetupKey] = useState('');
  const [waiting, setWaiting] = useState<PairWaiting | null>(null);
  const [mode, setMode] = useState<Mode>('new');
  const [name, setName] = useState('');
  const [room, setRoom] = useState('');
  const [board, setBoard] = useState('');
  const [shows, setShows] = useState<Shows>('board');
  const [starter, setStarter] = useState<StarterChoice>('starter');
  const [house, setHouse] = useState<string | null>(null);
  const [existing, setExisting] = useState('');
  const [paired, setPaired] = useState<string | null>(null);
  const [use, setUse] = useState<Use>('room');
  const [owner, setOwner] = useState('');
  const [accounts, setAccounts] = useState<AccountInfo[]>([]);

  const [rooms, setRooms] = useState<RoomInfo[]>([]);
  const [panels, setPanels] = useState<PanelInfo[]>([]);
  const [tvs, setTvs] = useState<TvInfo[]>([]);
  const [boards, setBoards] = useState<DashboardSummary[]>([]);

  const find = useAction();
  const claim = useAction();

  useEffect(() => {
    api.listRooms().then(({ rooms: list }) => setRooms(list)).catch(() => undefined);
    api.listPanels().then(({ panels: list }) => setPanels(list)).catch(() => undefined);
    api.listDashboards().then(({ dashboards }) => setBoards(dashboards.filter(isWindowBoard))).catch(() => undefined);
    tvHub.listTvs().then(setTvs).catch(() => undefined);
    api.listUsers().then(({ users }) => setAccounts(users)).catch(() => undefined);
  }, []);

  const tv = waiting?.kind === 'tv';
  // The Homeframe app can be someone's own (#90): their board, no room.
  const app = waiting?.kind === 'tablet';
  const personal = app && use === 'personal';
  const chosenRoom = rooms.find((entry) => entry.id === room);
  // A room with no board: its starter board, shown before it is made. A
  // screen in no room and with no board of its own: the house board.
  // A Frame shows photos, never a board: it needs neither.
  const frame = !tv && !personal && mode === 'new' && shows === 'frame';
  const needsBoard = !tv && !frame && !personal && mode === 'new' && Boolean(room) && !board && !chosenRoom?.board_id;
  const needsHouse = !tv && !frame && !personal && mode === 'new' && !room && !board;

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
    setShows('board');
    setExisting('');
    setMode('new');
    setUse('room');
    setOwner('');
    setAutoName('');
  };

  const lookup = (typed = code) =>
    find.run('Looking for the screen…', async () => {
      setPaired(null);
      setAddressOk(false);
      const found = await api.pairLookup(typed);
      setWaiting(found);
      setUse(found.use === 'personal' ? 'personal' : 'room');
      return `Found ${found.kind_label.toLowerCase()} at ${found.address}.`;
    });

  // Picked from the list: look it up now, as if typed.
  useEffect(() => {
    if (handed) void lookup(formatCode(handed.code));
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once per code handed over
  }, [handed?.code]);

  const chooseOwner = (id: string) => {
    setOwner(id);
    const who = accounts.find((a) => a.id === id);
    if (who && (!name.trim() || name === autoName)) {
      const suggested = personalName(who.name, waiting?.form);
      setName(suggested);
      setAutoName(suggested);
    }
  };

  const setupPlain = setupKey.replace(/-/g, '');
  const needsSetupKey = Boolean(waiting?.setup_key);
  const elsewhere = Boolean(waiting?.relayed);
  const ready = waiting !== null && (!needsSetupKey || setupPlain.length === 8)
    && (!elsewhere || addressOk) && (!personal || Boolean(owner)) && (mode === 'existing'
    ? Boolean(existing)
    : Boolean(name.trim()) && (!tv || Boolean(room)));

  const pair = () =>
    claim.run('Pairing…', async () => {
      const key = {
        ...(needsSetupKey ? { setup_key: setupPlain } : {}),
        ...(elsewhere ? { confirm_address: true } : {}),
        ...(app ? { use, ...(personal ? { user_id: owner } : {}) } : {}),
      };
      const result = await api.pairClaim(mode === 'existing'
        ? { code, existing, ...key }
        : {
          code,
          id,
          name: name.trim(),
          ...(room && !personal ? { room_id: room } : {}),
          ...(board && !tv && !frame && !personal ? { dashboard_id: board } : {}),
          ...(frame ? { frame: true } : {}),
          ...key,
        });
      // The server gave the screen its room's starter board (or the house board)
      // as it paired; the choice made here is applied to it now, so nothing is
      // made for a pairing that failed.
      if (needsBoard) await api.makeStarter(room, starter).catch(() => undefined);
      else if (needsHouse && house === 'none' && starter === 'blank') {
        await api.makeStarter('house', 'blank').catch(() => undefined);
      }
      setPaired(result.name);
      reset();
      onPaired?.();
      return result.kind === 'tv'
        ? `${result.name} is paired. The TV app picks up its settings now.`
        : personal
          ? t('admin.personal.paired', { name: result.name, owner: accounts.find((a) => a.id === owner)?.name ?? owner })
        : result.frame
          ? t('admin.pair.paired.frame', { name: result.name })
          : `${result.name} is paired. The screen is opening its board now.`;
    });

  return (
    <Section
      id="code-add"
      title={adopting ? `Adopt ${adopting.label || 'the screen'}` : 'Enter the code on the screen'}
      hint={adopting
        ? 'The code proves you can see the screen, so nobody can adopt a screen they cannot see.'
        : 'The quickest way for any screen with a browser: no addresses, nothing typed on the screen.'}
    >
      <div className="hda-stack min-w-0 max-w-(--measure)">
        {adopting ? (
          <p className="m-0">
            The screen at {adopting.address} shows a code like <strong>ACD-3FG</strong> on its screen. Type it here.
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
        {paired && !waiting && <Note tone="ok">{t('admin.pair.isPaired', { name: paired })}</Note>}

        {waiting && (
          <>
            <Note tone="accent">
              <strong>{waiting.kind_label}</strong>
              {waiting.label ? <> — “<bdi>{waiting.label}</bdi>”</> : null} at {waiting.address}.
              {' '}The code works for {Math.max(1, Math.round(waiting.expires_in / 60))} more minutes.
              {handed ? <>{' '}{t('admin.pair.handedCheck', { code })}</> : null}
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
            {app ? (
              <Field
                label={t('admin.personal.use.label')}
                as="div"
                hint={personal
                  ? t('admin.personal.use.personalHint')
                  : t('admin.personal.use.roomHint')}
              >
                <Segmented<Use>
                  label={t('admin.personal.use.label')}
                  value={use}
                  onChange={setUse}
                  options={[
                    { value: 'room', label: t('admin.personal.use.room') },
                    { value: 'personal', label: t('admin.personal.use.personal') },
                  ]}
                />
              </Field>
            ) : null}
            {personal ? (
              <Field label={t('admin.personal.whose.label')} hint={accounts.length ? undefined : t('admin.personal.whose.none')}>
                <Select value={owner} onChange={(event) => chooseOwner(event.target.value)}>
                  <option value="">{t('admin.personal.whose.choose')}</option>
                  {accounts.map((entry) => <option key={entry.id} value={entry.id}>{entry.name}</option>)}
                </Select>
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
            {mode === 'new' && !tv && !personal ? (
              <Field
                label={t('admin.pair.shows.label')}
                as="div"
                hint={shows === 'frame' ? t('admin.pair.shows.frameHint') : undefined}
              >
                <Segmented<Shows>
                  label={t('admin.pair.shows.label')}
                  value={shows}
                  onChange={setShows}
                  options={[
                    { value: 'board', label: t('admin.pair.shows.board') },
                    { value: 'frame', label: t('admin.pair.shows.frame') },
                  ]}
                />
              </Field>
            ) : null}
            {mode === 'new' ? (
              <div className="hda-fields hda-fields--pair">
                <Field label="Name" hint={name.trim() ? `Its id will be ${id}.` : undefined}>
                  <Input
                    value={name}
                    placeholder={tv ? 'Den TV' : personal
                      ? t(waiting?.form === 'tablet' ? 'admin.personal.namePlaceholder.tablet' : 'admin.personal.namePlaceholder.phone')
                      : 'Hall screen'}
                    onChange={(event) => setName(event.target.value)}
                  />
                </Field>
                {!personal && <Field label="Room">
                  <Select value={room} onChange={(event) => setRoom(event.target.value)}>
                    <option value="">{tv ? 'Choose a room' : '—'}</option>
                    {rooms.map((entry) => <option key={entry.id} value={entry.id}>{entry.name}</option>)}
                  </Select>
                </Field>}
                {!tv && !frame && !personal && (
                  <Field label="Board" hint="Empty: the room's board.">
                    <Select value={board} onChange={(event) => setBoard(event.target.value)}>
                      <option value="">The room’s board</option>
                      {boards.map((entry) => <option key={entry.id} value={entry.id}>{entry.name}</option>)}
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
            {mode === 'new' && (needsBoard || needsHouse) ? (
              <div className="grid gap-2xs">
                <p className="m-0 text-sm font-semibold">{t('admin.starter.pair.label')}</p>
                <StarterBoard key={room || 'house'} scope={room || 'house'} deferred choice={starter} onChoose={setStarter} onState={room ? undefined : setHouse} />
              </div>
            ) : null}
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
