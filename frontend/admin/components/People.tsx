/**
 * People — put a face to each name.
 *
 * The list is never authored here. Home Assistant already knows who lives in
 * the house, so every `person.*` entity arrives as a row and the only job on
 * this screen is filling in the photograph HA does not have.
 *
 * Two things make it usable rather than merely functional:
 *
 * **The browser shrinks the image before it uploads.** A phone photo is four
 * megabytes and twelve megapixels; the largest place it is ever drawn is a
 * 96px circle. Resizing here means no imaging library on the server — which on
 * a Raspberry Pi is a real saving — and it means the panel over the back door
 * fetches 60KB rather than 4MB.
 *
 * **Framing is a drag, not a form.** You position a face by looking at it, so
 * the control is the picture itself: drag to move, a slider to zoom, and the
 * preview is a real circle at real sizes rather than a rectangle you have to
 * imagine cropped. Because framing is stored as a focal point rather than a
 * pixel box, adjusting it is a metadata write — instant, and it does not make
 * every panel re-download the photograph.
 *
 * The row is the person; the framer opens under it only when there is a
 * picture to frame. A household of six with six 200px stages permanently on
 * screen was a wall of gray squares; now the list reads as a list.
 */

import { useCallback, useEffect, useRef, useState } from 'react';

import { api, ApiError, type PersonInfo } from '../api';
import { confirmDialog } from './ui/confirm';
import { Button, Check, Chip, Field, FileButton, Input, SavedTick, Select, Status, useSavedTick } from './ui/ad';
import { showUndo } from './ui/UndoToast';
import { Section } from './Shell';
import { PersonBrief } from './PersonBrief';
import { PersonDelivery } from './PersonDelivery';
import { PersonLooking } from './PersonLooking';
import { PersonShifts } from './PersonShifts';
import { PersonWake } from './PersonWake';
import { PersonChoreHistory } from './chores/History';
import { isolate } from '../../src/core/format.js';
import { withBase } from '../lib/base';
import { AddPerson, PersonColour } from './standalone/AddPerson';

/** Longest edge after downscaling. The biggest avatar we ever draw is 96px;
 *  640 leaves room to zoom in and to survive a HiDPI panel. */
const MAX_EDGE = 640;
const JPEG_QUALITY = 0.85;

/** What the file picker accepts, matching what the server will store. */
const ACCEPT = 'image/jpeg,image/png,image/webp';

type Feedback = { tone: 'ok' | 'error' | 'busy'; message: string } | null;

/**
 * Draw the chosen file into a canvas at a sane size and hand back a JPEG.
 *
 * Returns the original untouched when it is already small and not a format we
 * would improve — re-encoding a 40KB PNG as JPEG makes it worse, not smaller.
 */
async function shrink(file: File): Promise<{ blob: Blob; filename: string }> {
  const bitmap = await createImageBitmap(file).catch(() => null);
  if (!bitmap) {
    // Not decodable here — send it as-is and let the server's sniff refuse it
    // with a message, rather than inventing a second, vaguer error.
    return { blob: file, filename: file.name };
  }

  const longest = Math.max(bitmap.width, bitmap.height);
  if (longest <= MAX_EDGE && file.size <= 300 * 1024) {
    bitmap.close();
    return { blob: file, filename: file.name };
  }

  const scale = Math.min(1, MAX_EDGE / longest);
  const canvas = document.createElement('canvas');
  canvas.width = Math.round(bitmap.width * scale);
  canvas.height = Math.round(bitmap.height * scale);
  const context = canvas.getContext('2d');
  if (!context) return { blob: file, filename: file.name };
  context.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  bitmap.close();

  const blob = await new Promise<Blob | null>((resolve) =>
    canvas.toBlob(resolve, 'image/jpeg', JPEG_QUALITY),
  );
  return blob ? { blob, filename: 'photo.jpg' } : { blob: file, filename: file.name };
}

function initials(name: string): string {
  const words = name.trim().split(/\s+/).filter(Boolean);
  const first = words[0];
  const last = words[words.length - 1];
  if (!first || !last) return '?';
  if (words.length === 1) return first.slice(0, 2).toUpperCase();
  return `${first[0]}${last[0]}`.toUpperCase();
}

