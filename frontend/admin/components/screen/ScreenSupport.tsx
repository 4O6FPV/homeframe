/**
 * Look inside a screen, on its Device tab (#235): the device report (what
 * the screen's computer has and detected, in a scrollable box with Copy and
 * Download) and remote access (SSH), off unless turned on, for a chosen time.
 *
 * Loaded on demand (ScreenPage's Device tab asks for it), so none of this is
 * in the admin's first download. Only a Pi or PC screen with Homeframe's own
 * agent has it.
 *
 * The one-time password is in the answer to "Turn on" and held in this
 * component's state only: shown once, gone when the section closes.
 */

import { useCallback, useEffect, useRef, useState } from 'react';

import type { PanelInfo } from '../../api';
import {
  screenSupportApi, type DeviceReport, type RemoteAccess, type SupportView,
} from '../../api/screenSupport';
import { formatTime } from '../../../src/core/format.js';
import { sentence } from '../../lib/sentence';
import { hasMessage, t } from '../../../src/core/i18n.js';
import { duration, whenWords } from '../../lib/deviceHealth';
import { useAction } from '../action';
import { HelpLink } from '../help/HelpSheet';
import { Button, Segmented, Select, Status, StatusWord, Textarea } from '../ui/ad';

/** How often a running report or a pending change is asked after, and for how long. */
export const POLL_MS = 1500;
const REPORT_TRIES = 32;
const SSH_TRIES = 400;
const HOURS = [1, 4, 12, 24];
const UNTIL_OFF = 'off';

/** The report as one text: what Copy and Download hand over. */
export function reportText(report: DeviceReport): string {
  const parts = (report.sections ?? []).map(
    (section) => `== ${t(`admin.support.section.${section.id}`)} ==\n${section.text}`,
  );
  return `${t('admin.support.report.fileTitle')}\n\n${parts.join('\n\n')}\n`;
}

/** Why remote access failed or was refused, in words. */
export function whyWords(reason: string | null | undefined): string {
  const key = `admin.support.ssh.why.${reason ?? ''}`;
  return hasMessage(key) ? t(key) : t('admin.support.ssh.why.other', { why: reason ?? '?' });
}

