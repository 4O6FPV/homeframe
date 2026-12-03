/**
 * Installing, then seeing it work.
 *
 * The install runs on the server (api/provision.py) and is followed here by
 * polling: every step is listed from the start and ticked as the installer's
 * own markers arrive, so nothing moves that has not happened. It signs in
 * with this server's key, so "Try again" needs nothing typed — and is safe,
 * because install.sh is idempotent. Leaving and coming back picks up the job
 * the server is still running.
 *
 * Done is not "the script finished": it is the agent checking in, the page
 * reporting, and a picture of the glass the person agrees is what they see.
 */

import { useCallback, useEffect, useRef, useState } from 'react';

import { api, ApiError, type PanelInfo } from '../../api';
import { INSTALL_POLL_MS, PATIENCE_MS, VERIFY_MS, plainError } from '../../lib/piSetup';
import type { InstallJob, InstallStage } from '../../types';
import { Button, Check, Note } from '../ui/ad';
import { Step, type StepProps } from './common';

const MARK: Record<InstallStage['state'], string> = { waiting: '', running: '…', done: ' ✓', failed: ' ✕' };

export function InstallStep({ number, saved, update, go, onInstalled }: StepProps & { onInstalled?: () => void }) {
  const [job, setJob] = useState<InstallJob | null>(null);
  const [error, setError] = useState<string | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const panelId = saved.panelId ?? '';
  const fresh = Boolean(saved.newPi);

  const follow = useCallback(() => {
    let misses = 0;
    const poll = async () => {
      try {
        const next = await api.installStatus(panelId);
        misses = 0;
        setJob(next);
        if (next.state !== 'running') {
          if (next.state === 'done') onInstalled?.();
          return;
        }
      } catch (cause) {
        misses += 1;
        if ((cause instanceof ApiError && cause.status === 404) || misses >= 10) {
          setError('Lost track of the install (the server may have restarted). It is safe to start it again.');
          setJob(null);
          return;
        }
      }
      timer.current = setTimeout(() => void poll(), INSTALL_POLL_MS);
    };
    clearTimeout(timer.current);
    timer.current = setTimeout(() => void poll(), INSTALL_POLL_MS);
  }, [panelId, onInstalled]);

  // Back on this step: the server may still be running (or have finished) it.
  useEffect(() => {
    api.installStatus(panelId)
      .then((current) => {
        setJob(current);
        if (current.state === 'running') follow();
      })
      .catch(() => undefined);
    return () => clearTimeout(timer.current);
  }, [panelId, follow]);

  const start = async () => {
    setError(null);
    try {
      setJob(await api.installAgent({
        host: saved.host ?? '',
        user: saved.user ?? '',
        use_server_key: true,
        panel_id: panelId,
        ...(saved.rotate !== undefined ? { rotate: saved.rotate, ...(saved.flip ? { flip: true } : {}) } : {}),
        ...(saved.timezone ? { timezone: saved.timezone } : {}),
        reboot: Boolean(saved.reboot),
        ...(saved.replaceDesktop ? { replace_desktop: true } : {}),
      }));
      follow();
    } catch (cause) {
      const detail = cause instanceof ApiError ? cause.message : String(cause);
      setError(plainError('', detail));
    }
  };

  const running = job?.state === 'running';
  const stages = job?.stages ?? [];
  const failedJob = job?.state === 'failed' || job?.state === 'finished-with-warnings';
  return (
    <Step
      number={number}
      title="Install"
      lines={fresh
        ? ['This puts the screen software on the Pi and sets it to start by itself. It takes 5 to 15 minutes; you can leave this page and come back.',
          'When it finishes, the Pi restarts once, to prove the screen comes up on its own.']
        : ['This updates the screen software on the Pi. It keeps the Pi\'s settings.',
          'At the end the screen goes blank for a few seconds while it restarts.']}
      back={running ? undefined : () => go('room')}
      next={job?.state === 'done' ? () => go('verify') : undefined}
    >
      {!fresh && !job && (
        <Check
          label="Also restart the Pi at the end (the screen is dark for about a minute)"
          checked={Boolean(saved.reboot)}
          onChange={(event) => update({ reboot: event.target.checked })}
        />
      )}
      {stages.length > 0 && (
        <ol className="m-0 grid gap-2xs ps-[1.4em] text-sm text-ink-2" aria-live="polite" aria-label="Install progress">
          {stages.map((stage) => (
            <li key={stage.id} className={stage.state === 'running' ? 'text-ink' : undefined} data-progress={stage.state}>
              {stage.label}{MARK[stage.state]}
            </li>
          ))}
        </ol>
      )}
      {job?.state === 'done' && <Note tone="ok"><strong>Installed.</strong> Next, check the screen.</Note>}
      {job?.state === 'failed' && <Note tone="alert">{plainError(job.code ?? '', job.error ?? '')}</Note>}
      {job?.state === 'finished-with-warnings' && (
        <Note tone="alert">The software is installed but did not start. Try again; if it happens twice, the details below are what a helper needs.</Note>
      )}
      {error && <Note tone="alert">{error}</Note>}
      {(failedJob || (job?.result?.warnings.length ?? 0) > 0) && (
        <details className="text-sm text-ink-2">
          <summary>Details for a helper</summary>
          {job?.error && <pre className="m-0 whitespace-pre-wrap text-xs">{job.error}</pre>}
          <ul className="m-0 ps-[1.2em]">{job?.result?.warnings.map((line) => <li key={line}>{line}</li>)}</ul>
        </details>
      )}
      {job?.state !== 'done' && (
        <div className="hda-row">
          <Button variant="primary" disabled={running || !panelId} state={running ? 'loading' : 'idle'} onClick={() => void start()}>
            {running ? `Installing… ${Math.round(job?.elapsed_seconds ?? 0)}s` : failedJob || error ? 'Try again' : 'Install'}
          </Button>
        </div>
      )}
    </Step>
  );
}

