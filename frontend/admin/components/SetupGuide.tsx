/**
 * The guided setup: from "I just ran docker compose up" to a house that works.
 *
 * It owns no forms of its own where one already exists. Each connection step
 * is the Connections page's own section (test before save, secrets in and
 * never back out), Pictures is the Pictures page, and the invite is the
 * Accounts page's dialog — so what somebody learns here is what they will
 * find again later, and a fix to one is a fix to both.
 *
 * Four rules the flow keeps:
 *
 *   - **It resumes.** Where you are and what you did or skipped live on the
 *     server (`/api/setup/progress`), so a reload, a crash or another browser
 *     opens on the same step.
 *   - **Every step can be revisited.** The step list is buttons, not a record
 *     of the past; "Start setup over" clears the place and the marks, never a
 *     saved connection.
 *   - **Home Assistant is the one gate.** Next stays off until a connection
 *     has been tested and saved, because every other step reads from it.
 *     Everything after is optional, and a failed test never takes Skip away.
 *     As a Home Assistant add-on it is already connected: the server marks
 *     the step done and Start passes over it (it stays in the step list).
 *   - **Errors are sentences.** What reaches the reader is what to do next,
 *     not the exception text behind it.
 */

import { useCallback, useEffect, useRef, useState } from 'react';

import {
  api,
  ApiError,
  type AccountInfo,
  type AreaChoice,
  type PersonInfo,
  type SetupProgress,
  type SetupStepId,
  type SetupStepState,
} from '../api';
import { freeId } from '../lib/ids';
import { SETUP_GROUPS, SETUP_STEPS, asked, setupStep, type SetupStep } from '../lib/setupSteps';
import { t } from '../../src/core/i18n.js';
import { WhatYouHave, type HaveSaver } from './guide/WhatYouHave';
import { HaChoice } from './standalone/HaChoice';
import { StandaloneSources } from './standalone/Sources';
import { HomeAssistant, Frigate, Immich, Mealie, Mqtt, MusicAssistant, Overseerr, Plex } from './Connections';
import { Pictures } from './Pictures';
import { Section } from './Shell';
import { InviteDialog, throwawayPassword } from './Users';
import { Button, Check, Chip, ChipButton, Empty, EmptyState, Note, Status } from './ui/ad';
import { confirmDialog } from './ui/confirm';
import { isolate } from '../../src/core/format.js';

type Feedback = { tone: 'ok' | 'error' | 'busy'; message: string } | null;
type Marks = SetupProgress['steps'];

/**
 * Whatever went wrong, as something to do about it. The server's own refusals
 * are written as sentences ("Office tablet is in this room. Move it first.")
 * and pass through; anything that is not one — a 500, a validation dump, a
 * traceback, a network failure — becomes a plain line instead.
 */
export function plainError(cause: unknown): string {
  if (cause instanceof ApiError) {
    if (cause.status === 401) return 'You were signed out. Sign in again and setup picks up where you left off.';
    if (cause.status === 403) return 'This needs the admin account.';
    if (cause.status >= 500) return 'The server ran into a problem. Wait a moment and try again.';
    const message = cause.message ?? '';
    const readable = message.length > 0 && message.length < 240
      && !/Traceback|File "|\n|\[object |^\d{3} /.test(message);
    return readable ? message : 'That was not accepted. Check what you entered and try again.';
  }
  return 'Could not reach the server. Check your connection and try again.';
}

// --- the steps' bodies -----------------------------------------------------

function Welcome() {
  return (
    <div className="grid gap-sm">
      <p className="m-0">
        This walks you through connecting your screens to your home. It takes a few minutes, and
        you can leave at any point — it remembers where you were.
      </p>
      <ol className="m-0 grid gap-2xs ps-lg">
        <li><strong>Home Assistant</strong> — the one thing needed. Everything else reads from it.</li>
        <li><strong>Rooms and people</strong> — taken from Home Assistant; tick what you want.</li>
        <li><strong>Optional extras</strong> — cameras, photos, music, recipes. Skip any of them.</li>
        <li><strong>Pictures and your first screen.</strong></li>
      </ol>
      <p className="hda-dim hda-small m-0">
        Most steps are optional. Anything you skip can be set up later from Setup.
      </p>
    </div>
  );
}

