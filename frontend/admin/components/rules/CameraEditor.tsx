import type { ReactNode } from 'react';

import { Check, Field, FieldGroup, Input, Note, Segmented, Select } from '../ui/ad';
import type { CameraWatch } from '../../api';
import type { FrigateCamera } from '../../types';
import { EntityPicker } from '../EntityPicker';
import { CAMERA_LABELS, VERIFY_CHOICES } from './model';

/**
 * The camera rule's settings (rules/camera.py): someone at a camera, shown on
 * the screens of the rooms people are in.
 *
 * Laid out in the order the rule asks its questions — which cameras and what,
 * how sure, checked how, paused when, shown where — with the extras last and
 * empty, because an announcement through the house or a buzz on a phone is a
 * choice, not a default. No camera, entity or provider is ever filled in for
 * the author: each is picked from this house's own lists.
 */

function Group({ legend, hint, children }: { legend: string; hint?: string; children: ReactNode }) {
  return <FieldGroup legend={legend} hint={hint} className="border-t border-rule pt-md">{children}</FieldGroup>;
}

const score = (value: string, fallback: number) => {
  const number = Number(value);
  return Number.isFinite(number) && value !== '' ? Math.min(1, Math.max(0.3, number)) : fallback;
};

export function CameraEditor({
  watch,
  cameras,
  onChange,
}: {
  watch: CameraWatch;
  cameras: FrigateCamera[];
  onChange: (watch: CameraWatch) => void;
}) {
  const patch = (fields: Partial<CameraWatch>) => onChange({ ...watch, ...fields });
  const nameOf = (camera: string) => cameras.find((c) => c.name === camera)?.label ?? camera;
  // Frigate's list, plus any camera the rule names that Frigate no longer lists
  // (kept, so saving does not quietly drop it).
  const known = [...cameras.map((c) => c.name), ...watch.cameras.filter((c) => !cameras.some((k) => k.name === c))];
  const labels = [...CAMERA_LABELS, ...watch.labels
    .filter((l) => !CAMERA_LABELS.some((c) => c.value === l))
    .map((l) => ({ value: l, label: l }))];

  const toggle = (list: string[], item: string, on: boolean) =>
    on ? [...list.filter((x) => x !== item), item] : list.filter((x) => x !== item);

  const setCamera = (camera: string, on: boolean) => {
    const next = toggle(watch.cameras, camera, on);
    // A camera taken off the list takes its "show instead" with it.
    const pairs = Object.fromEntries(
      Object.entries(watch.show_instead).filter(([from]) => next.includes(from)),
    );
    patch({ cameras: next, show_instead: pairs });
  };

  const setShown = (camera: string, shown: string) => {
    const pairs = { ...watch.show_instead };
    if (!shown || shown === camera) delete pairs[camera];
    else pairs[camera] = shown;
    patch({ show_instead: pairs });
  };

  return (
    <>
      <Group legend="Cameras" hint="Which cameras, and what on them.">
        {known.length ? (
          <div className="grid gap-xs" role="group" aria-label="Camera list">
            {known.map((camera) => (
              <Check
                key={camera}
                checked={watch.cameras.includes(camera)}
                label={nameOf(camera)}
                onChange={(event) => setCamera(camera, event.target.checked)}
              />
            ))}
          </div>
        ) : (
          <Note>No cameras yet — connect Frigate under Connections and the camera list appears here.</Note>
        )}
        {!watch.cameras.length ? (
          <p className="hda-field__hint">Pick a camera, or this never shows anything.</p>
        ) : null}
        <div className="grid gap-xs" role="group" aria-label="What it watches for">
          <span className="hda-field__label">What it watches for</span>
          <div className="hda-row gap-sm">
            {labels.map((label) => (
              <Check
                key={label.value}
                checked={watch.labels.includes(label.value)}
                label={label.label}
                onChange={(event) => {
                  const next = toggle(watch.labels, label.value, event.target.checked);
                  if (next.length) patch({ labels: next });
                }}
              />
            ))}
          </div>
        </div>
        <div className="hda-fields hda-fields--pair items-end">
          <Field label="How sure Frigate must be" hint="0.3 to 1; Frigate's own score.">
            <Input
              type="number"
              min={0.3}
              max={1}
              step={0.05}
              value={watch.min_score}
              onChange={(event) => patch({ min_score: score(event.target.value, watch.min_score) })}
            />
          </Field>
          <Check
            checked={watch.require_zone}
            label="Only inside a zone — the path, not the street"
            onChange={(event) => patch({ require_zone: event.target.checked })}
          />
        </div>
      </Group>

      <Group legend="Checking" hint="Frigate sometimes sees a person in a dog or a chair.">
        <Segmented
          label="Verification"
          value={watch.verify}
          options={VERIFY_CHOICES}
          onChange={(verify) => patch({ verify })}
        />
        {watch.verify === 'ai' ? (
          <Field
            label="AI provider"
            hint="LLM Vision's provider in Home Assistant. If it does not answer, the stricter score decides."
          >
            <Input
              type="text"
              mono
              value={watch.ai_provider ?? ''}
              placeholder="The provider's id"
              onChange={(event) => patch({ ai_provider: event.target.value.trim() || null })}
            />
          </Field>
        ) : null}
        {watch.verify !== 'off' ? (
          <Field
            label="Stricter score"
            hint="Enough on its own; a person seen by a paired camera too also counts."
          >
            <Input
              type="number"
              min={0.3}
              max={1}
              step={0.05}
              value={watch.strict_score}
              onChange={(event) => patch({ strict_score: score(event.target.value, watch.strict_score) })}
            />
          </Field>
        ) : null}
        <Check
          checked={watch.skip_known_faces}
          label="Not for people who live here — when Frigate recognises their face"
          onChange={(event) => patch({ skip_known_faces: event.target.checked })}
        />
        {watch.skip_known_faces ? (
          <Field label="A face counts for" hint="Seconds after a paired camera recognised it.">
            <Input
              type="number"
              min={0}
              max={900}
              value={watch.face_window_seconds}
              onChange={(event) =>
                patch({ face_window_seconds: Math.min(900, Math.max(0, Number(event.target.value) || 0)) })
              }
            />
          </Field>
        ) : null}
      </Group>

      <Group legend="Showing" hint="On the TVs and walls of rooms someone is in, with a screen on.">
        {watch.cameras.length > 1 ? (
          <div className="grid gap-xs" role="group" aria-label="Show instead">
            <span className="hda-field__label">Cameras that act as one</span>
            <p className="hda-field__hint">
              Two cameras on one door: either can spot someone, and the screens show the one you pick.
            </p>
            {watch.cameras.map((camera) => (
              <Field key={camera} label={`${nameOf(camera)} shows`}>
                <Select
                  value={watch.show_instead[camera] ?? camera}
                  onChange={(event) => setShown(camera, event.target.value)}
                >
                  {watch.cameras.map((other) => (
                    <option key={other} value={other}>{other === camera ? 'itself' : nameOf(other)}</option>
                  ))}
                </Select>
              </Field>
            ))}
          </div>
        ) : null}
        <Field label="On screen for" hint="Seconds.">
          <Input
            type="number"
            min={10}
            max={3600}
            value={watch.seconds}
            onChange={(event) => patch({ seconds: Math.min(3600, Math.max(10, Number(event.target.value) || 10)) })}
          />
        </Field>
        <Check
          checked={watch.popup_on_walls}
          label="Also open the camera on the walls, not only the alert"
          onChange={(event) => patch({ popup_on_walls: event.target.checked })}
        />
        <div className="hda-fields hda-fields--pair items-end">
          <EntityPicker
            label="Pause while"
            value={watch.pause_while ?? null}
            onChange={(entityId) => patch({ pause_while: entityId })}
          />
          <Field label="is">
            <Input
              type="text"
              mono
              value={watch.pause_state}
              placeholder="on"
              onChange={(event) => patch({ pause_state: event.target.value || 'on' })}
            />
          </Field>
        </div>
        <p className="hda-field__hint">A guest mode, say: nothing pops up while it is on.</p>
      </Group>

      <Group legend="Extras" hint="Off until you pick them.">
        <EntityPicker
          label="Announce it through"
          domains={['script']}
          value={watch.announce_script ?? null}
          onChange={(entityId) => patch({ announce_script: entityId })}
        />
        {watch.announce_script ? (
          <Field label="Saying" hint="{place} is the camera's name. People only, not packages.">
            <Input
              type="text"
              value={watch.announce_message}
              maxLength={200}
              onChange={(event) => patch({ announce_message: event.target.value })}
            />
          </Field>
        ) : null}
        <Field label="Push to a phone" hint="A Home Assistant notify action, with the picture.">
          <Input
            type="text"
            mono
            value={watch.notify_service ?? ''}
            placeholder="notify.…"
            onChange={(event) => patch({ notify_service: event.target.value.trim() || null })}
          />
        </Field>
      </Group>
    </>
  );
}
