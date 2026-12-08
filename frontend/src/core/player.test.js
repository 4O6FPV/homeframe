/**
 * Transport ladder — NFR-3, M2 exit gate.
 *
 * "Live view via go2rtc WebRTC/MSE; MJPEG only as fallback."
 *
 * The order is a CPU budget, not a preference: MJPEG decodes every frame on
 * the CPU and will eat a core per stream on a Pi. These tests assert it is
 * only ever reached after the hardware-decoded transports have actually
 * failed.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { CameraPlayer, RACE_HEAD_START_MS, Transport } from './player.js';

let peers;

function installWebRTC({ works = true, emitsTrack = true } = {}) {
  peers = [];
  global.RTCPeerConnection = class {
    constructor() {
      this.receivers = [{ track: { stop: vi.fn() } }];
      this.closed = false;
      peers.push(this);
    }
    addTransceiver() {}
    getReceivers() {
      return this.receivers;
    }
    async createOffer() {
      if (!works) throw new Error('cannot create offer');
      return { type: 'offer', sdp: 'v=0 offer' };
    }
    async setLocalDescription(offer) {
      this.localDescription = offer;
      if (emitsTrack) {
        // Fire asynchronously, as a real connection would.
        setTimeout(() => this.ontrack?.({ streams: [{ id: 'mock-stream' }] }), 0);
      }
    }
    async setRemoteDescription() {}
    close() {
      this.closed = true;
    }
  };
}

function makeVideo() {
  const video = document.createElement('video');
  video.play = vi.fn().mockResolvedValue(undefined);
  video.load = vi.fn();
  return video;
}

function makeApi(overrides = {}) {
  return {
    negotiateWebRTC: vi.fn().mockResolvedValue({ type: 'answer', sdp: 'v=0 answer' }),
    mseUrl: (stream) => `ws://localhost/mse?src=${stream}`,
    mjpegUrl: (stream) => `/api/frigate/mjpeg/${stream}`,
    snapshotUrl: (camera) => `/api/frigate/snapshot/${camera}`,
    ...overrides,
  };
}

function makePlayer(api = makeApi(), onTransport = vi.fn()) {
  const video = makeVideo();
  const image = document.createElement('img');
  const player = new CameraPlayer({
    video,
    image,
    stream: 'frontdoor_sub',
    camera: 'frontdoor',
    api,
    onTransport,
  });
  return { player, video, image, onTransport };
}

beforeEach(() => {
  installWebRTC();
  // Neither MSE nor a real image loader exists in jsdom; individual tests
  // install what they need.
  delete global.MediaSource;
});

afterEach(() => {
  vi.restoreAllMocks();
  delete global.RTCPeerConnection;
  delete global.MediaSource;
});

describe('transport preference', () => {
  it('uses WebRTC when it works, and never touches MJPEG', async () => {
    const api = makeApi();
    const { player, image, onTransport } = makePlayer(api);

    await player.start();

    expect(player.transport).toBe(Transport.WEBRTC);
    expect(onTransport).toHaveBeenCalledWith(Transport.WEBRTC);
    expect(api.negotiateWebRTC).toHaveBeenCalledWith(
      'frontdoor_sub',
      expect.objectContaining({ type: 'offer' }),
    );
    expect(image.getAttribute('src')).toBeNull();
  });

  it('negotiates through the backend, never Frigate directly', async () => {
    const api = makeApi();
    const { player } = makePlayer(api);
    await player.start();

    // The player is handed an api object; it has no notion of Frigate's
    // address and cannot construct one.
    expect(api.negotiateWebRTC).toHaveBeenCalledOnce();
    const [stream] = api.negotiateWebRTC.mock.calls[0];
    expect(stream).toBe('frontdoor_sub');
  });

  it('falls back to MJPEG only after WebRTC and MSE both fail', async () => {
    delete global.RTCPeerConnection; // no WebRTC
    // no MediaSource either
    const api = makeApi();
    const { player, image, onTransport } = makePlayer(api);

    const start = player.start();
    // The image "loads" once src is set.
    await vi.waitFor(() => expect(image.getAttribute('src')).toBeTruthy());
    image.onload?.();
    await start;

    expect(player.transport).toBe(Transport.MJPEG);
    expect(onTransport).toHaveBeenCalledWith(Transport.MJPEG);
    // MJPEG addresses the camera, not the go2rtc stream.
    expect(image.getAttribute('src')).toBe('/api/frigate/mjpeg/frontdoor');
  });

  it('does not reach MJPEG when WebRTC succeeds, even if MSE is unavailable', async () => {
    const { player, image } = makePlayer();
    await player.start();
    expect(player.transport).toBe(Transport.WEBRTC);
    expect(image.getAttribute('src')).toBeNull();
  });

  it('reports failure when every transport fails', async () => {
    delete global.RTCPeerConnection;
    const api = makeApi({ mjpegUrl: null });
    const { player, onTransport } = makePlayer(api);

    await player.start();

    expect(player.transport).toBeNull();
    expect(onTransport).toHaveBeenLastCalledWith(null, expect.any(Error));
  });

  it('falls forward when go2rtc refuses the stream', async () => {
    const api = makeApi({
      negotiateWebRTC: vi.fn().mockRejectedValue(new Error('502')),
    });
    const { player, image } = makePlayer(api);

    const start = player.start();
    await vi.waitFor(() => expect(image.getAttribute('src')).toBeTruthy());
    image.onload?.();
    await start;

    expect(player.transport).toBe(Transport.MJPEG);
  });

  it('falls forward when WebRTC answers but produces no track', async () => {
    // A camera that negotiates then goes silent must not hold the tile on a
    // black rectangle forever.
    installWebRTC({ emitsTrack: false });
    vi.useFakeTimers();
    const api = makeApi();
    const { player, image } = makePlayer(api);

    const start = player.start();
    await vi.advanceTimersByTimeAsync(7000); // past the attempt timeout
    vi.useRealTimers();
    await vi.waitFor(() => expect(image.getAttribute('src')).toBeTruthy());
    image.onload?.();
    await start;

    expect(player.transport).toBe(Transport.MJPEG);
  });
});

describe('teardown', () => {
  it('stops receiver tracks, not just the connection', async () => {
    // Closing a PeerConnection alone can leave the decoder attached until GC,
    // which on a Pi means the CPU never comes back.
    const { player } = makePlayer();
    await player.start();
    const peer = peers.at(-1);
    const track = peer.receivers[0].track;

    player.stop();

    expect(track.stop).toHaveBeenCalled();
    expect(peer.closed).toBe(true);
  });

  it('clears the MJPEG src so the connection actually closes', async () => {
    delete global.RTCPeerConnection;
    const { player, image } = makePlayer();

    const start = player.start();
    await vi.waitFor(() => expect(image.getAttribute('src')).toBeTruthy());
    image.onload?.();
    await start;

    player.stop();
    // An <img> on an MJPEG URL keeps the socket open until src is removed.
    expect(image.getAttribute('src')).toBeNull();
  });

  it('keeps the poster when a hardware transport stops (board-2)', async () => {
    // Every wake showed a live tile as black → shimmer → still → video,
    // because stop() cleared the <img> whatever had been streaming. Only an
    // MJPEG attempt owns that src; WebRTC and MSE paint into the <video>.
    const { player, image } = makePlayer();
    image.setAttribute('src', '/api/frigate/snapshot/frontdoor');
    await player.start();
    expect(player.transport).toBe('webrtc');
    player.stop();
    expect(image.getAttribute('src')).toBe('/api/frigate/snapshot/frontdoor');
  });

  it('a failed MJPEG attempt still clears the stream it opened', async () => {
    // Keyed on the attempt having written the src, not on the transport
    // having succeeded: a rejected attempt leaves the <img> pulling the
    // multipart stream, which is the leak the clear exists to stop.
    delete global.RTCPeerConnection;
    const { player, image } = makePlayer();
    const start = player.start();
    await vi.waitFor(() => expect(image.getAttribute('src')).toBeTruthy());
    image.onerror?.();
    await start;
    expect(player.transport).toBeNull();
    expect(image.getAttribute('src')).toBeNull();
  });

  it('reports no transport after stopping', async () => {
    const { player, onTransport } = makePlayer();
    await player.start();
    player.stop();
    expect(player.transport).toBeNull();
    expect(onTransport).toHaveBeenLastCalledWith(null);
  });

  it('a stop during negotiation does not leave a transport running', async () => {
    let release;
    const api = makeApi({
      negotiateWebRTC: vi.fn(
        () => new Promise((resolve) => {
          release = () => resolve({ type: 'answer', sdp: 'v=0' });
        }),
      ),
    });
    const { player } = makePlayer(api);

    const start = player.start();
    // Wait until negotiation is actually in flight — stopping before it began
    // would leave `release` uncaptured and the promise pending forever.
    await vi.waitFor(() => expect(api.negotiateWebRTC).toHaveBeenCalled());

    player.stop();
    release();
    await start;

    expect(player.transport).toBeNull();
  });

  it('stop is safe to call twice', async () => {
    const { player } = makePlayer();
    await player.start();
    player.stop();
    expect(() => player.stop()).not.toThrow();
  });
});

describe('the MSE transport on a 24/7 wall', () => {
  /* Two leaks with no ceiling on a kiosk that runs for weeks: the handover
   * object URL pinned a MediaSource per attempt for the life of the document,
   * and a post-setup appendBuffer error rejected into a settled promise —
   * swallowed — while socket.onmessage kept pushing every fragment into an
   * unbounded queue over a frozen picture. */
  let mseSockets;
  let mediaSources;
  let realCreate;
  let realRevoke;

  class FakeSourceBuffer {
    constructor() {
      this.updating = false;
      this.appended = [];
      this.failNext = false;
    }

    addEventListener() {}

    appendBuffer(data) {
      if (this.failNext) throw new Error('QuotaExceededError');
      this.appended.push(data);
    }
  }

  beforeEach(() => {
    delete global.RTCPeerConnection; // straight to MSE
    mseSockets = [];
    mediaSources = [];
    vi.stubGlobal('WebSocket', class {
      constructor(url) {
        this.url = url;
        this.closed = false;
        mseSockets.push(this);
      }
      send() {}
      close() {
        this.closed = true;
        this.onclose?.();
      }
    });
    global.MediaSource = class {
      constructor() {
        this.listeners = {};
        mediaSources.push(this);
      }
      addEventListener(name, fn) {
        this.listeners[name] = fn;
      }
      addSourceBuffer() {
        this.sourceBuffer = new FakeSourceBuffer();
        return this.sourceBuffer;
      }
    };
    realCreate = URL.createObjectURL;
    realRevoke = URL.revokeObjectURL;
    URL.createObjectURL = vi.fn(() => 'blob:mse-handover');
    URL.revokeObjectURL = vi.fn();
  });

  afterEach(() => {
    URL.createObjectURL = realCreate;
    URL.revokeObjectURL = realRevoke;
    vi.unstubAllGlobals();
  });

  /** Drive the fake go2rtc socket until the MSE transport takes hold. */
  async function established() {
    const { player, video, onTransport } = makePlayer();
    const start = player.start();
    await vi.waitFor(() => expect(mediaSources.length).toBe(1));
    const source = mediaSources[0];
    source.listeners.sourceopen();
    const socket = mseSockets.at(-1);
    socket.onmessage({ data: JSON.stringify({ type: 'mse', value: 'avc1.64001f' }) });
    await start;
    return { player, video, onTransport, source, socket };
  }

  it('takes hold once go2rtc announces the codec', async () => {
    const { player, onTransport } = await established();
    expect(player.transport).toBe(Transport.MSE);
    expect(onTransport).toHaveBeenLastCalledWith(Transport.MSE);
  });

  it('revokes the handover URL the moment the source opens', async () => {
    // The element holds the MediaSource itself once attached; unrevoked, the
    // URL pins it for the life of the document — one more per reconnect.
    await established();
    expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:mse-handover');
  });

  it('teardown revokes as a backstop when the source never opened', async () => {
    const { player } = makePlayer();
    const start = player.start();
    await vi.waitFor(() => expect(mediaSources.length).toBe(1));
    expect(URL.revokeObjectURL).not.toHaveBeenCalled();

    player.stop();
    await start;
    expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:mse-handover');
  });

  it('routes a post-setup append failure to the ladder instead of freezing', async () => {
    const { player, onTransport, source, socket } = await established();
    onTransport.mockClear();

    source.sourceBuffer.failNext = true;
    socket.onmessage({ data: new ArrayBuffer(8) });

    // The transport tore itself down — the socket cannot keep queueing
    // fragments forever over a frozen picture…
    expect(socket.closed).toBe(true);
    expect(player.transport).toBeNull();
    // …and the tile hears the same shape as the ladder running dry, so it
    // falls back to stills and retries rather than freezing silently.
    expect(onTransport).toHaveBeenCalledTimes(1);
    expect(onTransport).toHaveBeenLastCalledWith(null, expect.any(Error));
  });

  it('a deliberate stop still reports (null) with no error', async () => {
    // The failure path must not fire on the way out: teardown closes the
    // socket, whose own onclose lands back in the failure handler.
    const { player, onTransport } = await established();
    onTransport.mockClear();

    player.stop();
    expect(onTransport).toHaveBeenCalledTimes(1);
    expect(onTransport).toHaveBeenLastCalledWith(null);
  });
});

