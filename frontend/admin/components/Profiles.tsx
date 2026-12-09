/**
 * Device profiles — the named physical screens (FR-B-2).
 *
 * Every field here existed in the model and most had no screen: the grid and
 * scale were set once by the presets, and `max_band` and `diagonal_inches` —
 * the two numbers the design language leans on hardest — were editable only by
 * PUTting raw JSON at the API. A ladder nobody can adjust from the admin is a
 * ladder that gets adjusted with curl, wrongly, at the one moment somebody is
 * annoyed enough to try.
 *
 * The list is a table and the editor opens one profile at a time, under its
 * own row, same as the panels table above it. Ranges are not re-checked here
 * beyond "is a number": the backend owns them, and its 422 comes back onto the
 * field it names.
 */

import { Fragment, useCallback, useEffect, useState } from 'react';

import { ApiError, api } from '../api';
import { freeId } from '../lib/ids';
import { confirmDialog, promptDialog } from './ui/confirm';
import { Button, Field, Input, Select, Status, Table, RowForm } from './ui/ad';

/* Numbers get number-width columns; the select at a row's end gets the rest, so
   "Bands 1–3 — everything, where there is room" is not cut at "where". */
const FOUR_FIELDS = 'hda-fields grid-cols-[repeat(3,minmax(0,10rem))_minmax(0,1fr)] max-[900px]:grid-cols-2';
const FIVE_FIELDS = 'hda-fields grid-cols-[minmax(0,1fr)_repeat(4,minmax(0,8rem))] max-[900px]:grid-cols-2';
import { Section } from './Shell';
import type { DeviceProfile } from '../types';
import {
  errorsFromDetail,
  formFromProfile,
  isDirty,
  profileFromForm,
  type ProfileFormErrors,
  type ProfileFormValues,
} from './profileForm';
import { t } from '../../src/core/i18n.js';

const DEVICE_CLASSES: [DeviceProfile['device_class'], string][] = [
  ['pi-hdmi', 'Pi with an HDMI screen'],
  ['tablet', 'Tablet'],
  ['phone', 'Phone'],
  ['tv', 'Television'],
  ['other', 'Other'],
];

const TIERS: [string, string][] = [
  ['auto', 'Auto — from the device class, verified by the panel'],
  ['max', 'Max — full richness, plus video on the screen itself (a capable mini PC)'],
  ['high', 'High — full richness'],
  ['standard', 'Standard'],
  ['low', 'Low — plain surfaces, no animation'],
];

const BANDS: [string, string][] = [
  ['1', 'Band 1 only — cards that always matter'],
  ['2', 'Bands 1–2'],
  ['3', 'Bands 1–3 — everything, where there is room'],
];

