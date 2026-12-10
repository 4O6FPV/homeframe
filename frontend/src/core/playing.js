/**
 * One answer to "is it playing", and one answer to "which rooms".
 *
 * Six things defined a playing set before this file existed — the tile's
 * `MEDIA_ACTIVE_STATES`, the dock's `PLAYING` and `HOLDING`, the strip's bare
 * `state === 'playing'`, the sheet's own list and Music Assistant's boolean —
 * and they disagreed, which is why a wall could print "5 playing" beside a
 * two-room dock. The differences were real, so the answer here is a *phase*
 * rather than a boolean: each surface names the phases it wants, and
 * `LEGACY_PHASES` records which predicate stood for which set so a consumer
 * switching over can see what it is signing up to.
 *
 * Batch 1a switched every "what is playing" consumer onto this file, one
 * commit at a time, and deleted each incumbent as its last caller left: the
 * tile's `MEDIA_ACTIVE_STATES`, the sheet's `PLAYING_STATES`, the dock's
 * `PLAYING`, `HOLDING` and its own copy of `isMusic`, `widgets/media.js`'s
 * `speakersIn` and `pages/music.js`'s `boardPlayers`. Two pure moves
 * (`groupOf`, `matchMusicPlayer`) rode along so this is the only definition
 * rather than a seventh one.
 *
 * It imports `friendlyName` and nothing else: a module that answers "what is
 * playing" must not reach up into a widget, a detail sheet or a page.
 */

import { friendlyName } from './format.js';

/** The five phases every surface may ask about. Frozen, so a typo is a crash. */
export const PHASES = Object.freeze(['playing', 'paused', 'idle', 'off', 'unavailable']);

/**
 * playerPhase(state) -> 'playing'|'paused'|'idle'|'off'|'unavailable'
 *   missing state, null, 'unavailable'   -> 'unavailable'
 *   'off' | 'standby'                    -> 'off'
 *   'playing' | 'buffering'              -> 'playing'
 *   'paused'                             -> 'paused'
 *   anything else ('idle','on','unknown')-> 'idle'
 *
 * `buffering` is playing: a speaker that has been asked for a track and is
 * fetching it is not idle, and a transport that grays out for the second it
 * spends buffering is the flicker nobody can explain. `standby` is off: it is
 * what a television says when it is off.
 */
export function playerPhase(state) {
  const value = state?.state;
  if (typeof value !== 'string' || !value || value === 'unavailable') return 'unavailable';
  if (value === 'off' || value === 'standby') return 'off';
  if (value === 'playing' || value === 'buffering') return 'playing';
  if (value === 'paused') return 'paused';
  return 'idle';
}

/**
 * The phases each legacy predicate stood for, so a consumer switching in a
 * later batch can see what it is signing up to. Frozen; the parity block in
 * playing.test.js checks every entry against the live code it names.
 */
export const LEGACY_PHASES = Object.freeze({
  /* `MEDIA_ACTIVE_STATES`, a Set of ['playing','paused','buffering'] that
   * lived at widgets/favorites.js:35 and drove the tile's active face
   * (widgets/media.js) and the media-center's chip row. Deleted by batch 1a
   * commit 1; both callers now ask for these two phases by name. */
  mediaActive: Object.freeze(['playing', 'paused']),
  /* `PLAYING`, a Set of ['playing','buffering'] that lived at
   * runtime/nowplaying.js:30 and drove the dock's ticker, its live progress
   * and its fallback. Deleted by batch 1a commit 1. */
  dockPlaying: Object.freeze(['playing']),
  /* `HOLDING`, a Set of ['playing','buffering','paused'] that lived at
   * runtime/nowplaying.js:41 and answered `dock_while_paused`. Deleted by
   * batch 1a commit 1; its four-paragraph reason moved onto `chooseActive`'s
   * `includePaused` option, where it still applies. */
  dockHolding: Object.freeze(['playing', 'paused']),
  /* A strict `state === 'playing'`, which EXCLUDES buffering, written out at
   * six sites: widgets/status.js:94 and :560, detail/media.js:292, :293,
   * :294, :305 and :396, detail/controls.js:472, detail/entity.js:189 (via
   * the sheet it opens) and pages/music.js:1338. playerPhase folds buffering
   * into 'playing', so switching them was a deliberate widening. Batch 1a
   * commit 1 made it; it is recorded as a difference in playing.test.js and
   * asserted at each consumer rather than discovered on the glass. */
  strictPlaying: Object.freeze(['playing']),
});

