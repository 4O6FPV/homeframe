/**
 * A screen's page (ADMIN-UX-PLAN §6.3, §9.1, the approved comp 03): every
 * wall, tablet and browser screen has one, at #/screens/panel/<id>[/<tab>].
 *
 * The anatomy is the object page's: back to Screens, the name (rename in
 * place), its status word, Identify and the rest in a menu; what kind of
 * screen it is in one line; three tabs. On the right, the signature move: the
 * device frame with what it shows, a stage strip, and the apply line that
 * says when the screen took a change.
 *
 * - Overview: room, what it shows (inherited from the room unless it picks
 *   its own), its theme (the same, then the house's), when it rests, and
 *   night and waking. The preview wears the theme the screen wears. Then its
 *   Frame section (FrameSettings.tsx): a Frame's form owns what it shows,
 *   when it rests and its night, so those give way to it.
 * - Device: setting the device up again, and its console (the screen, its
 *   battery, voice, camera; what the device reports).
 * - Diagnostics: its id and numbers, its token, and Remove.
 *
 * This page replaces the Screens list's drawers: the list only links here.
 */

import { showUndo } from '../ui/UndoToast';
import { ArrowLeft, Locate, Pencil } from 'lucide-react';
import { lazy, Suspense, useCallback, useEffect, useRef, useState, type ReactNode } from 'react';

import { api, ApiError, type AccountInfo, type DashboardSummary, type PanelInfo, type RoomInfo, type TextSize } from '../../api';
import { isWindowBoard } from '../../lib/boards';
import { KIND_WORDS, screenOf, statusLine, useHouseStatus, useRefreshHouseStatus } from '../../lib/houseStatus';
import { capitalise } from '../../lib/utils';
import { useAction } from '../action';
import { PanelConsole } from '../PanelConsole';
import { ScreenPolicyEditor } from '../Panels';
import { PiSetup } from '../PiSetup';
import { RowMenu } from '../RowMenu';
import { ScreenSoftwareLine } from '../ScreenSoftware';
import { TabletSetup } from '../TabletSetup';
import { TokenReveal, type Issued } from '../TokenReveal';
import { ApplyStatus, useApply } from '../ui/ApplyStatus';
import { Button, Id, Input, Segmented, Select, Status, StatusWord } from '../ui/ad';
import { confirmDialog } from '../ui/confirm';
import { DevicePreview, StageStrip, type DeviceKind, type Stage } from '../ui/DevicePreview';
import { t } from '../../../src/core/i18n.js';
import { isolate } from '../../../src/core/format.js';
import { ThemePick } from '../themes/ThemePick';
import { HelpLink } from '../help/HelpSheet';
import { RungStrip, rungsFor, since } from '../PanelHealth';
import { KIOSK_APP_HELP, kioskAppName, kioskKindLine } from '../../lib/kiosk';
import { HandledByApp, RestBrightnessNote, RestTablet, SatelliteRemote, isRestTablet } from './AdoptedExtras';
import { useThemes, wornBy } from '../themes/useThemes';
import { BasicFaceNote } from './BasicFaceNote';
import { DeviceHealth } from './DeviceHealth';
import { IgnoreTouch } from './IgnoreTouch';
import { OwnDevice } from './OwnDevice';
import { NowPlayingRow } from './NowPlayingRow';
import { SoundInRoomsRow } from './SoundInRoomsRow';
import { WallWatch } from './WallWatch';
import { languageLabel, ScreenLanguage, useHouseLanguage } from '../ScreenLanguage';
import { FrameSection } from './FrameSettings';
import { PhotosFromRow } from './PhotosFrom';
import { ShowPhotoNow } from './ShowPhotoNow';

/** A wall's microphone, speaker and camera (#232): fetched when its Device tab opens. */
const ScreenSound = lazy(() => import('./ScreenSound'));
/** Look inside a screen (#235): its device report and remote access, fetched the same way. */
const ScreenSupport = lazy(() => import('./ScreenSupport'));

/** The built-in board every Frame shows (backend models/frame.py FRAME_BOARD_ID). */
const FRAME_BOARD = 'frame';
import { RotationRow } from './RotationRow';
import { StayOpenRow } from './StayOpen';
import { ScreenNowRow } from './ScreenNow';
import { ScreenAudio } from './ScreenAudio';

type Tab = '' | 'device' | 'audio' | 'diagnostics';
const TABS: Array<{ value: Tab; label: string }> = [
  { value: '', label: 'Overview' },
  { value: 'device', label: 'Device' },
  { value: 'audio', label: 'Audio' },
  { value: 'diagnostics', label: 'Diagnostics' },
];

type Feedback = { tone: 'ok' | 'error' | 'busy'; message: string } | null;
type Undo = { label?: string; onUndo: () => void } | null;

