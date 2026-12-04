/**
 * The live-video transports a camera tile can be on (core/player.js), apart
 * from the player itself: the tile asks which one it is on all the time, and
 * the player is code loaded on demand (issue 75, widgets/camera/stream.js).
 */
export const Transport = {
  WEBRTC: 'webrtc',
  MSE: 'mse',
  MJPEG: 'mjpeg',
};
