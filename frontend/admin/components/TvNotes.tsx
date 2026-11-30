/**
 * Family notes on the TVs — a line on the home screen ("Dog sitter arrives
 * Friday at 3") for every TV or one room's, for a while or until removed.
 * Voice can leave one too ("leave a note on the TVs: dinner's at 7").
 */

import { goTo } from '../lib/utils';
import { useCallback, useEffect, useState } from 'react';

import { ApiError } from '../api';
import { ago, tvHub, type TvInfo, type TvNote } from '../tvhub';
import { confirmDialog } from './ui/confirm';
import { Button, Empty, EmptyState, Field, Input, Select, Status, Textarea } from './ui/ad';
import { Section } from './Shell';
import { useAction } from './action';

/** The stored rooms are a JSON list, named by the TV in each; an unreadable one is shown as it is. */
function rooms(note: TvNote, tvs: TvInfo[]): string {
  const name = (room: unknown) => (room === 'all' ? 'All TVs' : tvs.find((tv) => tv.room === room)?.name ?? String(room));
  try {
    const list = JSON.parse(note.rooms) as unknown;
    return Array.isArray(list) ? list.map(name).join(', ') : String(note.rooms);
  } catch {
    return String(note.rooms);
  }
}

/** A note is shown by the TVs in the rooms it names, so the choices are the TVs there are. */
export function TvNotes({ tvs }: { tvs: TvInfo[] }) {
  const [notes, setNotes] = useState<TvNote[] | null>(null);
  const [text, setText] = useState('');
  const [room, setRoom] = useState('all');
  const [hours, setHours] = useState('24');
  const { status, run, setStatus, busy } = useAction();

  const load = useCallback(() => {
    tvHub.listNotes()
      .then(setNotes)
      .catch((cause) => {
        setNotes([]);
        setStatus({ tone: 'error', message: cause instanceof ApiError ? cause.message : String(cause) });
      });
  }, [setStatus]);
  useEffect(load, [load]);

  const post = () =>
    run('Posting…', async () => {
      await tvHub.addNote({ text, rooms: [room], hours: Number(hours) || 0 });
      setText('');
      load();
      return 'Posted.';
    });
  const remove = async (note: TvNote) => {
    if (!(await confirmDialog({ title: 'Take this note off the TVs?', body: `“${note.text}”`, action: 'Remove note' }))) return;
    void run('Removing…', async () => {
      await tvHub.deleteNote(note.id);
      load();
      return 'Removed.';
    });
  };

  return (
    <>
      <Section id="tv-note-new" title="Leave a note on the TVs" hint={'Or by voice: "leave a note on the TVs: dinner\'s at 7".'}>
        <Field label="Note">
          <Textarea id="tv-note-text" rows={2} maxLength={300} placeholder="Such as: Dog sitter arrives Friday at 3" value={text} onChange={(event) => setText(event.target.value)} />
        </Field>
        <div className="hda-fields hda-fields--pair">
          <Field label="On">
            <Select value={room} onChange={(event) => setRoom(event.target.value)}>
              <option value="all">All TVs</option>
              {tvs.map((tv) => <option key={tv.id} value={tv.room}>{tv.name}</option>)}
            </Select>
          </Field>
          <Field label="For (hours)" hint="0 = until removed.">
            <Input type="number" min={0} value={hours} onChange={(event) => setHours(event.target.value)} />
          </Field>
        </div>
        <div className="hda-row">
          <Button variant="primary" disabled={!text.trim() || busy} onClick={post}>Post</Button>
          <Status status={status} className="hda-grow" />
        </div>
      </Section>
      <Section id="tv-notes" title="Notes">
        {notes === null ? (
          <Empty nothingToDo>Loading…</Empty>
        ) : notes.length === 0 ? (
          <EmptyState title="No notes" action={<Button variant="primary" onClick={() => goTo('tv-note-text')}>Leave a note</Button>}>
            A note shows on the TVs you pick until it expires.
          </EmptyState>
        ) : (
          <div className="hda-rows">
            {notes.map((note) => (
              <div className="hda-rowitem" key={note.id}>
                <span>
                  <span>{note.text}</span>
                  <span className="hda-rowitem__meta">{rooms(note, tvs)} · {ago(note.created)}</span>
                </span>
                <span className="hda-rowitem__actions">
                  <Button size="tiny" onClick={() => remove(note)}>Remove</Button>
                </span>
              </div>
            ))}
          </div>
        )}
      </Section>
    </>
  );
}
