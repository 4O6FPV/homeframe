/**
 * The admin: sign-in, then the shell — the band, the seven sections, the
 * section's page — with the polls that feed the band (Home Assistant, the
 * screens needing attention). Boards (components/Boards.tsx) and a board's
 * own settings (components/BoardEditor.tsx) are routed from here; every other
 * section's page is chosen in components/Settings.tsx.
 */

import { ChangePassword } from './components/ChangePassword';
import { useCallback, useEffect, useRef, useState } from 'react';
import { api, ApiError, SIGNED_OUT_EVENT, type AdminUser, type DashboardSummary, type HouseStatus, type PanelInfo } from './api';
import { ConfirmHost } from './components/ui/confirm';
import { RESTORED_EVENT, UndoHost } from './components/ui/UndoToast';
import { useAdminEvents } from './hooks/useAdminEvents';
import { HelpHost, openHelp } from './components/help/HelpSheet';
import { installUnsavedGuard } from './hooks/useUnsavedGuard';
import { SettingsSection } from './components/Settings';
import { wearFace } from './components/HouseAppearance';
import { PageHead, SECTIONS, SectionTabs, Shell, useSection, useSubRoute, type JumpTarget, type Vitals } from './components/Shell';
import { isWindowBoard } from './lib/boards';
import { HouseStatusContext } from './lib/houseStatus';
import type { Dashboard, DeviceProfile } from './types';
import { BoardEditor } from './components/BoardEditor';
import { DashboardList } from './components/Boards';
import { SetupGuide } from './components/SetupGuide';
import { FirstRun, SignInNotice } from './components/SignIn';
import { applyHouseLanguage, pinLocale, setPersonalDevice, setPersonLocale } from '../src/core/locale.js';

// The admin is a person's own browser: its British English counts (core/locale.js).
setPersonalDevice();
// `?locale=<tag>` in the admin's address wins over the house and the person,
// as on a screen: `?locale=ar-XB` lays the admin out right to left with its
// English words (the admin crawl's seeded-rtl, a translator checking a page).
{
  const pinned = new URLSearchParams(globalThis.location?.search ?? '').get('locale');
  if (pinned) void pinLocale(pinned);
}

