/**
 * Import a `.homeframe` file (ADMIN-UX-PLAN §8.5), one step under the other:
 *
 *   1. Choose the file. The server checks all of it (backend packages/reader.py)
 *      and holds it for 30 minutes; a refusal says what was wrong.
 *   2. What it is: name, author, license, its tiles and anything that needs a
 *      newer Homeframe.
 *   3. Try it in a room: each of its roles gets one of the room's own devices,
 *      suggested and changeable (an optional one can stay empty), and the
 *      device frame draws the board it would make, at any stage of the day.
 *   4. What this will change, from the server, in sentences; a template of the
 *      same name asks Keep both or Replace (a built-in one is never replaced).
 *   5. Install. It goes beside what is there: the board for the room is a new
 *      board on no screen, and uninstalling (Design → Templates) is undone from
 *      Settings → Activity.
 *
 * A theme file goes to its own review (ThemeReview). The community gallery
 * (components/gallery) opens this with the file it staged (`initial`), so a
 * board from the gallery is reviewed and installed exactly as a file is.
 */

import { useEffect, useMemo, useState } from 'react';

import {
  api, ApiError, isStagedTheme, type Conflict, type RoleBinding, type RoomInfo, type StagedPackage, type StagedTheme,
} from '../../api';
import { useUnsaved } from '../../hooks/useUnsavedGuard';
import { Button, Field, FileButton, Note, Segmented, Select, Status, Table } from '../ui/ad';
import { DevicePreview, StageStrip, type Stage } from '../ui/DevicePreview';
import { widgetName } from './words';
import { ThemeReview } from './ThemeReview';
import { fromGallery } from '../gallery/words';
import { isolate } from '../../../src/core/format.js';
import { t } from '../../../src/core/i18n.js';
import { withBase } from '../../lib/base';

type Feedback = { tone: 'busy' | 'ok' | 'error'; message: string } | null;
type Choice = 'keep_both' | 'replace';
const NONE = '';

function short(sha: string): string {
  return sha.slice(0, 12);
}