export function ScreenPage({ id, tab = '', dashboards, go }: {
  id: string;
  tab?: string;
  dashboards: DashboardSummary[];
  /** Move within Screens: '' is the list, `panel/<id>/<tab>` a tab here. */
  go: (path: string) => void;
}) {
  const [panel, setPanelState] = useState<PanelInfo | null>(null);
  // The record as the server last returned it: a save (and its Undo, made in
  // an earlier render) must send the revision the server has now, or it is
  // refused as changed elsewhere.
  const latest = useRef<PanelInfo | null>(null);
  const setPanel = useCallback((next: PanelInfo) => { latest.current = next; setPanelState(next); }, []);
  const [missing, setMissing] = useState<string | null>(null);
  const [rooms, setRooms] = useState<RoomInfo[]>([]);
  const [stage, setStage] = useState<Stage>('day');
  const [feedback, setFeedback] = useState<Feedback>(null);
  const [undo, setUndo] = useState<Undo>(null);
  const house = useHouseStatus();
  const refreshHouse = useRefreshHouseStatus();
  const screen = screenOf(house, 'panel', id);
  const { line, sent } = useApply(id, panel?.name ?? 'the screen');
  const { library, setLibrary } = useThemes();

  const load = useCallback(async () => {
    try {
      setPanel(await api.getPanel(id));
      setMissing(null);
    } catch (cause) {
      setMissing((cause as ApiError).status === 404 ? 'There is no screen here. It may have been removed.' : (cause as Error).message);
    }
  }, [id, setPanel]);
  useEffect(() => {
    void load();
    api.listRooms().then(({ rooms: list }) => setRooms(list)).catch(() => undefined);
  }, [load]);

  if (missing) {
    return (
      <div className="hda-object">
        <a className="hda-back" href="#/screens"><ArrowLeft className="hda-flip-rtl" aria-hidden="true" />Screens</a>
        <Status status={{ tone: 'error', message: missing }} />
      </div>
    );
  }
  if (!panel) return <p className="hda-empty" data-nothing-to-do="">Loading the screen…</p>;

  const roomOf = (roomId: string | null | undefined) => rooms.find((room) => room.id === roomId);
  const boardName = (boardId: string | null | undefined) => dashboards.find((board) => board.id === boardId)?.name ?? null;
  const roomBoard = roomOf(panel.room_id)?.board_id ?? null;
  const shownBoard = panel.frame ? FRAME_BOARD : panel.dashboard_id ?? roomBoard;
  const kind: DeviceKind = screen?.kind === 'phone' || (!screen && panel.form === 'phone') ? 'phone'
    : panel.kind === 'fully' || panel.platform === 'android' || panel.platform === 'ios' || (panel.kind === 'kiosk' && panel.kiosk_app !== 'touchkio')
      ? 'tablet' : (screen?.kind as DeviceKind | undefined) ?? 'wall';
  const viewport = panel.browser_report?.viewport;
  const kindLine = [
    panel.kind === 'fully' ? 'Tablet (Fully Kiosk)'
      : panel.kind === 'kiosk' ? kioskKindLine(panel)
        : KIND_WORDS[screen?.kind ?? (kind === 'tablet' || kind === 'phone' ? kind : 'wall')],
    viewport?.w && viewport?.h ? `${viewport.w} × ${viewport.h}` : null,
  ].filter(Boolean).join(', ');

  /** One save model for a setting: save at once, say so, offer Undo, then the apply line. */
  async function save(patch: Partial<PanelInfo>, said: (next: PanelInfo) => string, before: Partial<PanelInfo>, expectBoard?: string | null) {
    const current = latest.current;
    if (!current) return;
    setFeedback({ tone: 'busy', message: 'Saving…' });
    try {
      const next = await api.updatePanel(current.id, patch, current.revision);
      setPanel(next);
      refreshHouse();
      setFeedback({ tone: 'ok', message: said(next) });
      setUndo({
        onUndo: () => {
          setUndo(null);
          void save(before, () => 'Undone.', patch, before.dashboard_id ?? null);
        },
      });
      sent(expectBoard);
    } catch (cause) {
      setUndo(null);
      setFeedback({ tone: 'error', message: (cause as ApiError).message });
    }
  }

  const tabNow = (TABS.some((entry) => entry.value === tab) ? tab : '') as Tab;
  const worn = library ? wornBy(library.assignments, panel.id, panel.room_id ?? null) : null;
  const themeRow = library ? (
    <div className="hda-frow">
      <label className="hda-frow__label" htmlFor="screen-theme">Theme</label>
      <div className="hda-frow__control">
        <ThemePick
          id="screen-theme"
          scope="screen"
          target={panel.id}
          name={panel.name}
          roomId={panel.room_id ?? null}
          themes={library.themes}
          assignments={library.assignments}
          onChanged={(next) => { setLibrary({ ...library, assignments: next }); sent(); }}
          onError={(message) => setFeedback({ tone: 'error', message })}
        />
      </div>
    </div>
  ) : null;
  const previewTitle = `${panel.name}, showing ${panel.frame ? 'its photos' : boardName(shownBoard) ?? 'nothing yet'}`;

  return (
    <div className="hda-object">
      <a className="hda-back" href="#/screens" onClick={(event) => { if (event.metaKey || event.ctrlKey) return; event.preventDefault(); go(''); }}>
        <ArrowLeft className="hda-flip-rtl" aria-hidden="true" />Screens
      </a>
      <ObjectHead panel={panel} word={screen?.status.word} tone={screen?.status.tone} detail={screen ? statusLine(screen, Date.now()) : ''}
        onRenamed={(next, before) => {
          setPanel(next);
          refreshHouse();
          setFeedback({ tone: 'ok', message: `Renamed to ${next.name}.` });
          setUndo({ onUndo: () => { setUndo(null); void save({ name: before }, (p) => `Renamed back to ${p.name}.`, { name: next.name }); } });
        }}
        onError={(message) => setFeedback({ tone: 'error', message })}
        onIdentified={(message) => setFeedback({ tone: 'ok', message })}
        onRemoved={() => { refreshHouse(); go(''); }}
      />
      <p className="hda-object__kind">{kindLine}</p>
      <BasicFaceNote report={panel.basic_face} />

      <nav className="hda-pagetabs" aria-label={`${isolate(panel.name)} pages`}>
        {TABS.map((entry) => (
          <a
            key={entry.value || 'overview'}
            href={`#/screens/panel/${encodeURIComponent(panel.id)}${entry.value ? `/${entry.value}` : ''}`}
            aria-current={tabNow === entry.value ? 'page' : undefined}
            onClick={(event) => {
              if (event.metaKey || event.ctrlKey) return;
              event.preventDefault();
              go(`panel/${panel.id}${entry.value ? `/${entry.value}` : ''}`);
            }}
          >
            {entry.label}
          </a>
        ))}
      </nav>

      <div className="hda-split">
        <div className="hda-split__main">
          <Status status={feedback} undo={feedback?.tone === 'ok' ? undo : null} />
          {tabNow === '' ? (
            <Overview
              panel={panel}
              rooms={rooms}
              dashboards={dashboards}
              boardName={boardName}
              roomBoard={roomBoard}
              themeRow={themeRow}
              onSave={save}
              onReload={() => { void load(); sent(); }}
              onPolicySaved={() => { void load(); sent(); }}
              onFrameChanged={(next, said) => {
                setPanel(next);
                refreshHouse();
                setUndo(null);
                if (said) setFeedback({ tone: 'ok', message: said });
                sent(next.frame ? FRAME_BOARD : undefined);
              }}
            />
          ) : tabNow === 'device' ? (
            <DeviceTab panel={panel} onChanged={() => void load()} />
          ) : tabNow === 'audio' ? (
            <ScreenAudio panel={panel} />
          ) : (
            <Diagnostics panel={panel} onChanged={() => void load()} />
          )}
        </div>
        <aside className="hda-split__aside" aria-label="Preview">
          <DevicePreview
            boardId={shownBoard}
            kind={kind}
            width={viewport?.w ?? undefined}
            height={viewport?.h ?? undefined}
            stage={stage}
            title={previewTitle}
            state={screen?.status.state === 'offline' ? 'offline' : undefined}
            theme={worn?.theme}
          />
          <StageStrip value={stage} onChange={setStage} label="Show it at" resting={Boolean(worn)} />
          <ApplyStatus line={line} />
        </aside>
      </div>
    </div>
  );
}

