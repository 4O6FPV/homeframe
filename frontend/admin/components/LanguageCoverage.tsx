/**
 * How much of Homeframe's words each language has, by surface (the screens,
 * the admin, the TV and tablet apps, the e-ink faces). The numbers are the
 * ones CI checks (tools/i18n-languages.js, docs/TRANSLATING.md "Coverage");
 * they come as a module of their own, fetched when this opens, so the admin's
 * bundle does not carry them.
 */
import { useEffect, useState } from 'react';
import { t } from '../../src/core/i18n.js';
import { languageChoices } from './languages';

type Coverage = typeof import('virtual:homeframe/coverage').default;
const SURFACES = ['screens', 'admin', 'tv', 'tablet', 'eink'] as const;

function surfaceName(surface: (typeof SURFACES)[number]): string {
  switch (surface) {
    case 'screens': return t('admin.language.coverage_screens');
    case 'admin': return t('admin.language.coverage_admin');
    case 'tv': return t('admin.language.coverage_tv');
    case 'tablet': return t('admin.language.coverage_tablet');
    default: return t('admin.language.coverage_eink');
  }
}

function Share({ value }: { value: number | null | undefined }) {
  if (value === null || value === undefined) return <span title={t('admin.language.coverage_none')}>–</span>;
  return <span>{t('admin.language.coverage_share', { share: value })}</span>;
}

export function LanguageCoverage() {
  const [coverage, setCoverage] = useState<Coverage | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let live = true;
    import('virtual:homeframe/coverage').then((module) => { if (live) setCoverage(module.default); }, () => { if (live) setFailed(true); });
    return () => { live = false; };
  }, []);
  if (failed) return <span className="hda-field__hint">{t('admin.language.coverage_failed')}</span>;
  if (!coverage) return <span className="hda-field__hint" role="status">{t('admin.language.coverage_loading')}</span>;
  const labels = languageChoices('screens').filter((choice) => !choice.value.includes('-u-nu-'));
  return (
    <div className="hda-field">
      <span className="hda-field__label">{t('admin.language.coverage_title')}</span>
      <span className="hda-field__hint">{t('admin.language.coverage_hint')}</span>
      <div className="hda-coverage-scroll" role="region" tabIndex={0} aria-label={t('admin.language.coverage_title')}>
      <table className="hda-coverage">
        <thead>
          <tr>
            <th scope="col">{t('admin.language.coverage_language')}</th>
            {SURFACES.map((surface) => (
              <th scope="col" key={surface}>{surfaceName(surface)}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {labels.map((choice) => (
            <tr key={choice.value}>
              <th scope="row" dir="auto">{choice.label.replace(/ · .*$/, '')}</th>
              {SURFACES.map((surface) => (
                <td key={surface}><Share value={coverage.languages[choice.value]?.[surface]} /></td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      </div>
    </div>
  );
}
