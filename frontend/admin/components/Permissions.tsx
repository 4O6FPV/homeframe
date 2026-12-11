/**
 * Permissions (People → Permissions): who may do what on the screens
 * (docs/PERMISSIONS.md). A profile for each screen and each person, the Kid,
 * Guest and Simple profiles' options (Kid's and Guest's scoped voice, #68),
 * Preview as, and the last refusals.
 *
 * Nothing changes until something here does: every screen and person is Adult
 * until given another profile. The hard rule is not an option here because it
 * is not an option anywhere: Kid and Guest are never offered locks, the alarm,
 * the garage, nor scripts and scenes as a kind, and the server refuses a record
 * that asks. Particular scenes and scripts can be approved for Kid and Guest
 * (#65): one list per profile, for taps and voice, each checked against Home
 * Assistant and shown refused, with why, when it touches a lock or a door.
 */

import { useCallback, useEffect, useMemo, useState } from 'react';

import {
  api, ApiError,
  type Assignment, type DashboardSummary, type GrantCapability, type Hours, type IntercomLevel, type MusicLevel, type PermissionScreen, type PermissionsConfig,
  type PermissionsView, type ProfileId, type ProfileOptions, type SceneStatus, type SentenceAutomation, type VoiceCategory, type VoiceOptions,
} from '../api';
import { isolate } from '../../src/core/format.js';
import { formatLocale, t } from '../../src/core/i18n.js';
import { StatusLine, useAction } from './action';
import { Section } from './Shell';
import { Button, Check, Empty, EmptyState, Field, FieldGroup, Input, Note, Select, Status, Table } from './ui/ad';
import { ViewAsPanel } from './ViewAs';
import { TemporaryAccess, WhoCanDoWhat } from './WhoCanDoWhat';

const RESTRICTED: ProfileId[] = ['kid', 'guest', 'simple'];

/** A matrix cell's "Give for a while" (#126): who and what the grant form starts with. */
interface GrantAsk {
  to: string;
  capability: GrantCapability;
  nonce: number;
}

/** The scoped voice's categories and defaults, for a server that sends none (#68). */
const VOICE_CATEGORIES: VoiceCategory[] = [
  'lights', 'fans', 'covers', 'climate', 'timers', 'weather', 'time', 'music', 'lists', 'messages',
  'cameras',
];
const VOICE_DEFAULTS: Record<string, VoiceCategory[]> = {
  kid: ['lights', 'timers', 'weather', 'time', 'music', 'messages'],
  guest: ['lights', 'timers', 'weather', 'time', 'music'],
};

/** Scene and script ids, as typed (one per line or comma), tidied. */
function sceneIds(text: string): string[] {
  return [...new Set(text.split(/[\s,]+/).map((s) => s.trim().toLowerCase()).filter(Boolean))];
}

export const profileName = (id: string) => t(`admin.permissions.profile.${id}`);

/** An assignment as stored: its last day only for a Guest, music only when chosen (#67);
 *  a person's own rooms, and an Adult tablet's unknown voices (#126), only when chosen. */
function tidy(a: Assignment): Assignment {
  return {
    profile: a.profile,
    ...(a.profile === 'guest' && a.expires ? { expires: a.expires } : {}),
    ...(a.music ? { music: a.music } : {}),
    ...(a.play_next ? { play_next: true } : {}),
    ...(a.rooms?.length ? { rooms: [...a.rooms] } : {}),
    ...(a.unknown_voice && (a.profile === 'adult' || a.profile === 'admin') ? { unknown_voice: a.unknown_voice } : {}),
  };
}

/** An Adult with nothing else chosen: the default, not stored. */
const isDefault = (a: Assignment) => a.profile === 'adult' && (!a.music || a.music === 'full') && !a.play_next
  && !a.rooms?.length && !a.unknown_voice;

/** A config the server and this page can compare: no stored Adult. */
function clean(config: PermissionsConfig): PermissionsConfig {
  const keep = (rows: PermissionsConfig['screens']) => Object.fromEntries(
    Object.entries(rows).filter(([, a]) => !isDefault(a)).map(([key, a]) => [key, tidy(a)]),
  );
  // A person with no override left is not stored (#150); a server before
  // overrides is sent none.
  const overrides = config.overrides === undefined ? {} : {
    overrides: Object.fromEntries(Object.entries(config.overrides).filter(([, mine]) => Object.keys(mine).length)),
  };
  return { ...config, screens: keep(config.screens), people: keep(config.people), ...overrides };
}

