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

export const Transport = {
  WEBRTC: 'webrtc',
  MSE: 'mse',
  MJPEG: 'mjpeg',
};

/** How long each transport gets to produce a frame before we move on. */
const ATTEMPT_TIMEOUT_MS = 6000;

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
  constructor({ video, image, stream, camera, api, onTransport = null, transports = null }) {
    this.video = video;
    this.image = image;
    this.stream = stream;
    this.camera = camera ?? stream;
    this.api = api;
    this.onTransport = onTransport;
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
  }

  /** Whether the <img> is the stream's: from the moment an MJPEG attempt writes
   *  its src, not only once the first frame has arrived. */
  get ownsImage() {
    return this._imageOwned;
  }

  async start() {
    this._stopped = false;
    const token = ++this._attemptToken;

    const ladder = [
      ['webrtc', () => this._startWebRTC()],
      ['mse', () => this._startMSE()],
      ['mjpeg', () => this._startMJPEG()],
    ];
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
    if (this._socket) {
      try {
        this._socket.close();
      } catch {
        /* already closed */
      }
      this._socket = null;
    }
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

  async _startWebRTC() {
    if (typeof RTCPeerConnection === 'undefined') {
      throw new Error('WebRTC unavailable');
    }

    const peer = new RTCPeerConnection({ iceServers: [] });
    this._peer = peer;
    peer.addTransceiver('video', { direction: 'recvonly' });
    peer.addTransceiver('audio', { direction: 'recvonly' });

    const streamReady = new Promise((resolve) => {
      peer.ontrack = (event) => {
        if (this.video && event.streams?.[0]) this.video.srcObject = event.streams[0];
        resolve();
      };
    });

    const offer = await peer.createOffer();
    await peer.setLocalDescription(offer);

    // The offer goes to go2rtc through our backend, which holds Frigate's
    // credentials. Media itself flows peer-to-peer on the LAN.
    const answer = await this.api.negotiateWebRTC(this.stream, {
      type: 'offer',
      sdp: peer.localDescription?.sdp ?? offer.sdp,
    });
    // Negotiation is a network round trip, and the tile may have scrolled
    // off-screen or the panel gone to sleep while it was in flight. Starting
    // the decoder now would be the exact waste NFR-3 exists to prevent.
    if (this._stopped) throw new Error('Stopped during negotiation');
    if (!answer?.sdp) throw new Error('go2rtc returned no answer');
    await peer.setRemoteDescription({ type: 'answer', sdp: answer.sdp });

    await withTimeout(streamReady, ATTEMPT_TIMEOUT_MS, 'WebRTC produced no track');
    if (this._stopped) throw new Error('Stopped before playback');
    await this._play();

    this.transport = Transport.WEBRTC;
    this.onTransport?.(Transport.WEBRTC);
  }

  async _startMSE() {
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
    this.transport = Transport.MSE;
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
    this.onTransport?.(Transport.MJPEG);
  }

  async _play() {
    try {
      await this.video.play();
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
