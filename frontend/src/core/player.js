/**
 * Live video player with the NFR-3 transport ladder.
 *
 * "Cameras MUST prefer hardware-decoded WebRTC/MSE (go2rtc); MJPEG only as
 *  fallback"
 *
 * The order is not a preference, it is a CPU budget. On a Pi 5, WebRTC and MSE
 * hand H.264 to the hardware decoder; MJPEG decodes every frame as a separate
 * JPEG on the CPU and will eat a core per stream. So MJPEG is reached only when
 * both of the others have actually failed — never as a shortcut.
 *
 * Each attempt gets a bounded window. A camera that is merely slow must not
 * hold the tile on a black rectangle indefinitely; falling forward to the next
 * transport is better than waiting.
 */

import { withBase } from './base.js';
import { marks } from './marks.js';
import { Transport } from './transport.js';

export { Transport };

/**
 * Run `done` once `video` has a decoded picture to show — immediately if it
 * already has one. `requestVideoFrameCallback` where the browser has it (it
 * fires on the first presented frame), else `loadeddata`.
 */
export function whenFirstFrame(video, done) {
  if (video.readyState >= 2 && video.videoWidth > 0) {
    done();
    return;
  }
  let called = false;
  const once = () => {
    if (called) return;
    called = true;
    video.removeEventListener?.('loadeddata', once);
    done();
  };
  if (typeof video.requestVideoFrameCallback === 'function') {
    video.requestVideoFrameCallback(() => once());
  }
  video.addEventListener?.('loadeddata', once);
}

/**
 * The picture on screen as a JPEG data URL, or null: the poster a stopped tile
 * keeps (widgets/camera/stream.js). WebRTC and MSE paint into the <video>;
 * MJPEG streams through the <img>, which the player clears on stop — so either
 * way the frame has to be read before stopping and written back after. Here, in
 * the player's own code, because only a tile that has a player has one.
 */
export function captureFrame(video, still, player) {
  const source = !video.hidden && video.videoWidth && !video.classList.contains('is-pending')
    ? video
    : player?.transport === Transport.MJPEG && still.naturalWidth ? still : null;
  if (!source) return null;
  try {
    const w = source.videoWidth || source.naturalWidth;
    const h = source.videoHeight || source.naturalHeight;
    const scale = Math.min(1, 960 / w);
    const canvas = document.createElement('canvas');
    canvas.width = Math.round(w * scale);
    canvas.height = Math.round(h * scale);
    canvas.getContext('2d').drawImage(source, 0, 0, canvas.width, canvas.height);
    return canvas.toDataURL('image/jpeg', 0.82);
  } catch {
    // No frame yet, or not readable here: the ordinary poster path runs.
    return null;
  }
}

const csrf = () => {
  const found = document.cookie.match(/(?:^|;\s*)hadash_csrf=([^;]+)/);
  return found ? decodeURIComponent(found[1]) : '';
};

/**
 * Have the server hold this stream's camera connection up for a few seconds: a
 * camera is about to be opened (frigate/client.py `warm`). Fire and forget: a
 * refusal, or a server that does not know the route, costs nothing. Here, in
 * the player's own code, because only a tile with a player asks.
 */
export function warmStream(stream) {
  return fetch(withBase('/api/frigate/warm'), {
    method: 'POST',
    credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf() },
    body: JSON.stringify({ stream }),
  }).then((response) => response.ok, () => false);
}

/**
 * WHEP signaling through our backend (which relays it to go2rtc): the offer
 * out, the answer back. A page's `api.negotiateWebRTC` replaces it (a test).
 * Here rather than in runtime/frigate.js because only a player ever calls it.
 */
export async function negotiateWebRTC(stream, offer) {
  const response = await fetch(withBase('/api/frigate/webrtc'), {
    method: 'POST',
    credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf() },
    body: JSON.stringify({ stream, sdp: offer.sdp, type: offer.type }),
  });
  if (!response.ok) throw Object.assign(new Error(`WebRTC negotiation failed: ${response.status}`), { status: response.status });
  return response.json();
}

/** How long each transport gets to produce a frame before we move on. */
const ATTEMPT_TIMEOUT_MS = 6000;

