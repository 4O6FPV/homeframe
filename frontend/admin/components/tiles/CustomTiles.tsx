/**
 * Design → Custom tiles (#42, docs/CUSTOM-TILES.md, backend api/custom_tiles.py):
 * the tiles other people wrote that this Homeframe has, added from a file.
 *
 * Adding one is two steps on purpose: the file is read and everything it asks
 * for is shown (its fingerprint, the kinds of things it reads, what it wants
 * to do) before anything is kept. Adding it gives it nothing: its things and
 * what it may do are chosen where it is put on a board (BoardCustomTiles).
 * A tile a screen's watchdog stopped is named here, with why.
 */

import { useCallback, useEffect, useState } from 'react';

import { api, ApiError, type CustomTilesListing, type InspectedTile, type TileSlot, type TileVersion } from '../../api';
import { Button, Chip, EmptyState, FileButton, Id, Note, Status, type StatusProps } from '../ui/ad';
import { confirmDialog } from '../ui/confirm';
import { isolate } from '../../../src/core/format.js';
import { formatList, t } from '../../../src/core/i18n.js';
import { actionsOf, kindsOf, shortHash } from './words';

const NAME = 'm-0 min-w-0 text-md leading-(--leading-tight) font-[650] tracking-(--tracking-display) text-ink [overflow-wrap:anywhere] font-(family-name:--font-display)';

/** Everything one tile asks for, a line per entity. */
export function Asks({ slots }: { slots: TileSlot[] }) {
  if (!slots.length) return <p className="m-0 text-sm text-ink-2">{t('admin.customTiles.review.asksNothing')}</p>;
  return (
    <ul className="m-0 grid list-none gap-xs p-0 text-sm text-ink-2">
      {slots.map((slot) => (
        <li key={slot.slot} className="grid gap-px">
          <span className="text-ink">
            {t('admin.customTiles.slot.reads', { label: isolate(slot.label), kinds: kindsOf(slot) })}
            {slot.optional ? ` (${t('admin.customTiles.slot.optional')})` : ''}
          </span>
          {slot.attributes.length > 0 && (
            <span>{t('admin.customTiles.slot.attributes', { list: formatList(slot.attributes.map((name) => name.replace(/_/g, ' '))) })}</span>
          )}
          {slot.actions.length > 0 && <span>{t('admin.customTiles.slot.actions', { list: actionsOf(slot.actions) })}</span>}
        </li>
      ))}
    </ul>
  );
}

