/**
 * Settings → System → Updates: the server, the wall screens (Raspberry Pi and mini PC), and the
 * TV and tablet apps in one place (backend api/updates.py).
 *
 * How the server updates depends on how it was installed:
 * - the Home Assistant add-on: Home Assistant does it; we show its version
 *   and link to the add-on's page there;
 * - Docker: once a day (unless off) the server asks GitHub for the newest
 *   release. One tap installs it only when the owner runs the optional
 *   updater helper (docs/help/server-updates.md); otherwise we show the
 *   lines to type. The helper also offers "Roll back".
 * - built from source: the same check, and `git pull` lines.
 */

import { useCallback, useEffect, useState } from 'react';

import { api, type DeviceApp, type ServerUpdateState, type UpdateCentre as Centre, type UpdatePolicy } from '../../api';
import { t, formatLocale } from '../../../src/core/i18n.js';
import { isolate } from '../../../src/core/format.js';
import { scrollBehavior } from '../../../src/core/motion.js';
import { useAction } from '../action';
import { HelpLink } from '../help/HelpSheet';
import { Section } from '../Shell';
import { Advanced, Button, Chip, Empty, Note, Segmented, Status, StatusWord, Table } from '../ui/ad';
import { confirmDialog } from '../ui/confirm';

const WORKING_POLL_MS = 5_000;

const CODE = 'm-0 max-h-65 overflow-auto rounded-(--radius-chip) border border-rule bg-paper-3 p-xs font-mono text-xs/[1.45] break-words whitespace-pre-wrap';

function when(seconds: number | null | undefined): string {
  if (!seconds) return '';
  return new Date(seconds * 1000).toLocaleString(formatLocale(), { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });
}

export function useUpdateCentre(): [Centre | null, (next?: Centre) => void, string | null] {
  const [data, setData] = useState<Centre | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback((next?: Centre) => {
    if (next) { setData(next); setError(null); return; }
    api.updateCentre()
      .then((found) => { setData(found); setError(null); })
      .catch((cause: Error) => setError(cause.message));
  }, []);
  useEffect(() => load(), [load]);
  // While the helper works, read again: the server itself restarts mid-way,
  // so a failed read is expected and quietly retried.
  const working = data?.server.helper?.state === 'working';
  useEffect(() => {
    if (!working) return undefined;
    const timer = window.setInterval(() => {
      api.updateCentre().then((found) => setData(found)).catch(() => undefined);
    }, WORKING_POLL_MS);
    return () => window.clearInterval(timer);
  }, [working]);
  return [data, load, error];
}

export function UpdateCentre() {
  const [data, load, error] = useUpdateCentre();
  return (
    <Section
      id="updates"
      title={t('admin.updates.title')}
      hint={<>{t('admin.updates.hint')} <HelpLink article="server-updates">{t('admin.updates.help')}</HelpLink></>}
    >
      {error ? <Status status={{ tone: 'error', message: error }} /> : null}
      {!data && !error ? <Status status={{ tone: 'busy', message: t('admin.updates.reading') }} /> : null}
      {data ? (
        <>
          <ServerUpdate server={data.server} onChanged={load} />
          <DevicesUpdates data={data} />
        </>
      ) : null}
    </Section>
  );
}

function serverWord(server: ServerUpdateState): { tone: 'ok' | 'idle' | 'warn' | 'alert'; text: string } {
  if (server.install === 'addon') {
    if (!server.addon || server.addon.error) return { tone: 'idle', text: t('admin.updates.server.unknown') };
    return server.addon.update_available
      ? { tone: 'warn', text: t('admin.updates.server.available', { version: server.addon.latest ?? '' }) }
      : { tone: 'ok', text: t('admin.updates.server.current') };
  }
  if (server.latest) return { tone: 'warn', text: t('admin.updates.server.available', { version: server.latest.version }) };
  if (!server.checks || !server.last_check) return { tone: 'idle', text: t('admin.updates.server.unknown') };
  return { tone: 'ok', text: t('admin.updates.server.current') };
}

