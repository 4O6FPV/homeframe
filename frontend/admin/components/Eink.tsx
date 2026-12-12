/**
 * Screens → E-ink: the e-paper displays, adding one, and what each would show.
 *
 * Two ways a display joins (docs/E-INK.md):
 *
 * - A TRMNL-firmware display is pointed at this server in its own Wi-Fi setup,
 *   registers itself and shows a six-letter code; typing the code here adds it.
 *   Nothing on the network can add itself.
 * - An ESPHome board is added here: the server makes its key (shown once) and
 *   its config, which is copied into Home Assistant's ESPHome add-on. Nothing
 *   is pushed to a device from this page.
 *
 * - A Kindle or a Kobo running a TRMNL client is added here too (eink/Reader.tsx):
 *   its key and this server's address go into the client's own config files.
 *
 * Each display draws the same house its room's wall shows (the room's board),
 * at its own size and grays; the preview is that picture, drawn now.
 */

import { goTo } from '../lib/utils';
import { useCallback, useEffect, useState } from 'react';

import { api, ApiError, type DashboardSummary, type RoomInfo } from '../api';
import {
  displayPreviewUrl,
  previewUrl,
  type EinkDisplay,
  type EinkKeyed,
  type EinkListing,
  type EinkModelId,
  type EinkReaderKeyed,
  type EinkRefresh,
} from '../api/eink';
import { AddReader, ReaderReveal, ReaderTurn } from './eink/Reader';
import { Section } from './Shell';
import { Button, Check, Chip, Empty, EmptyState, Field, Input, Note, Select, Status, Textarea } from './ui/ad';
import { confirmDialog } from './ui/confirm';
import { Copyable } from './ui/Copyable';
import { isolate } from '../../src/core/format.js';
import { withBase } from '../lib/base';
import { useServerOrigin } from '../lib/serverOrigin';
import { ScreenLanguage, useHouseLanguage } from './ScreenLanguage';
import { t } from '../../src/core/i18n.js';

type Feedback = { tone: 'ok' | 'error' | 'busy'; message: string } | null;

const said = (cause: unknown) =>
  cause instanceof ApiError ? cause.message : String(cause instanceof Error ? cause.message : cause);

