// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { TALK_EVENT, addTalk, audioAccepted, canTalkThrough, forgetTalk, mountTalk, startTalk } from './camera-talk.js';

const sdp = (direction, port = 9) => `v=0\r\nm=audio ${port} UDP/TLS/RTP/SAVPF 111\r\na=${direction}\r\n`;

describe('whether go2rtc took our sound', () => {
  it('reads the answer: it listens (recvonly, sendrecv) or it does not', () => {
    expect(audioAccepted(sdp('recvonly'))).toBe(true);
    expect(audioAccepted(sdp('sendrecv'))).toBe(true);
    expect(audioAccepted(sdp('sendonly'))).toBe(false);
    expect(audioAccepted(sdp('inactive'))).toBe(false);
    expect(audioAccepted(sdp('recvonly', 0))).toBe(false);
    expect(audioAccepted('v=0\r\nm=video 9 X\r\na=sendonly\r\n')).toBe(false);
    expect(audioAccepted('')).toBe(false);
    // The video's direction is not the audio's.
    expect(audioAccepted(`m=video 9 X\r\na=sendonly\r\n${sdp('recvonly')}`)).toBe(true);
  });
});

/** A peer that records what it was told, and a mic that records its stopping. */
function fakes(answerDirection = 'recvonly') {
  const peers = [];
  class Peer {
    constructor() {
      this.closed = false;
      this.localDescription = { sdp: 'offer-sdp' };
      peers.push(this);
    }
    addTransceiver() {
      return { sender: { replaceTrack: vi.fn(async () => {}) } };
    }
    async createOffer() { return { type: 'offer', sdp: 'offer-sdp' }; }
    async setLocalDescription() {}
    async setRemoteDescription(description) { this.remote = description; }
    close() { this.closed = true; }
  }
  const api = { negotiateWebRTC: vi.fn(async () => ({ type: 'answer', sdp: sdp(answerDirection) })) };
  const track = { stop: vi.fn() };
  const win = {
    document,
    navigator: { mediaDevices: { getUserMedia: vi.fn(async () => ({ getAudioTracks: () => [track], getTracks: () => [track] })) } },
  };
  return { Peer, peers, api, track, win };
}

describe('asking a camera whether it takes sound', () => {
  beforeEach(() => forgetTalk());

  it('says yes without opening the microphone, and asks once per stream', async () => {
    const { Peer, peers, api, win } = fakes('recvonly');
    expect(await canTalkThrough(api, 'door_sub', { Peer })).toBe(true);
    expect(await canTalkThrough(api, 'door_sub', { Peer })).toBe(true);
    expect(api.negotiateWebRTC).toHaveBeenCalledTimes(1);
    expect(win.navigator.mediaDevices.getUserMedia).not.toHaveBeenCalled();
    expect(peers[0].closed).toBe(true);
  });

  it('says no for a camera that only sends sound', async () => {
    const { Peer, api } = fakes('sendonly');
    expect(await canTalkThrough(api, 'door_sub', { Peer })).toBe(false);
  });

  it('a refusal from the intercom\'s rules is an answer; a failure to ask is asked again', async () => {
    const { Peer, api } = fakes();
    api.negotiateWebRTC.mockRejectedValueOnce(Object.assign(new Error('forbidden'), { status: 403 }));
    expect(await canTalkThrough(api, 'a', { Peer })).toBe(false);
    expect(await canTalkThrough(api, 'a', { Peer })).toBe(false);
    expect(api.negotiateWebRTC).toHaveBeenCalledTimes(1);

    api.negotiateWebRTC.mockRejectedValueOnce(new Error('503'));
    expect(await canTalkThrough(api, 'b', { Peer })).toBe(false);
    expect(await canTalkThrough(api, 'b', { Peer })).toBe(true);
    expect(api.negotiateWebRTC).toHaveBeenCalledTimes(3);
  });
});