function ServerUpdate({ server, onChanged }: { server: ServerUpdateState; onChanged: (next?: Centre) => void }) {
  const { status, run, busy } = useAction();
  const word = serverWord(server);
  const helper = server.helper;
  const working = helper?.state === 'working';

  const setPolicy = (policy: UpdatePolicy) =>
    run(t('admin.updates.saving'), async () => {
      onChanged(await api.setUpdatePolicy(policy));
      return t(`admin.updates.policy.saved.${policy}`);
    });
  const check = () =>
    run(t('admin.updates.checking'), async () => {
      const next = await api.checkForUpdates();
      onChanged(next);
      return next.server.latest
        ? t('admin.updates.server.available', { version: next.server.latest.version })
        : next.server.last_check?.ok === false
          ? (next.server.last_check.error ?? t('admin.updates.check.failed'))
          : t('admin.updates.server.current');
    });
  const install = async (version: string) => {
    if (!(await confirmDialog({
      title: t('admin.updates.install.confirm.title', { version }),
      body: t('admin.updates.install.confirm.body'),
      action: t('admin.updates.install.action'),
      tone: 'default',
    }))) return;
    void run(t('admin.updates.install.asking'), async () => {
      onChanged(await api.installServerUpdate(version));
      return t('admin.updates.install.asked', { version });
    });
  };
  const rollBack = async () => {
    if (!(await confirmDialog({
      title: t('admin.updates.rollback.confirm.title', { version: helper?.previous ?? '' }),
      body: t('admin.updates.rollback.confirm.body'),
      action: t('admin.updates.rollback.action'),
      tone: 'danger',
    }))) return;
    void run(t('admin.updates.install.asking'), async () => {
      onChanged(await api.rollBackServer());
      return t('admin.updates.rollback.asked');
    });
  };

  return (
    <div className="grid gap-s" data-testid="server-update">
      <p className="m-0">
        <strong>{t('admin.updates.server.label')}</strong>{' '}
        {t('admin.updates.server.version', { version: server.version })}{' '}
        <StatusWord tone={word.tone}>{word.text}</StatusWord>
      </p>

      {server.install === 'demo' ? <Empty nothingToDo>{t('admin.updates.demo')}</Empty> : null}

      {server.install === 'addon' ? <AddonUpdate server={server} /> : null}

      {server.install === 'docker' || server.install === 'source' ? (
        <>
          {!server.published ? <Empty nothingToDo>{t('admin.updates.unpublished')}</Empty> : (
            <>
              <Segmented<UpdatePolicy>
                label={t('admin.updates.policy.label')}
                value={server.policy}
                onChange={(policy) => void setPolicy(policy)}
                options={[
                  { value: 'notify', label: t('admin.updates.policy.notify') },
                  { value: 'security', label: t('admin.updates.policy.security'), disabled: server.install !== 'docker' },
                  { value: 'off', label: t('admin.updates.policy.off') },
                ]}
              />
              <p className="hda-dim hda-small m-0">
                {t(`admin.updates.policy.hint.${server.policy}`)}
                {server.policy === 'security' && !helper ? ` ${t('admin.updates.policy.security.no_helper')}` : ''}
              </p>
              {server.checks ? (
                <p className="hda-dim hda-small m-0">
                  {server.last_check
                    ? (server.last_check.ok
                      ? t('admin.updates.checked', { at: when(server.last_check.at) })
                      : t('admin.updates.check.failed_at', { at: when(server.last_check.at), reason: server.last_check.error ?? '' }))
                    : t('admin.updates.never_checked')}{' '}
                  <Button size="sm" disabled={busy || working} onClick={() => void check()}>{t('admin.updates.check')}</Button>
                </p>
              ) : null}
            </>
          )}

          {server.latest ? <ReleaseNotes server={server} /> : null}

          {helper ? <HelperState server={server} /> : null}

          {server.latest && helper && server.install === 'docker' ? (
            <div>
              <Button disabled={busy || working} onClick={() => void install(server.latest!.version)}>
                {t('admin.updates.install.button', { version: server.latest.version })}
              </Button>
            </div>
          ) : null}

          {server.latest && !helper ? <Commands title={t('admin.updates.commands.update')} lines={[...server.commands.verify, ...server.commands.update]} /> : null}

          {server.install === 'docker' && !helper ? (
            <p className="hda-dim hda-small m-0">{t('admin.updates.helper.offer')}</p>
          ) : null}

          {helper?.can_roll_back ? (
            <div>
              <Button disabled={busy || working} onClick={() => void rollBack()}>
                {t('admin.updates.rollback.button', { version: helper.previous ?? '' })}
              </Button>
            </div>
          ) : (
            <Advanced summary={t('admin.updates.rollback.summary')}>
              <p className="m-0">{t(server.install === 'docker' ? 'admin.updates.rollback.guide.docker' : 'admin.updates.rollback.guide.source')}</p>
              <Commands lines={server.commands.rollback} testId="rollback-commands" />
            </Advanced>
          )}
        </>
      ) : null}
      <Status status={status} />
    </div>
  );
}

