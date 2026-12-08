/**
 * Boards: every board as the wall sees it — its profile, whether it is
 * published, and which screens show it — each opening into its settings.
 */

import { showUndo } from './ui/UndoToast';
import { useEffect, useState } from 'react';
import { ApiError, api, type DashboardSummary, type PanelInfo, type WhoSeesWhat } from '../api';
import { capitalise } from '../lib/utils';
import { confirmDialog } from './ui/confirm';
import { Button, Chip, Empty, EmptyState, Status, Table } from './ui/ad';
import { screenOf, statusLine, useHouseStatus } from '../lib/houseStatus';
import { PageHead } from './Shell';
import { isWindowBoard } from '../lib/boards';
import type { DeviceProfile } from '../types';
import { ViewAsPanel } from './ViewAs';
import { isolate } from '../../src/core/format.js';
import { t } from '../../src/core/i18n.js';

/** What a screen shows under the one rule: its own board, else its room's. */
const shownOn = (panel: PanelInfo) => panel.board?.board_id ?? panel.dashboard_id;

/** A board's name in display weight, a taller target than its line without moving the line. */
const BOARD_NAME = '-my-[5px] min-w-0 rounded-[4px] border-0 bg-transparent py-[5px] text-start text-md leading-(--leading-tight) font-[650] tracking-(--tracking-display) text-ink [overflow-wrap:anywhere] font-(family-name:--font-display)';

function describeProfile(profile: DeviceProfile | undefined, profileId: string) {
  if (!profile) return null;
  return [isolate(profile.name), `${profile.width}×${profile.height}`].filter(Boolean).join(' · ') || profileId;
}

/**
 * The bench: every board as a row, with the live thing beside it — which
 * panel shows it, whether that panel is awake, and whether what the wall shows
 * is what the draft says. Not a card with a title and two buttons.
 */
