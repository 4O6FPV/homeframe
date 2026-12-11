/**
 * Who can do what, and temporary access (#126, docs/PERMISSIONS.md).
 *
 * `WhoCanDoWhat` is the matrix: every person and every screen against the
 * capabilities an admin thinks in (rooms and lights, climate, cameras, locks
 * and the garage, the alarm, music, the calendar, admin). Each cell is the
 * server's own answer (backend permissions/matrix.py reads the same policy the
 * check does), and each row says it in plain words. An unsaved change on this
 * page is previewed: the server works the matrix out for the draft without
 * saving it. The row edits what decides it: the profile, a person's own rooms,
 * and, per cell, a temporary grant.
 *
 * A person's row also holds their overrides (#150): one kind of thing always
 * allowed or never allowed for that one person, whatever their profile says.
 * A cell an override decides says so, each override is listed with Clear,
 * and they are saved (and previewed) with the rest of the page. Never
 * allowed wins wherever rules meet; the server refuses an override for a
 * lock, the alarm, a garage door, a scene or a script.
 *
 * `TemporaryAccess` gives a person or a screen something until a time and
 * lists what is given, with Revoke. A lock, the alarm or a garage door is
 * never ticked for you and needs a second, explicit confirmation: the server
 * answers the first request with a token for exactly that grant, and the page
 * shows what it would reach before sending it back.
 */

import { useEffect, useMemo, useState } from 'react';

import {
  api, ApiError,
  type DoorThing, type Grant, type GrantCapability, type Matrix, type MatrixCapability, type MatrixCell, type MatrixRow,
  type NewGrant, type OverrideCapability, type OverrideEffect, type PermissionsConfig, type PermissionsView, type ProfileId,
} from '../api';
import { formatLocale, t } from '../../src/core/i18n.js';
import { StatusLine, useAction } from './action';
import { Section } from './Shell';
import { Button, Check, Empty, Field, FieldGroup, Input, Note, Select, Table } from './ui/ad';

const CAPABILITIES: MatrixCapability[] = ['lights', 'climate', 'cameras', 'locks', 'alarm', 'music', 'calendar', 'admin'];
/** A cell's own grant: what "Give for a while" offers from that column. */
const CELL_GRANT: Partial<Record<MatrixCapability, GrantCapability>> = {
  lights: 'lights', climate: 'climate', cameras: 'cameras', locks: 'things', alarm: 'things',
  music: 'music', calendar: 'calendars',
};
const GRANT_CAPABILITIES: GrantCapability[] = [
  'lights', 'switches', 'fans', 'covers', 'climate', 'media', 'lists', 'calendars', 'vacuums', 'cameras', 'music', 'things',
];
const ROOMED: GrantCapability[] = ['lights', 'switches', 'fans', 'covers', 'climate', 'media', 'lists', 'calendars', 'vacuums'];

const when = (iso: string) =>
  new Date(iso).toLocaleString(formatLocale(), { weekday: 'short', hour: 'numeric', minute: '2-digit' });

/** Room ids in the admin's words, joined. */
function roomWords(view: PermissionsView, rooms: string[]): string {
  const names = rooms.map((id) => view.rooms.find((r) => r.id === id)?.name ?? id);
  return new Intl.ListFormat(formatLocale(), { type: 'conjunction' }).format(names);
}

function thingWords(view: PermissionsView, things: string[]): string {
  const names = things.map((id) => view.door_things?.find((d) => d.id === id)?.name ?? id);
  return new Intl.ListFormat(formatLocale(), { type: 'conjunction' }).format(names);
}

