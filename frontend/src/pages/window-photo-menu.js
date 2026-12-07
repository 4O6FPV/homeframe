/**
 * "Send a photo" in a phone's house menu (pages/window-menu.js). The sheet
 * itself (window-photo.js: the upload, "From the library", #122) is code
 * loaded on demand (core/lazy.js, issue 75): only a person signed in on a
 * phone ever opens it, never a wall. Fetched ahead in idle time, so a tap
 * finds it in memory.
 */

import { busyUntil, lazyPart } from '../core/lazy.js';

export const photoSheetPart = lazyPart('photo sheet', () => import('./window-photo.js'));

/** The send-a-photo part of a window face: `w` is the face's shared state (pages/window.js). */
export function installPhoto(w) {
  /** Only for a person signed in on their phone: a wall does not send photos. */
  const canSendPhoto = () => !w.live.panelId && typeof w.live.api?.sendPhoto === 'function';
  const openSendPhoto = (back = null, pressed = null) => {
    const open = ({ photoSheet }) => w.openBuilt(photoSheet(w.live.api), { back });
    if (photoSheetPart.loaded) {
      open(photoSheetPart.loaded);
      return;
    }
    const loading = photoSheetPart.load().then(open, () => {});
    busyUntil(pressed, loading);
  };
  Object.assign(w, { canSendPhoto, openSendPhoto });
}