const MUSIC: MusicLevel[] = ['full', 'queue', 'none'];
const INTERCOM: IntercomLevel[] = ['everyone', 'rooms', 'none'];
/** Whom a profile calls as it comes, for a server that does not say (#197). */
const INTERCOM_AS_IT_COMES: Partial<Record<ProfileId, IntercomLevel>> = { kid: 'rooms', guest: 'none' };

/** A profile's music as it comes, or as its options set it. */
function profileMusic(view: PermissionsView, draft: PermissionsConfig, profile: ProfileId): MusicLevel {
  return draft.options[profile]?.music ?? view.profiles.find((p) => p.id === profile)?.music ?? 'full';
}

/** Music for a screen or a person (#67): the profile's, or full, queue only or none. */
function MusicSelect({ value, fallback, onChange, label, id }: {
  value: MusicLevel | null | undefined; fallback: MusicLevel; onChange: (next: MusicLevel | null) => void;
  label: string; id: string;
}) {
  return (
    <Select id={id} aria-label={label} value={value ?? ''}
      onChange={(event) => onChange((event.target.value || null) as MusicLevel | null)}>
      <option value="">{t('admin.permissions.music.default', { level: t(`admin.permissions.music.${fallback}`) })}</option>
      {MUSIC.map((level) => <option key={level} value={level}>{t(`admin.permissions.music.${level}`)}</option>)}
    </Select>
  );
}

function ProfileSelect({ value, onChange, label, id }: {
  value: ProfileId; onChange: (next: ProfileId) => void; label: string; id: string;
}) {
  return (
    <Select id={id} aria-label={label} value={value} onChange={(event) => onChange(event.target.value as ProfileId)}>
      {(['adult', 'kid', 'guest', 'simple', 'admin'] as ProfileId[]).map((p) => (
        <option key={p} value={p}>{profileName(p)}</option>
      ))}
    </Select>
  );
}

function Screens({ view, draft, setDraft, onPreview }: {
  view: PermissionsView; draft: PermissionsConfig;
  setDraft: (next: PermissionsConfig) => void; onPreview: (screen: PermissionScreen) => void;
}) {
  const roomName = (id: string | null) => view.rooms.find((r) => r.id === id)?.name ?? '';
  const change = (key: string, next: Partial<Assignment>) => {
    const now = draft.screens[key] ?? { profile: 'adult' as ProfileId };
    setDraft({ ...draft, screens: { ...draft.screens, [key]: tidy({ ...now, ...next }) } });
  };
  const set = (key: string, profile: ProfileId, expires?: string | null) => change(key, { profile, expires });
  return (
    <Section id="permissions-screens" title={t('admin.permissions.screens.title')} hint={t('admin.permissions.screens.hint')}>
      <Table>
        <thead>
          <tr>
            <th scope="col">{t('admin.permissions.col.screen')}</th>
            <th scope="col">{t('admin.permissions.col.profile')}</th>
            <th scope="col">{t('admin.permissions.col.ends')}</th>
            <th scope="col">{t('admin.permissions.col.music')}</th>
            <th scope="col" className="hda-table__hug"><span className="sr-only">{t('admin.permissions.col.preview')}</span></th>
          </tr>
        </thead>
        <tbody>
          {view.screens.map((screen) => {
            const now = draft.screens[screen.key] ?? { profile: 'adult' as ProfileId };
            const ended = now.profile === 'guest' && now.expires && now.expires < view.today;
            const name = screen.kind === 'visitors' ? t('admin.permissions.visitors') : screen.name;
            const music = now.music ?? profileMusic(view, draft, now.profile);
            return (
              <tr key={screen.key}>
                <td dir="auto">
                  {screen.kind === 'visitors' ? t('admin.permissions.visitors') : screen.name}
                  <span className="block text-sm text-ink-2">
                    {screen.kind === 'visitors' ? t('admin.permissions.visitorsHint')
                      : screen.room ? roomName(screen.room) || screen.room : t('admin.permissions.noRoom')}
                  </span>
                </td>
                <td>
                  <ProfileSelect id={`permissions-screen-${screen.key}`} value={now.profile}
                    label={t('admin.permissions.profileFor', { name: screen.kind === 'visitors' ? t('admin.permissions.visitors') : screen.name })}
                    onChange={(profile) => set(screen.key, profile, now.expires)} />
                </td>
                <td>
                  {now.profile === 'guest' ? (
                    <div className="grid gap-xs">
                      <Input type="date" size="sm" value={now.expires ?? ''} min={view.today}
                        aria-label={t('admin.permissions.lastDayFor', { name: screen.name })}
                        onChange={(event) => set(screen.key, 'guest', event.target.value || null)} />
                      {ended ? <span className="text-sm text-alert">{t('admin.permissions.ended')}</span> : null}
                    </div>
                  ) : <span className="text-ink-2">{t('admin.permissions.never')}</span>}
                </td>
                <td>
                  <div className="grid gap-xs">
                    <MusicSelect id={`permissions-screen-music-${screen.key}`} value={now.music}
                      fallback={profileMusic(view, draft, now.profile)}
                      label={t('admin.permissions.musicFor', { name })}
                      onChange={(level) => change(screen.key, { music: level, play_next: level === 'full' || level === 'none' ? false : now.play_next })} />
                    {music === 'queue' ? (
                      <Check id={`permissions-screen-next-${screen.key}`} label={t('admin.permissions.playNext')}
                        aria-label={t('admin.permissions.playNextFor', { name })}
                        checked={Boolean(now.play_next)}
                        onChange={(event) => change(screen.key, { play_next: event.target.checked })} />
                    ) : null}
                    {screen.kind === 'panel' && (now.profile === 'adult' || now.profile === 'admin') ? (
                      <>
                        <Select id={`permissions-screen-unknown-${screen.key}`}
                          aria-label={t('admin.permissions.unknownVoice.labelFor', { name })}
                          value={now.unknown_voice ?? ''}
                          onChange={(event) => change(screen.key, {
                            unknown_voice: (event.target.value || null) as Assignment['unknown_voice'],
                          })}>
                          <option value="">{t('admin.permissions.unknownVoice.off')}</option>
                          <option value="kid">{t('admin.permissions.unknownVoice.as', { profile: profileName('kid') })}</option>
                          <option value="guest">{t('admin.permissions.unknownVoice.as', { profile: profileName('guest') })}</option>
                        </Select>
                        {now.unknown_voice && !draft.voice_speaker_entity ? (
                          <span className="text-sm text-alert">{t('admin.permissions.unknownVoice.needsId')}</span>
                        ) : null}
                      </>
                    ) : null}
                  </div>
                </td>
                <td className="hda-table__hug">
                  <Button size="sm" disabled={!screen.board_id || now.profile === 'adult' || now.profile === 'admin'}
                    aria-label={t('admin.permissions.previewNamed', { name: screen.name })}
                    onClick={() => onPreview(screen)}>
                    {t('admin.permissions.preview')}
                  </Button>
                </td>
              </tr>
            );
          })}
        </tbody>
      </Table>
    </Section>
  );
}