describe('the tier transport list (#121)', () => {
  // Served since the tier ladder (low = ["mjpeg"]) and read by nothing: a Pi 3
  // burned two six-second timeouts on WebRTC and MSE it could never decode
  // before reaching the one transport its tier names.
  const api = {
    negotiateWebRTC: () => { throw new Error('webrtc attempted'); },
    mseUrl: () => { throw new Error('mse attempted'); },
    mjpegUrl: (camera) => `/api/frigate/mjpeg/${camera}`,
  };

  it('skips transports the tier does not allow', async () => {
    const image = document.createElement('img');
    // jsdom never loads images; resolve the mjpeg attempt by firing onload.
    const player = new CameraPlayer({
      video: document.createElement('video'),
      image, stream: 'frontdoor_main', camera: 'frontdoor', api,
      transports: ['mjpeg'],
    });
    const started = player.start();
    await new Promise((resolve) => setTimeout(resolve, 0));
    image.onload?.();
    await started;
    // WebRTC and MSE were never attempted (their stubs throw), and MJPEG won.
    expect(player.transport).toBe('mjpeg');
    expect(image.src).toContain('/api/frigate/mjpeg/frontdoor');
  });

  it('an absent list keeps every transport, so old servers change nothing', () => {
    const player = new CameraPlayer({
      video: document.createElement('video'),
      image: document.createElement('img'),
      stream: 's', camera: 'c', api, transports: null,
    });
    expect(player.transports).toBeNull();
  });
});


