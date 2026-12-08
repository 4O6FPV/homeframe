/**
 * Add a mini PC screen: the Homeframe image first, then Debian by hand.
 *
 * - **The Homeframe image.** homeframe-pc-amd64.iso for this server's
 *   version, written to a USB stick (Raspberry Pi Imager "Use custom",
 *   balenaEtcher, or Rufus in DD mode). The PC boots from the stick, asks one
 *   question (erase this disk?), asks for Wi-Fi only without a cable, installs
 *   in about 15-20 minutes and restarts to a pairing code and a setup key: it
 *   appears under "Waiting to be set up", and Adopt asks for both. Without a
 *   network at first start the screen shows its own Wi-Fi setup.
 * - **Other ways** (closed): Debian 13 installed by hand, then the same one
 *   line the Pi uses; or adopt over SSH with the guide the Pi uses.
 */

import { useEffect, useState } from 'react';

import type { OneLine } from '../../api';
import { On } from '../guide/GuideStep';
import { HelpLink } from '../help/HelpSheet';
import { useOneLine } from '../pi/PiPaths';
import { PiSetup } from '../PiSetup';
import { CodePicture, DeviceTiers, ImageDownload, IMAGE_FILES, OtherWays, StepPictures, UsbPicture } from '../screen/DeviceImage';
import { Section } from '../Shell';
import { Note, Segmented } from '../ui/ad';
import { Copyable } from '../ui/Copyable';
import { t } from '../../../src/core/i18n.js';

type PcPath = 'debian' | 'ssh';

const PATHS: Array<{ value: PcPath; label: string }> = [
  { value: 'debian', label: 'It already has Debian' },
  { value: 'ssh', label: 'Adopt over SSH' },
];

export function PcPaths() {
  const { line, error } = useOneLine();
  return (
    <div className="hda-stack min-w-0 max-w-(--measure)">
      <PcImagePath version={line?.release} />
      <OtherWays title="Other ways: install Debian yourself">
        <OtherPcPaths line={line} error={error} />
      </OtherWays>
      <DeviceTiers />
    </div>
  );
}

function PcImagePath({ version }: { version?: string }) {
  return (
    <div className="hda-stack" data-path="image">
      <h3 className="hda-h3">Download the Homeframe image</h3>
      <ImageDownload file={IMAGE_FILES.pc} version={version} size="1 GB" />
      <StepPictures>
        <UsbPicture />
        <CodePicture />
      </StepPictures>
      <ol className="m-0 grid list-decimal gap-2xs ps-[1.4em] text-sm text-ink-2 [overflow-wrap:anywhere]">
        <li>
          Write the file to a USB stick of 4 GB or more with <On>Raspberry Pi Imager</On> (<On>Use custom</On>),{' '}
          <On>balenaEtcher</On>, or <On>Rufus</On> (choose <On>DD mode</On> when it asks). Everything on the stick is erased.
        </li>
        <li>
          Put the stick in the mini PC, connect the screen, and switch it on while pressing its boot menu key. It is
          usually <On>F7</On>, <On>F11</On>, <On>F12</On> or <On>Esc</On>, depending on the maker. Pick the USB stick.
        </li>
        <li>
          One screen asks to erase the disk it names. <strong>Everything on that disk is erased, Windows too.</strong> Copy
          off anything you want to keep first.
        </li>
        <li>It asks for your Wi-Fi only if no network cable is plugged in.</li>
        <li>
          It installs for about 15 to 20 minutes, restarts, and shows a code and a setup key. Take the USB stick out. The PC
          appears at the top of this page under <On>Waiting to be set up</On>. Choose <On>Adopt</On> and type both.
        </li>
      </ol>
      <p className="m-0 hda-dim text-sm">
        No network cable and no Wi-Fi when it starts? The screen shows its own Wi-Fi setup: pick your network there.
      </p>
      <p className="m-0 hda-dim text-sm">
        Updates come by themselves afterwards; you never need to install it again.{' '}
        <HelpLink article="mini-pc">Mini PC screens, step by step</HelpLink>
      </p>
    </div>
  );
}

function OtherPcPaths({ line, error }: { line: OneLine | null; error: string | null }) {
  const [path, setPath] = useState<PcPath>('debian');
  const local = ['localhost', '127.0.0.1', '[::1]'].includes(window.location.hostname);
  return (
    <>
      <Segmented<PcPath> label="How to set it up" value={path} onChange={setPath} options={PATHS} />
      {local && path !== 'ssh' ? (
        <Note tone="alert">
          This page is open at {window.location.hostname}, which the PC cannot reach. Open Homeframe by its name or address
          on your network, then copy the line from there.
        </Note>
      ) : null}
      {path === 'debian' && (error
        ? <Note tone="alert">{t('admin.pi.lineFailed', { error })}</Note>
        : (
          <div className="hda-stack" data-path="line">
            <p className="m-0">
              Install Debian 13 with only <On>SSH server</On> ticked (no desktop), and leave the root password empty so your
              user can use sudo. Then, on the PC, run <code className="hda-id">sudo apt install curl</code> and paste this
              line. It installs the screen software, restarts once and then shows a code.
            </p>
            {line
              ? <Copyable label="The line to paste on the PC" text={line.command} rows={3} hint={line.version ? `Installs version ${line.version}.` : undefined} />
              : <p className="hda-dim m-0" role="status">Getting the line…</p>}
            <p className="m-0 hda-dim text-sm">
              <HelpLink article="mini-pc">Installing Debian on a mini PC, step by step</HelpLink>
            </p>
          </div>
        ))}
      {path === 'ssh' && (
        <>
          <p className="m-0 hda-dim text-sm">
            For a PC running Debian with SSH turned on. The steps below name a Pi; they work the same for a mini PC. You type
            its password once; it is not kept.
          </p>
          <PiSetup />
        </>
      )}
    </>
  );
}

/** The Screens page's "Add a mini PC". */
export function AddPc({ focus = false }: { focus?: boolean }) {
  useEffect(() => {
    if (focus) document.getElementById('pc-add')?.scrollIntoView?.({ block: 'start' });
  }, [focus]);
  return (
    <Section
      id="pc-add"
      title="Add a mini PC screen"
      hint="Write the Homeframe image to a USB stick, start the PC from it, and adopt it here with the code on its screen."
    >
      <PcPaths />
    </Section>
  );
}