function People({ view, draft, setDraft }: {
  view: PermissionsView; draft: PermissionsConfig; setDraft: (next: PermissionsConfig) => void;
}) {
  return (
    <Section id="permissions-people" title={t('admin.permissions.people.title')} hint={t('admin.permissions.people.hint')}>
      {view.people.length === 0 ? (
        <EmptyState title={t('admin.permissions.people.noneTitle')}
          action={<a className="hda-btn" href="#/people">{t('admin.permissions.people.goPeople')}</a>}>
          {t('admin.permissions.people.none')}
        </EmptyState>
      ) : (
        <Table>
          <thead>
            <tr>
              <th scope="col">{t('admin.permissions.col.person')}</th>
              <th scope="col">{t('admin.permissions.col.profile')}</th>
              <th scope="col">{t('admin.permissions.col.music')}</th>
            </tr>
          </thead>
          <tbody>
            {view.people.map((person) => {
              const now = draft.people[person.id] ?? { profile: 'adult' as ProfileId };
              return (
                <tr key={person.id}>
                  <td dir="auto">
                    {person.name}
                    <span className="block text-sm text-ink-2">
                      {person.accounts.length
                        ? t('admin.permissions.signsInAs', { accounts: person.accounts.map(isolate).join(', ') })
                        : person.kid ? t('admin.permissions.kidNoSignIn') : t('admin.permissions.noAccount')}
                    </span>
                  </td>
                  <td>
                    <ProfileSelect id={`permissions-person-${person.id}`} value={now.profile}
                      label={t('admin.permissions.profileFor', { name: person.name })}
                      onChange={(profile) => setDraft({ ...draft, people: { ...draft.people, [person.id]: tidy({ ...now, profile }) } })} />
                  </td>
                  <td>
                    <MusicSelect id={`permissions-person-music-${person.id}`} value={now.music}
                      fallback={profileMusic(view, draft, now.profile)}
                      label={t('admin.permissions.musicFor', { name: person.name })}
                      onChange={(music) => setDraft({ ...draft, people: { ...draft.people, [person.id]: tidy({ ...now, music }) } })} />
                  </td>
                </tr>
              );
            })}
          </tbody>
        </Table>
      )}
    </Section>
  );
}