/** "3 Aug, 48KB" — when the picture arrived and what a panel pays for it. */
function photoLine(person: PersonInfo): string {
  if (!person.has_photo) return 'No photo yet';
  if (!person.uploaded_at) return 'Photo uploaded';
  const when = new Date(person.uploaded_at);
  if (Number.isNaN(when.getTime())) return 'Photo uploaded';
  return `Photo uploaded ${when.toLocaleDateString(undefined, { day: 'numeric', month: 'short' })}`;
}

/** The circular preview, at the size it is actually drawn on a panel. */
function Avatar({ person, size }: { person: PersonInfo; size: number }) {
  const { focal_x: x, focal_y: y, zoom } = person.crop;
  return (
    // No photo: initials on the presence hue's wash — the member-row grammar the wall uses for a person.
    <span
      className="relative inline-grid flex-none place-items-center overflow-hidden rounded-full bg-[color-mix(in_srgb,var(--hue-presence)_18%,var(--color-paper-3))] text-[color:color-mix(in_srgb,var(--hue-presence)_70%,var(--color-ink))] shadow-[inset_0_0_0_1px_color-mix(in_srgb,var(--hue-presence)_30%,transparent)] in-[.is-orphan]:opacity-60"
      style={{ width: size, height: size }}
      aria-hidden="true"
    >
      {person.photo_url ? (
        <img
          className="block size-full object-cover"
          src={withBase(person.photo_url)}
          alt=""
          style={{ objectPosition: `${x * 100}% ${y * 100}%`, transform: `scale(${zoom})` }}
        />
      ) : (
        <span className="leading-none font-bold tracking-[0.02em] font-(family-name:--font-display)" style={{ fontSize: Math.round(size * 0.36) }}>
          {initials(person.name)}
        </span>
      )}
    </span>
  );
}

/** Drag the photograph to frame it. The picture is the control. */
function Framer({
  person,
  onChange,
}: {
  person: PersonInfo;
  onChange: (crop: PersonInfo['crop']) => void;
}) {
  const box = useRef<HTMLDivElement>(null);
  const dragging = useRef<{ x: number; y: number; fx: number; fy: number } | null>(null);

  const onPointerDown = (event: React.PointerEvent) => {
    if (!person.photo_url) return;
    (event.target as Element).setPointerCapture(event.pointerId);
    dragging.current = {
      x: event.clientX,
      y: event.clientY,
      fx: person.crop.focal_x,
      fy: person.crop.focal_y,
    };
  };

  const onPointerMove = (event: React.PointerEvent) => {
    const start = dragging.current;
    const rect = box.current?.getBoundingClientRect();
    if (!start || !rect) return;
    // Dragging right should move the *picture* right, which means moving the
    // focal point left. Getting this backwards is the single most confusing
    // thing a crop tool can do.
    const focalX = start.fx - (event.clientX - start.x) / rect.width;
    const focalY = start.fy - (event.clientY - start.y) / rect.height;
    onChange({
      ...person.crop,
      focal_x: Math.min(1, Math.max(0, focalX)),
      focal_y: Math.min(1, Math.max(0, focalY)),
    });
  };

  const onPointerUp = () => {
    dragging.current = null;
  };

  return (
    // The stage on the left, zoom and the three previews beside it, under the row's body column.
    <div className="grid grid-cols-[200px_minmax(0,1fr)] items-start gap-lg ps-[calc(56px+var(--space-md))] max-[720px]:grid-cols-1 max-[720px]:ps-0">
      {/* The photograph is a thing, so it gets the one box the admin owns. */}
      <div
        ref={box}
        className={`hda-surface hda-surface--inset relative grid size-50 touch-none place-items-center overflow-hidden p-0 ${
          person.photo_url ? 'cursor-grab active:cursor-grabbing' : 'cursor-default border-dashed border-rule'}`}
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={onPointerUp}
        onPointerCancel={onPointerUp}
      >
        {person.photo_url ? (
          <img
            src={withBase(person.photo_url)}
            alt=""
            draggable={false}
            className="block size-full object-cover select-none [-webkit-user-drag:none]"
            style={{
              objectPosition: `${person.crop.focal_x * 100}% ${person.crop.focal_y * 100}%`,
              transform: `scale(${person.crop.zoom})`,
            }}
          />
        ) : (
          <span className="hda-dim hda-small">No photo yet</span>
        )}
        {/* The circle is a hole in a scrim over the photo, so what falls outside it is visible
            but plainly excluded — a circular crop would hide the context needed to aim. With no
            photo there is nothing to scrim, and a disc on gray reads as a bug. */}
        {person.photo_url && (
          <span
            className="pointer-events-none absolute inset-0 bg-(--color-scrim) [mask:radial-gradient(circle_at_50%_50%,transparent_0_49%,currentColor_49.5%)]"
            aria-hidden="true"
          />
        )}
      </div>
      <div className="grid max-w-(--measure) gap-sm">
        <Field label="Zoom">
          <input
            className="m-0 h-8 w-full max-w-72 rounded-[4px] accent-accent focus-visible:[box-shadow:var(--ring-offset)] focus-visible:outline-none"
            type="range"
            min={1}
            max={4}
            step={0.05}
            value={person.crop.zoom}
            disabled={!person.photo_url}
            onChange={(event) =>
              onChange({ ...person.crop, zoom: Number(event.target.value) })
            }
          />
        </Field>
        {/* Shown at the three sizes a panel actually draws, because a face that
            reads at 96px can be unrecognizable at 36px and you should find that
            out here. */}
        <div className="flex items-center gap-sm">
          <span className="hda-cap me-2xs">How it looks</span>
          <Avatar person={person} size={36} />
          <Avatar person={person} size={56} />
          <Avatar person={person} size={96} />
        </div>
        <p className="hda-field__hint">
          Drag the picture to frame it — most portraits need the crop pulled upwards,
          because faces sit above the middle of a photograph.
        </p>
      </div>
    </div>
  );
}