function ObjectHead({ panel, word, tone, detail, onRenamed, onError, onIdentified, onRemoved }: {
  panel: PanelInfo;
  word?: string;
  tone?: 'ok' | 'idle' | 'warn' | 'alert';
  detail: string;
  onRenamed: (next: PanelInfo, before: string) => void;
  onError: (message: string) => void;
  onIdentified: (message: string) => void;
  onRemoved: () => void;
}) {
  const [renaming, setRenaming] = useState(false);
  const [draft, setDraft] = useState(panel.name);
  const [identifying, setIdentifying] = useState(false);

  async function rename() {
    const name = draft.trim();
    setRenaming(false);
    if (!name || name === panel.name) { setDraft(panel.name); return; }
    try {
      onRenamed(await api.updatePanel(panel.id, { name }, panel.revision), panel.name);
    } catch (cause) {
      setDraft(panel.name);
      onError((cause as ApiError).message);
    }
  }

  async function identify() {
    setIdentifying(true);
    try {
      const { delivered } = await api.identifyPanel(panel.id);
      onIdentified(delivered
        ? `${panel.name} is showing its name now.`
        : `${panel.name} is not connected right now, so it cannot show its name.`);
    } catch (cause) {
      onError((cause as ApiError).message);
    } finally {
      setIdentifying(false);
    }
  }

  return (
    <header className="hda-objhead">
      {renaming ? (
        <Input
          autoFocus
          className="hda-objhead__rename"
          aria-label={`Name of ${isolate(panel.name)}`}
          value={draft}
          maxLength={64}
          onChange={(event) => setDraft(event.target.value)}
          onBlur={() => void rename()}
          onKeyDown={(event) => {
            if (event.key === 'Enter') event.currentTarget.blur();
            if (event.key === 'Escape') { setDraft(panel.name); setRenaming(false); }
          }}
        />
      ) : (
        <h1 className="hda-h1 hda-objhead__name">
          <bdi>{panel.name}</bdi>
          <Button variant="quiet" icon aria-label={`Rename ${isolate(panel.name)}`} onClick={() => { setDraft(panel.name); setRenaming(true); }}>
            <Pencil aria-hidden="true" />
          </Button>
        </h1>
      )}
      {word ? (
        <span className="hda-objhead__status">
          <StatusWord tone={tone ?? 'idle'}>{word}</StatusWord>
          {detail ? <small>{detail}</small> : null}
        </span>
      ) : null}
      <div className="hda-objhead__actions">
        <Button state={identifying ? 'loading' : 'idle'} onClick={() => void identify()}>
          <Locate aria-hidden="true" />{identifying ? 'Asking…' : 'Identify'}
        </Button>
        <RowMenu
          name={panel.name}
          actions={[
            { label: 'Rename', onSelect: () => { setDraft(panel.name); setRenaming(true); } },
            {
              label: t('admin.screen.reload.action'),
              onSelect: async () => {
                try {
                  const { delivered } = await api.reloadPanel(panel.id);
                  onIdentified(t(delivered ? 'admin.screen.reload.done' : 'admin.screen.reload.offline', { name: panel.name }));
                } catch (cause) {
                  onError((cause as ApiError).message);
                }
              },
            },
            {
              label: `Remove ${panel.name}`,
              danger: true,
              onSelect: async () => {
                if (!(await confirmDialog({
                  title: `Remove ${panel.name}?`,
                  body: 'Its key stops working and it shows the pairing code. Its Home Assistant device goes too. '
                    + 'The device itself is not touched. Its settings can be put back for 7 days under Settings → Activity; '
                    + 'it then pairs again.',
                  action: 'Remove screen',
                }))) return;
                try {
                  const { undo } = await api.deletePanel(panel.id);
                  onRemoved();
                  showUndo(`Removed the screen “${panel.name}”.`, undo);
                } catch (cause) {
                  onError((cause as ApiError).message);
                }
              },
            },
          ]}
        />
      </div>
    </header>
  );
}

