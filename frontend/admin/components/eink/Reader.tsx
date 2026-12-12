/**
 * Screens → E-ink: a Kindle or a Kobo as a display (#148, docs/E-INK.md).
 *
 * An e-reader runs a TRMNL-compatible client (TRMNL's own for Kindle, Kobo and
 * KOReader). The client never registers itself: it is given this server's
 * address and a key in its own config files. So the reader is added here
 * first, and the answer is those files' contents, the key shown once. Nothing
 * is sent to the reader from this page.
 *
 * No reader has run this yet: the form says so before anything is made, and
 * asks for a device report.
 */

import { useEffect, useState } from 'react';

import { api, type DashboardSummary, type RoomInfo } from '../../api';
import type { EinkDisplay, EinkListing, EinkReaderClient, EinkReaderKeyed } from '../../api/eink';
import { isolate } from '../../../src/core/format.js';
import { t } from '../../../src/core/i18n.js';
import { useServerOrigin } from '../../lib/serverOrigin';
import { useAction } from '../action';
import { Section } from '../Shell';
import { Button, Field, Input, Note, Select, Status } from '../ui/ad';
import { Copyable } from '../ui/Copyable';

const CLIENTS: EinkReaderClient[] = ['kindle', 'kobo', 'koreader'];

/** The files for the reader, the one time its key is shown. */
export function ReaderReveal({ keyed, onDone }: { keyed: EinkReaderKeyed; onDone: () => void }) {
  return (
    <Section
      id="eink-key"
      title={t('admin.eink.reader.reveal.title', { name: isolate(keyed.display.name) })}
      hint={t('admin.eink.reader.reveal.hint', { client: keyed.client.name })}
    >
      <p className="m-0 max-w-(--measure)">
        <a href={keyed.client.url} target="_blank" rel="noreferrer">{keyed.client.name}</a>
        {'. '}{keyed.client.needs}
      </p>
      {keyed.setup.map((part) => (
        <Copyable key={part.file} label={part.file} text={part.text} rows={Math.min(8, part.text.split('\n').length + 1)} />
      ))}
      <p className="hda-dim m-0 max-w-(--measure)">{t('admin.eink.reader.reveal.after')}</p>
      <Button variant="primary" onClick={onDone}>{t('admin.eink.reader.reveal.done')}</Button>
    </Section>
  );
}

export function AddReader({ listing, rooms, boards, onKeyed }: {
  listing: EinkListing;
  rooms: RoomInfo[];
  boards: DashboardSummary[];
  onKeyed: (keyed: EinkReaderKeyed) => void;
}) {
  const models = listing.models.filter((model) => model.reader);
  const [name, setName] = useState('');
  const [model, setModel] = useState(models[0]?.id ?? '');
  const [room, setRoom] = useState('');
  const [board, setBoard] = useState('');
  const origin = useServerOrigin();
  const [server, setServer] = useState(window.location.origin);
  useEffect(() => setServer((current) => (current === window.location.origin ? origin : current)), [origin]);
  const { status, run, busy } = useAction();
  // An old server knows no readers: nothing to offer.
  const chosen = models.find((one) => one.id === model) ?? models[0];
  if (!chosen) return null;
  const client = chosen.reader ? listing.reader_clients?.[chosen.reader] : undefined;

  const add = () => run(t('admin.eink.reader.adding'), async () => {
    const keyed = await api.addEinkReader({
      name: name.trim(), model: chosen.id, server: server.trim(),
      room_id: room || undefined, board_id: board || undefined,
    });
    setName('');
    onKeyed(keyed);
    return t('admin.eink.reader.added', { name: isolate(keyed.display.name) });
  });

  return (
    <Section id="eink-add-reader" title={t('admin.eink.reader.title')} hint={t('admin.eink.reader.hint')}>
      <Note tone="accent">{t('admin.eink.reader.untested')}</Note>
      <Field label={t('admin.eink.reader.name')}>
        <Input value={name} maxLength={128} onChange={(event) => setName(event.target.value)} />
      </Field>
      <Field label={t('admin.eink.reader.model')} hint={chosen.note}>
        <Select value={chosen.id} onChange={(event) => setModel(event.target.value)}>
          {CLIENTS.map((kind) => (
            <optgroup key={kind} label={listing.reader_clients?.[kind]?.name ?? kind}>
              {models.filter((one) => one.reader === kind).map((one) => (
                <option key={one.id} value={one.id}>{one.name}</option>
              ))}
            </optgroup>
          ))}
        </Select>
      </Field>
      {client ? (
        <p className="hda-dim m-0 max-w-(--measure)" data-reader-needs={chosen.reader}>
          {t('admin.eink.reader.needs', { client: client.name })}{' '}{client.needs}{' '}
          <a href={client.url} target="_blank" rel="noreferrer">{client.url.replace('https://', '')}</a>
        </p>
      ) : null}
      <Field label={t('admin.eink.reader.room')}>
        <Select value={room} onChange={(event) => setRoom(event.target.value)}>
          <option value="">{t('admin.eink.reader.room.none')}</option>
          {rooms.map((one) => <option key={one.id} value={one.id}>{one.name}</option>)}
        </Select>
      </Field>
      <Field label={t('admin.eink.reader.board')}>
        <Select value={board} onChange={(event) => setBoard(event.target.value)}>
          <option value="">{t('admin.eink.reader.board.rooms')}</option>
          {boards.filter((one) => one.published).map((one) => <option key={one.id} value={one.id}>{one.name}</option>)}
        </Select>
      </Field>
      <Field label={t('admin.eink.reader.server')} hint={t('admin.eink.reader.server.hint')}>
        <Input mono value={server} onChange={(event) => setServer(event.target.value)} />
      </Field>
      <Button variant="primary" disabled={!name.trim() || busy} state={busy ? 'loading' : 'idle'} onClick={add}>
        {t('admin.eink.reader.add')}
      </Button>
      <Status status={status} />
    </Section>
  );
}

/** Which way up a reader's picture is sent: its own row in the display's settings. */
export function ReaderTurn({ display, onSaved }: { display: EinkDisplay; onSaved: () => void }) {
  const { status, run, busy } = useAction();
  if (!display.reader) return null;
  const turn = display.rotation ?? 0;
  const choose = (next: 0 | 90 | 180 | 270) => run(t('admin.eink.reader.turn.saving'), async () => {
    await api.patchEink(display.id, { rotation: next });
    onSaved();
    return t('admin.eink.reader.turn.saved');
  });
  return (
    <Field label={t('admin.eink.reader.turn.label')} hint={t('admin.eink.reader.turn.hint')}>
      <Select value={String(turn)} disabled={busy}
        onChange={(event) => { void choose(Number(event.target.value) as 0 | 90 | 180 | 270); }}>
        <option value="0">{t('admin.eink.reader.turn.0')}</option>
        <option value="90">{t('admin.eink.reader.turn.90')}</option>
        <option value="270">{t('admin.eink.reader.turn.270')}</option>
        <option value="180">{t('admin.eink.reader.turn.180')}</option>
      </Select>
      <Status status={status} />
    </Field>
  );
}
