/**
 * Screens → Add a screen → Small touchscreen (#58): cheap ESP32 touch panels as
 * room remotes, by an ESPHome config Homeframe writes (docs/ESP32-SCREENS.md).
 *
 * Adding one makes its key (shown once) and its config, written from its room
 * as the room is now: the admin copies or downloads it into ESPHome. Nothing
 * is pushed to a device from this page. Each screen's health line is the
 * house status's (it checks in every minute), the same one the Screens list
 * and Home show.
 */

import { useCallback, useEffect, useState } from 'react';

import { api, ApiError, type RoomInfo } from '../api';
import { espConfigUrl, type EspKeyed, type EspListing, type EspScreen, type EspSummary } from '../api/esp';
import { Section } from './Shell';
import { ScreenLanguage, useHouseLanguage } from './ScreenLanguage';
import { ScreenStatusCell } from './ScreenStatus';
import { Button, Empty, EmptyState, Field, Input, Note, Select, Status } from './ui/ad';
import { confirmDialog } from './ui/confirm';
import { Copyable } from './ui/Copyable';
import { isolate } from '../../src/core/format.js';
import { useRefreshHouseStatus } from '../lib/houseStatus';
import { useServerOrigin } from '../lib/serverOrigin';
import { goTo } from '../lib/utils';
import { t } from '../../src/core/i18n.js';

type Feedback = { tone: 'ok' | 'error' | 'busy'; message: string } | null;

const said = (cause: unknown) =>
  cause instanceof ApiError ? cause.message : String(cause instanceof Error ? cause.message : cause);

/** What a config puts on the screen, in sentences. */
export function summaryLines(summary: EspSummary): string[] {
  const lines = [t('admin.esp.summary.always')];
  if (!summary.home_assistant) return lines;
  if (!summary.controls) return [...lines, t('admin.esp.summary.none')];
  if (summary.lights > 0) lines.push(t('admin.esp.summary.lights', { count: summary.lights }));
  const tiles = [
    ...summary.light_tiles,
    ...summary.scenes,
    ...(summary.media ? [t('admin.esp.summary.playPause', { name: summary.media })] : []),
  ];
  if (tiles.length > 0) lines.push(t('admin.esp.summary.tiles', { names: tiles.map((name) => isolate(name)).join(', ') }));
  if (summary.climate) lines.push(t('admin.esp.summary.climate', { name: isolate(summary.climate) }));
  return lines;
}

/** The keys and config of a new screen, the one time the keys are shown. */
function Reveal({ keyed, server, onDone }: { keyed: EspKeyed; server: string; onDone: () => void }) {
  const name = isolate(keyed.screen.name);
  return (
    <Section id="esp-key" title={t('admin.esp.reveal.title', { name })} hint={t('admin.esp.reveal.hint')}>
      <Field label={t('admin.esp.summary.label')} as="div">
        <ul className="m-0 ps-md" data-esp-summary>
          {summaryLines(keyed.summary).map((line) => <li key={line}>{line}</li>)}
        </ul>
      </Field>
      <Copyable label={t('admin.esp.reveal.secrets')} text={keyed.secrets} rows={3} hint={t('admin.esp.reveal.secretsHint')} />
      <Copyable label={t('admin.esp.reveal.yaml')} text={keyed.yaml} rows={18} />
      <div className="hda-row">
        <a className="hda-btn hda-btn--sm" href={espConfigUrl(keyed.screen.id, server)} download>
          {t('admin.esp.reveal.download')}
        </a>
      </div>
      {keyed.summary.home_assistant ? <Note tone="accent">{t('admin.esp.reveal.actions')}</Note> : null}
      <Button variant="primary" onClick={onDone}>{t('admin.esp.reveal.done')}</Button>
    </Section>
  );
}

