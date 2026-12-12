/**
 * A window board's own settings — name, profile, theme, the Appearance sheet —
 * and save / publish / history (FR-B-6), with validation and cost telemetry
 * (FR-B-10). A drill-down from Boards that takes the whole page.
 */

import { THEMES, THEME_NAMES } from '../../src/core/theme.js';
import { Appearance } from './Appearance';
import { useCallback, useEffect, useMemo, useState } from 'react';
import { ApiError, api, type BoardProposal, type DashboardValidation, type VersionSummary } from '../api';
import { confirmDialog } from './ui/confirm';
import { Button, Input, Segmented, Select, Status } from './ui/ad';
import { since } from './PanelHealth';
import { DevicePreview, StageStrip, type DeviceKind, type Stage } from './ui/DevicePreview';
import { useUnsavedGuard } from '../hooks/useUnsavedGuard';
import { useEditor } from '../state/useEditor';
import type { Arrange, ArrangeContext, Dashboard, DeviceProfile } from '../types';
import { isolate } from '../../src/core/format.js';
import { t } from '../../src/core/i18n.js';
import { resolveArrange, shapeOf } from '../../src/core/arrange.js';
import { BoardArrange, restoreScope, scopeArranged, type ArrangeScope } from './BoardArrange';
import { BoardCustomTiles } from './tiles/BoardCustomTiles';
import { BoardProposalNote, proposalContent, withProposal, type ProposalContent } from './BoardProposal';

/** Arrange mode's preview shapes (#121): the board's own screen, and the glasses
 *  one board must also fit. Sizes in CSS px, as those screens report them. */
type Shape = 'board' | 'tablet' | 'tv' | 'phone' | 'person' | 'away';
const SHAPES: Record<Exclude<Shape, 'board'>, { kind: DeviceKind; width: number; height: number }> = {
  tablet: { kind: 'tablet', width: 800, height: 1280 },
  tv: { kind: 'tv', width: 1920, height: 1080 },
  phone: { kind: 'phone', width: 412, height: 915 },
  /** A person's phone: the face a signed-in phone draws (pages/window-phone.js), not the wall board at a phone's size. */
  person: { kind: 'phone', width: 412, height: 915 },
  /** The same face while its person is out (#240): the away sections, whatever context the board is set to. */
  away: { kind: 'phone', width: 412, height: 915 },
};
/** What the preview's frame asks of the runtime (runtime/preview-arrange.js): the board's draft, arranged, and for a person's phone its face. */
const previewQuery = (shape: Shape): Record<string, string> => ({
  draft: '1',
  arrange: 'draft',
  ...(shape === 'person' ? { face: 'phone' } : shape === 'away' ? { face: 'phone-away' } : {}),
});


/**
 * The bar: three zones on one row at the small density (34px controls, so a
 * laptop fits them) — identity, how you are looking at the board (the zone that
 * scrolls), and the verbs.
 */
const BAR = 'flex min-h-15 flex-nowrap items-center gap-sm border-b border-rule bg-paper-2 px-lg py-xs max-[1000px]:px-md [&_.hda-btn]:whitespace-nowrap [&_.hda-btn--icon]:w-[34px] [&_.hda-select]:min-h-[34px] [&_.hda-select]:w-auto [&_.hda-select]:max-w-[30ch] [&_.hda-select]:min-w-[9ch] [&_.hda-select]:overflow-hidden [&_.hda-select]:text-ellipsis [&_.hda-select]:whitespace-nowrap [&_.hda-select]:text-sm [&_.hda-segmented]:p-0.5 [&_.hda-segmented>button]:min-h-7 [&_.hda-segmented>button]:px-2.5';

/** The board name's width in `ch`: its own length (and the field's padding), within reason. */
export const nameWidth = (name: string) => Math.max(12, Math.min(40, [...name].length + 4));
const themeLabel = (name: string) => (THEMES as Record<string, { label: string }>)[name]?.label ?? name;
const profileTitle = (profile: DeviceProfile | undefined) =>
  (profile ? t('admin.board.screenSizeTitle', { name: profile.name, width: String(profile.width), height: String(profile.height) }) : 'Screen size');

