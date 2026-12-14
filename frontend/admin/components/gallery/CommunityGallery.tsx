/**
 * Design → Gallery: boards and themes other households shared (docs/SUBMIT-TO-GALLERY.md,
 * backend api/gallery.py). The server reads the published list and pictures,
 * so this page only ever talks to this Homeframe, and nothing about the house
 * leaves it. A feature (`community_gallery`): off, the page says so with the
 * switch, and the server never asks.
 *
 *   #/design/gallery          every entry, with filters
 *   #/design/gallery/<id>     install one: the server downloads it, checks it
 *                             against the list and with the importer's reader,
 *                             then the usual review (ImportTemplate for a board,
 *                             ThemeReview for a theme) asks before anything changes
 *
 * A custom tile is code (docs/CUSTOM-TILES.md). The server lists one only when
 * the maintainers' signature on it verifies, and its install page is the same
 * review as a tile from a file (TileReview): everything it asks for, its
 * fingerprint, and "Reviewed and signed"; the server checks the file and the
 * signature again before answering, and installs only the fingerprint the
 * admin saw.
 */

import { useCallback, useEffect, useMemo, useState } from 'react';

import { api, ApiError, isStagedTheme, type GalleryEntry, type GalleryListing, type InspectedTile, type Staged } from '../../api';
import { withBase } from '../../lib/base';
import { Button, Chip, EmptyState, Note, Segmented, Select, Status } from '../ui/ad';
import { ImportTemplate } from '../templates/ImportTemplate';
import { ThemeReview } from '../templates/ThemeReview';
import { TileReview } from '../tiles/TileReview';
import { DEVICES, deviceName, licenseName } from './words';
import { isolate } from '../../../src/core/format.js';
import { t } from '../../../src/core/i18n.js';

type Kind = 'all' | 'board' | 'theme' | 'tile';
/** "Works with": anything, or only entries that need nothing beyond Homeframe. */
const ANY = '';
const NOTHING = '-';

export function CommunityGallery({ route, go }: { route: string[]; go: (path: string) => void }) {
  const id = route[1];
  return id ? <InstallEntry key={id} id={id} go={go} /> : <Listing go={go} />;
}