const TEXT_SIZES: Array<{ value: TextSize; label: string }> = [
  { value: 'standard', label: 'Standard' },
  { value: 'large', label: 'Large' },
  { value: 'larger', label: 'Larger' },
];
const TEXT_SIZE_SAID: Record<TextSize, string> = {
  standard: 'its standard text', large: 'large text', larger: 'larger text',
};

/** Going back home after a quiet spell (runtime/home-return.js): the server's default and the choices, in seconds. */
const HOME_AFTER_DEFAULT_S = 120;
const HOME_AFTER_CHOICES_S = [0, 60, 120, 300, 900];

/** The choices, with a value set some other way (the API) kept as it is. */
function homeChoices(current: number | undefined): number[] {
  const value = current ?? HOME_AFTER_DEFAULT_S;
  return HOME_AFTER_CHOICES_S.includes(value) ? HOME_AFTER_CHOICES_S : [...HOME_AFTER_CHOICES_S, value].sort((a, b) => a - b);
}

function homeChoiceWord(seconds: number): string {
  return seconds ? t('admin.screen.home.after', { minutes: Math.round((seconds / 60) * 10) / 10 }) : t('admin.screen.home.never');
}

/**
 * What the Homeframe app is for (#90): a screen for a room, or one person's
 * own app (their board, opened on demand, no kiosk, camera or microphone).
 * The app hears the change at once and opens the other way; nothing pairs again.
 */
