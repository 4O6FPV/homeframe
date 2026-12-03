/**
 * Music — the pure half: the labels, the speaker partition, the room the face
 * starts on, the note under the chips and whether the face owns its page.
 * Nothing here touches the DOM; `pages/music.js` re-exports all of it.
 */

import { isolate } from '../../core/format.js';
import { entityIndex, matchMusicPlayer } from '../../core/playing.js';
import { queueOnly } from '../../core/music-access.js';
import { t } from '../../core/i18n.js';

/** How long after the last keystroke before searching. */
export const SEARCH_DEBOUNCE_MS = 450;

/** Headings, in the order a person scans them. */
/**
 * The standing library's headings, which are not the search results' headings.
 *
 * "Playlists" is the right word for a search hit and the wrong one for a shelf:
 * on a shelf it is *your* playlists, and the possessive is what tells you this
 * is the room's own library rather than a result set you have to have asked for.
 */
export const SHELF_LABELS = {
  tracks: 'Recently played',
  playlists: 'Your playlists',
  albums: 'Albums',
};

export const KIND_LABELS = {
  tracks: 'Songs',
  artists: 'Artists',
  albums: 'Albums',
  playlists: 'Playlists',
  radio: 'Radio',
  podcasts: 'Podcasts',
  audiobooks: 'Audiobooks',
};

/**
 * The filter row's kinds, in scanning order. `''` is All. Podcasts and
 * audiobooks join only when a search actually returns some — a chip for a
 * kind this house has never had is furniture.
 */
export const FILTER_KINDS = ['', 'tracks', 'albums', 'artists', 'playlists', 'radio'];

/**
 * A result's second line.
 *
 * The rule is fiddly and worth pinning: an album shows its artist, a track
 * shows artist and album, and a playlist shows neither — because "Smooth Jazz
 * Chill · Smooth Jazz Chill" is what a fallback produces on something that
 * never had an artist.
 */
export function subtitleFor(item) {
  if (item.kind === 'playlist' || item.kind === 'radio') return '';
  const parts = [item.artist, item.kind === 'track' ? item.album : ''];
  return parts.filter(Boolean).filter((part, index, all) => all.indexOf(part) === index).map(isolate).join(' · ');
}

/** Which speakers to offer, most useful first. */
export function orderPlayers(players) {
  return [...(players ?? [])]
    .filter((player) => player.available !== false)
    // Somewhere already playing is the likeliest target — you are usually
    // changing what is on rather than starting from silence.
    .sort((a, b) => Number(b.playing) - Number(a.playing) || a.name.localeCompare(b.name));
}

/**
 * Split the house's speakers into the board's and everybody else's.
 *
 * The bridge in the middle is `core/playing.js`'s `entityIndex`: Music
 * Assistant player ids are its own (`player_id`), not Home Assistant entity
 * ids, and a board's scope is written in entity ids because that is what the
 * dock, the tiles and the services all speak. This function is the
 * PRESENTATION over that bridge, and nothing else — `prefer` carries the
 * reachable-first ordering and the fall-through to every player the server
 * has, which is why a quiet Sonos is still the room.
 *
 * A scope entry that matches no Music Assistant player is reported rather than
 * dropped silently: a board naming a speaker the music server has never heard
 * of is an authoring mistake, and the alternative is a kitchen panel whose
 * kitchen chip is simply absent with no explanation.
 *
 * `collided` — a scope entry whose player another entry had already claimed,
 * which is a naming collision rather than a second speaker — is deliberately
 * dropped at this call site. That preserves today's silent-drop behavior
 * exactly; it is now *accounted for* by the bridge rather than lost, and the
 * sentence the face should say about it is batch 1d's.
 *
 * An empty scope means the whole house is the board's, which is the
 * unconfigured default and right for a one-zone house. `explicit`, `rest` and
 * that branch stay here: they are presentation, and `playing.js:267-272`
 * already argues so.
 *
 * `entityFor` is the bridge the other way: Music Assistant player id → the
 * HA entity the board named. The volume track needs it, because volume is an
 * HA `media_player` fact and the chips speak MA ids.
 *
 * @returns {{scoped: object[], rest: object[], missing: string[], explicit: boolean,
 *            entityFor: Map<string, string>}}
 */