function ProfileEditor({
  profile,
  onClose,
  onSaved,
}: {
  profile: DeviceProfile;
  onClose: () => void;
  onSaved: (saved: DeviceProfile, panelsReloaded: number) => void;
}) {
  const [form, setForm] = useState<ProfileFormValues>(() => formFromProfile(profile));
  const [errors, setErrors] = useState<ProfileFormErrors>({});
  const [saving, setSaving] = useState(false);
  const set = (patch: Partial<ProfileFormValues>) => setForm((f) => ({ ...f, ...patch }));

  const dirty = isDirty(profile, form);

  const save = async () => {
    const built = profileFromForm(profile, form);
    if (!built.profile) {
      setErrors(built.errors);
      return;
    }
    setSaving(true);
    setErrors({});
    try {
      const { panels_reloaded, ...record } = await api.saveProfile(built.profile);
      onSaved(record, panels_reloaded ?? 0);
    } catch (cause) {
      // A 422 names fields; anything else is one sentence for the whole form.
      setErrors(
        cause instanceof ApiError && cause.status === 422
          ? errorsFromDetail(cause.detail)
          : { general: cause instanceof Error ? cause.message : String(cause) },
      );
    } finally {
      setSaving(false);
    }
  };

  // Number inputs carry the model's own limits so the browser nudges toward a
  // valid value — but they do not gate the save; the backend's answer does.
  const num = (key: keyof ProfileFormValues, attrs: Omit<React.InputHTMLAttributes<HTMLInputElement>, 'size'>) => (
    <Input
      type="number"
      className="max-w-36"
      value={form[key]}
      aria-invalid={errors[key] ? true : undefined}
      onChange={(e) => set({ [key]: e.target.value } as Partial<ProfileFormValues>)}
      {...attrs}
    />
  );

  return (
    <RowForm inset title={profile.name} data-testid="profile-editor">

      <div className="hda-fields hda-fields--pair">
        <Field label="Name" error={errors.name}>
          <Input value={form.name} aria-invalid={errors.name ? true : undefined} onChange={(e) => set({ name: e.target.value })} />
        </Field>
        <Field label="Device class" error={errors.device_class}>
          <Select
            value={form.device_class}
            onChange={(e) => set({ device_class: e.target.value as DeviceProfile['device_class'] })}
          >
            {DEVICE_CLASSES.map(([value, label]) => (
              <option key={value} value={value}>{label}</option>
            ))}
          </Select>
        </Field>
      </div>

      <div className={FOUR_FIELDS}>
        <Field label="Width px" error={errors.width}>{num('width', { min: 120, max: 8192 })}</Field>
        <Field label="Height px" error={errors.height}>{num('height', { min: 120, max: 8192 })}</Field>
        {/* The one number that makes a touch target a physical size. Optional,
            because a profile nobody has measured must keep working — but empty
            means the 9mm rule cannot be computed and `scale` stands in. */}
        <Field label="Diagonal, inches" error={errors.diagonal_inches}>
          {num('diagonal_inches', { min: 1, max: 200, step: 0.1, placeholder: 'as printed on the box' })}
        </Field>
        <Field label="Scale" error={errors.scale}>{num('scale', { min: 0.25, max: 4, step: 0.05 })}</Field>
      </div>

      <div className={FOUR_FIELDS}>
        <Field label="Columns" error={errors.columns}>{num('columns', { min: 1, max: 96 })}</Field>
        <Field label="Row height px" error={errors.row_height}>{num('row_height', { min: 8, max: 400 })}</Field>
        <Field label="Gap px" error={errors.gap}>{num('gap', { min: 0, max: 64 })}</Field>
        <Field label="Renders" error={errors.max_band}>
          <Select value={form.max_band} onChange={(e) => set({ max_band: e.target.value })}>
            {BANDS.map(([value, label]) => (
              <option key={value} value={value}>{label}</option>
            ))}
          </Select>
        </Field>
      </div>

      <div className={FIVE_FIELDS}>
        <Field label="Performance" error={errors.performance_tier}>
          <Select value={form.performance_tier} onChange={(e) => set({ performance_tier: e.target.value })}>
            {TIERS.map(([value, label]) => (
              <option key={value} value={value}>{label}</option>
            ))}
          </Select>
        </Field>
        <Field label="Safe area — top" error={errors.safe_top}>{num('safe_top', { min: 0, max: 400 })}</Field>
        <Field label="right" error={errors.safe_right}>{num('safe_right', { min: 0, max: 400 })}</Field>
        <Field label="bottom" error={errors.safe_bottom}>{num('safe_bottom', { min: 0, max: 400 })}</Field>
        <Field label="left" error={errors.safe_left}>{num('safe_left', { min: 0, max: 400 })}</Field>
      </div>

      <div className="hda-row">
        <Button
          variant="primary"
          disabled={!dirty || saving}
          state={saving ? 'loading' : 'idle'}
          onClick={save}
        >
          {saving ? 'Saving…' : 'Save'}
        </Button>
        <Button onClick={onClose}>Cancel</Button>
        <Status
          className="hda-grow"
          status={errors.general ? { tone: 'error', message: errors.general } : null}
        />
      </div>
    </RowForm>
  );
}

