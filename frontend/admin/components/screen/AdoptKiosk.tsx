/**
 * "Add a kiosk app": a screen that already runs FreeKiosk, Kiosk Satellite,
 * Panel Assistant, TouchKio, WallPanel or Fully Kiosk joins the Screens page as
 * it is (#51, #84, docs/ADOPT-KIOSKS.md).
 *
 * What was found on the house's MQTT broker and in Home Assistant comes first,
 * one Adopt button each; below it, the app chosen by hand with its topic. The
 * app is tested before it is added, and every capability it lacks is said in
 * the server's words (kiosk/apps.py), so nobody discovers it at 11 p.m. when
 * the screen will not go dark. Fully Kiosk keeps its own form (FullyDevice).
 *
 * Panel Assistant and Kiosk Satellite are picked from Home Assistant's devices.
 * Kiosk Satellite also takes its remote admin password, used once to log in so
 * Homeframe can send it the screen's page; without it, the page is set by hand.
 */

import { useEffect, useMemo, useRef, useState } from 'react';

import { api } from '../../api';
import type {
  AdoptedKioskApp, DashboardSummary, FreeKioskAnswer, FreeKioskLook, KioskAppId, KioskAppInfo, KioskCapability, KioskFound,
  KioskTestResult, RoomInfo,
} from '../../api';
import { isWindowBoard } from '../../lib/boards';
import { freeId } from '../../lib/ids';
import { useAction } from '../action';
import { AddFully } from '../FullyDevice';
import { HelpLink } from '../help/HelpSheet';
import { Section } from '../Shell';
import { TokenReveal, type Issued } from '../TokenReveal';
import { Button, Field, Input, Note, Select, Status } from '../ui/ad';
import { t } from '../../../src/core/i18n.js';

const ORDER: KioskAppId[] = ['freekiosk', 'kiosk_satellite', 'panel_assistant', 'touchkio', 'wallpanel', 'fully'];
/** Apps picked from Home Assistant's devices rather than named by an MQTT topic. */
const FROM_HA: KioskAppId[] = ['panel_assistant', 'kiosk_satellite'];
const CAPABILITIES: KioskCapability[] = ['set_url', 'screen_on', 'screen_off', 'brightness', 'reload', 'battery'];

function capabilityLabel(capability: KioskCapability): string {
  return t(`admin.kiosk.capability.${capability}`);
}

/** A Kiosk Satellite tablet found by the network sweep (Found on your network). */
export interface KioskPrefill {
  address: string;
  name: string;
  round?: number;
}

/** "192.0.2.40" from "http://192.0.2.40:2324" or "192.0.2.40". */
function hostOf(address: string | null | undefined): string {
  const text = (address ?? '').trim();
  if (!text) return '';
  try {
    return new URL(text.includes('://') ? text : `http://${text}`).hostname;
  } catch {
    return text;
  }
}

