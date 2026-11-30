/**
 * The media state ladder: every state a player can be in that changes what a
 * surface draws, as one named export each.
 *
 * Each export is `(entityId, overrides) -> [state, attributes]`, the pair
 * `MockHaProcess.setState` takes, so a spec seeds a rung with
 * `ha.setState(id, ...playingLongTitle(id))`. The census and dock.spec each
 * carried their own copy of "a playing Sonos"; this is the one, and it
 * carries the rungs neither of them rendered (no art, no duration, grouped,
 * muted, a TV playing audio, unavailable, a TV off behind a Harmony hub).
 *
 * `media_position_updated_at` is a literal relative to the pinned clock, not
 * `Date.now()`. The runtime's `liveProgressOf` advances the reported position
 * by the time since it was reported; a seed stamped with the machine's real
 * clock against a page pinned to 2026-01-15 only ever produced a stable fill
 * because the negative elapsed clamped to zero. A golden must not depend on
 * that accident, so the rung says when it was reported in the page's own
 * time: a few seconds before AFTERNOON, so the fill is `position / duration`
 * plus the seconds the page has been open.
 */
import { AFTERNOON } from './clock.mjs';

/** A 2×2 PNG: enough for a cover to load and paint, and nothing to look at. */
export const ART = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAFElEQVQIW2P8z8Dwn4GBgYGJAQQAHxYCAo9k1QcAAAAASUVORK5CYII=';

/* 62 characters: the census's title, long enough to starve every layout that
 * lets the title win. Its length is pinned below so nobody shortens it while
 * tidying. */
export const LONG_TITLE = 'Weird Fishes / Arpeggi (Live from the Basement, 2008 Remaster)';
if (LONG_TITLE.length !== 62) throw new Error(`LONG_TITLE is ${LONG_TITLE.length} characters, not 62`);

/** A Sonos: everything the dock, the tile and the sheet can ask for. */
export const SONOS_FEATURES = 4127295;

/** An ISO timestamp `secondsBefore` the pinned afternoon, in the page's own time. */
export const reportedAt = (secondsBefore = 5) =>
  new Date(new Date(AFTERNOON).getTime() - secondsBefore * 1000).toISOString();

/** `media_player.office_sonos` → "Office Sonos", the way the fixtures name things. */
export const prettyName = (entityId) =>
  entityId.split('.')[1].replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());

const speaker = (entityId) => ({
  friendly_name: prettyName(entityId),
  device_class: 'speaker',
  volume_level: 0.4,
  is_volume_muted: false,
  group_members: [entityId],
  supported_features: SONOS_FEATURES,
});

const track = (entityId) => ({
  ...speaker(entityId),
  media_title: 'Harvest Moon',
  media_artist: 'Neil Young',
  media_album_name: 'Harvest Moon',
  media_duration: 303,
  media_position: 95,
  media_position_updated_at: reportedAt(),
  media_content_type: 'music',
  media_content_id: 'x-sonos-spotify:spotify%3atrack%3a1',
  entity_picture: ART,
  shuffle: false,
  repeat: 'off',
});

/** Two more rooms to group with, never the one asked about. */
const partnersOf = (entityId) =>
  ['media_player.kitchen', 'media_player.living_room', 'media_player.bedroom']
    .filter((id) => id !== entityId);

/** Nothing playing: the rung the bar leaves on and the strip counts nothing for. */
export const idle = (entityId, overrides = {}) => ['idle', { ...speaker(entityId), ...overrides }];

/** Mid-track, short title, artwork: the ordinary case. */
export const playingShort = (entityId, overrides = {}) => ['playing', { ...track(entityId), ...overrides }];

/** The 62-character title, mid-track: what starves a progress line to a dot. */
export const playingLongTitle = (entityId, overrides = {}) => ['playing', {
  ...track(entityId),
  media_title: LONG_TITLE,
  media_artist: 'Radiohead',
  media_album_name: 'In Rainbows',
  media_duration: 318,
  media_position: 200,
  ...overrides,
}];

