/**
 * A phone's side of an intercom call, in its browser (the tablet app does a
 * tablet's natively): the microphone at 16 kHz mono PCM16 up the call's
 * socket, the other end's frames played as they come. Only where the browser
 * gives a microphone at all — a secure page; elsewhere the phone listens.
 *
 * And the walkie-talkie message: recorded the same way, sent as a WAV.
 */

import { wsUrl } from '../core/base.js';
import { t } from '../core/i18n.js';

export const RATE = 16_000;

/** Float samples (-1..1) to little-endian PCM16. Pure. */
export function toPcm16(floats) {
  const out = new Int16Array(floats.length);
  for (let i = 0; i < floats.length; i += 1) {
    const v = Math.max(-1, Math.min(1, floats[i]));
    out[i] = v < 0 ? v * 0x8000 : v * 0x7fff;
  }
  return out;
}

/** PCM16 bytes to float samples. Pure. */
export function fromPcm16(buffer) {
  const ints = new Int16Array(buffer);
  const out = new Float32Array(ints.length);
  for (let i = 0; i < ints.length; i += 1) out[i] = ints[i] / 0x8000;
  return out;
}

/** A mono PCM16 WAV of `chunks` (Int16Arrays), as bytes. Pure. */
export function wavBytes(chunks, rate = RATE) {
  const samples = chunks.reduce((n, c) => n + c.length, 0);
  const view = new DataView(new ArrayBuffer(44 + samples * 2));
  const text = (at, s) => [...s].forEach((ch, i) => view.setUint8(at + i, ch.charCodeAt(0)));
  text(0, 'RIFF'); view.setUint32(4, 36 + samples * 2, true); text(8, 'WAVE');
  text(12, 'fmt '); view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, 1, true);
  view.setUint32(24, rate, true); view.setUint32(28, rate * 2, true); view.setUint16(32, 2, true);
  view.setUint16(34, 16, true); text(36, 'data'); view.setUint32(40, samples * 2, true);
  let at = 44;
  for (const chunk of chunks) for (const s of chunk) { view.setInt16(at, s, true); at += 2; }
  return view.buffer;
}

/** The same, as the Blob an upload sends. */
export function wavOf(chunks, rate = RATE) {
  return new Blob([wavBytes(chunks, rate)], { type: 'audio/wav' });
}

export function canUseMic(win = window) {
  return Boolean(win.isSecureContext && win.navigator?.mediaDevices?.getUserMedia);
}

/** The microphone at 16 kHz mono, as PCM16 chunks of 64 ms; also realtime
 * voice's (realtime-voice.js). Echo cancellation on: what this page plays is
 * taken out of what it hears, so a reply can be talked over. */
export async function openMic(win, onChunk) {
  const stream = await win.navigator.mediaDevices.getUserMedia({
    audio: { echoCancellation: true, noiseSuppression: true, channelCount: 1 },
  });
  const AudioCtx = win.AudioContext ?? win.webkitAudioContext;
  const audio = new AudioCtx({ sampleRate: RATE });
  const source = audio.createMediaStreamSource(stream);
  // 1024 frames at 16 kHz: 64 ms a chunk, small enough to feel live.
  const tap = audio.createScriptProcessor(1024, 1, 1);
  tap.onaudioprocess = (event) => onChunk(toPcm16(event.inputBuffer.getChannelData(0)));
  source.connect(tap);
  tap.connect(audio.destination);
  return {
    audio,
    close() {
      tap.disconnect();
      source.disconnect();
      stream.getTracks().forEach((t) => t.stop());
      audio.close?.();
    },
  };
}

/** The live call's audio, both ways. Returns { mute(on), close() }. */
export async function startCallAudio(callId, { win = window, onError = () => {} } = {}) {
  const socket = new win.WebSocket(wsUrl(`/api/intercom/ws?call=${encodeURIComponent(callId)}`, win));
  socket.binaryType = 'arraybuffer';
  let muted = false;
  let mic = null;
  const AudioCtx = win.AudioContext ?? win.webkitAudioContext;
  const speaker = new AudioCtx({ sampleRate: RATE });
  let playAt = 0;
  socket.onmessage = (event) => {
    if (!(event.data instanceof ArrayBuffer)) return;
    const floats = fromPcm16(event.data);
    const buffer = speaker.createBuffer(1, floats.length, RATE);
    buffer.copyToChannel(floats, 0);
    const node = speaker.createBufferSource();
    node.buffer = buffer;
    node.connect(speaker.destination);
    // A small cushion against Wi-Fi jitter, and no drift past it.
    const now = speaker.currentTime;
    if (playAt < now || playAt > now + 0.4) playAt = now + 0.08;
    node.start(playAt);
    playAt += buffer.duration;
  };
  socket.onerror = () => onError(new Error(t('intercom.error.connection')));
  if (canUseMic(win)) {
    try {
      mic = await openMic(win, (chunk) => {
        if (!muted && socket.readyState === 1) socket.send(chunk.buffer);
      });
    } catch (error) {
      onError(error);
    }
  }
  return {
    listenOnly: mic === null,
    mute(on) { muted = Boolean(on); },
    close() {
      mic?.close();
      try { socket.close(); } catch { /* already closed */ }
      speaker.close?.();
    },
  };
}

/** A walkie-talkie message: record until `stop()`, which resolves the WAV. */
export async function recordMessage({ win = window, maxSeconds = 20 } = {}) {
  const chunks = [];
  let total = 0;
  const mic = await openMic(win, (chunk) => {
    if (total < maxSeconds * RATE) { chunks.push(chunk); total += chunk.length; }
  });
  return {
    stop() {
      mic.close();
      return wavOf(chunks);
    },
    cancel() { mic.close(); },
  };
}