/**
 * How long WebRTC runs alone before MSE is started beside it (#135).
 *
 * WebRTC is the preferred transport and, on a healthy LAN, has a picture in
 * about a second, so a camera that is merely a little slow should not pay for
 * a second connection. But a camera whose WebRTC stalls (ICE that never
 * completes, a track that never carries a frame) used to wait out the whole
 * six-second attempt before MSE even began. After this head start MSE joins,
 * and whichever shows a frame first wins; the other is torn down. A WebRTC
 * that fails outright before then starts MSE at once.
 */
export const RACE_HEAD_START_MS = 1500;

export class CameraPlayer {
  /**
   * @param {object} options
   * @param {HTMLVideoElement} options.video
   * @param {HTMLImageElement} options.image  used for the MJPEG/snapshot path
   * @param {string} options.stream go2rtc stream name (validated server-side)
   * @param {string} options.camera Frigate camera name
   * @param {object} options.api { negotiateWebRTC, mseUrl, mjpegUrl, snapshotUrl }
   * @param {(transport: string|null, error?: Error) => void} [options.onTransport]
   *
   * `stream` and `camera` are deliberately separate. WebRTC and MSE address a
   * go2rtc *stream* (`frontdoor_sub`), while Frigate's MJPEG endpoint addresses
   * a *camera* (`frontdoor`) and picks its own stream. Conflating them yields a
   * 404 on the fallback path — the one path that only runs when everything
   * else already failed, so the bug would surface exactly when it hurts most.
   */
  constructor({ video, image, stream, camera, api, onTransport = null, transports = null, openedAt }) {
    this.video = video;
    this.image = image;
    this.stream = stream;
    this.camera = camera ?? stream;
    this.api = api;
    this.onTransport = onTransport;
    // The open's stopwatch (core/marks.js), counting from when the tile was asked for.
    this.openedAt = openedAt;
    /* The tier's own transport list, served with the capabilities. It existed
     * server-side since the tier ladder (low = ["mjpeg"]) and no player read
     * it: a Pi 3 spent two six-second timeouts failing WebRTC and MSE it was
     * never going to decode before reaching the one transport its tier names —
     * twelve seconds of black on every tap. Null keeps every transport, so
     * nothing changes for a panel whose server predates the field. */
    this.transports = Array.isArray(transports) && transports.length ? transports : null;

    this.transport = null;
    this._peer = null;
    this._socket = null;
    this._stopped = true;
    this._attemptToken = 0;
    // Whether an MJPEG attempt has written the <img> src. Only that attempt
    // may clear it: under WebRTC and MSE the <img> is the tile's poster.
    this._imageOwned = false;
    // The MSE handover URL, held so teardown can revoke it if 'sourceopen'
    // never fires. Each one pins a MediaSource for the life of the document,
    // which on a 24/7 kiosk is a leak with no ceiling.
    this._mediaSourceUrl = null;
    // The scratch <video> a raced WebRTC attempt decodes into (see _race).
    this._probe = null;
  }

  /** Whether the <img> is the stream's: from the moment an MJPEG attempt writes
   *  its src, not only once the first frame has arrived. */
  get ownsImage() {
    return this._imageOwned;
  }

  _mark(step, detail) {
    marks.mark(this.camera, step, detail);
  }

  /** The rung that took hold, and the first decoded frame after it. */
  _markFrame() {
    this._mark('transport', this.transport);
    this.video?.requestVideoFrameCallback?.(() => this._mark('frame'));
  }

  async start() {
    this._stopped = false;
    marks.open(this.camera, this.openedAt);
    this._mark('start');
    const token = ++this._attemptToken;

    if (this._canRace()) {
      try {
        await this._race(token);
        return;
      } catch (error) {
        this._teardownTransports();
        if (this._stopped || token !== this._attemptToken) return;
        this._lastError = error;
        // Both raced transports failed: only MJPEG is left.
        await this._ladder(token, ['mjpeg']);
        return;
      }
    }
    await this._ladder(token, ['webrtc', 'mse', 'mjpeg']);
  }