function Listing({ go }: { go: (path: string) => void }) {
  const [listing, setListing] = useState<GalleryListing | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [kind, setKind] = useState<Kind>('all');
  const [device, setDevice] = useState('');
  const [needs, setNeeds] = useState(ANY);

  const load = useCallback((fresh = false) => {
    setBusy(true);
    setError(null);
    api.galleryEntries(fresh)
      .then((out) => setListing(out))
      .catch((cause: ApiError) => setError(cause.message))
      .finally(() => setBusy(false));
  }, []);
  useEffect(() => { load(); }, [load]);

  const entries = listing?.entries ?? [];
  const integrations = useMemo(() => {
    const seen = new Map<string, string>();
    for (const entry of entries) for (const need of entry.requires) seen.set(need.id, need.name);
    return [...seen].sort((a, b) => a[1].localeCompare(b[1]));
  }, [entries]);
  const shown = entries.filter((entry) => (kind === 'all' || entry.kind === kind)
    && (!device || entry.devices.includes(device))
    && (needs === ANY || (needs === NOTHING ? entry.requires.length === 0 : entry.requires.some((need) => need.id === needs))));

  return (
    <div className="grid min-w-0 gap-lg">
      <div className="flex flex-wrap items-end justify-between gap-sm">
        <p className="hda-pagehead__hint m-0 max-w-[65ch]">{t('admin.gallery.intro')}</p>
        <Button variant="quiet" size="sm" state={busy ? 'loading' : 'idle'} disabled={busy} onClick={() => load(true)}>
          {t('admin.gallery.refresh')}
        </Button>
      </div>

      {error ? (
        <div className="grid gap-sm">
          <Status status={{ tone: 'error', message: error }} />
          <div><Button onClick={() => load(true)}>{t('admin.gallery.retry')}</Button></div>
        </div>
      ) : null}
      {!listing && !error ? <p className="hda-empty" data-nothing-to-do="">{t('admin.gallery.loading')}</p> : null}

      {listing && (
        <>
          <div className="flex flex-wrap items-end gap-md" role="group" aria-label={t('admin.gallery.filter.label')}>
            <Segmented<Kind>
              label={t('admin.gallery.filter.kind')}
              value={kind}
              onChange={setKind}
              options={[
                { value: 'all', label: t('admin.gallery.filter.all') },
                { value: 'board', label: t('admin.gallery.filter.boards') },
                { value: 'theme', label: t('admin.gallery.filter.themes') },
                ...(entries.some((entry) => entry.kind === 'tile') ? [{ value: 'tile' as const, label: t('admin.gallery.filter.tiles') }] : []),
              ]}
            />
            <Select className="max-w-[14rem]" aria-label={t('admin.gallery.filter.device')} value={device} onChange={(event) => setDevice(event.target.value)}>
              <option value="">{t('admin.gallery.filter.device.any')}</option>
              {DEVICES.map((value) => <option key={value} value={value}>{deviceName(value)}</option>)}
            </Select>
            <Select className="max-w-[16rem]" aria-label={t('admin.gallery.filter.needs')} value={needs} onChange={(event) => setNeeds(event.target.value)}>
              <option value={ANY}>{t('admin.gallery.filter.needs.any')}</option>
              <option value={NOTHING}>{t('admin.gallery.filter.needs.none')}</option>
              {integrations.map(([value, name]) => <option key={value} value={value}>{name}</option>)}
            </Select>
            <p className="m-0 text-sm text-ink-2" aria-live="polite">{t('admin.gallery.count', { count: shown.length })}</p>
          </div>

          {listing.withdrawn > 0 ? <Note tone="alert">{t('admin.gallery.withdrawn', { count: listing.withdrawn })}</Note> : null}
          {entries.length === 0 ? (
            <EmptyState title={t('admin.gallery.empty.title')}>{t('admin.gallery.empty.body')}</EmptyState>
          ) : (
            <ul className="m-0 grid list-none gap-lg p-0 [grid-template-columns:repeat(auto-fill,minmax(min(100%,18rem),1fr))]">
              {shown.map((entry) => <Card key={entry.id} entry={entry} go={go} tilesOn={listing.tiles_on} />)}
            </ul>
          )}
          {listing.skipped > 0 ? <Note>{t('admin.gallery.skipped', { count: listing.skipped })}</Note> : null}
          {listing.unsigned > 0 ? <Note>{t('admin.gallery.unsigned', { count: listing.unsigned })}</Note> : null}

          <section className="grid max-w-[65ch] gap-xs border-t border-rule pt-md" aria-labelledby="gallery-share">
            <h2 id="gallery-share" className="m-0 text-md font-[650]">{t('admin.gallery.share.title')}</h2>
            <p className="m-0 text-sm text-ink-2">{t('admin.gallery.share.body')}</p>
            <p className="m-0 text-sm">
              <a className="hda-link" href={listing.contribute} target="_blank" rel="noopener noreferrer" referrerPolicy="no-referrer">
                {t('admin.gallery.share.link')}
              </a>
              <span className="hda-dim hda-small"> · {t('admin.gallery.source', { source: listing.source })}</span>
            </p>
          </section>
        </>
      )}
    </div>
  );
}

