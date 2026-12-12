/**
 * Adding an Android tablet that runs the Homeframe app, as a guide: what you
 * need, the tablet's own menus (Developer options, then Wireless debugging),
 * pairing with the code it shows, installing the app, handing it this server
 * and its token, making it the home screen, the optional device owner, and a
 * look at the screen. Written in the TV guide's voice: every step a heading,
 * a few short lines with the names the tablet's menus use, and Back/Next.
 *
 * The same guide switches a Fully Kiosk tablet to the app: it keeps the
 * panel's id, room and board, and the app's first report turns the panel from
 * `fully` into an `agent` (backend panels/android.py). Fully stays installed.
 *
 * The panel's token never reaches this page: the server mints it and hands it
 * to the tablet over ADB. A tablet half set up is resumed from where this
 * browser left it.
 */

import { useCallback, useEffect, useState } from 'react';

import { api, ApiError, type PanelInfo, type RoomInfo, type TabletCheck } from '../api';
import { Button, Field, Input, Note, Select, Status } from './ui/ad';
import { Section } from './Shell';
import { GuideStep, On } from './guide/GuideStep';
import { useAction } from './action';
import { parseAddress, type Address } from './TvSetup';
import { isolate } from '../../src/core/format.js';
import { t } from '../../src/core/i18n.js';
import type { OwnedDevice } from '../api/panels';

type Step = 'screen' | 'need' | 'debugging' | 'pair' | 'install' | 'provision' | 'home' | 'owner' | 'check';
const STEPS: Step[] = ['screen', 'need', 'debugging', 'pair', 'install', 'provision', 'home', 'owner', 'check'];

/** How often the guide asks whether the app has reported, and for how long. */
export const REPORT_MS = 3000;
export const PATIENCE_MS = 3 * 60_000;

const message = (cause: unknown) =>
  cause instanceof ApiError ? cause.message : String(cause instanceof Error ? cause.message : cause);

/** What went wrong, said as what to do about it. The server's words stay at the end for a helper. */
export function tabletError(text: string): string {
  const said = text.toLowerCase();
  if (said.includes('no tablet apk')) {
    return 'The tablet app is not on this server yet. Upload it here (Upload the app), then try again.';
  }
  if (said.includes('wrong password') || said.includes('6 digits')) {
    return 'The tablet did not accept that code. Check the code and both addresses, or close the box on the tablet and pair again for a new code.';
  }
  if (said.includes('unauthorized') || said.includes('not authorized') || said.includes('allow')) {
    return 'The tablet is not letting this server in. Go back to "Pair" and pair again.';
  }
  if (said.includes('timed out') || said.includes('connect') || said.includes('did not answer')) {
    return 'The tablet stopped answering. Check it is awake, on a network this server can reach, and that Wireless debugging is still on.';
  }
  return `Something went wrong (${text}). Try again; if it keeps happening, start the step again.`;
}

/** The guide's progress for a tablet, kept in this browser so it can be resumed. */
interface Saved {
  step?: Step;
  address?: string;
}

const savedKey = (id: string) => `hda-tablet-setup:${id}`;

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
    // Private windows refuse storage: resuming then starts at the first step.
  }
}

function Step(props: Omit<Parameters<typeof GuideStep>[0], 'total' | 'labelId'>) {
  return <GuideStep total={STEPS.length} labelId="tablet-setup-step" {...props} />;
}

/** The live line after pairing: where the tablet stands. */
export function TabletCheckMessage({ check }: { check: TabletCheck | null }) {
  if (!check) return null;
  switch (check.state) {
    case 'ready':
      return <Note tone="ok"><strong>Connected</strong> to {check.model || 'the tablet'}.</Note>;
    case 'unauthorized':
      return <Note tone="accent">The tablet is asking. Pair again with a fresh code.</Note>;
    case 'offline':
      return <Note>The tablet answered and is getting ready… Check again in a moment.</Note>;
    default:
      return (
        <Note tone="alert">
          <strong>Can't reach the tablet.</strong> Check the IP address & Port on the Wireless debugging screen, and that it is still on.
        </Note>
      );
  }
}