describe('talking', () => {
  it('opens the microphone, calls the stream, and lets everything go on stop', async () => {
    const { Peer, peers, api, track, win } = fakes();
    const talk = await startTalk(api, 'door_sub', { win, options: { Peer } });
    expect(api.negotiateWebRTC).toHaveBeenCalledWith('door_sub', { type: 'offer', sdp: 'offer-sdp' });
    expect(peers[0].closed).toBe(false);
    talk.stop();
    expect(peers[0].closed).toBe(true);
    expect(track.stop).toHaveBeenCalled();
  });

  it('a camera that does not take sound ends the call and frees the microphone', async () => {
    const { Peer, peers, api, track, win } = fakes('sendonly');
    await expect(startTalk(api, 'door_sub', { win, options: { Peer } })).rejects.toMatchObject({ code: 'unsupported' });
    expect(peers[0].closed).toBe(true);
    expect(track.stop).toHaveBeenCalled();
  });
});

describe('the Talk row', () => {
  const secure = () => ({ isSecureContext: true, document, navigator: { mediaDevices: { getUserMedia: vi.fn() } } });
  const api = { getCamera: vi.fn(async () => ({ substream: 'door_sub', default_stream: 'door' })) };

  it('appears only when the camera takes sound, and stays hidden without a microphone', async () => {
    const row = document.createElement('div');
    const talk = mountTalk({ row, api, win: secure(), probe: vi.fn(async () => true) });
    await talk.show('door');
    expect(row.hidden).toBe(false);

    const quiet = document.createElement('div');
    await mountTalk({ row: quiet, api, win: secure(), probe: vi.fn(async () => false) }).show('door');
    expect(quiet.hidden).toBe(true);

    const mute = document.createElement('div');
    const probe = vi.fn(async () => true);
    await mountTalk({ row: mute, api, win: { document, navigator: {} }, probe }).show('door');
    expect(mute.hidden).toBe(true);
    expect(probe).not.toHaveBeenCalled();
  });

  it('toggles: the button talks, then stops', async () => {
    const row = document.createElement('div');
    const stop = vi.fn();
    const start = vi.fn(async () => ({ stop }));
    const talk = mountTalk({ row, api, win: secure(), probe: async () => true, start });
    await talk.show('door');
    const button = row.querySelector('button');
    button.click();
    await vi.waitFor(() => expect(button.getAttribute('aria-pressed')).toBe('true'));
    expect(start).toHaveBeenCalledWith(api, 'door_sub', expect.anything());
    button.click();
    expect(stop).toHaveBeenCalled();
    expect(button.getAttribute('aria-pressed')).toBe('false');
  });

  it('says on the window when talking starts and stops, once each, so a video here can wait', async () => {
    const heard = [];
    const listen = (event) => heard.push(event.detail.talking);
    window.addEventListener(TALK_EVENT, listen);
    try {
      const row = document.createElement('div');
      const talk = mountTalk({ row, api, win: secure(), probe: async () => true, start: async () => ({ stop: vi.fn() }) });
      await talk.show('door');
      expect(heard).toEqual([]);
      const button = row.querySelector('button');
      button.click();
      await vi.waitFor(() => expect(heard).toEqual([true]));
      // The sheet closing hangs up, and says so.
      talk.destroy();
      talk.destroy();
      expect(heard).toEqual([true, false]);
    } finally {
      window.removeEventListener(TALK_EVENT, listen);
    }
  });

  it('says so, in words, when the microphone is refused', async () => {
    const row = document.createElement('div');
    const start = vi.fn(async () => { throw Object.assign(new Error('no'), { name: 'NotAllowedError' }); });
    const talk = mountTalk({ row, api, win: secure(), probe: async () => true, start });
    await talk.show('door');
    row.querySelector('button').click();
    await vi.waitFor(() => expect(row.querySelector('[role="status"]').textContent).toContain('microphone'));
  });
});

describe('the Talk row under a picture', () => {
  it('is added after the picture, hidden, and goes with the sheet', () => {
    const holder = document.createElement('div');
    document.body.append(holder);
    const talk = addTalk(holder, { frigate: {} });
    const row = holder.nextElementSibling;
    expect(row.className).toBe('hd-win__camera-talk');
    expect(row.hidden).toBe(true);
    talk.destroy();
    expect(holder.nextElementSibling).toBeNull();
    holder.remove();
  });
});
