import { afterEach, describe, expect, it, vi } from 'vitest';

import { NATIVE_CAMERA_EVENT, OPEN_TRIES_MS, PICTURE_EVERY_MS, STALE_MS, nativeDevice, pictureSize, startCallVideo } from './intercom-video.js';
import { deniedWords } from './intercom-words.js';

/** A window with a socket, a camera that answers as told, and canvases that keep what was drawn. */
function fakeWindow({ camera = () => Promise.reject(new Error('NotReadableError')), secure = true } = {}) {
  const sockets = [];
  const tracks = [];
  class Socket {
    constructor(url) {
      this.url = url;
      this.readyState = 1;
      this.bufferedAmount = 0;
      this.sent = [];
      this.closed = false;
      sockets.push(this);
    }

    send(data) { this.sent.push(data); }

    close() { this.closed = true; this.readyState = 3; }
  }
  const stream = () => {
    const track = { stopped: false, stop() { this.stopped = true; }, onended: null };
    tracks.push(track);
    return { getTracks: () => [track] };
  };
  const drawn = [];
  const canvas = () => ({
    width: 0,
    height: 0,
    getContext: () => ({ drawImage: (...args) => drawn.push(args), setTransform: (...args) => drawn.push(['turn', ...args]) }),
    toBlob(done) { done({ jpeg: true, width: this.width, height: this.height }); },
  });
  const win = {
    isSecureContext: secure,
    location: { protocol: 'http:', host: 'wall.test' },
    WebSocket: Socket,
    Blob: class { constructor(parts) { this.parts = parts; } },
    createImageBitmap: vi.fn((blob) => Promise.resolve({ width: 640, height: 360, blob, close: vi.fn() })),
    document: { createElement: () => canvas() },
    navigator: { mediaDevices: { getUserMedia: vi.fn(() => camera(stream)) } },
  };
  return { win, sockets, tracks, drawn, canvas };
}

const settle = async () => { for (let i = 0; i < 6; i += 1) await Promise.resolve(); };

