/**
 * One "Add a screen" flow (ADMIN-UX-PLAN §7.2, the approved comp 04a).
 *
 * #/screens/add is the chooser: Raspberry Pis waiting to be set up (showing a
 * pairing code; Adopt goes to #/screens/add/adopt, which asks for that code),
 * what is waiting on the network (the Homeframe app, the TV app or a browser
 * showing a code, with it: "Set it up" goes to #/screens/add/code with the code
 * filled in, #108), the QR code the Homeframe app scans, "Download the app"
 * (its first install, #111), then "Or
 * choose the device" (Raspberry Pi, mini PC, tablet, TV, then phone, e-ink,
 * any browser), then "Or
 * type the code shown on the screen". #/screens/add/<kind> is that kind's own
 * steps, from the guides that already exist (the Pi, the mini PC, the tablet app, Fully,
 * the TV, a kiosk app already running, a device somebody already owns (#148), pairing by code); a device picked from the network list arrives
 * with its address filled in. There is no Id field anywhere: an id is made
 * from the name.
 *
 * It replaces the page that stacked all seven flows one under another.
 */

import { ArrowLeft } from 'lucide-react';
import { useState } from 'react';

import { api } from '../../api';
import { freeId } from '../../lib/ids';
import { useAction } from '../action';
import { FoundOnNetwork, type Prefill } from '../FoundOnNetwork';
import { AddFully } from '../FullyDevice';
import { PairByCode, type Adopting } from '../PairByCode';
import { AddPc } from '../pc/PcPaths';
import { AddPi } from '../pi/PiPaths';
import { Section } from '../Shell';
import { AddTablet } from '../TabletSetup';
import { TokenReveal, type Issued } from '../TokenReveal';
import { AddTv } from '../TvSetup';
import { Button, Check, Field, Input, Status } from '../ui/ad';
import { DevicePreview, type DeviceKind } from '../ui/DevicePreview';
import { GetTheApp } from './GetTheApp';
import { PairQr } from './PairQr';
import { ServerAddress } from './ServerAddress';
import { useWaiting, WaitingToBeSetUp } from './Waiting';
import { isolate } from '../../../src/core/format.js';
import { t } from '../../../src/core/i18n.js';
import { AdoptKiosk } from './AdoptKiosk';
import { OwnedDevices } from './OwnedDevices';

type Kind = 'pi' | 'pc' | 'tablet' | 'tv' | 'kiosk' | 'owned' | 'phone' | 'eink' | 'esp' | 'browser';

const KINDS: Array<{ kind: Kind; frame: DeviceKind; title: string; line: string; href?: string; i18n?: boolean }> = [
  // Pi and mini PC start from the Homeframe image; tablet and TV from their app.
  { kind: 'pi', frame: 'wall', title: 'Raspberry Pi', line: 'A monitor or touchscreen run by a Pi' },
  { kind: 'pc', frame: 'wall', title: 'Mini PC', line: 'A small PC behind a monitor' },
  { kind: 'tablet', frame: 'tablet', title: 'Tablet', line: 'Android, with the Homeframe app' },
  { kind: 'tv', frame: 'tv', title: 'TV', line: 'Android TV or Google TV' },
  // A screen that already runs FreeKiosk, Kiosk Satellite, Panel Assistant, TouchKio, WallPanel or Fully (#51, #84).
  { kind: 'kiosk', frame: 'tablet', title: 'admin.kiosk.kind.title', line: 'admin.kiosk.kind.line', i18n: true },
  // A wall panel, a photo frame or an e-reader somebody already owns (#148): its limits, then one of the flows here.
  { kind: 'owned', frame: 'tablet', title: 'admin.owned.kind.title', line: 'admin.owned.kind.line', i18n: true },
  // A phone is a person's: it is invited from their account.
  { kind: 'phone', frame: 'phone', title: 'Phone', line: 'Follows its person, home and away', href: '#/people/accounts' },
  // E-ink displays have their own page (Screens → E-ink), where they are added.
  { kind: 'eink', frame: 'eink', title: 'E-ink display', line: 'TRMNL or an ESPHome display', href: '#/screens/eink' },
  // Small ESP32 touchscreens (#58) too: the page writes their ESPHome config.
  { kind: 'esp', frame: 'eink', title: 'admin.esp.kind.title', line: 'admin.esp.kind.line', href: '#/screens/esp', i18n: true },
  { kind: 'browser', frame: 'tablet', title: 'Any browser', line: 'An old iPad, a laptop, a Fully Kiosk tablet' },
];

/** Old addresses: `code` was the pairing box, `pi` the Pi guide. */
function kindOf(arg: string | undefined): Kind | 'adopt' | null {
  if (arg === 'code') return 'browser';
  if (arg === 'adopt') return 'adopt';
  return KINDS.some((entry) => entry.kind === arg) ? (arg as Kind) : null;
}