/** "15 min", "1 h 30 min", "45 s": how long a display sleeps. */
export function interval(seconds: number | null): string {
  if (seconds === null) return '—';
  if (seconds < 60) return `${seconds} s`;
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes} min`;
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  return rest ? `${hours} h ${rest} min` : `${hours} h`;
}

/** "just now", "12 min ago", "3 h ago", "2 days ago". */
export function ago(iso: string | null, now = Date.now()): string {
  if (!iso) return 'never';
  const minutes = Math.round((now - Date.parse(iso)) / 60_000);
  if (Number.isNaN(minutes)) return 'never';
  if (minutes < 1) return 'just now';
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 48) return `${hours} h ago`;
  return `${Math.round(hours / 24)} days ago`;
}

function RoomBoard({ rooms, boards, room, board, onRoom, onBoard }: {
  rooms: RoomInfo[];
  boards: DashboardSummary[];
  room: string;
  board: string;
  onRoom: (value: string) => void;
  onBoard: (value: string) => void;
}) {
  return (
    <>
      <Field label="Room" hint="Its alerts, notes and occupancy (faster refresh when someone is there).">
        <Select value={room} onChange={(event) => onRoom(event.target.value)}>
          <option value="">No room (the whole house)</option>
          {rooms.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}
        </Select>
      </Field>
      <Field label="Board" hint="The board whose weather, calendars and tiles it shows. Unset: the room's.">
        <Select value={board} onChange={(event) => onBoard(event.target.value)}>
          <option value="">The room's board</option>
          {boards.filter((b) => b.published).map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
        </Select>
      </Field>
    </>
  );
}


/** The key and config of an ESPHome display, the one time the key is shown. */
function KeyReveal({ keyed, onDone }: { keyed: EinkKeyed; onDone: () => void }) {
  return (
    <Section id="eink-key" title={`${isolate(keyed.display.name)}: its config`}
      hint="The key is shown this once. Put the line below in the ESPHome add-on's Secrets, then paste the config as a new device and install it over USB the first time.">
      <Copyable label="For ESPHome's secrets.yaml" text={keyed.secrets} rows={2} />
      <Copyable label="The device's config" text={keyed.yaml} rows={18} />
      <Button variant="primary" onClick={onDone}>Done</Button>
    </Section>
  );
}

function AddTrmnl({ rooms, boards, onAdded }: {
  rooms: RoomInfo[]; boards: DashboardSummary[]; onAdded: () => void;
}) {
  const origin = useServerOrigin();
  const [code, setCode] = useState('');
  const [name, setName] = useState('');
  const [room, setRoom] = useState('');
  const [board, setBoard] = useState('');
  const [status, setStatus] = useState<Feedback>(null);
  const add = async () => {
    setStatus({ tone: 'busy', message: 'Adding…' });
    try {
      const { display } = await api.claimEink({
        code: code.trim(), name: name.trim() || undefined, room_id: room || undefined, board_id: board || undefined,
      });
      setStatus({ tone: 'ok', message: `${isolate(display.name)} is added. It shows its picture at its next wake.` });
      setCode('');
      setName('');
      onAdded();
    } catch (cause) {
      setStatus({ tone: 'error', message: said(cause) });
    }
  };
  return (
    <Section id="eink-add-trmnl" title="Add a TRMNL display"
      hint={`In the display's Wi-Fi setup, choose a custom server and type ${origin}. It then shows a six-letter code: type it here.`}>
      <Field label="The code it shows">
        <Input id="eink-trmnl-code" mono value={code} maxLength={12} onChange={(event) => setCode(event.target.value.toUpperCase())} />
      </Field>
      <Field label="Name"><Input value={name} maxLength={128} onChange={(event) => setName(event.target.value)} /></Field>
      <RoomBoard rooms={rooms} boards={boards} room={room} board={board} onRoom={setRoom} onBoard={setBoard} />
      <Button variant="primary" disabled={code.trim().length < 4} onClick={add}>Add display</Button>
      <Status status={status} />
    </Section>
  );
}

