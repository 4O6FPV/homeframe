/**
 * Rooms — where a reactive rule can point without naming a screen.
 *
 * A room is a name and the binary sensors whose "on" means someone is in it.
 * That is the whole of it, and it is the whole of what FR-R-3 needs: a rule can
 * target "whichever panel is in the occupied room" instead of a specific wall,
 * so "wake the screen in the room the motion is in" is one rule rather than one
 * per panel.
 *
 * Occupancy is a *list* of sensors, not one, because a room is bigger than a
 * single PIR: the kitchen has motion at the door and mmWave over the table, and
 * either being on means somebody is standing there. The editor mirrors Groups —
 * a row you scan, opened to add or drop a sensor — because it is the same shape
 * of task and the house should not have two idioms for one idea.
 *
 * The row is the shared NamedRow (Groups uses it too). Never style it with an
 * `.hd-room*` class: the runtime owns those for the panel's room pills and the
 * admin loads its stylesheet.
 */

import { RESTORED_EVENT, showUndo } from './ui/UndoToast';
import { goTo } from '../lib/utils';
import { useCallback, useEffect, useState } from 'react';

import { confirmDialog } from './ui/confirm';
import { api, ApiError, type DashboardSummary, type RoomInfo } from '../api';
import { isWindowBoard } from '../lib/boards';
import { slugify } from '../lib/ids';
import { Button, Chip, Empty, EmptyState, Field, Input, SavedTick, Select, Status, Table, useSavedTick } from './ui/ad';
import { AddRow, NamedList, NamedRow, RowDrawer } from './NamedRow';
import { Section } from './Shell';
import { RoomPhotosEditor } from './RoomPhotos';
import { EntityName, EntityPicker } from './EntityPicker';
import { RoomWindow } from './RoomWindow';
import { StarterBoard } from './StarterBoard';
import { t } from '../../src/core/i18n.js';
import { isolate } from '../../src/core/format.js';
import { ThemePick } from './themes/ThemePick';
import { themeName, useThemes, type ThemeLibrary } from './themes/useThemes';
import { DevicePreview, StageStrip, type Stage } from './ui/DevicePreview';

type Feedback = { tone: 'ok' | 'error'; message: string } | null;