function download(name: string, text: string): void {
  const url = URL.createObjectURL(new Blob([text], { type: 'text/plain' }));
  const link = document.createElement('a');
  link.href = url;
  link.download = name;
  document.body.append(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

const wait = (ms: number) => new Promise((resolve) => { setTimeout(resolve, ms); });

export default function ScreenSupport({ panel }: { panel: PanelInfo }) {
  const [view, setView] = useState<SupportView | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const alive = useRef(true);

  const load = useCallback(async () => {
    try {
      const next = await screenSupportApi.get(panel.id);
      if (!alive.current) return null;
      setView(next);
      setFailed(null);
      return next;
    } catch (cause) {
      if (alive.current) setFailed((cause as Error).message);
      return null;
    }
  }, [panel.id]);
  useEffect(() => {
    alive.current = true;
    void load();
    return () => { alive.current = false; };
  }, [load]);

  let body: React.ReactNode;
  if (failed) body = <Status status={{ tone: 'error', message: failed }} />;
  else if (!view) body = <p className="hda-dim m-0">{t('admin.support.loading')}</p>;
  else {
    const can = view.connected && view.supported !== false;
    body = (
      <>
        {view.ssh.state === 'on' ? (
          <p className="m-0" data-support-indicator=""><StatusWord tone="warn">{t('admin.support.ssh.indicator')}</StatusWord></p>
        ) : null}
        <p className="hda-dim m-0 max-w-(--measure) text-sm">{t('admin.support.intro')}</p>
        {view.supported === false
          ? <p className="m-0"><StatusWord tone="warn">{t('admin.support.tooOld')}</StatusWord></p>
          : !view.connected
            ? <p className="m-0"><StatusWord tone="warn">{t('admin.support.offline')}</StatusWord></p>
            : null}
        <Report panelId={panel.id} first={view.report} can={can} alive={alive} />
        <Ssh panelId={panel.id} view={view} can={can} alive={alive} reload={load} />
        <p className="m-0 text-sm"><HelpLink article="look-inside-a-screen">{t('admin.support.help')}</HelpLink></p>
      </>
    );
  }
  return (
    <section className="hda-stack" data-support="" aria-labelledby="support-title">
      <h3 className="hda-h3" id="support-title">{t('admin.support.title')}</h3>
      {body}
    </section>
  );
}

type Alive = React.MutableRefObject<boolean>;

function Report({ panelId, first, can, alive }: { panelId: string; first: DeviceReport | null; can: boolean; alive: Alive }) {
  const [report, setReport] = useState<DeviceReport | null>(first);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState<boolean | null>(null);
  const running = report?.state === 'running';

  const ask = async () => {
    setError(null);
    setCopied(null);
    try {
      let now: DeviceReport | null = await screenSupportApi.startReport(panelId);
      if (alive.current) setReport(now);
      for (let i = 0; i < REPORT_TRIES && alive.current && now?.state === 'running'; i += 1) {
        await wait(POLL_MS);
        now = (await screenSupportApi.report(panelId)).report;
        if (alive.current) setReport(now);
      }
    } catch (cause) {
      if (alive.current) { setError((cause as Error).message); setReport(null); }
    }
  };

  const done = report?.state === 'done' ? report : null;
  const text = done?.ok ? reportText(done) : '';
  return (
    <div className="hda-stack" data-support-report="">
      <h3 className="hda-h3">{t('admin.support.report.title')}</h3>
      <p className="hda-dim m-0 max-w-(--measure) text-sm">{t('admin.support.report.intro')}</p>
      <div className="hda-row flex-wrap gap-sm">
        <Button disabled={!can || running} state={running ? 'loading' : 'idle'} onClick={() => void ask()}>
          {t(done?.ok ? 'admin.support.report.again' : 'admin.support.report.get')}
        </Button>
        {done?.ok ? (
          <>
            <Button
              onClick={() => { navigator.clipboard?.writeText(text).then(() => setCopied(true), () => setCopied(false)); }}
            >
              {t('admin.support.report.copy')}
            </Button>
            <Button onClick={() => download('homeframe-device-report.txt', text)}>{t('admin.support.report.download')}</Button>
          </>
        ) : null}
        {copied !== null
          ? <span role="status">{t(copied ? 'admin.support.report.copied' : 'admin.support.report.copyFailed')}</span>
          : null}
      </div>
      {running ? <p className="hda-dim m-0" role="status">{t('admin.support.report.running')}</p> : null}
      {error ? <Status status={{ tone: 'error', message: error }} /> : null}
      {done && !done.ok ? (
        <p className="m-0" role="status" data-support-report-failed={done.result ?? 'failed'}>
          <StatusWord tone="alert">
            {t(`admin.support.report.failed.${['busy', 'no_answer'].includes(done.result ?? '') ? done.result : 'failed'}`)}
          </StatusWord>
        </p>
      ) : null}
      {done?.ok ? (
        <>
          <p className="hda-dim m-0 text-sm">
            {t('admin.support.report.at', { when: whenWords(done.at) ?? '', version: done.agent_version ?? '?' })}
          </p>
          <div
            className="max-h-105 overflow-auto rounded-(--radius-chip) border border-rule bg-paper-3 p-sm"
            role="region"
            tabIndex={0}
            aria-label={t('admin.support.report.box')}
            data-support-report-box=""
          >
            {(done.sections ?? []).map((section) => (
              <div key={section.id} data-support-section={section.id}>
                <h4 className="m-0 mt-xs text-sm font-semibold">{t(`admin.support.section.${section.id}`)}</h4>
                <pre className="m-0 mb-sm font-mono text-xs/[1.45] break-words whitespace-pre-wrap" dir="ltr">{section.text}</pre>
              </div>
            ))}
          </div>
        </>
      ) : null}
    </div>
  );
}

function leftSeconds(until: string | null): number | null {
  if (!until) return null;
  const at = Date.parse(until);
  return Number.isNaN(at) ? null : Math.max(0, Math.round((at - Date.now()) / 1000));
}

function Ssh({ panelId, view, can, alive, reload }: {
  panelId: string; view: SupportView; can: boolean; alive: Alive; reload: () => Promise<SupportView | null>;
}) {
  const ssh: RemoteAccess = view.ssh;
  const { status, run, busy } = useAction();
  const [how, setHow] = useState<'key' | 'password'>('key');
  const [key, setKey] = useState('');
  const [length, setLength] = useState('1');
  const [password, setPassword] = useState<string | null>(null);
  const [copied, setCopied] = useState<boolean | null>(null);
  const [, tick] = useState(0);
  const following = useRef(false);

  // Follow a change the screen is still making, and the clock while it is on.
  const follow = useCallback(async (settled: (now: RemoteAccess) => boolean) => {
    if (following.current) return;
    following.current = true;
    try {
      for (let i = 0; i < SSH_TRIES && alive.current; i += 1) {
        await wait(POLL_MS);
        const next = await reload();
        if (next && settled(next.ssh)) return;
      }
    } finally {
      following.current = false;
    }
  }, [alive, reload]);
  const waiting = ssh.state === 'installing' || ssh.pending === 'off';
  useEffect(() => {
    if (waiting) void follow((now) => now.state !== 'installing' && now.pending !== 'off');
  }, [waiting, follow]);
  useEffect(() => {
    if (ssh.state !== 'on' || !ssh.until) return undefined;
    const timer = window.setInterval(() => {
      tick((n) => n + 1);
      if (leftSeconds(ssh.until) === 0) void reload();
    }, 20_000);
    return () => window.clearInterval(timer);
  }, [ssh.state, ssh.until, reload]);

  const turnOn = () => {
    setPassword(null);
    setCopied(null);
    void run(t('admin.support.ssh.turningOn'), async () => {
      const untilOff = how === 'key' && length === UNTIL_OFF;
      const answer = await screenSupportApi.sshOn(panelId, {
        ...(how === 'key' ? { public_key: key.trim() } : {}),
        ...(untilOff ? { until_off: true } : { hours: Number(length === UNTIL_OFF ? '1' : length) }),
      });
      if (answer.password) setPassword(answer.password);
      setKey('');
      await reload();
      return t(answer.delivered ? 'admin.support.ssh.asked' : 'admin.support.ssh.undelivered');
    });
  };
  const turnOff = () => {
    void run(t('admin.support.ssh.turningOff'), async () => {
      const answer = await screenSupportApi.sshOff(panelId);
      setPassword(null);
      await reload();
      return t(answer.delivered ? 'admin.support.ssh.offAsked' : 'admin.support.ssh.undelivered');
    });
  };

  const tone = ssh.state === 'on' ? 'warn' : ssh.state === 'failed' ? 'alert' : 'idle';
  const left = leftSeconds(ssh.until);
  const address = ssh.address || t('admin.support.ssh.noAddress');
  return (
    <div className="hda-stack" data-support-ssh={ssh.state}>
      <h3 className="hda-h3">{t('admin.support.ssh.title')}</h3>
      <p className="hda-dim m-0 max-w-(--measure) text-sm">{t('admin.support.ssh.intro', { user: ssh.user })}</p>
      <p className="m-0" role="status"><StatusWord tone={tone}>{t(`admin.support.ssh.state.${ssh.state}`)}</StatusWord></p>
      {ssh.state === 'installing' ? <p className="hda-dim m-0 max-w-(--measure)">{t('admin.support.ssh.installing')}</p> : null}
      {ssh.state === 'failed' ? (
        <p className="m-0 max-w-(--measure)" data-support-ssh-why={ssh.reason ?? ''}>
          {t('admin.support.ssh.failed', { why: whyWords(ssh.reason) })}
        </p>
      ) : null}
      {ssh.state === 'on' && ssh.refused
        ? <p className="m-0 max-w-(--measure)">{t('admin.support.ssh.refused', { why: whyWords(ssh.refused) })}</p> : null}
      {password ? (
        <div className="grid gap-2xs" data-support-password="">
          <p className="m-0 font-semibold">{t('admin.support.ssh.password.title')}</p>
          <div className="hda-row flex-wrap gap-sm">
            <code className="font-mono text-base" dir="ltr">{password}</code>
            <Button
              size="sm"
              onClick={() => { navigator.clipboard?.writeText(password).then(() => setCopied(true), () => setCopied(false)); }}
            >
              {t('admin.support.report.copy')}
            </Button>
            {copied ? <span role="status">{t('admin.support.report.copied')}</span> : null}
          </div>
          <p className="hda-dim m-0 text-sm">{t('admin.support.ssh.password.once')}</p>
        </div>
      ) : null}
      {ssh.state === 'on' ? (
        <div className="grid gap-2xs">
          <p className="m-0">
            {t('admin.support.ssh.command')}{' '}
            <code className="font-mono" dir="ltr" data-support-command="">ssh {ssh.user}@{address}</code>
            {ssh.host ? (
              <> {sentence('admin.support.ssh.command.host', { command: <code className="font-mono" dir="ltr">ssh {ssh.user}@{ssh.host}.local</code> })}</>
            ) : null}
          </p>
          <p className="hda-dim m-0 text-sm">
            {ssh.method ? `${t(`admin.support.ssh.method.${ssh.method}`)} ` : ''}
            {ssh.until && left !== null
              ? t('admin.support.ssh.until', { time: formatTime(new Date(ssh.until)), left: duration(Math.max(60, left)) })
              : t('admin.support.ssh.untilOff.on')}
          </p>
          {ssh.reason === 'no_answer' ? <p className="m-0">{t('admin.support.ssh.off.noAnswer')}</p> : null}
          <div className="hda-row">
            <Button disabled={busy || !view.connected || ssh.pending === 'off'} onClick={turnOff}>{t('admin.support.ssh.turnOff')}</Button>
          </div>
        </div>
      ) : null}
      {ssh.state === 'off' || ssh.state === 'failed' ? (
        <div className="hda-stack">
          <Segmented
            label={t('admin.support.ssh.how')}
            value={how}
            onChange={(next) => { setHow(next); if (next === 'password' && length === UNTIL_OFF) setLength('1'); }}
            options={[
              { value: 'key', label: t('admin.support.ssh.how.key') },
              { value: 'password', label: t('admin.support.ssh.how.password') },
            ]}
          />
          {how === 'key' ? (
            <div className="hda-frow">
              <label className="hda-frow__label" htmlFor="support-key">{t('admin.support.ssh.key')}</label>
              <div className="hda-frow__control grid gap-2xs">
                <Textarea
                  id="support-key"
                  mono
                  rows={3}
                  value={key}
                  spellCheck={false}
                  autoComplete="off"
                  placeholder="ssh-ed25519 AAAA…"
                  onChange={(event) => setKey(event.target.value)}
                />
                <p className="hda-frow__from m-0">{t('admin.support.ssh.key.hint')}</p>
              </div>
            </div>
          ) : <p className="hda-dim m-0 max-w-(--measure) text-sm">{t('admin.support.ssh.password.hint')}</p>}
          <div className="hda-frow">
            <label className="hda-frow__label" htmlFor="support-length">{t('admin.support.ssh.for')}</label>
            <div className="hda-frow__control">
              <Select id="support-length" value={length} onChange={(event) => setLength(event.target.value)}>
                {HOURS.filter((hours) => hours <= view.max_hours).map((hours) => (
                  <option key={hours} value={String(hours)}>{t('admin.support.ssh.hours', { count: hours })}</option>
                ))}
                {how === 'key' ? <option value={UNTIL_OFF}>{t('admin.support.ssh.untilOff')}</option> : null}
              </Select>
            </div>
          </div>
          <div className="hda-row">
            <Button disabled={busy || !can || (how === 'key' && !key.trim())} onClick={turnOn}>{t('admin.support.ssh.turnOn')}</Button>
          </div>
        </div>
      ) : null}
      <Status status={status} />
    </div>
  );
}
