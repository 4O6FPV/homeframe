/**
 * One screen on the Device health page (#123): its verdict, the facts a
 * person managing it wants (last seen, board, drawing, versions, Wi-Fi,
 * battery, temperature, storage, uptime, the last problem and restarts),
 * and its actions: Diagnose first, then Restart, Refresh, Update and Report a
 * problem, each only where this kind of screen can do it.
 *
 * Refresh and Update use the calls the rest of the admin already makes (a
 * panel's reload, a TV's command, the screen software and app updates);
 * Restart and Diagnose are api/device_health.py's.
 */

import { useState, type ReactNode } from 'react';

import { api, type Diagnosis as Found, type ScreenHealth } from '../../api';
import { tvHub } from '../../tvhub';
import { KIND_WORDS } from '../../lib/houseStatus';
import {
  batteryWords, errorWords, restartsWords, seenWords, storageWords, tempWords, uptimeWords, versionWords,
  whenWords, wifiWords,
} from '../../lib/deviceHealth';
import { t } from '../../../src/core/i18n.js';
import { useAction } from '../action';
import { Button, Status, StatusWord } from '../ui/ad';
import { confirmDialog } from '../ui/confirm';
import { Diagnosis } from './Diagnosis';

/** The facts, in the order a person reads them; a fact the screen did not report is left out. */
function facts(screen: ScreenHealth): Array<[string, string, ReactNode]> {
  const { vitals, software } = screen;
  const rows: Array<[string, string, ReactNode | null]> = [
    ['seen', t('admin.health.fact.lastSeen'), seenWords(screen)],
    ['board', t('admin.health.fact.board'), screen.board ? (screen.board.name ?? screen.board.id) : (
      screen.source === 'tv' ? null : t('admin.health.board.none')
    )],
    ['drawing', t('admin.health.fact.drawing'), screen.drawing === null ? null : (
      screen.drawing ? t('admin.health.drawing.yes') : <StatusWord tone="alert">{t('admin.health.drawing.no')}</StatusWord>
    )],
    [
      'version',
      software.label === 'agent' ? t('admin.health.fact.agent') : t('admin.health.fact.app'),
      software.behind && !software.via_play
        ? <StatusWord tone="warn">{versionWords(software)}</StatusWord>
        : versionWords(software),
    ],
    ['updated', t('admin.health.fact.updated'), whenWords(software.updated_at)],
    ['wifi', t('admin.health.fact.wifi'), wifiWords(vitals)],
    ['battery', t('admin.health.fact.battery'), batteryWords(vitals)],
    ['temp', t('admin.health.fact.temp'), tempWords(vitals)],
    ['storage', t('admin.health.fact.storage'), storageWords(vitals)],
    ['uptime', t('admin.health.fact.uptime'), uptimeWords(vitals)],
    ['error', t('admin.health.fact.error'), errorWords(screen.last_error)],
    ['restarts', t('admin.health.fact.restarts'), restartsWords(screen.restarts)],
    ['remote', t('admin.health.fact.remote'), screen.remote_access ? t('admin.health.remote.on') : null],
  ];
  return rows.filter((row): row is [string, string, ReactNode] => row[2] !== null && row[2] !== '');
}

