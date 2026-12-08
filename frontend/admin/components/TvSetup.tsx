/**
 * Adding a TV, as a guide: the room, which kind of TV it is, the TV's own menus
 * (Developer options, then debugging), its address, a live connection check,
 * keeping that connection, installing Homeframe and waiting for its first
 * check-in. Written for someone who has never heard of ADB: every step is a
 * heading, a few short lines with the exact names the TV's menus use, and
 * Back/Next.
 *
 * Two families, two ways in. An NVIDIA Shield or an older Android TV has
 * "Network debugging" on port 5555 and asks on screen whether to allow this
 * computer. A Google TV (Chromecast with Google TV, Google TV Streamer) has
 * "Wireless debugging": it is paired once with a 6-digit code on a short-lived
 * port, then reached on the port its Wireless debugging screen shows.
 *
 * Installing is discovery (read-only; it saves the backup that "Restore Google
 * home" and the install itself need), then deploy, then make-default — the
 * same three routes the TV's page has buttons for. A TV half set up is resumed
 * from its page: the choices made so far are kept in this browser.
 */

import { useCallback, useEffect, useState } from 'react';

import { api, ApiError, type RoomInfo } from '../api';
import { tvHub, type AdbAction, type AdbCheck, type TvInfo } from '../tvhub';
import { Button, Field, Input, Note, Select, Status } from './ui/ad';
import { Section } from './Shell';
import { GuideStep, On } from './guide/GuideStep';
import { useAction } from './action';
import { isolate } from '../../src/core/format.js';
import { t } from '../../src/core/i18n.js';

export type Device = 'shield' | 'google';

type Step = 'room' | 'device' | 'developer' | 'debugging' | 'address' | 'connect' | 'keep' | 'install' | 'done';
const STEPS: Step[] = ['room', 'device', 'developer', 'debugging', 'address', 'connect', 'keep', 'install', 'done'];

/** Slow enough not to queue adb up, fast enough that pressing OK on the TV shows at once. */
export const CHECK_MS = 2000;
/** The first check-in follows a restart of the app, so a little slower. */
export const CHECKIN_MS = 3000;
/** How long the guide waits on the TV, at either end, before offering to try again. */
export const PATIENCE_MS = 3 * 60_000;

export interface Address {
  ip: string;
  port: number;
}

/** "192.0.2.120" or "192.0.2.120:37123"; null when it is not an address. */
export function parseAddress(text: string, defaultPort: number | null): Address | null {
  const match = /^\s*([A-Za-z0-9.-]+)(?::(\d{1,5}))?\s*$/.exec(text);
  const [, ip, given] = match ?? [];
  if (!ip) return null;
  const port = given ? Number(given) : defaultPort;
  if (!port || port > 65535) return null;
  return { ip, port };
}

const message = (cause: unknown) =>
  cause instanceof ApiError ? cause.message : String(cause instanceof Error ? cause.message : cause);

/** What went wrong, said as what to do about it. The server's words stay at the end for a helper. */
export function plainError(text: string): string {
  const said = text.toLowerCase();
  if (said.includes('no apk')) {
    return 'The TV app has not been uploaded to this server yet. Upload it under "The TV app" (Upload APK), then try again.';
  }
  if (said.includes('ha-tv-token')) {
    return 'This server is missing the Home Assistant token it hands the TVs. Whoever set up the server needs to add it.';
  }
  if (said.includes('wrong password') || said.includes('6 digits')) {
    return 'The TV did not accept that code. Check the code and the IP address & Port, or close the box on the TV and pair again for a new code.';
  }
  if (said.includes('allow') || said.includes('unauthorized') || said.includes('not authorized')) {
    return 'The TV is not letting this computer in. Go back to "Connect" and accept on the TV.';
  }
  if (said.includes('timed out') || said.includes('connect') || said.includes('did not answer')) {
    return 'The TV stopped answering. Check it is switched on and on a network this server can reach, then try again.';
  }
  return `Something went wrong (${text}). Try again; if it keeps happening, the TV's page has the same steps one by one.`;
}