  async _ladder(token, names) {
    const attempts = {
      webrtc: () => this._startWebRTC(),
      mse: () => this._startMSE(),
      mjpeg: () => this._startMJPEG(),
    };
    const ladder = names.map((name) => [name, attempts[name]]);
    for (const [name, attempt] of ladder) {
      if (this.transports && !this.transports.includes(name)) continue;
      if (this._stopped || token !== this._attemptToken) return;
      try {
        await attempt();
        return; // a transport took hold
      } catch (error) {
        // Tear down whatever the failed attempt left behind before trying the
        // next one; a half-open PeerConnection still holds resources.
        this._teardownTransports();
        if (this._stopped || token !== this._attemptToken) return;
        this._lastError = error;
      }
    }

    this.transport = null;
    this.onTransport?.(null, this._lastError);
  }

  /** Both hardware transports are allowed and this browser has both. */
  _canRace() {
    const allowed = (name) => !this.transports || this.transports.includes(name);
    return allowed('webrtc') && allowed('mse')
      && typeof RTCPeerConnection !== 'undefined'
      && typeof MediaSource !== 'undefined' && !!this.api.mseUrl;
  }

  /**
   * WebRTC first, MSE beside it after RACE_HEAD_START_MS, the first picture
   * wins (#135).
   *
   * The two cannot both paint into the tile's <video>, so WebRTC decodes into a
   * private muted scratch <video> and only hands its stream to the tile's
   * element if it wins; MSE uses the tile's element directly. Neither commits
   * (reports a transport) until it has a decoded frame, and the loser is torn
   * down before the winner reports, so there is one connection and one audio
   * path afterwards. Rejects only when both have failed.
   */
  async _race(token) {
    let timer = null;
    const name = await new Promise((resolve, reject) => {
      let mseStarted = false;
      let open = 1; // attempts still running
      const failed = (error) => {
        this._lastError = error;
        open -= 1;
        if (open === 0) reject(error);
      };
      const startMSE = () => {
        if (mseStarted || this._stopped || token !== this._attemptToken) return;
        mseStarted = true;
        open += 1;
        this._startMSE({ race: true }).then(() => resolve('mse'), failed);
      };
      timer = setTimeout(startMSE, RACE_HEAD_START_MS);
      this._startWebRTC({ race: true }).then(() => resolve('webrtc'), (error) => {
        // Failing outright before the head start is up: MSE goes now.
        startMSE();
        failed(error);
      });
    }).finally(() => clearTimeout(timer));

    if (this._stopped || token !== this._attemptToken) {
      this._teardownTransports();
      return;
    }
    if (name === 'webrtc') {
      this._teardownMSE();
      // The tile's element may already hold the loser's MediaSource.
      this._resetVideo();
      const stream = this._probe?.srcObject ?? null;
      this._releaseProbe();
      this.video.srcObject = stream;
      await this._play();
      this.transport = Transport.WEBRTC;
      this._markFrame();
      this.onTransport?.(Transport.WEBRTC);
    } else {
      this._teardownWebRTC();
      this.transport = Transport.MSE;
      this._markFrame();
      this.onTransport?.(Transport.MSE);
    }
  }

  stop() {
    this._stopped = true;
    this._attemptToken += 1;
    this._teardownTransports();
    this.transport = null;
    this.onTransport?.(null);
  }

  /**
   * A transport that died *after* taking hold.
   *
   * The start() ladder only hears failures during setup; once a transport is
   * running, its errors have nowhere to reject to. This is that path: tear
   * everything down and report `(null, error)` — the same shape as the
   * ladder running dry — so the tile falls back to stills instead of
   * freezing silently. Guarded on `_stopped` because teardown closes the
   * socket, whose own onclose lands right back here.
   */
  _failLive(error) {
    if (this._stopped) return;
    this._stopped = true;
    this._attemptToken += 1;
    this._teardownTransports();
    this.transport = null;
    this.onTransport?.(null, error);
  }

  _teardownTransports() {
    this._teardownMSE();
    this._teardownWebRTC();
    this._resetVideo();
    this._clearImage();
  }

  _teardownMSE() {
    if (this._mediaSourceUrl) {
      // Backstop only: the 'sourceopen' handler revokes the moment the
      // element holds the MediaSource itself. This catches an attempt torn
      // down before the source ever opened.
      try {
        URL.revokeObjectURL(this._mediaSourceUrl);
      } catch {
        /* jsdom */
      }
      this._mediaSourceUrl = null;
    }
    if (this._socket) {
      // Silence it first: a closing socket's onclose must not fail whichever
      // transport has since taken hold (the race's winner).
      this._socket.onmessage = null;
      this._socket.onerror = null;
      this._socket.onclose = null;
      try {
        this._socket.close();
      } catch {
        /* already closed */
      }
      this._socket = null;
    }
  }

