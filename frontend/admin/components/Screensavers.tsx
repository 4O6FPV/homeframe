/**
 * Screensavers: one place for what every resting screen shows.
 *
 * A profile is its photos (albums from Pictures), how long a screen waits
 * before starting it, how often the photo changes and what is drawn over it.
 * Every wall, tablet and TV uses one — "Walls" (the default) unless picked
 * otherwise on that screen's page — so the same photos and timings serve every
 * kind of screen, and differ only where someone made a second profile.
 */

import { useCallback, useEffect, useState } from 'react';

import { api, ApiError, type Screensaver, type ScreensaverBody } from '../api';
import { tvHub, type TvAlbum } from '../tvhub';
import { confirmDialog } from './ui/confirm';
import { Button, Check, Empty, Field, Input, Segmented, Select, Status } from './ui/ad';
import { Section } from './Shell';
import { useAction } from './action';
import { isolate } from '../../src/core/format.js';
import { t } from '../../src/core/i18n.js';
import { fitsToScreen } from './screen/frameChoices';
import { LeaveOutPeople } from './screen/LeaveOutPeople';
import { PhotoRulesFields } from './screen/PhotoRulesFields';

/** The walls' order (#83). */
const orders = (): Array<[ScreensaverBody['order'], string]> => [
  ['shuffle', t('admin.screensaver.order.shuffle')],
  ['newest', t('admin.screensaver.order.newest')],
  ['oldest', t('admin.screensaver.order.oldest')],
];

const START_AFTER = [1, 2, 3, 5, 10, 15, 20, 30, 45, 60, 120];
const INTERVALS: Array<[number, string]> = [
  [10, '10 seconds'], [20, '20 seconds'], [30, '30 seconds'], [60, '1 minute'],
  [300, '5 minutes'], [900, '15 minutes'], [1800, '30 minutes'], [3600, '1 hour'],
];
const STYLES: Array<{ value: ScreensaverBody['style']; label: string }> = [
  { value: 'window', label: 'Photo behind the clock' },
  { value: 'frame', label: 'Full-screen photo frame' },
];
// A TV's slideshow fades or slides (#240). Nothing on a TV pans by itself, so
// "crossfade_pan" (the old default) is shown, and kept, as the fade it is.
const EFFECTS: Array<[ScreensaverBody['effect'], string]> = [
  ['crossfade', 'Fade'], ['slide', 'Slide'],
];

const BLANK: ScreensaverBody = {
  name: '', enabled: true, albums: [], memories: false, start_after_minutes: 10, interval_seconds: 30,
  effect: 'crossfade_pan', fit_to_screen: 'all', order: 'shuffle', videos: false, leave_out: [], style: 'window', show_clock: true, show_weather: true, show_next_event: true,
};

function bodyOf(p: Screensaver): ScreensaverBody {
  return {
    name: p.name, enabled: p.enabled, albums: p.albums, memories: p.memories,
    start_after_minutes: p.start_after_minutes, interval_seconds: p.interval_seconds, effect: p.effect,
    fit_to_screen: p.fit_to_screen ?? 'all',
    order: p.order ?? 'shuffle', videos: p.videos ?? false, leave_out: p.leave_out ?? [],
    // Sent only when the server gave them: a profile from before #122 saves as it was.
    ...(p.rules ? { rules: p.rules } : {}),
    ...(p.caption === undefined ? {} : { caption: p.caption, caption_place: p.caption_place ?? false }),
    style: p.style, show_clock: p.show_clock, show_weather: p.show_weather, show_next_event: p.show_next_event,
  };
}

function minutes(n: number) {
  return n === 1 ? '1 minute' : n < 60 ? `${n} minutes` : n === 60 ? '1 hour' : `${n / 60} hours`;
}

