/**
 * Send a photo from the phone to the screens (roadmap section 3): from the
 * house menu on a phone, pick a picture from the camera roll (or take one),
 * choose where — everywhere, a room's screens, or one screen — add a caption
 * if you like, and send. The phone shows how much has gone up and then where
 * it went ("On 4 screens").
 *
 * The server does the rest (backend api/photos.py, pictures/send.py): the
 * picture library, the walls' attention card, the TVs' announcement, and the
 * night rule (a screen in its night stays dark unless you picked that screen).
 */

import { el, NAME, setText } from '../core/dom.js';
import { isolate } from '../core/format.js';
import { chip, chips, label, row, rowName, switchButton } from './window-parts.js';

/** "On 4 screens", "On 1 screen", or that none could show it. */
export function resultLine(result) {
  const shown = Number(result?.shown) || 0;
  const head = shown > 0 ? `On ${shown} ${shown === 1 ? 'screen' : 'screens'}` : 'No screen could show it right now';
  // Each screen's name isolated from the words around it.
  const held = (result?.held ?? []).filter(Boolean).map(isolate);
  if (!held.length) return head;
  const names = held.length > 2 ? `${held.slice(0, 2).join(', ')} and ${held.length - 2} more` : held.join(' and ');
  return `${head}. Not on ${names}: it is night there`;
}

/** The choices, in the order the sheet lists them: everywhere, the rooms, each screen. */
export function targetChoices(targets) {
  const rooms = (targets?.rooms ?? []).map((r) => ({
    value: `room:${r.id}`, label: r.name, group: 'room', night: Boolean(r.night),
  }));
  const screens = (targets?.screens ?? []).map((s) => ({
    value: `screen:${s.id}`, label: s.name, group: 'screen', night: Boolean(s.night),
  }));
  return [{ value: 'everywhere', label: 'Everywhere', group: 'all', night: rooms.some((r) => r.night) }, ...rooms, ...screens];
}

/** What the night rule will do to this choice, said before sending; '' when nothing. */
export function nightHint(choice) {
  if (!choice?.night) return '';
  if (choice.group === 'screen') return 'It is night there; it will light up because you picked it.';
  return 'Screens in their night stay dark. Pick one on its own to show it there anyway.';
}

const MB = 1024 * 1024;

/**
 * The sheet: `api` is the runtime's (photoTargets, sendPhoto). Built like the
 * window's other sheets (`openBuilt`): title, icon, sections, paint.
 */