function HoursEditor({ hours, onChange, id }: { hours: Hours[]; onChange: (next: Hours[]) => void; id: string }) {
  return (
    <FieldGroup legend={t('admin.permissions.hours.legend')} hint={t('admin.permissions.hours.hint')}>
      {hours.length === 0 ? <p className="text-sm text-ink-2">{t('admin.permissions.hours.any')}</p> : null}
      {hours.map((window, index) => (
        <div key={index} className="hda-row">
          <Field label={t('admin.permissions.hours.from')}>
            <Input id={`${id}-start-${index}`} type="time" size="sm" value={window.start}
              onChange={(event) => onChange(hours.map((h, i) => (i === index ? { ...h, start: event.target.value } : h)))} />
          </Field>
          <Field label={t('admin.permissions.hours.until')}>
            <Input id={`${id}-end-${index}`} type="time" size="sm" value={window.end}
              onChange={(event) => onChange(hours.map((h, i) => (i === index ? { ...h, end: event.target.value } : h)))} />
          </Field>
          <Button size="sm" variant="quiet" aria-label={t('admin.permissions.hours.removeNamed', { start: window.start, end: window.end })}
            onClick={() => onChange(hours.filter((_, i) => i !== index))}>
            {t('admin.permissions.hours.remove')}
          </Button>
        </div>
      ))}
      <div className="hda-row">
        <Button size="sm" onClick={() => onChange([...hours, { start: '16:00', end: '19:30' }])}>
          {t('admin.permissions.hours.add')}
        </Button>
      </div>
    </FieldGroup>
  );
}

/**
 * A Kid or Guest profile's voice assistant (#68): on or off, what it may do by
 * category, and (Kid) a grown-up's voice. The scenes and scripts it may run are
 * the profile's approved list (ScenesEditor, #65).
 * What it never does is said, not offered.
 */
function VoiceEditor({ view, voice, profile, onChange }: {
  view: PermissionsView; voice: VoiceOptions; profile: ProfileId; onChange: (next: VoiceOptions) => void;
}) {
  const categories = view.voice?.categories ?? VOICE_CATEGORIES;
  const defaults = view.voice?.defaults?.[profile] ?? VOICE_DEFAULTS[profile] ?? [];
  const allow = voice.allow ?? defaults;
  const enabled = voice.enabled ?? true;
  const id = `permissions-${profile}-voice`;
  const name = profileName(profile);
  return (
    <FieldGroup legend={t('admin.permissions.voice.legend')} hint={t('admin.permissions.voice.hint')}>
      <Check id={`${id}-on`} label={t('admin.permissions.voice.on')}
        aria-label={t('admin.permissions.voice.onFor', { profile: name })}
        checked={enabled} onChange={(event) => onChange({ ...voice, enabled: event.target.checked })} />
      {enabled ? (
        <>
          {categories.map((category) => (
            <Check key={category} id={`${id}-${category}`} label={t(`admin.permissions.voice.category.${category}`)}
              checked={allow.includes(category)}
              onChange={(event) => onChange({
                ...voice,
                allow: event.target.checked ? [...allow, category] : allow.filter((c) => c !== category),
              })} />
          ))}
          <p className="text-sm text-ink-2">{t('admin.permissions.voice.scenes')}</p>
          {profile === 'kid' ? (
            <>
              <Check id={`${id}-adult`} label={t('admin.permissions.voice.adultVoice')}
                checked={Boolean(voice.adult_voice)}
                onChange={(event) => onChange({ ...voice, adult_voice: event.target.checked })} />
              <p className="text-sm text-ink-2">{t('admin.permissions.voice.adultVoiceHint')}</p>
            </>
          ) : null}
          <p className="text-sm text-ink-2">{t('admin.permissions.voice.never')}</p>
        </>
      ) : <p className="text-sm text-ink-2">{t('admin.permissions.voice.offHint')}</p>}
    </FieldGroup>
  );
}

