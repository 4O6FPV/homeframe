/**
 * "This screen shows the basic view" (issue 77): an iPad too old for the
 * boards is served a small page of its own (backend panels/basic_face.py),
 * and its page here says so, with how many of its board's tiles have no basic
 * version. Nothing for every other screen. The count is said here and never
 * on the iPad, where a gap in the row would only be a puzzle.
 */
import type { BasicFaceReport } from '../../api';
import { t } from '../../../src/core/i18n.js';
import { HelpLink } from '../help/HelpSheet';

export function BasicFaceNote({ report }: { report?: BasicFaceReport | null }) {
  if (!report) return null;
  return (
    <p className="hda-object__kind" data-basic-face="">
      {t('admin.screen.basic.note')}
      {report.skipped > 0 ? ` ${t('admin.screen.basic.skipped', { count: report.skipped })}` : ''}
      {' '}
      <HelpLink article="hardware-guide">{t('admin.screen.basic.help')}</HelpLink>
    </p>
  );
}
