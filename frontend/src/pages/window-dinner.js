/**
 * "Dinner's ready" from the house menu (window-menu.js): one tap tells
 * everyone at home, each on the screen of the room they are in or on their
 * phone (backend moments/dinner.py, POST /api/moments/dinner). The menu
 * closes at once and the screen says who heard ("Told Sam and Jamie."), or
 * why not ("There's nobody else home to tell.").
 */

import { t } from '../core/i18n.js';

/** Send it from this screen; `w` is the window face's shared state. */
export function callDinner(w) {
  w.closeSheet?.();
  return w.live.api.dinnerReady().then(
    (reply) => w.showNote?.(reply?.said ?? t('dinner.sent'), reply?.ok ? 'info' : 'warning'),
    (error) => w.showNote?.(error?.detail?.error ?? error?.message ?? t('window.note.failed'), 'warning'),
  );
}