/** An approved scene's or script's last check, in words (#65). */
function sceneVerdict(status: SceneStatus | undefined): { tone: 'ok' | 'alert'; text: string } {
  if (!status) return { tone: 'alert', text: t('admin.permissions.scenes.unsaved') };
  if (status.ok) return { tone: 'ok', text: t('admin.permissions.scenes.ok') };
  const touches = status.touches
    ? (status.touches_name && status.touches_name !== status.touches
      ? `${status.touches_name} (${status.touches})` : status.touches)
    : '';
  const why = t(`admin.permissions.scenes.why.${status.why ?? 'offline'}`, { touches });
  const via = status.via.length ? ` ${t('admin.permissions.scenes.via', { via: status.via.join(' → ') })}` : '';
  return { tone: 'alert', text: `${why}${via}` };
}

/**
 * The scenes and scripts an admin approved for Kid or Guest (#65): one list,
 * for the screens' taps and the scoped voice. Each one's last check against
 * Home Assistant is said under it.
 */
function ScenesEditor({ view, scenes, profile, onChange }: {
  view: PermissionsView; scenes: string[]; profile: ProfileId; onChange: (next: string[]) => void;
}) {
  const [text, setText] = useState(scenes.join(', '));
  const id = `permissions-${profile}-scenes`;
  return (
    <FieldGroup legend={t('admin.permissions.scenes.legend')} hint={t('admin.permissions.scenes.hint')}>
      <Field label={t('admin.permissions.scenes.label')} hint={t('admin.permissions.scenes.idsHint')}>
        <Input id={id} size="sm" value={text}
          onChange={(event) => {
            setText(event.target.value);
            onChange(sceneIds(event.target.value));
          }} />
      </Field>
      {scenes.length ? (
        <ul className="m-0 grid list-none gap-xs p-0" aria-label={t('admin.permissions.scenes.checks', { profile: profileName(profile) })}>
          {scenes.map((scene) => {
            const status = view.scenes?.[scene];
            const verdict = sceneVerdict(status);
            return (
              <li key={scene} className="grid" data-scene={scene}>
                <span dir="auto">{status?.name && status.name !== scene ? `${status.name} · ${scene}` : scene}</span>
                <span className={`text-sm ${verdict.tone === 'ok' ? 'text-ink-2' : 'text-alert'}`}>{verdict.text}</span>
              </li>
            );
          })}
        </ul>
      ) : null}
    </FieldGroup>
  );
}

