/**
 * Who's looking, for one screen (backend rules/looking.py): the Frigate
 * camera whose recognised faces count as "at this screen", how sure Frigate
 * must be, and how often one person is greeted. A recognised household member
 * wakes the screen, is greeted ("Hello Alex"), and is its viewer for ten
 * minutes — board rules naming them apply, and Home Assistant reads
 * `sensor.<screen>_viewer`.
 */

import { useState } from 'react';

import { api } from '../api';
import type { LookingPolicy, PanelInfo } from '../api';
import { Button, Input, Status } from './ui/ad';
import { useAction } from './action';

const DEFAULTS: LookingPolicy = { enabled: false, face_camera: null, min_score: 0.85, cooldown_minutes: 10 };

export function WhoIsLooking({ panel }: { panel: PanelInfo }) {
  const start = { ...DEFAULTS, ...(panel.looking ?? {}) };
  const [enabled, setEnabled] = useState(start.enabled);
  const [camera, setCamera] = useState(start.face_camera ?? '');
  const [score, setScore] = useState(String(start.min_score));
  const [cooldown, setCooldown] = useState(String(start.cooldown_minutes));
  const { status, run } = useAction();
  const cameraOk = camera === '' || /^[A-Za-z0-9_-]{1,64}$/.test(camera);
  const scoreOk = Number(score) >= 0.5 && Number(score) <= 1;
  const cooldownOk = Number.isInteger(Number(cooldown)) && Number(cooldown) >= 1 && Number(cooldown) <= 240;
  const ready = cameraOk && scoreOk && cooldownOk && !(enabled && !camera);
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
          title={enabled && !camera ? 'Pick the camera first' : undefined}
          onClick={() =>
            run('Saving…', async () => {
              await api.updatePanel(panel.id, {
                looking: {
                  enabled,
                  face_camera: camera || null,
                  min_score: Number(score),
                  cooldown_minutes: Number(cooldown),
                },
              });
              return enabled ? `Faces on ${camera} greet people here.` : "Who's looking is off.";
            })}
        >
          Save
        </Button>
        <Status status={status} />
      </div>
    </section>
  );
}
