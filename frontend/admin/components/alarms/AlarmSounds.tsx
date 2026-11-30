/**
 * Alarms > Sounds: the library alarms ring with, and the sleep sounds
 * (backend alarms/sounds.py). Grouped Alarm / Sleep; each sound says where it
 * came from (made for Homeframe, a free recording with its credit, or the
 * household's own), how long it is, and plays here before anyone picks it.
 * The household adds its own (an MP3 or the like, up to 25 MB), renames them,
 * moves them between alarm and sleep, and deletes them — but not while an
 * alarm still rings with one (the server's 409 names which).
 */

import { useState } from 'react';

import { alarmsApi, type SoundInfo, type SoundKind } from '../../api/alarms';
import { RowMenu } from '../RowMenu';
import { Section } from '../Shell';
import { Button, Chip, type ChipTone, Empty, Field, FIELD_FLOW, FileButton, Input, RowForm, Segmented, Status, Table } from '../ui/ad';
import { confirmDialog } from '../ui/confirm';
import { byKind, lengthWords } from './fields';
import { PreviewButton } from './preview';
import { isolate } from '../../../src/core/format.js';

type Feedback = { tone: 'ok' | 'error' | 'busy'; message: string } | null;

/** What the file input offers; the server checks the bytes as well as the name. */
export const SOUND_ACCEPT = '.mp3,.ogg,.oga,.m4a,.aac,.wav,.flac,audio/*';
const MAX_BYTES = 25 * 1024 * 1024;

const SOURCE: Record<SoundInfo['source'], { label: string; tone: ChipTone }> = {
  builtin: { label: 'Built in', tone: 'idle' },
  recorded: { label: 'Recorded', tone: 'live' },
  upload: { label: 'Yours', tone: 'accent' },
};

const KINDS: Array<{ value: SoundKind; label: string }> = [
  { value: 'alarm', label: 'Alarm' },
  { value: 'sleep', label: 'Sleep' },
];

/** A file's own name without its extension: what an upload is called unless named. */
function baseName(file: File): string {
  return file.name.replace(/\.[^.]+$/, '');
}

function SoundTable({ sounds, renaming, onRename, onRenamed, onKind, onDelete }: {
  sounds: SoundInfo[];
  renaming: string | null;
  onRename: (id: string | null) => void;
  onRenamed: (sound: SoundInfo, name: string) => void;
  onKind: (sound: SoundInfo, kind: SoundKind) => void;
  onDelete: (sound: SoundInfo) => void;
}) {
  const [name, setName] = useState('');
  return (
    <Table>
      <thead><tr>
        <th scope="col">Sound</th><th scope="col">From</th><th scope="col">Length</th>
        <th scope="col"><span className="hda-sr-only">Actions</span></th>
      </tr></thead>
      <tbody>
        {sounds.map((sound) => (
          <tr key={sound.id}>
            <td>
              {renaming === sound.id ? (
                <form className="flex flex-wrap items-center gap-xs" onSubmit={(e) => { e.preventDefault(); onRenamed(sound, name); }}>
                  <Input size="sm" aria-label={`New name for ${isolate(sound.name)}`} value={name} maxLength={60} autoFocus
                    onChange={(e) => setName(e.target.value)} />
                  <Button size="tiny" variant="primary" type="submit" disabled={!name.trim()}>Save</Button>
                  <Button size="tiny" variant="quiet" onClick={() => onRename(null)}>Cancel</Button>
                </form>
              ) : (
                <>
                  <span className="hda-table__name" dir="auto">{sound.name}</span>
                  {sound.description ? <span className="block text-sm text-ink-2">{sound.description}</span> : null}
                  {sound.credit ? <span className="block text-xs text-ink-2">{sound.credit}</span> : null}
                </>
              )}
            </td>
            <td><Chip tone={SOURCE[sound.source].tone}>{SOURCE[sound.source].label}</Chip></td>
            <td className="tabular-nums">{lengthWords(sound.seconds)}</td>
            <td><div className="hda-table__actions">
              <PreviewButton url={sound.url} name={sound.name} />
              {sound.source === 'upload' ? (
                <RowMenu name={sound.name} actions={[
                  { label: 'Rename', onSelect: () => { setName(sound.name); onRename(sound.id); } },
                  sound.kind === 'alarm'
                    ? { label: 'Make it a sleep sound', onSelect: () => onKind(sound, 'sleep') }
                    : { label: 'Make it an alarm sound', onSelect: () => onKind(sound, 'alarm') },
                  { label: 'Delete', danger: true, onSelect: () => onDelete(sound) },
                ]} />
              ) : null}
            </div></td>
          </tr>
        ))}
      </tbody>
    </Table>
  );
}

