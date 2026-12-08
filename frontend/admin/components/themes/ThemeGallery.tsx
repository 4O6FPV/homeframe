/**
 * Design → Themes (ADMIN-UX-PLAN §8.4, §16.4; the approved comp 07): every
 * theme in a device frame, drawn by the real runtime with the house's own
 * board, at the stage chosen above the grid (Day, Evening, Night, Resting:
 * the frames move on a message, not a reload, so the switch is live).
 *
 * Per theme: use it for the house, a room or a screen; Customize a shipped
 * theme (a copy you can change: shipped ones stay as they are); and for your
 * own, Edit, Compare with the original, Revert to the original and Delete.
 * Who wears what sits above the grid, each with its one-click way back.
 */

import { useEffect, useMemo, useState } from 'react';

import { api, type ApiError, type DashboardSummary, type RoomInfo, type ThemeAssignments, type ThemeSummary } from '../../api';
import { isWindowBoard } from '../../lib/boards';
import { useHouseStatus } from '../../lib/houseStatus';
import { RowMenu } from '../RowMenu';
import { Button, Chip, Note, Segmented, Select, Status } from '../ui/ad';
import { confirmDialog } from '../ui/confirm';
import { DevicePreview, StageStrip, type DeviceKind, type Stage } from '../ui/DevicePreview';
import { applyTheme, revertible, themeName, themeTargets, useThemes, wornBy, type ThemeTarget } from './useThemes';
import { LiveSlots, useLiveSlot } from './liveSlots';
import { t } from '../../../src/core/i18n.js';

type Feedback = { tone: 'ok' | 'error' | 'busy'; message: string } | null;

/** The frames a theme is shown in: the walls (16:10 and 16:9), a TV and a phone. */
export const DEVICES: Array<{ value: DeviceKind; label: string }> = [
  { value: 'tablet', label: 'Wall 16:10' },
  { value: 'wall', label: 'Wall 16:9' },
  { value: 'tv', label: 'TV' },
  { value: 'phone', label: 'Phone' },
];

/** The board the previews draw: the one most screens show, else the first published. */
export function previewBoard(dashboards: DashboardSummary[], rooms: RoomInfo[] = []): DashboardSummary | null {
  const boards = dashboards.filter((board) => isWindowBoard(board) && board.published);
  const used = new Map<string, number>();
  for (const room of rooms) if (room.board_id) used.set(room.board_id, (used.get(room.board_id) ?? 0) + 1);
  return [...boards].sort((a, b) => (used.get(b.id) ?? 0) - (used.get(a.id) ?? 0))[0] ?? null;
}