/** A cell in a word or two. */
export function cellLabel(view: PermissionsView, capability: MatrixCapability, cell: MatrixCell): string {
  const until = cell.grants[0]?.until;
  const suffix = until ? ` · ${t('admin.permissions.matrix.until', { time: when(until) })}` : '';
  if (capability === 'music') return t(`admin.permissions.matrix.music.${cell.level}`) + suffix;
  if (cell.level === 'all') {
    return (capability === 'lights' || capability === 'climate' ? t('admin.permissions.matrix.everyRoom')
      : t('admin.permissions.matrix.yes')) + suffix;
  }
  if (cell.level === 'none') return t('admin.permissions.matrix.no');
  if (cell.rooms?.length) return roomWords(view, cell.rooms) + suffix;
  if (cell.things?.length) return thingWords(view, cell.things) + suffix;
  return t('admin.permissions.matrix.some') + suffix;
}

/** A cell in a sentence: "Mia can turn lights on and off in Bedroom." */
export function cellSentence(view: PermissionsView, row: MatrixRow, capability: MatrixCapability): string {
  const cell = row.cells[capability];
  const name = row.kind === 'visitors' ? t('admin.permissions.visitors') : row.name;
  const until = cell.grants[0]?.until;
  const given = until ? ` ${t('admin.permissions.matrix.say.given', { time: when(until) })}` : '';
  const base = `admin.permissions.matrix.say.${capability}`;
  if (capability === 'music') {
    const hours = cell.hours ? ` ${t('admin.permissions.matrix.say.hours')}` : '';
    return t(`${base}.${cell.level}`, { name }) + hours + given;
  }
  if (capability === 'calendar' && cell.level === 'all') {
    return t(`${base}.${cell.delete ? 'delete' : 'all'}`, { name }) + given;
  }
  if (cell.level === 'some') {
    if (cell.rooms?.length) return t(`${base}.some`, { name, rooms: roomWords(view, cell.rooms) }) + given;
    return t('admin.permissions.matrix.say.things', { name, things: thingWords(view, cell.things ?? []) }) + given;
  }
  return t(`${base}.${cell.level}`, { name }) + given;
}

/** One person's overrides (#150): each listed with Clear, and a small form to add one. */
function Overrides({ view, id, name, profile, mine, setMine }: {
  view: PermissionsView; id: string; name: string; profile: ProfileId;
  mine: Partial<Record<OverrideCapability, OverrideEffect>>;
  setMine: (next: Partial<Record<OverrideCapability, OverrideEffect>>) => void;
}) {
  const capabilities = view.override_capabilities ?? [];
  const [capability, setCapability] = useState<OverrideCapability>(capabilities[0] ?? 'lights');
  const [effect, setEffect] = useState<OverrideEffect>('deny');
  const what = (c: OverrideCapability) => t(`admin.permissions.grants.capability.${c}`);
  const set = capabilities.filter((c) => mine[c]);
  const clear = (c: OverrideCapability) => setMine(Object.fromEntries(Object.entries(mine).filter(([key]) => key !== c)));
  return (
    <FieldGroup legend={t('admin.permissions.overrides.legend', { name })} hint={t('admin.permissions.overrides.hint')}>
      {set.length ? (
        <ul className="m-0 grid list-none gap-xs p-0" aria-label={t('admin.permissions.overrides.listFor', { name })}>
          {set.map((c) => (
            <li key={c} className="hda-row" data-override={c} data-effect={mine[c]}>
              <span className="hda-grow" dir="auto">
                {t(`admin.permissions.overrides.line.${mine[c]}`, { what: what(c) })}
              </span>
              <Button size="sm" aria-label={t('admin.permissions.overrides.clearNamed', { name, what: what(c) })}
                onClick={() => clear(c)}>
                {t('admin.permissions.overrides.clear')}
              </Button>
            </li>
          ))}
        </ul>
      ) : <p className="text-sm text-ink-2">{t('admin.permissions.overrides.none', { name })}</p>}
      <Field label={t('admin.permissions.overrides.what')}>
        <Select id={`matrix-${id}-override-what`} aria-label={t('admin.permissions.overrides.whatFor', { name })} value={capability}
          onChange={(event) => setCapability(event.target.value as OverrideCapability)}>
          {capabilities.map((c) => <option key={c} value={c}>{what(c)}</option>)}
        </Select>
      </Field>
      <Field label={t('admin.permissions.overrides.rule')}>
        <Select id={`matrix-${id}-override-rule`} aria-label={t('admin.permissions.overrides.ruleFor', { name })} value={effect}
          onChange={(event) => setEffect(event.target.value as OverrideEffect)}>
          <option value="deny">{t('admin.permissions.overrides.effect.deny')}</option>
          <option value="allow">{t('admin.permissions.overrides.effect.allow')}</option>
        </Select>
      </Field>
      {effect === 'allow' && (profile === 'adult' || profile === 'admin')
        ? <Note>{t('admin.permissions.overrides.adultAllow')}</Note> : null}
      <div className="hda-row">
        <Button size="sm" aria-label={t('admin.permissions.overrides.addNamed', { name })}
          onClick={() => setMine({ ...mine, [capability]: effect })}>
          {t('admin.permissions.overrides.add')}
        </Button>
      </div>
    </FieldGroup>
  );
}