function RoomRow({
  room,
  boards,
  library,
  onLibrary,
  onSaved,
  onDeleted,
  onStatus,
}: {
  room: RoomInfo;
  /** Window boards, for the room's board picker. */
  boards: DashboardSummary[];
  /** The themes and who wears what, for the room's theme. */
  library: ThemeLibrary | null;
  onLibrary: (next: ThemeLibrary) => void;
  onSaved: (next: RoomInfo) => void;
  onDeleted: (id: string) => void;
  onStatus: (status: Feedback) => void;
}) {
  const [open, setOpen] = useState(false);
  const [windowOpen, setWindowOpen] = useState(false);
  const [windowDirty, setWindowDirty] = useState(false);
  const [themeOpen, setThemeOpen] = useState(false);
  // A room with no board: its starter board, offered from Home Assistant.
  const [starterOpen, setStarterOpen] = useState(false);
  const ownTheme = library?.assignments.rooms[room.id] ?? null;
  const [boardSaved, savedBoard] = useSavedTick();

  async function save(name: string, occupancy_sources: string[]): Promise<boolean> {
    try {
      onSaved(await api.saveRoom(room.id, { name, occupancy_sources }, room.revision));
      return true;
    } catch (error) {
      onStatus({ tone: 'error', message: (error as ApiError).message });
      return false;
    }
  }

  async function rename(name: string): Promise<boolean> {
    const saved = await save(name, room.occupancy_sources);
    if (saved) onStatus({ tone: 'ok', message: `Renamed to ${isolate(name)}.` });
    return saved;
  }

  const count = room.occupancy_sources.length;

  /** The room's board: what its screens show unless one picks its own. */
  async function pickBoard(boardId: string | null) {
    try {
      onSaved(await api.saveRoom(room.id, { name: room.name, occupancy_sources: room.occupancy_sources, board_id: boardId }, room.revision));
      savedBoard();
      onStatus({
        tone: 'ok',
        message: boardId
          ? `${isolate(room.name)}'s screens now show ${isolate(boards.find((board) => board.id === boardId)?.name ?? boardId)}, unless one picks its own.`
          : `${isolate(room.name)} has no board now; its screens keep the ones they picked.`,
      });
    } catch (error) {
      onStatus({ tone: 'error', message: (error as ApiError).message });
    }
  }

  return (
    <NamedRow
      id={room.id}
      name={room.name}
      onRename={rename}
      holds={<>
          <Select
            className="w-auto min-w-44"
            aria-label={`Board for ${isolate(room.name)}`}
            value={room.board_id ?? ''}
            onChange={(event) => void pickBoard(event.target.value || null)}
          >
            <option value="">No room board</option>
            {boards.map((board) => (
              <option key={board.id} value={board.id} disabled={!board.published}>
                {board.name}{board.published ? '' : ' — not published yet'}
              </option>
            ))}
          </Select>
          <SavedTick show={boardSaved} />
          {room.floor ? <Chip tone="plain">{t('admin.starter.floor', { floor: room.floor })}</Chip> : null}
          {ownTheme && library ? <Chip tone="plain">{t('admin.starter.wears', { theme: themeName(library.themes, ownTheme) })}</Chip> : null}
          {count === 0 ? (
            <span className="hda-dim hda-small">No sensors yet, so it never counts as occupied</span>
          ) : (
            room.occupancy_sources.map((entityId) => (
              <Chip key={entityId} tone="idle"><EntityName id={entityId} /></Chip>
            ))
          )}
      </>}
      actions={<>
          {!room.board_id || starterOpen || room.board_id === `${room.id.replace(/_/g, '')}-window` ? (
            <Button
              size="tiny"
              aria-expanded={starterOpen}
              aria-pressed={starterOpen}
              onClick={() => setStarterOpen((current) => !current)}
            >
              {starterOpen ? t('admin.starter.close') : t('admin.starter.open')}
            </Button>
          ) : null}
          <Button
            size="tiny"
            aria-expanded={windowOpen}
            aria-pressed={windowOpen}
            onClick={async () => {
              if (windowOpen && windowDirty && !(await confirmDialog({
                title: `Close ${isolate(room.name)}'s tiles without publishing?`,
                body: 'The tiles and scenes picked here are not on the board yet. Closing drops them.',
                action: 'Close without publishing',
              }))) return;
              setWindowOpen((current) => !current);
              setWindowDirty(false);
            }}
          >
            {windowOpen ? 'Close tiles' : 'Tiles & scenes'}
          </Button>
          <Button
            size="tiny"
            aria-expanded={themeOpen}
            aria-pressed={themeOpen}
            disabled={!library}
            onClick={() => setThemeOpen((current) => !current)}
          >
            {themeOpen ? 'Close theme' : 'Theme'}
          </Button>
          <Button
            size="tiny"
            aria-expanded={open}
            aria-pressed={open}
            onClick={() => setOpen((current) => !current)}
          >
            {open ? 'Close' : 'Sensors'}
          </Button>
          <Button
            size="tiny"
            variant="danger"
            onClick={async () => {
              if (!(await confirmDialog({
                title: `Delete ${isolate(room.name)}?`,
                body: `Its board is kept, so another room can use it. Rules about ${isolate(room.name)} stop working. The room is kept for 7 days under Settings → Activity.`,
                action: 'Delete room',
              }))) return;
              try {
                const { undo } = await api.deleteRoom(room.id);
                onDeleted(room.id);
                showUndo(`Deleted the room “${isolate(room.name)}”.`, undo);
              } catch (error) {
                // Leaving the row is the error message: a room that failed to
                // delete must not vanish from the list anyway.
                onStatus({ tone: 'error', message: (error as ApiError).message });
              }
            }}
          >
            Delete
          </Button>
      </>}
    >

      {starterOpen && (
        <RowDrawer>
          <StarterBoard
            scope={room.id}
            onMade={() => {
              api.listRooms().then(({ rooms }) => {
                const next = rooms.find((entry) => entry.id === room.id);
                if (next) onSaved(next);
              }).catch(() => undefined);
            }}
          />
        </RowDrawer>
      )}

      {windowOpen && (
        <RowDrawer>
          <RoomWindow roomId={room.id} onDirty={setWindowDirty} />
        </RowDrawer>
      )}

      {themeOpen && library && (
        <RowDrawer>
          <RoomTheme room={room} library={library} onLibrary={onLibrary} onStatus={onStatus} />
        </RowDrawer>
      )}

      {open && (
        <RowDrawer>
          {count > 0 && (
            <Table>
              <thead>
                <tr>
                  <th scope="col">Occupancy sensor</th>
                  <th scope="col"><span className="hda-sr-only">Actions</span></th>
                </tr>
              </thead>
              <tbody>
                {room.occupancy_sources.map((entityId, index) => (
                  <tr key={`${entityId}-${index}`}>
                    <td><EntityName id={entityId} /></td>
                    <td>
                      <div className="hda-table__actions">
                        <Button
                          size="tiny"
                          variant="quiet"
                          onClick={() =>
                            save(
                              room.name,
                              room.occupancy_sources.filter((_, at) => at !== index),
                            )
                          }
                        >
                          Remove
                        </Button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </Table>
          )}
          <RoomWhere room={room} onSaved={onSaved} onStatus={onStatus} />
          <RoomMainScreen room={room} onSaved={onSaved} onStatus={onStatus} />
          <RoomPhotosEditor room={room} onSaved={onSaved} />
          <div className="hda-fields hda-fields--pair">
            <EntityPicker
              label="Add a sensor that means someone is here"
              value={null}
              domains={['binary_sensor']}
              onChange={(entityId) => {
                if (entityId && !room.occupancy_sources.includes(entityId)) {
                  save(room.name, [...room.occupancy_sources, entityId]);
                }
              }}
            />
          </div>
        </RowDrawer>
      )}
    </NamedRow>
  );
}

/**
 * A room's theme: its own, or the house's, with the room's board wearing it
 * in a wall frame beside the picker, at any stage.
 */
function RoomTheme({ room, library, onLibrary, onStatus }: {
  room: RoomInfo;
  library: ThemeLibrary;
  onLibrary: (next: ThemeLibrary) => void;
  onStatus: (status: Feedback) => void;
}) {
  const [stage, setStage] = useState<Stage>('day');
  const worn = library.assignments.rooms[room.id] ?? library.assignments.house;
  return (
    <div className="hda-roomtheme">
      <div className="hda-roomtheme__pick">
        <label className="hda-frow__label" htmlFor={`room-theme-${room.id}`}>Theme</label>
        <ThemePick
          id={`room-theme-${room.id}`}
          scope="room"
          target={room.id}
          name={room.name}
          themes={library.themes}
          assignments={library.assignments}
          onChanged={(next) => onLibrary({ ...library, assignments: next })}
          onError={(message) => onStatus({ tone: 'error', message })}
        />
      </div>
      {room.board_id ? (
        <div className="hda-roomtheme__preview">
          <DevicePreview
            boardId={room.board_id}
            kind="tablet"
            stage={stage}
            theme={worn}
            title={`${room.name}'s board in ${themeName(library.themes, worn)}`}
          />
          <StageStrip value={stage} onChange={setStage} label={`Show ${room.name} at`} resting />
        </div>
      ) : (
        <p className="hda-field__hint">{t('admin.starter.pickBoard', { name: room.name })}</p>
      )}
    </div>
  );
}

/**
 * The room's main screen for voice (#241): with several screens in the room,
 * "show the weather" said there with no screen named goes to this one. Shown
 * only for a room with two or more screens; saves as it is picked.
 */
function RoomMainScreen({ room, onSaved, onStatus }: {
  room: RoomInfo;
  onSaved: (next: RoomInfo) => void;
  onStatus: (status: Feedback) => void;
}) {
  const [saved, savedTick] = useSavedTick();
  const screens = room.screens ?? [];
  if (screens.length < 2) return null;
  const current = screens.some((screen) => screen.id === room.main_screen) ? room.main_screen! : '';

  async function pick(next: string) {
    try {
      onSaved(await api.saveRoom(room.id, { name: room.name, occupancy_sources: room.occupancy_sources, main_screen: next || null }, room.revision));
      savedTick();
      const name = screens.find((screen) => screen.id === next)?.name;
      onStatus({ tone: 'ok', message: name ? t('admin.voice.main.saved', { room: room.name, screen: name }) : t('admin.voice.main.cleared', { room: room.name }) });
    } catch (error) {
      onStatus({ tone: 'error', message: (error as ApiError).message });
    }
  }

  return (
    <div className="hda-fields hda-fields--pair">
      <Field label={t('admin.voice.main.label')} hint={t('admin.voice.main.hint')}>
        <Select value={current} onChange={(event) => void pick(event.target.value)}>
          <option value="">{t('admin.voice.main.none')}</option>
          {screens.map((screen) => <option key={screen.id} value={screen.id}>{screen.name}</option>)}
        </Select>
      </Field>
      <SavedTick show={saved} />
    </div>
  );
}

/** Frigate's own rule for a camera name. */
const CAMERA_NAME = /^[A-Za-z0-9_-]{1,64}$/;

/**
 * Where is everyone, for one room: its floor and the Frigate cameras that
 * look into it. Both save as you leave the field.
 */
function RoomWhere({
  room,
  onSaved,
  onStatus,
}: {
  room: RoomInfo;
  onSaved: (next: RoomInfo) => void;
  onStatus: (status: Feedback) => void;
}) {
  const [floor, setFloor] = useState(room.floor ?? '');
  const [cameras, setCameras] = useState((room.cameras ?? []).join(', '));
  const names = cameras.split(/[,\s]+/).filter(Boolean);
  const camerasOk = names.every((name) => CAMERA_NAME.test(name));

  async function save(patch: { floor?: string | null; cameras?: string[] }, message: string) {
    try {
      onSaved(await api.saveRoom(room.id, { name: room.name, occupancy_sources: room.occupancy_sources, ...patch }, room.revision));
      onStatus({ tone: 'ok', message });
    } catch (error) {
      onStatus({ tone: 'error', message: (error as ApiError).message });
    }
  }

  return (
    <div className="hda-fields hda-fields--pair" aria-label={`Where is everyone for ${isolate(room.name)}`}>
      <Field label="Floor" hint="Rooms on one floor share it: 1, 2, upstairs.">
        <Input
          size="sm"
          value={floor}
          placeholder="no floor"
          onChange={(event) => setFloor(event.target.value)}
          onBlur={() => {
            const next = floor.trim();
            if (next === (room.floor ?? '')) return;
            void save({ floor: next || null },
              next ? `${isolate(room.name)} is on floor ${next}.` : `${isolate(room.name)} has no floor now.`);
          }}
        />
      </Field>
      <Field
        label="Cameras that see into it"
        hint="Frigate camera names: a face they recognize puts that person here."
        error={camerasOk ? undefined : 'Letters, digits, - and _ only'}
      >
        <Input
          mono
          size="sm"
          value={cameras}
          placeholder="living_room, hall"
          onChange={(event) => setCameras(event.target.value)}
          onBlur={() => {
            if (!camerasOk || names.join(',') === (room.cameras ?? []).join(',')) return;
            void save({ cameras: names },
              names.length ? `${isolate(room.name)}'s cameras: ${names.map(isolate).join(', ')}.` : `${isolate(room.name)} has no cameras now.`);
          }}
        />
      </Field>
    </div>
  );
}

export function Rooms() {
  const [rooms, setRooms] = useState<RoomInfo[] | null>(null);
  const [boards, setBoards] = useState<DashboardSummary[]>([]);
  const [status, setStatus] = useState<Feedback>(null);
  const [newName, setNewName] = useState('');
  const [creating, setCreating] = useState(false);
  const { library, setLibrary } = useThemes();

  const refresh = useCallback(async () => {
    try {
      const { rooms: stored } = await api.listRooms();
      setRooms(stored);
    } catch (error) {
      setStatus({ tone: 'error', message: (error as ApiError).message });
      setRooms([]);
    }
  }, []);

  useEffect(() => {
    refresh();
    api.listDashboards().then(({ dashboards }) => setBoards(dashboards.filter(isWindowBoard))).catch(() => undefined);
    // A room put back from Activity or the undo toast.
    const again = () => refresh();
    window.addEventListener(RESTORED_EVENT, again);
    return () => window.removeEventListener(RESTORED_EVENT, again);
  }, [refresh]);

  async function createRoom() {
    const name = newName.trim();
    if (!name) return;
    const id = slugify(name, 'room');
    // Saving by id replaces: a second "Kitchen" would wipe the first one's sensors.
    const existing = (rooms ?? []).find((room) => room.id === id);
    if (existing) {
      setStatus({ tone: 'error', message: `There is already a room called ${isolate(existing.name)}.` });
      return;
    }
    setCreating(true);
    try {
      await api.saveRoom(id, { name, occupancy_sources: [] });
      setNewName('');
      setStatus({ tone: 'ok', message: `Added ${isolate(name)}. Open Sensors to choose what tells Homeframe someone is in it.` });
      await refresh();
    } catch (error) {
      setStatus({ tone: 'error', message: (error as ApiError).message });
    } finally {
      setCreating(false);
    }
  }

  return (
    <Section
      id="rooms"
      title="Rooms"
      hint="Rooms from Home Assistant. Each room's screens show the room's board unless you pick another."
    >
      {rooms === null && <p className="hda-empty" data-nothing-to-do="">Loading…</p>}
      {rooms !== null && rooms.length === 0 && (
        <EmptyState
          title="No rooms yet"
          action={<Button variant="primary" onClick={() => goTo('rooms-new-name')}>Add a room</Button>}
        >
          Add one, then choose the motion or presence sensors that tell Homeframe someone is in it.
        </EmptyState>
      )}

      {rooms !== null && rooms.length > 0 && (
        <NamedList>
          {rooms.map((room) => (
            <RoomRow
              key={room.id}
              room={room}
              boards={boards}
              library={library}
              onLibrary={setLibrary}
              onSaved={(next) =>
                setRooms((current) =>
                  (current ?? []).map((item) => (item.id === next.id ? next : item)),
                )
              }
              onDeleted={(id) =>
                setRooms((current) => (current ?? []).filter((item) => item.id !== id))
              }
              onStatus={setStatus}
            />
          ))}
        </NamedList>
      )}

      <AddRow>
        <Field label="New room">
          <Input
            id="rooms-new-name"
            value={newName}
            placeholder="Kitchen"
            onChange={(event) => setNewName(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === 'Enter') createRoom();
            }}
          />
        </Field>
        <Button
          onClick={createRoom}
          state={creating ? 'loading' : 'idle'}
          disabled={!/[a-z0-9]/i.test(newName) || creating}
        >
          {creating ? 'Adding…' : 'Add room'}
        </Button>
      </AddRow>

      <Status status={status} />
    </Section>
  );
}