/**
 * Is this player one of Homeframe's own wall screens playing video on itself
 * (the integration's screen player, custom_components/homeframe/media_player.py)?
 * It is `tv`-class, so music surfaces skip it; the phone's mini player offers it.
 */
export function isWallScreen(state) {
  return typeof state?.attributes?.homeframe_screen === 'string';
}

const VIDEO_CONTENT = ['video', 'movie', 'tvshow', 'episode', 'channel'];

/**
 * Is this player playing *music*, as opposed to a television?
 *
 * The body of runtime/nowplaying.js:84-93, verbatim — a `tv` device class; a
 * source of TV / home theater / HDMI; an `app_id` of tv; a hometheater
 * content id; a video content type — plus one hook: when the state carries no
 * `device_class` at all and the registry row for this entity declares one of
 * `tv`, it is a television. `media_player.shield_android_tv` is the case: no
 * device_class on the state, unambiguously a television.
 *
 * The panel's registry carries only `{area_id, area_name}` today
 * (backend/homeframe/api/panel_ws.py:175-187), so the hook is inert on every
 * live board; the test pins both branches so it does not rot before the
 * backend grows the field.
 *
 * The registry arrives in an options bag rather than as a positional argument
 * because it is keyed by entity id and is useless without one, and because
 * `speakersFor` already takes `{ registry }` — one shape for the same fact.
 *
 * @param {object} state
 * @param {{registry?: object|null, entityId?: string|null}} [options]
 */
export function isMusic(state, { registry = null, entityId = null } = {}) {
  const attributes = state?.attributes ?? {};
  if (attributes.device_class === 'tv') return false;
  if (attributes.device_class === undefined && registry && entityId) {
    const row = registry[entityId];
    if ((row?.device_class ?? row?.original_device_class) === 'tv') return false;
  }
  const source = String(attributes.source ?? '').toLowerCase();
  if (source === 'tv' || source.includes('home theater') || source.includes('hdmi')) return false;
  if (String(attributes.app_id ?? '').toLowerCase() === 'tv') return false;
  if (String(attributes.media_content_id ?? '').toLowerCase().includes('hometheater')) return false;
  const kind = String(attributes.media_content_type ?? '').toLowerCase();
  return !VIDEO_CONTENT.includes(kind);
}

/**
 * The players a board is about, as Home Assistant entity ids.
 *
 * pages/music.js:114-118's `boardPlayers`, verbatim: `media_players ??
 * dock_players` (the name it was born with; the server aliases them, and both
 * stored boards and the admin's drafts reach the client), filtered to strings
 * in the media_player domain, else [].
 *
 * NOT `speakersIn` (widgets/media.js), which was every media_player the panel
 * was subscribed to — the whole house, because CHROME_DOMAINS at
 * backend/homeframe/api/panel_ws.py:66 subscribes them all. That function
 * reaching the sheet was the "1 of 9"; batch 1a commit 3 deleted it, along
 * with the three inline re-spellings of it in runtime/index.js,
 * detail/entity.js and the tile.
 */
/** A board scoped to these players, for a face that reads `scopeOf` (the window's
 *  music sheet hosts pages/music.js for one room's speakers). */
export function scopedBoard(players) {
  return { media_players: [...players] };
}

export function scopeOf(board) {
  const list = board?.media_players ?? board?.dock_players ?? [];
  if (!Array.isArray(list)) return [];
  return list.filter((id) => typeof id === 'string' && id.startsWith('media_player.'));
}

/**
 * Who is playing this, according to the player itself.
 *
 * Moved from detail/media.js:59-63, unchanged. `group_members` is
 * authoritative and includes the leader. Falling back to "just this one"
 * matters for players that group without reporting it — the alternative is a
 * rooms list that claims nothing is playing anywhere while music is audibly
 * coming out of the kitchen.
 */