function Options({ view, draft, setDraft, profile }: {
  view: PermissionsView; draft: PermissionsConfig; setDraft: (next: PermissionsConfig) => void; profile: ProfileId;
}) {
  const info = view.profiles.find((p) => p.id === profile);
  const options: ProfileOptions = draft.options[profile] ?? {};
  const kinds = options.kinds ?? info?.kinds ?? view.kinds.map((k) => k.id);
  const offered = view.kinds.filter((k) => !k.forbidden_for.includes(profile));
  const set = (next: ProfileOptions) => setDraft({ ...draft, options: { ...draft.options, [profile]: { ...options, ...next } } });
  const everyRoom = options.rooms == null && profile !== 'guest';
  const rooms = options.rooms ?? [];
  const here = options.here ?? profile === 'guest';
  const id = `permissions-${profile}`;
  return (
    <div className="grid gap-md" role="group" aria-labelledby={`${id}-title`}>
      <h3 className="hda-h3" id={`${id}-title`}>{profileName(profile)}</h3>
      <p className="text-sm text-ink-2">{t(`admin.permissions.about.${profile}`)}</p>
      {info?.never_locks ? (
        <Note tone="accent">{t('admin.permissions.neverLocks')}</Note>
      ) : null}
      <FieldGroup legend={t('admin.permissions.kinds.legend')}>
        {offered.map((kind) => (
          <Check key={kind.id} id={`${id}-kind-${kind.id}`} label={t(`admin.permissions.kind.${kind.id}`)}
            checked={kinds.includes(kind.id)}
            onChange={(event) => set({ kinds: event.target.checked ? [...kinds, kind.id] : kinds.filter((k) => k !== kind.id) })} />
        ))}
      </FieldGroup>
      <FieldGroup legend={t('admin.permissions.rooms.legend')} hint={t('admin.permissions.rooms.hint')}>
        <Check id={`${id}-every-room`} label={t('admin.permissions.rooms.every')} checked={everyRoom}
          onChange={(event) => set({ rooms: event.target.checked ? null : [] })} />
        {!everyRoom ? view.rooms.map((room) => (
          <Check key={room.id} id={`${id}-room-${room.id}`} label={room.name} checked={rooms.includes(room.id)}
            onChange={(event) => set({ rooms: event.target.checked ? [...rooms, room.id] : rooms.filter((r) => r !== room.id) })} />
        )) : null}
        {!everyRoom ? (
          <Check id={`${id}-here`} label={t('admin.permissions.rooms.here')} checked={here}
            onChange={(event) => set({ here: event.target.checked })} />
        ) : null}
      </FieldGroup>
      <Field label={t('admin.permissions.music.legend')} hint={t('admin.permissions.music.hint')}>
        <MusicSelect id={`${id}-music`} value={options.music}
          fallback={view.profiles.find((p) => p.id === profile)?.music ?? 'full'}
          label={t('admin.permissions.musicFor', { name: profileName(profile) })}
          onChange={(music) => set({ music })} />
      </Field>
      <Field label={t('admin.permissions.intercom.legend')} hint={t('admin.permissions.intercom.hint')}>
        <Select id={`${id}-intercom`} aria-label={t('admin.permissions.intercomFor', { name: profileName(profile) })}
          value={options.intercom ?? ''}
          onChange={(event) => set({ intercom: (event.target.value || null) as IntercomLevel | null })}>
          <option value="">
            {t('admin.permissions.intercom.default', {
              level: t(`admin.permissions.intercom.${info?.intercom ?? INTERCOM_AS_IT_COMES[profile] ?? 'everyone'}`),
            })}
          </option>
          {INTERCOM.map((level) => <option key={level} value={level}>{t(`admin.permissions.intercom.${level}`)}</option>)}
        </Select>
      </Field>
      {profile === 'kid' ? (
        <HoursEditor id={`${id}-hours`} hours={options.media_hours ?? []} onChange={(media_hours) => set({ media_hours })} />
      ) : null}
      {profile === 'kid' || profile === 'guest' ? (
        <>
          <ScenesEditor view={view} profile={profile}
            scenes={[...new Set([...(options.scenes ?? []), ...(options.voice?.scenes ?? [])])]}
            onChange={(scenes) => set({ scenes, ...(options.voice?.scenes?.length ? { voice: { ...options.voice, scenes: [] } } : {}) })} />
          <VoiceEditor view={view} voice={options.voice ?? {}} profile={profile}
            onChange={(voice) => set({ voice })} />
        </>
      ) : null}
      {profile === 'simple' ? (
        <>
          <Check id="permissions-simple-locks" label={t('admin.permissions.simpleLocks')} checked={draft.simple_locks}
            onChange={(event) => setDraft({ ...draft, simple_locks: event.target.checked })} />
          {draft.simple_locks ? <Note tone="alert">{t('admin.permissions.simpleLocksWarning')}</Note> : null}
        </>
      ) : null}
    </div>
  );
}

/** "Queue only" music's house-wide rules (#67): how many guest songs may wait, and the hosts' badges. */
function GuestMusic({ draft, setDraft }: { draft: PermissionsConfig; setDraft: (next: PermissionsConfig) => void }) {
  return (
    <Section id="permissions-guest-music" title={t('admin.permissions.guestMusic.title')} hint={t('admin.permissions.guestMusic.hint')}>
      <Field label={t('admin.permissions.guestMusic.limit')} hint={t('admin.permissions.guestMusic.limitHint')}>
        <Input id="permissions-guest-limit" type="number" size="sm" min={1} max={50}
          value={String(draft.guest_queue_limit ?? 3)}
          onChange={(event) => {
            const next = Math.round(Number(event.target.value));
            if (Number.isFinite(next) && next >= 1 && next <= 50) setDraft({ ...draft, guest_queue_limit: next });
          }} />
      </Field>
      <Check id="permissions-guest-badges" label={t('admin.permissions.guestMusic.badges')}
        checked={Boolean(draft.guest_badges)}
        onChange={(event) => setDraft({ ...draft, guest_badges: event.target.checked })} />
      <p className="text-sm text-ink-2">{t('admin.permissions.guestMusic.badgesHint')}</p>
    </Section>
  );
}

/**
 * The scoped voice, house-wide (#68): the house's voice ID for a grown-up's
 * voice on a Kid screen, and how each Kid or Guest tablet's voice works now.
 */