export function ThemeGallery({ dashboards, go }: { dashboards: DashboardSummary[]; go: (path: string) => void }) {
  const { library, error, refresh, setLibrary } = useThemes();
  const [rooms, setRooms] = useState<RoomInfo[]>([]);
  const [device, setDevice] = useState<DeviceKind>('tablet');
  const [stage, setStage] = useState<Stage>('day');
  const [boardId, setBoardId] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<Feedback>(null);
  const house = useHouseStatus();
  const screens = useMemo(() => themeTargets(house?.screens ?? []), [house]);

  useEffect(() => {
    api.listRooms().then(({ rooms: list }) => setRooms(list)).catch(() => undefined);
  }, []);

  const boards = dashboards.filter((board) => isWindowBoard(board) && board.published);
  const board = boards.find((entry) => entry.id === boardId) ?? previewBoard(dashboards, rooms);

  if (!library) {
    return error ? <Status status={{ tone: 'error', message: error }} /> : <p className="hda-empty">Loading the themes…</p>;
  }
  const { themes, assignments } = library;
  const changed = (next: ThemeAssignments) => setLibrary({ themes, assignments: next });
  const fail = (cause: unknown) => setFeedback({ tone: 'error', message: (cause as ApiError).message || 'That did not work.' });

  /** How many screens wear each theme, whether their own, their room's or the house's. */
  const wearers = new Map<string, number>();
  for (const screen of screens) {
    const { theme } = wornBy(assignments, screen.id, screen.room_id);
    wearers.set(theme, (wearers.get(theme) ?? 0) + 1);
  }

  return (
    <div className="hda-themes">
      <div className="flex flex-wrap items-end justify-between gap-sm">
        <p className="hda-themes__intro">
          How screens look. Every screen wears the house theme unless you choose another for its room or for it.
        </p>
        <Button size="sm" onClick={() => go('gallery')}>{t('admin.themes.gallery')}</Button>
      </div>

      <WhoWears assignments={assignments} themes={themes} rooms={rooms} screens={screens} onChanged={changed} onError={fail} />

      <div className="hda-themes__bar" role="group" aria-label="Show every theme">
        <Segmented label="Device" value={device} onChange={setDevice} options={DEVICES} />
        <StageStrip value={stage} onChange={setStage} label="Stage" resting />
        {boards.length > 1 ? (
          <Select
            className="hda-themes__board"
            aria-label="Board shown in the previews"
            value={board?.id ?? ''}
            onChange={(event) => setBoardId(event.target.value)}
          >
            {boards.map((entry) => <option key={entry.id} value={entry.id}>{t('admin.themes.showing', { name: entry.name })}</option>)}
          </Select>
        ) : null}
      </div>
      {!board ? <NoBoardNote /> : null}
      {feedback ? <Status status={feedback} /> : null}

      <LiveSlots>
      <ul className="hda-themes__grid">
        {themes.map((theme) => (
          <ThemeCard
            key={theme.id}
            theme={theme}
            themes={themes}
            boardId={board?.id ?? null}
            boardName={board?.name ?? null}
            device={device}
            stage={stage}
            isHouse={assignments.house === theme.id}
            wearers={wearers.get(theme.id) ?? 0}
            rooms={rooms}
            screens={screens}
            assignments={assignments}
            onChanged={changed}
            onError={fail}
            onFeedback={setFeedback}
            onLibraryChanged={refresh}
            go={go}
          />
        ))}
      </ul>
      </LiveSlots>
    </div>
  );
}

/** Who wears what: the house, then each room and screen with a theme of its own. */
function WhoWears({ assignments, themes, rooms, screens, onChanged, onError }: {
  assignments: ThemeAssignments;
  themes: ThemeSummary[];
  rooms: RoomInfo[];
  screens: Array<{ id: string; name: string }>;
  onChanged: (next: ThemeAssignments) => void;
  onError: (cause: unknown) => void;
}) {
  const name = (id: string | null | undefined) => (id ? themeName(themes, id) : null);
  const back = async (scope: 'house' | 'room' | 'screen', target: string | null) => {
    try {
      onChanged(await api.revertThemeAssignment(scope, target));
    } catch (cause) {
      onError(cause);
    }
  };
  const follow = async (scope: 'room' | 'screen', target: string, label: string) => {
    try {
      await applyTheme({ scope, target, theme: null, onChanged, said: `${label} follows ${scope === 'room' ? 'the house' : 'its room or the house'} again.` });
    } catch (cause) {
      onError(cause);
    }
  };
  const rows: Array<{ key: string; who: string; theme: string; scope: 'house' | 'room' | 'screen'; target: string | null }> = [
    { key: 'house', who: 'The house', theme: assignments.house, scope: 'house', target: null },
    ...Object.entries(assignments.rooms).map(([room, theme]) => ({
      key: `room-${room}`, who: rooms.find((entry) => entry.id === room)?.name ?? 'A room', theme, scope: 'room' as const, target: room,
    })),
    ...Object.entries(assignments.screens).map(([screen, theme]) => ({
      key: `screen-${screen}`, who: screens.find((entry) => entry.id === screen)?.name ?? 'A screen', theme, scope: 'screen' as const, target: screen,
    })),
  ];
  return (
    <section className="hda-wears" aria-labelledby="hda-wears-title">
      <h2 className="hda-h3" id="hda-wears-title">Who wears what</h2>
      <ul className="hda-wears__list">
        {rows.map((row) => {
          const undo = revertible(assignments, row.scope, row.target);
          const previous = undo ? (undo.previous ? name(undo.previous) : row.scope === 'room' ? 'the house theme' : 'the room or house theme') : null;
          return (
            <li key={row.key} className="hda-wears__row">
              <span className="hda-wears__who">{row.who}</span>
              <span className="hda-wears__theme">{name(row.theme)}</span>
              <span className="hda-wears__actions">
                {undo ? (
                  <Button size="tiny" variant="quiet" onClick={() => void back(row.scope, row.target)}>
                    {t('admin.themes.backTo', { theme: previous })}
                  </Button>
                ) : null}
                {row.scope !== 'house' ? (
                  <Button size="tiny" variant="quiet" onClick={() => void follow(row.scope as 'room' | 'screen', row.target!, row.who)}>
                    {row.scope === 'room' ? 'Follow the house' : 'Follow its room'}
                  </Button>
                ) : null}
              </span>
            </li>
          );
        })}
      </ul>
      {rows.length === 1 ? (
        <p className="hda-field__hint">No room or screen has a theme of its own. Use one for a room or a screen from its card below.</p>
      ) : null}
    </section>
  );
}

