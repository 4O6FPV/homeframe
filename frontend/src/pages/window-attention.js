/**
 * The window's attention card (pages/window.js): what needs you, its camera
 * when it has one, the one obvious remedy (or Home Assistant's own action
 * button) and Dismiss; a camera or an
 * announcement Home Assistant puts on the screens; a photo somebody sent from
 * their phone (window-photo.js); and a passing line for the room.
 *
 * The card is its own surface, not the open sheet: it asks the surface arbiter
 * (core/surface-manager.js) for the front at its priority (a popup, an alert,
 * a critical alert or a cook timer), so it waits for a finger to lift and a
 * slide to land, and what the person had open (a page three levels deep, a
 * half-typed search) is covered and handed back when the card goes, instead
 * of being closed under them.
 */

import { isHouseAlert, remedyFor, sinceText } from '../core/alerts.js';
import { claimAttention } from '../core/attention.js';
import { el, NAME } from '../core/dom.js';
import { isolate, isolateIn } from '../core/format.js';
import { createLayer, layerOf } from '../core/layer.js';
import { decodeWithin, preloadPicture } from '../core/picture-bg.js';
import { getSurfaceManager, LAYER } from '../core/surface-manager.js';
import { chip, confirmChip, note, overlayFrame } from './window-parts.js';
import { cameraSheet } from './window-sheets.js';

/** The longest a sent photo's card waits for the picture to decode. */
const PHOTO_WAIT_MS = 3000;