function AddEsphome({ listing, rooms, boards, onKeyed }: {
  listing: EinkListing; rooms: RoomInfo[]; boards: DashboardSummary[]; onKeyed: (keyed: EinkKeyed) => void;
}) {
  const [name, setName] = useState('');
  const [model, setModel] = useState<EinkModelId>(listing.esphome_models[0] ?? 'reterminal_e1001');
  const [room, setRoom] = useState('');
  const [board, setBoard] = useState('');
  const origin = useServerOrigin();
  const [server, setServer] = useState(window.location.origin);
  // Inside Home Assistant, the server's own address arrives a moment later.
  useEffect(() => setServer((current) => (current === window.location.origin ? origin : current)), [origin]);
  const [status, setStatus] = useState<Feedback>(null);
  const models = listing.models.filter((m) => m.protocol === 'esphome');
  const add = async () => {
    setStatus({ tone: 'busy', message: 'Adding…' });
    try {
      const keyed = await api.addEsphomeEink({
        name: name.trim(), model, server: server.trim(), room_id: room || undefined, board_id: board || undefined,
      });
      setStatus(null);
      setName('');
      onKeyed(keyed);
    } catch (cause) {
      setStatus({ tone: 'error', message: said(cause) });
    }
  };
  return (
    <Section id="eink-add-esphome" title="Add an ESPHome display"
      hint="An ESP32 e-paper board you flash from Home Assistant's ESPHome add-on. Homeframe writes its config; nothing is sent to the device from here.">
      <Field label="Name"><Input value={name} maxLength={128} onChange={(event) => setName(event.target.value)} /></Field>
      <Field label="Board model">
        <Select value={model} onChange={(event) => setModel(event.target.value as EinkModelId)}>
          {models.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
        </Select>
      </Field>
      <RoomBoard rooms={rooms} boards={boards} room={room} board={board} onRoom={setRoom} onBoard={setBoard} />
      <Field label="Server address the display uses" hint="As the display reaches it on your network: http://address:port.">
        <Input mono value={server} onChange={(event) => setServer(event.target.value)} />
      </Field>
      <Button variant="primary" disabled={!name.trim()} onClick={add}>Add and make its config</Button>
      <Status status={status} />
    </Section>
  );
}

function Preview({ listing, rooms, boards }: { listing: EinkListing; rooms: RoomInfo[]; boards: DashboardSummary[] }) {
  const [size, setSize] = useState('800x480');
  const [levels, setLevels] = useState(2);
  const [room, setRoom] = useState('');
  const [board, setBoard] = useState('');
  const [sample, setSample] = useState(false);
  const [locale, setLocale] = useState<string | null>(null);
  const house = useHouseLanguage();
  const [nonce, setNonce] = useState(0);
  const [width, height] = size.split('x').map(Number) as [number, number];
  return (
    <Section id="eink-preview" title="Preview" hint="What a display of this size would show now, drawn by the server.">
      <Field label="Size">
        <Select value={size} onChange={(event) => setSize(event.target.value)}>
          {listing.sizes.map((s) => (
            <option key={`${s.width}x${s.height}`} value={`${s.width}x${s.height}`}>{s.width} × {s.height}</option>
          ))}
        </Select>
      </Field>
      <Field label="Grays">
        <Select value={String(levels)} onChange={(event) => setLevels(Number(event.target.value))}>
          <option value="2">Black and white</option>
          <option value="4">4 grays</option>
          <option value="16">16 grays</option>
        </Select>
      </Field>
      <RoomBoard rooms={rooms} boards={boards} room={room} board={board} onRoom={setRoom} onBoard={setBoard} />
      <div className="hda-field">
        <label className="hda-field__label" htmlFor="eink-preview-language">{t('admin.eink.preview.language.label')}</label>
        <ScreenLanguage id="eink-preview-language" value={locale} house={house} onChange={setLocale} />
        <span className="hda-field__hint" id="eink-preview-language-hint">{t('admin.eink.preview.language.hint')}</span>
      </div>
      <Check label="A made-up household (before Home Assistant is connected)" checked={sample}
        onChange={(event) => setSample(event.target.checked)} />
      <Button size="sm" onClick={() => setNonce(nonce + 1)}>Draw again</Button>
      <img
        className="max-w-full border"
        alt={`E-ink preview, ${width} by ${height}`}
        src={withBase(previewUrl({ width, height, levels, room_id: room || undefined, board_id: board || undefined, sample, locale: locale || undefined }, nonce))}
      />
    </Section>
  );
}

/** The most a display keeps (backend: eink/models.py MAX_NOTES, MAX_NOTE_LENGTH). */
export const MAX_NOTES = 100;
export const MAX_NOTE_LENGTH = 120;

/** The textarea's lines as the notes: trimmed, blanks dropped. */
export function notesFrom(text: string): string[] {
  return text.split('\n').map((line) => line.trim()).filter(Boolean);
}

/** `value` within [low, high], whole; `fallback` when it is not a number. */
export function clamp(value: number, low: number, high: number, fallback: number): number {
  return Number.isFinite(value) ? Math.min(high, Math.max(low, Math.round(value))) : fallback;
}

type Urgent = Pick<EinkRefresh, 'urgent_severity' | 'urgent_seconds' | 'urgent_per_alert' | 'urgent_per_day'>;

/** A display's own settings: the notes along the bottom, and waking early for alerts. */
function DisplaySettings({ display, onSaved }: { display: EinkDisplay; onSaved: () => void }) {
  const [notes, setNotes] = useState(display.notes.join('\n'));
  const [override, setOverride] = useState(display.note_override ?? '');
  const [largeText, setLargeText] = useState(Boolean(display.large_text));
  const [locale, setLocale] = useState<string | null>(display.locale ?? null);
  const house = useHouseLanguage();
  const [urgent, setUrgent] = useState<Urgent>({
    urgent_severity: display.refresh.urgent_severity,
    urgent_seconds: display.refresh.urgent_seconds,
    urgent_per_alert: display.refresh.urgent_per_alert,
    urgent_per_day: display.refresh.urgent_per_day,
  });
  const [status, setStatus] = useState<Feedback>(null);
  const lines = notesFrom(notes);
  const tooLong = lines.filter((line) => line.length > MAX_NOTE_LENGTH).length;
  const problem = lines.length > MAX_NOTES
    ? `At most ${MAX_NOTES} notes (${lines.length} now).`
    : tooLong
      ? `${tooLong === 1 ? 'A note is' : `${tooLong} notes are`} over ${MAX_NOTE_LENGTH} characters.`
      : null;
  const minutes = Math.round(urgent.urgent_seconds / 60);
  const save = async () => {
    setStatus({ tone: 'busy', message: 'Saving…' });
    try {
      await api.patchEink(display.id, {
        notes: lines,
        note_override: override.trim(),
        locale: locale ?? '',
        large_text: largeText,
        refresh: {
          ...display.refresh,
          urgent_severity: urgent.urgent_severity,
          urgent_seconds: clamp(urgent.urgent_seconds, 120, 900, 300),
          urgent_per_alert: clamp(urgent.urgent_per_alert, 1, 10, 3),
          urgent_per_day: clamp(urgent.urgent_per_day, 0, 48, 12),
        },
      });
      setStatus({ tone: 'ok', message: 'Saved. It shows at the display’s next wake.' });
      onSaved();
    } catch (cause) {
      setStatus({ tone: 'error', message: said(cause) });
    }
  };
  return (
    <div className="basis-full" role="group" aria-label={`${isolate(display.name)} settings`}>
      <Field label="Notes along the bottom (one per line; one is shown each day)"
        hint={`${lines.length} of ${MAX_NOTES}, up to ${MAX_NOTE_LENGTH} characters each. None: no band.`}
        error={problem ?? undefined}>
        <Textarea rows={5} value={notes} onChange={(event) => setNotes(event.target.value)} />
      </Field>
      <Field label="Show this note instead (optional)" hint="Shown every day while it is set; clear it to go back to the list.">
        <Input value={override} maxLength={MAX_NOTE_LENGTH} onChange={(event) => setOverride(event.target.value)} />
      </Field>
      <div className="hda-field">
        <label className="hda-field__label" htmlFor={`eink-language-${display.id}`}>{t('admin.eink.language.label')}</label>
        <ScreenLanguage id={`eink-language-${display.id}`} value={locale} house={house} onChange={setLocale} />
        <span className="hda-field__hint" id={`eink-language-${display.id}-hint`}>{t('admin.eink.language.hint')}</span>
      </div>
      <div className="hda-field">
        <Check label={t('admin.eink.largeText.label')} checked={largeText}
          onChange={(event) => setLargeText(event.target.checked)} />
        <span className="hda-field__hint">{t('admin.eink.largeText.hint')}</span>
      </div>
      <Field label="Wake early for alerts"
        hint="The display cannot be woken, so an alert shows at its next wake. While one at this level is up it wakes sooner, within a budget, so it never costs much battery. At night only critical alerts do; on a low battery nothing does.">
        <Select value={urgent.urgent_severity}
          onChange={(event) => setUrgent({ ...urgent, urgent_severity: event.target.value as Urgent['urgent_severity'] })}>
          <option value="critical">Critical alerts only</option>
          <option value="warning">Warnings and critical alerts</option>
          <option value="info">Every alert</option>
          <option value="off">Never</option>
        </Select>
      </Field>
      {urgent.urgent_severity !== 'off' ? (
        <div className="hda-fields hda-fields--pair">
          <Field label="Early wake every (minutes)">
            <Input type="number" min={2} max={15} value={minutes}
              onChange={(event) => setUrgent({ ...urgent, urgent_seconds: Number(event.target.value) * 60 })} />
          </Field>
          <Field label="Early wakes per alert">
            <Input type="number" min={1} max={10} value={urgent.urgent_per_alert}
              onChange={(event) => setUrgent({ ...urgent, urgent_per_alert: Number(event.target.value) })} />
          </Field>
          <Field label="Early wakes per day">
            <Input type="number" min={0} max={48} value={urgent.urgent_per_day}
              onChange={(event) => setUrgent({ ...urgent, urgent_per_day: Number(event.target.value) })} />
          </Field>
        </div>
      ) : null}
      <Button variant="primary" size="sm" disabled={Boolean(problem)} onClick={save}>Save settings</Button>
      <Status status={status} />
    </div>
  );
}

function DisplayRow({ display, rooms, onChanged, onKeyed }: {
  display: EinkDisplay; rooms: RoomInfo[]; onChanged: () => void; onKeyed: (keyed: EinkKeyed | EinkReaderKeyed) => void;
}) {
  const origin = useServerOrigin();
  const [preview, setPreview] = useState<number | null>(null);
  const [config, setConfig] = useState<string | null>(null);
  const [settings, setSettings] = useState(false);
  const [status, setStatus] = useState<Feedback>(null);
  const room = rooms.find((r) => r.id === display.room_id)?.name;
  const remove = async () => {
    if (!(await confirmDialog({ title: `Remove ${isolate(display.name)}?`, body: 'It stops getting pictures. A TRMNL can be added again after a reset; an ESPHome board needs a new config.', action: 'Remove' }))) return;
    try {
      await api.deleteEink(display.id);
      onChanged();
    } catch (cause) {
      setStatus({ tone: 'error', message: said(cause) });
    }
  };
  const showConfig = async () => {
    try {
      setConfig(config === null ? await api.einkConfig(display.id, origin) : null);
    } catch (cause) {
      setStatus({ tone: 'error', message: said(cause) });
    }
  };
  const rotate = async () => {
    if (!(await confirmDialog({ title: `A new key for ${isolate(display.name)}?`, body: 'The old key stops working: the board needs the new one in its secrets before its next wake.', action: 'Make a new key', tone: 'default' }))) return;
    try {
      onKeyed(await api.newEinkKey(display.id, origin));
    } catch (cause) {
      setStatus({ tone: 'error', message: said(cause) });
    }
  };
  return (
    <li className="hda-row flex-wrap" aria-label={display.name} data-eink={display.id}>
      <div className="hda-grow">
        <strong dir="auto">{display.name}</strong>{' '}
        {display.status === 'pending'
          ? <Chip tone="alert">{t('admin.eink.waitingCode', { code: display.code })}</Chip>
          : <Chip tone="ok">{display.reader ? t(`admin.eink.reader.chip.${display.reader}`) : display.protocol === 'trmnl' ? 'TRMNL' : 'ESPHome'}</Chip>}
        {display.overdue ? <>{' '}<Chip tone="alert">{t('admin.eink.overdue.chip')}</Chip></> : null}
        <div>
          {display.model_name} · {display.width} × {display.height} · {display.levels === 2 ? 'black and white' : `${display.levels} grays`}
          {room ? ` · ${room}` : ''}
        </div>
        <div>
          {t('admin.eink.lastSeen', { time: ago(display.last_seen) })}
          {display.battery_percent !== null ? ` · battery ${display.battery_percent}%` : ''}
          {display.last_refresh_seconds !== null ? ` · next in ${interval(display.last_refresh_seconds)} (${display.last_refresh_reason})` : ''}
        </div>
        {display.overdue ? <div role="alert">{t('admin.eink.overdue.hint')}</div> : null}
        <Status status={status} />
      </div>
      <Button size="sm" onClick={() => setPreview(preview === null ? Date.now() : null)}>
        {preview === null ? 'Preview' : 'Hide preview'}
      </Button>
      {display.status === 'active' ? (
        <Button size="sm" onClick={() => setSettings(!settings)}>{settings ? 'Hide settings' : 'Settings'}</Button>
      ) : null}
      {display.protocol === 'esphome' ? (
        <>
          <Button size="sm" onClick={showConfig}>{config === null ? 'Config' : 'Hide config'}</Button>
          <Button size="sm" onClick={rotate}>New key</Button>
        </>
      ) : null}
      {display.reader ? <Button size="sm" onClick={rotate}>{t('admin.eink.reader.newKey')}</Button> : null}
      <Button size="sm" variant="danger" onClick={remove}>Remove</Button>
      {preview !== null ? (
        <img className="max-w-full border basis-full" alt={`What ${display.name} shows`} src={withBase(displayPreviewUrl(display.id, preview))} />
      ) : null}
      {settings && display.reader ? <div className="basis-full"><ReaderTurn display={display} onSaved={onChanged} /></div> : null}
      {settings ? <DisplaySettings display={display} onSaved={onChanged} /> : null}
      {config !== null ? <div className="basis-full"><Copyable label={`${display.name}'s config`} text={config} rows={18} /></div> : null}
    </li>
  );
}

/** `focus`: a display's id from its link (`#/screens/eink/<id>`, as Home and
 *  the status endpoint write it): that row is brought into view and focused. */
export function Eink({ dashboards, focus }: { dashboards: DashboardSummary[]; focus?: string }) {
  const [listing, setListing] = useState<EinkListing | null>(null);
  const [rooms, setRooms] = useState<RoomInfo[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [keyed, setKeyed] = useState<EinkKeyed | EinkReaderKeyed | null>(null);
  const load = useCallback(() => {
    api.einkDisplays().then((body) => { setListing(body); setError(null); }, (cause) => setError(said(cause)));
    api.listRooms().then((body) => setRooms(body.rooms), () => undefined);
  }, []);
  useEffect(load, [load]);
  const loaded = listing !== null;
  useEffect(() => {
    if (!focus || !loaded) return;
    const row = [...document.querySelectorAll<HTMLElement>('li[data-eink]')].find((li) => li.dataset.eink === focus);
    row?.scrollIntoView?.({ block: 'center' });
    row?.querySelector<HTMLElement>('button')?.focus();
  }, [focus, loaded]);

  if (keyed && 'setup' in keyed) return <ReaderReveal keyed={keyed} onDone={() => { setKeyed(null); load(); }} />;
  if (keyed) return <KeyReveal keyed={keyed} onDone={() => { setKeyed(null); load(); }} />;
  if (!listing) {
    return (
      <Section id="eink" title="E-ink displays">
        {error ? (
          <div className="hda-row">
            <Status status={{ tone: 'error', message: `Could not read the displays: ${error}` }} className="hda-grow" />
            <Button onClick={load}>Try again</Button>
          </div>
        ) : <Empty nothingToDo>Loading…</Empty>}
      </Section>
    );
  }
  const waiting = listing.displays.filter((d) => d.status === 'pending');
  return (
    <>
      <Section id="eink" title="E-ink displays"
        hint="Battery e-paper screens: they wake, show the house as their room's board has it, and sleep — longer at night, shorter when someone is in the room.">
        {waiting.length > 0 ? (
          <Note tone="accent">
            {waiting.length === 1 ? 'A display is' : `${waiting.length} displays are`} waiting to be added: type the code it shows under “Add a TRMNL display”.
          </Note>
        ) : null}
        {listing.displays.length === 0 ? (
          <EmptyState
            title="No e-ink displays yet"
            action={<Button variant="primary" onClick={() => goTo('eink-trmnl-code')}>Add a TRMNL display</Button>}
          >
            A display wakes, shows its room's board and sleeps again. Add the first one with the code it shows.
          </EmptyState>
        ) : (
          <ul className="m-0 list-none p-0" aria-label="E-ink displays">
            {listing.displays.map((display) => (
              <DisplayRow key={display.id} display={display} rooms={rooms} onChanged={load} onKeyed={setKeyed} />
            ))}
          </ul>
        )}
      </Section>
      <AddTrmnl rooms={rooms} boards={dashboards} onAdded={load} />
      <AddEsphome listing={listing} rooms={rooms} boards={dashboards} onKeyed={setKeyed} />
      <AddReader listing={listing} rooms={rooms} boards={dashboards} onKeyed={setKeyed} />
      <Preview listing={listing} rooms={rooms} boards={dashboards} />
    </>
  );
}
