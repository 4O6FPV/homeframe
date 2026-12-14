/**
 * A wall screen's camera in an intercom call (#242, backend intercom/calls.py
 * `_plan_video`): the call's view says whether this end sends its camera
 * (`video.send`: a wall whose household turned that on) and whether the other
 * end's is coming (`video.receive`).
 *
 * - Sending: the browser opens the camera, and a small JPEG of it goes up the
 *   call's second socket (`/api/intercom/video`) a few times a second. The
 *   server relays each to the other end's page and keeps none.
 * - Receiving: each picture that arrives is drawn; when none has come for a
 *   few seconds (the camera was turned off there, or lost) the picture goes.
 *
 * The camera may be busy for a moment: on a wall whose camera is also a house
 * camera, the agent ends that stream for the call (agent camera.py
 * `CameraHold`), which takes a second or two. So opening is tried a few
 * times, quietly. A camera that cannot be had at all (none there, an older
 * agent that keeps the stream, a browser that gives none) is no error: the
 * call is sound only, and nothing is said.
 *
 * Nothing here records, and the camera is open only while `sending` is true:
 * the page shows the person their own picture for exactly that long
 * (runtime/intercom.js).
 *
 * A tablet (`video.native`): its WebView is given no camera, so the Homeframe
 * app opens the front camera and sends the pictures itself (tablet
 * CallCamera.kt). This page opens nothing; the app tells it what it does on
 * the window (`homeframe-call-camera`: `{call, state, picture}`), a few times
 * a second with the picture it just sent while the camera is on, and the page
 * shows exactly that: the person's own picture and "Your camera is on" while
 * those keep coming, nothing once they stop. Stop camera asks the server
 * (`onCamera`), whose answer the app follows.
 */

import { wsUrl } from '../core/base.js';

/** The picture sent: this wide at most, this often, at this JPEG quality. */
export const PICTURE_WIDTH = 640;
export const PICTURE_EVERY_MS = 125;
export const PICTURE_QUALITY = 0.6;
/** When the camera is tried, from the call going live (ms): the stream lets go within a few seconds. */
export const OPEN_TRIES_MS = [0, 1500, 3000, 6000];
/** No picture this long: the other end's camera is off, and its picture goes. */
export const STALE_MS = 3000;
/** What the tablet app says of its camera in a call, on the window and (the last of it) in `window.__hfCallCamera`. */
export const NATIVE_CAMERA_EVENT = 'homeframe-call-camera';
/** The kinds of device an app may say it is (`device` in the event): the iOS app's, for its own words. */
export const NATIVE_DEVICES = ['iphone', 'ipad'];
/** `device` as one of NATIVE_DEVICES, else null (the Android tablet app says none). Pure. */
export function nativeDevice(value) {
  return NATIVE_DEVICES.includes(value) ? value : null;
}
/** More than this waiting to be sent: the link is slow, and a picture is skipped. */
const BACKLOG_BYTES = 256 * 1024;

/** The size a `width` x `height` picture is sent at: never wider than PICTURE_WIDTH, never upscaled. Pure. */
export function pictureSize(width, height, max = PICTURE_WIDTH) {
  if (!(width > 0) || !(height > 0)) return null;
  const scale = Math.min(1, max / width);
  return { width: Math.max(2, Math.round(width * scale)), height: Math.max(2, Math.round(height * scale)) };
}

export function canUseCamera(win = window) {
  return Boolean(win.isSecureContext !== false && win.navigator?.mediaDevices?.getUserMedia);
}

async function decode(win, data) {
  const blob = data instanceof win.Blob ? data : new win.Blob([data], { type: 'image/jpeg' });
  if (win.createImageBitmap) return win.createImageBitmap(blob);
  // An older WebView: an image element decodes it.
  const url = win.URL.createObjectURL(blob);
  try {
    const image = new win.Image();
    await new Promise((resolve, reject) => { image.onload = resolve; image.onerror = reject; image.src = url; });
    return image;
  } finally {
    win.URL.revokeObjectURL(url);
  }
}

