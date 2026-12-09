/**
 * Add a wall screen (Raspberry Pi): the Homeframe image first, then the
 * official-OS ways, one ending (ADMIN-UX-PLAN §16.3).
 *
 * - **The Homeframe image.** The Homeframe Imager file for this server's
 *   version (homeframe.rpi-imager-manifest): double-clicked, Raspberry Pi
 *   Imager 2.0+ opens with Homeframe in its OS list, and its customization
 *   (Wi-Fi, hostname, user) works. The same list is offered as an
 *   rpi-imager:// link and as the address for "Use custom URL". The bare
 *   .img.xz ("Use custom") stays as the advanced way: Imager then offers no
 *   settings, so the Pi needs a cable or the screen's own Wi-Fi setup. On its
 *   first boot the Pi finds this server on the network and shows a pairing
 *   code and a setup key; it appears under "Waiting to be set up", and Adopt
 *   asks for both.
 *
 * The official Raspberry Pi OS ways, closed under "Other ways":
 *
 * - **New Pi: Raspberry Pi Imager.** The card is written with Wi-Fi and a
 *   name, plus two first-boot lines in its `user-data` file. On its first
 *   boot the Pi installs the screen software from this server and shows a
 *   pairing code: it appears under "Waiting to be set up", and Adopt asks for
 *   the code on its screen. No SSH, no password typed here.
 * - **It already has Raspberry Pi OS.** The same thing as one line to paste
 *   on the Pi.
 * - **Adopt over SSH.** The guide that was here before (PiSetup): the address
 *   and the password once (never kept), this server's key left on the Pi.
 *
 * Both lines pin what they run: the one line checks the installer's SHA-256,
 * and the installer checks the bundle's (backend provision/bundle.py).
 */

import { Download } from 'lucide-react';
import { useEffect, useState } from 'react';

import { api, type OneLine } from '../../api';
import { On } from '../guide/GuideStep';
import { HelpLink } from '../help/HelpSheet';
import { PiSetup } from '../PiSetup';
import { ServerAddress } from '../screen/ServerAddress';
import {
  CodePicture, DeviceTiers, ImageDownload, ImagerPicture, imagerLink, imageUrl, IMAGE_FILES, IMAGER_FILES, OtherWays, StepPictures,
} from '../screen/DeviceImage';
import { Section } from '../Shell';
import { Note, Segmented } from '../ui/ad';
import { Copyable } from '../ui/Copyable';
import { t } from '../../../src/core/i18n.js';

export type PiPath = 'imager' | 'line' | 'ssh';

const PATHS: Array<{ value: PiPath; label: string }> = [
  { value: 'imager', label: 'New Pi: Raspberry Pi Imager' },
  { value: 'line', label: 'It already has Raspberry Pi OS' },
  { value: 'ssh', label: 'Adopt over SSH' },
];

export function useOneLine(): { line: OneLine | null; error: string | null } {
  const [line, setLine] = useState<OneLine | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    api.piOneLine()
      .then((found) => { if (live) setLine(found); })
      .catch((cause: Error) => { if (live) setError(cause.message); });
    return () => { live = false; };
  }, []);
  return { line, error };
}

export function PiPaths({ found }: { found?: { name: string; round: number } }) {
  const { line, error } = useOneLine();
  return (
    <div className="hda-stack min-w-0 max-w-(--measure)">
      {/* A Pi found on the network already runs an OS: it starts on the other ways, at SSH. */}
      {found ? null : <PiImagePath version={line?.release} />}
      <OtherWays title="Other ways: the official Raspberry Pi OS" open={Boolean(found)}>
        <OfficialPaths found={found} line={line} error={error} />
      </OtherWays>
      <DeviceTiers />
    </div>
  );
}