/** Playing with no artwork at all: the glyph has to hold the square. */
export const playingNoArt = (entityId, overrides = {}) => {
  const attributes = track(entityId);
  delete attributes.entity_picture;
  return ['playing', { ...attributes, ...overrides }];
};

/** A live stream: no duration, no position, so there is no progress to draw. */
export const playingNoDuration = (entityId, overrides = {}) => {
  const attributes = track(entityId);
  for (const key of ['media_duration', 'media_position', 'media_position_updated_at']) delete attributes[key];
  return ['playing', {
    ...attributes,
    media_title: 'BBC Radio 6 Music',
    media_artist: undefined,
    media_album_name: undefined,
    media_channel: 'BBC Radio 6 Music',
    media_content_type: 'music',
    media_content_id: 'x-sonosapi-radio:s24940?sid=254&flags=8224&sn=0',
    ...overrides,
  }];
};

/** Paused mid-track: the bar stays only where the board says `dock_while_paused`. */
export const paused = (entityId, overrides = {}) => ['paused', { ...track(entityId), ...overrides }];

/** This room and one other: the rooms chips read "A + B". */
export const grouped2 = (entityId, overrides = {}) => ['playing', {
  ...track(entityId),
  group_members: [entityId, partnersOf(entityId)[0]],
  ...overrides,
}];

/** This room and two more: "A + B +1 · 3 rooms", the longest string the bar holds. */
export const grouped3plus = (entityId, overrides = {}) => ['playing', {
  ...track(entityId),
  group_members: [entityId, ...partnersOf(entityId)],
  ...overrides,
}];

/** Muted, volume at zero: the slider's floor and the mute glyph. */
export const muted = (entityId, overrides = {}) => ['playing', {
  ...track(entityId),
  volume_level: 0,
  is_volume_muted: true,
  ...overrides,
}];

/**
 * Playing, but not music: a Sonos carrying the television's audio. The
 * picker must reject it (`isMusic`), so a board scoped to this speaker shows
 * no bar for it and the strip does not count it.
 */
export const tvAudio = (entityId, overrides = {}) => ['playing', {
  ...speaker(entityId),
  media_title: 'TV Audio',
  source: 'TV',
  media_content_type: 'music',
  media_content_id: 'x-sonos-htastream:RINCON_000E58F7C8B401400:spdif',
  volume_level: 0.3,
  ...overrides,
}];

/** Gone from the network: no controls should be offered for it. */
export const unavailable = (entityId, overrides = {}) => ['unavailable', {
  friendly_name: prettyName(entityId),
  device_class: 'speaker',
  ...overrides,
}];

/**
 * A television, off, whose power goes through a Harmony hub. The tile's
 * `power_entity` / `power_activity` live on the board (the desk fixture's
 * `d_tv` names `remote.office_harmony_hub` and "Watch PC 2"); this is the
 * TV's own state, with the feature bits of a set that can only be turned on
 * and off (384 = TURN_ON | TURN_OFF).
 */
export const tvOffWithHarmony = (entityId, overrides = {}) => ['off', {
  friendly_name: prettyName(entityId).replace(/ \d+$/, ''),
  device_class: 'tv',
  supported_features: 384,
  ...overrides,
}];

/** The hub itself, for a board that routes power through it. */
export const harmonyHub = (entityId = 'remote.office_harmony_hub', overrides = {}) => ['on', {
  friendly_name: prettyName(entityId),
  activity_list: ['Watch PC 2', 'Watch TV', 'PowerOff'],
  current_activity: 'PowerOff',
  supported_features: 1,
  ...overrides,
}];

/** Every rung, by name, for a spec that walks the ladder. */
export const LADDER = {
  idle, playingShort, playingLongTitle, playingNoArt, playingNoDuration, paused,
  grouped2, grouped3plus, muted, tvAudio, unavailable, tvOffWithHarmony,
};
