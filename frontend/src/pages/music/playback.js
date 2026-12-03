/**
 * Music — pressing play: the row that answers where it was pressed, one play
 * per item at a time, the queue verbs and the ⋯ options bar that offers them.
 * Installed onto the face by `createMusicFace`.
 */

import { NAME, el } from '../../core/dom.js';
import { isolate } from '../../core/format.js';
import { addedWords, musicAccess, queueOnly } from '../../core/music-access.js';
import { getMusicMode, musicModeLabel } from '../../core/music-mode.js';
import { createMusicModeController } from '../music-mode/controller.js';
import { matchRooms } from '../music-mode/match.js';
import { subtitleFor } from './model.js';
import { artwork } from './parts.js';
import { t } from '../../core/i18n.js';

/**
 * The session's rooms these players are, when music mode is on and every one
 * of them is playing in it; else null. A play to them goes into the session's
 * queue: sent to one speaker of the group instead, it pulled that speaker out
 * of the house's music (or replaced the queue under every other room).
 */
export function sessionRoomsFor(players, session = getMusicMode()) {
  if (!session?.active || !players.length) return null;
  const rooms = [];
  for (const player of players) {
    const [id] = matchRooms(session.rooms, [player.name]);
    const room = session.rooms.find((r) => r.id === id);
    if (!room?.in) return null;
    rooms.push(room);
  }
  return rooms;
}

