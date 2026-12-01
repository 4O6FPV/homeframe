/**
 * Settings → System → Report a problem (backend api/problem_report.py).
 *
 * The server builds a report with the house taken out (system/redact.py):
 * names, addresses, tokens and entity ids are placeholders. The owner sees
 * the exact text a download holds, then downloads it or opens a GitHub
 * issue with a short summary filled in and drags the file in. Nothing is
 * sent by the server.
 *
 * "Send anonymous crash summaries" appears only when a self-hoster set
 * HOMEFRAME_CRASH_REPORT_DSN; it is off until switched on.
 */

import { useEffect, useState } from 'react';

import { api, type ProblemReport, type ProblemReportSettings } from '../../api';
import { t } from '../../../src/core/i18n.js';
import { useAction } from '../action';
import { HelpLink } from '../help/HelpSheet';
import { Section } from '../Shell';
import { Advanced, Button, Field, Status, Switch, Textarea } from '../ui/ad';

const CODE = 'm-0 max-h-96 overflow-auto rounded-(--radius-chip) border border-rule bg-paper-3 p-xs font-mono text-xs/[1.45] break-words whitespace-pre-wrap';

const KINDS = ['name', 'secret', 'token', 'url', 'email', 'host', 'ip', 'mac', 'entity', 'id', 'user', 'place', 'phone'] as const;

export function hiddenSummary(counts: Record<string, number> | undefined): string {
  const parts = KINDS.filter((kind) => counts?.[kind]).map((kind) => t(`admin.report.hidden.${kind}`, { count: counts![kind] }));
  return parts.length ? t('admin.report.hidden', { list: parts.join(', ') }) : t('admin.report.hidden.none');
}

function download(name: string, text: string): void {
  const url = URL.createObjectURL(new Blob([text], { type: 'application/json' }));
  const link = document.createElement('a');
  link.href = url;
  link.download = name;
  document.body.append(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function ReportProblem() {
  const [what, setWhat] = useState('');
  const [report, setReport] = useState<ProblemReport | null>(null);
  const [settings, setSettings] = useState<ProblemReportSettings | null>(null);
  const [words, setWords] = useState('');
  const { status, run, busy } = useAction();
  const saving = useAction();

  useEffect(() => {
    api.problemReportSettings()
      .then((found) => { setSettings(found); setWords(found.extra_words.join('\n')); })
      .catch(() => undefined);
  }, []);

  const build = () =>
    run(t('admin.report.building'), async () => {
      const made = await api.buildProblemReport(what);
      setReport(made);
      return t('admin.report.built');
    });

  const saveWords = () =>
    saving.run(t('admin.report.saving'), async () => {
      const saved = await api.saveProblemReportSettings({
        extra_words: words.split('\n').map((word) => word.trim()).filter(Boolean),
        send_crash_summaries: settings?.send_crash_summaries ?? false,
      });
      setSettings(saved);
      setReport(null);
      return t('admin.report.words.saved');
    });

  const setSummaries = (on: boolean) =>
    saving.run(t('admin.report.saving'), async () => {
      const saved = await api.saveProblemReportSettings({
        extra_words: settings?.extra_words ?? [],
        send_crash_summaries: on,
      });
      setSettings(saved);
      return on ? t('admin.report.summaries.on') : t('admin.report.summaries.off');
    });

  const counts = (report?.report as { redacted?: Record<string, number> } | undefined)?.redacted;

  return (
    <Section
      id="report-a-problem"
      title={t('admin.report.title')}
      hint={<>{t('admin.report.hint')} <HelpLink article="report-a-problem">{t('admin.report.help')}</HelpLink></>}
    >
      <Field label={t('admin.report.what.label')} hint={t('admin.report.what.hint')}>
        <Textarea rows={3} maxLength={2000} value={what} onChange={(event) => setWhat(event.target.value)} />
      </Field>
      <div>
        <Button disabled={busy} onClick={() => void build()}>
          {report ? t('admin.report.rebuild') : t('admin.report.build')}
        </Button>
      </div>
      <Status status={status} />

      {report ? (
        <div className="grid gap-s" data-testid="problem-report">
          <p className="m-0">{t('admin.report.preview')}</p>
          <p className="hda-dim hda-small m-0">{hiddenSummary(counts)}</p>
          <pre className={CODE} data-testid="problem-report-text" tabIndex={0}>{report.file_text}</pre>
          <div className="flex flex-wrap gap-s">
            <Button onClick={() => download(report.file_name, report.file_text)}>{t('admin.report.download')}</Button>
            {report.issue_url ? (
              <a className="hda-link inline-flex min-h-11 items-center" href={report.issue_url} target="_blank" rel="noopener noreferrer">
                {t('admin.report.issue')}
              </a>
            ) : null}
          </div>
          <p className="hda-dim hda-small m-0">
            {report.issue_url ? t('admin.report.issue.hint') : t('admin.report.issue.none')}
          </p>
        </div>
      ) : null}

      <Advanced summary={t('admin.report.advanced')}>
        <Field label={t('admin.report.words.label')} hint={t('admin.report.words.hint')}>
          <Textarea rows={4} value={words} onChange={(event) => setWords(event.target.value)} />
        </Field>
        <div>
          <Button size="sm" disabled={saving.busy} onClick={() => void saveWords()}>{t('admin.report.words.save')}</Button>
        </div>
        {settings?.crash_summaries_available ? (
          <div className="flex items-center gap-s">
            <Switch
              checked={settings.send_crash_summaries}
              disabled={saving.busy}
              label={t('admin.report.summaries.label')}
              onChange={(on) => void setSummaries(on)}
            />
            <span>{t('admin.report.summaries.label')}</span>
          </div>
        ) : null}
        <p className="hda-dim hda-small m-0">
          {settings?.crash_summaries_available ? t('admin.report.summaries.hint') : t('admin.report.summaries.unavailable')}
        </p>
        <Status status={saving.status} />
      </Advanced>
    </Section>
  );
}