export function Profiles({ onChanged }: {
  /** A profile was added, changed or removed: the boards that name one re-read them. */
  onChanged?: () => void;
} = {}) {
  const [profiles, setProfiles] = useState<DeviceProfile[] | null>(null);
  const [editing, setEditing] = useState<string | null>(null);
  const [status, setStatus] = useState<{ tone: 'ok' | 'error'; message: string } | null>(null);

  const refresh = useCallback(() => {
    api
      .listProfiles()
      .then(({ profiles: list }) => setProfiles(list))
      .catch((cause: Error) => {
        setProfiles((current) => current ?? []);
        setStatus({ tone: 'error', message: `Could not read the profiles: ${cause.message}` });
      });
  }, []);
  useEffect(refresh, [refresh]);

  /** A new profile starts as a copy of one that is close: a screen is mostly
   *  its size and density, and every number here has a working default there. */
  const copy = async (from: DeviceProfile) => {
    const name = await promptDialog({
      title: `New profile from ${from.name}`,
      placeholder: 'Name, e.g. Hallway 10″ tablet',
      initial: `${from.name} copy`,
      action: 'Create',
    });
    if (!name?.trim()) return;
    try {
      const made = await api.saveProfile({
        ...from,
        id: freeId(name, (profiles ?? []).map((profile) => profile.id), 'profile'),
        name: name.trim(),
      });
      setProfiles((current) => [...(current ?? []), made]);
      setEditing(made.id);
      setStatus({ tone: 'ok', message: `${made.name} created — set its size and grid below.` });
      onChanged?.();
    } catch (cause) {
      setStatus({ tone: 'error', message: cause instanceof ApiError ? cause.message : 'Could not create it' });
    }
  };

  const open = profiles?.find((candidate) => candidate.id === editing) ?? null;

  return (
    <Section
      id="profiles"
      title="Screen sizes"
      hint="Homeframe detects these. Change one only if a screen looks wrong: every board for that size is laid out again and its screens reload."
    >
      {profiles === null && <p className="hda-empty" data-nothing-to-do="">Loading…</p>}
      {profiles && profiles.length === 0 && <p className="hda-empty" data-nothing-to-do="">No profiles. The shipped presets are created on first start.</p>}
      {profiles && profiles.length > 0 && (
        <Table className="[&:not([data-cards])_td:not(:first-child)]:w-[1%] [&:not([data-cards])_td:not(:first-child)]:whitespace-nowrap [&:not([data-cards])_th:not(:first-child)]:w-[1%] [&:not([data-cards])_th:not(:first-child)]:whitespace-nowrap [&:not([data-cards])_td:not(:first-child):not(:last-child)]:ps-lg">
          <thead>
            <tr>
              <th scope="col">Profile</th>
              <th scope="col" className="hda-num">Size</th>
              <th scope="col" className="hda-num">Grid</th>
              <th scope="col">Bands</th>
              <th scope="col">Tier</th>
              <th scope="col" className="hda-num">Touch floor</th>
              <th scope="col"><span className="hda-sr-only">Actions</span></th>
            </tr>
          </thead>
          <tbody>
            {profiles.map((profile) => (
              <Fragment key={profile.id}>
                <tr className={editing === profile.id ? 'is-open' : undefined}>
                  <td>
                    <span className="hda-table__name" dir="auto">{profile.name}</span>
                  </td>
                  <td className="hda-num">
                    {profile.width}×{profile.height}
                    {/* An em dash, not a blank: "unmeasured" is a fact worth a
                        glyph — it is why this panel's touch targets are still
                        guessed from `scale`. */}
                    {profile.diagonal_inches ? ` · ${profile.diagonal_inches}″` : ' · —″'}
                  </td>
                  <td className="hda-num">
                    {t('admin.profiles.grid', { columns: profile.grid.columns, height: profile.grid.row_height })}
                  </td>
                  <td>{(profile.max_band ?? 3) === 1 ? '1' : `1–${profile.max_band ?? 3}`}</td>
                  <td>{profile.performance_tier ?? 'auto'}</td>
                  {/* The 9mm rule in pixels, as the server derives it from the
                      diagonal. An em dash when it did not say — the builder then
                      falls back to `44 × scale`, which is the stand-in, not the fact. */}
                  <td className="hda-num">
                    {typeof profile.touch_min_px === 'number' ? `${Math.round(profile.touch_min_px)}px` : '—'}
                  </td>
                  <td>
                    <div className="hda-table__actions">
                      <Button
                        size="tiny"
                        aria-expanded={editing === profile.id}
                        onClick={() =>
                          setEditing((current) => (current === profile.id ? null : profile.id))
                        }
                      >
                        Edit
                      </Button>
                      <Button size="tiny" variant="quiet" onClick={() => void copy(profile)}>
                        Copy
                      </Button>
                      <Button
                        size="tiny"
                        variant="danger"
                        onClick={async () => {
                          if (!(await confirmDialog({
                            title: `Delete profile “${profile.name}”?`,
                            body: 'Only possible while no dashboard targets it — the server '
                              + 'refuses otherwise and names the boards.',
                          }))) return;
                          try {
                            await api.deleteProfile(profile.id);
                            setStatus({ tone: 'ok', message: `${profile.name} deleted.` });
                            refresh();
                            onChanged?.();
                          } catch (cause) {
                            // The 409 names the dashboards using it; repeat the
                            // server's words rather than inventing vaguer ones.
                            setStatus({
                              tone: 'error',
                              message: cause instanceof ApiError ? cause.message : 'Delete failed',
                            });
                          }
                        }}
                      >
                        Delete
                      </Button>
                    </div>
                  </td>
                </tr>
                {/* The editor opens under its row, on the inset ground: it is this
                    profile's form, not a second card. */}
                {open?.id === profile.id && (
                  <tr className="hda-table__drawer">
                    <td colSpan={7}>
                      <ProfileEditor
                        key={open.id}
                        profile={open}
                        onClose={() => setEditing(null)}
                        onSaved={(saved, panelsReloaded) => {
                          setProfiles((current) =>
                            (current ?? []).map((candidate) => (candidate.id === saved.id ? saved : candidate)),
                          );
                          setEditing(null);
                          onChanged?.();
                          // The count, not just "saved": a change that reached no panel is
                          // something to be told, not discovered at a wall.
                          setStatus({
                            tone: 'ok',
                            message:
                              panelsReloaded === 1
                                ? `${saved.name} saved — 1 panel reloaded.`
                                : `${saved.name} saved — ${panelsReloaded} panels reloaded.`,
                          });
                        }}
                      />
                    </td>
                  </tr>
                )}
              </Fragment>
            ))}
          </tbody>
        </Table>
      )}

      <Status status={status} />
    </Section>
  );
}