export function App() {
  const [ready, setReady] = useState(false);
  /** Signed in, signed out, or a fresh install with nobody to sign in as. */
  const [authed, setAuthed] = useState<boolean | 'first-run' | null>(null);
  // The account, when there is one. `must_change_password` gates everything.
  const [account, setAccount] = useState<AdminUser | null>(null);
  const [dashboards, setDashboards] = useState<DashboardSummary[]>([]);
  const [profiles, setProfiles] = useState<DeviceProfile[]>([]);
  const [current, setCurrent] = useState<Dashboard | null>(null);
  const [error, setError] = useState<string | null>(null);
  // Which rail section is showing, from the URL hash.
  const [section, setSection] = useSection();
  // The rest of the hash: the section's tab, or a drill-down inside it.
  const [route, go] = useSubRoute(section);
  /**
   * The house's status: every screen's verdict and the totals, from the one
   * status source (`/api/status`). The band, the badge, Home and the Screens
   * list all read this object, so their counts cannot disagree. It arrives
   * over the admin's event stream whenever it changes (hooks/useAdminEvents),
   * so a wall going dark is seen within seconds while you are doing something
   * else; polled every 30 s only while the stream is down. `undefined` until
   * the first answer.
   */
  const [houseStatus, setHouseStatus] = useState<HouseStatus | undefined>(undefined);
  /**
   * Every panel record, as last polled — `undefined` until the first answer.
   * Only the Boards list reads it (which wall shows which board); verdicts and
   * counts come from the house status above.
   */
  const [panels, setPanels] = useState<PanelInfo[] | undefined>(undefined);

  const [statusError, setStatusError] = useState<string | null>(null);
  const refreshStatus = useCallback(() => {
    api.houseStatus()
      .then((status) => { setHouseStatus(status); setStatusError(null); })
      // A failed read keeps the last answer (flashing the badge off because one
      // request timed out is worse than a stale number) and says it failed.
      .catch((cause: Error) => setStatusError(cause.message || 'no answer'));
  }, []);

  const streaming = useAdminEvents(ready, useCallback((status: HouseStatus) => {
    setHouseStatus(status);
    setStatusError(null);
  }, []));
  // Read by the poll, not a dependency of it: a stream going up and down
  // must not restart the poll each time.
  const streamingRef = useRef(streaming);
  streamingRef.current = streaming;

  useEffect(() => {
    if (!ready) return undefined;
    let live = true;
    const poll = async () => {
      // The stream carries the status while it is up; the panel records still
      // come from here (once, and every 30 s), for the Boards list.
      if (!streamingRef.current) refreshStatus();
      try {
        // The panel records, for the Boards list (which wall shows which board).
        const { panels: polled } = await api.listPanels();
        if (live) setPanels(polled);
      } catch {
        /* the last list stands */
      }
    };
    poll();
    const timer = window.setInterval(poll, 30_000);
    return () => {
      live = false;
      window.clearInterval(timer);
    };
  }, [ready, refreshStatus]);

  // One guard for unsaved changes, however somebody leaves (hooks/useUnsavedGuard.ts).
  useEffect(() => installUnsavedGuard(), []);

  // A session that ends while the page is open: every screen's reads would
  // fail as empty lists, so the whole admin says "sign in" instead.
  useEffect(() => {
    const signedOut = () => setAuthed(false);
    window.addEventListener(SIGNED_OUT_EVENT, signedOut);
    return () => window.removeEventListener(SIGNED_OUT_EVENT, signedOut);
  }, []);

  useEffect(() => {
    (async () => {
      try {
        const { user } = await api.me();
        setPersonLocale(user.locale ?? null);
        setAccount(user);
        setAuthed(true);
        if (user.must_change_password) {
          // Nothing else is loaded behind the gate. Fetching dashboards for a
          // session that is about to be replaced is work thrown away, and it
          // would put the builder one React state change from being visible.
          return;
        }
      } catch (cause) {
        // Only "not signed in" is a sign-in page; anything else (the server
        // down, a 500) is said as itself below rather than as a sign-in loop.
        if (!(cause instanceof ApiError) || cause.status !== 401) throw cause;
        const { setup_complete } = await api.setupStatus();
        setAuthed(setup_complete ? false : 'first-run');
        return;
      }

      // The house's face, before anything paints: the admin wears it too, so
      // its previews show the face the wall has. A failed read leaves the
      // artifact face, which is the stylesheet's resting state anyway.
      try {
        const appearance = await api.getAppearance();
        wearFace(appearance.face);
        // The language, clock and units: the person's own, else the house's.
        // Awaited: a language other than English is fetched the first time.
        await applyHouseLanguage(appearance);
      } catch {
        /* the artifact face, and US English */
      }

      const [dashboardList, profileList] = await Promise.all([
        api.listDashboards(),
        api.listProfiles(),
      ]);
      setDashboards(dashboardList.dashboards);
      setProfiles(profileList.profiles);
      setReady(true);
    })().catch((cause: Error) => setError(cause.message));
  }, []);

  /** Re-read the boards; a failure is said on the Boards page rather than thrown away. */
  const refreshBoards = async () => {
    try {
      setDashboards((await api.listDashboards()).dashboards);
      setError(null);
    } catch (cause) {
      setError(`Could not read the boards: ${(cause as Error).message}`);
    }
  };
  // Something put back from the trash: the lists and the counts read again.
  useEffect(() => {
    const restored = () => { refreshStatus(); void refreshBoards(); };
    window.addEventListener(RESTORED_EVENT, restored);
    return () => window.removeEventListener(RESTORED_EVENT, restored);
  });
  /** Profiles are edited under Screens; the board editor and the Boards list read them. */
  const refreshProfiles = async () => {
    try {
      setProfiles((await api.listProfiles()).profiles);
    } catch {
      /* the last list stands; Device profiles says its own errors */
    }
  };
  const openBoard = async (id: string) => {
    try {
      setCurrent(await api.getDashboard(id));
    } catch (cause) {
      setSection('design');
      setError(`Could not open the board: ${(cause as Error).message}`);
    }
  };

  if (authed === 'first-run') return <FirstRun />;
  if (authed === false) return <SignInNotice />;
  // Before the builder, not beside it. A prompt that can be dismissed is a
  // prompt that is always dismissed, and this account controls the locks.
  if (account?.must_change_password) {
    return (
      <ChangePassword
        username={account.id}
        onDone={() => window.location.reload()}
      />
    );
  }
  if (!ready) {
    return (
      <div className="hda-boot p-lg">
        {error ? (
          <>
            <h1 className="hda-h2 text-ink">The admin could not load</h1>
            <p className="m-0">{error}</p>
            <button type="button" className="hda-btn hda-btn--primary mt-sm justify-self-center" onClick={() => window.location.reload()}>
              Try again
            </button>
          </>
        ) : (
          <p>Loading…</p>
        )}
      </div>
    );
  }

  // The editor is a drill-down, not a section: it needs the whole width for its
  // canvas, so the rail stands aside while it is open — the same reasoning as the
  // panel's chrome standing down for a full-screen camera.
  if (current) {
    return (
      <>
        {/* The editor is its own return tree, so the dialog host has to ride
            along or the editor's confirms fall back to the browser's. */}
        <ConfirmHost />
        <UndoHost />
        <BoardEditor
          key={current.id}
          initial={current}
          profiles={profiles}
          onClose={() => {
            // Out first: a failed list read must not keep somebody in the editor.
            setCurrent(null);
            void refreshBoards();
          }}
          onOpen={(id) => void openBoard(id)}
        />
      </>
    );
  }

  const meta = SECTIONS.find((entry) => entry.id === section) ?? SECTIONS[0];
  const tab = meta.tabs?.some((entry) => entry.value === route[0]) ? (route[0] ?? '') : '';
  // A drill-down (one TV's page) has its own heading and back button.
  // A drill-down (one screen's page) has its own heading and back link.
  const drilled = (section === 'screens' && (route[0] === 'tv' || route[0] === 'panel') && !!route[1])
    // One theme's page (the editor) has its own heading and back link too.
    || (section === 'design' && route[0] === 'themes' && route[1] === 'edit' && !!route[2]);

  const vitals: Vitals = {
    // Nothing to be disconnected from before Home Assistant is set up.
    haConnected: houseStatus?.ha.configured ? houseStatus.ha.connected : null,
    screens: houseStatus?.counts.total,
    attention: houseStatus?.counts.attention ?? 0,
    account: account ? { name: account.name } : null,
  };
  // ⌘K reaches every board and every panel by name, not only the sections.
  const jumpTargets: JumpTarget[] = [
    { group: 'Help', label: 'Help articles', detail: 'How to set up what each feature needs', onPick: () => openHelp() },
    ...dashboards.filter(isWindowBoard).map((dashboard) => ({
      group: 'Boards',
      label: dashboard.name,
      detail: dashboard.id,
      onPick: () => openBoard(dashboard.id),
    })),
    // Every screen, whatever kind: walls, tablets, TVs, e-ink.
    ...(houseStatus?.screens ?? []).map((screen) => ({
      group: 'Screens',
      label: screen.name,
      detail: screen.status.word,
      onPick: () => { window.location.hash = screen.href.slice(1); },
    })),
  ];

  // The guided setup is full screen, with no nav (ADMIN-UX-PLAN §7.1): one
  // task, its steps, and a way out to Home.
  if (section === 'settings' && route[0] === 'guide') {
    return (
      <HouseStatusContext.Provider value={{ status: houseStatus, error: statusError, refresh: refreshStatus }}>
        <ConfirmHost />
        <UndoHost />
        <HelpHost />
        <div className="hda-wizard">
          <header className="hda-wizard__bar">
            <span className="hda-wordmark">Homeframe</span>
            <a className="hda-btn hda-btn--quiet hda-btn--sm" href="#/home">Leave setup</a>
          </header>
          <main className="hda-wizard__main" id="hda-main">
            <h1 className="hda-h1">Set up Homeframe</h1>
            <SetupGuide />
          </main>
        </div>
      </HouseStatusContext.Provider>
    );
  }

  return (
    <HouseStatusContext.Provider value={{ status: houseStatus, error: statusError, refresh: refreshStatus }}>
    <Shell
      section={section}
      onSection={setSection}
      badges={{ screens: houseStatus?.counts.attention ?? 0 }}
      vitals={vitals}
      jumpTargets={jumpTargets}
    >
      <ConfirmHost />
        <UndoHost />
      <HelpHost />
      <div className="hda-page">
        {!drilled && <PageHead title={meta.label} hint={meta.hint} />}
        {!drilled && <SectionTabs section={meta} value={tab} onChange={go} />}
        {section === 'design' && tab === '' ? (
          <DashboardList
            dashboards={dashboards}
            profiles={profiles}
            panels={panels}
            error={error}
            onOpen={openBoard}
            onDeleted={refreshBoards}
          />
        ) : (
          <SettingsSection
            section={section}
            tab={tab}
            route={route}
            go={go}
            dashboards={dashboards}
            onDashboardsChanged={refreshBoards}
            onProfilesChanged={refreshProfiles}
          />
        )}
      </div>
    </Shell>
    </HouseStatusContext.Provider>
  );
}
