/**
 * Seasons: the holiday movie row on the TVs' home screen ("For Halloween",
 * "Christmas movies"), a tab beside New in Plex while a season is on and the
 * Plex library has enough titles for it. The rest of the year nothing shows.
 *
 * Four parts: the Plex library the titles come from (read once a day by the
 * server), Overseerr/Seerr for the classics that aren't in Plex (the media
 * center's connection, shown here too), what the row shows on a day, and the
 * seasons themselves — their dates, how titles are found, titles pinned to one
 * or kept out of it, and the classics to suggest for request.
 * The backend is `homeframe/seasons` behind `/api/tv-hub/seasons`.
 */

import { useCallback, useEffect, useState } from 'react';

import { ApiError } from '../api';
import {
  ago, tvHub,
  type PlexTitle, type Season, type SeasonPick, type SeasonPreview, type SeasonsView, type SeasonSuggestion,
  type SeasonWindow, type SuggestionState,
} from '../tvhub';
import { useAction } from './action';
import { confirmDialog } from './ui/confirm';
import { Button, Check, Chip, ChipButton, Empty, Field, Input, Note, RowForm, Select, Status, StatusWord } from './ui/ad';
import { Section } from './Shell';
import { isolate } from '../../src/core/format.js';
import { t } from '../../src/core/i18n.js';

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const WEEKDAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
const NTH: Record<number, string> = { 1: '1st', 2: '2nd', 3: '3rd', 4: '4th', 5: '5th', [-1]: 'last' };

/** "2026-10-01" → "Oct 1" (no time zone: the server's dates are plain days). */
export function shortDay(iso: string): string {
  const [, m, d] = iso.split('-').map(Number);
  return m && d ? `${MONTHS[m - 1]} ${d}` : iso;
}

/** How a window reads in a row: "Oct 1 – Oct 31", "Easter −14 / +1 days". */
export function describeWindow(w: SeasonWindow): string {
  if (w.kind === 'fixed') return `${shortDay(`2000-${w.start}`)} – ${shortDay(`2000-${w.end}`)}`;
  const around = `${w.before} days before to ${w.after} after`;
  if (w.kind === 'easter') return `Easter, ${around}`;
  return `${NTH[w.nth] ?? w.nth} ${WEEKDAYS[w.weekday]} of ${MONTHS[w.month - 1]}, ${around}`;
}

const words = (list: string[]) => list.join(', ');
const unwords = (text: string) => text.split(',').map((w) => w.trim()).filter(Boolean);
const label = (p: { title: string; year: number | null }) => (p.year ? `${isolate(p.title)} (${p.year})` : isolate(p.title) || '(untitled)');

/** Where a suggested title stands, as the editor says it. */
export const SUGGESTION_STATE: Record<SuggestionState, string> = {
  in_plex: 'in Plex',
  requestable: 'on the TVs to request',
  requested: 'requested',
  coming_soon: 'coming soon',
  available: 'in Plex under another name',
  not_found: 'not found in Overseerr',
  not_checked: 'not looked up yet',
  no_requests: 'not in Plex',
};
/** The suggestions that are tiles on the TVs. */
const ON_TV: SuggestionState[] = ['requestable', 'requested', 'coming_soon'];

/** "Hocus Pocus (1993)" or "Hocus Pocus 1993" → a title and its year; a bare title has none. */
export function parseSuggestion(text: string): SeasonSuggestion | null {
  const m = text.trim().match(/^(.*?)[\s,]*\(?((?:18|19|20)\d\d)\)?$/);
  const title = (m && m[1] ? m[1] : text).trim();
  if (!title) return null;
  return { title, year: m && m[1] ? Number(m[2]) : null };
}

function newSeason(taken: string[]): Season {
  let n = 1;
  while (taken.includes(`custom-${n}`)) n += 1;
  return {
    id: `custom-${n}`, name: 'New season', title: '', enabled: true, builtin: false,
    window: { kind: 'fixed', start: '01-01', end: '01-07' },
    collections: [], labels: [], genres: [], keywords: [], summary_keywords: [], avoid_genres: ['Horror'],
    include: [], exclude: [], min_count: 3, shows: false, suggest: [],
  };
}

// --- where the titles and requests come from ---------------------------------