export function DashboardList({
  dashboards,
  profiles,
  panels,
  error,
  onOpen,
  onDeleted,
}: {
  dashboards: DashboardSummary[];
  profiles: DeviceProfile[];
  /** Every panel, as last polled — `undefined` until the first answer arrives. */
  panels?: PanelInfo[];
  error: string | null;
  onOpen: (id: string) => void;
  onDeleted: () => void | Promise<void>;
}) {
  /** Which published board is open in the view-as-panel overlay (#120). */
  const [viewing, setViewing] = useState<DashboardSummary | null>(null);
  const [deleteStatus, setDeleteStatus] = useState<{ tone: 'busy' | 'ok' | 'error'; message: string } | null>(null);

  const removeDashboard = async (dashboard: DashboardSummary) => {
    // Which walls are showing it, resolved per tap like every other control —
    // the delete endpoint has no guard of its own, so the dialog carries the
    // consequence: naming the panels beats a generic warning, and a failed
    // lookup falls back to the generic rather than blocking the delete.
    let bound: string[] = [];
    try {
      bound = (await api.listPanels()).panels
        .filter((panel) => shownOn(panel) === dashboard.id)
        .map((panel) => panel.name);
    } catch {}
    // The server refuses a board something still shows (screens, phones,
    // rules); said here first rather than after a confirm that cannot happen.
    if (bound.length) {
      setDeleteStatus({
        tone: 'error',
        message: `${bound.map(isolate).join(', ')} ${bound.length === 1 ? 'is' : 'are'} showing ${isolate(dashboard.name)} — move ${
          bound.length === 1 ? 'it' : 'them'} to another board under Screens first.`,
      });
      return;
    }
    const confirmed = await confirmDialog({
      title: `Delete “${isolate(dashboard.name)}”?`,
      body: 'Its settings and its published history are kept for 30 days under Settings → Activity, so you can put it back.',
    });
    if (!confirmed) return;
    setDeleteStatus({ tone: 'busy', message: `Deleting ${isolate(dashboard.name)}…` });
    try {
      const { undo } = await api.deleteDashboard(dashboard.id);
      await onDeleted();
      setDeleteStatus(null);
      showUndo(`Deleted the board “${isolate(dashboard.name)}”.`, undo);
    } catch (cause) {
      setDeleteStatus({ tone: 'error', message: cause instanceof ApiError ? cause.message : 'Delete failed' });
    }
  };

  return (
    <>
      {/* No "New board": a board is a room's, built for its room under Rooms,
          which creates the board on its first publish. The page head is
          Design's (App.tsx). */}
      <p className="hda-pagehead__hint m-0">Each room’s board is built from its room under Rooms. Open one here for its settings.</p>

      {error && <Status status={{ tone: 'error', message: error }} />}

      {/* The rows, straight under the head: a section heading here would only
          repeat the page's own. Each row is the board as the wall sees it. */}
      <div className="grid min-w-0 gap-xs [&_.hda-rows]:border-t [&_.hda-rows]:border-rule">
        {deleteStatus ? <Status status={deleteStatus} /> : null}

        {dashboards.length === 0 ? (
          <EmptyState
            title="No boards yet"
            action={<a className="hda-btn hda-btn--primary" href="#/rooms">Build a room’s board</a>}
          >
            A board is what a screen shows. Each room’s board is built from that room.
          </EmptyState>
        ) : (
          <ul className="hda-rows">
            {dashboards.map((dashboard) => {
              const profile = profiles.find((candidate) => candidate.id === dashboard.profile_id);
              const profileText = describeProfile(profile, dashboard.profile_id);
              const showing = (panels ?? []).filter((panel) => shownOn(panel) === dashboard.id);
              // A retired grid board: listed so nobody's work vanishes, and so
              // it can be deleted. Nothing opens, previews or assigns it.
              const retired = !isWindowBoard(dashboard);
              return (
                // The board: its name, id and state; under them, the profile it is built
                // for; then who is showing it. Actions on the first line, with the name.
                <li key={dashboard.id} className="hda-rowitem grid-cols-[minmax(0,1fr)_auto] items-start gap-lg py-md max-[720px]:grid-cols-1">
                  <div className="grid min-w-0 gap-xs">
                    <div className="flex min-w-0 flex-wrap items-center gap-x-sm gap-y-xs [&_.hda-id]:text-sm">
                      {/* The name is the way in: a button in display weight, so the
                          row reads as the glass it drives and not as a form. */}
                      {retired ? (
                        <span className={BOARD_NAME} dir="auto">{dashboard.name}</span>
                      ) : (
                        <button type="button" className={`${BOARD_NAME} max-[767px]:min-h-11 cursor-pointer hover:text-accent-text focus-visible:[box-shadow:var(--ring-offset)] focus-visible:outline-none active:scale-[0.99]`} onClick={() => onOpen(dashboard.id)}>
                          <bdi>{dashboard.name}</bdi>
                        </button>
                      )}
                      {retired ? (
                        <Chip tone="idle" title="Grid boards are retired: no screen can show this one.">
                          Retired grid board
                        </Chip>
                      ) : (
                        <PublishChip dashboard={dashboard} />
                      )}
                      {!retired && dashboard.proposal ? (
                        <Chip tone="warn">{t('admin.boards.proposal')}</Chip>
                      ) : null}
                    </div>
                    <p className="m-0 flex flex-wrap items-baseline gap-x-xs text-sm text-ink-2 tabular-nums">
                      {profileText ? <span>{profileText}</span> : <span>A screen size that is no longer set up</span>}
                    </p>
                    <div className="flex flex-wrap items-center gap-x-md gap-y-xs">
                      <span className="hda-chips" aria-label="Screens showing this board">
                        {showing.length === 0 ? (
                          <span className="text-sm text-ink-2">
                            {panels === undefined ? '—' : 'Not on any screen'}
                          </span>
                        ) : (
                          showing.map((panel) => <PanelChip key={panel.id} panel={panel} />)
                        )}
                      </span>
                    </div>
                  </div>
                  <div className="hda-rowitem__actions self-start pt-px max-[720px]:justify-start">
                    {!retired && (
                      <Button size="sm" onClick={() => onOpen(dashboard.id)}>
                        Open
                      </Button>
                    )}
                    {dashboard.published && !retired && (
                      <Button size="sm" variant="quiet" onClick={() => setViewing(dashboard)}>
                        Preview on a screen
                      </Button>
                    )}
                    {!retired && (
                      <a className="hda-btn hda-btn--sm hda-btn--quiet" href={`#/design/templates/share/board/${encodeURIComponent(dashboard.id)}`}>
                        Share…
                      </a>
                    )}
                    {/* Danger ink, quiet form — a filled red button per row would
                        make the list read as a minefield; the dialog carries the
                        weight. */}
                    <Button size="sm" variant="danger" disabled={deleteStatus?.tone === 'busy'} onClick={() => removeDashboard(dashboard)}>
                      Delete
                    </Button>
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </div>

      <WhoSees dashboards={dashboards} />

      {viewing && (
        <ViewAsPanel
          dashboard={viewing}
          profile={profiles.find((candidate) => candidate.id === viewing.profile_id) ?? profiles[0]}
          onClose={() => setViewing(null)}
        />
      )}
    </>
  );
}

/**
 * Live, live-but-moved-on, or draft — the one thing this list is scanned for,
 * as a chip rather than a word at the end of a dot-separated string. Only what
 * the server said: an old server that does not report drift gets "Published"
 * and nothing invented beside it.
 */
function PublishChip({ dashboard }: { dashboard: DashboardSummary }) {
  if (!dashboard.published) return <Chip tone="idle">Draft</Chip>;
  const version =
    typeof dashboard.published_version === 'number' ? ` v${dashboard.published_version}` : '';
  if (dashboard.has_unpublished_changes) {
    return (
      <Chip tone="warn" title={`Version${version || ''} is on the wall; the draft has moved on since.`}>
        Unpublished changes
      </Chip>
    );
  }
  return <Chip tone="ok">{typeof dashboard.published_version === 'number' ? t('admin.boards.publishedVersion', { version: dashboard.published_version }) : t('admin.boards.published')}</Chip>;
}

/** "Kitchen screen · Working", in the verdict's tone, from the house status. */
function PanelChip({ panel }: { panel: PanelInfo }) {
  const screen = screenOf(useHouseStatus(), 'panel', panel.id);
  const tone = screen?.status.tone ?? 'idle';
  return (
    <Chip tone={tone} title={screen ? statusLine(screen) : undefined}>
      <bdi>{panel.name}</bdi>{screen ? ` · ${screen.status.word}` : ''}
    </Chip>
  );
}

/**
 * The real runtime, at device size, at any phase — no waiting for nighttime.
 *
 * An iframe rather than the builder's canvas because full fidelity needs the
 * runtime's own document: the night styles are scoped to the page root
 * (`:root[data-night]`), so only a page that IS the panel page can show them.
 * The `?phase=` pin is honored because this is a session-authenticated load —
 * a panel's token-authenticated load ignores it by design.
 */

/**
 * Every screen and person, the board they get, and why — the one rule
 * (rules/presence.py) said out loud, so what a wall shows is never a guess.
 * A screen whose last-served board is not the rule's answer says so.
 */
function WhoSees({ dashboards }: { dashboards: DashboardSummary[] }) {
  const [who, setWho] = useState<WhoSeesWhat | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    // An answer that arrives after the page has gone (or the boards changed) is dropped.
    let live = true;
    api.whoSeesWhat()
      .then((answer) => { if (live) setWho(answer); })
      .catch((cause: Error) => { if (live) setError(cause.message); });
    return () => { live = false; };
  }, [dashboards]);
  const name = (id: string | null) => (id ? dashboards.find((board) => board.id === id)?.name ?? id : '—');
  const rows = who ? [
    ...who.screens.map((screen) => ({ key: `s:${screen.id}`, who: screen.name, ...screen })),
    ...who.people.filter((person) => person.board_id).map((person) => ({
      // The name in its own <bdi> beside the English (an isolated string in a
      // dir=auto cell would take its direction from the name).
      key: `p:${person.id}`, who: t('admin.boards.phoneOf', { name: person.name }), ...person, showing: null, matches: null,
    })),
  ] : [];
  return (
    <section className="grid min-w-0 gap-xs" aria-labelledby="who-sees-what">
      <h2 id="who-sees-what" className="m-0 text-md font-[650]">Who sees what</h2>
      <p className="m-0 text-sm text-ink-2">
        A screen shows the board picked for it, else its room's board; a person's phone shows theirs.
        A board's presence rules can then swap in another.
      </p>
      {error && <Status status={{ tone: 'error', message: `Could not work it out: ${error}` }} />}
      {who === null && !error && <p className="hda-empty" data-nothing-to-do="">Loading…</p>}
      {who && (
        <div className="overflow-x-auto">
          <Table>
            <thead><tr><th>Who</th><th>Board</th><th>Why</th></tr></thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.key}>
                  <td>{typeof row.who === 'string' ? <bdi>{row.who}</bdi> : row.who}</td>
                  <td><bdi>{name(row.board_id)}</bdi></td>
                  <td>
                    {capitalise(row.reason)}
                    {row.matches === false && (
                      <Chip tone="warn" title="What it was last sent is not the board above: a rule moved it for a while, or it has not reloaded yet.">
                        {t('admin.boards.showingNow', { name: name(row.showing) })}
                      </Chip>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </Table>
        </div>
      )}
    </section>
  );
}