export function AdoptKiosk({ prefill }: { prefill?: KioskPrefill } = {}) {
  const [apps, setApps] = useState([] as KioskAppInfo[]);
  const [found, setFound] = useState(null as KioskFound | null);
  const [rooms, setRooms] = useState([] as RoomInfo[]);
  const [boards, setBoards] = useState([] as DashboardSummary[]);
  const [appId, setAppId] = useState('freekiosk' as KioskAppId);
  const [ref, setRef] = useState('');
  const [name, setName] = useState('');
  const [room, setRoom] = useState('');
  const [board, setBoard] = useState('');
  const [tested, setTested] = useState(null as KioskTestResult | null);
  const [password, setPassword] = useState('');
  const [address, setAddress] = useState('');
  const [via, setVia] = useState('mqtt' as 'mqtt' | 'rest');
  const [apiKey, setApiKey] = useState('');
  const [issued, setIssued] = useState(null as Issued | null);
  const test = useAction();
  const add = useAction();

  const [loaded, setLoaded] = useState(false);
  const applied = useRef(null as number | null);
  const refresh = () => {
    api.kioskFound().then(setFound).catch(() => setFound(null)).finally(() => setLoaded(true));
  };
  useEffect(() => {
    api.kioskApps().then(({ apps: list }) => setApps(list)).catch(() => undefined);
    api.listRooms().then(({ rooms: list }) => setRooms(list)).catch(() => undefined);
    api.listDashboards().then(({ dashboards }) => setBoards(dashboards.filter(isWindowBoard))).catch(() => undefined);
    refresh();
  }, []);

  const app = useMemo(() => apps.find((entry) => entry.id === appId), [apps, appId]);
  const haDevices = (found?.found ?? []).filter((entry) => entry.app === appId);
  const busy = test.status?.tone === 'busy' || add.status?.tone === 'busy';
  const satellite = appId === 'kiosk_satellite';
  const rest = via === 'rest' && Boolean(app?.rest);
  const satelliteAt = haDevices.find((entry) => entry.ref === ref)?.address ?? null;

  const choose = (next: KioskAppId, nextRef = '', nextName = '') => {
    setAppId(next);
    setRef(nextRef);
    setName(nextName);
    setTested(null);
    setPassword('');
    setAddress('');
    setVia('mqtt');
    setApiKey('');
  };

  // A Kiosk Satellite found on the network: its Home Assistant device, when
  // one reports the same address, is picked; the address fills in either way.
  useEffect(() => {
    if (!prefill || !loaded || applied.current === (prefill.round ?? 0)) return;
    applied.current = prefill.round ?? 0;
    const match = (found?.found ?? []).find(
      (entry) => entry.app === 'kiosk_satellite' && hostOf(entry.address) === hostOf(prefill.address),
    );
    choose('kiosk_satellite', match?.ref ?? '', match?.name ?? prefill.name);
    setAddress(match ? '' : prefill.address);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [prefill, loaded]);

  /** FreeKiosk through its REST API: the tablet's address and key, no topic. */
  const restBody = () => (rest
    ? { transport: 'rest' as const, address: address.trim(), ...(apiKey ? { api_key: apiKey } : {}) }
    : {});
  const canTest = rest ? Boolean(address.trim()) : Boolean(ref.trim());

  const remote = () => (satellite && password ? { password, ...(address.trim() ? { address: address.trim() } : {}) } : {});

  const runTest = () => test.run(t('admin.kiosk.testing'), async () => {
    setTested(null);
    const result = await api.testKiosk({ app: appId as AdoptedKioskApp, ref: rest ? '' : ref.trim(), ...remote(), ...restBody() });
    if (!result.ok) throw new Error(result.error ?? t('admin.kiosk.noAnswer'));
    setTested(result);
    if (result.ref && !rest) setRef(result.ref);
    const status = result.status;
    const said = status && typeof status.battery_level === 'number'
      ? t('admin.kiosk.foundBattery', { app: app?.name ?? '', battery: status.battery_level })
      : t('admin.kiosk.found', { app: app?.name ?? '' });
    return satellite && !result.sets_page ? `${said} ${t('admin.kiosk.satellite.byHand')}` : said;
  });

  const runAdd = () => add.run(t('admin.kiosk.adding'), async () => {
    const { panels } = await api.listPanels();
    const id = freeId(name.trim(), panels.map((panel) => panel.id), 'screen');
    const result = await api.adoptKiosk({
      id,
      name: name.trim(),
      app: appId as AdoptedKioskApp,
      ref: rest ? '' : (tested?.ref ?? ref).trim(),
      ...(room ? { room_id: room } : {}),
      ...(board ? { dashboard_id: board } : {}),
      ...remote(),
      ...restBody(),
    });
    setIssued({ id: result.panel.id, token: result.token, url: result.kiosk_url, note: result.note });
    choose(appId);
    refresh();
    return result.note;
  });

  return (
    <Section
      id="add-kiosk"
      title={t('admin.kiosk.title')}
      hint={t('admin.kiosk.hint')}
    >
      {issued ? <TokenReveal issued={issued} onDone={() => setIssued(null)} /> : null}

      <FoundKiosks found={found} apps={apps} onAdopt={(entry) => choose(entry.app, entry.ref, entry.name)} />

      <div className="hda-fields hda-fields--pair max-w-[48rem] [&>.hda-field]:content-start">
        <Field label={t('admin.kiosk.app.label')}>
          <Select value={appId} onChange={(event) => choose(event.target.value as KioskAppId)}>
            {ORDER.map((id) => (
              <option key={id} value={id}>{apps.find((entry) => entry.id === id)?.name ?? id}</option>
            ))}
          </Select>
        </Field>
        {FROM_HA.includes(appId) ? (
          <Field
            label={t('admin.kiosk.panel.label')}
            hint={found?.ha_connected === false
              ? t(satellite ? 'admin.kiosk.noHaSatellite' : 'admin.kiosk.noHa')
              : satellite && !haDevices.length ? t('admin.kiosk.satellite.none') : undefined}
          >
            <Select
              value={ref}
              onChange={(event) => {
                const picked = haDevices.find((entry) => entry.ref === event.target.value);
                const keep = address;
                choose(appId, event.target.value, picked?.name ?? name);
                setAddress(keep);
              }}
            >
              <option value="">{t('admin.kiosk.panel.choose')}</option>
              {haDevices.map((entry) => <option key={entry.ref} value={entry.ref}>{entry.name}</option>)}
            </Select>
          </Field>
        ) : appId !== 'fully' && !rest ? (
          <Field
            label={t('admin.kiosk.topic.label')}
            hint={t('admin.kiosk.topic.hint', { example: `${app?.topic_prefix ?? appId}/…` })}
          >
            <Input
              mono
              value={ref}
              autoComplete="off"
              placeholder={`${app?.topic_prefix ?? appId}/lobby`}
              onChange={(event) => { setRef(event.target.value); setTested(null); }}
            />
          </Field>
        ) : null}
      </div>

      {app?.rest ? (
        <div className="hda-fields hda-fields--pair max-w-[48rem] [&>.hda-field]:content-start">
          <Field label={t('admin.kiosk.via.label')} hint={t('admin.kiosk.via.hint')}>
            <Select value={via} onChange={(event) => { setVia(event.target.value as 'mqtt' | 'rest'); setTested(null); }}>
              <option value="mqtt">{t('admin.kiosk.via.mqtt')}</option>
              <option value="rest">{t('admin.kiosk.via.rest')}</option>
            </Select>
          </Field>
        </div>
      ) : null}

      {rest ? (
        <div className="hda-fields hda-fields--pair max-w-[48rem] [&>.hda-field]:content-start">
          <Field label={t('admin.kiosk.rest.address.label')} hint={t('admin.kiosk.rest.address.hint')}>
            <Input
              mono
              value={address}
              autoComplete="off"
              placeholder="192.168.0.40:8080"
              onChange={(event) => { setAddress(event.target.value); setTested(null); }}
            />
          </Field>
          <Field label={t('admin.kiosk.rest.key.label')} hint={t('admin.kiosk.rest.key.hint')}>
            <Input
              type="password"
              value={apiKey}
              autoComplete="off"
              onChange={(event) => { setApiKey(event.target.value); setTested(null); }}
            />
          </Field>
        </div>
      ) : null}

      {rest ? (
        <LookForFreeKiosk
          onUse={(answer) => {
            setAddress(answer.port === 8080 ? answer.address : `${answer.address}:${answer.port}`);
            if (!name.trim() && answer.name) setName(answer.name);
            setTested(null);
          }}
        />
      ) : null}

      {satellite ? (
        <div className="hda-fields hda-fields--pair max-w-[48rem] [&>.hda-field]:content-start">
          <Field label={t('admin.kiosk.satellite.password.label')} hint={t('admin.kiosk.satellite.password.hint')}>
            <Input
              type="password"
              value={password}
              autoComplete="off"
              onChange={(event) => { setPassword(event.target.value); setTested(null); }}
            />
          </Field>
          <Field label={t('admin.kiosk.satellite.address.label')} hint={t('admin.kiosk.satellite.address.hint')}>
            <Input
              mono
              value={address}
              autoComplete="off"
              placeholder={satelliteAt ?? 'http://192.168.0.40:2324'}
              onChange={(event) => { setAddress(event.target.value); setTested(null); }}
            />
          </Field>
        </div>
      ) : null}

      {app ? <WhatItCanDo app={app} /> : null}

      {appId === 'fully' ? (
        <AddFully onCreated={setIssued} />
      ) : (
        <>
          <div className="hda-fields hda-fields--pair max-w-[48rem] [&>.hda-field]:content-start">
            <Field label={t('admin.kiosk.name.label')}>
              <Input value={name} placeholder={t('admin.kiosk.name.placeholder')} onChange={(event) => setName(event.target.value)} />
            </Field>
            <Field label={t('admin.kiosk.room.label')}>
              <Select value={room} onChange={(event) => setRoom(event.target.value)}>
                <option value="">—</option>
                {rooms.map((entry) => <option key={entry.id} value={entry.id}>{entry.name}</option>)}
              </Select>
            </Field>
            <Field label={t('admin.kiosk.board.label')} hint={t('admin.kiosk.board.hint')}>
              <Select value={board} onChange={(event) => setBoard(event.target.value)}>
                <option value="">{t('admin.kiosk.board.room')}</option>
                {boards.map((entry) => <option key={entry.id} value={entry.id}>{entry.name}</option>)}
              </Select>
            </Field>
          </div>
          <div className="hda-row">
            <Button disabled={!canTest || busy} onClick={runTest}>{t('admin.kiosk.test')}</Button>
            <Button
              variant="primary"
              disabled={!tested || !/[a-z0-9]/i.test(name) || busy}
              title={tested ? undefined : t('admin.kiosk.testFirst')}
              onClick={runAdd}
            >
              {t('admin.kiosk.add')}
            </Button>
            <Status className="hda-grow" status={add.status ?? test.status} />
          </div>
        </>
      )}
    </Section>
  );
}

/**
 * FreeKiosk announces nothing, so it is looked for only when asked (#271): the
 * server asks its REST port on its own network (kiosk/freekiosk_find.py). What
 * answered fills in the address; the key is still typed.
 */
export function LookForFreeKiosk({ onUse }: { onUse: (answer: FreeKioskAnswer) => void }) {
  const [look, setLook] = useState(null as FreeKioskLook | null);
  const action = useAction();
  const busy = action.status?.tone === 'busy';
  const run = () => action.run(t('admin.kiosk.rest.looking'), async () => {
    setLook(null);
    const result = await api.lookForFreeKiosk();
    setLook(result);
    return result.found.length ? t('admin.kiosk.rest.look.done', { count: result.found.length }) : '';
  });
  const nameOf = (answer: FreeKioskAnswer) => answer.name || t('admin.kiosk.rest.look.needsKey');
  return (
    <div className="grid max-w-[48rem] gap-sm">
      <div className="hda-row">
        <Button disabled={busy} onClick={run}>{t('admin.kiosk.rest.look')}</Button>
        <Status className="hda-grow" status={action.status} />
      </div>
      <p className="m-0 text-sm text-ink-2">{t('admin.kiosk.rest.look.hint')}</p>
      {look && look.found.length ? (
        <ul className="m-0 grid list-none gap-xs p-0" aria-label={t('admin.kiosk.rest.look.found')}>
          {look.found.map((answer) => (
            <li key={`${answer.address}:${answer.port}`} className="hda-row">
              <span className="hda-grow">
                <b>{nameOf(answer)}</b> <span className="text-ink-2">· <code>{answer.address}</code></span>
                {answer.needs_key ? <span className="block text-sm text-ink-2">{t('admin.kiosk.rest.look.needsKeyHint')}</span> : null}
              </span>
              <Button size="sm" aria-label={t('admin.kiosk.rest.look.useOne', { name: nameOf(answer) })} onClick={() => onUse(answer)}>
                {t('admin.kiosk.rest.look.use')}
              </Button>
            </li>
          ))}
        </ul>
      ) : null}
      {look && !look.found.length ? (
        <Note>
          {look.bridge
            ? t('admin.kiosk.rest.look.bridge')
            : look.subnets.length
              ? t('admin.kiosk.rest.look.none', { networks: look.subnets.join(', ') })
              : t('admin.kiosk.rest.look.nowhere')}
        </Note>
      ) : null}
    </div>
  );
}

function FoundKiosks({ found, apps, onAdopt }: {
  found: KioskFound | null;
  apps: KioskAppInfo[];
  onAdopt: (entry: KioskFound['found'][number]) => void;
}) {
  if (!found) return null;
  const nameOf = (id: string) => apps.find((entry) => entry.id === id)?.name ?? id;
  return (
    <div className="grid gap-sm">
      {found.found.length ? (
        <ul className="m-0 grid list-none gap-xs p-0" aria-label={t('admin.kiosk.found.label')}>
          {found.found.map((entry) => (
            <li key={`${entry.app}:${entry.ref}`} className="hda-row">
              <span className="hda-grow">
                <b>{entry.name}</b> <span className="text-ink-2">{nameOf(entry.app)} · <code>{entry.detail}</code></span>
              </span>
              <Button
                size="sm"
                aria-label={t('admin.kiosk.adoptOne', { name: entry.name })}
                onClick={() => onAdopt(entry)}
              >
                {t('admin.kiosk.adopt')}
              </Button>
            </li>
          ))}
        </ul>
      ) : (
        <p className="m-0 text-sm text-ink-2">{t('admin.kiosk.found.none')}</p>
      )}
      {!found.mqtt_connected ? <Note>{t('admin.kiosk.noMqtt')}</Note> : null}
    </div>
  );
}

/** What the chosen app can and cannot do, and the way to the full feature set. */
function WhatItCanDo({ app }: { app: KioskAppInfo }) {
  return (
    <div className="grid gap-xs">
      <ul className="m-0 grid list-none gap-2xs p-0 text-sm" aria-label={t('admin.kiosk.can.label', { app: app.name })}>
        {CAPABILITIES.map((capability) => {
          const said = app.capabilities[capability];
          return (
            <li key={capability}>
              <b>{capabilityLabel(capability)}:</b>{' '}
              {said.available ? t('admin.kiosk.can.yes') : t('admin.kiosk.can.no')}
              {said.note ? <span className="text-ink-2"> {said.note}</span> : null}
            </li>
          );
        })}
      </ul>
      <p className="m-0 text-sm text-ink-2">
        {app.android ? t('admin.kiosk.switch.android') : t('admin.kiosk.switch.pi')}{' '}
        <HelpLink article={app.help}>{t('admin.kiosk.help', { app: app.name })}</HelpLink>
      </p>
    </div>
  );
}