/** Plex and Overseerr are set up once, in Settings → Connections; Seasons says how they are. */
function Sources({ view }: { view: SeasonsView }) {
  const lib = view.library;
  const requests = view.requests;
  return (
    <Section
      id="seasons-sources"
      title="Where the titles come from"
      hint="Plex supplies the titles; Overseerr, if you use it, lets the TVs request the classics Plex doesn't have."
    >
      <ul className="m-0 grid list-none gap-xs p-0">
        <li className="flex flex-wrap items-center gap-sm">
          <StatusWord tone={!view.plex.configured ? 'idle' : lib.error ? 'warn' : 'ok'}>
            {t('admin.seasons.plex', { state: !view.plex.configured ? 'off' : lib.error ? 'problem' : 'on' })}
          </StatusWord>
          <span className="text-sm text-ink-2">
            {view.plex.configured
              ? lib.scanned_at ? `${lib.items} titles, read ${ago(lib.scanned_at)}.${lib.error ? ` Last try: ${lib.error}` : ''}` : 'Not read yet.'
              : 'Seasons needs Plex.'}
          </span>
          <a className="hda-link inline-flex min-h-11 items-center" href="#/settings">{view.plex.configured ? 'Change in Connections' : 'Set up Plex in Connections'}</a>
        </li>
        <li className="flex flex-wrap items-center gap-sm">
          <StatusWord tone={!requests?.configured ? 'idle' : requests.error ? 'warn' : 'ok'}>
            {t('admin.seasons.overseerr', { state: !requests?.configured ? 'off' : requests.error ? 'problem' : 'on' })}
          </StatusWord>
          <span className="text-sm text-ink-2">
            {requests?.configured && requests.error ? `It didn't answer the last look-up: ${requests.error}` : 'Optional: request tiles and Coming soon.'}
          </span>
          <a className="hda-link inline-flex min-h-11 items-center" href="#/settings">{requests?.configured ? 'Change in Connections' : 'Set up Overseerr in Connections'}</a>
        </li>
      </ul>
    </Section>
  );
}

// --- what the row shows --------------------------------------------------------

function Today({ view, day, onDay }: { view: SeasonsView; day: string; onDay: (d: string) => void }) {
  const shown = view.preview.filter((p) => p.shown);
  return (
    <Section id="seasons-today" title="On the TVs"
      hint="The seasonal row as the TVs show it on a day: a new order each day, watched titles last.">
      <Field label="Day">
        <Input type="date" value={day || view.date} onChange={(event) => onDay(event.target.value)} />
      </Field>
      {shown.length === 0 ? (
        <Empty nothingToDo>{day && day !== view.date ? t('admin.seasons.noRowOn', { day: shortDay(day) }) : t('admin.seasons.noRowToday')}</Empty>
      ) : shown.map((p) => (
        <div key={p.id} aria-label={p.title} role="group">
          <h3 className="hda-h3" dir="auto">{p.title}</h3>
          <div className="hda-chips">
            {p.items.map((item) => (
              <Chip key={item.rating_key} title={item.why} tone={item.watched ? 'idle' : 'plain'}>
                {label(item)}{item.watched ? ' · watched' : ''}
              </Chip>
            ))}
            {(p.suggested ?? []).filter((s) => ON_TV.includes(s.state)).map((s) => (
              <Chip key={`${s.title}:${s.year}`} tone="idle">
                {label(s)} · {SUGGESTION_STATE[s.state]}
              </Chip>
            ))}
          </div>
        </div>
      ))}
    </Section>
  );
}

// --- one season's editor ----------------------------------------------------------

function WindowFields({ value, onChange }: { value: SeasonWindow; onChange: (w: SeasonWindow) => void }) {
  const kind = (k: string) => onChange(
    k === 'easter' ? { kind: 'easter', before: 14, after: 1 }
      : k === 'nth_weekday' ? { kind: 'nth_weekday', month: 11, weekday: 3, nth: 4, before: 7, after: 1 }
        : { kind: 'fixed', start: '10-01', end: '10-31' });
  const num = (text: string) => Math.max(0, Math.min(90, Number(text) || 0));
  return (
    <div className="hda-fields hda-fields--pair">
      <Field label="When">
        <Select value={value.kind} onChange={(event) => kind(event.target.value)}>
          <option value="fixed">The same dates every year</option>
          <option value="easter">Around Easter</option>
          <option value="nth_weekday">Around a weekday of a month</option>
        </Select>
      </Field>
      {value.kind === 'fixed' ? (
        <>
          <Field label="From (MM-DD)"><Input mono value={value.start} onChange={(e) => onChange({ ...value, start: e.target.value })} /></Field>
          <Field label="To (MM-DD)" hint="Earlier than the start runs into the new year.">
            <Input mono value={value.end} onChange={(e) => onChange({ ...value, end: e.target.value })} />
          </Field>
        </>
      ) : (
        <>
          {value.kind === 'nth_weekday' ? (
            <>
              <Field label="Which">
                <Select value={value.nth} onChange={(e) => onChange({ ...value, nth: Number(e.target.value) })}>
                  {[1, 2, 3, 4, 5, -1].map((n) => <option key={n} value={n}>{NTH[n]}</option>)}
                </Select>
              </Field>
              <Field label="Weekday">
                <Select value={value.weekday} onChange={(e) => onChange({ ...value, weekday: Number(e.target.value) })}>
                  {WEEKDAYS.map((d, i) => <option key={d} value={i}>{d}</option>)}
                </Select>
              </Field>
              <Field label="Month">
                <Select value={value.month} onChange={(e) => onChange({ ...value, month: Number(e.target.value) })}>
                  {MONTHS.map((m, i) => <option key={m} value={i + 1}>{m}</option>)}
                </Select>
              </Field>
            </>
          ) : null}
          <Field label="Days before"><Input type="number" min={0} max={90} value={value.before} onChange={(e) => onChange({ ...value, before: num(e.target.value) })} /></Field>
          <Field label="Days after"><Input type="number" min={0} max={90} value={value.after} onChange={(e) => onChange({ ...value, after: num(e.target.value) })} /></Field>
        </>
      )}
    </div>
  );
}

