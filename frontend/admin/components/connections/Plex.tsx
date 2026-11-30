/**
 * Plex, set up once here (ADMIN-UX-PLAN P0-7). It used to live on the Seasons
 * page while the guided setup said Plex needed nothing: now Connections owns
 * it and Seasons only says how it is.
 */

import { useEffect, useState } from 'react';

import { tvHub, ago, type PlexRowsChoice, type PlexRowsView, type SeasonsView } from '../../tvhub';
import { useAction } from '../action';
import { Section } from '../Shell';
import { Button, Chip, Field, Input, Select, Status } from '../ui/ad';

export function Plex() {
  const [view, onView] = useState<SeasonsView | null>(null);
  useEffect(() => { tvHub.getSeasons().then(onView).catch(() => undefined); }, []);
  if (!view) return null;
  return <PlexForm view={view} onView={onView} />;
}

function PlexForm({ view, onView }: { view: SeasonsView; onView: (v: SeasonsView) => void }) {
  const [baseUrl, setBaseUrl] = useState(view.plex.base_url);
  const [token, setToken] = useState('');
  const { status, run, busy } = useAction();
  const lib = view.library;

  const save = () => run('Connecting and reading the library…', async () => {
    const out = await tvHub.savePlex({ base_url: baseUrl, token: token || undefined });
    onView(out);
    if (!out.ok) throw new Error(out.error || 'Could not reach Plex');
    setToken('');
    return `Connected${out.server?.name ? ` to ${out.server.name}` : ''}. ${out.library.items} titles.`;
  });
  const rescan = () => run('Reading the library…', async () => {
    const out = await tvHub.rescanPlex();
    onView(out);
    if (!out.ok) throw new Error(out.error || 'Could not read the library');
    return `${out.library.items} titles.`;
  });

  return (
    <Section
      id="plex"
      title="Plex"
      hint="Where the TVs' Plex rows (New, Continue, This week, Watchlist, Leaving soon) and the Seasons rows get their titles. A publisher of your own is optional."
      actions={<Chip tone={view.plex.configured ? (lib.error ? 'warn' : 'ok') : 'idle'}>
        {view.plex.configured ? (lib.error ? 'Problem' : 'Connected') : 'Not set up'}
      </Chip>}
    >
      <div className="hda-fields hda-fields--pair">
        <Field label="Address">
          <Input mono value={baseUrl} placeholder="http://host:32400" autoComplete="off"
            onChange={(event) => setBaseUrl(event.target.value)} />
        </Field>
        <Field label="Token" hint={view.plex.has_token ? 'A token is stored. Type a new one to replace it.' : 'Plex’s access token for this server.'}>
          <Input type="password" value={token} autoComplete="off" placeholder={view.plex.has_token ? '••••••••' : ''}
            onChange={(event) => setToken(event.target.value)} />
        </Field>
      </div>
      <div className="hda-row">
        <Button variant="primary" disabled={!baseUrl || (!view.plex.has_token && !token) || busy} onClick={save}>Connect Plex</Button>
        <Button disabled={!view.plex.configured || busy} onClick={rescan}>Read the library now</Button>
        <Status status={status} className="hda-grow" />
      </div>
      {view.plex.configured ? (
        <p className="hda-section__hint">
          {lib.scanned_at ? `${lib.items} titles (${lib.movies} movies), read ${ago(lib.scanned_at)}.` : 'Not read yet.'}
          {lib.error ? ` Last try: ${lib.error}` : ''}
        </p>
      ) : null}
      {view.plex_rows ? <PlexRowsSource rows={view.plex_rows} onView={onView} /> : null}
    </Section>
  );
}

const ACTIVE: Record<PlexRowsView['active'], string> = {
  homeframe: 'Homeframe builds them from this Plex',
  publisher: 'your publisher sends them',
  none: 'nobody yet: set up Plex above',
};

/** Who fills the TVs' Plex rows: Homeframe (the default), or a publisher the house already runs. */
function PlexRowsSource({ rows, onView }: { rows: PlexRowsView; onView: (v: SeasonsView) => void }) {
  const { status, run, busy } = useAction();
  const choose = (source: PlexRowsChoice) => run('Saving…', async () => {
    onView(await tvHub.savePlexRows(source));
    return 'Saved. The TVs follow now.';
  });
  const when = rows.active === 'publisher' ? rows.publisher_at : rows.built_at;
  return (
    <div className="hda-row">
      <Field label="Plex rows from" hint={`Now: ${ACTIVE[rows.active]}${when ? `, ${ago(when)}` : ''}.${rows.error && rows.active === 'homeframe' ? ` Last try: ${rows.error}` : ''}`}>
        <Select value={rows.source} disabled={busy} onChange={(event) => choose(event.target.value as PlexRowsChoice)}>
          <option value="auto">Automatic: Homeframe, unless a publisher sends them</option>
          <option value="homeframe">Homeframe</option>
          <option value="publisher">A publisher only</option>
        </Select>
      </Field>
      <Status status={status} className="hda-grow" />
    </div>
  );
}
