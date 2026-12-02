/**
 * "Add a kiosk app": a screen that already runs FreeKiosk, Panel Assistant,
 * TouchKio, WallPanel or Fully Kiosk joins the Screens page as it is (#51,
 * docs/ADOPT-KIOSKS.md).
 *
 * What was found on the house's MQTT broker and in Home Assistant comes first,
 * one Adopt button each; below it, the app chosen by hand with its topic. The
 * app is tested before it is added, and every capability it lacks is said in
 * the server's words (kiosk/apps.py), so nobody discovers it at 11 p.m. when
 * the screen will not go dark. Fully Kiosk keeps its own form (FullyDevice).
 */

import { useEffect, useMemo, useState } from 'react';

import { api } from '../../api';
import type {
  AdoptedKioskApp, DashboardSummary, KioskAppId, KioskAppInfo, KioskCapability, KioskFound, KioskTestResult, RoomInfo,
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

const ORDER: KioskAppId[] = ['freekiosk', 'panel_assistant', 'touchkio', 'wallpanel', 'fully'];
const CAPABILITIES: KioskCapability[] = ['set_url', 'screen_on', 'screen_off', 'brightness', 'reload', 'battery'];

function capabilityLabel(capability: KioskCapability): string {
  return t(`admin.kiosk.capability.${capability}`);
}

export function AdoptKiosk() {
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
  const [issued, setIssued] = useState(null as Issued | null);
  const test = useAction();
  const add = useAction();

  const refresh = () => {
    api.kioskFound().then(setFound).catch(() => setFound(null));
  };
  useEffect(() => {
    api.kioskApps().then(({ apps: list }) => setApps(list)).catch(() => undefined);
    api.listRooms().then(({ rooms: list }) => setRooms(list)).catch(() => undefined);
    api.listDashboards().then(({ dashboards }) => setBoards(dashboards.filter(isWindowBoard))).catch(() => undefined);
    refresh();
  }, []);

  const app = useMemo(() => apps.find((entry) => entry.id === appId), [apps, appId]);
  const panelAssistants = (found?.found ?? []).filter((entry) => entry.app === 'panel_assistant');
  const busy = test.status?.tone === 'busy' || add.status?.tone === 'busy';

  const choose = (next: KioskAppId, nextRef = '', nextName = '') => {
    setAppId(next);
    setRef(nextRef);
    setName(nextName);
    setTested(null);
  };

  const runTest = () => test.run(t('admin.kiosk.testing'), async () => {
    setTested(null);
    const result = await api.testKiosk({ app: appId as AdoptedKioskApp, ref: ref.trim() });
    if (!result.ok) throw new Error(result.error ?? t('admin.kiosk.noAnswer'));
    setTested(result);
    if (result.ref) setRef(result.ref);
    const status = result.status;
    return status && typeof status.battery_level === 'number'
      ? t('admin.kiosk.foundBattery', { app: app?.name ?? '', battery: status.battery_level })
      : t('admin.kiosk.found', { app: app?.name ?? '' });
  });

  const runAdd = () => add.run(t('admin.kiosk.adding'), async () => {
    const { panels } = await api.listPanels();
    const id = freeId(name.trim(), panels.map((panel) => panel.id), 'screen');
    const result = await api.adoptKiosk({
      id,
      name: name.trim(),
      app: appId as AdoptedKioskApp,
      ref: (tested?.ref ?? ref).trim(),
      ...(room ? { room_id: room } : {}),
      ...(board ? { dashboard_id: board } : {}),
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
        {appId === 'panel_assistant' ? (
          <Field label={t('admin.kiosk.panel.label')} hint={found?.ha_connected === false ? t('admin.kiosk.noHa') : undefined}>
            <Select
              value={ref}
              onChange={(event) => {
                const picked = panelAssistants.find((entry) => entry.ref === event.target.value);
                choose('panel_assistant', event.target.value, picked?.name ?? name);
              }}
            >
              <option value="">{t('admin.kiosk.panel.choose')}</option>
              {panelAssistants.map((entry) => <option key={entry.ref} value={entry.ref}>{entry.name}</option>)}
            </Select>
          </Field>
        ) : appId !== 'fully' ? (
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
            <Button disabled={!ref.trim() || busy} onClick={runTest}>{t('admin.kiosk.test')}</Button>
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