export function groupOf(state, entityId) {
  const members = state?.attributes?.group_members;
  if (Array.isArray(members) && members.length) return members;
  return [entityId];
}

/**
 * speakersFor(player, board, states, { registry = null, house = true }) -> string[]
 *
 *   1. the subject first, always — even a television, because the sheet you
 *      opened from the TV tile is about the TV;
 *   2. then the subject's other group members, in group_members order;
 *   3. then the board's scope, in the order the board authored it;
 *   4. then the rest of the house's music speakers, sorted by entity id.
 *
 * Steps 2-4 drop: an id with no state in `states` (nothing to draw), an id
 * `isMusic` rejects (a television is never listed unless it IS the subject),
 * and an id already emitted — which is the de-duplication, since a Sonos
 * reports itself in its own `group_members` and used to be listed twice.
 * `{ house: false }` stops after step 3: that is what the strip and the bar
 * want; the sheet takes the default. Deterministic — the same inputs give an
 * identical array, whatever order the `states` keys arrive in, because step 4
 * sorts and steps 1-3 read an authored order.
 */
export function speakersFor(player, board, states, { registry = null, house = true } = {}) {
  const seen = new Set();
  const rooms = [];
  const subject = typeof player === 'string' && player ? player : null;
  if (subject) {
    seen.add(subject);
    rooms.push(subject);
  }

  const take = (id) => {
    if (typeof id !== 'string' || !id || seen.has(id)) return;
    const state = states?.[id];
    if (!state) return;
    if (!isMusic(state, { registry, entityId: id })) return;
    seen.add(id);
    rooms.push(id);
  };

  if (subject) for (const member of groupOf(states?.[subject], subject)) take(member);
  for (const id of scopeOf(board)) take(id);
  if (!house) return rooms;

  for (const id of Object.keys(states ?? {}).filter((k) => k.startsWith('media_player.')).sort()) {
    take(id);
  }
  return rooms;
}

/**
 * The set a count or a bulk action is about: every media_player in `states`
 * whose phase is 'playing', music only, optionally inside a scope. This is
 * what the strip's "N playing" chip counts and what "Pause all" acts on —
 * widgets/status.js:88-96 counts the whole house and includes televisions
 * today, which is how a board with a two-room dock printed five. Sorted by
 * entity id, so a caller may compare two calls directly.
 */
export function playingIn(states, { scope = null, registry = null, musicOnly = true } = {}) {
  const allowed = Array.isArray(scope) ? new Set(scope) : null;
  return Object.entries(states ?? {})
    .filter(([id, state]) => id.startsWith('media_player.')
      && (!allowed || allowed.has(id))
      && playerPhase(state) === 'playing'
      && (!musicOnly || isMusic(state, { registry, entityId: id })))
    .map(([id]) => id)
    .sort();
}

const normalise = (name) =>
  String(name ?? '').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();

/**
 * Device-type words an HA friendly name carries and a Music Assistant player
 * name drops: the live house calls the entity "Office Sonos" while MA calls
 * the same speaker "Office". A *type* suffix is taxonomy, not identity —
 * stripping it is still deterministic, unlike prefix or fuzzy matching.
 */
const DEVICE_SUFFIX = /\s+(sonos|speaker|speakers|soundbar|sound bar|player|amp|receiver)$/;

/**
 * The Music Assistant player wearing this Home Assistant entity's name.
 *
 * Moved from widgets/favorites.js:86-99, unchanged. Three rungs, each exact
 * in its own alphabet: the raw name, the punctuation-blind name
 * ("Living-Room" ~ "Living room"), then the name with one trailing
 * device-type word removed ("Office Sonos" → "Office") — and the last rung
 * only answers when it lands on EXACTLY one player, because a guess that
 * starts music in the wrong room is worse than an error that names the
 * mismatch. Never prefix or fuzzy: "Office" quietly matching "Office 2" would
 * start music in a room nobody asked for. The `music_player` override remains
 * for the house whose names genuinely differ.
 */
