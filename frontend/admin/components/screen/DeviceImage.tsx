/**
 * What the Raspberry Pi and mini PC guides share: the download of the
 * Homeframe image, its checksum, the small step pictures, the closed "other
 * ways" under the image path, and the support table "What each device can do".
 *
 * Images are release files on GitHub, tagged v<version>: the guide links the
 * one that matches this server's own release (the `release` the one-line
 * endpoint reports; not its `version`, which is the screen software's and
 * names no release), so a screen starts on what the server shipped with. RELEASES carries the publish-time placeholder that
 * scripts/set-owner.sh fills.
 */

import { ChevronDown, ChevronRight, Download } from 'lucide-react';
import { useId, useState, type ReactNode } from 'react';

import { HelpLink } from '../help/HelpSheet';
import { Button, Table } from '../ui/ad';

export const RELEASES = 'https://github.com/homeframe/homeframe/releases';

/**
 * The files a release carries (image/pi, image/pc). The mini PC's image is
 * the setup stick; `pcText` is its fallback, Debian's installer in text.
 */
export const IMAGE_FILES = {
  pi: 'homeframe-pi-arm64.img.xz',
  pc: 'homeframe-pc-amd64.iso',
  pcText: 'homeframe-pc-amd64-text.iso',
} as const;

/**
 * Homeframe's Raspberry Pi Imager list (image/imager/fill_os_list.py): the
 * manifest opens Imager 2.0+ on it when double-clicked; the JSON is the same
 * list for Imager's "Use custom URL" and the rpi-imager:// link.
 */
export const IMAGER_FILES = {
  manifest: 'homeframe.rpi-imager-manifest',
  list: 'os_list_homeframe.json',
} as const;

/** The rpi-imager:// link that opens Imager 2.0+ on a list (image/imager/SUBMITTING.md). */
export function imagerLink(listUrl: string): string {
  return `rpi-imager://?repo=${encodeURIComponent(listUrl)}`;
}

/** The file for this server's version; the latest release when the version is not known yet. */
export function imageUrl(version: string | undefined, file: string): string {
  const tag = version?.trim();
  return tag ? `${RELEASES}/download/v${tag.replace(/^v/, '')}/${file}` : `${RELEASES}/latest/download/${file}`;
}

/** The download link, its checksum file, and how to check it, in one block. */
export function ImageDownload({ file, version, size, label = 'Download the Homeframe image', quiet = false }: {
  file: string;
  version?: string;
  size: string;
  label?: string;
  /** A plain button, for a download that is not the main way. */
  quiet?: boolean;
}) {
  const url = imageUrl(version, file);
  return (
    <div className="hda-stack" data-image-download={file}>
      <a className={`hda-btn ${quiet ? '' : 'hda-btn--primary '}self-start`} href={url}>
        <Download aria-hidden="true" size={16} />
        {label}
      </a>
      <p className="m-0 hda-dim text-sm [overflow-wrap:anywhere]">
        {file}{version ? `, version ${version}` : ''}, about {size}.{' '}
        <a href={`${url}.sha256`}>Its checksum (SHA-256)</a>
      </p>
      <p className="m-0 hda-dim text-sm">
        To check the download, run <code className="hda-id">certutil -hashfile {file} SHA256</code> on Windows or{' '}
        <code className="hda-id">shasum -a 256 {file}</code> on a Mac or Linux. The answer must match the checksum file.
      </p>
    </div>
  );
}

/** A small step picture beside its words: light line art in the house style. */
export function StepPicture({ children, label }: { children: ReactNode; label: string }) {
  return (
    <figure className="hda-step-pic m-0" aria-label={label} role="img">
      <svg viewBox="0 0 160 90" aria-hidden="true" focusable="false">{children}</svg>
    </figure>
  );
}

/** Raspberry Pi Imager's three buttons, the middle one (Operating System) picked. */
export function ImagerPicture() {
  return (
    <StepPicture label="Raspberry Pi Imager: Device, Operating System, Storage">
      <rect x="4" y="8" width="152" height="74" rx="8" fill="none" stroke="currentColor" strokeWidth="2" opacity=".5" />
      {[0, 1, 2].map((n) => (
        <rect
          key={n}
          x={14 + n * 47}
          y="36"
          width="38"
          height="18"
          rx="5"
          fill={n === 1 ? 'var(--color-accent)' : 'none'}
          stroke={n === 1 ? 'var(--color-accent)' : 'currentColor'}
          strokeWidth="2"
          opacity={n === 1 ? 1 : 0.6}
        />
      ))}
      <path d="M62 66h36" stroke="currentColor" strokeWidth="2" strokeLinecap="round" opacity=".35" />
    </StepPicture>
  );
}