function AddonUpdate({ server }: { server: ServerUpdateState }) {
  const addon = server.addon;
  if (!addon || addon.error) return <p className="hda-dim hda-small m-0">{t('admin.updates.addon.unknown')}</p>;
  return (
    <>
      <p className="hda-dim hda-small m-0">
        {addon.update_available
          ? t('admin.updates.addon.available', { version: addon.latest ?? '' })
          : t('admin.updates.addon.current')}
        {addon.auto_update ? ` ${t('admin.updates.addon.auto')}` : ''}
      </p>
      {addon.link ? (
        <a className="hda-link inline-flex min-h-11 items-center" href={addon.link} target="_blank" rel="noopener noreferrer">
          {addon.update_available ? t('admin.updates.addon.update') : t('admin.updates.addon.open')}
        </a>
      ) : null}
      <p className="hda-dim hda-small m-0">{t('admin.updates.rollback.guide.addon')}</p>
    </>
  );
}

function ReleaseNotes({ server }: { server: ServerUpdateState }) {
  const latest = server.latest!;
  return (
    <div className="grid gap-xs">
      {latest.security ? <p className="m-0"><Chip tone="alert">{t('admin.updates.security')}</Chip></p> : null}
      <Advanced summary={t('admin.updates.notes', { version: latest.version })}>
        {/* Text, never HTML: the notes come from GitHub. */}
        <pre className={CODE} data-testid="release-notes">{latest.notes || t('admin.updates.notes.none')}</pre>
        {latest.url ? (
          <a className="hda-link inline-flex min-h-11 items-center" href={latest.url} target="_blank" rel="noopener noreferrer">{t('admin.updates.notes.page')}</a>
        ) : null}
      </Advanced>
    </div>
  );
}

function HelperState({ server }: { server: ServerUpdateState }) {
  const helper = server.helper!;
  if (helper.state === 'working') {
    return (
      <Note tone="accent">
        {t(`admin.updates.helper.step.${helper.step ?? 'checking'}`)}
      </Note>
    );
  }
  if (helper.state === 'failed') {
    return <Note tone="alert">{t('admin.updates.helper.failed', { reason: helper.message ?? '' })}</Note>;
  }
  if (helper.state === 'done' && helper.action === 'update' && helper.version === server.version) {
    return <p className="hda-dim hda-small m-0">{t('admin.updates.helper.done', { version: helper.version })}</p>;
  }
  return <p className="hda-dim hda-small m-0">{t('admin.updates.helper.ready')}</p>;
}

function Commands({ title, lines, testId = 'update-commands' }: { title?: string; lines: string[]; testId?: string }) {
  if (!lines.length) return null;
  return (
    <div className="grid gap-xs">
      {title ? <p className="m-0">{title}</p> : null}
      <pre className={CODE} data-testid={testId}>{lines.join('\n')}</pre>
    </div>
  );
}

function DevicesUpdates({ data }: { data: Centre }) {
  const apps: Array<DeviceApp & { kind: 'tv' | 'tablet' }> = [
    ...data.tvs.map((row) => ({ ...row, kind: 'tv' as const })),
    ...data.tablets.map((row) => ({ ...row, kind: 'tablet' as const })),
  ];
  return (
    <div className="grid gap-s">
      <p className="m-0">
        <strong>{t('admin.updates.screens.label')}</strong>{' '}
        {data.screens.total
          ? t('admin.updates.screens.summary', { total: data.screens.total, behind: data.screens.behind })
          : t('admin.updates.screens.none')}{' '}
        {data.screens.total ? (
          // The admin's address is its hash route: scroll, never navigate.
          <button type="button" className="hda-link inline-flex min-h-11 items-center" onClick={() => document.getElementById('screen-software')?.scrollIntoView({ behavior: scrollBehavior() })}>
            {t('admin.updates.screens.see')}
          </button>
        ) : null}
      </p>
      {apps.length ? (
        <Table>
          <thead>
            <tr>
              <th scope="col">{t('admin.updates.apps.device')}</th>
              <th scope="col">{t('admin.updates.apps.kind')}</th>
              <th scope="col">{t('admin.updates.apps.version')}</th>
              <th scope="col">{t('admin.updates.apps.state')}</th>
            </tr>
          </thead>
          <tbody>
            {apps.map((row) => (
              <tr key={`${row.kind}-${row.id}`}>
                <td><a className="hda-link" href={row.href}>{isolate(row.name)}</a></td>
                <td>{t(`admin.updates.apps.kind.${row.kind}`)}</td>
                <td>{row.version ?? '–'}</td>
                <td>
                  {row.version === null
                    ? <StatusWord tone="idle">{t('admin.updates.apps.unknown')}</StatusWord>
                    : row.behind
                      ? <StatusWord tone="warn">{t('admin.updates.apps.behind')}</StatusWord>
                      : <StatusWord tone="ok">{t('admin.updates.apps.current')}</StatusWord>}
                </td>
              </tr>
            ))}
          </tbody>
        </Table>
      ) : null}
      {apps.length ? <p className="hda-dim hda-small m-0">{t('admin.updates.apps.hint')}</p> : null}
    </div>
  );
}
