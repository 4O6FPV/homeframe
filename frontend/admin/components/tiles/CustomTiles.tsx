/**
 * Design → Custom tiles (#42, docs/CUSTOM-TILES.md, backend api/custom_tiles.py):
 * the tiles other people wrote that this Homeframe has, added from a file or
 * from the community gallery (each row says which: "Reviewed" only while the
 * maintainers' signature on exactly that version verifies; a tile the gallery
 * withdrew is marked, and no screen runs it).
 *
 * Adding one is two steps on purpose: the file is read and everything it asks
 * for is shown (its fingerprint, the kinds of things it reads, what it wants
 * to do) before anything is kept. Adding it gives it nothing: its things and
 * what it may do are chosen where it is put on a board (BoardCustomTiles).
 * A tile a screen's watchdog stopped is named here, with why.
 */

import { useCallback, useEffect, useState } from 'react';

import { api, ApiError, type CustomTilesListing, type InspectedTile, type TileVersion } from '../../api';
import { Button, Chip, EmptyState, FileButton, Id, Note, Status, type StatusProps } from '../ui/ad';
import { confirmDialog } from '../ui/confirm';
import { isolate } from '../../../src/core/format.js';
import { sentence } from '../../lib/sentence';
import { formatList, t } from '../../../src/core/i18n.js';
import { Asks, TileReview } from './TileReview';
import { revokeReason, shortHash } from './words';

export { Asks };

const NAME = 'm-0 min-w-0 text-md leading-(--leading-tight) font-[650] tracking-(--tracking-display) text-ink [overflow-wrap:anywhere] font-(family-name:--font-display)';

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
        <TileReview
          found={review.found}
          busy={status?.tone === 'busy'}
          onInstall={() => void install()}
          onCancel={() => setReview(null)}
        />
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
                        {version.revoked
                          ? <Chip tone="alert">{t('admin.customTiles.row.revoked')}</Chip>
                          : <Chip tone={version.reviewed ? 'ok' : 'idle'}>{t(version.reviewed ? 'admin.customTiles.row.reviewed' : 'admin.customTiles.row.fromFile')}</Chip>}
                        <Chip tone={used.length ? 'ok' : 'idle'}>
                          {used.length
                            ? t('admin.customTiles.row.usedBy', { list: formatList(used.map((row) => isolate(row.name))) })
                            : t('admin.customTiles.row.unused')}
                        </Chip>
                      </div>
                      {version.description ? <p className="m-0 max-w-[65ch] text-sm text-ink-2" dir="auto">{version.description}</p> : null}
                      {version.revoked ? <Note tone="alert">{t('admin.customTiles.row.revokedNote', { reason: revokeReason(version.revoked) })}</Note> : null}
                      <Asks slots={version.entities} />
                      <p className="m-0 text-sm text-ink-2">
                        {sentence('admin.customTiles.review.hash', { hash: <Id>{shortHash(version.hash)}</Id> })}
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