function HaStep({ onReady, viaAddon }: { onReady: () => void; viaAddon: boolean }) {
  return (
    <div className="grid gap-md">
      {viaAddon ? null : (
        <div className="grid gap-2xs">
          <p className="m-0">
            Enter your Home Assistant address — or press <strong>Find it</strong> — and a long-lived access token.
          </p>
          <details className="text-sm">
            <summary className="cursor-pointer">How do I get a token?</summary>
            <ol className="m-0 mt-2xs grid gap-2xs ps-lg">
              <li>Open Home Assistant and click your name at the bottom of the sidebar.</li>
              <li>Open the <strong>Security</strong> tab.</li>
              <li>Under <strong>Long-lived access tokens</strong>, press <strong>Create token</strong> and give it a name.</li>
              <li>Copy the token it shows (it is shown only once) and paste it here.</li>
            </ol>
          </details>
        </div>
      )}
      <HomeAssistant onSaved={onReady} back="guide" />
    </div>
  );
}

/** HA's areas, ticked to be rooms. Each tick saves on its own: nothing is lost by pressing Next. */
function RoomsStep() {
  const [areas, setAreas] = useState<AreaChoice[] | null>(null);
  const [status, setStatus] = useState<Feedback>(null);

  useEffect(() => {
    api.getRoomImport()
      .then((body) => setAreas(body.areas))
      .catch((cause) => {
        setAreas([]);
        setStatus({ tone: 'error', message: plainError(cause) });
      });
  }, []);

  const toggle = async (id: string, on: boolean) => {
    if (!areas) return;
    const before = areas;
    const wanted = areas.filter((area) => (area.id === id ? on : area.is_room)).map((area) => area.id);
    setAreas(areas.map((area) => (area.id === id ? { ...area, is_room: on, skipped: !on } : area)));
    setStatus({ tone: 'busy', message: 'Saving…' });
    try {
      const result = await api.saveRoomImport(wanted);
      setAreas(result.areas);
      const kept = result.kept.map((entry) => `${isolate(entry.name)} stays: ${entry.screens.map(isolate).join(', ')} ${entry.screens.length === 1 ? 'is' : 'are'} in it.`);
      setStatus({ tone: kept.length ? 'error' : 'ok', message: kept.length ? kept.join(' ') : 'Saved.' });
    } catch (cause) {
      setAreas(before);
      setStatus({ tone: 'error', message: plainError(cause) });
    }
  };

  return (
    <div className="grid gap-sm">
      <p className="m-0">
        Your Home Assistant areas become rooms, so a screen can be “the kitchen one”. Untick any you do not want.
      </p>
      {areas === null && <Empty nothingToDo>Loading the areas…</Empty>}
      {areas !== null && areas.length === 0 && !status && (
        <EmptyState
          title={t('admin.guide.rooms.none.title')}
          action={<a className="hda-btn hda-btn--sm" href="https://www.home-assistant.io/docs/organizing/areas/" target="_blank" rel="noreferrer">{t('admin.guide.rooms.none.action')}</a>}
        >
          {t('admin.guide.rooms.none.why')}
        </EmptyState>
      )}
      {areas !== null && areas.length > 0 && (
        <fieldset className="m-0 grid gap-2xs border-0 p-0">
          <legend className="hda-sr-only">Areas to have as rooms</legend>
          {areas.map((area) => (
            <Check
              key={area.id}
              label={area.name}
              checked={area.is_room}
              onChange={(event) => void toggle(area.id, event.target.checked)}
            />
          ))}
        </fieldset>
      )}
      <Status status={status} />
    </div>
  );
}