function PersonRow({
  person,
  onSaved,
  onForgotten,
  onStatus,
}: {
  person: PersonInfo;
  onSaved: (next: PersonInfo) => void;
  onForgotten: () => Promise<void>;
  onStatus: (status: Feedback) => void;
}) {
  const [local, setLocal] = useState(person);
  const [busy, setBusy] = useState(false);
  const [framing, setFraming] = useState(false);
  const saveTimer = useRef<number | undefined>(undefined);

  // Follow a new record from the parent only — never re-apply the first one
  // after the row is already in use (an effect would, after the first paint).
  const [shownPerson, setShownPerson] = useState(person);
  if (shownPerson !== person) {
    setShownPerson(person);
    setLocal(person);
  }

  // Dragging produces a crop per frame. Saving each one would be a hundred
  // writes for one adjustment, so the value is local while the finger is down
  // and lands once it settles.
  const pushCrop = useCallback(
    (crop: PersonInfo['crop']) => {
      setLocal((current) => ({ ...current, crop }));
      window.clearTimeout(saveTimer.current);
      saveTimer.current = window.setTimeout(async () => {
        try {
          const saved = await api.updatePerson(person.id, { crop }, person.revision);
          onSaved(saved);
        } catch (error) {
          onStatus({ tone: 'error', message: (error as ApiError).message });
        }
      }, 400);
    },
    [person.id, person.revision, onSaved, onStatus],
  );

  useEffect(() => () => window.clearTimeout(saveTimer.current), []);

  async function choose(file: File | undefined) {
    if (!file) return;
    setBusy(true);
    onStatus({ tone: 'busy', message: `Preparing ${file.name}…` });
    try {
      const { blob, filename } = await shrink(file);
      const saved = await api.uploadPersonPhoto(
        person.id,
        person.entity_id,
        blob,
        filename,
      );
      onSaved(saved);
      const kb = Math.round(blob.size / 1024);
      onStatus({ tone: 'ok', message: `Saved ${isolate(person.name)}'s photo (${kb}KB)` });
      // A fresh upload is almost never framed right; open the framer so the
      // next move is the one that matters.
      setFraming(true);
    } catch (error) {
      onStatus({ tone: 'error', message: (error as ApiError).message });
    } finally {
      setBusy(false);
    }
  }

  async function removePhoto() {
    if (!(await confirmDialog({
      title: `Remove ${isolate(local.name)}'s photo?`,
      body: 'Screens show their initials instead. The photo cannot be brought back; upload it again to replace it.',
      action: 'Remove photo',
    }))) return;
    setBusy(true);
    try {
      onSaved(await api.deletePersonPhoto(person.id));
      onStatus({ tone: 'ok', message: `Removed ${isolate(person.name)}'s photo` });
      setFraming(false);
    } catch (error) {
      onStatus({ tone: 'error', message: (error as ApiError).message });
    } finally {
      setBusy(false);
    }
  }

  // The field follows what is saved: a forget, a failed save or a reload
  // puts the stored name back rather than leaving stale text in the box.
  const [nameDraft, setNameDraft] = useState(local.display_name);
  const [nameTick, renamed] = useSavedTick();
  const [shownName, setShownName] = useState(local.display_name);
  if (shownName !== local.display_name) {
    setShownName(local.display_name);
    setNameDraft(local.display_name);
  }

  async function rename(value: string) {
    const next = value.trim();
    if (next === local.display_name) return;
    const before = local.display_name;
    try {
      const after = await api.updatePerson(person.id, { display_name: next }, person.revision);
      onSaved(after);
      renamed();
      // The save model's autosave row (§9.3): a tick beside the name, Undo for 10 s.
      showUndo(next ? `${isolate(local.ha_name)} shows as ${isolate(next)}.` : `${isolate(local.ha_name)} shows as their Home Assistant name.`, async () => {
        onSaved(await api.updatePerson(person.id, { display_name: before }, after.revision));
        setNameDraft(before);
      });
    } catch (error) {
      setNameDraft(local.display_name);
      onStatus({ tone: 'error', message: (error as ApiError).message });
    }
  }

  // Chores: a kid is picked by their face on a wall and never approves a spend.
  async function setKid(kid: boolean) {
    try {
      const saved = await api.updatePerson(person.id, { kid, ...(local.in_ha ? { entity_id: local.entity_id } : {}) });
      onSaved(saved);
    } catch (error) {
      onStatus({ tone: 'error', message: (error as ApiError).message });
    }
  }

  // Larger text on their own phone (a signed-in phone; walls keep their own).
  async function setTextSize(value: '' | 'standard' | 'large' | 'larger') {
    try {
      const saved = await api.updatePerson(person.id, { text_size: value, entity_id: local.entity_id }, person.revision);
      onSaved(saved);
      onStatus({ tone: 'ok', message: `${isolate(local.name)}’s phone draws ${value || 'standard'} text now.` });
    } catch (error) {
      onStatus({ tone: 'error', message: (error as ApiError).message });
    }
  }

  async function forget() {
    // Forgetting is a record, not a person: HA keeps them, and a person still
    // in HA comes straight back as a blank row. Only the photo and the
    // overridden name are lost — which is the irreversible part.
    const sure = await confirmDialog({
      title: `Forget ${isolate(local.name)}?`,
      body: local.in_ha
        ? 'Their photo and the name on screens are dropped. Home Assistant still knows them, so they stay in this list with no photo.'
        : local.local
          ? 'A kid profile lives only here: the profile, its photo and its place on the chore chart go. Points stay in the ledger.'
          : 'Their photo and the name on screens are dropped. Home Assistant no longer has this person, so the row goes too.',
      action: 'Forget',
    });
    if (!sure) return;
    setBusy(true);
    try {
      await api.deletePerson(person.id);
      onStatus({ tone: 'ok', message: `Forgot ${isolate(local.name)}.` });
      setFraming(false);
      await onForgotten();
    } catch (error) {
      onStatus({ tone: 'error', message: (error as ApiError).message });
    } finally {
      setBusy(false);
    }
  }

  const stored = local.has_photo || Boolean(local.display_name) || Boolean(local.frigate_face)
    || Boolean(local.calendar) || Boolean(local.calendars?.length) || !local.in_ha
    || Boolean(local.brief?.travel_time || local.brief?.sleep_duration || local.brief?.everywhere);

  return (
    <li aria-label={local.name} className={`grid min-w-0 gap-sm border-b border-rule py-md last:border-b-0${local.in_ha || local.local ? '' : ' is-orphan'}`}>
      <div className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-md max-[720px]:grid-cols-1">
        <div className="flex min-w-0 items-center gap-md">
          <Avatar person={local} size={56} />
          <div className="grid min-w-0 gap-2xs">
            <Field label="Name on screens" className="max-w-72">
              <Input
                className="hda-input--sm"
                value={nameDraft}
                placeholder={local.ha_name}
                onChange={(event) => setNameDraft(event.target.value)}
                onBlur={(event) => void rename(event.target.value)}
              />
            </Field>
            <SavedTick show={nameTick} />
            <div className="flex flex-wrap items-center gap-sm text-xs">
              <span className="hda-dim">{photoLine(local)}</span>
              {local.local ? <Chip tone="accent">kid profile</Chip>
                : !local.in_ha && <Chip tone="warn">not in Home Assistant</Chip>}
              <Check label="Kid" checked={Boolean(local.kid)} onChange={(event) => void setKid(event.target.checked)} />
              <PersonColour person={local} onSaved={onSaved} onStatus={onStatus} />
              {local.in_ha && (
                <label className="flex items-center gap-2xs">
                  <span>Text on their phone</span>
                  <Select
                    className="hda-input--sm"
                    value={local.text_size ?? ''}
                    onChange={(event) => void setTextSize(event.target.value as '' | 'standard' | 'large' | 'larger')}
                  >
                    <option value="">Standard</option>
                    <option value="large">Large</option>
                    <option value="larger">Larger</option>
                  </Select>
                </label>
              )}
            </div>
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-end gap-2xs max-[720px]:justify-start">
          <FileButton size="tiny" accept={ACCEPT} disabled={busy} onFile={(file) => void choose(file)}>
            {local.has_photo ? 'Replace photo' : 'Upload a photo'}
          </FileButton>
          {local.has_photo && (
            <Button
              size="tiny"
              aria-pressed={framing}
              aria-expanded={framing}
              onClick={() => setFraming((current) => !current)}
            >
              Frame
            </Button>
          )}
          {local.has_photo && (
            <Button size="tiny" disabled={busy} onClick={removePhoto}>
              Remove photo
            </Button>
          )}
          {stored && (
            <Button size="tiny" variant="danger" disabled={busy} onClick={() => void forget()}>
              Forget
            </Button>
          )}
        </div>
      </div>

      {local.in_ha && <PersonLooking person={local} onSaved={onSaved} onStatus={onStatus} />}
      {local.in_ha && <PersonBrief person={local} onSaved={onSaved} onStatus={onStatus} />}
      {local.in_ha && <PersonDelivery person={local} onSaved={onSaved} onStatus={onStatus} />}
      {(local.in_ha || local.local) && <PersonShifts person={local} onSaved={onSaved} onStatus={onStatus} />}
      {(local.in_ha || local.local) && (local.kid || local.wake) && <PersonWake person={local} onSaved={onSaved} onStatus={onStatus} />}
      {(local.in_ha || local.local) && <PersonChoreHistory id={local.id} name={local.name} />}

      {!local.in_ha && !local.local && (
        <p className="hda-field__hint">
          Home Assistant no longer has this person. Their photo is kept until you forget them.
        </p>
      )}

      {framing && local.has_photo && <Framer person={local} onChange={pushCrop} />}
    </li>
  );
}

