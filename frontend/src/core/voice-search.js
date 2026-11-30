/**
 * Voice search: the mic button in a search field (music's Find music and music
 * mode's Search). docs/UI-STANDARDS.md VOX-1..9, docs/USE-CASES.md UC-31.
 *
 * Who listens:
 *  - A screen (a wall panel, a tablet): the voice satellite in its room, through
 *    the server (backend api/voice.py): it chimes, listens, and the words come
 *    back. A screen with no satellite in its room shows no button (ERR-3).
 *  - A person's phone or browser: the browser's own speech recognition when it
 *    has one (the person is holding the microphone; nothing in the house
 *    listens). Without it, a room's satellite, the room chosen once from the
 *    rooms that have one and remembered on this device.
 *
 * Nothing listens until the button is pressed (VOX-1). The press shows
 * "listening" at once (VOX-2: the chime follows from the speaker); pressing
 * again, Escape, or leaving the search stops it (VOX-6); the words go into the
 * field, editable, and the search runs (VOX-4); nothing heard is said, and
 * what was typed stays (VOX-8).
 */

import { NAME, el, icon as iconEl } from './dom.js';
import { isolate } from './format.js';
import { ICONS } from './icons.js';

const ROOM_KEY = 'hf.voice.room';
const BROWSER_SECONDS = 8;
const ERROR_MS = 4000;
const STATUS_MS = 60_000;

let statusCache = null;

/** The server's word on this screen (cached a minute: every search mounts one). */
function voiceStatus(api, now = Date.now()) {
  if (!api?.voiceStatus) return Promise.resolve(null);
  if (statusCache && now - statusCache.at < STATUS_MS) return statusCache.promise;
  const promise = Promise.resolve(api.voiceStatus()).catch(() => null);
  statusCache = { at: now, promise };
  return promise;
}

/** Tests: forget the cached status. */
export function _resetVoiceStatus() {
  statusCache = null;
}

function browserRecognition() {
  const Ctor = globalThis.SpeechRecognition ?? globalThis.webkitSpeechRecognition;
  return typeof Ctor === 'function' ? Ctor : null;
}

function rememberedRoom() {
  try {
    return globalThis.localStorage?.getItem(ROOM_KEY) || '';
  } catch {
    return '';
  }
}

function rememberRoom(room) {
  try {
    globalThis.localStorage?.setItem(ROOM_KEY, room);
  } catch {
    // Private window: asked again next time.
  }
}

/** What the browser said went wrong, for a person. */
function browserError(code) {
  if (code === 'no-speech' || code === 'aborted') return "Didn't catch that";
  if (code === 'not-allowed' || code === 'service-not-allowed') return 'The microphone is off for this page';
  if (code === 'audio-capture') return 'No microphone found';
  return "Voice search isn't working here";
}

/**
 * @param {object} options
 * @param {object} options.api   the runtime api (voiceStatus, voiceListen, voiceCancel)
 * @param {HTMLInputElement} options.field  the search field the words go into
 * @param {HTMLElement} [options.note]  the search's status line
 * @param {(text: string) => void} options.onText  run the search
 * @returns {{button: HTMLButtonElement, rooms: HTMLElement, ready: Promise<void>, destroy: Function}}
 */
