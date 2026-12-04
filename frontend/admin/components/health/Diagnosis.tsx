/**
 * What Diagnose found for one screen (#123): the verdict first, in one
 * sentence with what to do, then every check it ran with its result. The
 * checks are the server's (backend core/device_checks.py); the words are
 * lib/deviceHealth.ts's.
 */

import type { CheckResult, Diagnosis as Found } from '../../api';
import { checkFix, checkSentence, whenWords } from '../../lib/deviceHealth';
import { t } from '../../../src/core/i18n.js';
import { Button, StatusWord } from '../ui/ad';

const TONE: Record<CheckResult, 'ok' | 'warn' | 'alert' | 'idle'> = {
  ok: 'ok',
  warn: 'warn',
  fail: 'alert',
  unknown: 'idle',
};

export function Diagnosis({ found, name, busy, onAgain, onClose }: {
  found: Found;
  name: string;
  busy: boolean;
  onAgain: () => void;
  onClose: () => void;
}) {
  const { verdict } = found;
  const fix = verdict ? checkFix(verdict, name) : null;
  return (
    <section
      className="grid gap-sm border-t border-rule pt-sm"
      aria-label={t('admin.health.diagnose.title', { name })}
      data-diagnosis={verdict ? verdict.result : 'ok'}
    >
      <h3 className="hda-h3 m-0">{t('admin.health.diagnose.title', { name })}</h3>
      {verdict ? (
        <div
          className={`grid gap-2xs rounded-(--radius-row) p-sm ${verdict.result === 'fail' ? 'bg-alert-wash' : 'bg-warn-wash'}`}
          role={verdict.result === 'fail' ? 'alert' : 'status'}
          data-verdict={`${verdict.id}.${verdict.reason}`}
        >
          <p className="m-0 font-semibold">{checkSentence(verdict, name)}</p>
          {fix ? (
            <p className="m-0 text-sm">
              <span className="text-ink-2">{t('admin.health.diagnose.fix')}: </span>{fix}
            </p>
          ) : null}
        </div>
      ) : (
        <p className="m-0 rounded-(--radius-row) bg-ok-wash p-sm font-semibold" role="status" data-verdict="ok">
          {t('admin.health.diagnose.ok', { name })}
        </p>
      )}
      <details open={!verdict}>
        <summary className="cursor-pointer text-sm">{t('admin.health.diagnose.all')}</summary>
        <ul className="m-0 mt-xs grid list-none gap-xs p-0 text-sm" aria-label={t('admin.health.diagnose.all')}>
          {found.checks.map((check) => (
            <li key={check.id} className="grid grid-cols-[7.5rem_minmax(0,1fr)] items-baseline gap-xs" data-check={check.id} data-result={check.result}>
              <StatusWord tone={TONE[check.result]}>{t(`admin.health.result.${check.result}`)}</StatusWord>
              <span>
                {checkSentence(check, name)}
                {check.id !== verdict?.id && checkFix(check, name) ? (
                  <span className="block text-xs text-ink-2">{checkFix(check, name)}</span>
                ) : null}
              </span>
            </li>
          ))}
        </ul>
      </details>
      <div className="hda-row flex-wrap gap-xs">
        <span className="text-xs text-ink-2">{t('admin.health.diagnose.checkedAt', { time: whenWords(found.at) ?? '' })}</span>
        <span className="hda-grow" />
        <Button size="sm" state={busy ? 'loading' : 'idle'} onClick={onAgain}>
          {busy ? t('admin.health.diagnose.running') : t('admin.health.diagnose.again')}
        </Button>
        <Button size="sm" variant="quiet" onClick={onClose}>{t('admin.health.diagnose.close')}</Button>
      </div>
    </section>
  );
}