/** The Homeframe image, written with Raspberry Pi Imager from Homeframe's own list. */
function PiImagePath({ version }: { version?: string }) {
  const manifest = imageUrl(version, IMAGER_FILES.manifest);
  const list = imageUrl(version, IMAGER_FILES.list);
  return (
    <div className="hda-stack" data-path="image">
      <h3 className="hda-h3">Write the Homeframe image with Raspberry Pi Imager</h3>
      <a className="hda-btn hda-btn--primary hda-btn--wrap self-start" href={manifest} download>
        <Download aria-hidden="true" size={16} />
        Download the Homeframe Imager file
      </a>
      <p className="m-0 hda-dim text-sm [overflow-wrap:anywhere]">
        {IMAGER_FILES.manifest}{version ? `, version ${version}` : ''}. A small file: Imager downloads the image itself and
        checks it.
      </p>
      <StepPictures>
        <ImagerPicture />
        <CodePicture />
      </StepPictures>
      <ol className="m-0 grid list-decimal gap-2xs ps-[1.4em] text-sm text-ink-2 [overflow-wrap:anywhere]">
        <li>
          Install <On>Raspberry Pi Imager</On> 2.0 or newer on your computer, and put the microSD card in.
        </li>
        <li>
          Double-click the file you downloaded. Imager opens with <On>Homeframe</On> in its list of operating systems.
        </li>
        <li>For <On>Device</On>, pick your Pi. For <On>Operating System</On>, pick <On>Homeframe</On>. For <On>Storage</On>, pick the card.</li>
        <li>
          When Imager offers to customise the OS, set a <On>hostname</On> (like hall-screen), a <On>username and password</On>,
          your <On>Wi-Fi</On> name, password and country, and your <On>time zone</On>. SSH is not needed.
        </li>
        <li>Write the card, put it in the Pi, connect the screen and switch it on.</li>
        <li>
          In a few minutes the Pi finds this Homeframe server and shows a code and a setup key. It appears at the top of this
          page under <On>Waiting to be set up</On>. Choose <On>Adopt</On> and type both.
        </li>
      </ol>
      <p className="m-0 hda-dim text-sm">
        No network at first start (no cable, and Wi-Fi not set in Imager)? The screen shows its own Wi-Fi setup: pick your
        network there.
      </p>
      <p className="m-0 hda-dim text-sm"><ServerAddress /></p>
      <OtherWays title="The file does not open Imager?">
        <p className="m-0 text-sm">
          Open this link instead: <a href={imagerLink(list)}>Open Homeframe in Raspberry Pi Imager</a>. Or, in Imager, choose{' '}
          <On>App Options</On>, then <On>Content Repository</On>, then <On>Use custom URL</On>, and paste this address:
        </p>
        <Copyable label="Homeframe's list for Imager" text={list} rows={2} />
      </OtherWays>
      <OtherWays title="Advanced: the image file">
        <p className="m-0 text-sm">
          You can also write the image file with Imager's <On>Use custom</On>, or another card writer. Imager then offers no
          Wi-Fi, user or other settings, so the Pi needs a network cable, or you pick your Wi-Fi on the screen's own setup
          when it starts.
        </p>
        <ImageDownload file={IMAGE_FILES.pi} version={version} size="1 GB" label="Download the image file" quiet />
      </OtherWays>
      <p className="m-0 hda-dim text-sm">
        Updates come by themselves afterwards; you never need to write the card again.{' '}
        <HelpLink article="raspberry-pi-imager">Each Imager screen, step by step</HelpLink>
      </p>
    </div>
  );
}

/** The ways that start from the official Raspberry Pi OS (unchanged). */
function OfficialPaths({ found, line, error }: { found?: { name: string; round: number }; line: OneLine | null; error: string | null }) {
  // A Pi found on the network already runs something and answers SSH.
  const [path, setPath] = useState<PiPath>(found ? 'ssh' : 'imager');
  const local = ['localhost', '127.0.0.1', '[::1]'].includes(window.location.hostname);
  const missing = error
    ? <Note tone="alert">{t('admin.pi.lineFailed', { error })}</Note>
    : null;
  return (
    <>
      <Segmented<PiPath> label="How to set it up" value={path} onChange={setPath} options={PATHS} />
      {local && path !== 'ssh' ? (
        <Note tone="alert">
          This page is open at {window.location.hostname}, which a Pi cannot reach. Open Homeframe by its name or address on
          your network, then copy the lines from there.
        </Note>
      ) : null}
      {path === 'imager' && (missing ?? <ImagerPath line={line} />)}
      {path === 'line' && (missing ?? <OneLinePath line={line} />)}
      {path === 'ssh' && (
        <>
          <p className="m-0 hda-dim text-sm">
            For a Pi with SSH turned on. You type its password once; it is not kept, and this server leaves its own key
            on the Pi instead. <HelpLink article="raspberry-pi-ssh">How to turn on SSH and find the Pi's address</HelpLink>
          </p>
          <PiSetup key={found?.round ?? 0} found={found?.name} />
        </>
      )}
    </>
  );
}