describe("a wall's camera in a call", () => {
  let video;
  afterEach(() => { video?.close(); video = null; vi.useRealTimers(); });

  it('sends a picture no wider than it needs, never a bigger one than the camera gives', () => {
    expect(pictureSize(1280, 720)).toEqual({ width: 640, height: 360 });
    expect(pictureSize(320, 240)).toEqual({ width: 320, height: 240 });
    expect(pictureSize(0, 0)).toBe(null);
  });

  it('opens the camera, shows the person their own picture and sends small JPEGs', async () => {
    vi.useFakeTimers();
    const { win, sockets, tracks } = fakeWindow({ camera: (stream) => Promise.resolve(stream()) });
    const local = { videoWidth: 1280, videoHeight: 720, play: vi.fn(() => Promise.resolve()), pause: vi.fn(), srcObject: null };
    const onChange = vi.fn();
    video = startCallVideo('abc', { win, send: true, local, onChange });
    expect(sockets[0].url).toBe('ws://wall.test/api/intercom/video?call=abc');
    expect(video.sending).toBe(false);
    await settle();
    expect(win.navigator.mediaDevices.getUserMedia).toHaveBeenCalledWith(expect.objectContaining({ audio: false }));
    expect(video.sending).toBe(true);
    expect(local.srcObject).not.toBe(null);
    expect(onChange).toHaveBeenCalledTimes(1);
    vi.advanceTimersByTime(PICTURE_EVERY_MS * 2);
    expect(sockets[0].sent).toEqual([{ jpeg: true, width: 640, height: 360 }, { jpeg: true, width: 640, height: 360 }]);
    // A slow link: a picture is skipped, not queued.
    sockets[0].bufferedAmount = 10_000_000;
    vi.advanceTimersByTime(PICTURE_EVERY_MS * 2);
    expect(sockets[0].sent).toHaveLength(2);
    sockets[0].bufferedAmount = 0;

    // The person turns it off: the camera is closed, not just hidden.
    video.setCamera(false);
    expect(video.sending).toBe(false);
    expect(video.wanted).toBe(false);
    expect(tracks[0].stopped).toBe(true);
    expect(local.srcObject).toBe(null);
    vi.advanceTimersByTime(PICTURE_EVERY_MS * 4);
    expect(sockets[0].sent).toHaveLength(2);
    // ... and on again.
    video.setCamera(true);
    await settle();
    expect(video.sending).toBe(true);

    video.close();
    expect(tracks[1].stopped).toBe(true);
    expect(sockets[0].closed).toBe(true);
  });

  it('tries again while the house camera lets go, and gives up quietly', async () => {
    vi.useFakeTimers();
    let busy = 2;
    const { win } = fakeWindow({
      camera: (stream) => (busy-- > 0 ? Promise.reject(new Error('NotReadableError')) : Promise.resolve(stream())),
    });
    const local = { videoWidth: 640, videoHeight: 480, play: vi.fn(), pause: vi.fn() };
    video = startCallVideo('abc', { win, send: true, local });
    await settle();
    expect(video.sending).toBe(false);
    await vi.advanceTimersByTimeAsync(OPEN_TRIES_MS[1]);
    expect(video.sending).toBe(false);
    await vi.advanceTimersByTimeAsync(OPEN_TRIES_MS[2] - OPEN_TRIES_MS[1]);
    expect(video.sending).toBe(true);
    video.close();

    // No camera at all: every try fails, nothing is thrown, and it stops asking.
    const none = fakeWindow();
    video = startCallVideo('abc', { win: none.win, send: true, local });
    await vi.advanceTimersByTimeAsync(60_000);
    expect(video.sending).toBe(false);
    expect(none.win.navigator.mediaDevices.getUserMedia).toHaveBeenCalledTimes(OPEN_TRIES_MS.length);
  });

  it('does not open a camera it was not asked for, or one the browser does not give', async () => {
    const { win } = fakeWindow({ camera: (stream) => Promise.resolve(stream()) });
    video = startCallVideo('abc', { win, receive: true });
    await settle();
    expect(win.navigator.mediaDevices.getUserMedia).not.toHaveBeenCalled();
    video.setCamera(true);
    await settle();
    expect(win.navigator.mediaDevices.getUserMedia).not.toHaveBeenCalled();
    video.close();
    const plain = fakeWindow({ secure: false, camera: (stream) => Promise.resolve(stream()) });
    video = startCallVideo('abc', { win: plain.win, send: true });
    await settle();
    expect(plain.win.navigator.mediaDevices.getUserMedia).not.toHaveBeenCalled();
    expect(video.sending).toBe(false);
  });

  it('a camera hung up on while it was opening is closed at once', async () => {
    let give;
    const { win, tracks } = fakeWindow({ camera: (stream) => new Promise((resolve) => { give = () => resolve(stream()); }) });
    video = startCallVideo('abc', { win, send: true, local: { play: vi.fn(), pause: vi.fn() } });
    await settle();
    video.close();
    give();
    await settle();
    expect(tracks[0].stopped).toBe(true);
    expect(video.sending).toBe(false);
  });

  it("draws the other end's pictures and drops the picture when they stop", async () => {
    vi.useFakeTimers();
    const { win, sockets, canvas } = fakeWindow();
    const remote = canvas();
    const onChange = vi.fn();
    video = startCallVideo('abc', { win, receive: true, remote, onChange });
    expect(video.showing).toBe(false);
    sockets[0].onmessage({ data: 'words are not a picture' });
    sockets[0].onmessage({ data: new ArrayBuffer(8) });
    await settle();
    expect(video.showing).toBe(true);
    expect([remote.width, remote.height]).toEqual([640, 360]);
    expect(onChange).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(STALE_MS + 1500);
    expect(video.showing).toBe(false);
    expect(onChange).toHaveBeenCalledTimes(2);
  });

  it('turns the picture of a camera mounted upside down', async () => {
    vi.useFakeTimers();
    const { win, drawn } = fakeWindow({ camera: (stream) => Promise.resolve(stream()) });
    const local = { videoWidth: 640, videoHeight: 360, play: vi.fn(), pause: vi.fn() };
    video = startCallVideo('abc', { win, send: true, upsideDown: true, local });
    await settle();
    vi.advanceTimersByTime(PICTURE_EVERY_MS);
    expect(drawn[0]).toEqual(['turn', -1, 0, 0, -1, 640, 360]);
  });
});