/**
 * The call's pictures, both ways.
 *
 * - `local`: a <video> for this end's own camera (the person sees what is sent).
 * - `remote`: a <canvas> the other end's pictures are drawn on.
 * - `onChange()`: `sending`, `showing` or `denied` changed.
 * - `native`: the tablet app has the camera (see above). `localImage` is an
 *   <img> for the picture it sent, `off` the person's choice as the server
 *   holds it, `onCamera(on)` asks the server to change it.
 *
 * Returns { sending, showing, wanted, denied, device, setCamera(on), setOff(off),
 * close() }. Never throws, and never says anything: a camera that cannot be
 * had leaves `sending` false (`denied`: the tablet's person refused the app
 * the camera, which the caller says once).
 */
export function startCallVideo(callId, {
  win = window, send = false, receive = false, upsideDown = false, local = null, remote = null,
  onChange = () => {}, tries = OPEN_TRIES_MS,
  native = false, off = false, localImage = null, onCamera = () => {},
} = {}) {
  let closed = false;
  let stream = null;
  let sending = false;
  let showing = false;
  // The person's own choice, on this call: the camera stays off once they turned it off.
  let wanted = Boolean(send) && !(native && off);
  let denied = false;
  // The app's kind of device, when it says it ('iphone', 'ipad'): whose camera was refused.
  let device = null;
  let nativeAt = 0;
  let lastAt = 0;
  let busy = false;
  let sendTimer = null;
  let openTimer = null;
  let attempt = 0;
  let socket = null;
  const scratch = win.document.createElement('canvas');

  try {
    socket = new win.WebSocket(wsUrl(`/api/intercom/video?call=${encodeURIComponent(callId)}`, win));
    socket.binaryType = 'arraybuffer';
  } catch {
    socket = null;
  }

  const changed = () => { if (!closed) onChange(); };

  function draw(picture) {
    if (closed || !remote) return;
    const width = picture.width || picture.naturalWidth;
    const height = picture.height || picture.naturalHeight;
    if (!width || !height) return;
    if (remote.width !== width) remote.width = width;
    if (remote.height !== height) remote.height = height;
    remote.getContext('2d')?.drawImage(picture, 0, 0, width, height);
    picture.close?.();
    lastAt = Date.now();
    if (!showing) { showing = true; changed(); }
  }

  if (socket && receive) {
    socket.onmessage = (event) => {
      if (typeof event.data === 'string') return;
      decode(win, event.data).then(draw, () => {});
    };
  }
  const staleTimer = (receive || (native && send)) ? setInterval(() => {
    if (showing && Date.now() - lastAt > STALE_MS) { showing = false; changed(); }
    // The app stopped saying its camera is on: it is not.
    if (native && sending && Date.now() - nativeAt > STALE_MS) nativeSaid({ call: callId, state: 'off' });
  }, 1000) : null;

  /** The tablet app's word of its camera, for this call. */
  function nativeSaid(detail) {
    if (closed || !native || !send || !detail || detail.call !== callId) return;
    device = nativeDevice(detail.device) ?? device;
    if (detail.state === 'on' && wanted) {
      nativeAt = Date.now();
      if (localImage && typeof detail.picture === 'string' && detail.picture.startsWith('data:image/jpeg;base64,')) {
        localImage.src = detail.picture;
      }
      denied = false;
      if (!sending) { sending = true; changed(); }
      return;
    }
    const wasSending = sending;
    const wasDenied = denied;
    sending = false;
    denied = detail.state === 'denied';
    localImage?.removeAttribute?.('src');
    if (wasSending || wasDenied !== denied) changed();
  }
  const onNative = (event) => nativeSaid(event?.detail);
  if (native && send) {
    win.addEventListener?.(NATIVE_CAMERA_EVENT, onNative);
    // Said before this page was listening (a refusal is said once).
    const said = win.__hfCallCamera;
    if (said?.state === 'denied' && said.call === callId) {
      denied = true;
      device = nativeDevice(said.device);
    }
  }

  function sendOne() {
    if (busy || !sending || !socket || socket.readyState !== 1 || socket.bufferedAmount > BACKLOG_BYTES) return;
    const size = pictureSize(local?.videoWidth, local?.videoHeight);
    if (!size) return;
    try {
      if (scratch.width !== size.width) scratch.width = size.width;
      if (scratch.height !== size.height) scratch.height = size.height;
      const pen = scratch.getContext('2d');
      if (!pen) return;
      if (upsideDown) {
        // The camera hangs upside down: half a turn, as its house camera stream gives it.
        pen.setTransform(-1, 0, 0, -1, size.width, size.height);
      }
      pen.drawImage(local, 0, 0, size.width, size.height);
      busy = true;
      scratch.toBlob((blob) => {
        busy = false;
        if (blob && sending && socket.readyState === 1) socket.send(blob);
      }, 'image/jpeg', PICTURE_QUALITY);
    } catch {
      busy = false;
    }
  }

  function stopCamera() {
    clearTimeout(openTimer);
    openTimer = null;
    clearInterval(sendTimer);
    sendTimer = null;
    stream?.getTracks().forEach((track) => { track.onended = null; track.stop(); });
    stream = null;
    if (local) {
      try { local.pause?.(); } catch { /* not playing */ }
      local.srcObject = null;
    }
    if (sending) { sending = false; changed(); }
  }

  async function openCamera() {
    openTimer = null;
    if (native) return; // the app's camera, never this page's
    if (closed || !wanted || stream || !canUseCamera(win)) return;
    let got = null;
    try {
      got = await win.navigator.mediaDevices.getUserMedia({
        audio: false,
        video: { width: { ideal: PICTURE_WIDTH }, height: { ideal: 360 }, frameRate: { ideal: 10, max: 15 } },
      });
    } catch {
      got = null;
    }
    if (closed || !wanted) {
      // Hung up, or turned off, while the browser was opening it.
      got?.getTracks().forEach((track) => track.stop());
      return;
    }
    if (!got) {
      // Busy (the house camera's stream is letting go) or not there: a few tries, then sound only.
      attempt += 1;
      if (attempt < tries.length) openTimer = setTimeout(openCamera, tries[attempt] - tries[attempt - 1]);
      return;
    }
    stream = got;
    // Unplugged, or taken away: the picture stops, the call goes on.
    stream.getTracks().forEach((track) => { track.onended = () => stopCamera(); });
    if (local) {
      local.srcObject = stream;
      try { local.play?.()?.catch?.(() => {}); } catch { /* the picture is sent all the same */ }
    }
    sending = true;
    sendTimer = setInterval(sendOne, PICTURE_EVERY_MS);
    changed();
  }

  if (send) openCamera();

  return {
    get sending() { return sending; },
    get showing() { return showing; },
    /** The camera is on, or being opened: what the person last chose. */
    get wanted() { return wanted; },
    /** A tablet whose person refused the app the camera: the call is sound only. */
    get denied() { return denied; },
    /** 'iphone' or 'ipad' when the app said so; null for the Android tablet app. */
    get device() { return device; },
    /** The person turns their camera off, or back on, for this call. */
    setCamera(on) {
      if (closed || !send) return;
      if (native) {
        // The server keeps the choice and tells the app; off shows at once.
        if (!on) nativeSaid({ call: callId, state: 'off' });
        wanted = Boolean(on);
        try { onCamera(Boolean(on)); } catch { /* the caller says its own errors */ }
        return;
      }
      wanted = Boolean(on);
      if (!wanted) stopCamera();
      else if (!stream && !openTimer) { attempt = 0; openCamera(); }
    },
    /** A tablet: the person's choice as the server now holds it. */
    setOff(isOff) {
      if (closed || !native || !send || wanted === !isOff) return;
      if (isOff) nativeSaid({ call: callId, state: 'off' });
      wanted = !isOff;
      changed();
    },
    close() {
      if (closed) return;
      if (native) {
        win.removeEventListener?.(NATIVE_CAMERA_EVENT, onNative);
        if (localImage) localImage.removeAttribute?.('src');
        sending = false;
      }
      stopCamera();
      closed = true;
      wanted = false;
      showing = false;
      clearInterval(staleTimer);
      try { socket?.close(); } catch { /* already closed */ }
    },
  };
}
