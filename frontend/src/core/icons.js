/**
 * Icon set — the v2 artifact's outline glyph language.
 *
 * Every glyph is a hand-drawn line drawing: `{ d, stroke: true }` rendered by
 * `core/dom.js` at fill:none, stroke-width 1.8, round caps and joins, in a
 * 24-unit viewBox (tile_anatomy.icon.treatment: "full-hue 24px stroke glyph
 * (stroke-width 1.8, fill none)"). This replaced the filled MDI silhouettes —
 * the audit named the solid glyphs "the single most pervasive visual
 * difference from the approved artifact". The names are stable: everything
 * that resolved before resolves now, only the drawing style changed.
 *
 * Drawn by hand rather than pulled from an icon library for the same reason
 * the MDI paths were inlined: the whole runtime has a 300 KB budget (NFR-2),
 * and only what widgets actually use ships. Conventions: geometry lives
 * roughly inside 3..21; dots are zero-length segments ("h.01"), which round
 * caps paint as points.
 *
 * Icons are chosen by `device_class` first, then domain, matching how HA
 * itself picks them — so a `binary_sensor` with `device_class: door` gets a
 * door, not a generic dot (FR-HA-5: "device_class icons").
 */

/** A stroked glyph — the only value shape in the set. */
const s = (d) => ({ d, stroke: true });
// A stroke that points along the reading direction (back, forward, the next
// one): mirrored right to left (core/dom.js icon, css/rtl.css). Play, next
// and previous track are not among them: a track's transport runs left to
// right in every language.
const m = (d) => ({ d, stroke: true, flip: true });