export function createVoiceSearch({ api, field, note = null, onText }) {
  const button = el('button', {
    class: 'hd-search__mic',
    attrs: { type: 'button', 'aria-label': 'Search by voice', 'aria-pressed': 'false', 'data-state': 'idle' },
    children: [iconEl(ICONS.mic, { size: 22 })],
  });
  button.hidden = true;
  // A person's choice of room, when the satellite is theirs to pick.
  const rooms = el('div', { class: 'hd-voice__rooms', attrs: { role: 'group', 'aria-label': 'Listen in which room' } });
  rooms.hidden = true;

  let mode = '';           // 'browser' | 'satellite' | 'pick'
  let status = null;
  let room = '';
  let listening = null;    // { stop(): void } while listening
  let errorTimer = 0;
  let gone = false;

  const say = (text, tone = '') => {
    if (!note) return;
    note.textContent = text;
    if (tone) note.dataset.tone = tone;
    else delete note.dataset.tone;
  };

  const placeholder = field.getAttribute('placeholder') ?? '';
  const show = (state) => {
    button.dataset.state = state;
    const on = state === 'listening';
    button.setAttribute('aria-pressed', String(on));
    button.setAttribute('aria-label', on ? 'Stop listening' : 'Search by voice');
    // In the field too: the status line may be elsewhere on the screen.
    field.setAttribute('placeholder', on ? 'Listening…' : placeholder);
  };

  const fail = (message) => {
    show('error');
    say(message, 'error');
    clearTimeout(errorTimer);
    errorTimer = setTimeout(() => { if (!listening) show('idle'); }, ERROR_MS);
  };

  const heard = (text) => {
    show('idle');
    say('');
    field.value = text;
    field.dispatchEvent(new Event('input', { bubbles: true }));
    onText?.(text);
  };

  const onKey = (event) => {
    if (event.key !== 'Escape' || !listening) return;
    event.preventDefault();
    event.stopPropagation();
    stop();
  };

  const finished = () => {
    listening = null;
    document.removeEventListener('keydown', onKey, true);
  };

  function stop({ quiet = false } = {}) {
    const running = listening;
    if (!running) return;
    finished();
    running.stop();
    show('idle');
    if (!quiet) say('Stopped listening');
  }

  function listenBrowser() {
    const Recognition = browserRecognition();
    const recognition = new Recognition();
    recognition.lang = globalThis.navigator?.language || 'en-US';
    recognition.interimResults = false;
    recognition.maxAlternatives = 1;
    let done = false;
    const timer = setTimeout(() => recognition.stop(), BROWSER_SECONDS * 1000);
    const end = () => { done = true; clearTimeout(timer); };
    recognition.onresult = (event) => {
      if (done) return;
      end();
      const text = String(event.results?.[0]?.[0]?.transcript ?? '').trim();
      finished();
      if (text) heard(text);
      else fail("Didn't catch that");
    };
    recognition.onerror = (event) => {
      if (done) return;
      end();
      finished();
      if (event.error === 'aborted') return;
      fail(browserError(event.error));
    };
    recognition.onend = () => {
      if (done) return;
      end();
      finished();
      fail("Didn't catch that");
    };
    listening = { stop: () => { end(); recognition.abort(); } };
    recognition.start();
  }

  function listenSatellite() {
    const controller = new AbortController();
    const where = room;
    let dropped = false;
    listening = {
      stop: () => {
        dropped = true;
        controller.abort();
        Promise.resolve(api.voiceCancel?.(where)).catch(() => {});
      },
    };
    api.voiceListen({ room: status?.who === 'person' ? where : undefined, surface: status?.who === 'person' ? 'phone' : 'screen', signal: controller.signal })
      .then((body) => {
        if (dropped || gone) return;
        finished();
        const text = String(body?.text ?? '').trim();
        if (text) heard(text);
        else fail("Didn't catch that");
      })
      .catch((error) => {
        if (dropped || gone) return;
        finished();
        fail(error?.code === 'cancelled' ? 'Stopped listening' : error?.message || "Voice search isn't working");
      });
  }

  function pickRoom() {
    const list = status?.rooms ?? [];
    rooms.replaceChildren(
      ...list.map((r) => el('button', {
        class: 'hd-voice__room',
        attrs: { type: 'button', ...NAME },
        text: r.name,
        on: {
          click: () => {
            room = r.id;
            rememberRoom(r.id);
            rooms.hidden = true;
            mode = 'satellite';
            start();
          },
        },
      })),
    );
    rooms.hidden = false;
    say('Which room’s speaker should listen?');
  }

  function start() {
    if (listening) {
      stop();
      return;
    }
    clearTimeout(errorTimer);
    if (mode === 'pick') {
      if (!rooms.hidden) { rooms.hidden = true; say(''); return; }
      pickRoom();
      return;
    }
    // Listening is on screen before anything is asked of the speaker (VOX-2).
    show('listening');
    document.addEventListener('keydown', onKey, true);
    const where = mode === 'satellite' && room && status?.who === 'person' ? ` (${isolate((status.rooms ?? []).find((r) => r.id === room)?.name ?? room)})` : '';
    say(`Listening${where}… say a song, artist or album`);
    try {
      if (mode === 'browser') listenBrowser();
      else listenSatellite();
    } catch {
      finished();
      fail("Voice search isn't working here");
    }
  }

  button.addEventListener('click', (event) => {
    event.preventDefault();
    start();
  });

  const ready = voiceStatus(api).then((found) => {
    if (gone) return;
    status = found;
    const person = found?.who === 'person';
    if (person && browserRecognition()) {
      mode = 'browser';
    } else if (person && (found.rooms ?? []).length) {
      const kept = rememberedRoom();
      if (kept && found.rooms.some((r) => r.id === kept)) {
        room = kept;
        mode = 'satellite';
      } else {
        mode = 'pick';
      }
    } else if (found?.available) {
      mode = 'satellite';
    } else {
      mode = '';
    }
    button.hidden = !mode;
  });

  return {
    button,
    rooms,
    ready,
    destroy() {
      gone = true;
      clearTimeout(errorTimer);
      stop({ quiet: true });
    },
  };
}