function UseRow({ panel, onSave }: {
  panel: PanelInfo;
  onSave: (patch: Partial<PanelInfo>, said: (next: PanelInfo) => string, before: Partial<PanelInfo>) => Promise<void>;
}) {
  const [accounts, setAccounts] = useState<AccountInfo[]>([]);
  useEffect(() => {
    void Promise.resolve(api.listUsers()).then(({ users }) => setAccounts(users)).catch(() => undefined);
  }, []);
  const value = panel.use === 'personal' && panel.user_id ? `personal:${panel.user_id}` : 'room';
  const nameOf = (id: string | null | undefined) => accounts.find((account) => account.id === id)?.name ?? id ?? '';
  return (
    <div className="hda-frow">
      <label className="hda-frow__label" htmlFor="screen-use">{t('admin.personal.screen.label')}</label>
      <div className="hda-frow__control">
        <Select
          id="screen-use"
          value={value}
          onChange={(event) => {
            const picked = event.target.value;
            const patch: Partial<PanelInfo> = picked === 'room'
              ? { use: 'room' }
              : { use: 'personal', user_id: picked.slice('personal:'.length) };
            void onSave(
              patch,
              (next) => (next.use === 'personal'
                ? t('admin.personal.screen.nowPersonal', { name: next.name, owner: nameOf(next.user_id) })
                : t('admin.personal.screen.nowRoom', { name: next.name })),
              { use: panel.use ?? 'room', user_id: panel.user_id ?? null },
            );
          }}
        >
          <option value="room">{t('admin.personal.use.room')}</option>
          {/* Someone kept from before, even before the accounts load. */}
          {panel.user_id && !accounts.some((account) => account.id === panel.user_id)
            ? <option value={`personal:${panel.user_id}`}>{t('admin.personal.screen.own', { name: panel.user_id })}</option>
            : null}
          {accounts.map((account) => (
            <option key={account.id} value={`personal:${account.id}`}>{t('admin.personal.screen.own', { name: account.name })}</option>
          ))}
        </Select>
        <p className="hda-frow__from">
          {panel.use === 'personal'
            ? t('admin.personal.screen.personalHint')
            : t('admin.personal.use.roomHint')}
        </p>
      </div>
    </div>
  );
}