/** Each HA person: who they are here, and whether they can sign in. */
function PeopleStep() {
  const [people, setPeople] = useState<PersonInfo[] | null>(null);
  const [accounts, setAccounts] = useState<AccountInfo[]>([]);
  const [me, setMe] = useState<string | null>(null);
  const [status, setStatus] = useState<Feedback>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [invite, setInvite] = useState<{ account: AccountInfo; url: string; expires_at: string } | null>(null);

  const load = useCallback(async () => {
    try {
      const [household, users, self] = await Promise.all([api.listPeople(), api.listUsers(), api.me()]);
      setPeople(household.people.filter((person) => person.in_ha));
      setAccounts(users.users);
      setMe(self.user.id);
    } catch (cause) {
      setPeople((current) => current ?? []);
      setStatus({ tone: 'error', message: plainError(cause) });
    }
  }, []);
  useEffect(() => { void load(); }, [load]);

  const mine = accounts.find((account) => account.id === me);
  const accountFor = (person: PersonInfo) =>
    accounts.find((account) => account.person_entity_id === person.entity_id);

  const thisIsMe = async (person: PersonInfo) => {
    if (!me) return;
    setBusy(person.entity_id);
    try {
      await api.updateUser(me, { person_entity_id: person.entity_id });
      setStatus({ tone: 'ok', message: `You are ${isolate(person.name)}.` });
      await load();
    } catch (cause) {
      setStatus({ tone: 'error', message: plainError(cause) });
    } finally {
      setBusy(null);
    }
  };

  const giveSignIn = async (person: PersonInfo) => {
    setBusy(person.entity_id);
    setStatus({ tone: 'busy', message: `Making a sign-in for ${isolate(person.name)}…` });
    try {
      const id = freeId(person.name, accounts.map((account) => account.id), 'person').replace(/^[^a-z0-9]+/, '');
      const { user } = await api.createViewer({
        id,
        name: person.name,
        // Never shown and never kept: the invite replaces it with one they choose.
        password: throwawayPassword(),
        person_entity_id: person.entity_id,
      });
      const minted = await api.mintInvite(user.id);
      setInvite({ account: user, url: minted.url, expires_at: minted.expires_at });
      setStatus({ tone: 'ok', message: `${isolate(person.name)} can sign in once they scan the invite.` });
      await load();
    } catch (cause) {
      setStatus({ tone: 'error', message: plainError(cause) });
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="grid gap-sm">
      <p className="m-0">
        These are the people Home Assistant knows. Say which one is you, and give anyone else a sign-in
        for their phone if you like — they scan an invite and choose their own password.
      </p>
      {people === null && <Empty nothingToDo>Loading the household…</Empty>}
      {people !== null && people.length === 0 && (
        <EmptyState
          title={t('admin.guide.people.none.title')}
          action={<a className="hda-btn hda-btn--sm" href="https://www.home-assistant.io/integrations/person/" target="_blank" rel="noreferrer">{t('admin.guide.people.none.action')}</a>}
        >
          {t('admin.guide.people.none.why')}
        </EmptyState>
      )}
      {people !== null && people.length > 0 && (
        <ul className="m-0 grid list-none gap-0 p-0">
          {people.map((person) => {
            const account = accountFor(person);
            return (
              <li key={person.entity_id} className="flex flex-wrap items-center gap-sm border-b border-rule py-xs last:border-b-0">
                <span className="min-w-0 flex-[1_1_10rem] font-semibold" dir="auto">{person.name}</span>
                {account ? (
                  <Chip tone="ok">{account.id === me ? 'You' : `Signs in as ${account.id}`}</Chip>
                ) : (
                  <span className="flex flex-wrap gap-xs">
                    {mine && !mine.person_entity_id ? (
                      <Button size="sm" disabled={busy !== null} onClick={() => void thisIsMe(person)}>This is me</Button>
                    ) : null}
                    <Button
                      size="sm"
                      disabled={busy !== null}
                      state={busy === person.entity_id ? 'loading' : 'idle'}
                      onClick={() => void giveSignIn(person)}
                    >
                      Give <bdi>{person.name}</bdi> a sign-in
                    </Button>
                  </span>
                )}
              </li>
            );
          })}
        </ul>
      )}
      <Status status={status} />
      {invite && (
        <InviteDialog
          account={invite.account}
          url={invite.url}
          expiresAt={invite.expires_at}
          onClose={() => setInvite(null)}
        />
      )}
    </div>
  );
}

/** One optional connection: what it adds, then the Connections page's own section. */
function ConnectionStep({ step }: { step: SetupStep }) {
  const form = (() => {
    switch (step.id) {
      case 'frigate': return <Frigate />;
      case 'immich': return <Immich />;
      case 'media': return <><Plex /><Overseerr /></>;
      case 'music': return <MusicAssistant />;
      case 'mqtt': return <Mqtt />;
      case 'mealie': return <Mealie />;
      default: return null;
    }
  })();
  return (
    <div className="grid gap-sm">
      <p className="m-0">{step.adds} Optional — skip it if you do not use {step.label}.</p>
      {form}
    </div>
  );
}

function PicturesStep() {
  return (
    <div className="grid gap-sm">
      <p className="m-0">
        Make an album and drop a few photos in, or link an Immich album if you connected Immich.
        The screens show them when they rest.
      </p>
      <Pictures />
    </div>
  );
}

function ScreenStep({ onChoose }: { onChoose: () => void }) {
  const card = 'hda-surface grid gap-2xs text-ink no-underline hover:text-accent-text focus-visible:[box-shadow:var(--ring-offset)] focus-visible:outline-none';
  return (
    <div className="grid gap-sm">
      <Note>{t('admin.guide.screen.boards')}</Note>
      <p className="m-0">What is your first screen? Each opens the page that adds it; come back here when you are done.</p>
      <ul className="m-0 grid list-none grid-cols-[repeat(auto-fit,minmax(min(100%,14rem),1fr))] gap-sm p-0">
        <li>
          <a className={card} href="#/screens/add/pi" onClick={onChoose}>
            <strong>A wall screen (Raspberry Pi)</strong>
            <span className="text-sm text-ink-2">A Pi and a screen. A step-by-step guide does the setting up.</span>
          </a>
        </li>
        <li>
          <a className={card} href="#/screens/add/code" onClick={onChoose}>
            <strong>Any screen with a browser, by its code</strong>
            <span className="text-sm text-ink-2">Open this server’s /pair page on it and type the code it shows.</span>
          </a>
        </li>
        <li>
          <a className={card} href="#/screens/add" onClick={onChoose}>
            <strong>A tablet or a browser</strong>
            <span className="text-sm text-ink-2">A tablet or any screen already running a browser.</span>
          </a>
        </li>
        <li>
          <a className={card} href="#/screens/add" onClick={onChoose}>
            <strong>A TV</strong>
            <span className="text-sm text-ink-2">An Android TV or Google TV, set up over the network.</span>
          </a>
        </li>
      </ul>
    </div>
  );
}

type Outcome = 'connected' | 'done' | 'skipped' | 'todo';

/**
 * The summary: what is connected, from each connection's own record — never
 * from the marks, which only say what was chosen — and what was skipped,
 * each with where to set it up later.
 */
function DoneStep({ marks, have }: { marks: Marks; have: Set<string> | null }) {
  const [live, setLive] = useState<Partial<Record<SetupStepId, boolean>> | null>(null);

  useEffect(() => {
    const ask = <T,>(call: () => Promise<T>, ok: (value: T) => boolean) =>
      Promise.resolve().then(call).then(ok).catch(() => false);
    Promise.all([
      ask(api.haStatus, (s) => s.connected),
      ask(api.listRooms, (r) => r.rooms.length > 0),
      ask(api.getFrigate, (s) => s.configured),
      ask(api.getImmich, (s) => s.configured),
      ask(api.getOverseerr, (s) => s.configured),
      ask(api.getMusic, (s) => s.configured),
      ask(api.getMqtt, (s) => s.configured),
      ask(api.getMealie, (s) => s.configured),
    ]).then(([ha, rooms, frigate, immich, media, music, mqtt, mealie]) =>
      setLive({ ha, rooms, frigate, immich, media, music, mqtt, mealie }));
  }, []);

  const outcome = (step: SetupStep): Outcome => {
    if (live?.[step.id]) return step.group === 'connections' || step.id === 'ha' ? 'connected' : 'done';
    const mark = marks[step.id]?.state;
    if (mark === 'skipped') return 'skipped';
    // A connection marked done but not configured was passed over, not done.
    if (mark === 'done' && step.group !== 'connections' && step.id !== 'ha') return 'done';
    return 'todo';
  };
  const words: Record<Outcome, string> = { connected: 'Connected', done: 'Done', skipped: 'Skipped', todo: 'Not set up' };
  const tone: Record<Outcome, 'live' | 'ok' | 'idle'> = { connected: 'live', done: 'ok', skipped: 'idle', todo: 'idle' };
  const rows = SETUP_STEPS.filter((step) => !['welcome', 'done'].includes(step.id) && asked(step, have));

  return (
    <div className="grid gap-sm">
      <p className="m-0">That is the setup. Here is where things stand; anything not set up can be done whenever you like.</p>
      {live === null ? <Empty nothingToDo>Checking what is connected…</Empty> : (
        <ul className="m-0 grid list-none gap-0 p-0" aria-label="Setup summary">
          {rows.map((step) => {
            const result = outcome(step);
            return (
              <li key={step.id} className="flex flex-wrap items-center gap-sm border-b border-rule py-xs last:border-b-0">
                <span className="min-w-0 flex-[1_1_10rem]">{step.label}</span>
                <Chip tone={tone[result]}>{words[result]}</Chip>
                {result === 'skipped' || result === 'todo' ? (
                  <a className="text-sm" href={step.later}>Set up later</a>
                ) : null}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

// --- the guide -------------------------------------------------------------

export function SetupGuide() {
  const [progress, setProgress] = useState<SetupProgress | null>(null);
  const [step, setStep] = useState<SetupStepId>('welcome');
  const [marks, setMarks] = useState<Marks>({});
  const [haReady, setHaReady] = useState(false);
  const [haViaAddon, setHaViaAddon] = useState(false);
  const [status, setStatus] = useState<Feedback>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const moved = useRef(false);
  /** The "What do you have?" answers: which connection steps are asked (null: all). */
  const [have, setHave] = useState<Set<string> | null>(null);
  const saver: HaveSaver = useRef(null);
  /** "Do you use Home Assistant?" answered No (docs/STANDALONE.md): its steps are passed over. */
  const [standalone, setStandalone] = useState(false);
  // Home Assistant already set up (if not answering yet): the question is not asked.
  const [haConfigured, setHaConfigured] = useState(false);

  useEffect(() => {
    api.getSetupProgress()
      .then((saved) => {
        setProgress(saved);
        setStep(saved.current_step);
        setMarks(saved.steps);
      })
      .catch((cause) => {
        // Still usable: the guide starts at Welcome and says why it did not resume.
        setProgress({ current_step: 'welcome', steps: {}, started_at: null, updated_at: null, finished_at: null });
        setLoadError(plainError(cause));
      });
    Promise.resolve().then(api.haStatus).then((ha) => setHaReady(ha.connected)).catch(() => undefined);
    Promise.resolve().then(api.getHave)
      .then((list) => { if (list?.saved) setHave(new Set(list.steps)); })
      .catch(() => undefined);
    Promise.resolve().then(api.getHaConnection).then((ha) => setHaViaAddon(ha.via === 'addon')).catch(() => undefined);
    Promise.resolve().then(api.standalone)
      .then((state) => {
        setStandalone(state?.effective_mode === 'standalone');
        setHaConfigured(Boolean(state?.ha_configured));
      })
      .catch(() => undefined);
  }, []);

  // Focus the step's heading when the step changes (not on first paint), so a
  // keyboard or screen-reader user lands on the new step rather than on a
  // button that has gone.
  useEffect(() => {
    if (!moved.current) return;
    heading.current?.focus();
  }, [step]);

  /** Move to a step, marking the one being left; saved, but never waited on. */
  const go = (target: SetupStepId, mark?: SetupStepState) => {
    moved.current = true;
    const leaving = step;
    setStep(target);
    if (mark) setMarks((current) => ({ ...current, [leaving]: { state: mark, at: new Date().toISOString() } }));
    api.saveSetupProgress({
      current_step: target,
      ...(mark ? { steps: { [leaving]: mark } } : {}),
      ...(target === 'done' ? { finished: true } : {}),
    })
      .then((saved) => {
        setProgress(saved);
        setStatus(null);
      })
      .catch((cause) => setStatus({
        tone: 'error',
        message: `Your place was not saved: ${plainError(cause)} You can carry on.`,
      }));
  };

  /** Next: on "What do you have?" the answers are saved first, and decide the next step. */
  const advance = async (target: SetupStepId) => {
    if (step !== 'have' || !saver.current) { go(target, 'done'); return; }
    const saved = await saver.current();
    if (saved === null) return;
    const chosen = new Set(saved);
    setHave(chosen);
    const from = SETUP_STEPS.findIndex((entry) => entry.id === 'have');
    const after = SETUP_STEPS.slice(from + 1).find((entry) => asked(entry, chosen, standalone));
    go(after?.id ?? target, 'done');
  };

  const startOver = async () => {
    const sure = await confirmDialog({
      title: 'Start setup over?',
      body: 'The guide goes back to Welcome and forgets what was done or skipped. Everything already saved — connections, rooms, people, pictures — stays exactly as it is.',
      action: 'Start over',
    });
    if (!sure) return;
    try {
      const saved = await api.resetSetupProgress();
      moved.current = true;
      setProgress(saved);
      setMarks(saved.steps);
      setStep('welcome');
      setStatus({ tone: 'ok', message: 'Started over. Your saved connections are untouched.' });
    } catch (cause) {
      setStatus({ tone: 'error', message: plainError(cause) });
    }
  };

  if (progress === null) return <Empty nothingToDo>Loading setup…</Empty>;

  const index = SETUP_STEPS.findIndex((entry) => entry.id === step);
  const current = setupStep(step);
  // Steps the answers to "What do you have?" did not ask for are passed over.
  const shown = (entry: SetupStep) => asked(entry, have, standalone);
  const previous = SETUP_STEPS.slice(0, Math.max(0, index)).reverse().find(shown);
  // Forward passes over Home Assistant when the add-on is already connected.
  const following = SETUP_STEPS.slice(index + 1).find((entry) => shown(entry) && !(entry.id === 'ha' && haViaAddon));
  const next = following;
  const groupIndex = SETUP_GROUPS.findIndex((group) => group.id === current.group);
  const inGroup = SETUP_STEPS.filter((entry) => entry.group === current.group && shown(entry));
  const blocked = step === 'ha' && !haReady && !haViaAddon && !standalone;

  const groupState = (group: string): SetupStepState | null => {
    const members = SETUP_STEPS.filter((entry) => entry.group === group && shown(entry));
    if (!members.length) return 'skipped';
    if (members.every((entry) => marks[entry.id]?.state === 'done')) return 'done';
    if (members.every((entry) => marks[entry.id])) return 'skipped';
    return null;
  };

  const body = (() => {
    switch (current.group) {
      case 'welcome': return <Welcome />;
      case 'ha': return (
        <>
          {haViaAddon || haReady || haConfigured ? null : <HaChoice standalone={standalone} onChange={setStandalone} />}
          {standalone ? null : <HaStep onReady={() => setHaReady(true)} viaAddon={haViaAddon} />}
        </>
      );
      case 'rooms': return <RoomsStep />;
      case 'people': return <PeopleStep />;
      case 'have': return <WhatYouHave saver={saver} onSaved={() => undefined} />;
      case 'sources': return <StandaloneSources />;
      case 'connections': return <ConnectionStep key={current.id} step={current} />;
      case 'pictures': return <PicturesStep />;
      case 'screen': return <ScreenStep onChoose={() => go('done', 'done')} />;
      default: return <DoneStep marks={marks} have={have} />;
    }
  })();

  return (
    <Section
      id="setup-guide"
      title="Guided setup"
      hint={`Step ${groupIndex + 1} of ${SETUP_GROUPS.length}. Your place is saved as you go.`}
      actions={<Button size="sm" variant="quiet" onClick={() => void startOver()}>Start setup over</Button>}
    >
      <nav aria-label="Setup steps">
        <ol className="m-0 flex list-none flex-wrap gap-xs p-0">
          {SETUP_GROUPS.map((group, at) => {
            const state = groupState(group.id);
            const first = SETUP_STEPS.find((entry) => entry.group === group.id && shown(entry))
              ?? SETUP_STEPS.find((entry) => entry.group === group.id)!;
            return (
              <li key={group.id}>
                <ChipButton
                  tone={state === 'done' ? 'ok' : 'plain'}
                  pressed={group.id === current.group}
                  aria-current={group.id === current.group ? 'step' : undefined}
                  onClick={() => go(first.id)}
                >
                  {at + 1}. {group.label}
                  {state === 'done' ? <span className="hda-sr-only"> (done)</span> : null}
                  {state === 'skipped' ? <span className="text-ink-2 in-aria-pressed:text-inherit"> · skipped</span> : null}
                </ChipButton>
              </li>
            );
          })}
        </ol>
      </nav>

      {loadError ? <Note tone="alert">{t('admin.guide.loadFailed', { error: loadError })}</Note> : null}

      <div className="grid gap-md">
        <h3 className="hda-h3 focus-visible:outline-none" ref={heading} tabIndex={-1}>
          {current.label}
          {inGroup.length > 1 ? (
            <span className="hda-dim hda-small font-normal">
              {' '}{t('admin.guide.position', { position: inGroup.indexOf(current) + 1, total: inGroup.length })}
            </span>
          ) : null}
        </h3>
        {body}
      </div>

      {step !== 'done' ? (
        <div className="hda-row flex-wrap gap-sm border-t border-rule pt-md">
          {previous ? <Button onClick={() => go(previous.id)}>Back</Button> : null}
          {current.optional && next ? (
            <Button variant="quiet" onClick={() => go(next.id, 'skipped')}>Skip</Button>
          ) : null}
          {step === 'ha' && blocked ? (
            <a className="text-sm" href="#/home">Set up later</a>
          ) : null}
          {next ? (
            <Button
              variant="primary"
              className="ms-auto"
              disabled={blocked}
              title={blocked ? 'Test and save the connection first' : undefined}
              onClick={() => void advance(next.id)}
            >
              {step === 'welcome' ? 'Start' : 'Next'}
            </Button>
          ) : null}
        </div>
      ) : (
        <div className="hda-row flex-wrap gap-sm border-t border-rule pt-md">
          <Button onClick={() => go('screen')}>Back</Button>
          <a className="hda-btn hda-btn--primary ms-auto" href="#/home">Go to Home</a>
        </div>
      )}
      {blocked ? (
        <p className="hda-dim hda-small m-0">Next opens once the connection has passed its test and been saved.</p>
      ) : null}
      <Status status={status} />
    </Section>
  );
}

/** On the Connections page: back into the guide, from the top, keeping every mark. */
export function RunSetupAgain() {
  const [status, setStatus] = useState<Feedback>(null);
  const run = async () => {
    try {
      await api.saveSetupProgress({ current_step: 'welcome', finished: false });
    } catch (cause) {
      // The guide still opens; it just resumes where it was rather than at the top.
      setStatus({ tone: 'error', message: plainError(cause) });
    }
    window.location.hash = '#/settings/guide';
  };
  return (
    <Section
      id="setup-run-again"
      title="Guided setup"
      hint="Walks through Home Assistant, rooms, people, the optional connections and a first screen. Nothing saved is lost."
      actions={<Button size="sm" onClick={() => void run()}>Run setup again</Button>}
    >
      <Status status={status} />
    </Section>
  );
}