/** Where a row's answers hold, in words. */
function whereWords(row: MatrixRow): string {
  if (row.kind === 'person') return t('admin.permissions.matrix.where.person', { name: row.name });
  if (row.kind === 'visitors') return t('admin.permissions.matrix.where.visitors');
  return t('admin.permissions.matrix.where.screen');
}

function Row({ view, row, draft, setDraft, onGive, open, onOpen }: {
  view: PermissionsView; row: MatrixRow; draft: PermissionsConfig; setDraft: (next: PermissionsConfig) => void;
  onGive: (to: string, capability: GrantCapability) => void; open: boolean; onOpen: () => void;
}) {
  const person = row.kind === 'person';
  const id = row.key.replace(/[^a-z0-9_-]/gi, '-');
  const name = row.kind === 'visitors' ? t('admin.permissions.visitors') : row.name;
  const personId = row.key.replace(/^person:/, '');
  const assignment = person ? draft.people[personId] : draft.screens[row.key];
  const profile: ProfileId = assignment?.profile ?? row.profile;
  const setProfile = (next: ProfileId) => {
    const now = assignment ?? { profile: 'adult' as ProfileId };
    const changed = { ...now, profile: next, ...(next === 'guest' ? {} : { expires: null }) };
    if (person) setDraft({ ...draft, people: { ...draft.people, [personId]: changed } });
    else setDraft({ ...draft, screens: { ...draft.screens, [row.key]: changed } });
  };
  const ownRooms = person ? (draft.people[personId]?.rooms ?? []) : [];
  const setRooms = (rooms: string[]) => {
    const now = draft.people[personId] ?? { profile: 'adult' as ProfileId };
    setDraft({ ...draft, people: { ...draft.people, [personId]: { ...now, rooms } } });
  };
  // Overrides are a person's, and only where the server knows them (#150).
  const overridable = person && Boolean(view.override_capabilities?.length);
  const overrides = overridable ? (draft.overrides?.[personId] ?? {}) : {};
  const setOverrides = (mine: Partial<Record<OverrideCapability, OverrideEffect>>) => {
    const rest = Object.fromEntries(Object.entries(draft.overrides ?? {}).filter(([key]) => key !== personId));
    setDraft({ ...draft, overrides: Object.keys(mine).length ? { ...rest, [personId]: mine } : rest });
  };
  return (
    <>
      <tr data-row={row.key}>
        <th scope="row" dir="auto">
          <Button size="sm" variant="quiet" aria-expanded={open} aria-controls={`matrix-${id}-why`} onClick={onOpen}>
            {name}
          </Button>
          <span className="block">
            <Select id={`matrix-${id}-profile`} aria-label={t('admin.permissions.matrix.profileFor', { name })} value={profile}
              onChange={(event) => setProfile(event.target.value as ProfileId)}>
              {(['adult', 'kid', 'guest', 'simple', 'admin'] as ProfileId[]).map((p) => (
                <option key={p} value={p}>{t(`admin.permissions.profile.${p}`)}</option>
              ))}
            </Select>
          </span>
          {row.ended ? <span className="block text-sm text-alert">{t('admin.permissions.ended')}</span> : null}
          {Object.keys(overrides).length
            ? <span className="block text-sm text-ink-2" data-has-overrides>{t('admin.permissions.overrides.has')}</span> : null}
        </th>
        {CAPABILITIES.map((capability) => {
          const cell = row.cells[capability];
          const overridden = cell.override ? ` ${t('admin.permissions.overrides.say')}` : '';
          const sentence = cellSentence(view, row, capability) + overridden;
          return (
            <td key={capability} data-cell={capability} data-level={cell.level} data-override={cell.override} title={sentence}>
              <span className={cell.level === 'none' ? 'text-ink-2' : undefined}>{cellLabel(view, capability, cell)}</span>
              {cell.override
                ? <span className="block text-sm font-semibold" aria-hidden="true">{t(`admin.permissions.overrides.badge.${cell.override}`)}</span>
                : null}
              <span className="sr-only">{sentence}</span>
            </td>
          );
        })}
      </tr>
      {open ? (
        <tr id={`matrix-${id}-why`}>
          <td colSpan={CAPABILITIES.length + 1}>
            <div className="grid gap-sm">
              <p className="text-sm text-ink-2">{whereWords(row)}</p>
              <ul className="m-0 grid list-none gap-xs p-0" aria-label={t('admin.permissions.matrix.whyFor', { name })}>
                {CAPABILITIES.map((capability) => {
                  const grantable = CELL_GRANT[capability];
                  const refusedForever = capability === 'locks' || capability === 'alarm'
                    ? profile === 'kid' || row.kind === 'tv' || row.kind === 'visitors'
                    : false;
                  return (
                    <li key={capability} className="hda-row">
                      <span className="hda-grow" dir="auto">
                        {cellSentence(view, row, capability)}
                        {row.cells[capability].override ? ` ${t('admin.permissions.overrides.say')}` : ''}
                      </span>
                      {grantable && row.cells[capability].level !== 'all' && row.cells[capability].level !== 'full'
                        && !refusedForever && profile !== 'adult' && profile !== 'admin' ? (
                          <Button size="sm" aria-label={t('admin.permissions.matrix.giveNamed', {
                            name, what: t(`admin.permissions.matrix.col.${capability}`),
                          })} onClick={() => onGive(row.key, grantable)}>
                            {t('admin.permissions.matrix.give')}
                          </Button>
                        ) : null}
                    </li>
                  );
                })}
              </ul>
              {person ? (
                <FieldGroup legend={t('admin.permissions.ownRooms.legend', { name })} hint={t('admin.permissions.ownRooms.hint')}>
                  {view.rooms.map((room) => (
                    <Check key={room.id} id={`matrix-${id}-room-${room.id}`} label={room.name}
                      checked={ownRooms.includes(room.id)}
                      onChange={(event) => setRooms(event.target.checked
                        ? [...ownRooms, room.id] : ownRooms.filter((r) => r !== room.id))} />
                  ))}
                </FieldGroup>
              ) : null}
              {overridable
                ? <Overrides view={view} id={id} name={name} profile={profile} mine={overrides} setMine={setOverrides} />
                : null}
            </div>
          </td>
        </tr>
      ) : null}
    </>
  );
}

