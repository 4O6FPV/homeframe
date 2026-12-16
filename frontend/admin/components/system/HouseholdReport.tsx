/**
 * Settings → System → Household report (#239, backend
 * system/household_report.py, api/household_report.py).
 *
 * A private report for the owner: screens active over 7 and 30 days, each
 * screen's uptime and recoveries, whether updates worked, and which features
 * the house uses. Opt-in (the `household_report` feature, off by default),
 * counted and kept on this server only. The page says so, carries the switch
 * and the delete button, and hands the same numbers to the owner's own
 * browser as a file (no screen named in it). Nothing is ever sent.
 */

import { useEffect, useState } from 'react';

import { api, type HouseReport, type HouseReportFeature, type HouseReportMoment, type HouseReportPeriod, type HouseReportScreen } from '../../api';
import { hasMessage, t } from '../../../src/core/i18n.js';
import { useAction } from '../action';
import { refreshFeatures } from '../features/useFeatures';
import { HelpLink } from '../help/HelpSheet';
import { Section } from '../Shell';
import { Advanced, Button, Segmented, Status, Switch, Table } from '../ui/ad';
import { confirmDialog } from '../ui/confirm';

type PeriodKey = '7' | '30';

function save(name: string, text: string): void {
  const type = name.endsWith('.csv') ? 'text/csv' : 'application/json';
  const url = URL.createObjectURL(new Blob([text], { type }));
  const link = document.createElement('a');
  link.href = url;
  link.download = name;
  document.body.append(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function updatesWord(updates: { tried: number; ok: number }): string {
  return updates.tried
    ? t('admin.houseReport.updates.of', { ok: updates.ok, tried: updates.tried })
    : t('admin.houseReport.updates.none');
}

function ScreenRow({ row }: { row: HouseReportScreen }) {
  const name = row.name ?? t('admin.houseReport.removed');
  return (
    <tr data-screen={row.key}>
      <th scope="row">
        {row.name ? <a className="hda-link" href={`#/screens/${row.source}/${encodeURIComponent(row.id)}`}>{name}</a> : <span className="hda-dim">{name}</span>}
        {row.source === 'tv' ? <span className="hda-dim hda-small"> · {t('admin.houseReport.tv')}</span> : null}
        {row.source === 'eink' ? <span className="hda-dim hda-small"> · {t('admin.houseReport.eink')}</span> : null}
      </th>
      <td>{row.active_days}</td>
      <td>{row.uptime_percent === null ? t('admin.houseReport.noData') : t('admin.houseReport.uptime', { percent: row.uptime_percent })}</td>
      <td>{row.self_restarts}</td>
      <td>{row.watchdog_recoveries}</td>
      <td>{row.reconnects}</td>
      <td>{row.asked_restarts}</td>
      <td>{updatesWord(row.updates)}</td>
    </tr>
  );
}

/** A feature's name in the admin's language (`admin.featureName.<id>`, kept in
 *  step with features/registry.yaml); the registry's own words otherwise. */
export function featureName(feature: { id: string; name: string }): string {
  const id = `admin.featureName.${feature.id}`;
  return hasMessage(id) ? t(id) : feature.name;
}

function FeatureList({ features, used = false }: { features: HouseReportFeature[]; used?: boolean }) {
  if (!features.length) return <p className="hda-dim hda-small m-0">{t('admin.houseReport.features.none')}</p>;
  return (
    <ul className="m-0 grid list-none gap-2xs p-0">
      {features.map((feature) => (
        <li key={feature.id} data-feature={feature.id} className="flex flex-wrap items-center gap-x-sm">
          <a className="hda-link inline-flex min-h-11 items-center" href={`#/features/${feature.id}`} aria-label={t('admin.houseReport.feature.open', { name: featureName(feature) })}>{featureName(feature)}</a>
          {used && feature.uses && feature.uses !== 'none' ? (
            <span className="hda-dim hda-small">
              {t('admin.houseReport.usedDays', { uses: t(`admin.houseReport.uses.${feature.uses}`), count: feature.used_days ?? 0 })}
            </span>
          ) : null}
          {feature.help_article ? (
            <HelpLink article={feature.help_article} className="hda-small inline-flex min-h-11 items-center">{t('admin.houseReport.feature.help')}</HelpLink>
          ) : null}
        </li>
      ))}
    </ul>
  );
}

/** What the house did (#239): a doorbell answered, an announcement, a camera
 *  popup, a person's morning brief. How many times and on how many days; never
 *  who, what was said or which camera. */
function Moments({ moments }: { moments: HouseReportMoment[] }) {
  return (
    <div className="grid gap-xs">
      <h3 className="hda-h3 m-0">{t('admin.houseReport.moments.title')}</h3>
      <ul className="m-0 grid list-none gap-2xs p-0" data-testid="house-report-moments">
        {moments.map((moment) => (
          <li key={moment.id} data-moment={moment.id} className="flex flex-wrap items-baseline gap-x-sm">
            <span>{t(`admin.houseReport.moments.${moment.id}`)}</span>
            <span className="hda-dim hda-small">
              {moment.count
                ? t('admin.houseReport.moments.count', { count: moment.count, days: moment.days })
                : t('admin.houseReport.moments.none')}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function Period({ period }: { period: HouseReportPeriod }) {
  const on = period.features.filter((feature) => feature.enabled);
  const used = on.filter((feature) => feature.counted && feature.uses !== 'none');
  const unused = on.filter((feature) => feature.counted && feature.uses === 'none');
  const uncounted = on.filter((feature) => !feature.counted);
  return (
    <div className="grid gap-md" data-testid="house-report-period" data-days={period.days}>
      <p className="hda-dim hda-small m-0">{t('admin.houseReport.recorded', { count: period.days_recorded })}</p>

      <div className="grid gap-xs">
        <h3 className="hda-h3 m-0">{t('admin.houseReport.screens.title')}</h3>
        {period.screens.length ? (
          <>
            <p className="m-0" data-testid="house-report-active">
              {t('admin.houseReport.screens.active', { active: period.screens_active, total: period.screens_total })}
            </p>
            <Table>
              <thead>
                <tr>
                  <th scope="col">{t('admin.houseReport.col.screen')}</th>
                  <th scope="col">{t('admin.houseReport.col.days')}</th>
                  <th scope="col">{t('admin.houseReport.col.uptime')}</th>
                  <th scope="col">{t('admin.houseReport.col.self')}</th>
                  <th scope="col">{t('admin.houseReport.col.watchdog')}</th>
                  <th scope="col">{t('admin.houseReport.col.reconnects')}</th>
                  <th scope="col">{t('admin.houseReport.col.asked')}</th>
                  <th scope="col">{t('admin.houseReport.col.updates')}</th>
                </tr>
              </thead>
              <tbody>
                {period.screens.map((row) => <ScreenRow key={row.key} row={row} />)}
              </tbody>
            </Table>
          </>
        ) : (
          <p className="hda-dim m-0">{t('admin.houseReport.screens.none')}</p>
        )}
      </div>

      <div className="grid gap-xs">
        <h3 className="hda-h3 m-0">{t('admin.houseReport.updates.title')}</h3>
        <p className="m-0" data-testid="house-report-updates">
          {period.updates.tried
            ? t('admin.houseReport.updates.total', { ok: period.updates.ok, tried: period.updates.tried })
            : t('admin.houseReport.updates.total.none')}
        </p>
      </div>

      {period.moments?.length ? <Moments moments={period.moments} /> : null}

      <div className="grid gap-xs">
        <h3 className="hda-h3 m-0">{t('admin.houseReport.features.title')}</h3>
        <div className="grid gap-2xs" data-testid="house-report-used">
          <h4 className="hda-small m-0">{t('admin.houseReport.features.used')}</h4>
          <FeatureList features={used} used />
        </div>
        <div className="grid gap-2xs" data-testid="house-report-unused">
          <h4 className="hda-small m-0">{t('admin.houseReport.features.unused')}</h4>
          {unused.length ? <p className="hda-dim hda-small m-0">{t('admin.houseReport.features.unused.hint')}</p> : null}
          <FeatureList features={unused} />
        </div>
        <Advanced summary={t('admin.houseReport.features.uncounted')}>
          <p className="hda-dim hda-small m-0">{t('admin.houseReport.features.uncounted.hint')}</p>
          <FeatureList features={uncounted} />
        </Advanced>
      </div>
    </div>
  );
}

export function HouseholdReport() {
  const [report, setReport] = useState<HouseReport | null>(null);
  const [failed, setFailed] = useState(false);
  const [period, setPeriod] = useState<PeriodKey>('7');
  const { status, run, busy } = useAction();

  useEffect(() => {
    api.houseReport().then(setReport).catch(() => setFailed(true));
  }, []);

  const setOn = (on: boolean) =>
    run(t('admin.houseReport.saving'), async () => {
      setReport(await api.setHouseReport(on));
      void refreshFeatures();
      return on ? t('admin.houseReport.turnedOn') : t('admin.houseReport.turnedOff');
    });

  const download = (format: 'json' | 'csv') =>
    run(t('admin.houseReport.downloading'), async () => {
      const file = await api.downloadHouseReport(format);
      save(file.file_name, file.file_text);
      return t('admin.houseReport.downloaded', { name: file.file_name });
    });

  const remove = async () => {
    const sure = await confirmDialog({
      title: t('admin.houseReport.delete.title'),
      body: t('admin.houseReport.delete.body'),
      action: t('admin.houseReport.delete.action'),
    });
    if (!sure) return;
    await run(t('admin.houseReport.deleting'), async () => {
      setReport(await api.deleteHouseReport());
      return t('admin.houseReport.deleted');
    });
  };

  const kept = report?.days_kept ?? 0;
  const shown = report?.periods[period];

  return (
    <Section
      id="household-report"
      title={t('admin.houseReport.title')}
      hint={<>{t('admin.houseReport.hint')} <HelpLink article="household-report">{t('admin.houseReport.help')}</HelpLink></>}
    >
      {failed ? <p className="m-0" role="alert">{t('admin.houseReport.failed')}</p> : null}
      {report ? (
        <>
          <div className="flex items-center gap-sm">
            <Switch
              checked={report.enabled}
              disabled={busy}
              label={t('admin.houseReport.switch')}
              onChange={(on) => void setOn(on)}
            />
            <span>{t('admin.houseReport.switch')}</span>
          </div>
          <p className="hda-dim m-0" data-testid="house-report-state">
            {report.enabled
              ? t('admin.houseReport.on', { days: report.keep_days })
              : t(kept ? 'admin.houseReport.off.kept' : 'admin.houseReport.off')}
          </p>

          {kept && shown ? (
            <>
              <Segmented<PeriodKey>
                label={t('admin.houseReport.period')}
                value={period}
                onChange={setPeriod}
                options={[
                  { value: '7', label: t('admin.houseReport.period.days', { count: 7 }) },
                  { value: '30', label: t('admin.houseReport.period.days', { count: 30 }) },
                ]}
              />
              <Period period={shown} />
              <div className="grid gap-xs">
                <div className="flex flex-wrap gap-sm">
                  <Button disabled={busy} onClick={() => void download('json')}>{t('admin.houseReport.download.json')}</Button>
                  <Button disabled={busy} onClick={() => void download('csv')}>{t('admin.houseReport.download.csv')}</Button>
                </div>
                <p className="hda-dim hda-small m-0">{t('admin.houseReport.download.hint')}</p>
              </div>
            </>
          ) : report.enabled ? (
            <p className="m-0" data-testid="house-report-empty">{t('admin.houseReport.empty', { minutes: report.sample_minutes })}</p>
          ) : null}

          {kept ? (
            <div className="flex flex-wrap items-center gap-sm">
              <Button variant="danger" disabled={busy} onClick={() => void remove()}>{t('admin.houseReport.delete')}</Button>
              <span className="hda-dim hda-small">{t('admin.houseReport.kept', { count: kept })}</span>
            </div>
          ) : null}
        </>
      ) : null}
      <Status status={status} />
    </Section>
  );
}