/** A note in the frame — validate's verdict, the history, what the board is: one line and a list. */
const NOTE = 'mx-lg mt-xs mb-0 max-w-none items-start justify-between max-[1000px]:mx-md';
/** Capped, so a board with forty dead entities cannot push the page off the screen. */
const NOTE_BODY = 'grid max-h-[28vh] min-w-0 flex-[1_1_auto] gap-2xs overflow-auto [&>p]:m-0 [&>p]:flex [&>p]:flex-wrap [&>p]:items-baseline [&>p]:gap-x-sm';
const NOTE_LIST = 'm-0 flex list-none flex-wrap gap-x-md gap-y-2xs p-0 text-sm';

/**
 * A window board's settings: name, profile, theme, the Appearance sheet, and
 * save / publish / history. The window's own tiles, scenes and speakers are
 * picked per room (Rooms & people → Rooms), which publishes through the same path.
 */
export function BoardEditor({
  initial,
  profiles,
  onClose,
  onOpen,
}: {
  initial: Dashboard;
  profiles: DeviceProfile[];
  onClose: () => void;
  /** Open another board in the editor (a copy just made). */
  onOpen?: (id: string) => void;
}) {
  const editor = useEditor(initial);
  // A reload or a closed tab asks; so does "← Boards" (the badge saying
  // "Unsaved" is not a guard).
  const leave = useUnsavedGuard(editor.dirty, 'this board');
  /** Which of save / publish / validate is in flight — each button's own label says so. */
  const [busy, setBusy] = useState<'save' | 'publish' | 'validate' | null>(null);
  const [stage, setStage] = useState<Stage>('day');
  /** Bumped by each publish: the preview loads what the screens now show. */
  const [published, setPublished] = useState(0);
  /** The frame shows what the screens show, or this board's saved draft
   *  (the runtime's `?draft=1`, for this tab only: no screen sees it). */
  const [showing, setShowing] = useState<'live' | 'draft'>('live');
  /** Bumped by each save of the draft: the draft frame reloads to show it. */
  const [draftSaved, setDraftSaved] = useState(0);
  const profile = profiles.find((candidate) => candidate.id === editor.dashboard.profile_id);
  /** The one place the frame reports: dim for progress and success, alert for failure. */
  const [status, setStatus] = useState<{ tone: 'busy' | 'ok' | 'error'; message: string } | null>(null);
  const [validation, setValidation] = useState<DashboardValidation | null>(null);
  const [versions, setVersions] = useState<VersionSummary[] | null>(null);
  /** Arrange mode (#121) or the board's settings. */
  const [mode, setMode] = useState<'settings' | 'arrange'>('settings');
  /** The glass Arrange mode previews on. */
  const [shape, setShape] = useState<Shape>('board');
  /** Which screens Arrange mode is arranging (#149): all of them, or one shape's own arrangement. */
  const [scope, setScope] = useState<ArrangeScope>('all');
  /** The arrangement the previewed shape draws (#149): a phone's or a TV's own where the board has
   *  one, as the server picks it for a real screen; "This screen" is the shape the board was made for. */
  const previewShape = shape === 'board' ? shapeOf({ deviceClass: profile?.device_class }) : shape === 'person' || shape === 'away' ? 'phone' : shape;
  const draftArrange = editor.dashboard.arrange ?? null;
  /** Whether phones or TVs have an arrangement of their own, so "all screens" is not every screen. */
  const ownShapes = Object.keys(draftArrange?.shapes ?? {}).length > 0;
  const previewArrange = useMemo(function resolved() {
    return resolveArrange(draftArrange, previewShape) as Arrange | null;
  }, [draftArrange, previewShape]);
  /** The change an assistant proposed for this board (#71), waiting for a person. */
  const [proposal, setProposal] = useState<BoardProposal | null>(null);
  /** Set by Review: the tiles and arrangement before it, for Discard to put back. */
  const [prior, setPrior] = useState<ProposalContent | null>(null);
  const boardId = editor.dashboard.id;
  const loadProposal = useCallback(async () => {
    try {
      setProposal((await api.getBoardProposal(boardId)).proposal);
    } catch {
      // The editor works without it; the note comes back with the next look.
    }
  }, [boardId]);
  useEffect(() => { void loadProposal(); }, [loadProposal]);
  /** What a tile's rule can name, read when Arrange mode first opens. */
  const [named, setNamed] = useState<ArrangeContext | null>(null);
  useEffect(() => {
    if (mode !== 'arrange' || named) return undefined;
    let live = true;
    api.arrangeContext(editor.dashboard.id)
      .then((context) => { if (live) setNamed(context); })
      .catch(() => { if (live) setNamed({ people: [], rooms: [] }); });
    return () => { live = false; };
  }, [mode, named, editor.dashboard.id]);

  const save = useCallback(async () => {
    // One save at a time: a second (⌘S twice, or ⌘S during Publish) would go
    // out with the old revision and be refused as somebody else's edit.
    if (busy) return;
    setBusy('save');
    setStatus({ tone: 'busy', message: 'Saving…' });
    try {
      const sent = editor.dashboard;
      const saved = await api.saveDashboard(sent, sent.revision);
      editor.markSaved(saved, sent);
      setDraftSaved((n) => n + 1);
      setStatus({ tone: 'ok', message: 'Saved' });
    } catch (cause) {
      // A 409 means someone else saved while this editor was working. Offer
      // the only two honest choices — keep editing, or reload and lose local
      // changes — rather than quietly clobbering their work.
      if (cause instanceof ApiError && cause.status === 409) {
        const reload = await confirmDialog({
          title: cause.message,
          body: 'Reload their version? Your unsaved changes will be lost.',
          action: 'Reload',
        });
        if (reload) {
          editor.replaceDocument(await api.getDashboard(editor.dashboard.id));
          setStatus({ tone: 'ok', message: 'Reloaded' });
        } else {
          setStatus({ tone: 'error', message: 'Not saved — another editor changed this dashboard' });
        }
      } else {
        setStatus({ tone: 'error', message: `Save failed: ${(cause as Error).message}` });
      }
    } finally {
      setBusy(null);
      setTimeout(() => setStatus(null), 5000);
    }
  }, [editor, busy]);

  /** Save the draft and publish it. `override`: publish this document in place
   *  of the one on screen (a proposal from an assistant, taken without Review). */
  const publish = useCallback(async (override?: Dashboard) => {
    if (busy) return;
    setBusy('publish');
    setStatus({ tone: 'busy', message: 'Publishing…' });
    try {
      const sent = override ?? editor.dashboard;
      const saved = await api.saveDashboard(sent, sent.revision);
      if (override) editor.replaceDocument(saved);
      else editor.markSaved(saved, sent);
      setDraftSaved((n) => n + 1);
      let result;
      try {
        result = await api.publishDashboard(editor.dashboard.id);
        setPublished((n) => n + 1);
      } catch (refusal) {
        // The server validates before publishing. A refusal lists why, and
        // publishing anyway is a deliberate second click, not the default.
        // The response body is FastAPI's `{ detail: { message, issues } }`.
        const detail = refusal instanceof ApiError
          ? (refusal.detail as { detail?: { issues?: { message: string }[] } } | undefined)?.detail
          : undefined;
        if (!(refusal instanceof ApiError) || refusal.status !== 422 || !detail?.issues) throw refusal;
        const anyway = await confirmDialog({
          title: 'This board has errors',
          body: detail.issues.map((issue) => `• ${issue.message}`).join('\n')
            + '\n\nPublish anyway? The walls will show these as broken tiles.',
          action: 'Publish anyway',
          tone: 'danger',
        });
        if (!anyway) {
          setStatus({ tone: 'error', message: 'Not published — fix the errors above' });
          return;
        }
        result = await api.publishDashboard(editor.dashboard.id, true);
      }
      setStatus({
        tone: 'ok',
        message: `Published v${result.version}`
          + (result.watching ? ' — watching the walls; it rolls back if they fail to render it' : ''),
      });
      setVersions(null);
      // A publish that carried the proposal closed it.
      setPrior(null);
      void loadProposal();
    } catch (cause) {
      setStatus({ tone: 'error', message: `Publish failed: ${(cause as Error).message}` });
    } finally {
      setBusy(null);
      setTimeout(() => setStatus(null), 4000);
    }
  }, [editor, busy, loadProposal]);

  /** Review: the proposal goes into the draft on screen (one undo takes it out), in Arrange mode. */
  const reviewProposal = useCallback(() => {
    if (!proposal) return;
    setPrior(proposalContent(editor.dashboard));
    editor.commit((draft) => withProposal(draft, proposal));
    setMode('arrange');
  }, [editor, proposal]);

  const publishProposal = useCallback(async () => {
    if (!proposal || busy) return;
    if (!(await confirmDialog({
      title: t('admin.board.proposal.publishTitle', { name: isolate(editor.dashboard.name) }),
      action: t('admin.board.proposal.publish'),
    }))) return;
    await publish(withProposal(editor.dashboard, proposal));
  }, [busy, editor, proposal, publish]);

  const discardProposal = useCallback(async () => {
    if (!proposal || busy) return;
    try {
      await api.discardBoardProposal(boardId);
      // Reviewed first: its changes leave the draft on screen with it.
      if (prior) editor.commit((draft) => withProposal(draft, prior));
      setProposal(null);
      setPrior(null);
    } catch (cause) {
      setStatus({ tone: 'error', message: (cause as Error).message });
    }
  }, [prior, boardId, busy, editor, proposal]);

  const runValidation = useCallback(async () => {
    // Validation validates the *server's* copy, so the draft is saved first —
    // and the editor must adopt the revision that save produced. Without that
    // the editor kept holding the old revision, and the next Save or Publish
    // hit its own 409: "changed since you loaded it", where the other editor
    // was this one, one button earlier.
    if (busy) return;
    setBusy('validate');
    try {
      const sent = editor.dashboard;
      editor.markSaved(await api.saveDashboard(sent, sent.revision), sent);
      setDraftSaved((n) => n + 1);
      setValidation(await api.validate(editor.dashboard.id));
    } catch (cause) {
      setStatus({ tone: 'error', message: `Validate failed: ${(cause as Error).message}` });
    } finally {
      setBusy(null);
    }
  }, [editor, busy]);

  /** A copy of this board, arrangement and all, opened at once (unpublished). */
  const duplicate = useCallback(async () => {
    if (busy) return;
    setBusy('save');
    setStatus({ tone: 'busy', message: t('admin.arrange.duplicating') });
    try {
      // The copy is of the saved draft: what is on screen is saved first.
      if (editor.dirty) {
        const sent = editor.dashboard;
        editor.markSaved(await api.saveDashboard(sent, sent.revision), sent);
        setDraftSaved((n) => n + 1);
      }
      const copy = await api.duplicateDashboard(editor.dashboard.id);
      setStatus({ tone: 'ok', message: t('admin.arrange.duplicated', { name: isolate(copy.name) }) });
      onOpen?.(copy.id);
    } catch (cause) {
      setStatus({ tone: 'error', message: t('admin.arrange.duplicateFailed', { reason: (cause as Error).message }) });
    } finally {
      setBusy(null);
    }
  }, [busy, editor, onOpen]);

  // Keyboard: undo/redo and save (FR-B-1).
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      // Never hijack typing in a form field.
      if (target && /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName)) return;
      const mod = event.metaKey || event.ctrlKey;

      if (mod && event.key.toLowerCase() === 'z') {
        event.preventDefault();
        if (event.shiftKey) editor.redo();
        else editor.undo();
      } else if (mod && event.key.toLowerCase() === 's') {
        event.preventDefault();
        void save();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [editor, save]);

  return (
    // Every row of the frame may be narrower than its content (min-w-0): a bar of
    // controls has a min-content width wider than a laptop, which once pushed the
    // whole page wider than the window and Publish past its edge.
    <div className="grid h-full min-h-0 min-w-0 content-start overflow-auto bg-paper text-ink [&>*]:min-w-0">
      {/* Two zones, in the order the questions are asked: what am I editing,
          what am I doing. The row never wraps: Publish — the one irreversible
          action here — stays at the end, beside nothing unrelated to it. */}
      <header className={BAR}>
        {/* The lead shrinks only to its own content — never under the controls beside it.
            The name is as wide as it is long (#149: a fixed 9rem cut "Living room
            window" off on a laptop); past its cap, or squeezed, it ends in an
            ellipsis and its title says the whole of it. */}
        <div className="flex flex-[0_1_auto] items-center gap-xs">
          <Button
            variant="quiet"
            size="sm"
            className="flex-none"
            onClick={() => void leave(onClose)}
          >
            <span className="hda-flip-rtl" aria-hidden="true">←</span> Boards
          </Button>

          <Input
            className="hda-input--title min-h-[34px] max-w-[22rem] min-w-28 flex-[0_1_auto] text-ellipsis"
            style={{ width: `${nameWidth(editor.dashboard.name)}ch` }}
            aria-label="Board name"
            title={editor.dashboard.name}
            value={editor.dashboard.name}
            onChange={(event) => editor.setMeta({ name: event.target.value })}
          />
        </div>

        {/* How the board is looked at. Each choice is as wide as its words and
            gives before anything is cut: squeezed, it ends in an ellipsis (its title
            says the choice whole). Only under a laptop's width does the zone scroll,
            with a fade at the trailing edge on the control that is cut off. */}
        <div className="flex min-w-0 flex-[1_1_auto] items-center gap-xs overflow-x-auto px-xs [scrollbar-width:none] max-[1100px]:[mask-image:linear-gradient(to_right,currentColor_calc(100%-22px),transparent)] [&::-webkit-scrollbar]:hidden [&>*]:flex-[0_1_auto]">
          <Select
            value={editor.dashboard.profile_id}
            onChange={(event) => editor.setMeta({ profile_id: event.target.value })}
            aria-label="Screen size"
            title={profileTitle(profiles.find((candidate) => candidate.id === editor.dashboard.profile_id))}
          >
            {profiles.map((candidate) => (
              <option key={candidate.id} value={candidate.id}>
                {candidate.name} · {candidate.width}×{candidate.height}
              </option>
            ))}
          </Select>

          {/* NFR-9: a dashboard is what a room's panel shows, so its theme *is*
              the per-room theme. `auto` follows the clock. */}
          <Select
            value={editor.dashboard.theme ?? 'auto'}
            onChange={(event) => editor.setMeta({ theme: event.target.value })}
            aria-label="Theme"
            title={t('admin.board.themeTitle', { name: themeLabel(editor.dashboard.theme ?? 'auto') })}
          >
            {THEME_NAMES.map((name) => (
              <option key={name} value={name}>
                {themeLabel(name)}
              </option>
            ))}
          </Select>
        </div>

        {/* The verbs keep their size; what the editor says gives first (it wraps to a
            second line, and past that ends in an ellipsis with its title saying it whole, #183), so a long message never
            squeezes the name or the theme. */}
        <div className="ms-auto flex flex-[0_1000_auto] items-center gap-xs [&>.hda-btn]:flex-none">
          {status ? (
            <span className="max-w-[26rem] min-w-[8ch] flex-[0_1_auto]" title={status.message}>
              <Status status={status} className="line-clamp-2 min-h-0 leading-tight break-words" />
            </span>
          ) : null}
          {editor.dirty && !status ? <span className="text-sm whitespace-nowrap text-ink-2">Unsaved</span> : null}

          {/* Icons, because the verbs are on the keyboard (Ctrl+Z) and the bar
              has to stay one row on a laptop; the name is on the button for
              anyone who cannot see the arrow. */}
          <Button variant="quiet" size="sm" icon disabled={!editor.canUndo} onClick={editor.undo} aria-label="Undo" title="Undo (Ctrl+Z)">
            <svg className="hda-flip-rtl" viewBox="0 0 20 20" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
              <path d="M7 6 3.5 9.5 7 13" />
              <path d="M3.5 9.5H12a4 4 0 0 1 0 8H9" />
            </svg>
          </Button>
          <Button variant="quiet" size="sm" icon disabled={!editor.canRedo} onClick={editor.redo} aria-label="Redo" title="Redo (Ctrl+Shift+Z)">
            <svg className="hda-flip-rtl" viewBox="0 0 20 20" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
              <path d="m13 6 3.5 3.5L13 13" />
              <path d="M16.5 9.5H8a4 4 0 0 0 0 8h3" />
            </svg>
          </Button>
          <Button
            variant="quiet"
            size="sm"
            onClick={runValidation}
            state={busy === 'validate' ? 'loading' : 'idle'}
            disabled={busy !== null && busy !== 'validate'}
          >
            {busy === 'validate' ? 'Validating…' : 'Validate'}
          </Button>
          <Button
            size="sm"
            onClick={save}
            state={busy === 'save' ? 'loading' : 'idle'}
            disabled={busy !== null && busy !== 'save'}
          >
            {busy === 'save' ? 'Saving…' : 'Save'}
          </Button>
          <Button
            variant="primary"
            size="sm"
            onClick={() => void publish()}
            state={busy === 'publish' ? 'loading' : 'idle'}
            disabled={busy !== null && busy !== 'publish'}
          >
            {busy === 'publish' ? 'Publishing…' : 'Publish'}
          </Button>
          <Button
            variant="quiet"
            size="sm"
            aria-pressed={versions !== null}
            onClick={async () =>
              setVersions(versions ? null : (await api.listVersions(editor.dashboard.id)).versions)
            }
          >
            History
          </Button>
        </div>
      </header>

      {proposal && (
        <BoardProposalNote
          proposal={proposal}
          reviewing={prior !== null}
          busy={busy !== null}
          className={NOTE}
          bodyClassName={NOTE_BODY}
          listClassName={NOTE_LIST}
          onReview={reviewProposal}
          onPublish={() => void publishProposal()}
          onDiscard={() => void discardProposal()}
        />
      )}

      {validation && (
        <ValidationBar validation={validation} onDismiss={() => setValidation(null)} />
      )}

      {versions && (
        <VersionBar
          versions={versions}
          onRollback={async (version) => {
            // A rollback is a publish: the walls change. Asked, by version,
            // and said plainly when it would also drop unsaved edits.
            if (busy || !(await confirmDialog({
              title: `Put v${version} back on the walls?`,
              body: `Every screen showing ${isolate(editor.dashboard.name)} switches to v${version} now.`
                + (editor.dirty ? ' Your unsaved changes here are dropped.' : ''),
              action: `Roll back to v${version}`,
            }))) return;
            setBusy('publish');
            setStatus({ tone: 'busy', message: `Rolling back to v${version}…` });
            try {
              await api.rollback(editor.dashboard.id, version);
              editor.replaceDocument(await api.getDashboard(editor.dashboard.id));
              setVersions(null);
              setStatus({ tone: 'ok', message: `Rolled back to v${version}` });
            } catch (cause) {
              setStatus({ tone: 'error', message: `Roll back failed: ${(cause as Error).message}` });
            } finally {
              setBusy(null);
            }
          }}
          onDismiss={() => setVersions(null)}
        />
      )}

      {/* The board's settings beside the signature move (§10.3): the device
          frame with the board as the screens show it now. */}
      <main className="hda-split px-lg pt-md pb-xl max-[1000px]:px-md" aria-label="Board">
        <div className="hda-split__main">
          <div className="mb-sm flex flex-wrap items-center gap-xs">
            <Segmented
              label={t('admin.arrange.mode')}
              value={mode}
              options={[
                { value: 'settings', label: t('admin.arrange.mode.settings') },
                { value: 'arrange', label: t('admin.arrange.mode.arrange') },
              ]}
              onChange={setMode}
            />
            {mode === 'arrange' && (
              <div className="ms-auto flex flex-wrap items-center gap-xs">
                {/* One scope at a time (#200): the screens being arranged go back to
                    generated, the others keep what they have. */}
                <Button
                  size="sm"
                  variant="quiet"
                  disabled={!scopeArranged(editor.dashboard.arrange, scope)}
                  onClick={() => {
                    editor.setMeta({ arrange: restoreScope(editor.dashboard.arrange, scope) });
                    setStatus({ tone: 'ok', message: t(scope !== 'all' || ownShapes ? `admin.arrange.restored.${scope}` : 'admin.arrange.restored') });
                    setTimeout(() => setStatus(null), 5000);
                  }}
                >
                  {t(scope !== 'all' || ownShapes ? `admin.arrange.restore.${scope}` : 'admin.arrange.restore')}
                </Button>
                {/* Every screen at once, offered only where that is more than the button beside it. */}
                {ownShapes && (
                  <Button
                    size="sm"
                    variant="quiet"
                    onClick={() => {
                      editor.setMeta({ arrange: null });
                      setStatus({ tone: 'ok', message: t('admin.arrange.restored.every') });
                      setTimeout(() => setStatus(null), 5000);
                    }}
                  >
                    {t('admin.arrange.restore.every')}
                  </Button>
                )}
                <Button size="sm" variant="quiet" disabled={busy !== null} onClick={() => void duplicate()}>
                  {t('admin.arrange.duplicate')}
                </Button>
              </div>
            )}
          </div>
          {mode === 'arrange' ? (
            <>
            <BoardArrange
              dashboard={editor.dashboard}
              context={named}
              onChange={(arrange) => editor.setMeta({ arrange })}
              scope={scope}
              onScope={(next) => {
                setScope(next);
                // The preview follows: a shape's arrangement is seen on that shape.
                if (next !== 'all') setShape(next);
              }}
            />
            {/* Custom tiles (#42): placed here, then arranged in the list above like any tile. */}
            <BoardCustomTiles
              dashboard={editor.dashboard}
              onChange={(custom_tiles) => editor.setMeta({ custom_tiles })}
            />
            </>
          ) : (
            <>
              <p className={`hda-note ${NOTE}`}>
                What the board shows (its tiles, scenes and speakers) is picked for its room under
                Rooms → Tiles &amp; scenes. Everything else about this board is here.
              </p>
              <Appearance dashboard={editor.dashboard} onChange={(patch) => editor.setMeta(patch)} />
            </>
          )}
        </div>
        {mode === 'arrange' ? (
          <aside className="hda-split__aside" aria-label={t('admin.arrange.preview')}>
            <Segmented<Shape>
              label={t('admin.arrange.shape')}
              value={shape}
              options={[
                { value: 'board', label: t('admin.arrange.shape.board') },
                { value: 'tablet', label: t('admin.arrange.shape.tablet') },
                { value: 'tv', label: t('admin.arrange.shape.tv') },
                { value: 'phone', label: t('admin.arrange.shape.phone') },
                { value: 'person', label: t('admin.arrange.shape.person') },
                { value: 'away', label: t('admin.arrange.shape.away') },
              ]}
              onChange={setShape}
            />
            <DevicePreview
              key={`arrange-${shape}-${draftSaved}`}
              boardId={editor.dashboard.id}
              kind={shape === 'board' ? 'wall' : SHAPES[shape].kind}
              width={shape === 'board' ? profile?.width : SHAPES[shape].width}
              height={shape === 'board' ? profile?.height : SHAPES[shape].height}
              stage={stage}
              title={t('admin.arrange.previewTitle', { name: isolate(editor.dashboard.name) })}
              query={previewQuery(shape)}
              arrange={previewArrange}
            />
            <StageStrip value={stage} onChange={setStage} label={t('admin.arrange.stage')} />
            <p className="hda-apply">{t('admin.arrange.previewHint')}</p>
          </aside>
        ) : (
        <aside className="hda-split__aside" aria-label="Preview">
          <Segmented
            label="Show"
            value={showing}
            options={[{ value: 'live', label: 'On the screens' }, { value: 'draft', label: 'Your draft' }]}
            onChange={setShowing}
          />
          <DevicePreview
            key={showing === 'draft' ? `draft-${draftSaved}` : `live-${published}`}
            boardId={editor.dashboard.id}
            kind="wall"
            width={profile?.width}
            height={profile?.height}
            stage={stage}
            title={showing === 'draft'
              ? `${isolate(editor.dashboard.name)}, your saved draft`
              : `${isolate(editor.dashboard.name)}, as the screens show it now`}
            query={showing === 'draft' ? { draft: '1' } : undefined}
          />
          <StageStrip value={stage} onChange={setStage} label="Show it at" />
          <p className="hda-apply">
            {showing === 'draft'
              ? editor.dirty
                ? 'Your draft as last saved. Save to see your newest changes here. No screen shows it until you publish.'
                : 'Your draft, here only. No screen shows it until you publish.'
              : 'As the screens show it now. Publish to put your changes here and on the screens.'}
          </p>
        </aside>
        )}
      </main>
    </div>
  );
}