export const ICONS = {
  // domains
  // The house — the vacuum's "Dock" and anything else that means "go home".
  home: s('M4 11.2 12 4l8 7.2M6.2 9.6V20h11.6V9.6'),
  light: s('M12 3.5a5.8 5.8 0 0 0-3.9 10.1c.7.65 1.2 1.5 1.2 2.4v1.5h5.4V16c0-.9.5-1.75 1.2-2.4A5.8 5.8 0 0 0 12 3.5ZM10 20.5h4'),
  switch: s('M7 7.5h10a4.5 4.5 0 0 1 0 9H7a4.5 4.5 0 0 1 0-9ZM17 9.5a2.5 2.5 0 1 1 0 5a2.5 2.5 0 0 1 0-5Z'),
  switchOff: s('M7 7.5h10a4.5 4.5 0 0 1 0 9H7a4.5 4.5 0 0 1 0-9ZM7 9.5a2.5 2.5 0 1 1 0 5a2.5 2.5 0 0 1 0-5Z'),
  sensor: s('M12 3.5a2.2 2.2 0 0 1 2.2 2.2v7.2a4.2 4.2 0 1 1-4.4 0V5.7A2.2 2.2 0 0 1 12 3.5ZM12 9.2v6.3'),
  button: s('M12 3.7a8.3 8.3 0 1 0 0 16.6a8.3 8.3 0 0 0 0-16.6ZM12 7.5V13'),
  cover: s('M4.5 4.5h15v15h-15ZM4.5 9h15M4.5 13.5h15'),
  climate: s('M12 3.5a2.2 2.2 0 0 1 2.2 2.2v7.2a4.2 4.2 0 1 1-4.4 0V5.7A2.2 2.2 0 0 1 12 3.5ZM12 9.2v6.3'),
  mediaPlayer: s('M3.2 6.2h17.6v11H3.2ZM9 20.4h6'),
  camera: s('M3.5 7.5h3.6l1.8-2.2h6.2l1.8 2.2h3.6v11h-17ZM12 10a3.3 3.3 0 1 0 0 6.6a3.3 3.3 0 0 0 0-6.6Z'),
  lock: s('M6.5 10.8h11a.7.7 0 0 1 .7.7v8a.7.7 0 0 1-.7.7h-11a.7.7 0 0 1-.7-.7v-8a.7.7 0 0 1 .7-.7ZM8.8 10.8V7.6a3.2 3.2 0 0 1 6.4 0v3.2M12 14.4v2.4'),
  lockOpen: s('M6.5 10.8h11a.7.7 0 0 1 .7.7v8a.7.7 0 0 1-.7.7h-11a.7.7 0 0 1-.7-.7v-8a.7.7 0 0 1 .7-.7ZM8.8 10.8V7.4a3.2 3.2 0 0 1 6.2-1.1M12 14.4v2.4'),
  // Climate modes, kept beside the other device icons so a widget never has
  // to reach outside this module for a glyph.
  lightbulbOff: s('M12 3.5a5.8 5.8 0 0 1 3.9 10.1c-.7.65-1.2 1.5-1.2 2.4v1.5H9.3V16c0-.9-.5-1.75-1.2-2.4A5.8 5.8 0 0 1 12 3.5ZM10 20.5h4M4.5 4.5l15 15'),
  powerOff: s('M12 3.4v8.2M7.3 6.2a6.9 6.9 0 1 0 9.4 0M4.6 20h14.8'),
  fire: s('M12 3.6c2.7 2.7 5.4 5.9 5.4 9.3a5.4 5.4 0 0 1-10.8 0c0-1.5.55-3 1.5-4.4.6 1 1.4 1.7 2.4 2C10.1 8 10.7 5.7 12 3.6Z'),
  snowflake: s('M12 3v18M4.2 7.5l15.6 9M4.2 16.5l15.6-9'),
  autorenew: s('M6.4 8.9A6.6 6.6 0 0 1 17 6.5M17 3.4v3.1h-3.1M17.6 15.1A6.6 6.6 0 0 1 7 17.5M7 20.6v-3.1h3.1'),
  waterPercent: s('M12 3.8S6.8 9.9 6.8 13.9a5.2 5.2 0 0 0 10.4 0C17.2 9.9 12 3.8 12 3.8ZM9.7 16.2l4.6-4.6M9.9 11.7h.01M14.1 16.3h.01'),
  fan: s('M12 10.6a1.4 1.4 0 1 0 0 2.8a1.4 1.4 0 0 0 0-2.8ZM12.7 10.8C13.4 8 15 6.2 16.8 6.9c2.1.8 1.2 3.8-2.1 4.4M10.9 12.6c-2.8.7-4.6 2.3-3.9 4.1.8 2.1 3.8 1.2 4.4-2.1M12.6 13.4c2.2 1.9 2.9 4.2 1.4 5.4-1.8 1.4-3.9-1-2.5-4.1'),
  person: s('M12 4.6a3.4 3.4 0 1 0 0 6.8a3.4 3.4 0 0 0 0-6.8ZM5.4 19.8c.8-3.4 3.4-5.2 6.6-5.2s5.8 1.8 6.6 5.2'),
  scene: s('M4.5 4.5h15v12h-15ZM7 20h10'),
  script: s('M7 3.6h6.8l4.8 4.8V19.6a.8.8 0 0 1-.8.8H7a.8.8 0 0 1-.8-.8V4.4a.8.8 0 0 1 .8-.8ZM13.5 3.9v4.8h4.8'),
  automation: s('M12 8.6a3.4 3.4 0 1 0 0 6.8a3.4 3.4 0 0 0 0-6.8ZM12 3.6v2.2M12 18.2v2.2M3.6 12h2.2M18.2 12h2.2M6 6l1.55 1.55M16.45 16.45 18 18M18 6l-1.55 1.55M7.55 16.45 6 18'),
  calendar: s('M4.4 6.4h15.2a.8.8 0 0 1 .8.8V19a.8.8 0 0 1-.8.8H4.4a.8.8 0 0 1-.8-.8V7.2a.8.8 0 0 1 .8-.8ZM8 4v4M16 4v4M3.6 10.6h16.8'),
  weather: s('M7.2 18.2h10.6a3.6 3.6 0 0 0 .6-7.15A6 6 0 0 0 6.9 9.6a4.3 4.3 0 0 0 .3 8.6Z'),
  vacuum: s('M12 3.6a8.4 8.4 0 1 0 0 16.8a8.4 8.4 0 0 0 0-16.8ZM12 8.4a3.6 3.6 0 1 0 0 7.2a3.6 3.6 0 0 0 0-7.2ZM12 12h.01'),
  timer: s('M9.6 2.9h4.8M12 6a7 7 0 1 0 .01 0M12 9.4V13l2.5 1.6'),

  // device_class specific (FR-HA-5: device_class icons)
  door: s('M6.4 20V5a.9.9 0 0 1 .9-.9h9.4a.9.9 0 0 1 .9.9v15M3.8 20h16.4M14.2 12h.01'),
  doorOpen: s('M14 20h6.2M14 5h4.6a.8.8 0 0 1 .8.8V20M14 5 7 6.5v11.3l7 2.2ZM11.6 11.8v1.6'),
  window: s('M4.6 4.6h14.8v14.8H4.6ZM12 4.6v14.8M4.6 12h14.8'),
  motion: s('M12 10.6a1.4 1.4 0 1 0 0 2.8a1.4 1.4 0 0 0 0-2.8ZM8.6 8.6a4.8 4.8 0 0 0 0 6.8M15.4 8.6a4.8 4.8 0 0 1 0 6.8M6 6a8.5 8.5 0 0 0 0 12M18 6a8.5 8.5 0 0 1 0 12'),
  temperature: s('M12 3.5a2.2 2.2 0 0 1 2.2 2.2v7.2a4.2 4.2 0 1 1-4.4 0V5.7A2.2 2.2 0 0 1 12 3.5ZM12 9.2v6.3'),
  humidity: s('M12 3.8S6.8 9.9 6.8 13.9a5.2 5.2 0 0 0 10.4 0C17.2 9.9 12 3.8 12 3.8Z'),
  power: s('M9.2 3.6v4M14.8 3.6v4M6.8 7.6h10.4V10a5.2 5.2 0 0 1-10.4 0ZM12 15.2v5.2'),
  // The bolt — energy as a quantity, where `power` above is a mains plug.
  flash: s('M13.2 3 6.4 13.4h4.6L10.8 21l6.8-10.4h-4.6Z'),
  car: s('M4 16.8V12l1.9-4.4a1.8 1.8 0 0 1 1.7-1.1h8.8a1.8 1.8 0 0 1 1.7 1.1L20 12v4.8M4 12h16M6.6 15a1.9 1.9 0 1 0 0 3.8a1.9 1.9 0 0 0 0-3.8ZM17.4 15a1.9 1.9 0 1 0 0 3.8a1.9 1.9 0 0 0 0-3.8Z'),
  // The ring-and-bar standby symbol. `power` above is a mains plug, which is
  // the right glyph for a smart plug and the wrong one on a remote's button.
  powerStandby: s('M12 3.4v8.2M7.3 6.2a6.9 6.9 0 1 0 9.4 0'),
  battery: s('M9.4 3.6h5.2M8.2 6h7.6a.9.9 0 0 1 .9.9v13a.9.9 0 0 1-.9.9H8.2a.9.9 0 0 1-.9-.9v-13a.9.9 0 0 1 .9-.9Z'),
  garage: s('M3.8 20V9.2L12 4.4l8.2 4.8V20M7.4 12.2h9.2M7.4 15.4h9.2M7.4 18.6h9.2'),
  // The door raised: one slat at the top instead of three across the opening.
  garageOpen: s('M3.8 20V9.2L12 4.4l8.2 4.8V20M7.4 12.2h9.2'),
  presence: s('M12 5.4a3 3 0 1 0 0 6a3 3 0 0 0 0-6ZM6.8 19.5c.7-3 3-4.6 5.2-4.6s4.5 1.6 5.2 4.6M19.3 9a4.2 4.2 0 0 1 0 6M4.7 9a4.2 4.2 0 0 0 0 6'),

  // media transport
  play: s('M8.6 5.4v13.2L18.8 12Z'),
  search: s('M10.4 3.8a6.4 6.4 0 1 0 0 12.8a6.4 6.4 0 0 0 0-12.8ZM15.1 15.1l5.1 5.1'),
  // Voice search's button (core/voice-search.js).
  mic: s('M12 3.5a2.8 2.8 0 0 0-2.8 2.8v5.4a2.8 2.8 0 0 0 5.6 0V6.3A2.8 2.8 0 0 0 12 3.5ZM6.5 11.2a5.5 5.5 0 0 0 11 0M12 16.7v3.8M9 20.5h6'),
  music: s('M9 17.4V6.2l10-1.9v11M9 17.4a2.3 2.3 0 1 1-4.6 0a2.3 2.3 0 0 1 4.6 0ZM19 15.3a2.3 2.3 0 1 1-4.6 0a2.3 2.3 0 0 1 4.6 0Z'),
  // A film's audio tracks (pages/wall-watch/player.js): a waveform.
  audioTrack: s('M4.4 10v4M8.2 6.6v10.8M12 4v16M15.8 7.6v8.8M19.6 10v4'),
  pause: s('M9.1 5.4v13.2M14.9 5.4v13.2'),
  stop: s('M6.6 6.6h10.8v10.8H6.6Z'),
  next: s('M6 6.4 13.4 12 6 17.6ZM17.6 6v12'),
  previous: s('M18 6.4 10.6 12 18 17.6ZM6.4 6v12'),
  // Music mode's tabs on a phone: up next (the list with play), playlists (the list with a note).
  queue: s('M4 6.5h11M4 11.5h11M4 16.5h6.5M15 14v6.2l5-3.1Z'),
  playlists: s('M4 6.5h10.5M4 11.5h10.5M4 16.5h6.5M18.6 15.8V5.4l2.4.6M18.6 15.8a2.2 2.2 0 1 1-4.4 0a2.2 2.2 0 0 1 4.4 0Z'),
  // Music mode's transport: crossed arrows, a loop, and the loop with a 1.
  shuffle: s('M4 7h3.2c1.6 0 2.6.8 3.5 2.1l2.6 5.8c.9 1.3 1.9 2.1 3.5 2.1H20M17.5 14.5 20 17l-2.5 2.5M4 17h3.2c1.2 0 2-.5 2.7-1.3M14.1 8.3c.7-.8 1.5-1.3 2.7-1.3H20M17.5 4.5 20 7l-2.5 2.5'),
  repeat: s('M5 11V9.5A2.5 2.5 0 0 1 7.5 7H19M16.5 4.5 19 7l-2.5 2.5M19 13v1.5a2.5 2.5 0 0 1-2.5 2.5H5M7.5 19.5 5 17l2.5-2.5'),
  repeatOne: s('M5 11V9.5A2.5 2.5 0 0 1 7.5 7H19M16.5 4.5 19 7l-2.5 2.5M19 13v1.5a2.5 2.5 0 0 1-2.5 2.5H5M7.5 19.5 5 17l2.5-2.5M11.2 10.8l1.3-.8v4.5'),
  plus: s('M12 5v14M5 12h14'),
  // Up next, a row's handle: three lines, the grip a finger reorders by.
  grip: s('M6 9h12M6 12h12M6 15h12'),
  volumeHigh: s('M4 9.6v4.8h3.4L12 18.4V5.6L7.4 9.6ZM15.1 9.4a3.9 3.9 0 0 1 0 5.2M17.8 6.8a7.6 7.6 0 0 1 0 10.4'),
  volumeOff: s('M4 9.6v4.8h3.4L12 18.4V5.6L7.4 9.6ZM15.6 9.6l4.8 4.8M20.4 9.6l-4.8 4.8'),

  // ui
  chevronUp: s('M6.6 14.6 12 9.2l5.4 5.4'),
  chevronDown: s('M6.6 9.4 12 14.8l5.4-5.4'),
  chevronLeft: m('M14.6 6.6 9.2 12l5.4 5.4'),
  chevronRight: m('M9.4 6.6 14.8 12l-5.4 5.4'),
  // A fork and a knife: the week's meals (pages/meals.js).
  food: s('M7 3.8v6.4M5 3.8v4.4a2 2 0 0 0 4 0V3.8M7 10.2v10M16.6 20.2V3.8c-2 .9-3.2 3.3-3.2 6.2v3.4h3.2'),
  close: s('M6.2 6.2l11.6 11.6M17.8 6.2 6.2 17.8'),
  alert: s('M12 4.2 3.2 19h17.6ZM12 10v4.2M12 16.6h.01'),
  helpCircle: s('M12 3.7a8.3 8.3 0 1 0 0 16.6a8.3 8.3 0 0 0 0-16.6ZM9.6 9.3a2.5 2.5 0 0 1 4.9.7c0 1.6-2.5 2-2.5 3.6M12 16.8h.01'),
  cloudOff: s('M7.2 18.2h10.6a3.6 3.6 0 0 0 .6-7.15A6 6 0 0 0 6.9 9.6a4.3 4.3 0 0 0 .3 8.6ZM4.4 4.4l15.2 15.2'),
  dotsVertical: s('M12 5.4h.01M12 12h.01M12 18.6h.01'),
  // The input and helper domains. Without these, `input_select`, `input_text`,
  // `input_datetime`, `todo`, `number` and `zone` all fell through to the
  // question mark — six tiles on one page each captioned "we don't know what
  // this is", which is a worse answer than a generic dot.
  list: s('M8.4 6h12M8.4 12h12M8.4 18h12M3.8 6h.01M3.8 12h.01M3.8 18h.01'),
  textBox: s('M4.6 4.6h14.8v14.8H4.6ZM8 9h8M8 12.5h8M8 16h5'),
  // How they slept (the morning brief): a crescent moon.
  sleep: s('M19.6 14.6A7.9 7.9 0 1 1 9.4 4.4a6.3 6.3 0 0 0 10.2 10.2Z'),
  // The guests' Wi-Fi card (pages/window-wifi.js).
  wifi: s('M3.6 9.4a12 12 0 0 1 16.8 0M6.4 12.4a8 8 0 0 1 11.2 0M9.2 15.4a4 4 0 0 1 5.6 0M12 18.6h.01'),
  phone: s('M6.6 3.8h2.6l1.3 3.7-1.9 1.3a10.6 10.6 0 0 0 6.6 6.6l1.3-1.9 3.7 1.3v2.6a1.9 1.9 0 0 1-2 1.9A15.6 15.6 0 0 1 4.7 5.8a1.9 1.9 0 0 1 1.9-2Z'),
  clockOutline: s('M12 3.7a8.3 8.3 0 1 0 0 16.6a8.3 8.3 0 0 0 0-16.6ZM12 7.6V12l3.2 2'),
  tune: s('M4 7.2h9M17 7.2h3M13 4.9v4.6M4 16.8h3M11 16.8h9M7 14.5v4.6'),
  chart: s('M4 20h16M7.2 20v-5.6M12 20V8.6M16.8 20v-8.4'),
  floorPlan: s('M4.4 4.4h15.2v15.2H4.4ZM10.8 4.4v6M4.4 12h6.4M10.8 12v3.6'),
  backspace: m('M8.2 5h11.4a.9.9 0 0 1 .9.9v12.2a.9.9 0 0 1-.9.9H8.2L2.9 12ZM11.6 9.6l4.8 4.8M16.4 9.6l-4.8 4.8'),
  keyboard: s('M3.4 6.6h17.2a.8.8 0 0 1 .8.8v9.2a.8.8 0 0 1-.8.8H3.4a.8.8 0 0 1-.8-.8V7.4a.8.8 0 0 1 .8-.8ZM6.4 9.8h.01M9.6 9.8h.01M12.8 9.8h.01M16 9.8h.01M18.6 9.8h.01M6.4 12.8h.01M9.6 12.8h.01M12.8 12.8h.01M16 12.8h.01M18.6 12.8h.01M8 15.6h8'),
  // A trip (the countdown on the glance): an aeroplane seen from above, nose up.
  airplane: s('M12 3.6c.9 0 1.6.8 1.6 1.8v5.4l6.8 3.9v1.9l-6.8-2.1v3.6l2 1.5v1.6L12 20.2l-3.6 1v-1.6l2-1.5v-3.6l-6.8 2.1v-1.9l6.8-3.9V5.4c0-1 .7-1.8 1.6-1.8Z'),
  mapMarker: s('M12 21c4-4.4 6.4-8 6.4-11a6.4 6.4 0 1 0-12.8 0c0 3 2.4 6.6 6.4 11ZM12 7.6a2.4 2.4 0 1 0 0 4.8a2.4 2.4 0 0 0 0-4.8Z'),
  codeBraces: s('M9 4.6c-1.8 0-1.4 2.6-1.7 4S5.5 10.6 4.8 12c.7 1.4 2.2 1.9 2.5 3.4s-.1 4 1.7 4M15 4.6c1.8 0 1.4 2.6 1.7 4s1.8 2 2.5 3.4c-.7 1.4-2.2 1.9-2.5 3.4s.1 4-1.7 4'),
  checkboxMarked: s('M4.6 4.6h14.8v14.8H4.6ZM8.2 12.3l2.7 2.7 5.3-5.3'),
  humidifier: s('M12 3.8S6.8 9.9 6.8 13.9a5.2 5.2 0 0 0 10.4 0C17.2 9.9 12 3.8 12 3.8ZM9.3 15.2c.9.8 1.8.8 2.7 0s1.8-.8 2.7 0'),
  shieldHome: s('M12 3.2 19.6 6v5.4c0 4.5-3 7.9-7.6 9.4-4.6-1.5-7.6-4.9-7.6-9.4V6ZM8.8 12.6 12 9.9l3.2 2.7M10.2 12.4v3.4h3.6v-3.4'),
  speaker: s('M7 3.6h10a.9.9 0 0 1 .9.9v15a.9.9 0 0 1-.9.9H7a.9.9 0 0 1-.9-.9v-15a.9.9 0 0 1 .9-.9ZM12 7h.01M12 11.6a3.1 3.1 0 1 0 0 6.2a3.1 3.1 0 0 0 0-6.2Z'),
};

