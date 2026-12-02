/**
 * Music mode — opening the screen. Always somebody's choice: from the music
 * face, the now-playing dock's "Music mode · N rooms", or the window menu. A
 * push never opens it (core/music-mode.js); closing it leaves the music
 * playing, and only "End music mode" ends the session.
 *
 * The screen has its own lifecycle (./screen.js): built ahead on a press that
 * is on its way to a tap (./intent.js musicModePress), shown by the click.
 */

// The screen itself (./view.js) is loaded on demand (./screen.js), so it is not
// re-exported here: importing it would put it back in the start-up bundle.
export { matchRooms } from './match.js';
export { musicModeTier, readSurface } from './tier.js';
export { createMusicModeController } from './controller.js';
export {
  openMusicMode,
  commitMusicMode,
  prepareMusicMode,
  cancelMusicMode,
  musicModePrepared,
  isMusicModeOpen,
  closeMusicMode,
  KEEP_MS,
  musicModeScreen,
} from './screen.js';
export { musicModePress, PRESS_HOLD_MS, PRESS_SLOP_PX, RELEASE_GRACE_MS, RENDER_HOLD_MS, STILL_PX } from './intent.js';