/**
 * The guide. Without `panel` it starts by naming the screen and creates it;
 * with one (a re-install, or a Fully tablet switching to the app) it picks up
 * where this browser left it.
 */
export function TabletSetup({ panel, foundAt, onAdded, onClose }: {
  panel?: PanelInfo;
  /** Where a tablet found on the network answers Wireless debugging ("ip:port"). */
  foundAt?: string;
  onAdded?: () => void;
  onClose?: () => void;
}) {
  const [made, setMade] = useState<{ id: string; name: string } | null>(panel ? { id: panel.id, name: panel.name } : null);
  const [saved] = useState<Saved>(() => (panel ? readSaved(panel.id) : {}));
  const [step, setStep] = useState<Step>(panel ? saved.step && saved.step !== 'screen' ? saved.step : 'need' : 'screen');
  const [addressText, setAddressText] = useState(saved.address ?? panel?.adb_address ?? foundAt ?? '');
  const id = made?.id ?? '';
  const address = parseAddress(addressText, null);
  const switching = panel?.kind === 'fully';
  // A device somebody already owned (#148): one that must keep the home app
  // it came with (a Shelly Wall Display) gets no home-app step and no owner step.
  const [devices, setDevices] = useState([] as OwnedDevice[]);
  const [deviceId, setDeviceId] = useState(panel?.device_model ?? '');
  useEffect(() => {
    let live = true;
    // Without the catalog the guide is the ordinary one.
    Promise.resolve()
      .then(() => api.ownedDevices())
      .then((body) => { if (live) setDevices((body?.devices ?? []).filter((one) => one.way === 'app')); })
      .catch(() => undefined);
    return () => { live = false; };
  }, []);
  const keepHome = Boolean(devices.find((one) => one.id === deviceId)?.keep_home);

  useEffect(() => {
    if (id && step !== 'screen' && step !== 'check') writeSaved(id, { step, address: addressText });
  }, [id, step, addressText]);

  const at = STEPS.indexOf(step) + 1;
  const go = (to: Step) => () => setStep(to);

  return (
    <div className="hda-stack min-w-0 max-w-(--measure)" data-step={step}>
      {step === 'screen' && <ScreenStep number={at} devices={devices} onCreated={(created, device) => { setMade(created); setDeviceId(device); onAdded?.(); setStep('need'); }} />}

      {step === 'need' && (
        <Step
          number={at}
          title={switching ? `Switch ${panel?.name ?? 'the tablet'} to the Homeframe app` : 'What you need'}
          lines={[
            'The tablet, on a network this server can reach, plugged in.',
            'Android 11 or newer: the setup uses its Wireless debugging.',
            'About ten minutes with the tablet in your hand.',
            ...(switching
              ? ['The screen keeps its name, room and board. Fully Kiosk stays installed: going back is choosing Fully as the home app again.']
              : []),
          ]}
          back={panel ? onClose : undefined}
          next={go('debugging')}
        />
      )}

      {step === 'debugging' && (
        <Step
          number={at}
          title="Turn on Wireless debugging"
          lines={[
            <>On the tablet, open <On>Settings → About tablet</On> and tap <On>Build number</On> 7 times, until it says you are a developer.</>,
            <>Open <On>Settings → System → Developer options</On> and turn on <On>Wireless debugging</On>.</>,
            <>Keep that screen open: the next step needs what it shows.</>,
          ]}
          back={go('need')}
          next={go('pair')}
        />
      )}

      {step === 'pair' && (
        <PairStep
          number={at}
          id={id}
          addressText={addressText}
          onAddress={setAddressText}
          back={go('debugging')}
          next={go('install')}
        />
      )}

      {step === 'install' && (
        <RunStep
          number={at}
          title="Install the Homeframe app"
          lines={['This puts the app on the tablet. Nothing else on it changes yet.']}
          label="Install"
          busyLabel="Installing (about a minute)…"
          action={async () => {
            const result = await api.tabletInstall(id, target(address));
            return `Installed ${result.apk}.`;
          }}
          extra={<UploadApp />}
          back={go('pair')}
          next={go('provision')}
        />
      )}

      {step === 'provision' && (
        <ProvisionStep number={at} id={id} address={address} switching={switching} back={go('install')} next={go('home')} />
      )}

      {step === 'home' && keepHome && (
        <RunStep
          number={at}
          title={t('admin.owned.tablet.keepHome.title')}
          lines={[t('admin.owned.tablet.keepHome.why'), t('admin.owned.tablet.keepHome.what')]}
          label={t('admin.owned.tablet.keepHome.action')}
          busyLabel={t('admin.owned.tablet.keepHome.busy')}
          action={async () => {
            const missing = await notGranted(id, address);
            return missing.length
              ? t('admin.owned.tablet.keepHome.missing', { missing: missing.join(', ') })
              : t('admin.owned.tablet.keepHome.done');
          }}
          back={go('provision')}
          next={go('check')}
        />
      )}

      {step === 'home' && !keepHome && (
        <RunStep
          number={at}
          title="Make it the home screen"
          lines={[
            'The app becomes the tablet’s home screen, and starts again by itself after a restart.',
            'It also gets what it needs on a wall: changing the screen’s brightness, staying awake on a charger, keeping Wireless debugging on so this server can update it, and the camera (used only if you turn on its security-camera stream).',
          ]}
          label="Make it the home screen"
          busyLabel="Setting up…"
          action={async () => {
            await api.tabletHome(id, target(address));
            const missing = await notGranted(id, address);
            return missing.length ? `Home screen set. Not granted: ${missing.join(', ')}.` : 'Home screen set, and everything granted.';
          }}
          back={go('provision')}
          next={go('owner')}
        />
      )}

      {step === 'owner' && !keepHome && <OwnerStep number={at} id={id} address={address} back={go('home')} next={go('check')} />}

      {step === 'check' && (
        <CheckStep
          number={at}
          id={id}
          name={made?.name ?? ''}
          back={go(keepHome ? 'home' : 'owner')}
          onDone={() => { writeSaved(id, null); onClose?.(); }}
        />
      )}
    </div>
  );
}

