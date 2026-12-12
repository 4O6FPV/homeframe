/**
 * Add a screen → A device you already own (#148): wall panels (Sonoff NSPanel
 * Pro, Shelly Wall Display), Frameo-class photo frames and e-readers.
 *
 * A guide, not a new way to pair: each device is added through a flow that
 * already exists (the tablet app over ADB, a browser's pairing code, a kiosk
 * app, the e-ink page). What this page adds is the part that differs per
 * device: which of those flows it can use, and its limits, said BEFORE the
 * admin starts, with where each was read.
 *
 * Homeframe has run none of these. Every device says so, and asks for a
 * device report (docs/HARDWARE.md).
 *
 * The catalog, its sentences included, is the server's (backend
 * panels/devices.py, eink/readers.py), as the kiosk apps' is.
 */

import { useEffect, useState } from 'react';

import { api, ApiError } from '../../api';
import type { OwnedDevice, OwnedDevices as Catalog } from '../../api/panels';
import { t } from '../../../src/core/i18n.js';
import { Section } from '../Shell';
import { Button, Chip, Empty, Field, Select, Status } from '../ui/ad';

const REPORT = 'https://github.com/homeframe/homeframe/issues/new?template=device.yml';

/** Where each way of adding continues. */
function next(device: OwnedDevice): { href: string; label: string } | null {
  if (device.way === 'app') return { href: '#/screens/add/tablet', label: t('admin.owned.next.app') };
  if (device.way === 'browser') return { href: '#/screens/add/browser', label: t('admin.owned.next.browser') };
  return null;
}

function Device({ device }: { device: OwnedDevice }) {
  const go = next(device);
  const glass = device.width && device.height
    ? t('admin.owned.glass', {
      width: device.width, height: device.height,
      inches: device.inches ?? 0, ppi: device.ppi ?? 0,
    })
    : t('admin.owned.glass.unknown');
  return (
    <div className="hda-stack" data-owned-device={device.id} data-way={device.way}>
      <p className="m-0">
        <Chip tone="alert">{t('admin.owned.level')}</Chip>{' '}
        <Chip>{t(`admin.owned.way.${device.way}`)}</Chip>
        {device.frame ? <>{' '}<Chip>{t('admin.owned.frame')}</Chip></> : null}
      </p>
      <p className="hda-dim m-0 max-w-(--measure)">
        {device.android}{'. '}{glass}{' '}{t(`admin.owned.tier.${device.tier}`)}
      </p>
      <div>
        <h3 className="m-0 text-sm">{t('admin.owned.limits')}</h3>
        <ul className="m-0 grid gap-2xs max-w-(--measure)" data-owned-limits="">
          {device.limits.map((limit) => <li key={limit}>{limit}</li>)}
        </ul>
      </div>
      <div>
        <h3 className="m-0 text-sm">{t(device.way === 'none' ? 'admin.owned.steps.none' : 'admin.owned.steps')}</h3>
        <ol className="m-0 grid gap-2xs max-w-(--measure)" data-owned-steps="">
          {device.steps.map((step) => <li key={step}>{step}</li>)}
        </ol>
      </div>
      <div>
        <h3 className="m-0 text-sm">{t('admin.owned.entities')}</h3>
        <p className="m-0 max-w-(--measure)">{device.entities}</p>
      </div>
      {go ? (
        <div className="hda-row">
          <a className="hda-btn hda-btn--primary" href={go.href}>{go.label}</a>
          {device.way === 'browser' ? <a className="hda-btn" href="#/screens/add/kiosk">{t('admin.owned.next.kiosk')}</a> : null}
        </div>
      ) : null}
      <p className="hda-dim m-0 max-w-(--measure)" data-owned-sources="">
        {t('admin.owned.sources', { date: device.read_on })}{' '}
        {device.sources.map((source, index) => (
          <span key={source.url}>
            {index > 0 ? ' · ' : ''}
            <a href={source.url} target="_blank" rel="noreferrer">{source.label}</a>
          </span>
        ))}
      </p>
      <p className="hda-dim m-0 max-w-(--measure)">
        {t('admin.owned.report')}{' '}
        <a href={REPORT} target="_blank" rel="noreferrer">{t('admin.owned.report.link')}</a>
      </p>
    </div>
  );
}

export function OwnedDevices() {
  const [catalog, setCatalog] = useState<Catalog | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [chosen, setChosen] = useState('');
  const load = () => {
    setError(null);
    api.ownedDevices().then(setCatalog, (cause) => setError(cause instanceof ApiError ? cause.message : String(cause)));
  };
  useEffect(load, []);

  if (!catalog) {
    return (
      <Section id="add-owned" title={t('admin.owned.title')}>
        {error ? (
          <div className="hda-row">
            <Status status={{ tone: 'error', message: t('admin.owned.failed', { error }) }} className="hda-grow" />
            <Button onClick={load}>{t('admin.owned.retry')}</Button>
          </div>
        ) : <Empty nothingToDo>{t('admin.owned.loading')}</Empty>}
      </Section>
    );
  }
  const device = catalog.devices.find((one) => one.id === chosen) ?? null;
  const groups: Array<OwnedDevice['group']> = ['wall_panel', 'photo_frame'];
  return (
    <>
      <Section
        id="add-owned"
        title={t('admin.owned.title')}
        hint={t('admin.owned.hint', { android: catalog.min_android, webview: catalog.min_webview })}
      >
        <Field label={t('admin.owned.pick')}>
          <Select value={chosen} onChange={(event) => setChosen(event.target.value)}>
            <option value="">{t('admin.owned.pick.none')}</option>
            {groups.map((group) => (
              <optgroup key={group} label={t(`admin.owned.group.${group}`)}>
                {catalog.devices.filter((one) => one.group === group).map((one) => (
                  <option key={one.id} value={one.id}>{one.name}</option>
                ))}
              </optgroup>
            ))}
          </Select>
        </Field>
        {device ? <Device device={device} /> : null}
      </Section>
      <Section id="add-owned-readers" title={t('admin.owned.readers.title')} hint={t('admin.owned.readers.hint')}>
        <ul className="m-0 grid gap-xs max-w-(--measure)">
          {catalog.readers.map((reader) => (
            <li key={reader.client} data-owned-reader={reader.client}>
              <a href={reader.url} target="_blank" rel="noreferrer">{reader.name}</a>
              {'. '}{reader.needs}{' '}
              <span className="hda-dim">{reader.models.join(', ')}.</span>
            </li>
          ))}
        </ul>
        <div className="hda-row">
          <a className="hda-btn hda-btn--primary" href="#/screens/eink">{t('admin.owned.readers.go')}</a>
        </div>
      </Section>
    </>
  );
}