export function matchMusicPlayer(players, name) {
  const wanted = normalise(name);
  if (!wanted) return null;
  const list = Array.isArray(players) ? players : [];
  const direct =
    list.find((player) => String(player?.name ?? '').toLowerCase() === String(name).toLowerCase())
    ?? list.find((player) => normalise(player?.name) === wanted);
  if (direct) return direct;

  const trimmed = wanted.replace(DEVICE_SUFFIX, '');
  if (trimmed === wanted) return null;
  const candidates = list.filter((player) => normalise(player?.name) === trimmed);
  return candidates.length === 1 ? candidates[0] : null;
}

/**
 * entityIndex(players, scope, states, { prefer = null })
 *   -> { index: Map<maId, entityId>, missing: string[], collided: string[] }
 *
 * The bridge, built once. Music Assistant player ids are its own
 * (`player_id`, backend client.py:453), never entity ids, and there is no map
 * server-side — so the bridge is the friendly name, through
 * `matchMusicPlayer`: exact, then punctuation-blind, then one trailing device
 * word when it lands on EXACTLY one player. Board order; first claim wins; a
 * scope entry that matches nothing is reported in `missing` rather than
 * dropped, because a guess that starts music in the wrong room is worse than
 * an error. This is pages/music.js:145-182 `partitionPlayers`' bridge with the
 * presentation left behind; music.js re-expresses itself over it in batch 1d.
 *
 * **Every scope entry comes out somewhere.** `missing` is "matched no
 * player"; `collided` is "matched one another entry had already claimed",
 * which is a naming collision rather than a second speaker and is the case a
 * caller most needs told about. `partitionPlayers` drops that entry silently
 * — the two buckets are separate here so batch 1d can keep its `missing`
 * exactly as it is and still account for the rest.
 *
 * **An empty scope is empty here.** `partitionPlayers` opens by treating no
 * configured players as "the whole house", which is right for a one-zone
 * house and is a PRESENTATION default — which players to offer when a board
 * declared none. It is not a fact about the bridge, so it stays with the
 * caller; batch 1d keeps that branch in the music face rather than inheriting
 * it from here.
 *
 * **`prefer` is the two-pass match, resolved here rather than in the caller.**
 * A caller that has an ordering preference — the music face's reachable
 * players, `orderPlayers(players)` — passes it as `prefer`, and each scope
 * entry is matched against it first and against the full list second. The
 * incident: a Sonos that has gone quiet reports `available: false`; matching
 * only the reachable list dropped it into `missing`, and the desk face
 * accused its own board of naming a speaker Music Assistant "does not have"
 * while the same speaker sat in the server's own list (pages/music.js:158-162,
 * pinned at music.test.js:999-1029). The room stays; whether it can be
 * reached right now is a different sentence. Resolving it in the module
 * rather than in the caller means a caller that forgets the second pass
 * cannot bring the regression back.
 */
export function entityIndex(players, scope, states, { prefer = null } = {}) {
  const list = Array.isArray(players) ? players : [];
  const first = Array.isArray(prefer) ? prefer : null;
  const index = new Map();
  const missing = [];
  const collided = [];
  const claimed = new Set();
  for (const entityId of Array.isArray(scope) ? scope : []) {
    if (typeof entityId !== 'string' || !entityId) continue;
    const name = friendlyName(states?.[entityId], {}, entityId);
    const player = matchMusicPlayer(first ?? list, name)
      ?? (first ? matchMusicPlayer(list, name) : null);
    if (!player) {
      missing.push(entityId);
      continue;
    }
    // First claim wins: a second board entry resolving to a player another
    // entry already took is a naming collision, not a second speaker. It is
    // reported rather than dropped — nothing a board authored may leave this
    // function unaccounted for.
    if (claimed.has(player.id)) {
      collided.push(entityId);
      continue;
    }
    claimed.add(player.id);
    index.set(player.id, entityId);
  }
  return { index, missing, collided };
}

/**
 * entityFor(maId, players, { scope = null, states = null }) -> string|null
 *
 * `players` is either the Map `entityIndex` returned (the two-argument call)
 * or the raw MA player array, in which case pass `{ scope, states }` so an
 * index can be built on the spot. Returns null rather than guessing.
 */
export function entityFor(maId, players, { scope = null, states = null } = {}) {
  if (players instanceof Map) return players.get(maId) ?? null;
  return entityIndex(players, scope, states).index.get(maId) ?? null;
}