const target = (address: Address | null) => (address ? { ip: address.ip, port: address.port } : {});

/** Grants the app what it needs on a wall; the names of what Android did not give. */
async function notGranted(id: string, address: Address | null): Promise<string[]> {
  const granted = await api.tabletPermissions(id, target(address));
  return Object.entries(granted.granted).filter(([, ok]) => !ok).map(([name]) => name.replace(/_/g, ' '));
}

function ScreenStep({ number, devices, onCreated }: {
  number: number;
  devices: OwnedDevice[];
  onCreated: (made: { id: string; name: string }, device: string) => void;
}) {
  const [device, setDevice] = useState('');
  const [rooms, setRooms] = useState<RoomInfo[]>([]);
  const [room, setRoom] = useState('');
  const [id, setId] = useState('');
  const [name, setName] = useState('');
  const { status, run, busy } = useAction();
  useEffect(() => {
    api.listRooms().then(({ rooms: list }) => setRooms(list)).catch(() => undefined);
  }, []);
  const add = () =>
    run('Adding…', async () => {
      // The token this returns is not shown: the app is handed its own over ADB.
      await api.createPanel({ id: id.trim(), name: name.trim(), ...(room ? { room_id: room } : {}) });
      // Before any step that could make it the home app: the server refuses that for such a device.
      if (device) await api.updatePanel(id.trim(), { device_model: device });
      onCreated({ id: id.trim(), name: name.trim() }, device);
      return `${isolate(name.trim())} added.`;
    });
  return (
    <Step number={number} title="Name the tablet" lines={['The id is what the logs call it; the name is what this page calls it.']}>
      <div className="hda-fields hda-fields--pair">
        <Field label="Id">
          <Input mono value={id} placeholder="hall-tablet" onChange={(event) => setId(event.target.value)} />
        </Field>
        <Field label="Name">
          <Input value={name} placeholder="Hall tablet" onChange={(event) => setName(event.target.value)} />
        </Field>
        <Field label="Room">
          <Select value={room} onChange={(event) => setRoom(event.target.value)}>
            <option value="">—</option>
            {rooms.map((entry) => <option key={entry.id} value={entry.id}>{entry.name}</option>)}
          </Select>
        </Field>
        {devices.length > 0 ? (
          <Field label={t('admin.owned.tablet.device')} hint={t('admin.owned.tablet.device.hint')}>
            <Select value={device} onChange={(event) => setDevice(event.target.value)}>
              <option value="">{t('admin.owned.tablet.device.none')}</option>
              {devices.map((entry) => <option key={entry.id} value={entry.id}>{entry.name}</option>)}
            </Select>
          </Field>
        ) : null}
      </div>
      <div className="hda-row">
        <Button variant="primary" disabled={busy || !id.trim() || !name.trim()} state={busy ? 'loading' : 'idle'} onClick={() => void add()}>
          {busy ? 'Adding…' : 'Next'}
        </Button>
        <Status status={status} className="hda-grow" />
      </div>
    </Step>
  );
}

