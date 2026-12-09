/**
 * Add a mini PC screen: the Homeframe image first, then the other ways.
 *
 * - **The Homeframe image.** homeframe-pc-amd64.iso for this server's
 *   version: the setup stick (image/pc/live). Written to a USB stick
 *   (Raspberry Pi Imager "Use custom", balenaEtcher, or Rufus in DD mode),
 *   it starts the PC into Homeframe's own setup screens: Wi-Fi if wanted
 *   (the install needs no network), the disk to erase, about a minute of
 *   copying, then "take the stick out" and a restart to a pairing code and a
 *   setup key. The PC appears under "Waiting to be set up", and Adopt asks
 *   for both.
 * - **Other ways** (closed): the text installer
 *   (homeframe-pc-amd64-text.iso, Debian's installer with our answers, over
 *   the network) for a PC the setup stick cannot start; Debian 13 installed
 *   by hand, then the same one line the Pi uses; or adopt over SSH with the
 *   guide the Pi uses.
 */

import { useEffect, useState } from 'react';

import type { OneLine } from '../../api';
import { On } from '../guide/GuideStep';
import { HelpLink } from '../help/HelpSheet';
import { useOneLine } from '../pi/PiPaths';
import { PiSetup } from '../PiSetup';
import { CodePicture, DeviceTiers, ImageDownload, IMAGE_FILES, OtherWays, StepPictures, UsbPicture } from '../screen/DeviceImage';
import { ServerAddress } from '../screen/ServerAddress';
import { Section } from '../Shell';
import { Note, Segmented } from '../ui/ad';
import { Copyable } from '../ui/Copyable';
import { t } from '../../../src/core/i18n.js';

type PcPath = 'text' | 'debian' | 'ssh';

/** Read when drawn, so the words are in the language of the moment. */
const paths = (): Array<{ value: PcPath; label: string }> => [
  { value: 'text', label: t('admin.pc.path.text') },
  { value: 'debian', label: 'It already has Debian' },
  { value: 'ssh', label: 'Adopt over SSH' },
];

export function PcPaths() {
  const { line, error } = useOneLine();
  return (
    <div className="hda-stack min-w-0 max-w-(--measure)">
      <PcImagePath version={line?.release} />
      <OtherWays title={t('admin.pc.other')}>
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
      <ImageDownload file={IMAGE_FILES.pc} version={version} size="900 MB" />
      <StepPictures>
        <UsbPicture />
        <CodePicture />
      </StepPictures>
      <ol className="m-0 grid list-decimal gap-2xs ps-[1.4em] text-sm text-ink-2 [overflow-wrap:anywhere]">
        <li>
          Write the file to a USB stick of 2 GB or more with <On>Raspberry Pi Imager</On> (<On>Use custom</On>),{' '}
          <On>balenaEtcher</On>, or <On>Rufus</On> (choose <On>DD mode</On> when it asks). Everything on the stick is erased.
        </li>
        <li>
          Put the stick in the mini PC, connect the screen, and switch it on while pressing its boot menu key. It is
          usually <On>F7</On>, <On>F11</On>, <On>F12</On> or <On>Esc</On>, depending on the maker. Pick the USB stick.{' '}
          {t('admin.pc.setup.starts')}
        </li>
        <li>{t('admin.pc.setup.network')}</li>
        <li>
          Pick the PC's disk and confirm. <strong>Everything on that disk is erased, Windows too.</strong> Copy off
          anything you want to keep first.
        </li>
        <li>
          It installs from the stick in about a minute. When it says <On>Homeframe is installed</On>, take the USB stick
          out and choose <On>Restart now</On>.
        </li>
        <li>
          The screen shows a code and a setup key. The PC appears at the top of this page under{' '}
          <On>Waiting to be set up</On>. Choose <On>Adopt</On> and type both.
        </li>
      </ol>
      <p className="m-0 hda-dim text-sm">{t('admin.pc.skipped')}</p>
      <p className="m-0 hda-dim text-sm"><ServerAddress /></p>
      <p className="m-0 hda-dim text-sm">
        Updates come by themselves afterwards; you never need to install it again.{' '}
        <HelpLink article="mini-pc">Mini PC screens, step by step</HelpLink>
      </p>
    </div>
  );
}

/** The fallback image: Debian's own installer in text screens, over the network. */
function TextInstallerPath({ version }: { version?: string }) {
  return (
    <div className="hda-stack" data-path="text">
      <p className="m-0">{t('admin.pc.text.why')}</p>
      <ImageDownload file={IMAGE_FILES.pcText} version={version} size="800 MB" label={t('admin.pc.text.download')} quiet />
      <p className="m-0 hda-dim text-sm">
        {t('admin.pc.text.how')}{' '}
        <HelpLink article="mini-pc">{t('admin.pc.text.help')}</HelpLink>
      </p>
    </div>
  );
}

function OtherPcPaths({ line, error }: { line: OneLine | null; error: string | null }) {
  const [path, setPath] = useState<PcPath>('text');
  const local = ['localhost', '127.0.0.1', '[::1]'].includes(window.location.hostname);
  return (
    <>
      <Segmented<PcPath> label="How to set it up" value={path} onChange={setPath} options={paths()} />
      {path === 'text' && <TextInstallerPath version={line?.release} />}
      {local && path === 'debian' ? (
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
      hint="Write the Homeframe image to a USB stick, start the PC from it, follow the setup on its screen, and adopt it here with the code it shows."
    >
      <PcPaths />
    </Section>
  );
}