export function AlarmSounds({ sounds, loaded, onChanged }: {
  sounds: SoundInfo[];
  /** False until the first list arrives, so "none" is not said while loading. */
  loaded: boolean;
  /** Read the library again (after an upload, rename or delete). */
  onChanged: () => Promise<void>;
}) {
  const [status, setStatus] = useState<Feedback>(null);
  const [file, setFile] = useState<File | null>(null);
  const [name, setName] = useState('');
  const [kind, setKind] = useState<SoundKind>('alarm');
  /** 0..1 while an upload goes up; null otherwise. */
  const [progress, setProgress] = useState<number | null>(null);
  const [renaming, setRenaming] = useState<string | null>(null);
  const { alarm, sleep } = byKind(sounds);

  const fail = (error: unknown) => setStatus({ tone: 'error', message: (error as Error).message });

  function choose(picked: File) {
    if (picked.size > MAX_BYTES) {
      setFile(null);
      setStatus({ tone: 'error', message: `${picked.name} is larger than 25 MB.` });
      return;
    }
    setFile(picked);
    setStatus(null);
  }

  async function upload() {
    if (!file) return;
    setProgress(0);
    setStatus({ tone: 'busy', message: `Uploading ${file.name}…` });
    try {
      const added = await alarmsApi.uploadAlarmSound(file, name.trim() || baseName(file), kind, setProgress);
      setStatus({ tone: 'ok', message: `Added ${added.name}.` });
      setFile(null);
      setName('');
      await onChanged();
    } catch (error) {
      fail(error);
    } finally {
      setProgress(null);
    }
  }

  async function rename(sound: SoundInfo, next: string) {
    try {
      const changed = await alarmsApi.changeAlarmSound(sound.id, { name: next.trim() });
      setRenaming(null);
      setStatus({ tone: 'ok', message: `Renamed to ${changed.name}.` });
      await onChanged();
    } catch (error) {
      fail(error);
    }
  }

  async function move(sound: SoundInfo, to: SoundKind) {
    try {
      await alarmsApi.changeAlarmSound(sound.id, { kind: to });
      setStatus({ tone: 'ok', message: `${sound.name} is ${to === 'sleep' ? 'a sleep' : 'an alarm'} sound now.` });
      await onChanged();
    } catch (error) {
      fail(error);
    }
  }

  async function remove(sound: SoundInfo) {
    if (!(await confirmDialog({ title: `Delete ${sound.name}?`, body: 'Its file is removed from the server.', action: 'Delete' }))) return;
    try {
      await alarmsApi.deleteAlarmSound(sound.id);
      setStatus({ tone: 'ok', message: `Deleted ${sound.name}.` });
      await onChanged();
    } catch (error) {
      // A 409 names the alarms still ringing with it: say which, so they can be changed first.
      const message = (error as Error).message;
      setStatus({ tone: 'error', message: /^Rung by:/.test(message) ? `${sound.name} is still in use. ${message}.` : message });
    }
  }

  const table = (list: SoundInfo[]) => (
    <SoundTable sounds={list} renaming={renaming} onRename={setRenaming}
      onRenamed={(sound, next) => void rename(sound, next)} onKind={(sound, to) => void move(sound, to)} onDelete={(sound) => void remove(sound)} />
  );

  return (
    <Section id="alarm-sounds" title="Sounds"
      hint="What alarms ring with, and the sleep sounds. Play one to hear it. Add your own: an MP3, OGG, M4A, AAC, WAV or FLAC up to 25 MB.">
      <div className="grid gap-sm">
        <h3 className="hda-h3">Alarm sounds</h3>
        {!loaded ? <Empty>Loading…</Empty> : alarm.length ? table(alarm) : <Empty>No alarm sounds.</Empty>}
      </div>
      <div className="grid gap-sm">
        <h3 className="hda-h3">Sleep sounds</h3>
        {!loaded ? <Empty>Loading…</Empty> : sleep.length ? table(sleep) : <Empty>No sleep sounds yet. Add one below as a Sleep sound.</Empty>}
      </div>
      <RowForm title="Add a sound" hint="Birds slowly getting louder, a favourite song, a radio jingle: anything the screens can play.">
        <div className={FIELD_FLOW}>
          <Field as="div" label="File" hint={file ? `${file.name} · ${(file.size / 1024 / 1024).toFixed(1)} MB` : 'None chosen yet.'}>
            <FileButton accept={SOUND_ACCEPT} label="Choose a sound file" disabled={progress !== null} onFile={choose}>
              {file ? 'Choose another…' : 'Choose a file…'}
            </FileButton>
          </Field>
          <Field label="Name" hint="Blank: the file's own name.">
            <Input value={name} maxLength={60} placeholder={file ? baseName(file) : 'Birdsong'} onChange={(e) => setName(e.target.value)} />
          </Field>
          <Field as="div" label="Kind">
            <Segmented label="Kind" value={kind} options={KINDS} onChange={setKind} />
          </Field>
        </div>
        <div className="flex flex-wrap items-center gap-sm">
          <Button variant="primary" disabled={!file || progress !== null} state={progress !== null ? 'loading' : 'idle'} onClick={() => void upload()}>
            {progress !== null ? 'Uploading…' : 'Upload'}
          </Button>
          {progress !== null ? (
            <progress className="h-2 w-48 accent-accent" max={1} value={progress} aria-label="Upload progress" />
          ) : null}
          {progress !== null ? <span className="tabular-nums text-sm text-ink-2">{Math.round(progress * 100)} %</span> : null}
        </div>
      </RowForm>
      <Status status={status} />
    </Section>
  );
}