export function partitionPlayers(players, entityIds, states) {
  const available = orderPlayers(players);
  if (!entityIds?.length) {
    return { scoped: available, rest: [], missing: [], explicit: false, entityFor: new Map() };
  }
  const { index, missing } = entityIndex(players, entityIds, states, { prefer: available });
  const byId = new Map((players ?? []).map((player) => [player.id, player]));
  // `index` is insertion-ordered over the scope, so `scoped` keeps board
  // order — not alphabetical: the first entry is the room the panel hangs in,
  // and it should be the first chip and the default selection.
  const scoped = [...index.keys()].map((id) => byId.get(id)).filter(Boolean);
  return {
    scoped,
    rest: available.filter((player) => !index.has(player.id)),
    missing,
    explicit: true,
    entityFor: index,
  };
}

/**
 * Which room starts pressed.
 *
 * A board that declared its players gets its FIRST one, whatever is playing
 * elsewhere: the first entry is the room the panel hangs in, and somebody
 * standing in the kitchen pressing play means the kitchen. Preferring
 * "whichever of my rooms is already playing" reads well until the living room
 * is on and the kitchen panel quietly retargets itself — the room you are
 * standing in is not a heuristic.
 *
 * A board that named nothing has no room identity to honor, so there the old
 * signal is the only one there is: the speaker already playing, else the first.
 *
 * Never a guess outside the scope. The old sheet fell back to the first speaker
 * alphabetically, and the office panel opened with "✓ Bedroom" pressed, so one
 * tap started music in somebody else's room. No guess beats a wrong room.
 *
 * `preferName` overrides everything — a screen opened from one speaker knows
 * which speaker it is about, and it may be outside the board's scope.
 */
export function initialSelection({ scoped, rest, explicit = false }, preferName = '') {
  const wanted = String(preferName ?? '').trim();
  if (wanted) return matchMusicPlayer([...scoped, ...(rest ?? [])], wanted)?.id ?? null;
  if (!scoped?.length) return null;
  if (explicit) return scoped[0].id;
  return (scoped.find((player) => player.playing) ?? scoped[0]).id;
}

/**
 * The note under the chips — never blank while rooms exist.
 *
 * It narrates the consequence of the current selection, per the artifact's
 * playnote: one room explains what picking more would do, several name the
 * group, none asks for a pick, and everything says so as the whole house.
 */
export function groupingNote(names, total = 0) {
  // A guest's screen ("queue only", #67) adds songs where music already plays.
  if (queueOnly()) return t('music.guest.note');
  if (!names || names.length === 0) return 'Pick at least one room';
  if (total > 1 && names.length === total) {
    return `The whole house — ${total} rooms playing as one group`;
  }
  if (names.length === 1) {
    return 'One room selected — pick more and they join as a synced group';
  }
  return `${names.map(isolate).join(' + ')} will play as one group`;
}

/**
 * Whether this instance is the only thing on its page.
 *
 * Chrome — the tab strip, the status line — does not count: a Media tab is
 * still "just the music face" when it also carries the tabs it is reached by.
 * Worked out from the board the runtime already hands every widget, so no
 * renderer anywhere needs a concept of a full-bleed widget.
 */
const CHROME_TYPES = new Set(['tabs', 'status', 'header', 'navigation', 'rooms']);

export function ownsPage(dashboard, pageId, widgetId) {
  const pages = dashboard?.pages ?? [];
  const page = pageId ? pages.find((candidate) => candidate.id === pageId) : pages[0];
  const widgets = page?.widgets ?? [];
  if (!widgets.some((widget) => widget.id === widgetId)) return false;
  return !widgets.some(
    (widget) => widget.id !== widgetId && !CHROME_TYPES.has(widget.type),
  );
}