function PairStep({ number, id, addressText, onAddress, back, next }: {
  number: number;
  id: string;
  addressText: string;
  onAddress: (text: string) => void;
  back: () => void;
  next: () => void;
}) {
  const [where, setWhere] = useState('');
  const [code, setCode] = useState('');
  const [check, setCheck] = useState<TabletCheck | null>(null);
  const { status, run, busy } = useAction();
  const pairing = parseAddress(where, null);
  const connect = parseAddress(addressText, null);
  const pair = () =>
    pairing && connect && run('Pairing…', async () => {
      try {
        const result = await api.tabletPair(id, { ip: pairing.ip, pair_port: pairing.port, code: code.trim(), port: connect.port });
        setCheck(result.check ?? null);
      } catch (cause) {
        throw new Error(tabletError(message(cause)));
      }
      return 'Paired. The box on the tablet closes by itself.';
    });
  const recheck = () =>
    connect && run('Looking for the tablet…', async () => {
      try {
        setCheck(await api.tabletCheck(id, { ip: connect.ip, port: connect.port }));
      } catch (cause) {
        throw new Error(tabletError(message(cause)));
      }
      return 'Checked.';
    });
  return (
    <Step
      number={number}
      title="Pair with the tablet"
      lines={[
        <>On the <On>Wireless debugging</On> screen, type the <On>IP address & Port</On> it shows into the first box here.</>,
        <>Select <On>Pair device with pairing code</On>, and type the <On>IP address & Port</On> and <On>Wi-Fi pairing code</On> from that box.</>,
      ]}
      back={back}
      next={next}
      nextDisabled={check?.state !== 'ready'}
    >
      <div className="hda-fields hda-fields--pair">
        <Field label="IP address & Port" hint="From the Wireless debugging screen itself." error={addressText.trim() && !connect ? 'Like 192.0.2.40:37123.' : undefined}>
          <Input mono inputMode="decimal" autoComplete="off" value={addressText} placeholder="192.0.2.40:37123" onChange={(event) => onAddress(event.target.value)} />
        </Field>
        <Field label="Pairing IP address & Port" error={where.trim() && !pairing ? 'Like 192.0.2.40:41234.' : undefined}>
          <Input mono inputMode="decimal" autoComplete="off" value={where} placeholder="192.0.2.40:41234" onChange={(event) => setWhere(event.target.value)} />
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
      <TabletCheckMessage check={check} />
      <div className="hda-row">
        <Button disabled={busy || !pairing || !connect || code.length !== 6} state={busy ? 'loading' : 'idle'} onClick={() => void pair()}>
          {busy ? 'Pairing…' : 'Pair'}
        </Button>
        <Button variant="quiet" disabled={busy || !connect} onClick={() => void recheck()}>It is already paired</Button>
        <Status status={status} className="hda-grow" />
      </div>
    </Step>
  );
}