function Add({ listing, rooms, onKeyed }: {
  listing: EspListing; rooms: RoomInfo[]; onKeyed: (keyed: EspKeyed, server: string) => void;
}) {
  const [name, setName] = useState('');
  const [model, setModel] = useState(listing.boards[0]?.id ?? '');
  const [room, setRoom] = useState('');
  const origin = useServerOrigin();
  const [server, setServer] = useState(window.location.origin);
  // Inside Home Assistant, the server's own address arrives a moment later.
  useEffect(() => setServer((current) => (current === window.location.origin ? origin : current)), [origin]);
  const [status, setStatus] = useState<Feedback>(null);
  const board = listing.boards.find((entry) => entry.id === model);
  const add = async () => {
    setStatus({ tone: 'busy', message: t('admin.esp.add.busy') });
    try {
      const keyed = await api.addEspScreen({ name: name.trim(), model, server: server.trim(), room_id: room || undefined });
      setStatus(null);
      setName('');
      onKeyed(keyed, server.trim());
    } catch (cause) {
      setStatus({ tone: 'error', message: said(cause) });
    }
  };
  return (
    <Section id="esp-add" title={t('admin.esp.add.title')} hint={t('admin.esp.add.hint')}>
      {!listing.home_assistant ? <Note>{t('admin.esp.standalone')}</Note> : null}
      <Field label={t('admin.esp.add.name')}>
        <Input id="esp-add-name" value={name} maxLength={128} placeholder={t('admin.esp.add.namePlaceholder')}
          onChange={(event) => setName(event.target.value)} />
      </Field>
      <Field label={t('admin.esp.add.board')} hint={[t('admin.esp.add.boardHint'), board?.note].filter(Boolean).join(' ')}>
        <Select value={model} onChange={(event) => setModel(event.target.value)}>
          {listing.boards.map((entry) => <option key={entry.id} value={entry.id}>{entry.name}</option>)}
        </Select>
      </Field>
      {board ? (
        <p className="hda-field__hint" data-esp-sources>
          {t('admin.esp.add.pins')}{' '}
          {board.sources.map((source, index) => (
            <span key={source.url}>
              {index > 0 ? '; ' : ''}
              <a href={source.url} target="_blank" rel="noreferrer">{source.title}</a>
            </span>
          ))}
        </p>
      ) : null}
      <Field label={t('admin.esp.add.room')}
        hint={t(listing.home_assistant ? 'admin.esp.add.roomHint' : 'admin.esp.add.roomHintStandalone')}>
        <Select value={room} onChange={(event) => setRoom(event.target.value)}>
          <option value="">{t('admin.esp.add.noRoom')}</option>
          {rooms.map((entry) => <option key={entry.id} value={entry.id}>{entry.name}</option>)}
        </Select>
      </Field>
      <Field label={t('admin.esp.add.server')} hint={t('admin.esp.add.serverHint')}>
        <Input mono value={server} onChange={(event) => setServer(event.target.value)} />
      </Field>
      <Button variant="primary" disabled={!name.trim() || !model} onClick={add}>{t('admin.esp.add.submit')}</Button>
      <Status status={status} />
    </Section>
  );
}

/** A screen's room and language, changed after it was added. Both shape the
 *  config (the buttons are the room's; the clock's format is the language's),
 *  so saving says to download and install it again. */