export function People() {
  const [people, setPeople] = useState<PersonInfo[] | null>(null);
  const [status, setStatus] = useState<Feedback>(null);

  const refresh = useCallback(async () => {
    try {
      setPeople((await api.listPeople()).people);
    } catch (error) {
      // Out of "Loading…": the error is the answer.
      setPeople((current) => current ?? []);
      setStatus({ tone: 'error', message: `Could not read the household: ${(error as ApiError).message}` });
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const replace = useCallback((next: PersonInfo) => {
    setPeople((current) =>
      (current ?? []).map((person) => (person.id === next.id ? { ...person, ...next } : person)),
    );
  }, []);

  return (
    <Section
      id="people"
      title="People"
      hint="Everyone Home Assistant knows about, each with a photo for the screens."
    >
      {people === null && <p className="hda-empty" data-nothing-to-do="">Loading…</p>}
      {people !== null && people.length === 0 && (
        <p className="hda-empty" data-nothing-to-do="">
          Home Assistant has no people set up yet — add them under Settings → People &amp; zones there and they appear here.
        </p>
      )}

      {people !== null && people.length > 0 && (
        <ul className="m-0 grid min-w-0 list-none p-0">
          {people.map((person) => (
            <PersonRow
              key={person.id}
              person={person}
              onSaved={replace}
              onForgotten={refresh}
              onStatus={setStatus}
            />
          ))}
        </ul>
      )}

      <AddPerson onAdded={refresh} />
      <Status status={status} />
    </Section>
  );
}