  _teardownWebRTC() {
    this._releaseProbe();
    if (this._peer) {
      // Explicitly stop receivers: closing the connection alone can leave the
      // decoder attached until GC, which on a Pi means the CPU never comes back.
      try {
        for (const receiver of this._peer.getReceivers?.() ?? []) receiver.track?.stop();
        this._peer.close();
      } catch {
        /* already closed */
      }
      this._peer = null;
    }
  }

  _releaseProbe() {
    if (!this._probe) return;
    try {
      this._probe.pause();
      this._probe.srcObject = null;
    } catch {
      /* jsdom / detached */
    }
    this._probe = null;
  }

  _resetVideo() {
    if (this.video) {
      try {
        this.video.pause();
        this.video.removeAttribute('src');
        this.video.srcObject = null;
        this.video.load();
      } catch {
        /* jsdom / detached */
      }
    }
  }

  _clearImage() {
    if (this.image && this._imageOwned) {
      // An <img> on an MJPEG URL keeps the connection open until src is
      // cleared — but only an MJPEG attempt ever wrote that src. WebRTC and
      // MSE paint into the <video>, and the <img> under them is the camera
      // tile's poster: clearing it on every stop is why each wake showed a
      // live tile as black, then a shimmer, then a still, then video. Keyed
      // on the attempt, not on `transport`, which is only set on success — a
      // rejected attempt leaves the <img> pulling the multipart stream and
      // must still be cut off.
      this.image.removeAttribute('src');
      this._imageOwned = false;
    }
  }

  // --- transports --------------------------------------------------------

  async _startWebRTC({ race = false } = {}) {
    if (typeof RTCPeerConnection === 'undefined') {
      throw new Error('WebRTC unavailable');
    }

    const peer = new RTCPeerConnection({ iceServers: [] });
    this._peer = peer;
    peer.addTransceiver('video', { direction: 'recvonly' });
    peer.addTransceiver('audio', { direction: 'recvonly' });

    // Raced: decode into a private muted element, so the tile's own <video>
    // stays free for MSE until this attempt has actually won.
    let target = this.video;
    if (race) {
      target = document.createElement('video');
      target.muted = true;
      target.playsInline = true;
      this._probe = target;
    }
    const streamReady = new Promise((resolve) => {
      peer.ontrack = (event) => {
        if (target && event.streams?.[0]) target.srcObject = event.streams[0];
        resolve();
      };
    });

    const offer = await peer.createOffer();
    await peer.setLocalDescription(offer);
    this._mark('offer');

    // The offer goes to go2rtc through our backend, which holds Frigate's
    // credentials. Media itself flows peer-to-peer on the LAN.
    const answer = await (this.api.negotiateWebRTC ?? negotiateWebRTC)(this.stream, {
      type: 'offer',
      sdp: peer.localDescription?.sdp ?? offer.sdp,
    });
    // Negotiation is a network round trip, and the tile may have scrolled
    // off-screen or the panel gone to sleep while it was in flight. Starting
    // the decoder now would be the exact waste NFR-3 exists to prevent.
    this._mark('answer');
    if (this._stopped) throw new Error('Stopped during negotiation');
    if (!answer?.sdp) throw new Error('go2rtc returned no answer');
    await peer.setRemoteDescription({ type: 'answer', sdp: answer.sdp });

    await withTimeout(streamReady, ATTEMPT_TIMEOUT_MS, 'WebRTC produced no track');
    this._mark('track');
    if (this._stopped) throw new Error('Stopped before playback');
    if (race) {
      await this._play(target);
      await withTimeout(
        new Promise((resolve) => whenFirstFrame(target, resolve)),
        ATTEMPT_TIMEOUT_MS,
        'WebRTC produced no frame',
      );
      return; // _race commits
    }
    await this._play();

    this.transport = Transport.WEBRTC;
    this._markFrame();
    this.onTransport?.(Transport.WEBRTC);
  }