function ScreenSettings({ screen, rooms, onSaved }: { screen: EspScreen; rooms: RoomInfo[]; onSaved: () => void }) {
  const [room, setRoom] = useState(screen.room_id ?? '');
  const [locale, setLocale] = useState<string | null>(screen.locale ?? null);
  const [rotation, setRotation] = useState(screen.rotation ?? 0);
  const house = useHouseLanguage();
  const [status, setStatus] = useState<Feedback>(null);
  const changed = room !== (screen.room_id ?? '') || (locale ?? '') !== (screen.locale ?? '')
    || rotation !== (screen.rotation ?? 0);
  const save = async () => {
    setStatus({ tone: 'busy', message: t('admin.esp.settings.saving') });
    try {
      await api.patchEspScreen(screen.id, { room_id: room, locale: locale ?? '', rotation });
      setStatus({ tone: 'ok', message: t(changed ? 'admin.esp.settings.savedReflash' : 'admin.esp.settings.saved') });
      onSaved();
    } catch (cause) {
      setStatus({ tone: 'error', message: said(cause) });
    }
  };
  return (
    <div className="basis-full" role="group" aria-label={t('admin.esp.settings.group', { name: screen.name })} data-esp-settings>
      <Field label={t('admin.esp.settings.room')}>
        <Select value={room} onChange={(event) => setRoom(event.target.value)}>
          <option value="">{t('admin.esp.add.noRoom')}</option>
          {rooms.map((entry) => <option key={entry.id} value={entry.id}>{entry.name}</option>)}
        </Select>
      </Field>
      <div className="hda-field">
        <label className="hda-field__label" htmlFor={`esp-language-${screen.id}`}>{t('admin.esp.settings.language')}</label>
        <ScreenLanguage id={`esp-language-${screen.id}`} value={locale} house={house} onChange={setLocale} />
        <span className="hda-field__hint">{t('admin.esp.settings.languageHint')}</span>
      </div>
      <div className="hda-field">
        <label className="hda-field__label" htmlFor={`esp-mounted-${screen.id}`}>{t('admin.esp.settings.mounted')}</label>
        <Select id={`esp-mounted-${screen.id}`} value={String(rotation)} onChange={(event) => setRotation(Number(event.target.value))}>
          <option value="0">{t('admin.esp.settings.mountedUp')}</option>
          <option value="180">{t('admin.esp.settings.mountedDown')}</option>
        </Select>
        <span className="hda-field__hint">{t('admin.esp.settings.mountedHint')}</span>
      </div>
      <Note>{t('admin.esp.settings.reflash')}</Note>
      <div className="hda-row">
        <Button variant="primary" size="sm" onClick={save}>{t('admin.esp.settings.save')}</Button>
        <Status status={status} />
      </div>
    </div>
  );
}

function Row({ screen, rooms, onChanged, onKeyed }: {
  screen: EspScreen; rooms: RoomInfo[]; onChanged: () => void; onKeyed: (keyed: EspKeyed, server: string) => void;
}) {
  const origin = useServerOrigin();
  const [config, setConfig] = useState<string | null>(null);
  const [settings, setSettings] = useState(false);
  const [status, setStatus] = useState<Feedback>(null);
  const name = isolate(screen.name);
  const room = rooms.find((entry) => entry.id === screen.room_id)?.name;
  const guarded = async (work: () => Promise<void>) => {
    try {
      await work();
      setStatus(null);
    } catch (cause) {
      setStatus({ tone: 'error', message: said(cause) });
    }
  };
  const remove = async () => {
    if (!(await confirmDialog({ title: t('admin.esp.remove.title', { name }), body: t('admin.esp.remove.body'), action: t('admin.esp.remove.action') }))) return;
    await guarded(async () => {
      await api.deleteEspScreen(screen.id);
      onChanged();
    });
  };
  const rotate = async () => {
    if (!(await confirmDialog({ title: t('admin.esp.key.title', { name }), body: t('admin.esp.key.body'), action: t('admin.esp.key.action'), tone: 'default' }))) return;
    await guarded(async () => onKeyed(await api.newEspKey(screen.id, origin), origin));
  };
  const showConfig = () => guarded(async () => setConfig(config === null ? await api.espConfig(screen.id, origin) : null));
  return (
    <li className="hda-row flex-wrap" aria-label={screen.name} data-esp={screen.id}>
      <div className="hda-grow">
        <strong dir="auto">{screen.name}</strong>
        <div>
          {screen.model_name} · {room ?? t('admin.esp.row.noRoom')}
          {screen.rssi !== null ? ` · ${t('admin.esp.row.wifi', { rssi: screen.rssi })}` : ''}
          {screen.firmware ? ` · ${screen.firmware}` : ''}
        </div>
        {/* Its health: the house status's own word and sentence. */}
        <div className="flex flex-wrap items-baseline gap-sm" data-esp-health>
          <ScreenStatusCell source="esp" id={screen.id} sentenceClassName="text-ink-2" />
        </div>
        <Status status={status} />
      </div>
      <div className="flex flex-wrap gap-sm">
        <Button size="sm" aria-expanded={settings} onClick={() => setSettings(!settings)}>{t(settings ? 'admin.esp.row.hideSettings' : 'admin.esp.row.settings')}</Button>
        <Button size="sm" onClick={showConfig}>{t(config === null ? 'admin.esp.row.config' : 'admin.esp.row.hideConfig')}</Button>
        <a className="hda-btn hda-btn--sm" href={espConfigUrl(screen.id, origin)} download>{t('admin.esp.row.download')}</a>
        <Button size="sm" onClick={rotate}>{t('admin.esp.row.newKey')}</Button>
        <Button size="sm" variant="danger" onClick={remove}>{t('admin.esp.row.remove')}</Button>
      </div>
      {settings ? <ScreenSettings screen={screen} rooms={rooms} onSaved={() => { setConfig(null); onChanged(); }} /> : null}
      {config !== null ? (
        <div className="basis-full">
          <Copyable label={t('admin.esp.row.configLabel', { name })} text={config} rows={18} hint={t('admin.esp.row.configHint')} />
        </div>
      ) : null}
    </li>
  );
}