/** The guide's progress for a TV, kept in this browser so a half-set-up TV can be resumed. */
interface Saved {
  step?: Step;
  device?: Device;
  address?: string;
}

const savedKey = (id: string) => `hda-tv-setup:${id}`;

function readSaved(id: string): Saved {
  try {
    return JSON.parse(window.localStorage.getItem(savedKey(id)) ?? '{}') as Saved;
  } catch {
    return {};
  }
}

function writeSaved(id: string, saved: Saved | null) {
  try {
    if (saved) window.localStorage.setItem(savedKey(id), JSON.stringify(saved));
    else window.localStorage.removeItem(savedKey(id));
  } catch {
    // Private windows refuse storage: resuming then starts from the device step.
  }
}

export type CheckState =
  | AdbCheck
  | { state: 'checking' }
  | { state: 'timeout' }
  | { state: 'error'; message: string };

/**
 * Asks the server where the TV stands every CHECK_MS, one request at a time,
 * until it is ready, the guide leaves the step, or PATIENCE_MS passes.
 */
export function useTvCheck(id: string, address: Address | null, active: boolean) {
  const [check, setCheck] = useState<CheckState>({ state: 'checking' });
  const [round, setRound] = useState(0);
  const ip = address?.ip;
  const port = address?.port;
  useEffect(() => {
    if (!active || !ip) return undefined;
    let live = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const started = Date.now();
    setCheck({ state: 'checking' });
    const poll = async () => {
      let next: CheckState;
      try {
        next = await tvHub.adbCheck(id, { ip, port });
      } catch (cause) {
        next = { state: 'error', message: message(cause) };
      }
      if (!live) return;
      setCheck(next);
      if (next.state === 'ready') return;
      if (Date.now() - started >= PATIENCE_MS) {
        setCheck({ state: 'timeout' });
        return;
      }
      timer = setTimeout(() => void poll(), CHECK_MS);
    };
    void poll();
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [id, ip, port, active, round]);
  const retry = useCallback(() => setRound((value) => value + 1), []);
  return { check, retry };
}

/** The live line on the Connect step: what is happening and what to do about it. */
export function CheckMessage({ check, device }: { check: CheckState; device: Device }) {
  const setting = device === 'shield' ? 'Network debugging' : 'Wireless debugging';
  switch (check.state) {
    case 'checking':
      return <Note>Looking for the TV…</Note>;
    case 'unreachable':
      return (
        <Note tone="alert">
          <strong>Can't reach the TV yet.</strong> Check the address, and that {setting} is still on. Still trying…
        </Note>
      );
    case 'unauthorized':
      return (
        <Note tone="accent">
          <strong>Waiting for you to accept on the TV.</strong> Tick "Always allow from this computer", then press OK.
        </Note>
      );
    case 'offline':
      return <Note>The TV answered and is getting ready… </Note>;
    case 'ready':
      return <Note tone="ok"><strong>Connected</strong> to {check.model || 'the TV'}.</Note>;
    case 'timeout':
      return <Note tone="alert">The TV did not answer for a few minutes. Check it is on and the steps before this one, then try again.</Note>;
    case 'error':
      return <Note tone="alert">{t('admin.tvSetup.errorTrying', { message: plainError(check.message) })}</Note>;
  }
}

/** One step of this guide: the shared step, counted against this guide's steps. */
function Step(props: Omit<Parameters<typeof GuideStep>[0], 'total' | 'labelId'>) {
  return <GuideStep total={STEPS.length} labelId="tv-setup-step" {...props} />;
}

const DEVICES: { value: Device; title: string; detail: string }[] = [
  { value: 'shield', title: 'NVIDIA Shield or another Android TV', detail: 'Uses "Network debugging".' },
  { value: 'google', title: 'Google TV', detail: 'Chromecast with Google TV or Google TV Streamer. Uses "Wireless debugging" and a pairing code.' },
];

const INSTALL: [AdbAction, string][] = [
  ['discover', "Saving the TV's current settings"],
  ['deploy', 'Installing the TV app (about a minute)'],
  ['make-default', 'Making it the home screen'],
];

/**
 * The guide. Without `tv` it starts at the room and creates the TV; with one it
 * picks up where this browser left it (or at the device step).
 */
export function TvSetup({ tv, foundAt, onAdded, onClose }: {
  tv?: TvInfo;
  /** Where a TV found on the network is ("ip", or "ip:port" when Wireless debugging is on). */
  foundAt?: string;
  onAdded?: () => void;
  onClose?: () => void;
}) {
  const [created, setCreated] = useState<{ id: string; name: string } | null>(tv ? { id: tv.id, name: tv.name } : null);
  // Read once: afterwards the guide's own state is the truth and is written back.
  const [saved] = useState<Saved>(() => (tv ? readSaved(tv.id) : {}));
  /** The Connect step's answer: Keep the connection says so when the TV already keeps it. */
  const [readyCheck, setReadyCheck] = useState<AdbCheck | null>(null);
  const [step, setStep] = useState<Step>(
    tv ? saved.step && saved.step !== 'room' ? saved.step : tv.last_ip ? 'connect' : 'device' : 'room',
  );
  const [device, setDevice] = useState<Device | null>(
    saved.device ?? (tv?.last_ip ? (tv.adb_port === 5555 ? 'shield' : 'google') : null)
      // Wireless debugging's own port is a Google TV's way in.
      ?? (foundAt?.includes(':') ? 'google' : null),
  );
  const [addressText, setAddressText] = useState(
    saved.address ?? (tv?.last_ip ? (tv.adb_port === 5555 ? tv.last_ip : `${tv.last_ip}:${tv.adb_port}`) : foundAt ?? ''),
  );

  const id = created?.id ?? '';
  const address = parseAddress(addressText, device === 'shield' ? 5555 : null);

  useEffect(() => {
    if (id && step !== 'room' && step !== 'done') writeSaved(id, { step, device: device ?? undefined, address: addressText });
  }, [id, step, device, addressText]);

  const go = (to: Step) => setStep(to);
  const at = STEPS.indexOf(step) + 1;
  const prev = (to: Step) => () => go(to);

  return (
    <div className="hda-stack min-w-0 max-w-(--measure)" data-step={step}>
      {step === 'room' && <RoomStep number={at} onCreated={(made) => { setCreated(made); onAdded?.(); go('device'); }} />}

      {step === 'device' && (
        <Step
          number={at}
          title="Which TV is it?"
          lines={['Pick the box or TV that Homeframe goes on. The steps after this one follow its menus.']}
          next={() => go('developer')}
          nextDisabled={!device}
          // A TV this guide just created stays created: going back would add it twice.
          back={tv ? onClose : undefined}
        >
          <div className="grid gap-sm [grid-template-columns:repeat(auto-fit,minmax(min(14rem,100%),1fr))]" role="radiogroup" aria-label="Which TV">
            {DEVICES.map((option) => (
              <button
                key={option.value}
                type="button"
                role="radio"
                aria-checked={device === option.value}
                className={`hda-surface grid gap-2xs text-start ${device === option.value ? 'ring-2 ring-accent' : ''}`}
                onClick={() => setDevice(option.value)}
              >
                <span className="font-semibold text-ink">{option.title}</span>
                <span className="hda-dim hda-small">{option.detail}</span>
              </button>
            ))}
          </div>
        </Step>
      )}

      {step === 'developer' && device && (
        <Step
          number={at}
          title="Turn on Developer options"
          lines={device === 'shield'
            ? [<>On the TV, open <On>Settings → Device Preferences → About</On>.</>,
              <>Select <On>Build</On> 7 times, until it says you are a developer.</>]
            : [<>On the TV, open <On>Settings → System → About</On>.</>,
              <>Select <On>Android TV OS build</On> 7 times, until it says you are a developer.</>]}
          back={prev('device')}
          next={() => go('debugging')}
        />
      )}

      {step === 'debugging' && device === 'shield' && (
        <Step
          number={at}
          title="Turn on Network debugging"
          lines={[<>Go back and open <On>Settings → Device Preferences → Developer options</On>.</>,
            <>Turn on <On>USB debugging</On>, then <On>Network debugging</On>.</>]}
          back={prev('developer')}
          next={() => go('address')}
        />
      )}
      {step === 'debugging' && device === 'google' && (
        <PairStep
          number={at}
          id={id}
          onAddress={(ip) => { if (!addressText) setAddressText(ip); }}
          back={prev('developer')}
          next={() => go('address')}
        />
      )}

      {step === 'address' && device && (
        <Step
          number={at}
          title={device === 'shield' ? "Find the TV's IP address" : "Find the TV's IP address & Port"}
          lines={device === 'shield'
            ? [<>On the TV, open <On>Settings → Network & Internet</On> and select your Wi-Fi network.</>,
              <>Type the <On>IP address</On> it shows.</>]
            : [<>Go back to the <On>Wireless debugging</On> screen on the TV.</>,
              <>Type the <On>IP address & Port</On> shown there. It is not the one from the pairing box.</>]}
          back={prev('debugging')}
          next={() => go('connect')}
          nextDisabled={!address}
        >
          <Field
            label={device === 'shield' ? 'IP address' : 'IP address & Port'}
            // Just the IP so far (carried over from pairing) is a step short, not a mistake.
            hint={!address && parseAddress(addressText, 1) ? 'Now add the port: a colon and the number after it.' : undefined}
            error={addressText.trim() && !parseAddress(addressText, 1)
              ? device === 'shield' ? 'Four numbers with dots, like 192.0.2.120.' : 'The address, a colon and the port, like 192.0.2.120:37123.'
              : undefined}
          >
            <Input
              mono
              inputMode="decimal"
              autoComplete="off"
              value={addressText}
              placeholder={device === 'shield' ? '192.0.2.120' : '192.0.2.120:37123'}
              onChange={(event) => setAddressText(event.target.value)}
            />
          </Field>
        </Step>
      )}

      {step === 'connect' && device && address && (
        <ConnectStep
          number={at}
          id={id}
          device={device}
          address={address}
          back={prev('address')}
          next={(check) => { setReadyCheck(check); go('keep'); }}
        />
      )}
      {step === 'connect' && !(device && address) && (
        <Step number={at} title="Connect" lines={['Pick the TV and its address first.']} next={() => go('device')} nextLabel="Start again" />
      )}

      {step === 'keep' && address && (
        <KeepStep number={at} id={id} address={address} known={readyCheck?.keeps_authorization} back={prev('connect')} next={() => go('install')} />
      )}

      {step === 'install' && address && (
        <InstallStep number={at} id={id} address={address} back={prev('keep')} next={() => { writeSaved(id, null); go('done'); }} />
      )}
      {(step === 'keep' || step === 'install') && !address && (
        <Step number={at} title="Connect first" lines={["This TV's address is missing."]} next={() => go('address')} nextLabel="Back to the address" />
      )}

      {step === 'done' && <DoneStep number={at} id={id} name={created?.name ?? ''} onClose={onClose} />}
    </div>
  );

}

function RoomStep({ number, onCreated }: { number: number; onCreated: (made: { id: string; name: string }) => void }) {
  // A TV's room is one of the house's rooms (Home Assistant's areas), the same
  // list the walls use; its id is the room's, which the TV app and HA's
  // scripts key off.
  const [rooms, setRooms] = useState<RoomInfo[] | null>(null);
  const [roomsError, setRoomsError] = useState<string | null>(null);
  const [room, setRoom] = useState('');
  const [name, setName] = useState('');
  // Another TV to start from: its layout, apps, cameras and calendars, with
  // this room's own lights and speaker read from the house.
  const [others, setOthers] = useState<TvInfo[]>([]);
  const [copyFrom, setCopyFrom] = useState('');
  const { status, run, busy } = useAction();
  useEffect(() => {
    tvHub.listTvs().then(setOthers).catch(() => undefined);
    api.listRooms().then(({ rooms: list }) => {
      setRooms(list);
      if (list[0]) { setRoom(list[0].id); setName(`${list[0].name} TV`); }
    }).catch((cause: Error) => {
      setRooms([]);
      setRoomsError(cause.message);
    });
  }, []);

  const add = () =>
    run('Adding…', async () => {
      try {
        await tvHub.createTv({ id: room, room, name: name.trim(), copy_from: copyFrom || undefined });
      } catch (cause) {
        if (cause instanceof ApiError && cause.status === 409) {
          throw new Error(`There is already a TV in ${rooms?.find((entry) => entry.id === room)?.name ?? room}. Open it from the list to carry on setting it up.`);
        }
        throw cause;
      }
      onCreated({ id: room, name: name.trim() });
      return `${isolate(name.trim())} added.`;
    });

  return (
    <Step
      number={number}
      title="Which room is the TV in?"
      lines={['One TV per room. The name is what this page calls it.']}
    >
      <div className="hda-fields hda-fields--pair">
        <Field label="Room">
          <Select
            value={room}
            onChange={(event) => {
              setRoom(event.target.value);
              setName(`${rooms?.find((entry) => entry.id === event.target.value)?.name ?? event.target.value} TV`);
            }}
            disabled={!rooms?.length}
          >
            {(rooms ?? []).map((entry) => <option key={entry.id} value={entry.id}>{entry.name}</option>)}
          </Select>
        </Field>
        <Field label="Name">
          <Input value={name} onChange={(event) => setName(event.target.value)} />
        </Field>
        {others.length > 0 && (
          <Field label="Start from" hint="Another TV’s layout, apps, cameras and calendars. The room’s own lights and speaker come from Home Assistant either way.">
            <Select value={copyFrom} onChange={(event) => setCopyFrom(event.target.value)}>
              <option value="">What Home Assistant and Frigate have</option>
              {others.map((other) => <option key={other.id} value={other.id}>{t('admin.tvSetup.copyOf', { name: other.name })}</option>)}
            </Select>
          </Field>
        )}
      </div>
      <div className="hda-row">
        <Button variant="primary" findable disabled={busy || !name.trim() || !room} state={busy ? 'loading' : 'idle'} onClick={add}>
          {busy ? 'Adding…' : 'Next'}
        </Button>
        <Status
          status={status ?? (roomsError
            ? { tone: 'error', message: `Could not read the rooms: ${roomsError}` }
            : rooms?.length === 0 ? { tone: 'error', message: 'No rooms yet. Add one under Rooms first.' } : null)}
          className="hda-grow"
        />
      </div>
    </Step>
  );
}

function PairStep({ number, id, onAddress, back, next }: {
  number: number;
  id: string;
  onAddress: (ip: string) => void;
  back: () => void;
  next: () => void;
}) {
  const [where, setWhere] = useState('');
  const [code, setCode] = useState('');
  const [paired, setPaired] = useState(false);
  const { status, run, busy } = useAction();
  const target = parseAddress(where, null);
  const pair = () =>
    target && run('Pairing…', async () => {
      try {
        await tvHub.adbPair(id, { ip: target.ip, pair_port: target.port, code: code.trim() });
      } catch (cause) {
        throw new Error(plainError(message(cause)));
      }
      setPaired(true);
      onAddress(target.ip);
      return 'Paired. The box on the TV closes by itself.';
    });
  return (
    <Step
      number={number}
      title="Turn on Wireless debugging and pair"
      lines={[<>Go back and open <On>Settings → System → Developer options → Wireless debugging</On>, and turn it on.</>,
        <>Select <On>Pair device with pairing code</On>.</>,
        <>Type the <On>IP address & Port</On> and the <On>Wi-Fi pairing code</On> it shows.</>]}
      back={back}
      next={next}
      nextDisabled={!paired}
    >
      <div className="hda-fields hda-fields--pair">
        <Field label="IP address & Port" error={where.trim() && !target ? 'Like 192.0.2.120:41234.' : undefined}>
          <Input mono inputMode="decimal" autoComplete="off" value={where} placeholder="192.0.2.120:41234" onChange={(event) => setWhere(event.target.value)} />
        </Field>
        <Field label="Wi-Fi pairing code">
          <Input
            mono
            inputMode="numeric"
            autoComplete="one-time-code"
            maxLength={6}
            value={code}
            placeholder="123456"
            onChange={(event) => setCode(event.target.value.replace(/\D/g, ''))}
          />
        </Field>
      </div>
      <div className="hda-row">
        <Button findable disabled={busy || !target || code.length !== 6} state={busy ? 'loading' : 'idle'} onClick={() => void pair()}>
          {busy ? 'Pairing…' : 'Pair'}
        </Button>
        {!paired && <Button variant="quiet" onClick={() => setPaired(true)}>It is already paired</Button>}
        <Status status={status} className="hda-grow" />
      </div>
    </Step>
  );
}

function ConnectStep({ number, id, device, address, back, next }: {
  number: number;
  id: string;
  device: Device;
  address: Address;
  back: () => void;
  next: (check: AdbCheck) => void;
}) {
  const { check, retry } = useTvCheck(id, address, true);
  return (
    <Step
      number={number}
      title="Connect to the TV"
      lines={[
        <>Connecting to <On>{address.ip}{device === 'google' ? `:${address.port}` : ''}</On>. Keep the TV on.</>,
        ...(device === 'shield' ? ['When the TV asks, allow this computer.'] : []),
      ]}
      back={back}
      next={check.state === 'ready' ? () => next(check) : undefined}
    >
      <CheckMessage check={check} device={device} />
      {check.state === 'timeout' && <div><Button onClick={retry}>Try again</Button></div>}
    </Step>
  );
}

function KeepStep({ number, id, address, known, back, next }: {
  number: number;
  id: string;
  address: Address;
  known: boolean | undefined;
  back: () => void;
  next: () => void;
}) {
  const [kept, setKept] = useState<boolean | null>(known ? true : null);
  const { status, run, busy } = useAction();
  const keep = () =>
    run('Changing the setting…', async () => {
      let result = false;
      try {
        result = (await tvHub.adbKeepAuthorized(id, address)).keeps_authorization;
      } catch {
        result = false;
      }
      setKept(result);
      return result ? 'Done. The TV will remember this computer.' : 'The TV would not take it from here.';
    });
  return (
    <Step
      number={number}
      title="Keep the connection"
      lines={['Android forgets this computer after 7 days without a visit, and the TV would ask again.',
        'Turning that off means you never have to accept on the TV again.']}
      back={back}
      next={next}
      nextLabel={kept ? 'Next' : 'Skip'}
    >
      {kept === true && <Note tone="ok">The TV will remember this computer.</Note>}
      {kept === null && (
        <div className="hda-row">
          <Button variant="primary" disabled={busy} state={busy ? 'loading' : 'idle'} onClick={() => void keep()}>
            {busy ? 'Changing…' : 'Keep it connected'}
          </Button>
          <Status status={status} className="hda-grow" />
        </div>
      )}
      {kept === false && (
        <Note tone="accent">
          Do it on the TV instead: open <On>Developer options</On> and turn on <On>Disable adb authorization timeout</On>.
        </Note>
      )}
    </Step>
  );
}

type Progress = 'waiting' | 'running' | 'done' | 'failed';

/**
 * The first TV install tells the server where it is, when the admin was opened
 * on a plain LAN address: that address at the TVs' port is what a TV needs.
 * A name (a proxy's, say) may not reach the TVs' port, so it is left for
 * Setup → Network, and the install says so.
 */
async function rememberServerAddress(): Promise<void> {
  try {
    const link = await api.getTvConnection();
    const suggested = link.suggested_lan_url;
    if (!link.lan_url && /^http:\/\/\d{1,3}(\.\d{1,3}){3}:\d+$/.test(suggested)) {
      await api.saveTvConnection({ lan_url: suggested });
    }
  } catch {
    // The install's own answer names what is missing.
  }
}

function InstallStep({ number, id, address, back, next }: {
  number: number;
  id: string;
  address: Address;
  back: () => void;
  next: () => void;
}) {
  const [progress, setProgress] = useState<Progress[]>(INSTALL.map(() => 'waiting'));
  const [error, setError] = useState<string | null>(null);
  const running = progress.includes('running');
  const install = async () => {
    setError(null);
    await rememberServerAddress();
    const marks: Progress[] = INSTALL.map(() => 'waiting');
    for (const [index, [what]] of INSTALL.entries()) {
      marks[index] = 'running';
      setProgress([...marks]);
      try {
        await tvHub.adb(id, what, { ip: address.ip, port: address.port });
      } catch (cause) {
        marks[index] = 'failed';
        setProgress([...marks]);
        setError(plainError(message(cause)));
        return;
      }
      marks[index] = 'done';
      setProgress([...marks]);
    }
    next();
  };
  const mark = { waiting: '', running: '…', done: ' ✓', failed: ' ✕' };
  return (
    <Step
      number={number}
      title="Install Homeframe"
      lines={['This puts the TV app on the TV and makes it the home screen. The Google home screen stays installed.']}
      back={running ? undefined : back}
    >
      <ol className="m-0 grid gap-2xs ps-[1.4em] text-sm text-ink-2" aria-live="polite" aria-label="Install progress">
        {INSTALL.map(([what, label], index) => {
          const at = progress[index] ?? 'waiting';
          return (
            <li key={what} className={at === 'running' ? 'text-ink' : undefined} data-progress={at}>
              {label}{mark[at]}
            </li>
          );
        })}
      </ol>
      {error && <Note tone="alert">{error}</Note>}
      <div className="hda-row">
        <Button variant="primary" disabled={running} state={running ? 'loading' : 'idle'} onClick={() => void install()}>
          {running ? 'Installing…' : error ? 'Try again' : 'Install'}
        </Button>
      </div>
    </Step>
  );
}

function DoneStep({ number, id, name, onClose }: { number: number; id: string; name: string; onClose?: () => void }) {
  const [tv, setTv] = useState<TvInfo | null>(null);
  const [late, setLate] = useState(false);
  const [round, setRound] = useState(0);
  const arrived = Boolean(tv?.online && tv.app_version);
  useEffect(() => {
    let live = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const started = Date.now();
    setLate(false);
    const poll = async () => {
      let latest: TvInfo | null = null;
      try {
        latest = await tvHub.getTv(id);
      } catch {
        // A blip while the server restarts is not the TV's answer; ask again.
      }
      if (!live) return;
      if (latest) setTv(latest);
      if (latest?.online && latest.app_version) return;
      if (Date.now() - started >= PATIENCE_MS) {
        setLate(true);
        return;
      }
      timer = setTimeout(() => void poll(), CHECKIN_MS);
    };
    void poll();
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [id, round]);

  if (arrived && tv) {
    return (
      <Step number={number} title={`${isolate(tv.name || name)} is set up`} lines={[`Homeframe ${tv.app_version} is running and checked in. Press Home on the remote to see it.`]}>
        <div className="hda-row">
          <Button variant="primary" onClick={() => { window.location.hash = `#/screens/tv/${id}`; }}>Open its settings</Button>
          {onClose && <Button variant="quiet" onClick={onClose}>Close</Button>}
        </div>
      </Step>
    );
  }
  return (
    <Step
      number={number}
      title="Waiting for the TV to check in"
      lines={['Homeframe is starting on the TV. This usually takes under a minute.']}
    >
      {late ? (
        <>
          <Note tone="alert">The TV has not checked in yet. Make sure it is on and showing Homeframe, then check again.</Note>
          <div><Button onClick={() => setRound((value) => value + 1)}>Check again</Button></div>
        </>
      ) : <Note>{t('admin.tvSetup.waitingFor', { name: name || t('admin.tvSetup.theTv') })}</Note>}
    </Step>
  );
}

/** The Screens page's "Add a TV": the guide, from the room on. */
export function AddTv({ onAdded, prefill }: { onAdded: () => void; prefill?: { address: string; round: number } }) {
  const [key, setKey] = useState(0);
  return (
    <Section id="tv-add" title="Add a TV" hint="A step-by-step guide: about ten minutes with the TV's remote in your hand.">
      <TvSetup key={`${key}:${prefill?.round ?? 0}`} foundAt={prefill?.address} onAdded={onAdded} onClose={() => setKey((value) => value + 1)} />
    </Section>
  );
}