function Card({ entry, go, tilesOn }: { entry: GalleryEntry; go: (path: string) => void; tilesOn: boolean }) {
  const titleId = `gallery-${entry.id}`;
  const needs = entry.requires.length
    ? t('admin.gallery.needs', { list: entry.requires.map((need) => need.name).join(', ') })
    : t('admin.gallery.needs.nothing');
  return (
    <li className="grid min-w-0 grid-rows-[auto_1fr] overflow-hidden rounded-lg border border-rule bg-paper-2" aria-labelledby={titleId} data-gallery-entry={entry.id}>
      <img
        src={withBase(entry.preview)}
        alt={entry.preview_alt}
        width={entry.preview_size[0]}
        height={entry.preview_size[1]}
        loading="lazy"
        className="block aspect-[16/10] h-auto w-full bg-paper-3 object-contain"
      />
      <div className="grid min-w-0 content-start gap-xs p-md">
        <div className="flex min-w-0 flex-wrap items-center gap-x-sm gap-y-xs">
          <h2 id={titleId} className="m-0 min-w-0 text-md font-[650] [overflow-wrap:anywhere]" dir="auto">{entry.title}</h2>
          <Chip tone="plain">{t(`admin.gallery.kind.${entry.kind}`)}</Chip>
          {entry.tile ? <Chip tone="accent">{t('admin.gallery.reviewed')}</Chip> : null}
          {entry.installed ? <Chip tone="ok">{t('admin.gallery.installed')}</Chip> : null}
        </div>
        <p className="m-0 text-sm text-ink-2">
          {t('admin.gallery.by', { author: entry.author })} · {licenseName(entry.license)}
          {entry.tile ? ` · ${t('admin.gallery.version', { version: entry.tile.version })}` : ''}
        </p>
        <p className="m-0 text-sm [overflow-wrap:anywhere]" dir="auto">{entry.description}</p>
        <p className="m-0 text-sm text-ink-2">
          {t('admin.gallery.devices', { list: entry.devices.map(deviceName).join(', ') })} · {needs}
        </p>
        {entry.based_on_name ? (
          <p className="m-0 text-sm text-ink-2">{t('admin.gallery.try.theme', { base: entry.based_on_name })}</p>
        ) : null}
        {entry.tile?.update && entry.tile.installed_version ? (
          <p className="m-0 text-sm">{t('admin.gallery.update', { installed: entry.tile.installed_version })}</p>
        ) : null}
        {entry.kind === 'tile' && !tilesOn ? <p className="m-0 text-sm text-ink-2">{t('admin.gallery.tilesOff')}</p> : null}
        <div className="mt-xs flex flex-wrap items-center gap-sm">
          <Button size="sm" variant="primary" disabled={entry.kind === 'tile' && !tilesOn} onClick={() => go(`gallery/${entry.id}`)}>
            {t('admin.gallery.install')}
          </Button>
          {entry.demo ? (
            <a className="hda-btn hda-btn--sm" href={entry.demo} target="_blank" rel="noopener noreferrer" referrerPolicy="no-referrer">
              {t('admin.gallery.try')}<span className="hda-sr-only"> {t('admin.gallery.opensNew')}</span>
            </a>
          ) : null}
        </div>
      </div>
    </li>
  );
}

function InstallEntry({ id, go }: { id: string; go: (path: string) => void }) {
  const [staged, setStaged] = useState<Staged | null>(null);
  const [tile, setTile] = useState<InspectedTile | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    // The list says what the entry is (the server holds it for ten minutes):
    // a tile has its own review, which installs nothing.
    api.galleryEntries()
      .then((listing) => {
        const entry = listing.entries.find((one) => one.id === id);
        return entry?.kind === 'tile'
          ? api.reviewGalleryTile(id).then((out) => live && setTile(out))
          : api.stageGalleryEntry(id).then((out) => live && setStaged(out));
      })
      .catch((cause: ApiError) => live && setError(cause.message));
    return () => { live = false; };
  }, [id]);

  const back = { label: t('admin.gallery.back'), to: 'gallery' };
  if (tile) return <InstallTile id={id} found={tile} go={go} back={back} />;
  if (staged) {
    return isStagedTheme(staged)
      ? <ThemeReview staged={staged} go={go} back={back} />
      : <ImportTemplate go={go} initial={staged} back={back} />;
  }
  return (
    <div className="grid gap-sm">
      <div><Button variant="quiet" size="sm" onClick={() => go('gallery')}>{back.label}</Button></div>
      <Status status={error ? { tone: 'error', message: error } : { tone: 'busy', message: t('admin.gallery.fetching') }} />
    </div>
  );
}

function InstallTile({ id, found, go, back }: {
  id: string;
  found: InspectedTile;
  go: (path: string) => void;
  back: { label: string; to: string };
}) {
  const [status, setStatus] = useState<{ tone: 'busy' | 'ok' | 'error'; message: string } | null>(null);
  const [done, setDone] = useState(false);

  const install = async () => {
    setStatus({ tone: 'busy', message: t('admin.gallery.fetching') });
    try {
      // The fingerprint the admin just reviewed: the server refuses any other.
      const out = await api.installGalleryTile(id, found.tile.hash);
      setDone(true);
      setStatus({ tone: 'ok', message: t('admin.gallery.tile.added', { name: isolate(out.tile.name) }) });
    } catch (cause) {
      setStatus({ tone: 'error', message: (cause as ApiError).message });
    }
  };

  return (
    <div className="grid min-w-0 gap-md">
      <div><Button variant="quiet" size="sm" onClick={() => go(back.to)}>{back.label}</Button></div>
      {done ? null : (
        <TileReview found={found} busy={status?.tone === 'busy'} onInstall={() => void install()} onCancel={() => go(back.to)} />
      )}
      {status ? <Status status={status} /> : null}
    </div>
  );
}