  async _startMSE({ race = false } = {}) {
    if (typeof MediaSource === 'undefined' || !this.api.mseUrl) {
      throw new Error('MSE unavailable');
    }

    const socket = new WebSocket(this.api.mseUrl(this.stream));
    socket.binaryType = 'arraybuffer';
    this._socket = socket;

    const mediaSource = new MediaSource();
    this._mediaSourceUrl = URL.createObjectURL(mediaSource);
    this.video.src = this._mediaSourceUrl;

    await withTimeout(
      new Promise((resolve, reject) => {
        let sourceBuffer = null;
        const queue = [];
        // Whether resolve() has fired. After it has, the promise is settled
        // and reject() is silence — see fail().
        let live = false;

        /* Where every failure goes, before and after setup. Rejecting was
         * only ever heard during setup; once resolve() fired, an
         * appendBuffer error was swallowed into the settled promise while
         * socket.onmessage kept pushing every fragment into `queue` — an
         * unbounded array on a stream that runs for hours, over a frozen
         * picture. Post-setup the transport tears itself down instead, and
         * the tile's ladder falls back to stills and retries. */
        const fail = (error) => {
          if (!live) {
            reject(error);
            return;
          }
          this._failLive(error);
        };

        const drain = () => {
          if (!sourceBuffer || sourceBuffer.updating || !queue.length) return;
          try {
            sourceBuffer.appendBuffer(queue.shift());
          } catch (error) {
            fail(error);
          }
        };

        mediaSource.addEventListener('sourceopen', () => {
          // The element holds the MediaSource itself once attached; the
          // URL's only job was the handover, and unrevoked it pins the
          // MediaSource for the life of the document.
          if (this._mediaSourceUrl) {
            URL.revokeObjectURL(this._mediaSourceUrl);
            this._mediaSourceUrl = null;
          }
          socket.onmessage = (event) => {
            if (typeof event.data === 'string') {
              // go2rtc announces the codec first; the SourceBuffer cannot be
              // created before we know it.
              let message;
              try {
                message = JSON.parse(event.data);
              } catch {
                return;
              }
              if (message.type === 'mse' && message.value && !sourceBuffer) {
                try {
                  sourceBuffer = mediaSource.addSourceBuffer(`video/mp4; codecs="${message.value}"`);
                  sourceBuffer.mode = 'segments';
                  sourceBuffer.addEventListener('updateend', drain);
                  live = true;
                  resolve();
                } catch (error) {
                  reject(error);
                }
              }
              return;
            }
            queue.push(event.data);
            drain();
          };
        });

        socket.onerror = () => fail(new Error('MSE socket error'));
        socket.onclose = () => fail(new Error('MSE socket closed'));
      }),
      ATTEMPT_TIMEOUT_MS,
      'MSE did not initialize',
    );

    await this._play();
    if (race) {
      await withTimeout(
        new Promise((resolve) => whenFirstFrame(this.video, resolve)),
        ATTEMPT_TIMEOUT_MS,
        'MSE produced no frame',
      );
      return; // _race commits
    }
    this.transport = Transport.MSE;
    this._markFrame();
    this.onTransport?.(Transport.MSE);
  }

  async _startMJPEG() {
    if (!this.image || !this.api.mjpegUrl) throw new Error('MJPEG unavailable');
    // Last resort: CPU-decoded, one core per stream on a Pi.
    await withTimeout(
      new Promise((resolve, reject) => {
        this.image.onload = () => resolve();
        this.image.onerror = () => reject(new Error('MJPEG failed to load'));
        this._imageOwned = true;
        this.image.src = this.api.mjpegUrl(this.camera);
      }),
      ATTEMPT_TIMEOUT_MS,
      'MJPEG did not load',
    );
    this.transport = Transport.MJPEG;
    this._mark('transport', 'mjpeg');
    this.onTransport?.(Transport.MJPEG);
  }

  async _play(video = this.video) {
    try {
      await video.play();
    } catch (error) {
      // Autoplay policies reject un-muted playback. The element is muted at
      // construction, so this is usually a detached/jsdom case rather than a
      // real failure — do not fail the transport over it.
      if (error?.name !== 'NotAllowedError' && error?.name !== 'NotSupportedError') {
        throw error;
      }
    }
  }
}

function withTimeout(promise, ms, message) {
  return Promise.race([
    promise,
    new Promise((_resolve, reject) => setTimeout(() => reject(new Error(message)), ms)),
  ]);
}