type Shot = { url: string; takenAt: string };

/** Asks for a picture of the glass and waits (up to half a minute) for a new one. */
async function freshScreenshot(id: string): Promise<Shot | null> {
  const before = (await api.fetchScreenshot(id).catch(() => null));
  if (before) URL.revokeObjectURL(before.url);
  await api.requestScreenshot(id);
  for (let tries = 0; tries < 15; tries += 1) {
    await new Promise((resolve) => { setTimeout(resolve, 2000); });
    const next = await api.fetchScreenshot(id).catch(() => null);
    if (next && next.takenAt !== before?.takenAt) return next;
    if (next) URL.revokeObjectURL(next.url);
  }
  return null;
}

export function VerifyStep({ number, saved, go, onDone }: StepProps & { onDone: () => void }) {
  const [panel, setPanel] = useState<PanelInfo | null>(null);
  const [checks, setChecks] = useState({ agent: false, page: false });
  const [late, setLate] = useState(false);
  const [round, setRound] = useState(0);
  const [shot, setShot] = useState<Shot | null>(null);
  const [shotFailed, setShotFailed] = useState(false);
  const [wrong, setWrong] = useState(false);
  const id = saved.panelId ?? '';

  useEffect(() => {
    let live = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let baseline: { agent?: string | null; page?: string | null } | null = null;
    const seen = { agent: false, page: false };
    const started = Date.now();
    setLate(false);
    setChecks({ agent: false, page: false });
    const poll = async () => {
      let found: PanelInfo | undefined;
      try {
        found = (await api.listPanels()).panels.find((entry) => entry.id === id);
      } catch {
        // A blip while the server restarts is not the Pi's answer; ask again.
      }
      if (!live) return;
      if (found) {
        setPanel(found);
        // "Checked in" means a report that arrived while this step watched:
        // one from before the Pi restarted proves nothing about after.
        baseline ??= { agent: found.agent_last_seen ?? null, page: found.browser_report?.reported_at ?? null };
        seen.agent ||= Boolean(found.online) && (found.agent_last_seen ?? null) !== baseline.agent;
        seen.page ||= Boolean(found.browser_report) && (found.browser_report?.reported_at ?? null) !== baseline.page;
        setChecks({ ...seen });
        if (seen.agent && seen.page) return;
      }
      if (Date.now() - started >= PATIENCE_MS) {
        setLate(true);
        return;
      }
      timer = setTimeout(() => void poll(), VERIFY_MS);
    };
    void poll();
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [id, round]);

  const arrived = checks.agent && checks.page;

  useEffect(() => {
    if (!arrived) return undefined;
    let live = true;
    setShotFailed(false);
    freshScreenshot(id)
      .then((next) => {
        if (!live) { if (next) URL.revokeObjectURL(next.url); return; }
        if (next) setShot(next);
        else setShotFailed(true);
      })
      .catch(() => { if (live) setShotFailed(true); });
    return () => { live = false; };
  }, [arrived, id, round]);
  useEffect(() => () => { if (shot) URL.revokeObjectURL(shot.url); }, [shot]);

  const mark = (ok: boolean) => (ok ? ' ✓' : '…');
  return (
    <Step number={number} title="Check the screen" lines={['Waiting for the Pi to start up and show its board. After a restart this takes a minute or two.']}>
      <ol className="m-0 grid gap-2xs ps-[1.4em] text-sm text-ink-2" aria-live="polite" aria-label="Checks">
        <li data-progress={checks.agent ? 'done' : 'running'}>The Pi checked in with this server{mark(checks.agent)}</li>
        <li data-progress={checks.page ? 'done' : 'running'}>The screen is showing its board{mark(checks.page)}</li>
      </ol>
      {late && !arrived && (
        <>
          <Note tone="alert">
            {panel?.name || 'The screen'} has not checked in yet. Check the Pi has power and the screen is on. If it is
            still dark after a few minutes, unplug the Pi's power for ten seconds and plug it back in.
          </Note>
          <div className="hda-row">
            <Button onClick={() => setRound((value) => value + 1)}>Check again</Button>
            <Button variant="quiet" onClick={() => go('install')}>Back to Install</Button>
          </div>
        </>
      )}
      {arrived && !shot && !shotFailed && <Note>Taking a picture of the screen…</Note>}
      {shotFailed && <Note>The screen did not send a picture. If it shows your board, it is working.</Note>}
      {shot && (
        <figure className="m-0 grid gap-2xs">
          <img src={shot.url} alt="What the screen is showing" className="max-w-full rounded border border-line" />
          <figcaption className="text-sm text-ink">Is this what is on the screen?</figcaption>
        </figure>
      )}
      {arrived && (shot || shotFailed) && (
        <div className="hda-row">
          <Button variant="primary" onClick={onDone}>Yes, it is working</Button>
          <Button variant="quiet" onClick={() => setWrong(true)}>No</Button>
        </div>
      )}
      {wrong && (
        <Note tone="accent">
          Sideways or upside down: go back to <strong>Check the Pi</strong>, pick another turn, and install again.
          Blank, or showing text: wait a minute (a first start is slower), then <Button size="tiny" onClick={() => { setWrong(false); setShot(null); setRound((value) => value + 1); }}>check again</Button>.
          Still wrong: unplug the Pi's power for ten seconds and plug it back in.
          <div className="hda-row mt-xs">
            <Button size="tiny" onClick={() => go('check')}>Back to Check the Pi</Button>
          </div>
        </Note>
      )}
    </Step>
  );
}