/** `focus`: a screen's id from its link (`#/screens/esp/<id>`, as the Screens
 *  list and the status endpoint write it): that row is brought into view. */
export function Esp({ focus }: { focus?: string }) {
  const [listing, setListing] = useState<EspListing | null>(null);
  const [rooms, setRooms] = useState<RoomInfo[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [keyed, setKeyed] = useState<{ keyed: EspKeyed; server: string } | null>(null);
  const refreshHouse = useRefreshHouseStatus();
  const load = useCallback(() => {
    api.espScreens().then((body) => { setListing(body); setError(null); }, (cause) => setError(said(cause)));
    api.listRooms().then((body) => setRooms(body.rooms), () => undefined);
    refreshHouse();
  }, [refreshHouse]);
  useEffect(load, [load]);
  const loaded = listing !== null;
  useEffect(() => {
    if (!focus || !loaded) return;
    const row = [...document.querySelectorAll<HTMLElement>('li[data-esp]')].find((li) => li.dataset.esp === focus);
    row?.scrollIntoView?.({ block: 'center' });
    row?.querySelector<HTMLElement>('button')?.focus();
  }, [focus, loaded]);

  if (keyed) return <Reveal keyed={keyed.keyed} server={keyed.server} onDone={() => { setKeyed(null); load(); }} />;
  if (!listing) {
    return (
      <Section id="esp" title={t('admin.esp.title')}>
        {error ? (
          <div className="hda-row">
            <Status status={{ tone: 'error', message: t('admin.esp.loadError', { error }) }} className="hda-grow" />
            <Button onClick={load}>{t('admin.esp.tryAgain')}</Button>
          </div>
        ) : <Empty nothingToDo>{t('admin.esp.loading')}</Empty>}
      </Section>
    );
  }
  const onKeyed = (next: EspKeyed, server: string) => setKeyed({ keyed: next, server });
  return (
    <>
      <Section id="esp" title={t('admin.esp.title')} hint={t('admin.esp.hint')}>
        <Note>{t('admin.esp.untested', { version: listing.esphome_version })}</Note>
        {listing.home_assistant ? <p className="hda-field__hint">{t('admin.esp.fixed')}</p> : null}
        {listing.screens.length === 0 ? (
          <EmptyState
            title={t('admin.esp.empty.title')}
            action={<Button variant="primary" onClick={() => goTo('esp-add-name')}>{t('admin.esp.empty.action')}</Button>}
          >
            {t('admin.esp.empty.body')}
          </EmptyState>
        ) : (
          <ul className="m-0 list-none p-0" aria-label={t('admin.esp.list.label')}>
            {listing.screens.map((screen) => (
              <Row key={screen.id} screen={screen} rooms={rooms} onChanged={load} onKeyed={onKeyed} />
            ))}
          </ul>
        )}
      </Section>
      <Add listing={listing} rooms={rooms} onKeyed={onKeyed} />
    </>
  );
}
