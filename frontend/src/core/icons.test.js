/**
 * Icon resolution — specifically where "the state lives in the glyph" was
 * failing because two different objects shared one.
 *
 * The desk Sonos wore the TV's screen: the media_player domain mapped every
 * player to the same glyph, and a speaker and a television are not the same
 * thing to a glance from across a room. `device_class` is HA's own answer and
 * it is checked before the domain, matching the resolver's stated precedence.
 */

import { describe, expect, it } from 'vitest';

import { ICONS, iconForEntity } from './icons.js';

const player = (device_class) => ({
  entity_id: 'media_player.office',
  state: 'idle',
  attributes: device_class ? { device_class } : {},
});

describe('media players wear their own glyph', () => {
  it('a speaker is a speaker, not a television', () => {
    expect(iconForEntity('media_player.office_sonos', player('speaker'))).toBe(ICONS.speaker);
  });

  it('a receiver drives speakers, so it wears the cabinet too', () => {
    expect(iconForEntity('media_player.living_room_avr', player('receiver'))).toBe(ICONS.speaker);
  });

  it('a tv keeps the screen', () => {
    expect(iconForEntity('media_player.office_tv', player('tv'))).toBe(ICONS.mediaPlayer);
  });

  it('no device_class falls back to the domain glyph, as before', () => {
    expect(iconForEntity('media_player.mystery', player())).toBe(ICONS.mediaPlayer);
  });

  it('explicit config still outranks the device_class', () => {
    expect(iconForEntity('media_player.office_sonos', player('speaker'), { icon: 'play' })).toBe(
      ICONS.play,
    );
  });
});

describe('the outline glyph language (v2)', () => {
  it('every glyph in the set is a stroke drawing — one language, no mixing', () => {
    // The artifact's icons are line drawings (stroke 1.8, fill none). A
    // filled MDI silhouette slipping back in would sit beside the outlines
    // as visibly foreign — the exact "reads as different software" failure
    // the v2 sweep removed.
    for (const [name, glyph] of Object.entries(ICONS)) {
      expect(glyph, `${name} is not a stroke glyph`).toMatchObject({ stroke: true });
      expect(typeof glyph.d, `${name} has no path data`).toBe('string');
      expect(glyph.d.length, `${name} is empty`).toBeGreaterThan(10);
    }
  });

  it('state pairs stay distinct drawings, not shared geometry', () => {
    // The icon carries the state (locked/unlocked, on/off, open/closed) — a
    // pair collapsing to one path would silently erase a state signal.
    expect(ICONS.lock.d).not.toBe(ICONS.lockOpen.d);
    expect(ICONS.switch.d).not.toBe(ICONS.switchOff.d);
    expect(ICONS.door.d).not.toBe(ICONS.doorOpen.d);
    expect(ICONS.garage.d).not.toBe(ICONS.garageOpen.d);
    expect(ICONS.play.d).not.toBe(ICONS.pause.d);
    expect(ICONS.volumeHigh.d).not.toBe(ICONS.volumeOff.d);
  });
});