/** One button that does the step, its outcome, and Next once it has worked. */
function RunStep({ number, title, lines, label, busyLabel, action, extra, back, next }: {
  number: number;
  title: string;
  lines: string[];
  label: string;
  busyLabel: string;
  action: () => Promise<string>;
  extra?: React.ReactNode;
  back: () => void;
  next: () => void;
}) {
  const [done, setDone] = useState(false);
  const { status, run, busy } = useAction();
  const go = () =>
    run(busyLabel, async () => {
      try {
        const said = await action();
        setDone(true);
        return said;
      } catch (cause) {
        throw new Error(tabletError(message(cause)));
      }
    });
  return (
    <Step number={number} title={title} lines={lines} back={busy ? undefined : back} next={next} nextDisabled={!done}>
      <div className="hda-row">
        <Button variant="primary" disabled={busy} state={busy ? 'loading' : 'idle'} onClick={() => void go()}>
          {busy ? busyLabel : done ? 'Again' : label}
        </Button>
        <Status status={status} className="hda-grow" />
      </div>
      {extra}
    </Step>
  );
}

/** For a server that has no tablet build yet: the APK, uploaded here. */
function UploadApp() {
  const [newest, setNewest] = useState<string | null | undefined>(undefined);
  const { status, run } = useAction();
  useEffect(() => {
    api.tabletApks().then((found) => setNewest(found.newest)).catch(() => setNewest(null));
  }, []);
  return (
    <div className="hda-row">
      <span className="hda-dim hda-small">{newest ? `The app on this server: ${newest}` : newest === null ? 'No tablet app on this server yet.' : ''}</span>
      <label className="hda-small">
        <span className="hda-sr-only">Upload the app</span>
        <input
          type="file"
          accept=".apk"
          aria-label="Upload the app"
          onChange={(event) => {
            const file = event.target.files?.[0];
            if (file) run('Uploading…', async () => {
              const saved = await api.uploadTabletApk(file);
              setNewest(saved.apk);
              return `Uploaded ${saved.apk}.`;
            });
          }}
        />
      </label>
      <Status status={status} className="hda-grow" />
    </div>
  );
}

function ProvisionStep({ number, id, address, switching, back, next }: {
  number: number;
  id: string;
  address: Address | null;
  switching: boolean;
  back: () => void;
  next: () => void;
}) {
  const [phase, setPhase] = useState<'idle' | 'waiting' | 'late' | 'arrived'>('idle');
  const { status, run, busy } = useAction();
  const wait = useCallback(async () => {
    setPhase('waiting');
    const started = Date.now();
    for (;;) {
      try {
        const latest = await api.getPanel(id);
        // Its first report, not the provision: the server marks the panel a
        // tablet when it hands over, before the app has said anything.
        if (latest.android?.reported_at && latest.online !== false) {
          setPhase('arrived');
          return;
        }
      } catch {
        // A blip is not the tablet's answer; ask again.
      }
      if (Date.now() - started >= PATIENCE_MS) {
        setPhase('late');
        return;
      }
      await new Promise((resolve) => { setTimeout(resolve, REPORT_MS); });
    }
  }, [id]);
  const provision = () =>
    run('Handing the app this server…', async () => {
      try {
        await api.provisionTablet(id, target(address));
      } catch (cause) {
        throw new Error(tabletError(message(cause)));
      }
      void wait();
      return 'The app has this server’s address and its key.';
    });
  return (
    <Step
      number={number}
      title="Connect the app to this server"
      lines={[
        'This server hands the app its address and the screen’s key, over the same connection. Nothing to type.',
        ...(switching ? ['When the app first reports, this screen stops being driven through Fully.'] : []),
      ]}
      back={busy ? undefined : back}
      next={next}
      nextDisabled={phase !== 'arrived'}
    >
      <div className="hda-row">
        <Button variant="primary" disabled={busy || phase === 'waiting'} state={busy ? 'loading' : 'idle'} onClick={() => void provision()}>
          {phase === 'idle' ? 'Connect' : 'Connect again'}
        </Button>
        <Status status={status} className="hda-grow" />
      </div>
      {phase === 'waiting' && <Note>Waiting for the app’s first report…</Note>}
      {phase === 'arrived' && <Note tone="ok"><strong>The app has reported in.</strong></Note>}
      {phase === 'late' && (
        <>
          <Note tone="alert">The app has not reported yet. Check the tablet shows Homeframe and is on the network, then wait again.</Note>
          <div><Button onClick={() => void wait()}>Wait again</Button></div>
        </>
      )}
    </Step>
  );
}