/** One profile's settings, saved as a whole. */
function ProfileForm({ initial, albums, albumsError, onSave, saveLabel, onCancel }: {
  initial: ScreensaverBody;
  albums: TvAlbum[];
  /** Why the albums could not be listed — said rather than showing none. */
  albumsError?: string | null;
  onSave: (body: ScreensaverBody) => Promise<void>;
  saveLabel: string;
  onCancel?: () => void;
}) {
  const [draft, setDraft] = useState(initial);
  const { status, run, busy } = useAction();
  // A reload after a save hands down the server's copy: the form follows it,
  // keeping its own status line rather than being rebuilt without one.
  const initialKey = JSON.stringify(initial);
  const [shownKey, setShownKey] = useState(initialKey);
  if (shownKey !== initialKey) {
    setShownKey(initialKey);
    setDraft(JSON.parse(initialKey) as ScreensaverBody);
  }
  const set = (patch: Partial<ScreensaverBody>) => setDraft((d) => ({ ...d, ...patch }));
  const toggleAlbum = (id: string) =>
    set({ albums: draft.albums.includes(id) ? draft.albums.filter((a) => a !== id) : [...draft.albums, id] });
  const changed = JSON.stringify(draft) !== JSON.stringify(initial);

  return (
    <div className="hda-stack">
      <div className="hda-fields hda-fields--pair">
        <Field label="Name">
          <Input value={draft.name} onChange={(e) => set({ name: e.target.value })} />
        </Field>
        <Check label="On" checked={draft.enabled} onChange={(e) => set({ enabled: e.target.checked })} />
      </div>
      <Field label="Photos" hint="Albums are made in Pictures." error={albumsError ?? undefined} as="div">
        <div className="hda-row hda-wrap">
          {albums.map((album) => (
            <Check
              key={album.id}
              label={`${album.name} (${album.count})`}
              checked={draft.albums.includes(album.id)}
              onChange={() => toggleAlbum(album.id)}
            />
          ))}
          <Check label="Immich memories (TVs)" checked={draft.memories} onChange={(e) => set({ memories: e.target.checked })} />
        </div>
      </Field>
      <div className="hda-fields hda-fields--pair">
        <Field label="Start after">
          <Select value={String(draft.start_after_minutes)} onChange={(e) => set({ start_after_minutes: Number(e.target.value) })}>
            {START_AFTER.map((n) => <option key={n} value={n}>{t('admin.screensaver.afterIdle', { time: minutes(n) })}</option>)}
          </Select>
        </Field>
        <Field label="Change the photo every">
          <Select value={String(draft.interval_seconds)} onChange={(e) => set({ interval_seconds: Number(e.target.value) })}>
            {INTERVALS.map(([n, label]) => <option key={n} value={n}>{label}</option>)}
          </Select>
        </Field>
      </div>
      <Field label="On the walls and tablets">
        <Segmented label="Style" value={draft.style} options={STYLES} onChange={(style) => set({ style })} />
      </Field>
      <Field label={t('admin.screensaver.fit.label')} hint={t('admin.screensaver.fit.hint')}>
        <Select value={draft.fit_to_screen} onChange={(e) => set({ fit_to_screen: e.target.value as ScreensaverBody['fit_to_screen'] })}>
          {fitsToScreen().map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </Select>
      </Field>
      <Field label={t('admin.screensaver.order.label')}>
        <Select value={draft.order} onChange={(e) => set({ order: e.target.value as ScreensaverBody['order'] })}>
          {orders().map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </Select>
      </Field>
      <Field label={t('admin.screensaver.videos.label')} hint={t('admin.screensaver.videos.hint')} as="div">
        <Check label={t('admin.screensaver.videos.include')} checked={draft.videos} onChange={(e) => set({ videos: e.target.checked })} />
      </Field>
      <LeaveOutPeople
        label={t('admin.screensaver.leaveOut.label')}
        hint={t('admin.screensaver.leaveOut.hint')}
        value={draft.leave_out}
        onChange={(ids) => set({ leave_out: ids })}
      />
      <PhotoRulesFields value={draft.rules} onChange={(rules) => set({ rules })} tvs />
      <Field label={t('admin.screensaver.caption.label')} hint={t('admin.screensaver.caption.hint')} as="div">
        <div className="hda-row hda-wrap">
          <Check
            label={t('admin.screensaver.caption.date')}
            checked={draft.caption ?? false}
            onChange={(e) => set({ caption: e.target.checked, ...(e.target.checked ? {} : { caption_place: false }) })}
          />
          {draft.caption ? (
            <Check
              label={t('admin.screensaver.caption.place')}
              checked={draft.caption_place ?? false}
              onChange={(e) => set({ caption_place: e.target.checked })}
            />
          ) : null}
        </div>
      </Field>
      <div className="hda-fields hda-fields--pair">
        <Field label="Transition (TVs)">
          <Select value={draft.effect === 'slide' ? 'slide' : 'crossfade'} onChange={(e) => set({ effect: e.target.value as ScreensaverBody['effect'] })}>
            {EFFECTS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </Select>
        </Field>
        <div className="hda-row hda-wrap">
          <Check label="Clock" checked={draft.show_clock} onChange={(e) => set({ show_clock: e.target.checked })} />
          <Check label="Weather" checked={draft.show_weather} onChange={(e) => set({ show_weather: e.target.checked })} />
          <Check label="Next event" checked={draft.show_next_event} onChange={(e) => set({ show_next_event: e.target.checked })} />
        </div>
      </div>
      <div className="hda-row">
        <Button
          variant="primary"
          disabled={!draft.name.trim() || !changed || busy}
          state={busy ? 'loading' : 'idle'}
          onClick={() => run('Saving…', async () => { await onSave(draft); return 'Saved. Screens using it pick it up within a minute.'; })}
        >
          {saveLabel}
        </Button>
        {onCancel ? <Button variant="quiet" disabled={busy} onClick={onCancel}>Cancel</Button> : null}
      </div>
      <Status status={status} />
    </div>
  );
}

export function Screensavers() {
  const [profiles, setProfiles] = useState<Screensaver[] | null>(null);
  const [albums, setAlbums] = useState<TvAlbum[]>([]);
  const [albumsError, setAlbumsError] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const { status, run, setStatus } = useAction();

  const load = useCallback(() => {
    api.listScreensavers().then(setProfiles).catch((cause) => {
      setProfiles([]);
      setStatus({ tone: 'error', message: cause instanceof ApiError ? cause.message : String(cause) });
    });
  }, [setStatus]);

  useEffect(() => {
    load();
    tvHub.listAlbums().then(setAlbums).catch((cause) =>
      setAlbumsError(`Could not list the albums: ${cause instanceof ApiError ? cause.message : String(cause)}`));
  }, [load]);

  const remove = async (profile: Screensaver) => {
    if (!(await confirmDialog({ title: `Delete the screensaver “${isolate(profile.name)}”?`, action: 'Delete' }))) return;
    run('Deleting…', async () => {
      await api.deleteScreensaver(profile.id);
      load();
      return 'Deleted.';
    });
  };

  if (profiles === null) return <Empty>Loading screensavers…</Empty>;
  return (
    <>
      {profiles.map((profile) => (
        <Section
          key={profile.id}
          title={profile.name}
          hint={[
            profile.enabled ? `Starts after ${minutes(profile.start_after_minutes)}` : 'Off',
            profile.used_by.length
              ? `Used by ${profile.used_by.map((u) => u.name).join(', ')}`
              : profile.id === 'default' ? 'Every screen without its own' : 'Not used yet',
          ].join(' · ')}
          actions={profile.id !== 'default'
            ? <Button size="sm" variant="danger" disabled={profile.used_by.length > 0} onClick={() => remove(profile)}>Delete</Button>
            : null}
        >
          <ProfileForm
            initial={bodyOf(profile)}
            albums={albums}
            albumsError={albumsError}
            saveLabel="Save"
            onSave={async (body) => { await api.updateScreensaver(profile.id, body); load(); }}
          />
        </Section>
      ))}
      <Section title="Another screensaver" hint="For screens that should show different photos or timings. Pick it on that screen's page.">
        {adding ? (
          <ProfileForm
            initial={BLANK}
            albums={albums}
            albumsError={albumsError}
            saveLabel="Create"
            onCancel={() => setAdding(false)}
            onSave={async (body) => {
              await api.createScreensaver(body);
              setAdding(false);
              load();
              // The form is gone, so the page says it.
              setStatus({ tone: 'ok', message: `“${isolate(body.name.trim())}” created. Pick it on a screen's page.` });
            }}
          />
        ) : (
          <Button onClick={() => { setStatus(null); setAdding(true); }}>New screensaver</Button>
        )}
        <Status status={status} />
      </Section>
    </>
  );
}

/** The screensaver picker for a wall's or a TV's own page. */
export function ScreensaverPicker({ value, onChange }: { value: string | null | undefined; onChange: (id: string) => void }) {
  const [profiles, setProfiles] = useState<Screensaver[]>([]);
  useEffect(() => { api.listScreensavers().then(setProfiles).catch(() => undefined); }, []);
  return (
    <Field label="Screensaver" hint="Photos and timings are set in Design → Screensavers.">
      <Select value={value || 'default'} onChange={(e) => onChange(e.target.value)}>
        {profiles.map((p) => <option key={p.id} value={p.id}>{p.name}{p.enabled ? '' : ' (off)'}</option>)}
      </Select>
    </Field>
  );
}

/** A compact screensaver choice for a row in the Screens list; saves on change. */
export function ScreensaverSelect({ label, profiles, value, onChange, disabled }: {
  label: string;
  profiles: Screensaver[];
  value: string | null | undefined;
  onChange: (id: string) => void;
  disabled?: boolean;
}) {
  return (
    <Select aria-label={label} value={value || 'default'} disabled={disabled} onChange={(e) => onChange(e.target.value)}>
      {profiles.map((p) => <option key={p.id} value={p.id}>{p.name}{p.enabled ? '' : ' (off)'}</option>)}
    </Select>
  );
}