/** A USB stick going into a computer. */
export function UsbPicture() {
  return (
    <StepPicture label="A USB stick going into the computer">
      <rect x="70" y="14" width="82" height="58" rx="6" fill="none" stroke="currentColor" strokeWidth="2" opacity=".5" />
      <rect x="66" y="38" width="6" height="12" rx="1" fill="currentColor" opacity=".5" />
      <rect x="14" y="36" width="34" height="16" rx="4" fill="var(--color-accent)" />
      <rect x="48" y="39" width="12" height="10" rx="1" fill="none" stroke="currentColor" strokeWidth="2" />
      <path d="M58 44h4" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
    </StepPicture>
  );
}

/** The screen showing its code, and the setup key under it. */
export function CodePicture() {
  return (
    <StepPicture label="The screen shows a code, and a setup key under it">
      <rect x="20" y="6" width="120" height="70" rx="6" fill="none" stroke="currentColor" strokeWidth="2" opacity=".6" />
      <path d="M70 84h20" stroke="currentColor" strokeWidth="2" strokeLinecap="round" opacity=".6" />
      <text x="80" y="42" textAnchor="middle" fontSize="18" fontWeight="700" fill="var(--color-accent)" fontFamily="inherit">ACD-3FG</text>
      <text x="80" y="60" textAnchor="middle" fontSize="9" fill="currentColor" opacity=".6" fontFamily="inherit">Setup key K7PQ-4XM2</text>
    </StepPicture>
  );
}

/** Three step pictures in a row (they wrap on a phone). */
export function StepPictures({ children }: { children: ReactNode }) {
  return <div className="hda-step-pics">{children}</div>;
}

/** The other ways, closed until asked for. Open from the start when the guide begins on one of them. */
export function OtherWays({ title, open: initial = false, children }: { title: string; open?: boolean; children: ReactNode }) {
  const [open, setOpen] = useState(initial);
  const body = useId();
  const Icon = open ? ChevronDown : ChevronRight;
  return (
    <div className="hda-stack" data-other-ways="">
      <Button
        variant="quiet"
        className="hda-btn--wrap self-start"
        aria-expanded={open}
        aria-controls={body}
        onClick={() => setOpen((was) => !was)}
      >
        <Icon className="hda-flip-rtl" aria-hidden="true" size={16} />
        {title}
      </Button>
      {open ? <div id={body} className="hda-stack">{children}</div> : null}
    </div>
  );
}

/**
 * The support table, in the same words the screen's own page uses (backend
 * provision/updates.py names the tiers Full, Standard and Light).
 */
export function DeviceTiers() {
  return (
    <div className="hda-stack" data-device-tiers="">
      <h3 className="hda-h3">What each device can do</h3>
      <Table className="hda-table">
        <thead>
          <tr><th scope="col">Device</th><th scope="col">Tier</th><th scope="col">What you get</th></tr>
        </thead>
        <tbody>
          <tr data-tier="full"><td>Raspberry Pi 5</td><td>Full</td><td>Everything, with every effect and several live cameras</td></tr>
          <tr data-tier="standard"><td>Raspberry Pi 4, Pi 400</td><td>Standard</td><td>Everything, with lighter effects</td></tr>
          <tr data-tier="light"><td>Raspberry Pi 3, Zero 2 W</td><td>Light</td><td>No live camera video, simpler motion</td></tr>
          <tr data-tier="full">
            <td>Mini PC with AMD Radeon or Intel graphics, about 2020 or newer, 4 GB of memory or more</td>
            <td>Full</td>
            <td>Everything, with every effect and several live cameras</td>
          </tr>
          <tr data-tier="standard"><td>Older or slower mini PCs</td><td>Standard</td><td>Everything, with lighter effects</td></tr>
          <tr data-tier="light">
            <td>A mini PC whose graphics are not working</td>
            <td>Light</td>
            <td>No live camera video, simpler motion. Install the graphics firmware to get more.</td>
          </tr>
        </tbody>
      </Table>
      <p className="m-0 hda-dim text-sm">
        Not supported: 32-bit systems, Raspberry Pi OS Bullseye or older, and Ubuntu's Chromium (it only comes as a snap,
        which the screen cannot use). Use the Homeframe image or Debian instead.{' '}
        <HelpLink article="raspberry-pi">Pi screens</HelpLink> · <HelpLink article="mini-pc">Mini PC screens</HelpLink>
      </p>
    </div>
  );
}