export function HealthCard({ screen, roomName, onChanged }: {
  screen: ScreenHealth;
  roomName: string | null;
  onChanged: () => void;
}) {
  const [found, setFound] = useState(null as Found | null);
  const [diagnosing, setDiagnosing] = useState(false);
  const [diagnoseError, setDiagnoseError] = useState(null as string | null);
  const { status, run, busy } = useAction();
  const { name } = screen;

  async function diagnose() {
    setDiagnosing(true);
    setDiagnoseError(null);
    try {
      setFound(await api.diagnose(screen.source, screen.id));
    } catch (cause) {
      setDiagnoseError(t('admin.health.diagnose.error', { message: (cause as Error).message }));
    } finally {
      setDiagnosing(false);
    }
  }

  async function restart() {
    const how = screen.source === 'tv' ? 'tv_app' : screen.kind === 'tablet' ? 'tablet_app' : 'browser';
    if (!(await confirmDialog({
      title: t('admin.health.restart.title', { name }),
      body: t(`admin.health.restart.body.${how}`),
      action: t('admin.health.action.restart'),
    }))) return;
    void run(t('admin.health.restart.working'), async () => {
      const done = await api.restartDevice(screen.source, screen.id);
      onChanged();
      return t(`admin.health.restart.done.${done.how}`, { name });
    });
  }

  function refresh() {
    void run(t('admin.health.refresh.working'), async () => {
      if (screen.source === 'tv') {
        const { sent } = await tvHub.command(screen.id, 'reload_config');
        return t(sent.length ? 'admin.health.refresh.tv' : 'admin.health.refresh.tvOffline', { name });
      }
      const { delivered } = await api.reloadPanel(screen.id);
      return t(delivered ? 'admin.screen.reload.done' : 'admin.screen.reload.offline', { name });
    });
  }

  function update() {
    void run(t('admin.health.update.working'), async () => {
      if (screen.source === 'tv') {
        const { queued } = await tvHub.deployWhenIdle([screen.id]);
        onChanged();
        return t(queued.includes(screen.id) ? 'admin.health.update.queued' : 'admin.health.update.notQueued', { name });
      }
      if (screen.kind === 'tablet') {
        const { queued } = await api.tabletUpdateWhenIdle([screen.id]);
        onChanged();
        return t(queued.includes(screen.id) ? 'admin.health.update.queued' : 'admin.health.update.notQueued', { name });
      }
      const asked = await api.updateScreen(screen.id);
      onChanged();
      return t('admin.health.update.pi', { name, version: asked.version });
    });
  }

  const label = (action: string) => t('admin.health.action.label', { action, name });
  const where = [KIND_WORDS[screen.kind], roomName ?? t('admin.health.noRoom')].join(' · ');
  return (
    <article
      className="hda-surface hda-surface--tight grid content-start gap-sm"
      aria-label={name}
      data-health-screen={`${screen.source}:${screen.id}`}
      data-state={screen.status.state}
    >
      <header className="hda-row items-start gap-sm">
        <div className="grid min-w-0 gap-3xs">
          {/* In a span, so the link stays inline text, not a block-sized target. */}
          <span className="font-semibold [overflow-wrap:anywhere]">
            <a href={screen.href} dir="auto" aria-label={t('admin.health.open', { name })}>{name}</a>
          </span>
          <span className="text-xs text-ink-2">{where}</span>
        </div>
        <span className="hda-grow" />
        <StatusWord tone={screen.status.tone}>{screen.status.word}</StatusWord>
      </header>
      <p className="m-0 text-sm text-ink-2">{screen.status.detail}</p>
      <dl className="m-0 grid grid-cols-[auto_minmax(0,1fr)] gap-x-sm gap-y-3xs text-sm [&_dd]:m-0 [&_dd]:[overflow-wrap:anywhere] [&_dt]:text-ink-2">
        {facts(screen).map(([key, term, value]) => (
          <div key={key} className="contents" data-fact={key}>
            <dt>{term}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
      {screen.last_error?.text ? (
        <p className="m-0 font-mono text-xs text-ink-2 [overflow-wrap:anywhere]" data-error-text="">{screen.last_error.text}</p>
      ) : null}
      <div className="hda-row flex-wrap gap-xs">
        <Button size="sm" variant="primary" state={diagnosing ? 'loading' : 'idle'} onClick={() => void diagnose()}
          aria-label={label(t('admin.health.diagnose.action'))}>
          {diagnosing ? t('admin.health.diagnose.running') : t('admin.health.diagnose.action')}
        </Button>
        {screen.actions.restart && screen.actions.restart_needs_update ? (
          // An agent too old to restart its browser on request: the button
          // stays in view, unavailable, with why, rather than doing nothing.
          <Button size="sm" findable disabled aria-label={label(t('admin.health.action.restart'))}
            aria-describedby={`restart-why-${screen.source}-${screen.id}`}>
            {t('admin.health.action.restart')}
          </Button>
        ) : screen.actions.restart ? (
          <Button size="sm" disabled={busy} onClick={() => void restart()} aria-label={label(t('admin.health.action.restart'))}>
            {t('admin.health.action.restart')}
          </Button>
        ) : null}
        {screen.actions.refresh ? (
          <Button size="sm" disabled={busy} onClick={refresh} aria-label={label(t('admin.health.action.refresh'))}>
            {t('admin.health.action.refresh')}
          </Button>
        ) : null}
        {screen.actions.update ? (
          <Button size="sm" disabled={busy} onClick={update} aria-label={label(t('admin.health.action.update'))}>
            {t('admin.health.action.update')}
          </Button>
        ) : null}
        <a className="hda-btn hda-btn--sm hda-btn--quiet" href="#/settings/system">{t('admin.health.action.report')}</a>
      </div>
      {screen.actions.restart && screen.actions.restart_needs_update ? (
        <p className="m-0 text-xs text-ink-2" id={`restart-why-${screen.source}-${screen.id}`} data-restart-needs-update="">
          {t('admin.health.restart.needsUpdate')}
        </p>
      ) : null}
      <Status status={diagnoseError ? { tone: 'error', message: diagnoseError } : status} />
      {found ? (
        <Diagnosis
          found={found}
          name={name}
          busy={diagnosing}
          onAgain={() => void diagnose()}
          onClose={() => setFound(null)}
        />
      ) : null}
    </article>
  );
}