export function AddScreen({ arg }: { arg?: string }) {
  const [prefill, setPrefill] = useState<(Prefill & { round: number }) | null>(null);
  const [adopting, setAdopting] = useState<Adopting | null>(null);
  const kind = kindOf(arg);
  const handed = (flow: Prefill['flow']) => (prefill?.flow === flow ? prefill : undefined);
  const chooser = !kind || kind === 'phone' || kind === 'eink' || kind === 'esp';
  const waiting = useWaiting(chooser);
  const codePrefill = handed('code');
  const setUp = (next: Prefill) => {
    setPrefill((was) => ({ ...next, round: (was?.round ?? 0) + 1 }));
    window.location.hash = `#/screens/add/${next.flow}`;
  };

  if (chooser) {
    return (
      <>
        <WaitingToBeSetUp
          waiting={waiting}
          onAdopt={(entry) => {
            setAdopting({ label: entry.label, address: entry.address });
            window.location.hash = '#/screens/add/adopt';
          }}
        />
        <FoundOnNetwork waiting={waiting} onSetUp={setUp} />
        <PairQr waiting={waiting} onSetUp={setUp} />
        <GetTheApp />
        <Section id="add-kinds" title="Or choose the device" hint={<ServerAddress />}>
          <ul className="hda-kinds">
            {KINDS.map((entry) => (
              <li key={entry.kind}>
                <a className="hda-kind" href={entry.href ?? `#/screens/add/${entry.kind}`}>
                  <span className="hda-kind__art" aria-hidden="true">
                    <DevicePreview boardId={null} kind={entry.frame} title="" />
                  </span>
                  <b>{entry.i18n ? t(entry.title) : entry.title}</b>
                  <span>{entry.i18n ? t(entry.line) : entry.line}</span>
                </a>
              </li>
            ))}
          </ul>
        </Section>
        <PairByCode />
      </>
    );
  }

  return (
    <>
      <a className="hda-back" href="#/screens/add"><ArrowLeft className="hda-flip-rtl" aria-hidden="true" />All kinds of screen</a>
      {kind === 'adopt' ? <PairByCode focus adopting={adopting ?? undefined} /> : null}
      {kind === 'pi' ? <AddPi focus prefill={handed('pi')} /> : null}
      {kind === 'pc' ? <AddPc focus /> : null}
      {kind === 'tablet' ? (
        <>
          <AddTablet prefill={handed('tablet')} />
          {/* For a tablet that already runs Fully Kiosk, or one the app does not suit. */}
          <FullyTablet />
        </>
      ) : null}
      {kind === 'tv' ? <AddTv onAdded={() => undefined} prefill={handed('tv')} /> : null}
      {kind === 'kiosk' ? <AdoptKiosk prefill={handed('kiosk')} /> : null}
      {kind === 'owned' ? <OwnedDevices /> : null}
      {kind === 'browser' ? (
        <>
          <PairByCode
            key={`code:${prefill?.round ?? 0}`}
            focus={arg === 'code'}
            handed={codePrefill?.code ? { code: codePrefill.code, label: codePrefill.name } : undefined}
          />
          <BrowserByHand />
        </>
      ) : null}
    </>
  );
}

function FullyTablet() {
  const [issued, setIssued] = useState<Issued | null>(null);
  return (
    <>
      {issued ? <TokenReveal issued={issued} onDone={() => setIssued(null)} /> : null}
      <AddFully onCreated={setIssued} />
    </>
  );
}

/** A screen set up by hand, for a browser that cannot open /pair. The token is shown once. */
function BrowserByHand() {
  const [name, setName] = useState('');
  const [frame, setFrame] = useState(false);
  const [issued, setIssued] = useState<Issued | null>(null);
  const add = useAction();
  const busy = add.status?.tone === 'busy';
  return (
    <Section
      id="add-panel"
      title="Set one up by hand"
      hint="For a browser that cannot open the pairing page. Its address is shown once, when it is made."
    >
      {issued ? <TokenReveal issued={issued} onDone={() => setIssued(null)} /> : null}
      <div className="hda-row flex-wrap items-end gap-sm">
        <Field label="Name" className="max-w-[24rem] flex-[1_1_16rem]">
          <Input value={name} placeholder="Hall screen" onChange={(event) => setName(event.target.value)} />
        </Field>
        <Button
          variant="primary"
          disabled={!/[a-z0-9]/i.test(name) || busy}
          state={busy ? 'loading' : 'idle'}
          onClick={() => add.run('Making it…', async () => {
            const { panels } = await api.listPanels();
            const id = freeId(name.trim(), panels.map((panel) => panel.id), 'screen');
            const result = await api.createPanel({ id, name: name.trim() });
            setIssued({ id: result.panel.id, token: result.token, url: result.kiosk_url, note: result.note });
            setName('');
            if (frame) {
              // A Frame starts from the defaults; its page then chooses the photos.
              const { defaults } = await api.getFrame(result.panel.id);
              await api.putFrame(result.panel.id, defaults);
              setFrame(false);
              return t('admin.frame.addByHand.done', { name: isolate(result.panel.name) });
            }
            return `${isolate(result.panel.name)} is made. Open the address above on it; it is shown once.`;
          })}
        >
          {busy ? 'Making it…' : 'Add screen'}
        </Button>
      </div>
      <Check
        label={t('admin.frame.addByHand')}
        checked={frame}
        onChange={(event) => setFrame(event.target.checked)}
      />
      <Status status={add.status} />
    </Section>
  );
}
