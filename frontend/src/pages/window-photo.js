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
 *
 * "From the library" (#122) shows a photo the house already has instead: the
 * albums in the picture library (Immich's among them), newest first. Nothing
 * goes up and nothing is copied; the same card shows it on the same screens.
 */

import { el, NAME, setText } from '../core/dom.js';
import { isolate } from '../core/format.js';
import { t } from '../core/i18n.js';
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

/** Why a photo did not go: the server's own words, or that it was one too many. */
function failureText(error) {
  return error?.status === 429 ? t('photo.failed.tooMany') : error?.message || t('photo.failed.other');
}

/**
 * The sheet: `api` is the runtime's (photoTargets, sendPhoto). Built like the
 * window's other sheets (`openBuilt`): title, icon, sections, paint.
 */
export function photoSheet(api) {
  let targets = null;
  let file = null;
  // A photo picked from the library instead of the phone: { ref, album, url }.
  let picked = null;
  let library = null;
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
  // Only where the server offers it: a phone on an older server has no library to pick from.
  const canPick = typeof api?.photoPickAlbums === 'function' && typeof api?.showPhoto === 'function';
  const libraryButton = chip(t('photo.library.open'), () => openLibrary());
  const albumRow = el('div', { class: 'hd-win__photo-albums' });
  const grid = el('div', { class: 'hd-win__photo-grid', attrs: { role: 'group', 'aria-label': t('photo.library.photos') } });
  const libraryNote = el('p', { class: 'hd-win__photo-note', attrs: { role: 'status' } });
  const picker = el('div', {
    class: 'hd-win__photo-pick',
    children: [image, chips(canPick ? [pickButton, libraryButton] : [pickButton]), albumRow, libraryNote, grid, input],
  });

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

  // The library: the albums as chips, the chosen one's photos as a grid.
  async function openLibrary() {
    if (library) {
      // A second press folds it away again.
      library = null;
      albumRow.replaceChildren();
      grid.replaceChildren();
      setText(libraryNote, '');
      return;
    }
    library = { albums: [], album: null, photos: [], total: 0 };
    setText(libraryNote, t('photo.library.albumsLoading'));
    try {
      const body = await api.photoPickAlbums();
      if (!library) return;
      library.albums = Array.isArray(body?.albums) ? body.albums : [];
    } catch {
      setText(libraryNote, t('photo.library.unreachable'));
      return;
    }
    if (!library.albums.length) {
      setText(libraryNote, t('photo.library.noAlbums'));
      return;
    }
    await openAlbum(library.albums[0].id);
  }

  function paintAlbums() {
    albumRow.replaceChildren(chips(library.albums.map((album) => {
      const node = chip(album.kind === 'immich_all' ? t('photo.library.allOfImmich') : album.name, () => openAlbum(album.id));
      node.dataset.album = album.id;
      node.classList.toggle('is-solid', album.id === library.album);
      node.setAttribute('aria-pressed', String(album.id === library.album));
      return node;
    })));
  }

  async function openAlbum(id, more = false) {
    if (!library) return;
    if (!more) {
      library.album = id;
      library.photos = [];
      library.total = 0;
      grid.replaceChildren();
    }
    paintAlbums();
    setText(libraryNote, t('photo.library.photosLoading'));
    try {
      const page = await api.photoPickPhotos(id, library.photos.length);
      if (!library || library.album !== id) return;
      library.photos = [...library.photos, ...(Array.isArray(page?.photos) ? page.photos : [])];
      library.total = Number(page?.total) || library.photos.length;
    } catch {
      setText(libraryNote, t('photo.library.unreachable'));
      return;
    }
    setText(libraryNote, library.photos.length ? '' : t('photo.library.noPhotos'));
    paintGrid();
  }

  function paintGrid() {
    const cells = library.photos.map((photo, index) => {
      const cell = el('button', {
        class: 'hd-win__photo-cell',
        attrs: {
          type: 'button',
          'aria-label': photo.taken
            ? t('photo.library.cellTaken', { n: index + 1, date: photo.taken })
            : t('photo.library.cell', { n: index + 1 }),
          'aria-pressed': String(picked?.ref === photo.ref),
        },
        children: [el('img', { attrs: { src: api.photoUrl?.(photo.url) ?? photo.url, alt: '', loading: 'lazy', decoding: 'async' } })],
        on: { click: () => pickFromLibrary(photo) },
      });
      cell.dataset.ref = photo.ref;
      cell.classList.toggle('is-picked', picked?.ref === photo.ref);
      return cell;
    });
    const left = library.total - library.photos.length;
    grid.replaceChildren(...cells, ...(left > 0 ? [chip(t('photo.library.more', { count: left }), () => openAlbum(library.album, true))] : []));
  }

  function pickFromLibrary(photo) {
    status.classList.remove('is-error');
    setText(status, '');
    picked = { ref: photo.ref, album: library.album, url: photo.url };
    file = null;
    if (preview) URL.revokeObjectURL?.(preview);
    preview = null;
    image.src = api.photoUrl?.(photo.url) ?? photo.url;
    image.hidden = false;
    // A library photo is in the library already: nothing to keep.
    keepRow.hidden = true;
    setText(sendButton.querySelector('span') ?? sendButton, t('photo.library.show'));
    paintGrid();
    paintSend();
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
    picked = null;
    keepRow.hidden = false;
    setText(sendButton.querySelector('span') ?? sendButton, 'Send');
    if (library) paintGrid();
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
    sendButton.disabled = sending || !(file || picked) || !targets;
  }

  function setStatus(text, error = false) {
    status.classList.toggle('is-error', error);
    setText(status, text);
  }

  function setProgress(fraction) {
    bar.style.transform = `scaleX(${Math.max(0, Math.min(1, fraction))})`;
  }

  // A library photo onto the chosen screens: nothing goes up.
  async function show() {
    sending = true;
    paintSend();
    setStatus(t('photo.library.showing'));
    try {
      const result = await api.showPhoto({
        ref: picked.ref, album: picked.album, target: chosen, caption: caption.value.trim(),
      });
      setStatus(resultLine(result));
      caption.value = '';
    } catch (error) {
      setStatus(failureText(error), true);
    } finally {
      sending = false;
      paintSend();
    }
  }

  async function send() {
    if (sending) return;
    if (picked) { await show(); return; }
    if (!file) return;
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
      setStatus(failureText(error), true);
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