function VoiceHouse({ view, draft, setDraft }: {
  view: PermissionsView; draft: PermissionsConfig; setDraft: (next: PermissionsConfig) => void;
}) {
  const tablets = view.voice?.tablets ?? [];
  const problem = view.voice?.integration?.problem;
  const state = (mode: string, why: string | null) =>
    mode === 'scoped' ? t('admin.permissions.voice.state.scoped') : t(`admin.permissions.voice.state.${why ?? 'routing'}`);
  return (
    <Section id="permissions-voice" title={t('admin.permissions.voice.title')} hint={t('admin.permissions.voice.houseHint')}>
      {problem ? <Note tone="alert">{t('admin.permissions.voice.problem', { problem })}</Note> : null}
      {tablets.length ? (
        <ul className="m-0 grid list-none gap-xs p-0" aria-label={t('admin.permissions.voice.tablets')}>
          {tablets.map((tablet) => (
            <li key={tablet.key} className="grid">
              <span dir="auto">{tablet.name} · {profileName(tablet.profile ?? 'guest')}</span>
              <span className={`text-sm ${tablet.mode === 'scoped' ? 'text-ink-2' : 'text-alert'}`}>{state(tablet.mode, tablet.why)}</span>
            </li>
          ))}
        </ul>
      ) : <p className="text-sm text-ink-2">{t('admin.permissions.voice.noTablets')}</p>}
      <SentenceAutomations view={view} />
      <Field label={t('admin.permissions.voice.speaker')} hint={t('admin.permissions.voice.speakerHint')}>
        <Input id="permissions-voice-speaker" size="sm" value={draft.voice_speaker_entity ?? ''}
          onChange={(event) => setDraft({ ...draft, voice_speaker_entity: event.target.value.trim() })} />
      </Field>
    </Section>
  );
}

/** What only the grown-ups' devices may run: the condition to add in Home Assistant (never translated). */
const DEVICE_CONDITION = "{{ trigger.device_id in ['DEVICE_ID'] }}";

/**
 * Sentence automations a Kid or Guest tablet's voice would still run (#109):
 * Home Assistant runs them before the scoped assistant is asked. Each one
 * that reaches a lock, the alarm, a garage door, a gate or a door (or that
 * Homeframe could not read), with the fix.
 */
function SentenceAutomations({ view }: { view: PermissionsView }) {
  const found = view.voice?.sentence_automations?.automations ?? [];
  if (!found.length) return null;
  const why = (a: SentenceAutomation) => (a.why === 'sensitive'
    ? t('admin.permissions.voice.sentences.why.sensitive', {
      touches: a.touches_name && a.touches_name !== a.touches ? `${a.touches_name} (${a.touches})` : a.touches ?? '',
    })
    : t('admin.permissions.voice.sentences.why.unreadable'));
  return (
    <div className="grid gap-xs" data-testid="permissions-voice-sentences">
      <Note tone="alert">{t('admin.permissions.voice.sentences.warning')}</Note>
      <ul className="m-0 grid list-none gap-xs p-0" aria-label={t('admin.permissions.voice.sentences.list')}>
        {found.map((a) => (
          <li key={a.entity_id} className="grid">
            <span dir="auto">{a.name}</span>
            {a.sentences.length ? (
              <span className="text-sm text-ink-2" dir="auto">{t('admin.permissions.voice.sentences.heard', { sentences: a.sentences.join(' · ') })}</span>
            ) : null}
            <span className="text-sm text-alert" dir="auto">{why(a)}</span>
          </li>
        ))}
      </ul>
      <p className="m-0 text-sm text-ink-2">{t('admin.permissions.voice.sentences.fix')}</p>
      <code className="hda-id" dir="ltr">{DEVICE_CONDITION}</code>
      <p className="m-0 text-sm text-ink-2">{t('admin.permissions.voice.sentences.fixWhere')}</p>
    </div>
  );
}

function Refusals({ view }: { view: PermissionsView }) {
  const when = (iso: string | null) => (iso ? new Date(iso).toLocaleString(formatLocale(), { dateStyle: 'medium', timeStyle: 'short' }) : '');
  return (
    <Section id="permissions-refusals" title={t('admin.permissions.refusals.title')} hint={t('admin.permissions.refusals.hint')}>
      {view.refusals.length === 0 ? <Empty nothingToDo>{t('admin.permissions.refusals.none')}</Empty> : (
        <ul className="m-0 grid list-none gap-xs p-0">
          {view.refusals.map((r, i) => (
            <li key={`${r.at}-${i}`} className="grid">
              <span dir="auto">{r.sentence}</span>
              <span className="text-sm text-ink-2">{when(r.at)}</span>
            </li>
          ))}
        </ul>
      )}
    </Section>
  );
}

