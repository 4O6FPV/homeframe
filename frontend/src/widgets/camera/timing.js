/**
 * Camera — every clock the tile runs on, in one place: the still and event
 * cadences and the rungs that decide when waiting has become a fault.
 * `widgets/camera.js` re-exports the public ones.
 */

/** How often a capped (snapshot-mode) tile refreshes its still. */
export const SNAPSHOT_INTERVAL_MS = 10000;
/** How often the event strip refreshes. */
export const EVENTS_INTERVAL_MS = 30000;
/**
 * How many raw events the strip fetches. More than it can usually show,
 * deliberately: a talkative porch emits runs of `speech` that collapse into a
 * single chip, and the person or dog event worth showing is often behind
 * them. Five raw events could be five speech; ten survive the collapse.
 */
export const EVENTS_FETCH_LIMIT = 10;
/**
 * How long a camera may sit on its skeleton before the tile says "No picture".
 *
 * The wait state and the dead state must not share a face (§06: a bare em
 * dash "indistinguishable from still loading" is the banned pattern). The
 * first rung is a quiet "Connecting…" badge over the shimmering placeholder;
 * if no frame arrives inside this window the tile escalates to a real "No
 * picture" — assert the rung, per doctrine, rather than letting a dead camera
 * impersonate a slow one forever.
 */
export const NO_PICTURE_MS = 10000;
/**
 * How long a tile whose camera did not resolve waits before asking again.
 *
 * "Not showing the cameras" tracked backend deploys exactly: a tile that
 * mounted during the restart resolved nothing, put on "Camera not found", and
 * nothing ever asked again — the renderer reuses the element across reconnects
 * and page changes, so the tile stayed broken until a full page reload.
 * Widgets have no view of the socket (the ctx carries no connection, and
 * core/health.js reports the *house*, not the backend), so recovery is a
 * modest timer that stands down the moment a camera resolves.
 */
export const CAMERA_RETRY_MS = 15000;
/**
 * How long a registered tile waits to be told what it is before healing itself.
 *
 * MEASURED on the kitchen wall, the incident this exists for: Frigate was down
 * for an hour being upgraded, the bootstrap retry above finally resolved — and
 * landed on a resting panel. The tile registered, the manager computed IDLE,
 * which matched the state it had seeded the consumer with, and so it never
 * called back. Measured over CDP an hour after Frigate was fully healthy:
 * `data-stream-id` present, `data-stream-state` ABSENT, `hd-tile--broken`
 * absent (the camera itself resolved fine), badge "No picture", zero
 * `/api/frigate/snapshot` requests in forty seconds. Registered, and never
 * told. A full page reload fixed it completely, and nothing else could.
 *
 * `core/streams.js` no longer seeds a state, so that swallow cannot happen
 * again — but "the tile was handed to the manager and never heard back" is a
 * shape with more than one cause (a manager that threw mid-registration, a
 * registration that never took), and every one of them is invisible and
 * permanent. So the tile also watches for it: if no mode has landed by now, it
 * asks the manager what it thinks this tile is and applies that.
 *
 * Long enough that a slow arrival is never mistaken for a fault, short enough
 * that a wall recovers within a glance. It is not a poll: it is armed once per
 * registration and disarmed by the first mode that lands, so a tile the manager
 * is driving — including a legitimately IDLE one, which HAS a mode — carries no
 * timer at all.
 */
export const STREAM_HEAL_MS = 20000;
/**
 * Consecutive still failures before the tile stops pretending.
 *
 * Keeping the last frame through a failed refresh is right for a blip — a
 * stale picture beats a black rectangle — but "keep the last frame" with no
 * escalation meant a feed that died after its first frame froze silently
 * forever: the "No picture" rung only existed before the first frame. Four
 * misses is about a minute at the tile cadence, long enough to forgive a
 * Frigate restart and short enough that a frozen driveway gets named.
 */
export const NO_PICTURE_FAILURES = 4;
