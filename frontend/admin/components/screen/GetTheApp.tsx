/**
 * "Download the app" on Add a screen (#111): the Homeframe app this server
 * holds, for a first install on a phone or tablet. A link and a QR code to
 * `<origin>/app/homeframe.apk` (backend api/app_update.py), which needs no
 * sign-in on the house's own network, as a pairing code does; from outside
 * it, the person signs in first.
 *
 * After the first install the app keeps itself up to date: as someone's
 * personal app it asks this server (docs/TABLET-APP.md, "Updates without
 * ADB"), and a room's tablet is updated over ADB.
 */

import QRCode from 'qrcode';
import { useEffect, useRef, useState } from 'react';

import { api, type TabletBuild } from '../../api';
import { useServerOrigin } from '../../lib/serverOrigin';
import { Section } from '../Shell';
import { Status } from '../ui/ad';
import { t } from '../../../src/core/i18n.js';

/** Where the app is downloaded from. */
export function appUrl(origin: string): string {
  return `${origin.replace(/\/+$/, '')}/app/homeframe.apk`;
}

/** "48 MB". */
export function megabytes(bytes: number): string {
  return `${Math.max(1, Math.round(bytes / (1024 * 1024)))} MB`;
}

export function GetTheApp() {
  const origin = useServerOrigin();
  const canvasRef = useRef<HTMLCanvasElement>(null);
  // undefined while asking; null when the server holds no tablet app.
  const [build, setBuild] = useState<TabletBuild | null | undefined>(undefined);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    api.tabletApks()
      .then((found) => { if (live) setBuild(found.newest_build ?? null); })
      .catch(() => { if (live) { setBuild(null); setError(t('admin.getApp.error')); } });
    return () => { live = false; };
  }, []);

  const url = appUrl(origin);
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas || !build) return;
    QRCode.toCanvas(canvas, url, { width: 160, margin: 2 }).catch((cause: Error) => setError(cause.message));
  }, [url, build]);

  if (build === undefined) return null;

  return (
    <Section id="add-get-app" title={t('admin.getApp.title')} hint={t('admin.getApp.hint')}>
      {build ? (
        <div className="flex flex-wrap items-start gap-md">
          <div className="hda-surface hda-surface--inset grid justify-items-center gap-xs p-sm">
            <canvas ref={canvasRef} className="block rounded-lg" role="img" aria-label={t('admin.getApp.qrLabel')} />
          </div>
          <div className="hda-stack min-w-0 flex-[1_1_18rem]">
            <p className="m-0">
              <a href={url} download>{t('admin.getApp.link', { version: build.version_name, size: megabytes(build.size) })}</a>
            </p>
            <p className="m-0">{t('admin.getApp.how')}</p>
            <p className="m-0 hda-small hda-dim">{t('admin.getApp.where')}</p>
          </div>
        </div>
      ) : (
        <p className="m-0 hda-dim">{t('admin.getApp.none')}</p>
      )}
      {error ? <Status status={{ tone: 'error', message: error }} /> : null}
    </Section>
  );
}
