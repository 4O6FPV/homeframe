/**
 * Who's looking, for one screen (backend rules/looking.py): the Frigate
 * camera whose recognized faces count as "at this screen", how sure Frigate
 * must be, and how often one person is greeted. A recognized household member
 * wakes the screen, is greeted ("Hello Alex"), and is its viewer for ten
 * minutes — board rules naming them apply, and Home Assistant reads
 * `sensor.<screen>_viewer`.
 *
 * A wall screen that reports a camera of its own (a Pi or PC with Homeframe's
 * agent) can use that instead of a Frigate camera: **This screen's camera**,
 * off until it is ticked, and not offered where there is no camera
 * (backend panels/looking_camera.py).
 */

import { useEffect, useState } from 'react';

import { formatLocale, t } from '../../src/core/i18n.js';
import { api } from '../api';
import type { LastLook, LookingPolicy, PanelInfo } from '../api';
import { Button, Input, Status } from './ui/ad';
import { useAction } from './action';

const DEFAULTS: LookingPolicy = { enabled: false, face_camera: null, min_score: 0.85, cooldown_minutes: 10, own_camera: false };
/** What the screen's camera watch says that an admin can do something about. */
const STATES = ['watching', 'dark', 'no_camera', 'busy', 'no_tools', 'failed', 'house_camera'];
/** How a still can have gone (backend panels/looking_camera.py `_note`). */
const OUTCOMES = ['no_face', 'unknown_face', 'low_score', 'not_household', 'greeted', 'seen', 'unavailable'];

/** How often the last still is asked for again while its line is in view. */
const LAST_LOOK_MS = 5000;

/** The last still, in a sentence: when, and why somebody was or was not greeted. */
function lastLookLine(last: LastLook | null | undefined): string | null {
  if (!last || !OUTCOMES.includes(last.outcome)) return null;
  const at = new Date(last.at);
  if (Number.isNaN(at.getTime())) return null;
  const percent = (value: number | null) => Math.round((value ?? 0) * 100);
  return t(`admin.looking.last.${last.outcome}`, {
    time: at.toLocaleTimeString(formatLocale(), { timeStyle: 'short' }),
    score: percent(last.score),
    needed: percent(last.needed),
    name: last.name ?? '',
  });
}

export function WhoIsLooking({ panel }: { panel: PanelInfo }) {
  const start = { ...DEFAULTS, ...(panel.looking ?? {}) };
  const [enabled, setEnabled] = useState(start.enabled);
  const [camera, setCamera] = useState(start.face_camera ?? '');
  const [score, setScore] = useState(String(start.min_score));
  const [cooldown, setCooldown] = useState(String(start.cooldown_minutes));
  const [ownCamera, setOwnCamera] = useState(Boolean(start.own_camera));
  // Offered only where the screen says it has a camera; one already on stays
  // in view (the camera unplugged), so it can be turned off.
  const offerOwn = Boolean(panel.has_camera) || Boolean(start.own_camera);
  const watching = start.enabled && start.own_camera && STATES.includes(panel.looking_state ?? '')
    ? panel.looking_state : null;
  // Only while the screen's own camera is the one in use: an old look says nothing of today.
  const looksItself = start.enabled && Boolean(start.own_camera);
  // The page's panel is as old as the page: somebody stands at the screen to
  // see why there is no hello, so the last still is asked for again while
  // this is open. An answer that fails leaves the line as it was.
  const [fresh, setFresh] = useState<LastLook | null | undefined>(undefined);
  useEffect(() => {
    if (!looksItself) return undefined;
    let live = true;
    const load = () => {
      api.getPanel(panel.id).then((now) => { if (live) setFresh(now.last_look ?? null); }, () => undefined);
    };
    const timer = window.setInterval(load, LAST_LOOK_MS);
    return () => { live = false; window.clearInterval(timer); };
  }, [looksItself, panel.id]);
  const lastLook = looksItself ? lastLookLine(fresh === undefined ? panel.last_look : fresh) : null;
  const { status, run } = useAction();
  const cameraOk = camera === '' || /^[A-Za-z0-9_-]{1,64}$/.test(camera);
  const scoreOk = Number(score) >= 0.5 && Number(score) <= 1;
  const cooldownOk = Number.isInteger(Number(cooldown)) && Number(cooldown) >= 1 && Number(cooldown) <= 240;
  const ready = cameraOk && scoreOk && cooldownOk && !(enabled && !camera && !ownCamera);
  return (
    <section className="grid gap-xs" aria-label="Who's looking">
      <h3 className="m-0 text-sm">Who's looking</h3>
      <div className="hda-row flex-wrap items-end gap-sm">
        <label className="hda-field">
          <span className="hda-field__label">On</span>
          <input type="checkbox" checked={enabled} onChange={(event) => setEnabled(event.target.checked)} />
        </label>
        <label className="hda-field">
          <span className="hda-field__label">Face camera</span>
          <Input mono size="sm" value={camera} placeholder="frigate_camera" onChange={(event) => setCamera(event.target.value.trim())} />
          <span className="hda-field__hint">The Frigate camera that sees whoever is at this screen.</span>
        </label>
        {offerOwn && (
          <label className="hda-field">
            <span className="hda-field__label">{t('admin.looking.ownCamera')}</span>
            <input type="checkbox" checked={ownCamera} onChange={(event) => setOwnCamera(event.target.checked)} />
            <span className="hda-field__hint">{t('admin.looking.ownCamera.hint')}</span>
          </label>
        )}
        <label className="hda-field">
          <span className="hda-field__label">Min score</span>
          <Input size="sm" type="number" min={0.5} max={1} step={0.01} value={score} onChange={(event) => setScore(event.target.value)} />
        </label>
        <label className="hda-field">
          <span className="hda-field__label">Greet again after (min)</span>
          <Input size="sm" type="number" min={1} max={240} value={cooldown} onChange={(event) => setCooldown(event.target.value)} />
        </label>
        <Button
          size="tiny"
          variant="primary"
          aria-label="Save who's looking"
          disabled={!ready}
          title={enabled && !camera && !ownCamera ? 'Pick the camera first' : undefined}
          onClick={() =>
            run('Saving…', async () => {
              await api.updatePanel(panel.id, {
                looking: {
                  enabled,
                  face_camera: camera || null,
                  min_score: Number(score),
                  cooldown_minutes: Number(cooldown),
                  own_camera: ownCamera,
                },
              });
              if (enabled && ownCamera && !camera) return t('admin.looking.ownCamera.saved');
              return enabled ? `Faces on ${camera} greet people here.` : "Who's looking is off.";
            })}
        >
          Save
        </Button>
        <Status status={status} />
      </div>
      {watching && <p className="hda-field__hint m-0">{t(`admin.looking.state.${watching}`)}</p>}
      {lastLook && <p className="hda-field__hint m-0" role="status">{lastLook}</p>}
    </section>
  );
}