/** device_class → icon, checked before the domain. */
const DEVICE_CLASS_ICONS = {
  door: ICONS.door,
  garage_door: ICONS.garage,
  garage: ICONS.garage,
  window: ICONS.window,
  motion: ICONS.motion,
  occupancy: ICONS.presence,
  presence: ICONS.presence,
  temperature: ICONS.temperature,
  humidity: ICONS.humidity,
  power: ICONS.power,
  energy: ICONS.power,
  battery: ICONS.battery,
  outlet: ICONS.switch,
  // media_player device classes. "The state lives in the glyph" fails when
  // two different objects share one: the desk Sonos wore the TV's screen
  // because the media_player domain mapped every player to it. HA's own
  // classes are tv / speaker / receiver — a receiver drives speakers, so it
  // wears the speaker cabinet, not the screen.
  tv: ICONS.mediaPlayer,
  speaker: ICONS.speaker,
  receiver: ICONS.speaker,
};

const DOMAIN_ICONS = {
  light: ICONS.light,
  switch: ICONS.switch,
  input_boolean: ICONS.switch,
  sensor: ICONS.sensor,
  binary_sensor: ICONS.sensor,
  button: ICONS.button,
  input_button: ICONS.button,
  scene: ICONS.scene,
  script: ICONS.script,
  automation: ICONS.automation,
  cover: ICONS.cover,
  climate: ICONS.climate,
  media_player: ICONS.mediaPlayer,
  camera: ICONS.camera,
  image: ICONS.camera,
  lock: ICONS.lock,
  fan: ICONS.fan,
  person: ICONS.person,
  device_tracker: ICONS.person,
  calendar: ICONS.calendar,
  weather: ICONS.weather,
  vacuum: ICONS.vacuum,
  timer: ICONS.timer,
  select: ICONS.list,
  input_select: ICONS.list,
  todo: ICONS.checkboxMarked,
  input_text: ICONS.textBox,
  text: ICONS.textBox,
  input_datetime: ICONS.clockOutline,
  datetime: ICONS.clockOutline,
  date: ICONS.clockOutline,
  time: ICONS.clockOutline,
  number: ICONS.tune,
  input_number: ICONS.tune,
  zone: ICONS.mapMarker,
  humidifier: ICONS.humidifier,
  water_heater: ICONS.climate,
  alarm_control_panel: ICONS.shieldHome,
  siren: ICONS.speaker,
  remote: ICONS.mediaPlayer,
  update: ICONS.autorenew,
  sun: ICONS.weather,
};

/**
 * Pick an icon for an entity, mirroring HA's own precedence:
 * explicit config → device_class → domain → generic.
 */
export function iconForEntity(entityId, state, config = {}) {
  if (config.icon && ICONS[config.icon]) return ICONS[config.icon];

  const deviceClass = state?.attributes?.device_class;
  if (deviceClass && DEVICE_CLASS_ICONS[deviceClass]) {
    // Doors, garages and locks have a meaningfully different open/closed
    // glyph — the icon carries the state, which is what makes an icon-first
    // card readable at all.
    if (deviceClass === 'door' && state?.state === 'on') return ICONS.doorOpen;
    if (deviceClass === 'garage' && ['open', 'opening', 'on'].includes(state?.state)) {
      return ICONS.garageOpen;
    }
    return DEVICE_CLASS_ICONS[deviceClass];
  }

  const domain = typeof entityId === 'string' && entityId.includes('.')
    ? entityId.split('.')[0]
    : '';
  if (domain === 'lock') return state?.state === 'unlocked' ? ICONS.lockOpen : ICONS.lock;
  if (domain === 'switch' && state?.state === 'off') return ICONS.switchOff;

  return DOMAIN_ICONS[domain] ?? ICONS.helpCircle;
}
