/**
 * The admin's preview levers on a board's URL, besides `?phase=` (boot-theme.js):
 *
 *   ?morning=1            show the morning brief whatever the hour
 *   ?person=person.alex   whose brief (the server honors it only for an admin)
 *   ?draft=1              the board's unpublished draft, for this tab only (the
 *                         server honors it only for an admin's session)
 *   ?theme=<id>           wear that theme instead of the one the server resolved
 *                         (the admin's theme gallery); `?theme=draft` waits for an
 *                         unsaved theme from the admin page that framed it
 *                         (runtime/preview-theme.js)
 *   ?device=wall|tv|phone the device class the theme adapts to, with ?theme
 *   ?rest=1               show the resting face, with ?theme
 *   ?arrange=draft        with ?draft=1: Arrange mode's unsaved arrangement, posted by
 *                         the board editor that framed it (runtime/preview-arrange.js)
 *   ?as=kid|guest|simple|panel:<id>   Preview as (docs/PERMISSIONS.md): the board
 *                         as that profile or screen may use it (an admin's session only)
 *
 * The morning brief's editor draws the brief in a device frame with them at
 * 2pm. Like the phase pin they are honored ONLY on a load with no `?token=`:
 * a token means this document is a wall, and a wall must never be pinned to
 * the morning, or to somebody's brief, by a URL parameter.
 */

const THEME_ID = /^[a-z0-9][a-z0-9-]{0,47}$/;
const DEVICES = ['wall', 'tv', 'phone'];
const AS = /^(kid|guest|simple|visitors|(panel|tv):[a-z0-9][a-z0-9_-]{0,63})$/;

export function previewPins(search = typeof window !== 'undefined' ? window.location.search : '') {
  const params = new URLSearchParams(search);
  if (params.get('token')) return { morning: false, person: null, draft: false, theme: null, device: null, rest: false, as: null, arrange: false };
  const person = params.get('person');
  const theme = params.get('theme');
  const device = params.get('device');
  const themed = Boolean(theme && THEME_ID.test(theme));
  return {
    morning: params.get('morning') === '1',
    draft: params.get('draft') === '1',
    person: person && /^person\.[a-z0-9_]+$/.test(person) ? person : null,
    theme: themed ? theme : null,
    device: themed && DEVICES.includes(device) ? device : null,
    rest: themed && params.get('rest') === '1',
    as: AS.test(params.get('as') ?? '') ? params.get('as') : null,
    // Arrange mode's live preview (runtime/preview-arrange.js), on a draft load only.
    arrange: params.get('draft') === '1' && params.get('arrange') === 'draft',
  };
}