function OwnerStep({ number, id, address, back, next }: {
  number: number;
  id: string;
  address: Address | null;
  back: () => void;
  next: () => void;
}) {
  const [eligible, setEligible] = useState<boolean | null>(null);
  const [reason, setReason] = useState<string | null>(null);
  const [owner, setOwner] = useState(false);
  const { status, run, busy } = useAction();
  const check = () =>
    run('Checking the tablet…', async () => {
      const result = await api.tabletOwnerCheck(id, target(address));
      setEligible(result.eligible);
      setReason(result.reason);
      if (result.already) setOwner(true);
      return result.already ? 'The app is already the device owner.' : result.eligible ? 'This tablet can take it.' : 'Not on this tablet yet.';
    });
  const make = () =>
    run('Making the app device owner…', async () => {
      try {
        await api.tabletDeviceOwner(id, target(address));
      } catch (cause) {
        throw new Error(message(cause));
      }
      setOwner(true);
      return 'Done. The app now holds the tablet: no status bar, no way out without the PIN.';
    });
  return (
    <Step
      number={number}
      title="Lock it down (optional)"
      lines={[
        'As the home screen, the app comes back whenever something else opens, but the status bar can still be pulled down.',
        'As device owner it holds the tablet completely and can update itself. Android only allows that on a tablet with no accounts on it, so this checks first.',
      ]}
      back={busy ? undefined : back}
      next={next}
      nextLabel={owner ? 'Next' : 'Skip'}
    >
      {owner && <Note tone="ok">The app is the device owner.</Note>}
      {!owner && reason && <Note tone="accent">{reason}</Note>}
      {!owner && (
        <div className="hda-row">
          <Button disabled={busy} onClick={() => void check()}>Check the tablet</Button>
          {eligible && <Button variant="primary" disabled={busy} onClick={() => void make()}>Make it device owner</Button>}
          <Status status={status} className="hda-grow" />
        </div>
      )}
    </Step>
  );
}

function CheckStep({ number, id, name, back, onDone }: { number: number; id: string; name: string; back: () => void; onDone: () => void }) {
  const [shot, setShot] = useState<string | null>(null);
  const { status, run, busy } = useAction();
  const look = () =>
    run('Asking the tablet for its screen…', async () => {
      const { ready } = await api.requestScreenshot(id);
      const deadline = Date.now() + (ready ? 0 : 10_000);
      for (;;) {
        const next = await api.fetchScreenshot(id);
        if (next) {
          setShot((old) => {
            if (old) URL.revokeObjectURL(old);
            return next.url;
          });
          return 'This is what it shows now.';
        }
        if (Date.now() >= deadline) throw new Error('The tablet did not send a picture in time. Is the app on the screen?');
        await new Promise((resolve) => { setTimeout(resolve, 600); });
      }
    });
  useEffect(() => () => { if (shot) URL.revokeObjectURL(shot); }, [shot]);
  return (
    <Step
      number={number}
      title="Check the screen"
      lines={[`${name || 'The tablet'} should show its board. Take a look from here.`]}
      back={busy ? undefined : back}
      next={onDone}
      nextLabel="Done"
    >
      {shot && <img src={shot} alt={`What ${name || 'the tablet'} is showing`} className="h-auto w-full max-w-[32rem] rounded-lg border border-rule" />}
      <div className="hda-row">
        <Button disabled={busy} state={busy ? 'loading' : 'idle'} onClick={() => void look()}>{shot ? 'Look again' : 'Show the screen'}</Button>
        <Status status={status} className="hda-grow" />
      </div>
    </Step>
  );
}

/** "Add a screen" → Android tablet (Homeframe app): the guide, from naming it on. */
export function AddTablet({ onAdded, prefill }: { onAdded?: () => void; prefill?: { address: string; round: number } }) {
  const [key, setKey] = useState(0);
  return (
    <Section
      id="tablet-add"
      title="Add an Android tablet (Homeframe app, recommended)"
      hint="The Homeframe app instead of Fully Kiosk: no license, set up and updated from here. About ten minutes with the tablet in your hand."
    >
      <TabletSetup key={`${key}:${prefill?.round ?? 0}`} foundAt={prefill?.address} onAdded={onAdded} onClose={() => setKey((value) => value + 1)} />
    </Section>
  );
}