export function photoSheet(api) {
  let targets = null;
  let file = null;
  let preview = null;
  let chosen = 'everywhere';
  let keep = false;
  let sending = false;

  const input = el('input', {
    class: 'hd-win__photo-input',
    // Any picture; on a phone the picker offers the camera as well as the roll.
    attrs: { type: 'file', accept: 'image/*', 'aria-label': 'Choose a photo', hidden: '' },
    on: { change: () => pick(input.files?.[0] ?? null) },
  });
  const image = el('img', { class: 'hd-win__photo-preview', attrs: { alt: '', hidden: '' } });
  const pickButton = chip('Choose a photo', () => input.click(), { iconName: 'camera' });
  const picker = el('div', { class: 'hd-win__photo-pick', children: [image, chips([pickButton]), input] });

  const whereNote = el('p', { class: 'hd-win__photo-note', attrs: { role: 'status' }, text: 'Finding the screens…' });
  const where = el('div', { class: 'hd-win__photo-where' });
  const hint = el('p', { class: 'hd-win__photo-note' });

  const caption = el('input', {
    class: ['hd-input', 'hd-win__photo-caption'],
    attrs: { type: 'text', placeholder: 'Add a caption (optional)', 'aria-label': 'Caption', maxlength: '140', autocomplete: 'off', ...NAME },
  });
  const keepSwitch = switchButton('Also keep in the family album', () => {
    keep = !keep;
    keepSwitch.classList.toggle('is-on', keep);
    keepSwitch.setAttribute('aria-pressed', String(keep));
  });
  keepSwitch.setAttribute('aria-pressed', 'false');
  const keepName = rowName('Also keep in the family album');
  const keepRow = row([keepName, keepSwitch], ['hd-win__row--solo']);

  const bar = el('i');
  const progress = el('div', { class: 'hd-win__photo-progress', attrs: { hidden: '' }, children: [bar] });
  const status = el('p', { class: 'hd-win__photo-status', attrs: { role: 'status', 'aria-live': 'polite' } });
  const sendButton = chip('Send', () => send(), { solid: true });
  sendButton.disabled = true;

  function choices() {
    return targetChoices(targets);
  }

  function paintWhere() {
    const all = choices();
    const button = (c) => {
      const node = chip(c.label, () => {
        chosen = c.value;
        paintWhere();
      });
      node.dataset.target = c.value;
      node.classList.toggle('is-solid', c.value === chosen);
      node.setAttribute('aria-pressed', String(c.value === chosen));
      return node;
    };
    const rooms = all.filter((c) => c.group === 'room');
    const screens = all.filter((c) => c.group === 'screen');
    where.replaceChildren(
      chips([button(all[0]), ...rooms.map(button)]),
      ...(screens.length ? [label('One screen'), chips(screens.map(button))] : []),
    );
    setText(hint, nightHint(all.find((c) => c.value === chosen)));
  }

  function pick(next) {
    status.classList.remove('is-error');
    setText(status, '');
    if (!next) return;
    if (next.type && !next.type.startsWith('image/')) {
      setStatus('That is not a photo', true);
      return;
    }
    const limit = targets?.max_bytes ?? 25 * MB;
    if (next.size > limit) {
      setStatus(`That photo is larger than ${Math.round(limit / MB)} MB`, true);
      return;
    }
    file = next;
    if (preview) URL.revokeObjectURL?.(preview);
    preview = URL.createObjectURL?.(next) ?? null;
    if (preview) {
      image.src = preview;
      image.hidden = false;
    }
    setText(pickButton.querySelector('span'), 'Choose another');
    paintSend();
  }

  function paintSend() {
    sendButton.disabled = sending || !file || !targets;
  }

  function setStatus(text, error = false) {
    status.classList.toggle('is-error', error);
    setText(status, text);
  }

  function setProgress(fraction) {
    bar.style.transform = `scaleX(${Math.max(0, Math.min(1, fraction))})`;
  }

  async function send() {
    if (!file || sending) return;
    sending = true;
    paintSend();
    progress.hidden = false;
    setProgress(0);
    setStatus('Sending…');
    try {
      const result = await api.sendPhoto(file, {
        target: chosen,
        caption: caption.value.trim(),
        keep: keep ? 'true' : 'false',
      }, (fraction) => {
        setProgress(fraction);
        setStatus(fraction < 1 ? `Sending… ${Math.round(fraction * 100)}%` : 'Putting it on the screens…');
      });
      setProgress(1);
      setStatus(resultLine(result) + (result?.kept ? '. Kept in the family album' : ''));
      // Sent: ready for the next one, the choices kept.
      file = null;
      caption.value = '';
      setText(pickButton.querySelector('span'), 'Send another');
    } catch (error) {
      progress.hidden = true;
      setStatus(error?.status === 429 ? 'That is a lot of photos at once; wait a few minutes'
        : error?.message || 'That did not go through', true);
    } finally {
      sending = false;
      paintSend();
    }
  }

  async function load() {
    try {
      targets = await api.photoTargets();
      const family = targets?.family_album;
      if (family) setText(keepName, `Also keep in ${isolate(family)}`);
      if (!(targets?.screens ?? []).length) {
        setText(whereNote, 'There are no screens to send to yet');
        targets = null;
        return;
      }
      whereNote.remove();
      paintWhere();
    } catch {
      setText(whereNote, 'Could not reach the house');
    } finally {
      paintSend();
    }
  }

  return {
    title: 'Send a photo',
    icon: 'camera',
    wide: false,
    sections: [
      picker,
      label('Send to'),
      whereNote,
      where,
      hint,
      keepRow,
      // The caption and its Send in one row: whatever brings the field above
      // a phone's keyboard brings Send with it. Send sat two rows under the
      // caption, below the keyboard on every iPhone (WebKit phone check WK-3,
      // 2026-12-01), as Recipes' and Find music's search rows never were.
      el('div', { class: 'hd-win__photo-send', children: [caption, sendButton] }),
      progress,
      status,
    ],
    start: () => { load(); },
    paint: () => {},
    destroy: () => {
      if (preview) URL.revokeObjectURL?.(preview);
    },
  };
}

/** The send-a-photo part of a window face: `w` is the face's shared state (pages/window.js). */
export function installPhoto(w) {
  /** Only for a person signed in on their phone: a wall does not send photos. */
  const canSendPhoto = () => !w.live.panelId && typeof w.live.api?.sendPhoto === 'function';
  const openSendPhoto = (back = null) => w.openBuilt(photoSheet(w.live.api), { back });
  Object.assign(w, { canSendPhoto, openSendPhoto });
}
