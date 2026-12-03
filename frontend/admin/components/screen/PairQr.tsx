/**
 * "Scan with the Homeframe app" (#108): a QR code on Add a screen that the
 * Homeframe app on a phone or tablet scans from its first screen ("Scan a
 * code"), for when it cannot find this server by itself (another network,
 * where announcements never arrive).
 *
 * The code is this server's address and a one-time invite
 * (`<origin>/pair?invite=<token>`, backend POST /api/pair/invite). The app
 * asks that address for a pairing code with the invite; the waiting list then
 * marks that device with this invite's id, and this section offers it at once:
 * "moto g play - 2024 scanned it · Set it up", with its code filled in. A new
 * invite is made when this one is used or runs out.
 *
 * The `qrcode` package draws into a canvas here, under the CSP's
 * `script-src 'self'` (as Accounts' invite does): nothing leaves the page.
 */

import QRCode from 'qrcode';
import { useEffect, useRef, useState } from 'react';

import { api, ApiError, type PairInvite, type ScreenWaiting } from '../../api';
import { useServerOrigin } from '../../lib/serverOrigin';
import { Section } from '../Shell';
import { Button, Status } from '../ui/ad';
import { t } from '../../../src/core/i18n.js';
import { type Prefill, WaitingCard } from '../FoundOnNetwork';

/** What the app scans: this server's address and the invite. */
export function inviteUrl(origin: string, token: string): string {
  return `${origin.replace(/\/+$/, '')}/pair?invite=${encodeURIComponent(token)}`;
}

/** A little before it runs out, so the code on show is never a dead one. */
const RENEW_EARLY_S = 15;

export function PairQr({ waiting, onSetUp }: {
  waiting: ScreenWaiting[];
  onSetUp: (prefill: Prefill) => void;
}) {
  const origin = useServerOrigin();
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [invite, setInvite] = useState<PairInvite | null>(null);
  /** Every invite this page has shown: a device that scanned an earlier one is still offered. */
  const [mine, setMine] = useState<string[]>([]);
  const [round, setRound] = useState(0);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    let timer: number | undefined;
    setError(null);
    api.pairInvite()
      .then((made) => {
        if (!live) return;
        setInvite(made);
        setMine((had) => [...had.slice(-9), made.invite_id]);
        timer = window.setTimeout(() => setRound((n) => n + 1), Math.max(30, made.expires_in - RENEW_EARLY_S) * 1000);
      })
      .catch((caught) => { if (live) setError(caught instanceof ApiError ? caught.message : t('admin.pairQr.error')); });
    return () => { live = false; window.clearTimeout(timer); };
  }, [round]);

  const url = invite ? inviteUrl(origin, invite.token) : null;
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas || !url) return;
    QRCode.toCanvas(canvas, url, { width: 200, margin: 2 }).catch((cause: Error) => setError(cause.message));
  }, [url]);

  const offered = waiting.filter((entry) => entry.code && entry.invite && mine.includes(entry.invite));
  // The one on show was used: the next device gets a fresh one.
  const used = Boolean(invite && waiting.some((entry) => entry.invite === invite.invite_id));
  useEffect(() => {
    if (used) setRound((n) => n + 1);
  }, [used]);

  return (
    <Section
      id="add-qr"
      title={t('admin.pairQr.title')}
      hint={t('admin.pairQr.hint')}
    >
      <div className="flex flex-wrap items-start gap-md">
        <div className="hda-surface hda-surface--inset grid justify-items-center gap-xs p-sm">
          {url && !error ? (
            <canvas ref={canvasRef} className="block rounded-lg" role="img" aria-label={t('admin.pairQr.qrLabel')} data-invite={invite?.invite_id} />
          ) : (
            <div className="grid size-[200px] place-items-center hda-dim hda-small">{error ? t('admin.pairQr.none') : t('admin.pairQr.making')}</div>
          )}
        </div>
        <div className="hda-stack min-w-0 flex-[1_1_18rem]">
          <p className="m-0">{t('admin.pairQr.how')}</p>
          <p className="m-0 hda-small hda-dim">{t('admin.pairQr.once', { origin })}</p>
          {error && (
            <>
              <Status status={{ tone: 'error', message: error }} />
              <Button size="sm" onClick={() => setRound((n) => n + 1)}>{t('admin.pairQr.retry')}</Button>
            </>
          )}
          {offered.length > 0 && (
            <ul className="hda-stack m-0 list-none p-0" aria-label={t('admin.pairQr.scannedList')}>
              {offered.map((entry) => (
                <WaitingCard key={`${entry.address}-${entry.code}`} entry={entry} scanned onSetUp={onSetUp} />
              ))}
            </ul>
          )}
        </div>
      </div>
    </Section>
  );
}