export function ImportTemplate({ go, initial, back: backTo }: {
  go: (path: string) => void;
  /** A file staged already (the gallery's), reviewed without choosing one. */
  initial?: StagedPackage;
  /** Where Back and Cancel go; Design → Templates when not given. */
  back?: { label: string; to: string };
}) {
  const [staged, setStaged] = useState<StagedPackage | null>(initial ?? null);
  const [theme, setTheme] = useState<StagedTheme | null>(null);
  const [reading, setReading] = useState<Feedback>(null);
  const [rooms, setRooms] = useState<RoomInfo[]>([]);
  const [room, setRoom] = useState('');
  const [roles, setRoles] = useState<RoleBinding[] | null>(null);
  const [bindings, setBindings] = useState<Record<string, string | null>>({});
  const [roomStatus, setRoomStatus] = useState<Feedback>(null);
  const [preview, setPreview] = useState<string | null>(null);
  const [stage, setStage] = useState<Stage>('day');
  const [choice, setChoice] = useState<Choice>('keep_both');
  const [changes, setChanges] = useState<string[] | null>(null);
  const [installing, setInstalling] = useState<Feedback>(null);
  const [done, setDone] = useState<{ name: string; board: string | null } | null>(null);

  // A file the admin chose is work in hand; one the gallery staged is a click away again.
  useUnsaved(staged !== null && done === null && !initial, 'the file you are importing');

  useEffect(() => {
    api.listRooms().then(({ rooms: list }) => setRooms(list)).catch(() => undefined);
  }, []);

  const choose = async (file: File) => {
    setStaged(null); setTheme(null); setRoles(null); setRoom(''); setPreview(null); setChanges(null); setDone(null); setInstalling(null);
    setReading({ tone: 'busy', message: `Checking ${file.name}…` });
    try {
      const out = await api.inspectPackage(file, file.name);
      if (isStagedTheme(out)) {
        setTheme(out);
        setReading(null);
        return;
      }
      setStaged(out);
      setChoice('keep_both');
      setReading(null);
    } catch (error) {
      setReading({ tone: 'error', message: (error as ApiError).message });
    }
  };

  // A room chosen: its own devices for each role, the suggestion first.
  useEffect(() => {
    if (!staged || !room) { setRoles(null); setPreview(null); return undefined; }
    let live = true;
    setRoomStatus({ tone: 'busy', message: 'Reading the room from Home Assistant…' });
    api.packageBindings(staged.token, room)
      .then((out) => {
        if (!live) return;
        setRoles(out.roles);
        setBindings(Object.fromEntries(out.roles.map((r) => [r.role, r.suggested])));
        setRoomStatus(null);
      })
      .catch((error: ApiError) => live && setRoomStatus({ tone: 'error', message: error.message }));
    return () => { live = false; };
  }, [staged, room]);

  const bound = useMemo(() => Object.values(bindings).filter(Boolean).length, [bindings]);

  // The board it would make, and what installing changes, follow every choice.
  const conflict: Conflict | null = staged?.summary.conflict ?? null;
  const onConflict = conflict ? (conflict.builtin ? 'keep_both' : choice) : null;
  useEffect(() => {
    if (!staged) return undefined;
    let live = true;
    const withRoom = room && roles ? { room, bindings } : { room: null };
    // A room still being read: what installing changes isn't known yet.
    if (room && !roles) { setChanges(null); return undefined; }
    if (room && roles && bound === 0) { setChanges(null); setPreview(null); return undefined; }
    api.installPackage(staged.token, { ...withRoom, on_conflict: onConflict, dry_run: true })
      .then((out) => live && setChanges(out.changes))
      .catch((error: ApiError) => live && setInstalling({ tone: 'error', message: error.message }));
    if (room && roles) {
      api.previewPackage(staged.token, room, bindings)
        .then((out) => live && setPreview(out.board_id))
        .catch(() => live && setPreview(null));
    }
    return () => { live = false; };
  }, [staged, room, roles, bindings, bound, onConflict]);

  const install = async () => {
    if (!staged) return;
    setInstalling({ tone: 'busy', message: 'Installing…' });
    try {
      const out = await api.installPackage(staged.token, {
        ...(room && roles ? { room, bindings } : { room: null }),
        on_conflict: onConflict,
      });
      setDone({ name: out.template?.name ?? staged.summary.name, board: out.board_id ?? null });
      setInstalling(null);
    } catch (error) {
      setInstalling({ tone: 'error', message: (error as ApiError).message });
    }
  };

  const leave = backTo?.to ?? 'templates';
  const back = backTo
    ? <Button variant="quiet" size="sm" onClick={() => go(leave)}>{backTo.label}</Button>
    : <Button variant="quiet" size="sm" onClick={() => go('templates')}>Back to templates</Button>;

  if (theme) {
    return <ThemeReview staged={theme} go={go} back={backTo ?? { label: t('admin.import.back'), to: 'templates' }} />;
  }

  if (done) {
    return (
      <div className="grid min-w-0 gap-sm">
        <div>{back}</div>
        <Note tone="ok">
          Installed “<bdi>{done.name}</bdi>”.{' '}
          {done.board
            ? 'Its board is ready under Design → Boards. No screen shows it until you choose it for one under Screens.'
            : 'It’s one of the starting points in each room’s tiles now, under Rooms.'}
        </Note>
        <div className="flex flex-wrap gap-sm">
          {done.board ? <a className="hda-btn hda-btn--primary" href="#/screens">Choose it for a screen</a> : null}
          <Button onClick={() => go('templates')}>See all templates</Button>
        </div>
      </div>
    );
  }

  const summary = staged?.summary;
  return (
    <div className="grid min-w-0 gap-lg">
      <div>{back}</div>

      {!initial && <section className="grid min-w-0 gap-xs" aria-labelledby="import-file">
        <h2 id="import-file" className="m-0 text-md font-[650]">Choose the file</h2>
        <p className="m-0 max-w-[65ch] text-sm text-ink-2">
          A .homeframe file holds a board somebody shared: its tiles, scenes and settings, never their house.
          Homeframe checks all of it before anything is installed.
        </p>
        <div>
          <FileButton accept=".homeframe,application/json,application/zip" disabled={reading?.tone === 'busy'} onFile={(file) => void choose(file)}>
            {staged ? 'Choose another file…' : 'Choose a .homeframe file…'}
          </FileButton>
        </div>
        {reading && <Status status={reading} />}
      </section>}

      {summary && (
        <section className="grid min-w-0 gap-xs" aria-labelledby="import-what">
          <h2 id="import-what" className="m-0 text-md font-[650]" dir="auto">“{summary.name}”</h2>
          {summary.gallery ? <p className="m-0 text-sm text-ink-2">{fromGallery(summary.gallery)}</p> : null}
          {summary.description ? <p className="m-0 max-w-[65ch] text-sm">{summary.description}</p> : null}
          <p className="m-0 text-sm text-ink-2 tabular-nums">
            {[summary.author ? `By ${summary.author}` : 'No author given', `license ${summary.license}`,
              `release ${summary.release}`, `checksum ${short(summary.sha256)}`].join(' · ')}
          </p>
          <p className="m-0 text-sm">
            Tiles: {summary.tiles.map((tile) => widgetName(tile.widget)).join(', ')}
            {summary.scenes.length ? `. Scenes: ${summary.scenes.map(isolate).join(', ')}` : ''}.
          </p>
          {summary.notes.map((note) => <Note key={note}>{note}</Note>)}
          {summary.gallery ? (
            <img
              src={withBase(summary.gallery.preview)}
              alt={summary.gallery.preview_alt}
              className="h-auto w-full max-w-[32rem] rounded-(--radius-sm) border border-rule"
            />
          ) : null}
          {summary.previews.length > 0 && (
            <div className="flex flex-wrap gap-sm">
              {summary.previews.map((src) => (
                <img key={src} src={withBase(src)} alt={`Preview of ${summary.name}`} className="h-28 w-auto rounded-[6px] border border-rule" />
              ))}
            </div>
          )}
        </section>
      )}

      {summary && (
        <section className="grid min-w-0 gap-sm" aria-labelledby="import-room">
          <h2 id="import-room" className="m-0 text-md font-[650]">Try it in a room</h2>
          <p className="m-0 max-w-[65ch] text-sm text-ink-2">
            Pick a room and Homeframe suggests one of its devices for each tile. Change any of them, or leave an
            optional one empty. Skip this to install the template alone.
          </p>
          <Field label="Room" className="max-w-[24rem]">
            <Select value={room} onChange={(event) => setRoom(event.target.value)}>
              <option value="">No room: install the template only</option>
              {rooms.map((entry) => <option key={entry.id} value={entry.id}>{entry.name}</option>)}
            </Select>
          </Field>
          {roomStatus && <Status status={roomStatus} />}
          {roles && (
            <div className="overflow-x-auto">
              <Table>
                <thead><tr><th>Tile</th><th>In this room</th></tr></thead>
                <tbody>
                  {roles.map((role) => (
                    <tr key={role.role}>
                      <td>
                        {role.describe}
                        <span className="hda-dim hda-small"> · {role.optional ? 'optional' : 'needed'}</span>
                      </td>
                      <td>
                        {!role.supported ? (
                          <span className="hda-dim hda-small">Needs a newer Homeframe</span>
                        ) : role.options.length === 0 ? (
                          <span className="hda-dim hda-small">The room has none, so this tile stays out</span>
                        ) : (
                          <Select
                            aria-label={`Device for ${role.describe}`}
                            value={bindings[role.role] ?? NONE}
                            onChange={(event) => setBindings((current) => ({ ...current, [role.role]: event.target.value || null }))}
                          >
                            <option value={NONE}>Leave it empty</option>
                            {role.options.map((option) => (
                              <option key={option.key} value={option.key}>
                                {option.label}{option.key === role.suggested ? ' (suggested)' : ''}
                              </option>
                            ))}
                          </Select>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </Table>
            </div>
          )}
          {roles && bound === 0 && <Note tone="alert">Choose a device for at least one tile, or pick no room.</Note>}
          {preview && (
            <div className="grid max-w-[40rem] gap-xs">
              <DevicePreview
                boardId={preview}
                kind="wall"
                stage={stage}
                query={{ draft: '1' }}
                title={`“${isolate(summary.name)}” in ${isolate(rooms.find((entry) => entry.id === room)?.name ?? 'this room')}, as a wall screen`}
              />
              <StageStrip value={stage} onChange={setStage} label="Time of day in the preview" />
            </div>
          )}
        </section>
      )}

      {summary && (
        <section className="grid min-w-0 gap-sm" aria-labelledby="import-changes">
          <h2 id="import-changes" className="m-0 text-md font-[650]">What this will change</h2>
          {conflict && (
            conflict.builtin ? (
              <Note>You have a built-in template called “<bdi>{conflict.name}</bdi>”. This one is installed beside it.</Note>
            ) : (
              <div className="grid gap-xs">
                <p className="m-0 text-sm">You already have “<bdi>{conflict.name}</bdi>”.</p>
                <Segmented<Choice>
                  label="What to do with the one you have"
                  value={choice}
                  onChange={setChoice}
                  options={[{ value: 'keep_both', label: 'Keep both' }, { value: 'replace', label: 'Replace it' }]}
                />
              </div>
            )
          )}
          {changes ? (
            <ul className="m-0 grid list-disc gap-2xs pl-[1.2em] text-sm">
              {changes.map((line) => <li key={line}>{line}</li>)}
            </ul>
          ) : null}
          <div className="flex flex-wrap items-center gap-sm">
            <Button
              variant="primary"
              state={installing?.tone === 'busy' ? 'loading' : 'idle'}
              disabled={installing?.tone === 'busy' || !changes || Boolean(room && !roles)}
              onClick={() => void install()}
            >
              Install
            </Button>
            <Button variant="quiet" onClick={() => go(leave)}>Cancel</Button>
          </div>
          {installing && <Status status={installing} />}
        </section>
      )}
    </div>
  );
}