describe("a tablet's camera in a call, held by its app", () => {
  let video;
  afterEach(() => { video?.close(); video = null; vi.useRealTimers(); });

  /** A window that can hear the app, with the fake socket and camera of the wall's tests. */
  function tabletWindow() {
    const made = fakeWindow({ camera: (stream) => Promise.resolve(stream()) });
    const target = new EventTarget();
    made.win.addEventListener = target.addEventListener.bind(target);
    made.win.removeEventListener = target.removeEventListener.bind(target);
    made.say = (detail) => target.dispatchEvent(new CustomEvent(NATIVE_CAMERA_EVENT, { detail }));
    return made;
  }
  const image = () => ({ src: '', removeAttribute(name) { if (name === 'src') this.src = ''; } });
  const PICTURE = 'data:image/jpeg;base64,/9j/4AAQ';

  it('never opens a camera itself, and shows what the app says it sent', async () => {
    vi.useFakeTimers();
    const { win, sockets, say } = tabletWindow();
    const localImage = image();
    const onChange = vi.fn();
    video = startCallVideo('abc', { win, send: true, native: true, localImage, onChange });
    await settle();
    expect(win.navigator.mediaDevices.getUserMedia).not.toHaveBeenCalled();
    expect(video.sending).toBe(false);
    expect(video.wanted).toBe(true);
    // Another call's, or something that is no picture: not shown.
    say({ call: 'other', state: 'on', picture: PICTURE });
    expect(video.sending).toBe(false);
    say({ call: 'abc', state: 'on', picture: 'javascript:alert(1)' });
    expect(localImage.src).toBe('');
    say({ call: 'abc', state: 'on', picture: PICTURE });
    expect(video.sending).toBe(true);
    expect(localImage.src).toBe(PICTURE);
    expect(sockets[0].sent).toEqual([]);
    // The app goes quiet (it crashed, the kiosk left the front): the words go.
    vi.advanceTimersByTime(STALE_MS + 1100);
    expect(video.sending).toBe(false);
    expect(localImage.src).toBe('');
    expect(onChange).toHaveBeenCalled();
  });

  it('Stop camera asks the server, shows off at once and ignores a late picture', () => {
    const { win, say } = tabletWindow();
    const localImage = image();
    const onCamera = vi.fn();
    video = startCallVideo('abc', { win, send: true, native: true, localImage, onCamera });
    say({ call: 'abc', state: 'on', picture: PICTURE });
    video.setCamera(false);
    expect(onCamera).toHaveBeenCalledWith(false);
    expect(video.sending).toBe(false);
    expect(video.wanted).toBe(false);
    say({ call: 'abc', state: 'on', picture: PICTURE });
    expect(video.sending).toBe(false);
    // The server's word of the choice is followed too (turned back on elsewhere).
    video.setOff(false);
    expect(video.wanted).toBe(true);
    say({ call: 'abc', state: 'on', picture: PICTURE });
    expect(video.sending).toBe(true);
    // Hung up: nothing more is heard.
    video.close();
    say({ call: 'abc', state: 'on', picture: PICTURE });
    expect(video.sending).toBe(false);
  });

  it('a call that starts with the camera off waits for Start camera', () => {
    const { win, say } = tabletWindow();
    video = startCallVideo('abc', { win, send: true, native: true, off: true });
    expect(video.wanted).toBe(false);
    say({ call: 'abc', state: 'on', picture: PICTURE });
    expect(video.sending).toBe(false);
  });

  it('knows the app was refused the camera, said before or after it listens', () => {
    const { win, say } = tabletWindow();
    const onChange = vi.fn();
    video = startCallVideo('abc', { win, send: true, native: true, onChange });
    expect(video.denied).toBe(false);
    say({ call: 'abc', state: 'denied' });
    expect(video.denied).toBe(true);
    expect(video.sending).toBe(false);
    expect(onChange).toHaveBeenCalledTimes(1);
    video.close();
    win.__hfCallCamera = { call: 'abc', state: 'denied' };
    video = startCallVideo('abc', { win, send: true, native: true });
    expect(video.denied).toBe(true);
    video.close();
    video = startCallVideo('next', { win, send: true, native: true });
    expect(video.denied).toBe(false);
  });

  it('keeps the kind of device the iOS app says, whose words the refusal is said in (#267)', () => {
    const { win, say } = tabletWindow();
    video = startCallVideo('abc', { win, send: true, native: true });
    expect(video.device).toBe(null);
    say({ call: 'abc', state: 'denied', device: 'ipad' });
    expect(video.device).toBe('ipad');
    // Anything else is not a device's word: the Android tablet's sentence stays.
    say({ call: 'abc', state: 'denied', device: 'toaster' });
    expect(video.device).toBe('ipad');
    video.close();
    win.__hfCallCamera = { call: 'abc', state: 'denied', device: 'iphone' };
    video = startCallVideo('abc', { win, send: true, native: true });
    expect(video.device).toBe('iphone');
    expect(nativeDevice('ipad')).toBe('ipad');
    expect(nativeDevice(undefined)).toBe(null);
  });

  it('says the refusal in the device\'s own words', () => {
    expect(deniedWords('iphone')).toContain('iPhone');
    expect(deniedWords('ipad')).toContain('iPad');
    expect(deniedWords(null)).toContain('tablet');
    expect(deniedWords('iphone')).not.toContain('tablet');
  });
});
