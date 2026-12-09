/**
 * Music — where it plays: the room chips, "Whole house", "More rooms", the
 * group volume and the left card's eyebrow, which all repaint together so
 * they can never disagree. Installed onto the face by `createMusicFace`.
 */

import { el } from '../../core/dom.js';
import { isolate } from '../../core/format.js';
import { t } from '../../core/i18n.js';
import { groupAverage, relativeTargets } from '../../core/levels.js';
import { queueOnly } from '../../core/music-access.js';
import { groupingNote, initialSelection } from './model.js';
import { createRoomChip } from './room-chip.js';

export function installRooms(f) {
  const {
    ctx, preferName, state, say, allPlayers, chosenPlayers, selectedNames,
    scopedRow, restRow, roomsLabel, extras, houseButton, moreButton,
    volRow, volSlider, volReadout, heroEyebrow, heroTitle,
  } = f;

  /** The selected rooms' volumes as `[entityId, 0–100]` pairs. */
  const volumePairs = () =>
    chosenPlayers()
      .map((player) => state.entityFor.get(player.id))
      .filter(Boolean)
      .map((entityId) => [entityId, f.statesNow?.[entityId]?.attributes?.volume_level])
      .filter(([, level]) => Number.isFinite(level))
      .map(([entityId, level]) => [entityId, Math.round(level * 100)]);

  function paintVolume() {
    const pairs = volumePairs();
    // A guest's screen does not change the volume (#67).
    const can = typeof ctx.callService === 'function' && pairs.length > 0 && !queueOnly();
    volRow.hidden = !can;
    if (!can) return;
    const average = groupAverage(pairs) ?? 0;
    // The slider itself refuses this while a finger is on it.
    volSlider.setValue(average);
    if (!volSlider.isDragging()) volReadout.textContent = `${average}%`;
  }

  /* Relative, like everything else on these boards: the track moves the
   * average and every room travels by the same delta, clamped at its ends —
   * rooms that land on the same value share one call. */
  function commitVolume(value) {
    const pairs = volumePairs();
    if (!pairs.length || typeof ctx.callService !== 'function') return;
    const byValue = new Map();
    for (const [entityId, level] of relativeTargets(pairs, value)) {
      if (!byValue.has(level)) byValue.set(level, []);
      byValue.get(level).push(entityId);
    }
    for (const [level, ids] of byValue) {
      Promise.resolve(
        ctx.callService('media_player', 'volume_set', {
          target: { entity_id: ids },
          serviceData: { volume_level: level / 100 },
        }),
      ).catch((error) => ctx.notify?.(error?.message ?? t('music.rooms.volumeFailed'), 'error'));
    }
    volReadout.textContent = `${Math.round(value)}%`;
  }

  const chip = (player) => {
    const room = createRoomChip({
      key: 'player',
      id: player.id,
      onClick: () => {
        if (state.selected.has(player.id)) state.selected.delete(player.id);
        else state.selected.add(player.id);
        paintRooms();
        say(groupingNote(selectedNames(), allPlayers().length));
      },
    });
    room.paint({ name: player.name, pressed: state.selected.has(player.id), playing: Boolean(player.playing) });
    return room.root;
  };

  const paintRooms = () => {
    const total = allPlayers().length;
    if (!total) {
      roomsLabel.textContent = t('music.rooms.noSpeakers');
      scopedRow.replaceChildren();
      restRow.replaceChildren();
      extras.hidden = true;
      // The left card still says something — the reason, when the server
      // gave one — rather than standing as a bare title over nothing.
      paintStart();
      return;
    }
    roomsLabel.textContent = t('music.find.playIn');
    extras.hidden = false;
    scopedRow.replaceChildren(...state.scoped.map(chip));
    restRow.replaceChildren(...state.rest.map(chip));
    // The rest of the house is only worth a disclosure when there is one.
    moreButton.hidden = state.rest.length === 0;
    moreButton.setAttribute('aria-expanded', state.expanded ? 'true' : 'false');
    moreButton.replaceChildren(
      el('span', {
        text: state.expanded ? t('music.rooms.fewer') : t('music.rooms.more', { count: state.rest.length }),
      }),
    );
    restRow.hidden = !state.expanded || state.rest.length === 0;
    // "Whole house" reads pressed when it is true, which is also how you undo
    // it: press again and the board's own room comes back.
    houseButton.setAttribute('aria-pressed', state.selected.size === total ? 'true' : 'false');
    paintStart();
    paintVolume();
    f.paintOptionActs();
    f.paintSummary?.();
    // Chips built just now are held too while Home Assistant is away (#209).
    f.paintAway?.();
  };

  houseButton.addEventListener('click', () => {
    const everyone = allPlayers();
    if (state.selected.size === everyone.length) {
      state.selected.clear();
      const first = initialSelection(state, preferName);
      if (first) state.selected.add(first);
    } else {
      state.selected = new Set(everyone.map((player) => player.id));
    }
    paintRooms();
    say(groupingNote(selectedNames(), everyone.length));
  });

  moreButton.addEventListener('click', () => {
    state.expanded = !state.expanded;
    paintRooms();
  });

  /* The eyebrow, and the shortcuts under it.
   *
   * The eyebrow names the room the tap would land in and says whether it is
   * already busy — the artifact's "NOTHING PLAYING IN KITCHEN". A card offering
   * to start something has to say where, because the answer changes with the
   * chips right beside it, and a wall panel that starts music in the wrong
   * room is the one mistake nobody forgives.
   *
   * Repainted from the same places the chips are, so it can never disagree
   * with them.
   */
  function paintStart() {
    const chosen = allPlayers().filter((player) => state.selected.has(player.id));
    // No speakers because the server is not answering: say that, not "nothing
    // playing in no room selected", which reads as a board with no rooms.
    if (!allPlayers().length && state.reason) {
      heroEyebrow.textContent = state.reason;
      heroTitle.textContent = t('music.find.start');
      return;
    }
    const busy = chosen.filter((player) => player.playing);
    const named = (players) => players.map((player) => isolate(player.name)).join(' + ');
    const where = chosen.length <= 2 ? named(chosen) : t('music.rooms.count', { count: chosen.length });
    heroEyebrow.textContent = busy.length
      ? t('music.rooms.playingIn', { rooms: named(busy) })
      : chosen.length ? t('music.rooms.nothingIn', { where }) : t('music.rooms.pick');
    // "Start something" is an invitation, and an invitation to a room that is
    // already playing is a card arguing with itself.
    heroTitle.textContent = busy.length ? t('music.rooms.somethingElse') : t('music.find.start');
  }

  Object.assign(f, { paintVolume, commitVolume, paintRooms, paintStart });
}