describe('asking the server to warm a stream', () => {
  it('posts the stream with the CSRF token, and a refusal is no error', async () => {
    document.cookie = 'hadash_csrf=tok-123';
    const calls = [];
    globalThis.fetch = vi.fn(async (url, init) => { calls.push({ url: String(url), init }); return { ok: calls.length === 1 }; });
    const { warmStream } = await import('./player.js');
    await expect(warmStream('door_sub')).resolves.toBe(true);
    expect(calls[0].url).toContain('/api/frigate/warm');
    expect(JSON.parse(calls[0].init.body)).toEqual({ stream: 'door_sub' });
    expect(calls[0].init.headers['X-CSRF-Token']).toBe('tok-123');
    await expect(warmStream('door_sub')).resolves.toBe(false);
    globalThis.fetch = vi.fn(async () => { throw new Error('offline'); });
    await expect(warmStream('door_sub')).resolves.toBe(false);
  });
});

describe('racing MSE against a slow WebRTC (#135)', () => {
  let sockets;
  let sources;
  let realCreate;
  let realRevoke;

  beforeEach(() => {
    vi.useFakeTimers();
    sockets = [];
    sources = [];
    vi.stubGlobal('WebSocket', class {
      constructor() {
        this.closed = false;
        sockets.push(this);
      }
      close() {
        this.closed = true;
        this.onclose?.();
      }
    });
    global.MediaSource = class {
      constructor() {
        sources.push(this);
        this.listeners = {};
      }
      addEventListener(name, fn) {
        this.listeners[name] = fn;
      }
      addSourceBuffer() {
        return { addEventListener() {}, appendBuffer() {}, updating: false };
      }
    };
    realCreate = URL.createObjectURL;
    realRevoke = URL.revokeObjectURL;
    URL.createObjectURL = vi.fn(() => 'blob:x');
    URL.revokeObjectURL = vi.fn();
    vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(() => {});
  });

  afterEach(() => {
    vi.useRealTimers();
    URL.createObjectURL = realCreate;
    URL.revokeObjectURL = realRevoke;
    vi.unstubAllGlobals();
  });

  /** go2rtc announces the codec on the MSE socket, then a frame decodes. */
  async function mseAnnounces() {
    sources.at(-1).listeners.sourceopen();
    sockets.at(-1).onmessage({ data: JSON.stringify({ type: 'mse', value: 'avc1.64001f' }) });
    await vi.advanceTimersByTimeAsync(0);
  }

  it('does not open MSE while WebRTC is within its head start and gets a frame', async () => {
    const { player, onTransport } = makePlayer();
    const start = player.start();
    await vi.advanceTimersByTimeAsync(10);
    player._probe.dispatchEvent(new Event('loadeddata'));
    await start;

    expect(player.transport).toBe(Transport.WEBRTC);
    expect(onTransport).toHaveBeenCalledTimes(1);
    expect(sockets).toHaveLength(0);
    expect(player._probe).toBeNull();
  });

  it('starts MSE after the head start when WebRTC shows no frame, and MSE wins', async () => {
    const { player, video, onTransport } = makePlayer();
    const start = player.start();
    await vi.advanceTimersByTimeAsync(RACE_HEAD_START_MS - 100);
    expect(sockets).toHaveLength(0);
    await vi.advanceTimersByTimeAsync(200);
    expect(sockets).toHaveLength(1);

    await mseAnnounces();
    video.dispatchEvent(new Event('loadeddata'));
    await start;

    expect(player.transport).toBe(Transport.MSE);
    expect(onTransport).toHaveBeenCalledTimes(1);
    expect(onTransport).toHaveBeenCalledWith(Transport.MSE);
    // The loser is gone: its peer closed, its tracks stopped.
    expect(peers[0].closed).toBe(true);
    expect(peers[0].receivers[0].track.stop).toHaveBeenCalled();
    expect(sockets[0].closed).toBe(false);
  });

  it('WebRTC can still win after MSE started, and MSE is torn down', async () => {
    const { player, video, onTransport } = makePlayer();
    const start = player.start();
    await vi.advanceTimersByTimeAsync(RACE_HEAD_START_MS + 10);
    await mseAnnounces();
    const stream = player._probe.srcObject;
    expect(stream).toEqual({ id: 'mock-stream' });
    player._probe.dispatchEvent(new Event('loadeddata'));
    await start;

    expect(player.transport).toBe(Transport.WEBRTC);
    expect(onTransport).toHaveBeenCalledTimes(1);
    expect(onTransport).toHaveBeenCalledWith(Transport.WEBRTC);
    expect(sockets[0].closed).toBe(true);
    expect(video.srcObject).toEqual(stream);
    // Nothing left listening on the closed socket.
    expect(sockets[0].onclose).toBeNull();
  });

  it('starts MSE at once when WebRTC fails outright', async () => {
    installWebRTC({ works: false });
    const { player, video, onTransport } = makePlayer();
    const start = player.start();
    await vi.advanceTimersByTimeAsync(10);
    expect(sockets).toHaveLength(1);
    await mseAnnounces();
    video.dispatchEvent(new Event('loadeddata'));
    await start;
    expect(onTransport).toHaveBeenCalledWith(Transport.MSE);
  });

  it('falls to MJPEG only when both raced transports fail', async () => {
    installWebRTC({ works: false });
    const { player, image, onTransport } = makePlayer();
    const start = player.start();
    await vi.advanceTimersByTimeAsync(10);
    sockets[0].onclose?.();
    await vi.advanceTimersByTimeAsync(10);
    expect(image.getAttribute('src')).toBeTruthy();
    image.onload();
    await start;
    expect(onTransport).toHaveBeenLastCalledWith(Transport.MJPEG);
  });

  it('a stop mid-race leaves no connection behind', async () => {
    const { player } = makePlayer();
    player.start();
    await vi.advanceTimersByTimeAsync(RACE_HEAD_START_MS + 10);
    player.stop();
    expect(peers[0].closed).toBe(true);
    expect(sockets[0].closed).toBe(true);
    expect(player._probe).toBeNull();
  });

  it('never races on the light tier: MJPEG only, no peer, no socket', async () => {
    const video = makeVideo();
    const image = document.createElement('img');
    const player = new CameraPlayer({
      video, image, stream: 's', camera: 'c', api: makeApi(), transports: ['mjpeg'], onTransport: vi.fn(),
    });
    const start = player.start();
    await vi.advanceTimersByTimeAsync(10);
    image.onload();
    await start;
    expect(peers).toHaveLength(0);
    expect(sockets).toHaveLength(0);
    expect(player.transport).toBe(Transport.MJPEG);
  });
});