export function Permissions({ dashboards = [] }: { dashboards?: DashboardSummary[] }) {
  const [view, setView] = useState<PermissionsView | null>(null);
  const [draft, setDraft] = useState<PermissionsConfig | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [preview, setPreview] = useState<{ board: string; name: string; as: string; label: string } | null>(null);
  const [previewBoard, setPreviewBoard] = useState('');
  const [ask, setAsk] = useState(null as GrantAsk | null);
  const { status, run, busy } = useAction();

  const load = useCallback(() => {
    setError(null);
    api.getPermissions()
      .then((next) => { setView(next); setDraft(next.config); })
      .catch((problem) => setError((problem as ApiError).message));
  }, []);
  useEffect(load, [load]);

  const dirty = useMemo(
    () => Boolean(view && draft && JSON.stringify(clean(draft)) !== JSON.stringify(clean(view.config))),
    [view, draft],
  );
  const boards = dashboards.filter((d) => d.published);

  if (error) {
    return (
      <div className="hda-row">
        <Status status={{ tone: 'error', message: t('admin.permissions.loadFailed', { error }) }} className="hda-grow" />
        <Button onClick={load}>{t('admin.permissions.tryAgain')}</Button>
      </div>
    );
  }
  if (!view || !draft) return null;

  const giveFrom = (to: string, capability: GrantCapability) =>
    setAsk((last) => ({ to, capability, nonce: (last?.nonce ?? 0) + 1 }));
  const save = () =>
    run(t('admin.permissions.saving'), async () => {
      const next = await api.savePermissions(clean(draft));
      setView(next);
      setDraft(next.config);
      return t('admin.permissions.saved');
    });
  const restricted = [...Object.values(draft.screens), ...Object.values(draft.people)]
    .some((a) => RESTRICTED.includes(a.profile));
  const chosenBoard = previewBoard || boards[0]?.id || '';

  return (
    <>
      <Section id="permissions" title={t('admin.permissions.title')} hint={t('admin.permissions.hint')}
        actions={<Button variant="primary" disabled={!dirty || busy} state={busy ? 'loading' : 'idle'} onClick={save}>{t('admin.permissions.save')}</Button>}>
        {!restricted ? <Note>{t('admin.permissions.allAdult')}</Note> : null}
        <StatusLine status={status} />
      </Section>
      <WhoCanDoWhat view={view} draft={draft} setDraft={setDraft} dirty={dirty} onGive={giveFrom} />
      {view.grants ? (
        <TemporaryAccess view={view} ask={ask}
          setView={(next) => { setView(next); setDraft((d) => (d && !dirty ? next.config : d)); }} />
      ) : null}
      <Screens view={view} draft={draft} setDraft={setDraft}
        onPreview={(screen) => screen.board_id && setPreview({
          board: screen.board_id, name: screen.name, as: screen.key,
          label: t('admin.permissions.previewAs', { profile: profileName((draft.screens[screen.key] ?? { profile: 'adult' }).profile) }),
        })} />
      <People view={view} draft={draft} setDraft={setDraft} />
      <Section id="permissions-options" title={t('admin.permissions.options.title')} hint={t('admin.permissions.options.hint')}>
        {RESTRICTED.map((profile) => <Options key={profile} view={view} draft={draft} setDraft={setDraft} profile={profile} />)}
        {boards.length ? (
          <FieldGroup legend={t('admin.permissions.previewBoard.legend')} hint={t('admin.permissions.previewBoard.hint')}>
            <Field label={t('admin.permissions.previewBoard.board')}>
              <Select id="permissions-preview-board" value={chosenBoard} onChange={(event) => setPreviewBoard(event.target.value)}>
                {boards.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
              </Select>
            </Field>
            <div className="hda-row">
              {RESTRICTED.map((profile) => (
                <Button key={profile} size="sm" onClick={() => setPreview({
                  board: chosenBoard, name: boards.find((b) => b.id === chosenBoard)?.name ?? chosenBoard, as: profile,
                  label: t('admin.permissions.previewAs', { profile: profileName(profile) }),
                })}>
                  {t('admin.permissions.previewAs', { profile: profileName(profile) })}
                </Button>
              ))}
            </div>
            {dirty ? <p className="text-sm text-ink-2">{t('admin.permissions.previewSaved')}</p> : null}
          </FieldGroup>
        ) : null}
      </Section>
      <GuestMusic draft={draft} setDraft={setDraft} />
      <VoiceHouse view={view} draft={draft} setDraft={setDraft} />
      <Refusals view={view} />
      {preview ? (
        <ViewAsPanel dashboard={{ id: preview.board, name: preview.name }} profile={undefined}
          as={preview.as} asLabel={preview.label} onClose={() => setPreview(null)} />
      ) : null}
    </>
  );
}