// --- supporting UI ---------------------------------------------------------

/**
 * What validate found, as one line and a list — in the frame, not a box of its
 * own. FR-B-10 cost telemetry rides on the same line so the weight of the board
 * is read before it is published.
 */
function ValidationBar({
  validation,
  onDismiss,
}: {
  validation: DashboardValidation;
  onDismiss: () => void;
}) {
  return (
    <div
      className={`hda-note ${validation.ok ? 'hda-note--ok' : 'hda-note--alert'} ${NOTE}`}
      role={validation.ok ? 'status' : 'alert'}
    >
      <div className={NOTE_BODY}>
        <p>
          <strong>{validation.ok ? 'No blocking problems' : 'Problems found'}</strong>
          <span className="text-ink-2 tabular-nums">
            {t('admin.board.validationCounts', { widgets: validation.widget_count, entities: validation.entity_count, streams: validation.stream_count })}
          </span>
        </p>
        {validation.issues.length > 0 && (
          <ul className={NOTE_LIST}>
            {validation.issues.map((issue, index) => (
              <li key={index} className={issue.severity === 'error' ? 'text-alert' : issue.severity === 'warning' ? 'text-warn' : undefined}>
                {issue.message}
              </li>
            ))}
          </ul>
        )}
      </div>
      <Button variant="quiet" size="tiny" onClick={onDismiss}>
        Dismiss
      </Button>
    </div>
  );
}

/** Published versions, newest first, each with its one verb. */
function VersionBar({
  versions,
  onRollback,
  onDismiss,
}: {
  versions: VersionSummary[];
  onRollback: (version: number) => void;
  onDismiss: () => void;
}) {
  return (
    <div className={`hda-note ${NOTE}`} role="region" aria-label="Published versions">
      <div className={NOTE_BODY}>
        <p>
          <strong>Published versions</strong>
          {versions.length === 0 && <span className="text-ink-2 tabular-nums">Never published</span>}
        </p>
        {versions.length > 0 && (
          <ul className={`${NOTE_LIST} tabular-nums [&>li]:inline-flex [&>li]:items-center [&>li]:gap-2xs`}>
            {versions.map((version) => (
              <li key={version.version}>
                <span>
                  v{version.version} · {new Date(version.updated_at).toLocaleString()}
                </span>
                <Button variant="quiet" size="tiny" onClick={() => onRollback(version.version)}>
                  Roll back
                </Button>
              </li>
            ))}
          </ul>
        )}
      </div>
      <Button variant="quiet" size="tiny" onClick={onDismiss}>
        Dismiss
      </Button>
    </div>
  );
}

/** "Pi 15″ 1080p · 1920×1080", or the bare id when the profile is gone. */