export function installPlayback(f) {
  const { ctx, state, say, allPlayers, chosenPlayers, opts, optsWho, optsActs } = f;
  const session = typeof ctx.api?.musicModePlay === 'function'
    ? createMusicModeController({ api: ctx.api, notify: () => {} })
    : null;

  /** Into music mode's queue, when the rooms are the session's. Null when they are not. */
  const viaSession = async (item, players, enqueue = 'play') => {
    const rooms = session ? sessionRoomsFor(players) : null;
    if (!rooms) return null;
    const reply = await session.play(item, enqueue);
    if (reply === null) throw new Error('Music mode did not take that');
    return rooms;
  };

  /* The row answers where it was pressed.
   *
   * USER-REPORTED: "pressing an album cover doesn't do anything the screen just
   * shrinks and then gets bigger." The press was landing and `play` was running
   * — the shrink and grow IS the press affordance — but everything it had to
   * say went to the note at the top of the search card, measured at y=351 on a
   * 1080-tall panel, hundreds of pixels above the shelf a finger is on. An
   * outcome announced that far from the touch reads as nothing happening.
   *
   * So the row's own "Play" becomes its state: Starting…, then Playing, or the
   * error. The note keeps saying it too — it carries the room sentence, and a
   * screen reader should hear the outcome once from a live region rather than
   * inferring it from a label that quietly changed. */
  /* Whatever was pressed wears the answer. A result row has a "Play" slot
   * that takes the words; a hero shortcut has none and draws them from
   * `data-state` instead (runtime.css `.hd-musicstart__fav[data-state]`).
   * `aria-busy` marks the round trip on both — never `disabled`, which drops
   * focus and the press affordance. */
  const answer = (row, text, tone = '') => {
    if (!row) return;
    const go = row.querySelector('.hd-result__go');
    if (go) go.textContent = text;
    row.dataset.state = tone;
    if (tone === 'busy') row.setAttribute('aria-busy', 'true');
    else row.removeAttribute('aria-busy');
  };

  /* One play per item at a time.
   *
   * A search on this house can take seconds, and a tile that gives no sign
   * of having been pressed gets pressed again — measured: two taps, two
   * `musicPlay` calls, and the playlist restarted from the top the moment the
   * first had begun. So a URI with a play on the wire refuses a second one
   * until the first answers; the backend's own 60 s command timeout bounds
   * how long that can be, so nothing can lock a tile for good. */
  const inflight = (uri) => state.inflight.has(uri);

  const play = async (item, row = null) => {
    // A guest's screen never plays now (#67): a press offers what it may do.
    if (queueOnly()) {
      f.openOptions?.(item);
      return;
    }
    const chosen = allPlayers().filter((player) => state.selected.has(player.id));
    if (!chosen.length) {
      const message = state.players.length ? 'Pick a room first' : 'No speakers available';
      say(message, 'error');
      answer(row, message, 'error');
      return;
    }
    if (inflight(item.uri)) return;
    state.inflight.add(item.uri);
    const names = chosen.map((player) => isolate(player.name)); // drawn only
    say(`Starting in ${names.join(' + ')}…`);
    answer(row, 'Starting…', 'busy');
    try {
      // Always the list form: one entry plays plainly, several play as one
      // synced group — the server owns that distinction, and play-to-each
      // would give N queues drifting apart within a minute.
      if (await viaSession(item, chosen)) {
        say(`Playing in music mode · ${names.join(' + ')}`, 'ok');
        answer(row, 'Playing', 'ok');
        return;
      }
      await ctx.api.musicPlay(item.uri, chosen.map((player) => player.id));
      say(`Playing in ${names.join(' + ')}`, 'ok');
      answer(row, 'Playing', 'ok');
    } catch (error) {
      const message = error?.message ?? 'Could not play that';
      say(message, 'error');
      // The failure stays on the row rather than reverting to "Play", because
      // a control that looks untouched after a failed press invites the same
      // press again.
      answer(row, message, 'error');
    } finally {
      state.inflight.delete(item.uri);
    }
  };

  /* Where a queue verb goes: the same rooms a play would, through the same
   * grouped call — `enqueue` rides the existing /api/music/play contract. */
  const playTo = async (item, players, { enqueue = '' } = {}, verb = 'Play') => {
    if (!players.length) {
      say(state.players.length ? 'Pick a room first' : 'No speakers available', 'error');
      return;
    }
    if (inflight(item.uri)) return;
    state.inflight.add(item.uri);
    const names = players.map((player) => isolate(player.name)).join(' + ');
    say(enqueue ? `${verb} — sending to ${names}…` : `Starting in ${names}…`);
    try {
      const ids = players.map((player) => player.id);
      if (await viaSession(item, players, enqueue || 'play')) {
        say(
          enqueue === 'next' ? 'Playing next in music mode'
            : enqueue ? 'Added to the queue in music mode'
              : `Playing in music mode · ${names}`,
          'ok',
        );
        return;
      }
      if (enqueue) await ctx.api.musicPlay(item.uri, ids, { enqueue });
      else await ctx.api.musicPlay(item.uri, ids);
      say(
        enqueue === 'next' ? `Playing next in ${names}`
          : enqueue ? `Added to the queue in ${names}`
            : `Playing in ${names}`,
        'ok',
      );
    } catch (error) {
      say(error?.message ?? 'Could not play that', 'error');
    } finally {
      state.inflight.delete(item.uri);
    }
  };

  /* A guest's add ("queue only", #67): into music mode's queue when the
   * rooms are the session's, else to the one room picked, which must already
   * be playing (the server says so if it is not). The answer is said where it
   * was asked: "Added · 3rd in line", or why not. */
  const guestAdd = async (item, players, enqueue) => {
    if (!players.length) {
      say(state.players.length ? t('music.guest.pickRoom') : t('music.guest.noSpeakers'), 'error');
      return;
    }
    if (inflight(item.uri)) return;
    state.inflight.add(item.uri);
    say(t('music.guest.adding'));
    try {
      const rooms = session ? sessionRoomsFor(players) : null;
      if (rooms) {
        const answer = await session.add(item, enqueue);
        say(answer.words, answer.ok ? 'ok' : 'error');
        return;
      }
      const reply = await ctx.api.musicPlay(item.uri, players.map((player) => player.id), { enqueue });
      say(addedWords(reply), 'ok');
    } catch (error) {
      say(error?.message ?? t('music.guest.couldNotAdd'), 'error');
    } finally {
      state.inflight.delete(item.uri);
    }
  };

  /* The ⋯ options bar. One item at a time; each verb says where it will land,
   * because the answer changes with the chips above it and a wall panel that
   * queues music into somebody else's room is the unforgivable mistake. */
  let optionsItem = null;
  const closeOptions = () => {
    optionsItem = null;
    opts.hidden = true;
  };
  function paintOptionActs() {
    if (!optionsItem) return;
    const item = optionsItem;
    const chosen = chosenPlayers();
    const here = chosen.length ? chosen.map((player) => isolate(player.name)).join(' + ') : 'pick a room';
    const act = (label, sub, run, primary = false) =>
      el('button', {
        class: ['hd-musicopts__act', primary ? 'is-primary' : null],
        attrs: { type: 'button' },
        children: [el('b', { text: label }), el('small', { text: sub })],
        on: { click: run },
      });
    if (queueOnly()) {
      // A guest adds a song to the end (or next, where allowed), nothing else.
      const song = !item.kind || item.kind === 'track';
      optsActs.replaceChildren(...[
        song ? act(t('music.guest.addToQueue'), here, () => guestAdd(item, chosen, 'add'), true)
          : el('p', { class: 'hd-musicopts__none', text: t('music.guest.oneAtATime') }),
        song && musicAccess().playNext ? act(t('music.guest.playNext'), here, () => guestAdd(item, chosen, 'next')) : null,
      ].filter(Boolean));
      return;
    }
    optsActs.replaceChildren(
      act('Play here', here, () => playTo(item, chosen), true),
      act('Play everywhere', 'every speaker', () => playTo(item, allPlayers(), {}, 'Play everywhere')),
      act('Play next', here, () => playTo(item, chosen, { enqueue: 'next' }, 'Play next')),
      act('Add to queue', here, () => playTo(item, chosen, { enqueue: 'add' }, 'Add to queue')),
      // Music mode's way in from a result: into the running session, or a
      // new one started with this.
      getMusicMode().active
        ? act('Play in music mode', musicModeLabel(), () => f.openMusicMode?.(item))
        : act('Play in rooms…', 'start music mode', () => f.openMusicMode?.(item)),
    );
  }
  function openOptions(item) {
    optionsItem = item;
    opts.hidden = false;
    optsWho.replaceChildren(
      artwork(item),
      el('div', {
        class: 'hd-musicopts__text',
        children: [
          el('b', { text: item.name, attrs: { ...NAME } }),
          subtitleFor(item) ? el('span', { text: subtitleFor(item) }) : null,
        ],
      }),
      el('button', {
        class: 'hd-musicopts__close',
        attrs: { type: 'button', 'aria-label': 'Close options' },
        text: '\u00d7',
        on: { click: closeOptions },
      }),
    );
    paintOptionActs();
  }

  Object.assign(f, { play, paintOptionActs, openOptions });
}