function ImagerPath({ line }: { line: OneLine | null }) {
  return (
    <div className="hda-stack" data-path="imager">
      <ol className="m-0 grid list-decimal gap-2xs ps-[1.4em] text-sm text-ink-2 [overflow-wrap:anywhere]">
        <li>Put the microSD card in your computer and open <On>Raspberry Pi Imager</On>.</li>
        <li>
          For <On>Device</On>, pick your Pi. For <On>Operating System</On>, pick <On>Raspberry Pi OS (other)</On>, then{' '}
          <On>Raspberry Pi OS Lite (64-bit)</On>. For <On>Storage</On>, pick the card.
        </li>
        <li>
          When Imager offers to customise the OS, set a <On>hostname</On> (like hall-screen), a <On>username and password</On>,
          your <On>Wi-Fi</On> name, password and country, and your <On>time zone</On>. SSH is not needed.
        </li>
        <li>Write the card. When it is done, take the card out and put it back in: a drive called <On>bootfs</On> appears.</li>
        <li>
          Open the file <On>user-data</On> on bootfs in a text editor, add the lines below at the end, and save. If the file
          already has a line <On>runcmd:</On>, put the two lines that start with a dash under that line instead.
        </li>
        <li>
          Eject the card, put it in the Pi, connect the screen and switch it on. The first start takes about 15 minutes:
          the Pi installs the screen software from this server, restarts once and then shows a code.
        </li>
        <li>
          It appears at the top of this page under <On>Waiting to be set up</On>. Choose <On>Adopt</On> and type the code
          (and the setup key, if the screen shows one).
        </li>
      </ol>
      {line
        ? <Copyable label="First-boot lines for user-data" text={line.first_boot} rows={6} />
        : <p className="hda-dim m-0" role="status">Getting the lines…</p>}
      <p className="m-0 hda-dim text-sm">
        No user-data file on the card? An older Imager or image wrote it. Use <On>It already has Raspberry Pi OS</On> instead.{' '}
        <HelpLink article="raspberry-pi-imager">Each Imager screen, step by step</HelpLink>
      </p>
    </div>
  );
}

function OneLinePath({ line }: { line: OneLine | null }) {
  return (
    <div className="hda-stack" data-path="line">
      <p className="m-0">
        On the Pi, open a terminal (a keyboard on the Pi, or SSH from a computer) and paste this line. The Pi must be on
        your home network. It installs the screen software (about 10 minutes), restarts once and then shows a code.
      </p>
      {line
        ? <Copyable label="The line to paste on the Pi" text={line.command} rows={3} hint={line.version ? `Installs version ${line.version}.` : undefined} />
        : <p className="hda-dim m-0" role="status">Getting the line…</p>}
      <p className="m-0 hda-dim text-sm">
        It checks that what it downloads is what this server made, then asks for the Pi's own password (sudo). The screen then
        appears under <On>Waiting to be set up</On>. <HelpLink article="raspberry-pi-ssh">How to open a terminal on the Pi over SSH</HelpLink>
      </p>
    </div>
  );
}

/** The Screens page's "Add a wall screen": the ways above, in one section. */
export function AddPi({ focus = false, prefill }: { focus?: boolean; prefill?: { address: string; name: string; round: number } }) {
  useEffect(() => {
    // Reached from the first-run guide's "First screen": land on it.
    if (focus) document.getElementById('pi-add')?.scrollIntoView?.({ block: 'start' });
  }, [focus]);
  return (
    <Section
      id="pi-add"
      title="Add a wall screen (Raspberry Pi)"
      hint="Write the Homeframe image to a card with Raspberry Pi Imager, switch the Pi on, and adopt it here with the code on its screen."
    >
      {/* A Pi found on the network has been flashed and switched on already:
          it starts on the SSH guide, at finding it, with its name filled in. */}
      <PiPaths found={prefill ? { name: prefill.name || prefill.address, round: prefill.round } : undefined} />
    </Section>
  );
}