/** The attention part of a window face: `w` is the face's shared state (pages/window.js). */
export function installAttention(w) {
  const { root } = w;

  /* --- the attention card ---------------------------------------------- */

  // Dismissed here (stay off this glass until they clear), and already raised
  // as a card (a critical alert interrupts once, not on every push).
  const dismissed = new Set();
  const raised = new Set();

  function attentionRow(alert, lead) {
    // A message for a person or a room has its own row (window-messages.js).
    if (alert.message && w.messageRow) return w.messageRow(alert, lead);
    const remedy = isHouseAlert(alert) ? null : remedyFor(alert);
    const since = sinceText(alert.seconds);
    const what = el('div', {
      class: 'hd-win__attn-what',
      children: [
        alert.name ? el('b', { text: alert.name, attrs: { ...NAME } }) : el('b', { text: alert.text }),
        el('span', { text: [alert.name && alert.text !== alert.name ? isolateIn(alert.text.replace(`${alert.name} — `, ''), alert.name) : '', since ? `for ${since}` : ''].filter(Boolean).join(' · ') }),
      ],
    });
    const buttons = [
      // Asked in place: the classic confirmation dialog was another design
      // cutting in over the photo.
      remedy && confirmChip(remedy.label, `Tap again to ${remedy.verb.toLowerCase()}`, () => {
        const [domain, service] = remedy.service.split('.');
        w.live.callService?.(domain, service, { target: { entity_id: alert.entity_id } });
      }),
      // The person's answer to the card: it goes, and the camera is pushed over what they had open.
      lead && alert.camera && chip('Live view', () => { closeCard(); w.openCamera(alert.camera, w.sheet ? () => {} : null); }),
      houseAction(alert),
      // A timer going off is stopped, with the biggest thing on the card: a
      // hand covered in flour aims at it (UC-09, TCH-1 14 mm).
      alert.kind === 'timer'
        ? (() => { const stop = chip('Stop', () => dismiss(alert), { solid: true }); stop.classList.add('hd-win__attn-stop'); return stop; })()
        : chip('Dismiss', () => dismiss(alert), { solid: true }),
    ].filter(Boolean);
    return el('div', { class: ['hd-win__attn-row', lead ? 'is-lead' : null], children: [what, ...buttons] });
  }

  /** A row of the card from its parts: a name, the lines under it, its
   *  buttons. The messages' rows are built with it (window-messages.js). */
  function rowOf(name, lines, buttons, lead, extra = null) {
    const what = el('div', {
      class: 'hd-win__attn-what',
      children: [el('b', { text: name, attrs: { ...NAME } }), ...lines.map((text) => el('span', { text }))],
    });
    return el('div', { class: ['hd-win__attn-row', extra, lead ? 'is-lead' : null], children: [what, ...buttons] });
  }

  /* Home Assistant's own button on its alert ("Warm up the car", backend
   * alerts/house.py): its script runs on the server, which then clears the
   * alert everywhere. Asked in place, like a remedy, unless HA said not to. */
  function houseAction(alert) {
    const action = isHouseAlert(alert) && alert.key ? alert.action : null;
    if (!action?.label) return null;
    let busy = false;
    const run = () => {
      if (busy) return;
      busy = true;
      node.classList.add('is-busy');
      Promise.resolve(w.live.api?.runHouseAlertAction?.(alert.key)).then(() => {
        // Gone here at once; the push takes it off every other screen.
        dismissed.add(alertId(alert));
        w.alerts = w.alerts.filter((a) => a !== alert);
        w.paintQuiet(w.live.states);
        if (w.card) {
          if (w.alerts.length) openAttention(); else closeCard();
        }
      }, (error) => {
        // Said on the chip for a moment; the card stays, so it can be tried again.
        const span = node.querySelector('span');
        node.classList.add('is-error');
        span.textContent = error?.message || 'That did not work';
        setTimeout(() => {
          node.classList.remove('is-error');
          span.textContent = action.label;
        }, 4000);
      }).finally(() => {
        busy = false;
        node.classList.remove('is-busy');
      });
    };
    const node = action.confirm === false
      ? chip(action.label, run, { solid: true })
      : confirmChip(action.label, `Tap again to ${isolate(action.label.toLowerCase())}`, run, { solid: true });
    node.classList.add('hd-win__attn-action');
    return node;
  }

  function dismiss(alert) {
    if (alert.popup) {
      endPopup();
      return;
    }
    if (isHouseAlert(alert) && alert.key) w.live.api?.dismissHouseAlert?.(alert.key)?.catch?.(() => {});
    dismissed.add(alertId(alert));
    w.alerts = w.alerts.filter((a) => a !== alert);
    w.paintQuiet(w.live.states);
    if (w.alerts.length) openAttention(); else closeCard();
  }

  /* --- the card on the glass, through the arbiter ----------------------- */

  const manager = getSurfaceManager();
  let cardHandle = null;
  // How the current card goes on the glass once the arbiter puts it in front.
  let entryShow = null;

  /** The card's priority: what its lead is. */
  function priorityOf(lead) {
    if (lead.severity === 'critical' || lead.kind === 'timer') return LAYER.critical;
    // The doorbell is a camera on the glass, as Home Assistant's camera popup is.
    if (lead.popup || lead.kind === 'doorbell') return LAYER.popup;
    return LAYER.alert;
  }

  /** The card off the glass (dismissed, timed out, the last alert cleared). */
  function closeCard({ instant = false } = {}) {
    clearInterval(w.snapshotTimer);
    w.snapshotTimer = null;
    const card = w.card;
    w.card = null;
    const h = cardHandle;
    cardHandle = null;
    if (card) {
      const stop = () => { if (card.destroy) requestAnimationFrame(() => card.destroy()); };
      const layer = layerOf(card.root);
      // Never on the glass (it waited behind something higher): only what it ran stops.
      if (!layer || !card.root.isConnected) stop();
      // Off through its layer (core/layer.js): faded, then removed, the glass
      // drawn again; a card opened in the meantime is another node, untouched.
      else layer.hide({ remove: true, leaveClass: 'is-closing', maxMs: 170, instant, onCommit: stop });
    }
    w.placeNote?.();
    // What it covered comes back (the arbiter resumes it).
    h?.end();
    // Then the focus the card took goes back there (window-focus.js), once in reach.
    if (card) w.unfocusCard?.(card.root);
  }

  function openAttention() {
    if (!w.alerts.length) {
      closeCard();
      return;
    }
    // A card for a card (dismissed one, next one up): in place, backdrop kept.
    const replacing = Boolean(w.card);
    if (replacing) {
      clearInterval(w.snapshotTimer);
      w.snapshotTimer = null;
      const gone = layerOf(w.card.root);
      if (gone) gone.detach({ converge: true });
      else w.card.root.remove();
      const old = w.card;
      if (old.destroy) requestAnimationFrame(() => old.destroy());
      w.card = null;
    }
    const [lead, ...rest] = w.alerts;
    const children = [];
    let camera = null;
    if (lead.camera && w.live.frigate?.snapshotUrl) {
      // The snapshot at once, then the live picture over it, as the camera
      // sheet does (window-sheets.js cameraSheet). It was a snapshot a second
      // and nothing more, under a "LIVE" label: whoever was at the door moved
      // in jumps on the living-room tablet (2026-10-29).
      camera = cameraSheet(w.live, lead.camera, [], w.liveLayer, (name) => w.live.frigate.snapshotUrl(name));
      const holder = camera.sections[0];
      holder.classList.add('hd-win__attn-cam');
      // Until the live picture takes over, the snapshot keeps up a second at a
      // time; the camera sheet drops it, and this stops, once video plays.
      // Each one decoded off the glass first, then put on the poster: set
      // straight on it, the poster was a picture still loading every second
      // (UI-STANDARDS MOT-9, the crawl's IMG-POP).
      w.snapshotTimer = setInterval(() => {
        const poster = holder.querySelector('.hd-win__camera-poster');
        if (!poster) {
          clearInterval(w.snapshotTimer);
          return;
        }
        const url = `${w.live.frigate.snapshotUrl(lead.camera)}?t=${Date.now()}`;
        if (typeof globalThis.Image !== 'function') {
          poster.src = url;
          return;
        }
        const next = new globalThis.Image();
        next.decoding = 'async';
        next.src = url;
        // The newest asked for wins: a slow decode landing after a later one
        // would step the picture back in time.
        const ask = (w.snapshotAsk = (w.snapshotAsk ?? 0) + 1);
        decodeWithin(next, 3000).then(() => {
          if (poster.isConnected && ask > (w.snapshotShown ?? 0)) {
            w.snapshotShown = ask;
            poster.src = url;
          }
        }, () => {});
      }, 1000);
      children.push(holder, el('div', { class: 'hd-win__attn-live', text: 'LIVE' }));
    }
    if (lead.photo && !camera) {
      // The whole picture, never cropped: a phone's portrait shot on a
      // landscape wall is letterboxed on the card's own dark.
      // A picture that does not load is taken away (the card keeps who sent it
      // and the caption): never the browser's broken-image box and its alt text.
      children.push(el('img', {
        class: 'hd-win__attn-photo',
        attrs: { src: lead.photo, alt: lead.text || lead.name || 'A photo', decoding: 'async' },
        on: { error: (event) => event.target.remove() },
      }));
    }
    children.push(attentionRow(lead, true), ...rest.map((a) => attentionRow(a, false)));
    const card = el('section', {
      // A photo is not something that needs you: no amber (is-photo).
      class: ['hd-win__attn', `is-${lead.severity ?? 'info'}`, lead.photo ? 'is-photo' : null],
      // Focusable itself (not by Tab): it takes the focus when it shows (window-focus.js).
      attrs: { role: 'alertdialog', 'aria-modal': 'true', 'aria-label': lead.name || lead.text || 'Alert', tabindex: '-1' },
      children,
    });
    const overlay = overlayFrame([card], () => { closeCard(); endPopup(); }, 'is-attention');
    // Its own layer: one card for another settles in place (is-swap, taken off
    // once settled); covered by something higher it is hidden and out of reach.
    const layer = createLayer(overlay, { kind: 'card', host: root, maxMs: 260 });
    const entry = {
      root: overlay,
      paint: (states) => camera?.paint(states),
      destroy: camera?.destroy,
      attention: true,
      attentionKey: attentionKey(),
      wasOpenFor: lead.popup ? 'popup' : 'alert',
    };
    w.card = entry;
    const shown = () => {
      if (w.card !== entry || overlay.isConnected) return;
      if (replacing) layer.swap({ host: root, maxMs: 200 });
      else layer.show({ host: root, maxMs: 260 });
      w.placeNote?.();
      camera?.start();
      w.focusCard?.(overlay);
    };
    if (cardHandle && cardHandle.status !== 'ended' && cardHandle.status !== 'dropped') {
      // Already in front (or waiting): this card takes its place, at its own priority.
      cardHandle.setPriority(priorityOf(lead));
      if (cardHandle.front) shown();
      else entryShow = shown;
      return;
    }
    entryShow = shown;
    cardHandle = manager.request({
      key: 'window-card',
      priority: priorityOf(lead),
      // A card raised by the house is in front of whatever the person opened,
      // but never under their finger: it lands when the finger lifts.
      policy: 'preempt',
      show: () => entryShow?.(),
      // A higher card (an alarm, another screen's) or music mode covers it: it
      // stays, but hidden and out of reach (M4: it stayed drawn and pressable
      // under what covered it), and comes back as it was.
      suspend: () => {
        const covered = w.card && layerOf(w.card.root);
        if (covered && w.card.root.isConnected) covered.cover({ instant: true });
      },
      resume: () => {
        const back = w.card && layerOf(w.card.root);
        if (back && w.card.root.isConnected) back.uncover({ host: root });
        entryShow?.();
      },
      // Back closes the card the way its close does (UI-STANDARDS CMP-4).
      back: () => {
        closeCard();
        endPopup();
        return true;
      },
      onEnd: () => { cardHandle = null; closeCard({ instant: true }); },
    });
  }


  /* A camera Home Assistant put on the screens (display_request) is the same
   * card, without a Dismiss that reaches anywhere else: it has a timer. */
  const releaseAttention = claimAttention((directive) => {
    // An announcement ("Dinner is ready", backend tv/notes.py and HA's
    // display_request) says how long it stays: the attention card, for that
    // long. A toast without one is a passing line.
    if (directive.type === 'toast' && Number(directive.seconds) > 0) {
      const text = directive.message ?? '';
      if (!text) return true;
      showPopup({ name: directive.title || 'Announcement', text, severity: directive.tone ?? 'info', popup: true },
        directive.seconds);
      return true;
    }
    if (directive.type === 'toast') {
      showNote(directive.message ?? '', directive.tone ?? 'info');
      return true;
    }
    // A photo somebody sent from their phone (backend pictures/send.py): the
    // picture on this card, who sent it and their caption, for its seconds.
    if (directive.type === 'photo') {
      if (!directive.image) return true;
      // Decoded before the card is built (UI-STANDARDS MOT-9): built around a
      // picture still loading, the card rose with no picture in it (0 px
      // tall: its width is the card's, its height the picture's), then grew
      // and the photo popped in when it arrived (crawl GLITCH IMG-POP). A
      // picture that does not load still shows the card, with its words.
      const photo = directive.image;
      preloadPicture(photo, PHOTO_WAIT_MS).then(() => showPopup({ name: directive.title || 'A photo', text: directive.message ?? '', photo,
        severity: 'info', popup: true }, directive.seconds));
      return true;
    }
    // Somebody Frigate recognized at this screen: the gentle card, not this one
    // (window-greet.js). Taken even when it shows nothing (night), so the
    // classic overlay does not show it instead.
    if (directive.type === 'greet') {
      w.greet?.(directive);
      return true;
    }
    if (directive.type === 'dismiss_overlay') {
      endPopup();
      return true;
    }
    const widget = directive.widget ?? {};
    const camera = widget.type === 'camera' ? widget.config?.camera : null;
    if (!camera) return false;
    // Not on a night face unless it is urgent (UC-24, TXT-5): a camera is the
    // brightest thing a screen can show, in a dark bedroom. Taken, so the
    // classic overlay does not show it instead.
    if (w.root?.classList.contains('is-night') && !directive.urgent) return true;
    showPopup({ name: directive.label || 'Camera', text: directive.label || '', camera, severity: 'info', popup: true },
      directive.duration);
    return true;
  });

  /** A popup on the attention card, for `seconds` (30 when unsaid, 1–600). */
  function showPopup(popup, seconds) {
    w.alerts = [popup, ...w.alerts.filter((a) => !a.popup)];
    openAttention();
    clearTimeout(w.popupTimer);
    const asked = Number(seconds);
    w.popupTimer = setTimeout(endPopup, Math.min(Math.max(Number.isFinite(asked) ? asked : 30, 1), 600) * 1000);
  }

  /* A message for the room (display_request "message", the voice assistant's
   * "tell everyone"): a line at the top of the glass for a few seconds. */
  function showNote(text, tone) {
    if (!text) return;
    const old = root.querySelector('.hd-win__note');
    if (old) (layerOf(old) ?? { detach: () => old.remove() }).detach({ converge: true });
    const line = note(text, tone);
    const layer = createLayer(line, { kind: 'note', host: root, maxMs: 450 });
    layer.show({ maxMs: 300 });
    placeNote();
    clearTimeout(w.noteTimer);
    w.noteTimer = setTimeout(() => layer.hide({ remove: true, leaveClass: 'is-leaving', maxMs: 450 }),
      Math.min(15000, 4000 + text.length * 60));
  }

  /** The note's place follows what is open, as it changes (L3): over an open
   *  sheet or card it goes to the foot of the glass, where it lies over
   *  nobody's Back and close (uicrawl, 2026-10-29); with none, back to the
   *  top. Placed once, when shown, it stayed over a sheet opened after it.
   *  A parked sheet (window-park.js) is not open; neither is one leaving. */
  function placeNote() {
    const line = root.querySelector('.hd-win__note:not(.is-leaving)');
    if (!line) return;
    const open = root.querySelector('.hd-win__overlay:not(.is-parked):not(.is-closing):not(.is-leaving)');
    line.classList.toggle('is-low', Boolean(open));
  }

  /** A popup lives only as long as its card: closed, timed out or taken down. */
  function endPopup() {
    clearTimeout(w.popupTimer);
    if (!w.alerts.some((a) => a.popup)) return;
    w.alerts = w.alerts.filter((a) => !a.popup);
    if (w.card) {
      if (w.alerts.length && w.card.wasOpenFor !== 'popup') openAttention(); else closeCard();
    }
  }

  function alertId(alert) {
    return `${alert.rule_id ?? ''}|${alert.entity_id ?? ''}|${alert.key ?? ''}`;
  }

  // Subscribed at the end of setup (pages/window.js): onAlerts answers at once on a
  // running page, and this reaches every painter.
  // What the card shows: rebuilt only when that changes. Every push rebuilt it,
  // restarting the lead camera's stream and disarming a half-pressed remedy
  // (review, 2026-10-29).
  function attentionKey() {
    return w.alerts.map((a) => `${alertId(a)}|${a.text ?? ''}|${a.severity ?? ''}|${a.photo ?? ''}|${a.action?.label ?? ''}`).join('\n');
  }

  const alertList = (list) => {
    // Kept, so a change of messages (window-messages.js) can lay the list out again.
    w.serverAlerts = list ?? [];
    const ids = new Set((list ?? []).map(alertId));
    for (const set of [dismissed, raised]) for (const id of [...set]) if (!ids.has(id)) set.delete(id);
    // Popups first, then messages for a person or a room, then what needs you.
    w.alerts = [...w.alerts.filter((a) => a.popup), ...(w.messageEntries?.() ?? []),
      ...(list ?? []).filter((a) => !dismissed.has(alertId(a)))];
    w.paintQuiet(w.live.states);
    // A cook timer going off (backend cook/service.py) interrupts like a
    // critical alert without being one: the pasta needs you now, but it is not
    // a smoke alarm and should not look like one. So does the doorbell
    // (backend moments/doorbell.py): somebody is at the door now.
    const fresh = w.alerts.find((a) => (a.severity === 'critical' || a.kind === 'timer' || a.kind === 'doorbell')
      && !raised.has(alertId(a)));
    if (fresh) {
      raised.add(alertId(fresh));
      openAttention();
    } else if (w.card) {
      if (!w.alerts.length) closeCard();
      else if (w.card.attentionKey !== attentionKey()) openAttention();
    }
  };

  Object.assign(w, { openAttention, closeCard, showNote, alertList, releaseAttention, placeNote, attentionRowOf: rowOf });
}
