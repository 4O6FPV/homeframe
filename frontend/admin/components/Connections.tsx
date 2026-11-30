/**
 * Connections — the services Homeframe reads from and talks to (FR-HA-1, FR-HA-8).
 *
 * Three rules the whole screen follows:
 *
 *   - **Nothing is saved until it has been tested.** Every connection section
 *     tests first and reports what it found — an HA version, a camera count.
 *     "Saved" with no evidence is the state that has you debugging the panel
 *     when the problem is a typo in a hostname. Where a service has a test
 *     route of its own (Home Assistant), Save stays quiet until the address
 *     and token in the fields are the ones that just passed.
 *   - **Secrets go in and never come back.** A token or a password field is
 *     write-only: what is stored is shown as "configured", never as a value,
 *     because a settings page that renders your HA token is a settings page
 *     that leaks it to anyone who walks past the builder.
 *   - **Disconnecting is a first-class action.** Every service that can be
 *     configured can be forgotten from the same place, behind a confirm —
 *     forgetting Home Assistant takes every panel's live data with it.
 *
 * One `Section` per service, in the long-document voice: the heading, a state
 * chip in the head's action slot (live · configured but not connected · not
 * configured), a one-line hint, the address and its secret as a pair of
 * fields, then Test · Save · Forget. Feedback lands on the section's one
 * status line.
 *
 * Each service lives in its own module under `connections/`; the state chip,
 * the pending label, Forget and the keyed address+API-key form are shared in
 * `connections/shared`. This file is the entry every caller imports from.
 */

export { haFound, haProblem, HomeAssistant } from './connections/HomeAssistant';
export { CameraNames, Frigate, FrigateAndCameras } from './connections/Frigate';
export { Overseerr } from './connections/Overseerr';
export { Plex } from './connections/Plex';
export { Mealie } from './connections/Mealie';
export { MusicAssistant } from './connections/MusicAssistant';
export { WatchTargets } from './connections/WatchTargets';
export { Mqtt } from './connections/Mqtt';
export { Immich } from './connections/Immich';
export { ApiTokens } from './connections/ApiTokens';
export { HaHooks } from './connections/HaHooks';