function Overview({ panel, rooms, dashboards, boardName, roomBoard, themeRow, onSave, onReload, onPolicySaved, onFrameChanged }: {
  panel: PanelInfo;
  /** The screen's theme picker, under what it shows. */
  themeRow?: ReactNode;
  rooms: RoomInfo[];
  dashboards: DashboardSummary[];
  boardName: (id: string | null | undefined) => string | null;
  roomBoard: string | null;
  onSave: (patch: Partial<PanelInfo>, said: (next: PanelInfo) => string, before: Partial<PanelInfo>, expectBoard?: string | null) => Promise<void>;
  /** A setting saved through its own endpoint (a tablet's orientation): load the screen again. */
  onReload: () => void;
  onPolicySaved: () => void;
  onFrameChanged: (next: PanelInfo, said?: string) => void;
}) {
  const windowBoards = dashboards.filter(isWindowBoard);
  const house = useHouseLanguage();
  const retired = panel.dashboard_id && !windowBoards.some((board) => board.id === panel.dashboard_id) ? panel.dashboard_id : null;
  const roomName = (id: string | null | undefined) => rooms.find((room) => room.id === id)?.name ?? null;
  const boardOfRoom = (id: string | null | undefined) => rooms.find((room) => room.id === id)?.board_id ?? null;

  const personal = panel.use === 'personal';

  return (
    <>
      <div className="hda-form" role="group" aria-label={`${isolate(panel.name)} settings`}>
        {/* First: whether it is on, and a person's "on" holding the night (#104). */}
        <ScreenNowRow panel={panel} />
        {(panel.platform === 'android' || panel.platform === 'ios') && !panel.frame ? <UseRow panel={panel} onSave={onSave} /> : null}
        {personal ? null : <div className="hda-frow">
          <label className="hda-frow__label" htmlFor="screen-room">Room</label>
          <div className="hda-frow__control">
            <Select
              id="screen-room"
              value={panel.room_id ?? ''}
              onChange={(event) => {
                const room = event.target.value || null;
                void onSave(
                  { room_id: room },
                  (next) => {
                    const where = roomName(next.room_id);
                    const shows = boardName(next.dashboard_id ?? boardOfRoom(next.room_id));
                    return where
                      ? `${next.name} is in ${where} now${shows ? ` and shows ${shows}` : ''}.`
                      : `${next.name} is in no room now.`;
                  },
                  { room_id: panel.room_id ?? null },
                  panel.dashboard_id ?? boardOfRoom(room),
                );
              }}
            >
              <option value="">No room</option>
              {rooms.map((room) => <option key={room.id} value={room.id}>{room.name}</option>)}
            </Select>
          </div>
        </div>}

        {personal ? null : panel.frame ? (
          <div className="hda-frow">
            <span className="hda-frow__label">Shows</span>
            <div className="hda-frow__control">
              <p className="m-0">{t('admin.frame.shows')}</p>
            </div>
          </div>
        ) : (
          <div className="hda-frow">
            <label className="hda-frow__label" htmlFor="screen-board">Shows</label>
            <div className="hda-frow__control">
              <Select
                id="screen-board"
                value={panel.dashboard_id ?? ''}
                onChange={(event) => {
                  const board = event.target.value || null;
                  void onSave(
                    { dashboard_id: board },
                    (next) => (board
                      ? `${next.name} shows ${boardName(board) ?? 'that board'} now.`
                      : `${next.name} shows its room's board now.`),
                    { dashboard_id: panel.dashboard_id ?? null },
                    board ?? roomBoard,
                  );
                }}
              >
                {/* No board of its own: its room's (rules/presence.py). Offered only
                    when the room has one: the server refuses a screen with nothing. */}
                <option value="" disabled={!roomBoard && !!panel.dashboard_id}>
                  {roomBoard ? `The room's board (${boardName(roomBoard) ?? 'its board'})` : 'Its room has no board'}
                </option>
                {retired ? <option value={retired} disabled>A retired grid board</option> : null}
                {windowBoards.map((board) => (
                  <option key={board.id} value={board.id} disabled={!board.published}>
                    {board.name}{board.published ? '' : ' (not published yet)'}
                  </option>
                ))}
              </Select>
              <p className="hda-frow__from">
                {panel.dashboard_id
                  ? 'Its own pick. Choose the room’s board to follow the room again.'
                  : roomBoard
                    ? 'From the room. Every screen in the room shows it unless it picks another.'
                    : 'Its room has no board yet. Build one under Rooms.'}
                {panel.board?.reason ? ` ${capitalise(panel.board.reason)}.` : ''}
              </p>
            </div>
          </div>
        )}

        {themeRow}

        <div className="hda-frow">
          <span className="hda-frow__label">Text size</span>
          <div className="hda-frow__control">
            <Segmented<TextSize>
              label="Text size"
              value={panel.text_size ?? 'standard'}
              options={TEXT_SIZES}
              onChange={(value) => {
                void onSave(
                  { text_size: value },
                  (next) => `${isolate(next.name)} draws ${TEXT_SIZE_SAID[next.text_size ?? 'standard']} now.`,
                  { text_size: panel.text_size ?? 'standard' },
                );
              }}
            />
            <p className="hda-frow__from">
              Bigger words, the same layout: what no longer fits is left out rather than cut off. A person’s own
              text size (under People) wins on their phone, and a phone follows its own text-size setting too.
            </p>
          </div>
        </div>

        <div className="hda-frow">
          <label className="hda-frow__label" htmlFor="screen-language">{t('admin.screen.language.label')}</label>
          <div className="hda-frow__control">
            <ScreenLanguage
              id="screen-language"
              value={panel.locale}
              house={house}
              onChange={(locale) => {
                void onSave(
                  { locale },
                  (next) => (next.locale
                    ? t('admin.screen.language.saved', { name: next.name, language: languageLabel(next.locale) })
                    : t('admin.screen.language.saved_house', { name: next.name })),
                  { locale: panel.locale ?? null },
                );
              }}
            />
            <p className="hda-frow__from" id="screen-language-hint">{t('admin.screen.language.hint')}</p>
          </div>
        </div>
        <RotationRow panel={panel} onSave={onSave} onChanged={onReload} />
        <div className="hda-frow">
          <label className="hda-frow__label" htmlFor="screen-home">{t('admin.screen.home.label')}</label>
          <div className="hda-frow__control">
            <Select
              id="screen-home"
              value={String(panel.home_after_s ?? HOME_AFTER_DEFAULT_S)}
              onChange={(event) => {
                const seconds = Number(event.target.value);
                void onSave(
                  { home_after_s: seconds },
                  (next) => (next.home_after_s
                    ? t('admin.screen.home.saved.after', { name: next.name, minutes: next.home_after_s / 60 })
                    : t('admin.screen.home.saved.never', { name: next.name })),
                  { home_after_s: panel.home_after_s ?? HOME_AFTER_DEFAULT_S },
                );
              }}
            >
              {homeChoices(panel.home_after_s).map((seconds) => (
                <option key={seconds} value={seconds}>{homeChoiceWord(seconds)}</option>
              ))}
            </Select>
            <p className="hda-frow__from">{t('admin.screen.home.hint')}</p>
          </div>
        </div>

        <StayOpenRow panel={panel} onSave={onSave} />
        {/* Now Playing (#202): a wall's or a tablet's card; a phone has its mini player, a Frame no board. */}
        {personal || panel.frame ? null : <NowPlayingRow panel={panel} onSave={onSave} />}
        {/* Its sound in other rooms (#265): only where the feature is on and the screen can. */}
        <SoundInRoomsRow panel={panel} onSave={onSave} />
        {panel.use === 'personal' ? null : <PhotosFromRow panel={panel} rooms={rooms} onSave={onSave} />}
      </div>

      {/* When it rests (its screensaver), night and waking: one form, saved
          together. A Frame's own form sets these, so it has no second one. */}
      {panel.frame ? null : (
        <>
          <h2 className="hda-h2">When it rests and at night</h2>
          <ScreenPolicyEditor panel={panel} onClose={() => undefined} onSaved={onPolicySaved} />
        </>
      )}
      <FrameSection panel={panel} onChanged={onFrameChanged} />
      {panel.use === 'personal' ? null : <ShowPhotoNow panel={panel} />}
    </>
  );
}