export function CustomTiles() {
  const [listing, setListing] = useState<CustomTilesListing | null>(null);
  const [status, setStatus] = useState<StatusProps['status'] | null>(null);
  const [review, setReview] = useState<{ file: File; found: InspectedTile } | null>(null);

  const load = useCallback(() => {
    api.customTiles()
      .then(setListing)
      .catch((cause: ApiError) => setStatus({ tone: 'error', message: cause.message }));
  }, []);
  useEffect(() => { load(); }, [load]);

  const inspect = async (file: File) => {
    setStatus({ tone: 'busy', message: t('admin.customTiles.reading') });
    try {
      setReview({ file, found: await api.inspectCustomTile(file) });
      setStatus(null);
    } catch (cause) {
      setStatus({ tone: 'error', message: (cause as ApiError).message });
    }
  };

  const install = async () => {
    if (!review) return;
    setStatus({ tone: 'busy', message: t('admin.customTiles.reading') });
    try {
      const out = await api.installCustomTile(review.file);
      setReview(null);
      setStatus({ tone: 'ok', message: t('admin.customTiles.added', { name: isolate(out.tile.name) }) });
      load();
    } catch (cause) {
      setStatus({ tone: 'error', message: (cause as ApiError).message });
    }
  };

  const remove = async (tile: TileVersion, hash?: string) => {
    if (!(await confirmDialog({
      title: t('admin.customTiles.remove.title', { name: isolate(tile.name) }),
      body: t('admin.customTiles.remove.body'),
      action: t('admin.customTiles.remove.action'),
    }))) return;
    try {
      await api.removeCustomTile(tile.id, hash);
      setStatus({ tone: 'ok', message: t('admin.customTiles.removed', { name: isolate(tile.name) }) });
      load();
    } catch (cause) {
      setStatus({ tone: 'error', message: (cause as ApiError).message });
    }
  };

  const nameOf = (id: string) => listing?.tiles.find((tile) => tile.id === id)?.name ?? id;

  return (
    <div className="grid min-w-0 gap-lg">
      <div className="flex flex-wrap items-end justify-between gap-sm">
        <p className="hda-pagehead__hint m-0 max-w-[65ch]">{t('admin.customTiles.intro')}</p>
        <FileButton accept=".hftile,.zip,application/zip" label={t('admin.customTiles.add.label')} onFile={(file) => void inspect(file)}>
          {t('admin.customTiles.add')}
        </FileButton>
      </div>
      {status && <Status status={status} />}

      {review && (
        <section className="grid min-w-0 gap-sm" aria-labelledby="tile-review">
          <h2 id="tile-review" className="m-0 text-md font-[650]">
            {t('admin.customTiles.review.title', { name: isolate(review.found.tile.name) })}
          </h2>
          <p className="m-0 text-sm text-ink-2">
            {t('admin.customTiles.review.version', { version: review.found.tile.version })}
            {review.found.tile.author ? ` · ${t('admin.customTiles.review.by', { author: isolate(review.found.tile.author) })}` : ''}
          </p>
          {review.found.tile.description ? <p className="m-0 max-w-[65ch] text-sm" dir="auto">{review.found.tile.description}</p> : null}
          <div className="grid gap-xs">
            <h3 className="m-0 text-sm font-[650]">{t('admin.customTiles.review.asks')}</h3>
            <Asks slots={review.found.tile.entities} />
          </div>
          <p className="m-0 text-sm text-ink-2">
            {t('admin.customTiles.review.hash')}: <Id>{review.found.tile.hash}</Id>
            <br />
            {t('admin.customTiles.review.hashHint')}
          </p>
          {review.found.installed ? <Note>{t('admin.customTiles.review.already')}</Note> : null}
          {!review.found.installed && review.found.other_versions.length > 0 ? (
            <Note>{t('admin.customTiles.review.update', { version: review.found.other_versions[0]?.version ?? '' })}</Note>
          ) : null}
          <Note>{t('admin.customTiles.review.note')}</Note>
          <div className="flex flex-wrap gap-sm">
            <Button variant="primary" disabled={review.found.installed || status?.tone === 'busy'} onClick={() => void install()}>
              {t('admin.customTiles.review.install')}
            </Button>
            <Button variant="quiet" onClick={() => setReview(null)}>{t('admin.customTiles.review.cancel')}</Button>
          </div>
        </section>
      )}

      {listing === null && !status ? <p className="hda-empty" data-nothing-to-do="">{t('admin.customTiles.loading')}</p> : null}

      {listing && listing.problems.length > 0 && (
        <section className="grid min-w-0 gap-xs" aria-labelledby="tile-problems">
          <h2 id="tile-problems" className="m-0 text-md font-[650]">{t('admin.customTiles.problems.title')}</h2>
          <ul className="m-0 grid list-none gap-xs p-0">
            {listing.problems.map((row) => (
              <li key={`${row.tile}-${row.hash}-${row.reason}-${row.screen}-${row.board}`} className="flex flex-wrap items-center gap-sm text-sm">
                <Chip tone="warn">{t('admin.customTiles.problems.count', { count: row.count })}</Chip>
                <span>
                  {t('admin.customTiles.problems.row', {
                    tile: isolate(nameOf(row.tile)), screen: isolate(row.screen), reason: t(`admin.customTiles.problem.${row.reason}`),
                  })}
                </span>
                <Button size="sm" variant="quiet" onClick={() => void api.clearCustomTileProblems(row.tile).then(load)}>
                  {t('admin.customTiles.problems.clear')}
                </Button>
              </li>
            ))}
          </ul>
        </section>
      )}

      {listing && (
        <section className="grid min-w-0 gap-xs" aria-labelledby="tiles-installed">
          <h2 id="tiles-installed" className="m-0 text-md font-[650]">{t('admin.customTiles.installed')}</h2>
          {listing.tiles.length === 0 ? (
            <EmptyState title={t('admin.customTiles.empty.title')}>{t('admin.customTiles.empty.body')}</EmptyState>
          ) : (
            <ul className="hda-list m-0 list-none p-0">
              {listing.tiles.flatMap((tile) => tile.versions.map((version) => {
                const used = version.used_by ?? [];
                return (
                  <li key={`${version.id}-${version.hash}`} className="hda-rowitem grid-cols-[minmax(0,1fr)_auto] items-start gap-lg py-md max-[720px]:grid-cols-1">
                    <div className="grid min-w-0 gap-xs">
                      <div className="flex min-w-0 flex-wrap items-center gap-x-sm gap-y-xs">
                        <h3 className={NAME} dir="auto">{version.name}</h3>
                        <Chip tone="idle">{t('admin.customTiles.row.version', { version: version.version })}</Chip>
                        <Chip tone={used.length ? 'ok' : 'idle'}>
                          {used.length
                            ? t('admin.customTiles.row.usedBy', { list: formatList(used.map((row) => isolate(row.name))) })
                            : t('admin.customTiles.row.unused')}
                        </Chip>
                      </div>
                      {version.description ? <p className="m-0 max-w-[65ch] text-sm text-ink-2" dir="auto">{version.description}</p> : null}
                      <Asks slots={version.entities} />
                      <p className="m-0 text-sm text-ink-2">
                        {t('admin.customTiles.review.hash')}: <Id>{shortHash(version.hash)}</Id>
                        {' · '}{t('admin.customTiles.row.size', { kb: Math.max(1, Math.round(version.bytes / 1024)) })}
                        {version.author ? ` · ${t('admin.customTiles.review.by', { author: isolate(version.author) })}` : ''}
                      </p>
                    </div>
                    <div className="hda-rowitem__actions self-start pt-px max-[720px]:justify-start">
                      <a className="hda-btn hda-btn--sm hda-btn--quiet" href={api.customTileExportUrl(version.id, version.hash)} download>
                        {t('admin.customTiles.row.export')}
                      </a>
                      <Button size="sm" variant="danger" disabled={used.length > 0} onClick={() => void remove(version, tile.versions.length > 1 ? version.hash : undefined)}>
                        {t(tile.versions.length > 1 ? 'admin.customTiles.row.removeVersion' : 'admin.customTiles.row.remove')}
                      </Button>
                    </div>
                  </li>
                );
              }))}
            </ul>
          )}
        </section>
      )}
    </div>
  );
}