function ThemeCard({
  theme, themes, boardId, boardName, device, stage, isHouse, wearers, rooms, screens, assignments,
  onChanged, onError, onFeedback, onLibraryChanged, go,
}: {
  theme: ThemeSummary;
  themes: ThemeSummary[];
  boardId: string | null;
  boardName: string | null;
  device: DeviceKind;
  stage: Stage;
  isHouse: boolean;
  wearers: number;
  rooms: RoomInfo[];
  screens: ThemeTarget[];
  assignments: ThemeAssignments;
  onChanged: (next: ThemeAssignments) => void;
  onError: (cause: unknown) => void;
  onFeedback: (feedback: Feedback) => void;
  onLibraryChanged: () => Promise<void>;
  go: (path: string) => void;
}) {
  const [picking, setPicking] = useState<'room' | 'screen' | null>(null);
  const [target, setTarget] = useState('');
  const [busy, setBusy] = useState(false);
  const titleId = `hda-theme-${theme.id}`;
  const original = theme.from ? themeName(themes, theme.from) : null;

  const useFor = async (scope: 'house' | 'room' | 'screen', where: string | null, whereName: string) => {
    setBusy(true);
    try {
      const previous = scope === 'house' ? themeName(themes, assignments.house) : null;
      await applyTheme({
        scope, target: where, theme: theme.id, onChanged,
        said: scope === 'house'
          ? `${theme.name} is the house theme now${previous ? `, instead of ${previous}` : ''}. Screens reload to wear it.`
          : `${whereName} wears ${theme.name} now.`,
      });
      onFeedback(null);
      setPicking(null);
    } catch (cause) {
      onError(cause);
    } finally {
      setBusy(false);
    }
  };

  const customise = async () => {
    setBusy(true);
    try {
      const made = await api.forkTheme(theme.id);
      await onLibraryChanged();
      go(`themes/edit/${made.theme.id}`);
    } catch (cause) {
      onError(cause);
      setBusy(false);
    }
  };

  const revertToOriginal = async () => {
    if (!(await confirmDialog({
      title: `Put ${theme.name} back to ${original}?`,
      body: `Every change you made to it is undone, and it matches ${original} as it is now. Screens wearing it reload.`,
      action: 'Revert to original',
    }))) return;
    try {
      await api.revertThemeToOriginal(theme.id);
      await onLibraryChanged();
      onFeedback({ tone: 'ok', message: `${theme.name} matches ${original} again.` });
    } catch (cause) {
      onError(cause);
    }
  };

  const remove = async () => {
    if (!(await confirmDialog({
      title: `Delete ${theme.name}?`,
      body: 'It cannot be put back. The shipped themes stay.',
      action: 'Delete theme',
    }))) return;
    try {
      await api.deleteTheme(theme.id);
      await onLibraryChanged();
      onFeedback({ tone: 'ok', message: `Deleted ${theme.name}.` });
    } catch (cause) {
      onError(cause);
    }
  };

  const choices = picking === 'room' ? rooms.map((room) => ({ id: room.id, name: room.name })) : screens;
  // At most a few frames run the real runtime at once (each is a whole board): the
  // others, out of sight or past the limit, show the theme's colors until their turn.
  const { ref: stageRef, live } = useLiveSlot<HTMLDivElement>();

  return (
    <li className="hda-theme" aria-labelledby={titleId}>
      <div className="hda-theme__stage" data-device={device} data-live={live ? 'true' : 'false'} ref={stageRef}>
        {boardId && live ? (
          <DevicePreview
            boardId={boardId}
            kind={device}
            stage={stage}
            theme={theme.id}
            title={`${theme.name} on ${boardName ?? 'the board'}`}
          />
        ) : (
          <Swatches theme={theme} stage={stage} />
        )}
      </div>
      <div className="hda-theme__body">
        <h3 className="hda-theme__name" id={titleId}>{theme.name}</h3>
        <p className="hda-theme__line">{theme.notes.line || theme.description}</p>
        <p className="hda-theme__chips">
          {isHouse ? <Chip tone="accent">House theme</Chip> : null}
          <Chip tone="plain">{wearers === 0 ? 'No screens' : wearers === 1 ? '1 screen' : `${wearers} screens`}</Chip>
          {theme.shipped ? <Chip tone="plain">Built in</Chip> : <Chip tone="plain">{original ? `Based on ${original}` : 'Yours'}</Chip>}
        </p>
        <div className="hda-theme__actions">
          {theme.shipped ? (
            <Button size="sm" onClick={() => void customise()} disabled={busy}>Customize</Button>
          ) : (
            <Button size="sm" onClick={() => go(`themes/edit/${theme.id}`)}>Edit</Button>
          )}
          {!isHouse ? (
            <Button size="sm" onClick={() => void useFor('house', null, 'The house')} disabled={busy}>Use for the house</Button>
          ) : null}
          <span className="hda-theme__more">
            <RowMenu
              name={theme.name}
              actions={[
                { label: 'Use for a room…', onSelect: () => { setPicking('room'); setTarget(''); }, disabled: rooms.length === 0 },
                { label: 'Use for a screen…', onSelect: () => { setPicking('screen'); setTarget(''); }, disabled: screens.length === 0 },
                ...(theme.shipped
                  ? [{ label: 'Look closer', onSelect: () => go(`themes/edit/${theme.id}`) }]
                  : [
                      ...(original ? [
                        { label: 'Compare with original', onSelect: () => go(`themes/edit/${theme.id}/compare`) },
                        { label: 'Revert to original', onSelect: () => void revertToOriginal() },
                      ] : []),
                      { label: t('admin.share.theme.menu'), onSelect: () => go(`templates/share/theme/${theme.id}`) },
                      { label: 'Delete', onSelect: () => void remove(), danger: true },
                    ]),
              ]}
            />
          </span>
        </div>
        {picking ? (
          <form
            className="hda-theme__pick"
            onSubmit={(event) => {
              event.preventDefault();
              const chosen = choices.find((entry) => entry.id === target);
              if (chosen) void useFor(picking, chosen.id, chosen.name);
            }}
          >
            <Select aria-label={`${picking === 'room' ? 'Room' : 'Screen'} to wear ${theme.name}`} value={target} onChange={(event) => setTarget(event.target.value)}>
              <option value="" disabled>{picking === 'room' ? 'Choose a room' : 'Choose a screen'}</option>
              {picking === 'screen' && screens.some((entry) => entry.kind === 'tv') && screens.some((entry) => entry.kind === 'panel') ? (
                <>
                  <optgroup label="Wall screens">
                    {screens.filter((entry) => entry.kind === 'panel').map((entry) => <option key={entry.id} value={entry.id}>{entry.name}</option>)}
                  </optgroup>
                  <optgroup label="TVs">
                    {screens.filter((entry) => entry.kind === 'tv').map((entry) => <option key={entry.id} value={entry.id}>{entry.name}</option>)}
                  </optgroup>
                </>
              ) : choices.map((entry) => <option key={entry.id} value={entry.id}>{entry.name}</option>)}
            </Select>
            <Button size="sm" variant="primary" type="submit" disabled={!target || busy}>Use</Button>
            <Button size="sm" variant="quiet" onClick={() => setPicking(null)}>Cancel</Button>
          </form>
        ) : null}
      </div>
    </li>
  );
}

/** No board to draw yet: the theme's own colors at that stage, honestly a swatch. */
function Swatches({ theme, stage }: { theme: ThemeSummary; stage: Stage }) {
  const swatch = theme.swatch[stage];
  return (
    <div className="hda-theme__swatch" style={{ background: swatch.paper }} aria-hidden="true">
      <span style={{ background: swatch.card, color: swatch.ink }}>Aa</span>
      <i style={{ background: swatch.accent }} />
    </div>
  );
}

function NoBoardNote() {
  return <Note>Publish a board to see the themes on the house’s own screens.</Note>;
}