function WordField({ label: name, hint, value, onChange }: { label: string; hint?: string; value: string[]; onChange: (v: string[]) => void }) {
  // Typed as text, kept as a list when it loses focus, so a comma can be typed.
  const [text, setText] = useState(words(value));
  useEffect(() => setText(words(value)), [value]);
  return (
    <Field label={name} hint={hint}>
      <Input value={text} onChange={(e) => setText(e.target.value)} onBlur={() => onChange(unwords(text))} />
    </Field>
  );
}

function Picks({ title, picks, onRemove }: { title: string; picks: SeasonPick[]; onRemove: (key: string) => void }) {
  if (picks.length === 0) return null;
  return (
    <div role="group" aria-label={title}>
      <p className="hda-section__hint">{title}</p>
      <div className="hda-chips">
        {picks.map((p) => (
          <ChipButton key={p.rating_key} aria-label={`Remove ${isolate(p.title)}`} onClick={() => onRemove(p.rating_key)}>
            {label(p)} ×
          </ChipButton>
        ))}
      </div>
    </div>
  );
}

function TitleSearch({ onPin, onExclude }: { onPin: (t: PlexTitle) => void; onExclude: (t: PlexTitle) => void }) {
  const [q, setQ] = useState('');
  const [hits, setHits] = useState<PlexTitle[] | null>(null);
  const search = () => { tvHub.searchPlex(q.trim()).then(setHits).catch(() => setHits([])); };
  return (
    <div>
      <div className="hda-row">
        <Field label="Find a title in Plex">
          <Input value={q} placeholder="e.g. Snow" onChange={(e) => setQ(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter' && q.trim()) search(); }} />
        </Field>
        <Button disabled={!q.trim()} onClick={search}>Search</Button>
      </div>
      {hits === null ? null : hits.length === 0 ? <Empty nothingToDo>Nothing in the library by that name.</Empty> : (
        <div className="hda-rows">
          {hits.map((t) => (
            <div className="hda-rowitem" key={t.rating_key}>
              <span>{label(t)}{t.type === 'show' ? ' · TV show' : ''}</span>
              <span className="hda-rowitem__actions">
                <Button size="tiny" onClick={() => onPin(t)}>Pin</Button>
                <Button size="tiny" onClick={() => onExclude(t)}>Keep out</Button>
              </span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function Suggestions({ suggest, states, onChange }: {
  suggest: SeasonSuggestion[];
  states: SeasonPreview['suggested'];
  onChange: (next: SeasonSuggestion[]) => void;
}) {
  const [text, setText] = useState('');
  const same = (a: SeasonSuggestion, b: SeasonSuggestion) => a.title.toLowerCase() === b.title.toLowerCase() && a.year === b.year;
  const add = () => {
    const next = parseSuggestion(text);
    if (!next) return;
    onChange([...suggest.filter((s) => !same(s, next)), next]);
    setText('');
  };
  return (
    <div role="group" aria-label="Suggested classics">
      <p className="hda-section__hint">
        Suggested classics: one that isn't in Plex is a tile at the end of the row to request through Overseerr
        (or Seerr); one in Plex joins the row. Nothing changes without Overseerr.
      </p>
      {suggest.length > 0 ? (
        <div className="hda-chips">
          {suggest.map((s) => {
            const state = states.find((x) => same(x, s))?.state;
            return (
              <ChipButton key={`${s.title}:${s.year}`} aria-label={`Remove ${isolate(s.title)}`}
                onClick={() => onChange(suggest.filter((x) => !same(x, s)))}>
                {label(s)}{state ? ` · ${SUGGESTION_STATE[state]}` : ''} ×
              </ChipButton>
            );
          })}
        </div>
      ) : null}
      <div className="hda-row">
        <Field label="Suggest a title" hint="With its year when it was made more than once, e.g. The Addams Family (1991).">
          <Input value={text} placeholder="e.g. Hocus Pocus (1993)" onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter' && text.trim()) add(); }} />
        </Field>
        <Button disabled={!text.trim()} onClick={add}>Add</Button>
      </div>
    </div>
  );
}

function SeasonEditor({ season, preview, onChange }: { season: Season; preview?: SeasonPreview; onChange: (s: Season) => void }) {
  const set = <K extends keyof Season>(key: K, value: Season[K]) => onChange({ ...season, [key]: value });
  const pick = (t: { rating_key: string; title: string; year: number | null }): SeasonPick => ({ rating_key: t.rating_key, title: t.title, year: t.year });
  const pin = (t: PlexTitle) => onChange({
    ...season,
    include: [...season.include.filter((p) => p.rating_key !== t.rating_key), pick(t)],
    exclude: season.exclude.filter((p) => p.rating_key !== t.rating_key),
  });
  const exclude = (t: { rating_key: string; title: string; year: number | null }) => onChange({
    ...season,
    exclude: [...season.exclude.filter((p) => p.rating_key !== t.rating_key), pick(t)],
    include: season.include.filter((p) => p.rating_key !== t.rating_key),
  });
  return (
    <RowForm title={`${isolate(season.name)}`} hint="Collections and labels you made in Plex are used first; when there are enough of them the guesses by genre and keyword are left out.">
      <div className="hda-fields hda-fields--pair">
        <Field label="Name"><Input value={season.name} onChange={(e) => set('name', e.target.value)} /></Field>
        <Field label="Row title on the TV" hint="e.g. For Halloween"><Input value={season.title} onChange={(e) => set('title', e.target.value)} /></Field>
      </div>
      <WindowFields value={season.window} onChange={(w) => set('window', w)} />
      <div className="hda-fields hda-fields--pair">
        <WordField label="Plex collections" hint="A collection whose name has one of these words." value={season.collections} onChange={(v) => set('collections', v)} />
        <WordField label="Plex labels" value={season.labels} onChange={(v) => set('labels', v)} />
        <WordField label="Whole genres" hint="Every title in these genres, for this season only (Horror for Halloween)." value={season.genres} onChange={(v) => set('genres', v)} />
        <WordField label="Not in these genres" hint="A keyword match in one of these is left out." value={season.avoid_genres} onChange={(v) => set('avoid_genres', v)} />
        <WordField label="Words in the title" value={season.keywords} onChange={(v) => set('keywords', v)} />
        <WordField label="Words in the summary" value={season.summary_keywords} onChange={(v) => set('summary_keywords', v)} />
        <Field label="Fewest titles for a row" hint="With fewer, the row doesn't show.">
          <Input type="number" min={1} max={50} value={season.min_count} onChange={(e) => set('min_count', Math.max(1, Math.min(50, Number(e.target.value) || 1)))} />
        </Field>
        <Field label="TV shows">
          <Check label="Include TV shows (after the movies)" checked={season.shows} onChange={(e) => set('shows', e.target.checked)} />
        </Field>
      </div>
      <Picks title="Pinned" picks={season.include} onRemove={(key) => set('include', season.include.filter((p) => p.rating_key !== key))} />
      <Picks title="Kept out" picks={season.exclude} onRemove={(key) => set('exclude', season.exclude.filter((p) => p.rating_key !== key))} />
      <TitleSearch onPin={pin} onExclude={exclude} />
      <Suggestions suggest={season.suggest ?? []} states={preview?.suggested ?? []} onChange={(v) => set('suggest', v)} />
      {preview ? (
        <div role="group" aria-label={`${isolate(season.name)} matches`}>
          <p className="hda-section__hint">
            {preview.matched} {preview.matched === 1 ? 'title matches' : 'titles match'} (as last saved)
            {preview.curated_only ? ', from your collections and labels' : ''}
            {preview.matched < preview.min_count ? ` — fewer than ${preview.min_count}, so no row` : ''}.
          </p>
          <div className="hda-rows">
            {preview.items.map((item) => (
              <div className="hda-rowitem" key={item.rating_key}>
                <span>
                  <span>{label(item)}</span>
                  <span className="hda-rowitem__meta">{item.why}{item.watched ? ' · watched' : ''}</span>
                </span>
                <span className="hda-rowitem__actions">
                  {item.match !== 'pinned' ? <Button size="tiny" onClick={() => exclude(item)}>Keep out</Button> : null}
                </span>
              </div>
            ))}
          </div>
        </div>
      ) : null}
    </RowForm>
  );
}

// --- the section ----------------------------------------------------------------

export function Seasons() {
  const [view, setView] = useState<SeasonsView | null>(null);
  const [draft, setDraft] = useState<Season[]>([]);
  const [dirty, setDirty] = useState(false);
  const [open, setOpen] = useState<string | null>(null);
  const [day, setDay] = useState('');
  const [loadError, setLoadError] = useState('');
  const { status, run, busy } = useAction();

  const show = useCallback((v: SeasonsView) => {
    setView(v);
    setDraft(v.seasons);
    setDirty(false);
  }, []);
  useEffect(() => {
    tvHub.getSeasons().then(show).catch((cause) => setLoadError(cause instanceof ApiError ? cause.message : String(cause)));
  }, [show]);

  const previewDay = (d: string) => {
    setDay(d);
    tvHub.getSeasons(d || undefined).then((v) => setView((old) => (old ? { ...old, date: v.date, preview: v.preview } : v))).catch(() => undefined);
  };
  const edit = (next: Season) => {
    setDraft((list) => list.map((s) => (s.id === next.id ? next : s)));
    setDirty(true);
  };
  const add = () => {
    const season = newSeason(draft.map((s) => s.id));
    setDraft((list) => [...list, season]);
    setOpen(season.id);
    setDirty(true);
  };
  const remove = async (season: Season) => {
    if (!(await confirmDialog({ title: `Remove ${isolate(season.name)}?`, body: 'Its row stops showing. Built-in seasons can only be turned off.', action: 'Remove season' }))) return;
    setDraft((list) => list.filter((s) => s.id !== season.id));
    setDirty(true);
  };
  const save = () => run('Saving…', async () => {
    const out = await tvHub.saveSeasons(draft);
    show(out);
    if (day) previewDay(day);
    return 'Saved. The TVs have the new row.';
  });

  if (loadError) return <Section id="seasons" title="Seasons"><Note tone="alert">{loadError}</Note></Section>;
  if (!view) return <Section id="seasons" title="Seasons"><Empty nothingToDo>Loading…</Empty></Section>;
  const previews = new Map(view.preview.map((p) => [p.id, p]));

  return (
    <>
      <Sources view={view} />
      <Today view={view} day={day} onDay={previewDay} />
      <Section
        id="seasons"
        title="Seasons"
        hint="A movie row beside New in Plex while a season is on and Plex has enough titles for it. Turn off the ones your household doesn't keep, or add your own."
        actions={<Button onClick={add}>Add a season</Button>}
      >
        <div className="hda-rows">
          {draft.map((season) => {
            const p = previews.get(season.id);
            return (
              <div key={season.id}>
                <div className="hda-rowitem" role="group" aria-label={season.name}>
                  <span>
                    <span dir="auto">{season.name}</span>
                    <span className="hda-rowitem__meta">
                      {describeWindow(season.window)}
                      {p ? ` · ${p.matched} ${p.matched === 1 ? 'title' : 'titles'}` : ''}
                    </span>
                  </span>
                  <span className="hda-rowitem__actions">
                    {p?.shown ? <Chip tone="live">On the TVs</Chip>
                      : p?.active ? <Chip tone="warn">On, too few titles</Chip>
                        : p && season.enabled ? <Chip>{`Next: ${shortDay(p.starts)}`}</Chip> : null}
                    <Check label="On" checked={season.enabled} onChange={(e) => edit({ ...season, enabled: e.target.checked })} />
                    <Button size="tiny" onClick={() => setOpen(open === season.id ? null : season.id)}>
                      {open === season.id ? 'Close' : 'Edit'}
                    </Button>
                    {!season.builtin ? <Button size="tiny" variant="danger" onClick={() => remove(season)}>Remove</Button> : null}
                  </span>
                </div>
                {open === season.id ? <SeasonEditor season={season} preview={p} onChange={edit} /> : null}
              </div>
            );
          })}
        </div>
        <div className="hda-row">
          <Button variant="primary" disabled={!dirty || busy} onClick={save}>Save</Button>
          {dirty ? <Button disabled={busy} onClick={() => { setDraft(view.seasons); setDirty(false); }}>Discard changes</Button> : null}
          <Status status={status} className="hda-grow" />
        </div>
      </Section>
    </>
  );
}