function DeviceTab({ panel, onChanged }: { panel: PanelInfo; onChanged: () => void }) {
  const [installing, setInstalling] = useState(false);
  const fully = (panel.kind ?? 'agent') === 'fully';
  const tablet = panel.platform === 'android';
  if (panel.platform === 'ios') {
    // The iPhone and iPad app (ios-app/, in development): set up on the device itself, so
    // nothing here installs it, and nothing of a Pi's applies (its agent's
    // update, its touchscreen, its sound, video on the screen).
    return (
      <>
        <h2 className="hda-sr-only">Device</h2>
        <p className="m-0 max-w-(--measure) text-sm text-ink-2">{t('admin.screen.iosApp.note', { device: panel.form === 'phone' ? 'iPhone' : 'iPad' })}</p>
        <DeviceHealth panel={panel} />
        <PanelConsole panel={panel} onClose={() => undefined} hideAudio />
      </>
    );
  }
  if (panel.kind === 'kiosk') {
    return (
      <>
        <h2 className="hda-sr-only">Device</h2>
        <AdoptedDevice panel={panel} onChanged={onChanged} />
        <DeviceHealth panel={panel} />
      </>
    );
  }
  return (
    <>
      {/* The tab's own heading, so the sections below (h3) sit under one. */}
      <h2 className="hda-sr-only">Device</h2>
      <div className="hda-row flex-wrap gap-sm">
        <Button onClick={() => setInstalling((open) => !open)} aria-expanded={installing}>
          {fully ? 'Switch to the Homeframe app' : tablet ? 'Set up the app again' : panel.health?.agent_version ? 'Reinstall the agent' : 'Install the agent'}
        </Button>
      </div>
      {!fully && !tablet ? <ScreenSoftwareLine panelId={panel.id} /> : null}
      <DeviceHealth panel={panel} />
      {panel.use === 'personal' ? null : <IgnoreTouch panel={panel} onChanged={onChanged} />}
      {panel.use === 'personal' ? null : <OwnDevice panel={panel} onChanged={onChanged} />}
      {!fully && !tablet && panel.use !== 'personal' ? (
        <Suspense fallback={null}><ScreenSound panel={panel} /></Suspense>
      ) : null}
      {(panel.kind ?? 'agent') === 'agent' && !tablet && panel.use !== 'personal' ? (
        <Suspense fallback={null}><ScreenSupport panel={panel} /></Suspense>
      ) : null}
      {/* Video on the screen itself (#234): a wall's, never a tablet's or a phone's. */}
      {panel.use === 'personal' || fully || tablet ? null : <WallWatch panel={panel} onChanged={onChanged} />}
      {installing ? (
        fully || tablet
          ? <TabletSetup panel={panel} onClose={() => { setInstalling(false); onChanged(); }} />
          : <PiSetup panel={panel} onClose={() => setInstalling(false)} onInstalled={onChanged} />
      ) : null}
      <PanelConsole panel={panel} onClose={() => undefined} hideAudio />
    </>
  );
}

/** A screen run by another kiosk app (#51): which, and the way to the Homeframe app. */
function AdoptedDevice({ panel, onChanged }: { panel: PanelInfo; onChanged?: () => void }) {
  const app = kioskAppName(panel);
  const android = panel.kiosk_app !== 'touchkio';
  return (
    <div className="grid gap-xs">
      <h3 className="hda-h3">{t('admin.kiosk.device.title', { app })}</h3>
      <p className="m-0 max-w-(--measure) text-sm text-ink-2">
        {t('admin.kiosk.device.body', { app })}{' '}
        {android ? t('admin.kiosk.switch.android') : t('admin.kiosk.switch.pi')}{' '}
        {panel.kiosk_app ? (
          <HelpLink article={KIOSK_APP_HELP[panel.kiosk_app]}>{t('admin.kiosk.help', { app })}</HelpLink>
        ) : null}
      </p>
      <RungStrip rungs={rungsFor(panel)} />
      <HandledByApp panel={panel} />
      {panel.kiosk_app === 'kiosk_satellite' ? <SatelliteRemote panel={panel} /> : null}
      {isRestTablet(panel) ? <RestTablet panel={panel} onChanged={onChanged} /> : null}
      <RestBrightnessNote panel={panel} />
    </div>
  );
}