/**
 * The matrix. `matrix` is the server's answer for the saved record, or for
 * the draft when it differs (previewed without saving).
 */
export function WhoCanDoWhat({ view, draft, setDraft, dirty, onGive }: {
  view: PermissionsView; draft: PermissionsConfig; setDraft: (next: PermissionsConfig) => void; dirty: boolean;
  onGive: (to: string, capability: GrantCapability) => void;
}) {
  const [preview, setPreview] = useState<Matrix | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const known = Boolean(view.matrix);
  useEffect(() => {
    if (!dirty || !known) {
      setPreview(null);
      return undefined;
    }
    let live = true;
    const timer = window.setTimeout(() => {
      api.previewMatrix(draft)
        .then((next) => { if (live) setPreview(next); })
        .catch(() => { if (live) setPreview(null); });
    }, 250);
    return () => { live = false; window.clearTimeout(timer); };
  }, [dirty, draft, known]);
  const matrix = (dirty && preview) || view.matrix;
  if (!matrix) return null;
  return (
    <Section id="permissions-matrix" title={t('admin.permissions.matrix.title')} hint={t('admin.permissions.matrix.hint')}>
      {dirty ? <Note>{t(preview ? 'admin.permissions.matrix.previewing' : 'admin.permissions.matrix.unsaved')}</Note> : null}
      <Table aria-label={t('admin.permissions.matrix.title')}>
        <thead>
          <tr>
            <th scope="col">{t('admin.permissions.matrix.who')}</th>
            {CAPABILITIES.map((capability) => (
              <th key={capability} scope="col">{t(`admin.permissions.matrix.col.${capability}`)}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {matrix.rows.map((row) => (
            <Row key={row.key} view={view} row={row} draft={draft} setDraft={setDraft} onGive={onGive}
              open={open === row.key} onOpen={() => setOpen(open === row.key ? null : row.key)} />
          ))}
        </tbody>
      </Table>
      <p className="text-sm text-ink-2">{t('admin.permissions.matrix.hardRule')}</p>
    </Section>
  );
}

/** A datetime-local value (the admin's own clock) for `hours` from now, to the quarter hour. */
function inHours(hours: number): string {
  const at = new Date(Date.now() + hours * 3_600_000);
  at.setMinutes(Math.ceil(at.getMinutes() / 15) * 15, 0, 0);
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${at.getFullYear()}-${pad(at.getMonth() + 1)}-${pad(at.getDate())}T${pad(at.getHours())}:${pad(at.getMinutes())}`;
}

interface Confirming {
  grant: NewGrant;
  token: string;
  things: { id: string; name: string }[];
}

function grantError(problem: unknown): { code?: string; message: string; confirm?: string; things?: { id: string; name: string }[] } {
  if (problem instanceof ApiError) {
    const body = problem.detail as { detail?: unknown } | undefined;
    const detail = body?.detail;
    if (detail && typeof detail === 'object') {
      const d = detail as { code?: string; message?: string; confirm?: string; things?: { id: string; name: string }[] };
      return { code: d.code, message: d.message ?? problem.message, confirm: d.confirm, things: d.things };
    }
    return { message: typeof detail === 'string' ? detail : problem.message };
  }
  return { message: String(problem) };
}

/**
 * Temporary access: give a person or a screen something until a time; the
 * live grants with Revoke; the recently ended ones.
 */
export function TemporaryAccess({ view, setView, ask }: {
  view: PermissionsView; setView: (next: PermissionsView) => void;
  /** A cell's "Give for a while": who and what to start the form with. */
  ask: { to: string; capability: GrantCapability; nonce: number } | null;
}) {
  const targets = useMemo(() => [
    ...view.people.map((p) => ({ key: `person:${p.id}`, name: p.name })),
    ...view.screens.map((s) => ({ key: s.key, name: s.kind === 'visitors' ? t('admin.permissions.visitors') : s.name })),
  ], [view.people, view.screens]);
  const [to, setTo] = useState(targets[0]?.key ?? '');
  const [capability, setCapability] = useState<GrantCapability>('lights');
  const [rooms, setRooms] = useState<string[]>([]);
  const [things, setThings] = useState<string[]>([]);
  const [other, setOther] = useState('');
  const [until, setUntil] = useState(inHours(3));
  const [note, setNote] = useState('');
  const [confirming, setConfirming] = useState<Confirming | null>(null);
  const { status, run, busy } = useAction();

  useEffect(() => {
    if (!ask) return;
    setTo(ask.to);
    setCapability(ask.capability);
    setRooms([]);
    setThings([]);
    setConfirming(null);
    document.getElementById('permissions-grants')?.scrollIntoView?.({ block: 'start' });
  }, [ask]);

  const name = (key: string) => targets.find((target) => target.key === key)?.name ?? key;
  const now = new Date().toISOString();
  const live = (view.grants ?? []).filter((g) => !g.revoked_at && g.until > now);
  const ended = (view.grants ?? []).filter((g) => g.revoked_at || g.until <= now).slice(0, 10);
  const doorThings: DoorThing[] = view.door_things ?? [];

  const what = (grant: Pick<Grant, 'capability' | 'rooms' | 'entities'>) => {
    if (grant.capability === 'things') {
      return t('admin.permissions.grants.what.things', {
        things: thingWords(view, grant.entities),
      });
    }
    const kind = t(`admin.permissions.grants.capability.${grant.capability}`);
    return grant.rooms.length
      ? t('admin.permissions.grants.what.inRooms', { kind, rooms: roomWords(view, grant.rooms) })
      : kind;
  };

  const send = (grant: NewGrant) =>
    run(t('admin.permissions.grants.giving'), async () => {
      try {
        const next = await api.createGrant(grant);
        setView(next);
        setConfirming(null);
        setThings([]);
        setOther('');
        return t('admin.permissions.grants.given', { name: name(grant.to) });
      } catch (error) {
        const said = grantError(error);
        if (said.code === 'confirm' && said.confirm) {
          setConfirming({ grant, token: said.confirm, things: said.things ?? [] });
          return t('admin.permissions.grants.confirmFirst');
        }
        throw new Error(said.message);
      }
    });

  const give = () => {
    const entities = capability === 'things'
      ? [...new Set([...things, ...other.split(/[\s,]+/).map((s) => s.trim().toLowerCase()).filter(Boolean)])]
      : [];
    const grant: NewGrant = {
      to, capability, until: new Date(until).toISOString(),
      ...(ROOMED.includes(capability) && rooms.length ? { rooms } : {}),
      ...(capability === 'things' ? { entities } : {}),
      ...(note.trim() ? { note: note.trim() } : {}),
    };
    setConfirming(null);
    void send(grant);
  };

  const revoke = (grant: Grant) =>
    run(t('admin.permissions.grants.revoking'), async () => {
      const next = await api.revokeGrant(grant.id);
      setView(next);
      return t('admin.permissions.grants.revoked', { name: name(grant.to) });
    });

  return (
    <Section id="permissions-grants" title={t('admin.permissions.grants.title')} hint={t('admin.permissions.grants.hint')}>
      {live.length ? (
        <ul className="m-0 grid list-none gap-xs p-0" aria-label={t('admin.permissions.grants.live')}>
          {live.map((grant) => (
            <li key={grant.id} className="hda-row" data-grant={grant.id}>
              <span className="hda-grow" dir="auto">
                {t('admin.permissions.grants.line', { name: name(grant.to), what: what(grant), time: when(grant.until) })}
                {grant.sensitive ? <span className="block text-sm text-alert">{t('admin.permissions.grants.sensitive')}</span> : null}
                {grant.note ? <span className="block text-sm text-ink-2">{grant.note}</span> : null}
              </span>
              <Button size="sm" variant="danger" disabled={busy}
                aria-label={t('admin.permissions.grants.revokeNamed', { name: name(grant.to), what: what(grant) })}
                onClick={() => void revoke(grant)}>
                {t('admin.permissions.grants.revoke')}
              </Button>
            </li>
          ))}
        </ul>
      ) : <Empty nothingToDo>{t('admin.permissions.grants.none')}</Empty>}

      <FieldGroup legend={t('admin.permissions.grants.new')}>
        <Field label={t('admin.permissions.grants.to')}>
          <Select id="permissions-grant-to" aria-label={t('admin.permissions.grants.to')} value={to} onChange={(event) => { setTo(event.target.value); setConfirming(null); }}>
            {targets.map((target) => <option key={target.key} value={target.key}>{target.name}</option>)}
          </Select>
        </Field>
        <Field label={t('admin.permissions.grants.capabilityLabel')}>
          <Select id="permissions-grant-capability" aria-label={t('admin.permissions.grants.capabilityLabel')} value={capability}
            onChange={(event) => { setCapability(event.target.value as GrantCapability); setConfirming(null); }}>
            {(view.grant_capabilities ?? GRANT_CAPABILITIES).map((c) => (
              <option key={c} value={c}>{t(`admin.permissions.grants.capability.${c}`)}</option>
            ))}
          </Select>
        </Field>
        {ROOMED.includes(capability) ? (
          <FieldGroup legend={t('admin.permissions.grants.rooms')} hint={t('admin.permissions.grants.roomsHint')}>
            {view.rooms.map((room) => (
              <Check key={room.id} id={`permissions-grant-room-${room.id}`} label={room.name} checked={rooms.includes(room.id)}
                onChange={(event) => setRooms(event.target.checked ? [...rooms, room.id] : rooms.filter((r) => r !== room.id))} />
            ))}
          </FieldGroup>
        ) : null}
        {capability === 'things' ? (
          <FieldGroup legend={t('admin.permissions.grants.things')} hint={t('admin.permissions.grants.thingsHint')}>
            {doorThings.map((thing) => (
              // Never ticked for you: each door is chosen by hand (#126).
              <Check key={thing.id} id={`permissions-grant-thing-${thing.id}`} label={thing.name}
                checked={things.includes(thing.id)}
                onChange={(event) => { setConfirming(null); setThings(event.target.checked ? [...things, thing.id] : things.filter((x) => x !== thing.id)); }} />
            ))}
            <Field label={t('admin.permissions.grants.otherThings')}>
              <Input id="permissions-grant-other" size="sm" value={other} onChange={(event) => setOther(event.target.value)} />
            </Field>
          </FieldGroup>
        ) : null}
        <Field label={t('admin.permissions.grants.until')}>
          <Input id="permissions-grant-until" type="datetime-local" size="sm" value={until}
            onChange={(event) => { setUntil(event.target.value); setConfirming(null); }} />
        </Field>
        <Field label={t('admin.permissions.grants.note')}>
          <Input id="permissions-grant-note" size="sm" maxLength={120} value={note} onChange={(event) => setNote(event.target.value)} />
        </Field>
        <div className="hda-row">
          <Button variant="primary" disabled={busy || !to || !until} onClick={give}>{t('admin.permissions.grants.give')}</Button>
        </div>
        {confirming ? (
          <Note tone="alert">
            <span className="block">
              {t('admin.permissions.grants.confirm', {
                name: name(confirming.grant.to),
                things: new Intl.ListFormat(formatLocale(), { type: 'conjunction' }).format(confirming.things.map((x) => x.name)),
                time: when(confirming.grant.until),
              })}
            </span>
            <span className="hda-row">
              <Button size="sm" variant="danger" disabled={busy}
                onClick={() => void send({ ...confirming.grant, confirm: confirming.token })}>
                {t('admin.permissions.grants.confirmYes')}
              </Button>
              <Button size="sm" variant="quiet" onClick={() => setConfirming(null)}>{t('admin.permissions.grants.cancel')}</Button>
            </span>
          </Note>
        ) : null}
        <StatusLine status={status} />
      </FieldGroup>

      {ended.length ? (
        <FieldGroup legend={t('admin.permissions.grants.ended')}>
          <ul className="m-0 grid list-none gap-xs p-0">
            {ended.map((grant) => (
              <li key={grant.id} className="text-sm text-ink-2" dir="auto">
                {grant.revoked_at
                  ? t('admin.permissions.grants.endedRevoked', { name: name(grant.to), what: what(grant), time: when(grant.revoked_at) })
                  : t('admin.permissions.grants.endedExpired', { name: name(grant.to), what: what(grant), time: when(grant.until) })}
              </li>
            ))}
          </ul>
        </FieldGroup>
      ) : null}
    </Section>
  );
}
