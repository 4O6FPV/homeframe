/** The day a week starts on where this screen's language is spoken (0 Sunday … 6 Saturday):
 *  the month's columns (widgets/calendar-people.js) and the editor's weekdays
 *  (pages/window-event-repeat.js) both start there. */

import { formatLocale } from '../core/i18n.js';

export function weekStartDay(locale = formatLocale()) {
  try {
    const said = new Intl.Locale(locale);
    const info = said.getWeekInfo?.() ?? said.weekInfo;
    if (info?.firstDay) return info.firstDay % 7;
  } catch {
    // An unknown tag: the US week.
  }
  return 0;
}