/**
 * The basic view's Home Screen icon on an old iPad (#271, backend
 * panels/home_link.py): paired by its first opening, with a key of its own
 * that ends with the screen's. Shown and signed out here like the screen's token.
 */
function HomeIcon({ panel, onChanged }: { panel: PanelInfo; onChanged: () => void }) {
  const { status, run } = useAction();
  const icon = panel.home_icon;
  if (!icon) return null;
  const opened = since(icon.last_seen);
  return (
    <div data-home-icon="" className="grid gap-sm">
      <p className="hda-object__kind">
        {t('admin.screen.homeIcon.paired', { when: icon.created_at ? new Date(icon.created_at).toLocaleDateString() : '' })}
        {opened ? ` ${t('admin.screen.homeIcon.opened', { ago: opened })}` : ''}
      </p>
      <div className="hda-row flex-wrap gap-sm">
        <Button variant="danger" onClick={async () => {
          if (!(await confirmDialog({
            title: t('admin.screen.homeIcon.confirmTitle', { name: panel.name }),
            body: t('admin.screen.homeIcon.confirmBody'),
            action: t('admin.screen.homeIcon.action'),
          }))) return;
          run(t('admin.screen.homeIcon.busy'), async () => {
            await api.forgetHomeIcon(panel.id);
            onChanged();
            return t('admin.screen.homeIcon.done', { name: panel.name });
          });
        }}>{t('admin.screen.homeIcon.action')}</Button>
      </div>
      <Status status={status} />
    </div>
  );
}

function Diagnostics({ panel, onChanged }: { panel: PanelInfo; onChanged: () => void }) {
  const [issued, setIssued] = useState<Issued | null>(null);
  const { status, run } = useAction();
  const fully = (panel.kind ?? 'agent') === 'fully';
  const fps = panel.health?.fps ?? panel.fps;
  const memory = panel.health?.memory_mb ?? panel.memory_mb;
  return (
    <div data-diagnostics="" className="grid gap-md">
      <dl className="hda-facts">
        <dt>Id</dt><dd><Id>{panel.id}</Id></dd>
        {fully && panel.fully_host ? <><dt>Fully address</dt><dd><Id>{panel.fully_host}</Id></dd></> : null}
        {panel.kind === 'kiosk' && panel.kiosk_ref ? (
          <><dt>{t('admin.kiosk.device.ref', { app: kioskAppName(panel) })}</dt><dd><Id>{panel.kiosk_ref}</Id></dd></>
        ) : null}
        {typeof fps === 'number' ? <><dt>Frames per second</dt><dd>{Math.round(fps)}</dd></> : null}
        {typeof memory === 'number' ? <><dt>Memory</dt><dd>{Math.round(memory)} MB</dd></> : null}
        <dt>{panel.platform === 'android' || panel.platform === 'ios' ? 'App' : 'Agent'}</dt><dd>{panel.health?.agent_version ? <Id>{panel.health.agent_version}</Id> : 'none'}</dd>
      </dl>
      <div className="hda-row flex-wrap gap-sm">
        <Button onClick={async () => {
          if (!(await confirmDialog({
            title: `A new token for ${panel.name}?`,
            body: 'Its current token stops working the moment this succeeds.',
            action: 'Issue new token',
          }))) return;
          run('Issuing…', async () => {
            const result = await api.rotatePanelToken(panel.id);
            setIssued({ id: panel.id, token: result.token, url: result.kiosk_url, note: result.note });
            onChanged();
            return `New token for ${panel.name}. The old one no longer works.`;
          });
        }}>New token</Button>
        {panel.has_token ? (
          <Button variant="danger" onClick={async () => {
            if (!(await confirmDialog({
              title: `Revoke the token for ${panel.name}?`,
              body: 'It loses its sign-in the moment this succeeds and shows its last board until it gets a new token.',
              action: 'Revoke token',
            }))) return;
            run('Revoking…', async () => {
              await api.revokePanelToken(panel.id);
              onChanged();
              return `${panel.name} has no token now. Issue a new one when it should come back.`;
            });
          }}>Revoke token</Button>
        ) : null}
      </div>
      {issued ? <TokenReveal issued={issued} onDone={() => setIssued(null)} /> : null}
      <HomeIcon panel={panel} onChanged={onChanged} />
      <Status status={status} />
    </div>
  );
}
